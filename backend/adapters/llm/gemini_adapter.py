"""
Adapter for Gemini via Vertex AI, used as the LLM provider that answers a
sanitized prompt once it has cleared whatever guardrail/policy/PII stages
are configured ahead of it in the pipeline.

Implements `LLMProvider`. Calls Vertex AI's REST `generateContent` /
`streamGenerateContent` endpoints directly over `httpx`, matching
`OpenAIAdapter` (no vendor SDK dependency). Unlike OpenAI's simple API-key
header, Vertex AI authenticates with a short-lived OAuth2 access token
minted from Application Default Credentials (ADC) — on Cloud Run/GCE this
is the instance's attached service account, no key file anywhere; locally
it's whatever `gcloud auth application-default login` or
`GOOGLE_APPLICATION_CREDENTIALS` provides. `google.auth`'s credential
refresh is a blocking call, so it's offloaded via `asyncio.to_thread`
rather than blocking the event loop.

Resilience responsibilities mirror `OpenAIAdapter` exactly (see that
module's docstring for the rationale) — retry/backoff/rate-limiting are
shared via `RateLimiter`.
"""

import asyncio
import json
import random
import time
from collections.abc import AsyncIterator

import google.auth
import google.auth.credentials
import google.auth.exceptions
import google.auth.transport.requests
import httpx

from backend.adapters.llm.rate_limiter import RateLimiter
from backend.interfaces.llm_provider import LLMProvider
from backend.models.llm import LLMChunk, LLMMessage, LLMRequest, LLMResponse, LLMUsage, ModelInfo
from backend.utils.exceptions import LLMProviderError, LLMTimeoutError

_VERTEX_AI_SCOPE = "https://www.googleapis.com/auth/cloud-platform"

# Static metadata for models we know about; unknown models (e.g. one
# released after this file was last updated) still work — `context_window`
# just comes back `None` rather than failing the call.
_CONTEXT_WINDOW_BY_MODEL: dict[str, int] = {
    "gemini-2.5-pro": 1_048_576,
    "gemini-2.5-flash": 1_048_576,
    "gemini-2.0-flash": 1_048_576,
    "gemini-1.5-pro": 2_097_152,
    "gemini-1.5-flash": 1_048_576,
}

# HTTP statuses worth retrying — rate limited or a transient server-side
# problem. Anything else (400, 401, 403, 404, ...) is not transient and
# fails immediately.
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class GeminiAdapter(LLMProvider):
    def __init__(
        self,
        project_id: str,
        location: str,
        model: str,
        timeout_seconds: int = 30,
        max_retries: int = 2,
        retry_backoff_base_seconds: float = 0.5,
        retry_backoff_max_seconds: float = 8.0,
        rate_limit_requests_per_minute: int = 60,
        max_concurrent_requests: int = 5,
    ) -> None:
        self._project_id = project_id
        self._location = location
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._max_retries = max(max_retries, 0)
        self._retry_backoff_base_seconds = retry_backoff_base_seconds
        self._retry_backoff_max_seconds = retry_backoff_max_seconds
        self._rate_limiter = RateLimiter(rate_limit_requests_per_minute, max_concurrent_requests)
        self._client = httpx.AsyncClient(timeout=timeout_seconds)
        # Resolved lazily on first real call, not here: `get_llm_provider()`
        # is invoked unconditionally at app shutdown (see `backend/main.py`)
        # even if this process never actually served a chat request, so
        # resolving ADC eagerly in `__init__` would fail shutdown for a
        # reason unrelated to anything the process did.
        self._credentials: google.auth.credentials.Credentials | None = None

    def get_provider_name(self) -> str:
        return "gemini"

    async def aclose(self) -> None:
        await self._client.aclose()

    def get_model_info(self) -> ModelInfo:
        return ModelInfo(
            provider_name=self.get_provider_name(),
            model_name=self._model,
            context_window=_CONTEXT_WINDOW_BY_MODEL.get(self._model),
            supports_streaming=True,
        )

    async def generate(self, request: LLMRequest) -> LLMResponse:
        payload = self._build_payload(request)
        start = time.perf_counter()
        body, retry_count = await self._post_with_retry(self._url("generateContent"), payload)
        latency_ms = (time.perf_counter() - start) * 1000

        try:
            candidate = body["candidates"][0]
            parts = candidate.get("content", {}).get("parts", [])
            content = "".join(part.get("text", "") for part in parts)
            finish_reason = candidate.get("finishReason")
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(f"Gemini returned an unexpected response shape: {exc}") from exc

        return LLMResponse(
            content=content,
            model=request.model or self._model,
            usage=self._parse_usage(body.get("usageMetadata")),
            finish_reason=finish_reason,
            latency_ms=latency_ms,
            raw_provider_metadata={"model_version": body.get("modelVersion"), "retry_count": retry_count},
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        payload = self._build_payload(request)
        headers = await self._headers()
        url = self._url("streamGenerateContent") + "?alt=sse"

        async with self._rate_limiter:
            try:
                async with self._client.stream("POST", url, json=payload, headers=headers) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        self._raise_for_status(response)
                    async for chunk in self._parse_sse(response):
                        yield chunk
            except httpx.TimeoutException as exc:
                raise LLMTimeoutError(f"Gemini timed out after {self._timeout_seconds}s") from exc
            except httpx.HTTPError as exc:
                raise LLMProviderError(f"Gemini streaming request failed: {exc}") from exc

    async def _parse_sse(self, response: httpx.Response) -> AsyncIterator[LLMChunk]:
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[len("data:") :].strip()
            if not data:
                continue
            try:
                event = json.loads(data)
            except ValueError:
                continue

            usage = self._parse_usage(event.get("usageMetadata"))
            candidates = event.get("candidates") or [{}]
            candidate = candidates[0] if candidates else {}
            parts = candidate.get("content", {}).get("parts", [])
            content = "".join(part.get("text", "") for part in parts)
            finish_reason = candidate.get("finishReason")
            is_final = finish_reason is not None

            if content or is_final:
                yield LLMChunk(delta=content, is_final=is_final, usage=usage if is_final else None)

    def _build_payload(self, request: LLMRequest) -> dict:
        contents, system_instruction = self._build_contents(request.messages)
        payload: dict = {
            "contents": contents,
            "generationConfig": {
                "temperature": request.temperature,
                **({"maxOutputTokens": request.max_tokens} if request.max_tokens is not None else {}),
            },
        }
        if system_instruction is not None:
            payload["systemInstruction"] = system_instruction
        return payload

    @staticmethod
    def _build_contents(messages: list[LLMMessage]) -> tuple[list[dict], dict | None]:
        contents: list[dict] = []
        system_parts: list[dict] = []
        for message in messages:
            if message.role == "system":
                system_parts.append({"text": message.content})
                continue
            role = "model" if message.role == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": message.content}]})
        system_instruction = {"parts": system_parts} if system_parts else None
        return contents, system_instruction

    def _url(self, method: str) -> str:
        return (
            f"https://{self._location}-aiplatform.googleapis.com/v1/projects/{self._project_id}"
            f"/locations/{self._location}/publishers/google/models/{self._model}:{method}"
        )

    async def _headers(self) -> dict[str, str]:
        await asyncio.to_thread(self._resolve_and_refresh_credentials)
        assert self._credentials is not None
        return {"Authorization": f"Bearer {self._credentials.token}", "Content-Type": "application/json"}

    def _resolve_and_refresh_credentials(self) -> None:
        try:
            if self._credentials is None:
                self._credentials, _ = google.auth.default(scopes=[_VERTEX_AI_SCOPE])
            if not self._credentials.valid:
                self._credentials.refresh(google.auth.transport.requests.Request())
        except google.auth.exceptions.GoogleAuthError as exc:
            raise LLMProviderError(
                f"Gemini credentials unavailable — run `gcloud auth application-default login` "
                f"(or set GOOGLE_APPLICATION_CREDENTIALS) before using LLM_PROVIDER=gemini: {exc}"
            ) from exc

    @staticmethod
    def _parse_usage(usage: dict | None) -> LLMUsage | None:
        if not usage:
            return None
        return LLMUsage(
            prompt_tokens=usage.get("promptTokenCount", 0),
            completion_tokens=usage.get("candidatesTokenCount", 0),
            total_tokens=usage.get("totalTokenCount", 0),
        )

    async def _post_with_retry(self, url: str, payload: dict) -> tuple[dict, int]:
        for attempt in range(self._max_retries + 1):
            can_retry = attempt < self._max_retries
            response: httpx.Response | None = None
            headers = await self._headers()

            async with self._rate_limiter:
                try:
                    response = await self._client.post(url, json=payload, headers=headers)
                except httpx.TimeoutException as exc:
                    if not can_retry:
                        raise LLMTimeoutError(f"Gemini timed out after {self._timeout_seconds}s") from exc
                except httpx.HTTPError as exc:
                    if not can_retry:
                        raise LLMProviderError(f"Gemini request failed: {exc}") from exc

            if response is None:
                # A transient transport error above was retryable — back off outside
                # the rate limiter's concurrency slot, then try again.
                await self._sleep_before_retry(attempt, retry_after=None)
                continue

            if response.status_code >= 400:
                if response.status_code in _RETRYABLE_STATUS_CODES and can_retry:
                    await self._sleep_before_retry(attempt, retry_after=response.headers.get("retry-after"))
                    continue
                self._raise_for_status(response)

            try:
                return response.json(), attempt
            except ValueError as exc:
                raise LLMProviderError("Gemini returned a non-JSON response") from exc

        raise LLMProviderError("Gemini request failed after exhausting all retries")

    def _raise_for_status(self, response: httpx.Response) -> None:
        try:
            body = response.json()
            message = body.get("error", {}).get("message", response.text)
        except ValueError:
            message = response.text
        raise LLMProviderError(f"Gemini request failed with {response.status_code}: {message}")

    async def _sleep_before_retry(self, attempt: int, *, retry_after: str | None) -> None:
        if retry_after is not None:
            try:
                delay = float(retry_after)
            except ValueError:
                delay = self._backoff_delay(attempt)
        else:
            delay = self._backoff_delay(attempt)
        await asyncio.sleep(delay)

    def _backoff_delay(self, attempt: int) -> float:
        base = min(self._retry_backoff_base_seconds * (2**attempt), self._retry_backoff_max_seconds)
        return base + random.uniform(0, base * 0.25)

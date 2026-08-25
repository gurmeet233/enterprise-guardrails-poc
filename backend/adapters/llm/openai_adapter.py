"""
Adapter for OpenAI, used as the LLM provider that answers a sanitized
prompt once it has cleared whatever guardrail/policy/PII stages are
configured ahead of it in the pipeline.

Implements `LLMProvider`. Calls OpenAI's REST Chat Completions API
(`POST {base_url}/chat/completions`) directly over `httpx`, matching every
other adapter in this codebase (no vendor SDK dependency). Swapping to
`GeminiAdapter` (see `gemini_adapter.py`), `ClaudeAdapter`, `LlamaAdapter`,
or `MistralAdapter` requires no changes outside `backend/adapters/llm/` —
just `LLM_PROVIDER` in `Settings`.

Resilience/observability responsibilities live here, at the vendor
boundary, rather than in `LLMService` (which owns audit logging instead —
see `backend/services/llm_service.py`):
  - timeouts (`timeout_seconds`)
  - retry with exponential backoff + jitter on transient failures (connect
    errors, timeouts, 429, 5xx), honoring `Retry-After` when present
  - outbound rate limiting (requests/minute + max concurrent in-flight
    calls) — a plain instance attribute, since
    `backend.config.dependencies.get_llm_provider` is `@lru_cache`'d and
    builds exactly one `OpenAIAdapter` for the process lifetime rather
    than a new one per request
  - a single pooled `httpx.AsyncClient` (also one per process, for the
    same reason — see `aclose()`, called at application shutdown)
  - token usage + latency capture, surfaced on `LLMResponse`/`LLMChunk`
"""

import asyncio
import json
import random
import time
from collections.abc import AsyncIterator

import httpx

from backend.adapters.llm.rate_limiter import RateLimiter
from backend.interfaces.llm_provider import LLMProvider
from backend.models.llm import LLMChunk, LLMRequest, LLMResponse, LLMUsage, ModelInfo
from backend.utils.exceptions import LLMProviderError, LLMTimeoutError

# Static metadata for models we know about; unknown models (e.g. a custom
# fine-tune, or one released after this file was last updated) still work —
# `context_window` just comes back `None` rather than failing the call.
_CONTEXT_WINDOW_BY_MODEL: dict[str, int] = {
    "gpt-4o": 128_000,
    "gpt-4o-mini": 128_000,
    "gpt-4-turbo": 128_000,
    "gpt-4": 8_192,
    "gpt-3.5-turbo": 16_385,
}

# HTTP statuses worth retrying — rate limited or a transient server-side
# problem. Anything else (400, 401, 403, 404, ...) is not transient and
# fails immediately.
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class OpenAIAdapter(LLMProvider):
    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: int = 30,
        max_retries: int = 2,
        retry_backoff_base_seconds: float = 0.5,
        retry_backoff_max_seconds: float = 8.0,
        rate_limit_requests_per_minute: int = 60,
        max_concurrent_requests: int = 5,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout_seconds = timeout_seconds
        self._max_retries = max(max_retries, 0)
        self._retry_backoff_base_seconds = retry_backoff_base_seconds
        self._retry_backoff_max_seconds = retry_backoff_max_seconds
        self._rate_limiter = RateLimiter(rate_limit_requests_per_minute, max_concurrent_requests)
        self._client = httpx.AsyncClient(timeout=timeout_seconds)

    def get_provider_name(self) -> str:
        return "openai"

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
        payload = self._build_payload(request, stream=False)
        start = time.perf_counter()
        body, retry_count = await self._post_with_retry(payload)
        latency_ms = (time.perf_counter() - start) * 1000

        try:
            choice = body["choices"][0]
            content = choice["message"]["content"] or ""
            finish_reason = choice.get("finish_reason")
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMProviderError(f"OpenAI returned an unexpected response shape: {exc}") from exc

        return LLMResponse(
            content=content,
            model=body.get("model", self._model),
            usage=self._parse_usage(body.get("usage")),
            finish_reason=finish_reason,
            latency_ms=latency_ms,
            raw_provider_metadata={"id": body.get("id"), "retry_count": retry_count},
        )

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        payload = self._build_payload(request, stream=True)
        payload["stream_options"] = {"include_usage": True}

        headers = self._headers()
        url = f"{self._base_url}/chat/completions"

        async with self._rate_limiter:
            try:
                async with self._client.stream("POST", url, json=payload, headers=headers) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        self._raise_for_status(response)
                    async for chunk in self._parse_sse(response):
                        yield chunk
            except httpx.TimeoutException as exc:
                raise LLMTimeoutError(f"OpenAI timed out after {self._timeout_seconds}s") from exc
            except httpx.HTTPError as exc:
                raise LLMProviderError(f"OpenAI streaming request failed: {exc}") from exc

    async def _parse_sse(self, response: httpx.Response) -> AsyncIterator[LLMChunk]:
        async for line in response.aiter_lines():
            if not line.startswith("data:"):
                continue
            data = line[len("data:") :].strip()
            if data == "[DONE]":
                return
            try:
                event = json.loads(data)
            except ValueError:
                continue

            usage = self._parse_usage(event.get("usage"))
            choices = event.get("choices") or [{}]
            delta = choices[0].get("delta", {}) if choices else {}
            content = delta.get("content") or ""
            finish_reason = choices[0].get("finish_reason") if choices else None
            is_final = finish_reason is not None or usage is not None

            if content or is_final:
                yield LLMChunk(delta=content, is_final=is_final, usage=usage)

    def _build_payload(self, request: LLMRequest, *, stream: bool) -> dict:
        return {
            "model": request.model or self._model,
            "messages": [{"role": m.role, "content": m.content} for m in request.messages],
            "temperature": request.temperature,
            **({"max_tokens": request.max_tokens} if request.max_tokens is not None else {}),
            "stream": stream,
        }

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

    @staticmethod
    def _parse_usage(usage: dict | None) -> LLMUsage | None:
        if not usage:
            return None
        return LLMUsage(
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            total_tokens=usage.get("total_tokens", 0),
        )

    async def _post_with_retry(self, payload: dict) -> tuple[dict, int]:
        url = f"{self._base_url}/chat/completions"
        headers = self._headers()

        for attempt in range(self._max_retries + 1):
            can_retry = attempt < self._max_retries
            response: httpx.Response | None = None

            async with self._rate_limiter:
                try:
                    response = await self._client.post(url, json=payload, headers=headers)
                except httpx.TimeoutException as exc:
                    if not can_retry:
                        raise LLMTimeoutError(f"OpenAI timed out after {self._timeout_seconds}s") from exc
                except httpx.HTTPError as exc:
                    if not can_retry:
                        raise LLMProviderError(f"OpenAI request failed: {exc}") from exc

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
                raise LLMProviderError("OpenAI returned a non-JSON response") from exc

        raise LLMProviderError("OpenAI request failed after exhausting all retries")

    def _raise_for_status(self, response: httpx.Response) -> None:
        try:
            body = response.json()
            message = body.get("error", {}).get("message", response.text)
        except ValueError:
            message = response.text
        raise LLMProviderError(f"OpenAI request failed with {response.status_code}: {message}")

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

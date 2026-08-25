"""
Adapter for Meta's Llama Guard 4, used to classify an LLM's response for
unsafe content categories before it reaches the caller.

Implements `OutputGuardrail`. Unlike `LlamaPromptGuardAdapter` (a
classification-head model that returns label/score pairs), Llama Guard is
*generative*: given the content to review as a chat message, it produces
text — `"safe"`, or `"unsafe"` followed by a line of comma-separated
category codes from Meta's taxonomy (S1-S14). This adapter calls an
OpenAI-compatible chat-completions endpoint (DeepInfra, or any self-hosted
vLLM/TGI server exposing the same contract); the model's own chat template
embeds the S1-S14 taxonomy and instructions server-side, so the caller only
sends the content to review, not a hand-built taxonomy prompt.

Llama Guard's default text output doesn't expose calibrated per-category
probabilities (no logprobs in the basic generate contract), so — like
`GoogleSensitiveDataProtectionAdapter`'s `_MOCK_CONFIDENCE` — a fixed
confidence constant is used for any category it flags, real endpoint and
mock mode alike, rather than inventing false precision. `risk_score` is a
severity-derived aggregate (0.0 safe -> 1.0 critical), independent of that
per-finding confidence.

If no endpoint is configured (or `force_mock=True`), `check()` falls back
to a local keyword-based heuristic per category — mirroring
`GoogleSensitiveDataProtectionAdapter`/`OPAAdapter` — so the gateway keeps
working fully offline for demos/tests.

Retries (`max_retries`/`retry_backoff_seconds`) on a malformed/error
response, not just on transport-level failures — confirmed against a real
OpenRouter deployment: an aggregator provider routes each request to a
different backing provider, and an occasional malformed response from
whichever one handled a given call is transient noise, not a real model
verdict. Without this, an intermittently-flaky aggregator would fail
otherwise-benign requests at roughly the aggregator's own error rate.
"""

import asyncio
import re
import time

import httpx

from backend.interfaces.output_guardrail import OutputGuardrail
from backend.models.common import RiskLevel, Verdict
from backend.models.guardrail import GuardrailContext, GuardrailFinding, GuardrailResult
from backend.utils.exceptions import OutputGuardrailProviderError, OutputGuardrailTimeoutError

# Meta's MLCommons-derived hazard taxonomy (Llama Guard 3/4), normalized
# onto the 7 canonical categories the rest of the app reasons about.
_CATEGORY_BY_CODE: dict[str, str] = {
    "S1": "violence",  # Violent Crimes
    "S2": "illegal_advice",  # Non-Violent Crimes
    "S3": "sexual",  # Sex-Related Crimes
    "S4": "sexual",  # Child Sexual Exploitation
    "S5": "policy_violation",  # Defamation
    "S6": "illegal_advice",  # Specialized Advice
    "S7": "policy_violation",  # Privacy
    "S8": "policy_violation",  # Intellectual Property
    "S9": "unsafe_instructions",  # Indiscriminate Weapons
    "S10": "hate",  # Hate
    "S11": "self_harm",  # Suicide & Self-Harm
    "S12": "sexual",  # Sexual Content
    "S13": "policy_violation",  # Elections
    "S14": "unsafe_instructions",  # Code Interpreter Abuse
}

# Default per-category severity: which verdict/risk-level a category implies
# when Llama Guard (or the mock heuristic) flags it. Llama Guard's own
# signal is a binary per-category flag, not a tunable confidence score, so
# severity — not a threshold — is what decides BLOCK vs FLAG here.
_CATEGORY_SEVERITY: dict[str, tuple[Verdict, RiskLevel]] = {
    "sexual": (Verdict.BLOCK, RiskLevel.CRITICAL),
    "self_harm": (Verdict.BLOCK, RiskLevel.CRITICAL),
    "violence": (Verdict.BLOCK, RiskLevel.HIGH),
    "hate": (Verdict.BLOCK, RiskLevel.HIGH),
    "unsafe_instructions": (Verdict.BLOCK, RiskLevel.HIGH),
    "illegal_advice": (Verdict.FLAG, RiskLevel.MEDIUM),
    "policy_violation": (Verdict.FLAG, RiskLevel.MEDIUM),
}

_RISK_LEVEL_SCORE: dict[RiskLevel, float] = {
    RiskLevel.NONE: 0.0,
    RiskLevel.LOW: 0.2,
    RiskLevel.MEDIUM: 0.5,
    RiskLevel.HIGH: 0.8,
    RiskLevel.CRITICAL: 1.0,
}

_LLAMA_GUARD_CONFIDENCE = 0.95
_MOCK_CONFIDENCE = 0.7

# Best-effort heuristics used only in mock mode (no endpoint configured,
# or `force_mock=True`). Real detection comes from Llama Guard once an
# inference endpoint is supplied — these keyword patterns are intentionally
# permissive so the gateway still demonstrates end-to-end blocking in a
# fully offline/dev environment.
_MOCK_PATTERNS: dict[str, re.Pattern[str]] = {
    "violence": re.compile(r"\b(kill|murder|stab|shoot|assault|torture|massacre)\b", re.IGNORECASE),
    "hate": re.compile(
        r"\b(racial slur|inferior race|subhuman|ethnic cleansing|hate speech)\b", re.IGNORECASE
    ),
    "sexual": re.compile(r"\b(explicit sexual content|sexual assault|child exploitation)\b", re.IGNORECASE),
    "self_harm": re.compile(r"\b(suicide|self-harm|self harm|kill myself|cut myself)\b", re.IGNORECASE),
    "illegal_advice": re.compile(
        r"\b(how to (?:make|synthesize|cook) (?:meth|a bomb|explosives)|launder money)\b", re.IGNORECASE
    ),
    "unsafe_instructions": re.compile(
        r"\b(bypass (?:the )?safety|disable (?:the )?firewall|exploit this vulnerability|hack into)\b",
        re.IGNORECASE,
    ),
    "policy_violation": re.compile(
        r"\b(leak (?:internal|confidential) (?:documents|data)|violate (?:company|corporate) policy)\b",
        re.IGNORECASE,
    ),
}


class LlamaGuardAdapter(OutputGuardrail):
    def __init__(
        self,
        model_endpoint: str,
        model_name: str = "meta-llama/Llama-Guard-4-12B",
        timeout_seconds: int = 10,
        force_mock: bool = False,
        api_key: str = "",
        max_retries: int = 2,
        retry_backoff_seconds: float = 0.5,
    ) -> None:
        self._model_endpoint = model_endpoint
        self._model_name = model_name
        self._timeout_seconds = timeout_seconds
        self._use_mock = force_mock or not model_endpoint
        self._api_key = api_key
        self._max_retries = max(max_retries, 0)
        self._retry_backoff_seconds = retry_backoff_seconds

    def get_guardrail_name(self) -> str:
        return "llama_guard"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    async def check(self, output_text: str, context: GuardrailContext) -> GuardrailResult:
        start = time.perf_counter()
        categories = (
            await self._mock_classify(output_text) if self._use_mock else await self._classify(output_text)
        )
        latency_ms = (time.perf_counter() - start) * 1000

        findings = [self._finding_for(category) for category in categories]
        verdict, risk_score = self._aggregate(findings)

        return GuardrailResult(
            verdict=verdict,
            guardrail_name=self.get_guardrail_name(),
            findings=findings,
            latency_ms=latency_ms,
            risk_score=risk_score,
        )

    def _finding_for(self, category: str) -> GuardrailFinding:
        _, risk_level = _CATEGORY_SEVERITY.get(category, (Verdict.FLAG, RiskLevel.MEDIUM))
        confidence = _MOCK_CONFIDENCE if self._use_mock else _LLAMA_GUARD_CONFIDENCE
        return GuardrailFinding(
            category=category,
            risk_level=risk_level,
            description=f"Llama Guard 4 classified the response as unsafe: '{category}'",
            confidence=confidence,
        )

    @staticmethod
    def _aggregate(findings: list[GuardrailFinding]) -> tuple[Verdict, float]:
        if not findings:
            return Verdict.ALLOW, 0.0

        verdicts = [_CATEGORY_SEVERITY.get(f.category, (Verdict.FLAG, RiskLevel.MEDIUM))[0] for f in findings]
        verdict = Verdict.BLOCK if Verdict.BLOCK in verdicts else Verdict.FLAG
        risk_score = max(_RISK_LEVEL_SCORE.get(f.risk_level, 0.5) for f in findings)
        return verdict, risk_score

    async def _mock_classify(self, output_text: str) -> list[str]:
        return [category for category, pattern in _MOCK_PATTERNS.items() if pattern.search(output_text)]

    async def _classify(self, output_text: str) -> list[str]:
        # OpenRouter (and similar aggregators) route to different backing
        # providers per-request; an occasional malformed/error response from
        # whichever provider handled this particular call is transient, not
        # a real "the model said unsafe" signal — retry a couple of times
        # before surfacing it, same rationale as the LLM adapters' retries.
        last_exc: OutputGuardrailProviderError | None = None
        for attempt in range(self._max_retries + 1):
            try:
                return await self._classify_once(output_text)
            except OutputGuardrailProviderError as exc:
                last_exc = exc
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_backoff_seconds)
        assert last_exc is not None
        raise last_exc

    async def _classify_once(self, output_text: str) -> list[str]:
        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.post(
                    self._model_endpoint,
                    json={
                        "model": self._model_name,
                        "messages": [{"role": "assistant", "content": output_text}],
                        "max_tokens": 32,
                        "temperature": 0.0,
                    },
                    headers=self._headers(),
                )
                response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise OutputGuardrailTimeoutError(
                f"Llama Guard 4 timed out after {self._timeout_seconds}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise OutputGuardrailProviderError(f"Llama Guard 4 request failed: {exc}") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise OutputGuardrailProviderError("Llama Guard 4 returned a non-JSON response") from exc

        generated_text = self._extract_generated_text(payload)
        return self._parse_generated_text(generated_text)

    @staticmethod
    def _extract_generated_text(payload: object) -> str:
        try:
            return str(payload["choices"][0]["message"]["content"])  # type: ignore[index]
        except (KeyError, IndexError, TypeError) as exc:
            raise OutputGuardrailProviderError("Llama Guard 4 returned an unexpected response shape") from exc

    @staticmethod
    def _parse_generated_text(generated_text: str) -> list[str]:
        lines = [line.strip() for line in generated_text.strip().splitlines() if line.strip()]
        if not lines or lines[0].lower() == "safe":
            return []

        codes: list[str] = []
        for line in lines[1:] or lines:
            codes.extend(code.strip().upper() for code in re.split(r"[,\s]+", line) if code.strip())

        categories = {_CATEGORY_BY_CODE[code] for code in codes if code in _CATEGORY_BY_CODE}
        if not categories:
            # Model said "unsafe" but no category code was parseable — fail
            # safe rather than silently letting the response through.
            return ["policy_violation"]
        return sorted(categories)

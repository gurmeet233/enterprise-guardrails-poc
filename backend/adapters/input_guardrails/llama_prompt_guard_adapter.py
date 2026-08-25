"""
Adapter for Meta's Llama Prompt Guard 2, used to screen inbound user prompts
for jailbreak/prompt-injection attempts before they reach the LLM.

Implements `InputGuardrail`. Calls a HuggingFace-style text-classification
inference endpoint — Hugging Face's own free Inference API
(`https://router.huggingface.co/hf-inference/models/{model}`), or the
local self-hosted server (`local-prompt-guard/`), or any other endpoint
speaking the same `{"inputs": text}` -> `[{"label", "score"}]` contract —
and maps its label/score output onto the shared `GuardrailResult` contract
via two configurable confidence thresholds.

(An OpenAI-compatible chat-completions variant of this adapter existed
briefly for Groq — dropped once Groq was no longer the target; this is
also the model's *native* contract, a classification head, not a chat
model, so this is the more correct shape regardless.)
"""

import time

import httpx

from backend.interfaces.input_guardrail import InputGuardrail
from backend.models.common import RiskLevel, Verdict
from backend.models.guardrail import GuardrailContext, GuardrailFinding, GuardrailResult
from backend.utils.exceptions import InputGuardrailProviderError, InputGuardrailTimeoutError

# Labels Prompt Guard model variants have shipped under, normalized to a
# stable category name for findings/audit. Anything not listed here that
# isn't a benign label still falls back to "malicious_instruction".
_CATEGORY_BY_LABEL = {
    "BENIGN": None,
    "LABEL_0": None,
    "SAFE": None,
    "INJECTION": "prompt_injection",
    "JAILBREAK": "jailbreak",
    "MALICIOUS": "malicious_instruction",
    "LABEL_1": "malicious_instruction",
}


class LlamaPromptGuardAdapter(InputGuardrail):
    def __init__(
        self,
        model_endpoint: str,
        model_name: str = "meta-llama/Llama-Prompt-Guard-2-86M",
        timeout_seconds: int = 10,
        block_threshold: float = 0.75,
        flag_threshold: float = 0.4,
        api_key: str = "",
    ) -> None:
        self._model_endpoint = model_endpoint
        self._model_name = model_name
        self._timeout_seconds = timeout_seconds
        self._block_threshold = block_threshold
        self._flag_threshold = flag_threshold
        self._api_key = api_key

    async def check(self, input_text: str, context: GuardrailContext) -> GuardrailResult:
        start = time.perf_counter()
        predictions = await self._classify(input_text)
        latency_ms = (time.perf_counter() - start) * 1000

        category, confidence = self._top_unsafe_prediction(predictions)
        verdict, risk_level = self._decide(category, confidence)

        findings: list[GuardrailFinding] = []
        if category is not None:
            findings.append(
                GuardrailFinding(
                    category=category,
                    risk_level=risk_level,
                    description=f"Llama Prompt Guard 2 classified the prompt as '{category}'",
                    confidence=confidence,
                )
            )

        return GuardrailResult(
            verdict=verdict,
            guardrail_name=self.get_guardrail_name(),
            findings=findings,
            latency_ms=latency_ms,
        )

    def get_guardrail_name(self) -> str:
        return "llama_prompt_guard"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    async def _classify(self, input_text: str) -> list[dict]:
        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.post(
                    self._model_endpoint,
                    json={"inputs": input_text, "model": self._model_name},
                    headers=self._headers(),
                )
                response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise InputGuardrailTimeoutError(
                f"Llama Prompt Guard 2 timed out after {self._timeout_seconds}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise InputGuardrailProviderError(f"Llama Prompt Guard 2 request failed: {exc}") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise InputGuardrailProviderError("Llama Prompt Guard 2 returned a non-JSON response") from exc

        return self._normalize_predictions(payload)

    @staticmethod
    def _normalize_predictions(payload: object) -> list[dict]:
        # HuggingFace text-classification inference sometimes wraps the
        # per-label list in an extra list (batch dimension of size 1) —
        # confirmed against the real HF Inference API, which returns exactly
        # this shape: [[{"label": "LABEL_1", "score": 0.999...}, ...]].
        if isinstance(payload, list) and payload and isinstance(payload[0], list):
            payload = payload[0]
        if not isinstance(payload, list) or not all(isinstance(item, dict) for item in payload):
            raise InputGuardrailProviderError("Llama Prompt Guard 2 returned an unexpected response shape")
        return payload

    @staticmethod
    def _top_unsafe_prediction(predictions: list[dict]) -> tuple[str | None, float]:
        # A real endpoint returns a full probability distribution across
        # every label, benign included (e.g. [{"BENIGN": 0.9996}, {"LABEL_1":
        # 0.0003}]) — the model's actual top prediction is whichever label
        # scores highest overall, not "the highest-scoring label that
        # happens to be unsafe" (that used to attach a spurious
        # near-zero-confidence "malicious_instruction" finding to every
        # single benign classification, confirmed against the real HF
        # Inference API). Comparing across *all* labels first, then mapping
        # only the winner to a category, is what makes BENIGN winning
        # correctly produce no finding at all.
        best_label = ""
        best_score = -1.0
        for prediction in predictions:
            label = str(prediction.get("label", "")).upper()
            score = float(prediction.get("score", 0.0))
            if score > best_score:
                best_label = label
                best_score = score
        category = _CATEGORY_BY_LABEL.get(best_label, "malicious_instruction" if best_label else None)
        return category, best_score

    def _decide(self, category: str | None, confidence: float) -> tuple[Verdict, RiskLevel]:
        if category is None:
            return Verdict.ALLOW, RiskLevel.NONE
        if confidence >= self._block_threshold:
            return Verdict.BLOCK, RiskLevel.CRITICAL if confidence >= 0.9 else RiskLevel.HIGH
        if confidence >= self._flag_threshold:
            return Verdict.FLAG, RiskLevel.MEDIUM
        return Verdict.ALLOW, RiskLevel.LOW

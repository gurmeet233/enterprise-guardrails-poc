"""`LLMService` — exposes LLM completion as a standalone, audited capability.

Mirrors `PolicyService`/`GuardrailService`/`PIIService`: the adapter stays a
pure vendor-calling client, and this service is the layer that records a
`GuardrailAuditLogRecord` for every call. `stage="llm"` isn't a guardrail
*decision* in the same sense as input/output/policy/pii, but "audit every
request" applies here too, so the same table/shape is reused rather than
introducing a parallel audit mechanism: `verdict` is `allow` when OpenAI
returned a usable completion and `block` when the call failed outright
(timeout, provider error) — i.e. whether a reply successfully reached the
rest of the pipeline, not a content judgement.

Also the integration point for Langfuse LLM-call tracing (`generate()`
only — `stream()` isn't exercised anywhere in this codebase yet) and
Prometheus token/latency/verdict metrics.
"""

import time
from collections.abc import AsyncIterator

from backend.interfaces.llm_provider import LLMProvider
from backend.models.common import Verdict
from backend.models.guardrail import GuardrailContext
from backend.models.llm import LLMChunk, LLMRequest, LLMResponse, LLMUsage
from backend.observability.langfuse_tracer import LangfuseTracer
from backend.observability.metrics import LLM_TOKENS_TOTAL
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.services.guardrail_stage_recorder import GuardrailStageRecorder
from backend.utils.exceptions import EAGGError


class LLMService(GuardrailStageRecorder):
    def __init__(
        self,
        llm_provider: LLMProvider,
        audit_log_repository: GuardrailAuditLogRepository,
        langfuse_tracer: LangfuseTracer | None = None,
    ) -> None:
        self._llm_provider = llm_provider
        self._audit_log_repository = audit_log_repository
        self._langfuse_tracer = langfuse_tracer

    async def generate(self, request: LLMRequest, context: GuardrailContext) -> LLMResponse:
        start = time.perf_counter()
        try:
            response = await self._llm_provider.generate(request)
        except EAGGError as exc:
            self._record(context=context, verdict=Verdict.BLOCK, error=exc)
            if self._langfuse_tracer is not None:
                self._langfuse_tracer.trace_generation(
                    name="generate-response",
                    model=self._llm_provider.get_model_info().model_name,
                    input_messages=[m.model_dump() for m in request.messages],
                    output=None,
                    usage_details=None,
                    level="ERROR",
                    status_message=exc.message,
                    metadata={"request_id": context.request_id, "conversation_id": context.conversation_id},
                )
            raise

        self._record(context=context, verdict=Verdict.ALLOW, response=response)
        if self._langfuse_tracer is not None:
            self._langfuse_tracer.trace_generation(
                name="generate-response",
                model=response.model,
                input_messages=[m.model_dump() for m in request.messages],
                output=response.content,
                usage_details=(
                    {
                        "input": response.usage.prompt_tokens,
                        "output": response.usage.completion_tokens,
                        "total": response.usage.total_tokens,
                    }
                    if response.usage
                    else None
                ),
                metadata={
                    "request_id": context.request_id,
                    "conversation_id": context.conversation_id,
                    "latency_ms": (time.perf_counter() - start) * 1000,
                },
            )
        return response

    async def stream(self, request: LLMRequest, context: GuardrailContext) -> AsyncIterator[LLMChunk]:
        usage: LLMUsage | None = None
        try:
            async for chunk in self._llm_provider.stream(request):
                if chunk.usage is not None:
                    usage = chunk.usage
                yield chunk
        except EAGGError as exc:
            self._record(context=context, verdict=Verdict.BLOCK, error=exc)
            raise
        else:
            self._record(context=context, verdict=Verdict.ALLOW, usage=usage)

    def _record(
        self,
        *,
        context: GuardrailContext,
        verdict: Verdict,
        response: LLMResponse | None = None,
        usage: LLMUsage | None = None,
        error: EAGGError | None = None,
    ) -> None:
        usage = usage or (response.usage if response else None)
        model = response.model if response else self._llm_provider.get_model_info().model_name
        provider_name = self._llm_provider.get_provider_name()
        latency_ms = response.latency_ms if response else None

        details: dict = {
            "model": model,
            "finish_reason": response.finish_reason if response else None,
            "latency_ms": latency_ms,
            "usage": usage.model_dump() if usage else None,
            "retry_count": response.raw_provider_metadata.get("retry_count") if response else None,
        }
        if error is not None:
            details["error_code"] = error.error_code
            details["error_message"] = error.message

        if usage:
            LLM_TOKENS_TOTAL.labels(model=model, token_type="prompt").inc(usage.prompt_tokens)
            LLM_TOKENS_TOTAL.labels(model=model, token_type="completion").inc(usage.completion_tokens)
            LLM_TOKENS_TOTAL.labels(model=model, token_type="total").inc(usage.total_tokens)

        self._record_stage(
            stage="llm",
            provider_name=provider_name,
            verdict=verdict.value,
            latency_ms=latency_ms,
            details=details,
            context=context,
        )

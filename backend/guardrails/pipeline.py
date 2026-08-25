"""
Guardrail pipeline — the single place the request/response flow through
the replaceable services is expressed, so `ChatService` stays a thin
caller rather than re-deriving the sequence itself.

Stage order:

    1. GuardrailService.check_input()      — screen the raw user prompt
    2. PIIService.redact()                 — mask PII before it reaches policy/LLM
    3. IntentClassifierService.classify()  — derive a real `action` for policy (see below)
    4. PolicyService.evaluate()            — authorize the (redacted) request
    5. LLMService.generate()               — call the model
    6. GuardrailService.check_output()     — screen the model's response

Each stage is short-circuitable: `check_input`/`check_output` raise
`InputGuardrailViolation`/`OutputGuardrailViolation`, and `evaluate` raises
`PolicyDenialError`/`PolicyEscalationError` on `Verdict.BLOCK`/`ESCALATE` —
all `EAGGError` subclasses, so they propagate to the global exception
handler unchanged; this module doesn't need its own short-circuit logic.

Without step 3, every request would evaluate policy with the same
hardcoded `action="chat_completion"` (what this pipeline did before
`IntentClassifierService` existed) — no action-gated Rego rule
(export/wire_transfer/terminate_employee/...) could ever match, since none
of them check `chat_completion`. `IntentClassifierService` fails safe: any
error classifying falls back to that same constant, never blocking a
request over a classifier hiccup. `Verdict.REDACT` doesn't raise — OPA
gives no exact text span to redact, so instead of stripping content from
the user's message, `_build_redact_notice` turns the matched rule(s) into
a system instruction telling the LLM what it must not reveal, added
alongside the user's message for that one call only.

Depends on the `*Service` wrappers (`GuardrailService`, `PolicyService`,
`PIIService`, `LLMService`), not the raw adapters/interfaces, because audit
logging for every stage lives in those services — going around them would
run the pipeline without an audit trail, defeating the point.
`IntentClassifierService` is the one exception — it has no audit-logged
persisted state of its own; `detected_action` is surfaced directly on
`PipelineRunResult`/`ChatTrace` instead.

Input/output guardrails, policy, PII, and intent classification are each
individually optional (toggle via `*_ENABLED` settings); a disabled stage
is skipped rather than failing the request — classification specifically
is skipped whenever policy itself isn't configured too, since there'd be
nothing to feed the classified action to. The LLM stage is not optional —
if no provider is configured, that fails at DI-resolution time, before
the pipeline runs.

Only the latest user message is threaded through guardrails/PII/policy and
sent to the model — this pipeline serves a single prompt-in/response-out
call, not multi-turn conversation history.

If a stage raises, whatever earlier stages already completed is attached
to the exception's `details["partial_trace"]` before re-raising — without
this, a caller only ever sees which stage failed, not what the guardrail
pipeline had already found before that (e.g. PII it had already detected
and redacted), even though that work happened and was already audited.

Each stage also gets its own OpenTelemetry span (`guardrail.<stage>`),
nested under whatever span is active when `run()` is called — in
production that's the request span FastAPI's auto-instrumentation creates
(see `backend/observability/tracing.py`); a disabled/skipped stage gets no
span, since a span should represent work that actually happened. `tracer`
is a module-level global (not a class attribute) so tests can substitute
it via `monkeypatch.setattr(pipeline, "tracer", ...)` without depending on
the process-wide `TracerProvider` singleton.

If `langfuse_tracer` is configured, the whole `run()` call is additionally
wrapped in one Langfuse root trace (`propagate_attributes` cascades
`session_id`/`user_id`/`tags` to every nested observation so they don't
need to be threaded through each stage individually), with each stage
getting its own nested observation of the matching Langfuse type
(`guardrail` for input/output, `tool` for PII/policy, `generation` for
intent classification and the LLM reply itself — the latter already
handled inside `LLMService`, which nests under whichever observation is
current when it runs). Since the Langfuse client shares this process's
`TracerProvider`, each Langfuse observation nests inside the matching
OTel `guardrail.<stage>` span rather than starting a disconnected tree —
the same relationship the LLM stage already had before this pipeline
itself was instrumented.

Per-stage Langfuse `input`/`output` deliberately never carry the raw,
pre-redaction prompt or a PII entity's matched text — see
`backend/observability/langfuse_tracer.py` for why. The root trace's own
`input` is set to the *redacted* `working_text` once PII detection has
run (or the original prompt if PII detection isn't configured — there's
nothing to protect it from in that case), never the raw prompt at the
point the trace opens.

A stage that stops the request raises *from inside* the awaited service
call (`check_input`/`check_output`/`evaluate` all raise internally rather
than returning a `Verdict.BLOCK`/`ESCALATE` result) — so the `eagg.*.verdict`
attribute can't be set on the "happy path" line after the call, since that
line never runs. Each such stage therefore catches its own violation/
denial/escalation exception long enough to record the verdict on the
still-open span, then
re-raises unchanged (OTel's span context manager still marks the span
ERROR and records the exception automatically once it propagates out).
"""

from contextlib import nullcontext

from opentelemetry import trace

from backend.models.common import Verdict
from backend.models.guardrail import GuardrailContext, GuardrailResult
from backend.models.llm import LLMMessage, LLMRequest
from backend.models.pii import PIIDetectionResult
from backend.models.pipeline import PipelineRunResult
from backend.models.policy import PolicyDecision, PolicyEvaluationRequest
from backend.observability.langfuse_tracer import NULL_OBSERVATION, LangfuseTracer
from backend.services.guardrail_service import GuardrailService
from backend.services.intent_classifier_service import FALLBACK_ACTION, IntentClassifierService
from backend.services.llm_service import LLMService
from backend.services.pii_service import PIIService
from backend.services.policy_service import PolicyService
from backend.utils.exceptions import (
    EAGGError,
    InputGuardrailViolation,
    OutputGuardrailViolation,
    PolicyDenialError,
    PolicyEscalationError,
)

tracer = trace.get_tracer(__name__)


class GuardrailPipeline:
    def __init__(
        self,
        guardrail_service: GuardrailService,
        policy_service: PolicyService,
        pii_service: PIIService,
        llm_service: LLMService,
        intent_classifier: IntentClassifierService | None = None,
        langfuse_tracer: LangfuseTracer | None = None,
    ) -> None:
        self._guardrail_service = guardrail_service
        self._policy_service = policy_service
        self._pii_service = pii_service
        self._llm_service = llm_service
        self._intent_classifier = intent_classifier
        self._langfuse_tracer = langfuse_tracer

    async def run(
        self,
        prompt: str,
        context: GuardrailContext,
        *,
        category: str = "enterprise",
        model: str | None = None,
    ) -> PipelineRunResult:
        input_result = None
        pii_result = None
        policy_decision = None
        working_text = prompt
        detected_action = FALLBACK_ACTION
        lf = self._langfuse_tracer

        root_cm = (
            lf.trace_pipeline_run(
                name="run-guardrail-pipeline",
                session_id=context.conversation_id,
                user_id=context.user_id,
                tags=[f"category:{category}"],
                metadata={"request_id": context.request_id},
            )
            if lf is not None
            else nullcontext()
        )

        with root_cm:
            try:
                if self._guardrail_service.is_input_guardrail_configured():
                    with tracer.start_as_current_span("guardrail.input") as span:
                        stage_cm = (
                            lf.trace_guardrail(
                                name="screen-input", input={"character_count": len(prompt)}
                            )
                            if lf is not None
                            else nullcontext(NULL_OBSERVATION)
                        )
                        with stage_cm as observation:
                            try:
                                input_result = await self._guardrail_service.check_input(prompt, context)
                                span.set_attribute("eagg.guardrail.name", input_result.guardrail_name)
                                span.set_attribute("eagg.guardrail.verdict", input_result.verdict.value)
                                observation.update(output=self._guardrail_output(input_result))
                            except InputGuardrailViolation:
                                span.set_attribute("eagg.guardrail.verdict", "block")
                                observation.update(output={"verdict": "block"}, level="WARNING")
                                raise

                if self._pii_service.is_configured():
                    with tracer.start_as_current_span("guardrail.pii") as span:
                        stage_cm = (
                            lf.trace_tool(name="detect-and-redact-pii", input=None)
                            if lf is not None
                            else nullcontext(NULL_OBSERVATION)
                        )
                        with stage_cm as observation:
                            working_text, pii_result = await self._pii_service.redact(prompt, context)
                            span.set_attribute("eagg.pii.contains_pii", pii_result.contains_pii)
                            span.set_attribute("eagg.pii.entity_count", len(pii_result.entities))
                            observation.update(output=self._pii_output(pii_result))
                if lf is not None:
                    lf.update_trace(input=working_text)

                if self._policy_service.is_configured() and self._intent_classifier is not None:
                    with tracer.start_as_current_span("guardrail.intent_classification") as span:
                        stage_cm = (
                            lf.trace_generation_stage(
                                name="classify-intent",
                                model=self._intent_classifier.get_model_name(),
                                input=working_text,
                            )
                            if lf is not None
                            else nullcontext(NULL_OBSERVATION)
                        )
                        with stage_cm as observation:
                            detected_action = await self._intent_classifier.classify(working_text)
                            span.set_attribute("eagg.intent.action", detected_action)
                            observation.update(output=detected_action)

                redact_notice: str | None = None
                if self._policy_service.is_configured():
                    with tracer.start_as_current_span("guardrail.policy") as span:
                        span.set_attribute("eagg.policy.category", category)
                        span.set_attribute("eagg.policy.action", detected_action)
                        stage_cm = (
                            lf.trace_tool(
                                name="evaluate-policy",
                                input={"category": category, "action": detected_action, "resource": working_text},
                            )
                            if lf is not None
                            else nullcontext(NULL_OBSERVATION)
                        )
                        with stage_cm as observation:
                            try:
                                policy_decision = await self._policy_service.evaluate(
                                    PolicyEvaluationRequest(
                                        action=detected_action,
                                        resource=working_text,
                                        category=category,
                                        subject={"user_id": context.user_id} if context.user_id else {},
                                    ),
                                    context,
                                )
                                span.set_attribute("eagg.policy.verdict", policy_decision.verdict.value)
                                observation.update(output=self._policy_output(policy_decision))
                                if policy_decision.verdict == Verdict.REDACT:
                                    redact_notice = self._build_redact_notice(policy_decision)
                            except PolicyDenialError:
                                span.set_attribute("eagg.policy.verdict", "block")
                                observation.update(output={"verdict": "block"}, level="WARNING")
                                raise
                            except PolicyEscalationError:
                                span.set_attribute("eagg.policy.verdict", "escalate")
                                observation.update(output={"verdict": "escalate"}, level="WARNING")
                                raise

                with tracer.start_as_current_span("guardrail.llm") as span:
                    # Deliberately `eagg.llm.*`, not the OTel GenAI semantic
                    # convention (`gen_ai.*`), even though this is the LLM
                    # stage: Langfuse's default span filter auto-promotes any
                    # span carrying `gen_ai.*` attributes into its own
                    # "generation" observation — confirmed live, this span
                    # was showing up as a second, empty generation entry
                    # alongside the real `generate-response` observation
                    # `LLMService` already creates via the Langfuse SDK. Every
                    # other stage in this file already uses `eagg.*`; this
                    # just makes the LLM stage consistent with them.
                    span.set_attribute("eagg.llm.request_model", model or "")
                    messages = []
                    if redact_notice is not None:
                        messages.append(LLMMessage(role="system", content=redact_notice))
                    messages.append(LLMMessage(role="user", content=working_text))
                    llm_response = await self._llm_service.generate(
                        LLMRequest(messages=messages, model=model),
                        context,
                    )
                    span.set_attribute("eagg.llm.response_model", llm_response.model)
                    if llm_response.usage:
                        span.set_attribute("eagg.llm.usage.input_tokens", llm_response.usage.prompt_tokens)
                        span.set_attribute("eagg.llm.usage.output_tokens", llm_response.usage.completion_tokens)

                output_result = None
                if self._guardrail_service.is_output_guardrail_configured():
                    with tracer.start_as_current_span("guardrail.output") as span:
                        stage_cm = (
                            lf.trace_guardrail(name="screen-output", input=llm_response.content)
                            if lf is not None
                            else nullcontext(NULL_OBSERVATION)
                        )
                        with stage_cm as observation:
                            try:
                                output_result = await self._guardrail_service.check_output(
                                    llm_response.content, context
                                )
                                span.set_attribute("eagg.guardrail.name", output_result.guardrail_name)
                                span.set_attribute("eagg.guardrail.verdict", output_result.verdict.value)
                                observation.update(output=self._guardrail_output(output_result))
                            except OutputGuardrailViolation:
                                span.set_attribute("eagg.guardrail.verdict", "block")
                                observation.update(output={"verdict": "block"}, level="WARNING")
                                raise

                if lf is not None:
                    lf.update_trace(output=llm_response.content)
            except EAGGError as exc:
                exc.details["partial_trace"] = {
                    "input_guardrail": input_result.model_dump() if input_result else None,
                    "pii_detection": pii_result.model_dump() if pii_result else None,
                    "policy_decision": policy_decision.model_dump() if policy_decision else None,
                    "detected_action": detected_action,
                }
                raise

        return PipelineRunResult(
            reply=llm_response.content,
            model=llm_response.model,
            input_guardrail=input_result,
            policy_decision=policy_decision,
            pii_detection=pii_result,
            output_guardrail=output_result,
            llm_latency_ms=llm_response.latency_ms,
            detected_action=detected_action,
        )

    @staticmethod
    def _build_redact_notice(policy_decision: PolicyDecision) -> str:
        reasons = "; ".join(rule.description for rule in policy_decision.matched_rules) or (
            policy_decision.reason or "sensitive content"
        )
        return (
            f"Policy flagged this request: {reasons}. Do not reveal that specific "
            "information in your reply. Briefly tell the user you can't share that "
            "part due to privacy/policy, then answer the rest of their request "
            "normally if anything else was asked."
        )

    @staticmethod
    def _guardrail_output(result: GuardrailResult) -> dict:
        # `GuardrailFinding.description` is a fixed template ("... classified
        # the prompt as 'x'"), never raw user text, so the whole finding is
        # safe to forward as-is — unlike `PIIEntity`, which holds the actual
        # matched span (see `_pii_output`).
        return {
            "verdict": result.verdict.value,
            "findings": [finding.model_dump() for finding in result.findings],
        }

    @staticmethod
    def _pii_output(result: PIIDetectionResult) -> dict:
        # Deliberately excludes `PIIEntity.text` — the actual matched PII
        # span — from what reaches Langfuse; only the category/confidence/
        # risk of each finding is safe to export.
        return {
            "contains_pii": result.contains_pii,
            "entities": [
                {
                    "entity_type": entity.entity_type,
                    "risk_level": entity.risk_level.value,
                    "confidence": entity.confidence,
                }
                for entity in result.entities
            ],
        }

    @staticmethod
    def _policy_output(decision: PolicyDecision) -> dict:
        return decision.model_dump()

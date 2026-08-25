"""`GuardrailService` — exposes input/output guardrail checks as a standalone capability."""

from backend.interfaces.input_guardrail import InputGuardrail
from backend.interfaces.output_guardrail import OutputGuardrail
from backend.models.common import Verdict
from backend.models.guardrail import GuardrailContext, GuardrailResult
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.services.guardrail_stage_recorder import GuardrailStageRecorder
from backend.utils.exceptions import (
    AdapterNotConfiguredError,
    InputGuardrailViolation,
    OutputGuardrailViolation,
)


class GuardrailService(GuardrailStageRecorder):
    def __init__(
        self,
        input_guardrail: InputGuardrail | None,
        output_guardrail: OutputGuardrail | None,
        audit_log_repository: GuardrailAuditLogRepository,
    ) -> None:
        self._input_guardrail = input_guardrail
        self._output_guardrail = output_guardrail
        self._audit_log_repository = audit_log_repository

    async def check_input(self, text: str, context: GuardrailContext) -> GuardrailResult:
        guardrail = self._require_input_guardrail()

        result = await guardrail.check(text, context)
        self._record_decision(stage="input", result=result, context=context)

        if result.verdict == Verdict.BLOCK:
            raise InputGuardrailViolation(
                "Prompt blocked by input guardrail",
                details={
                    "guardrail": result.guardrail_name,
                    "findings": [finding.model_dump() for finding in result.findings],
                },
            )
        return result

    def is_input_guardrail_configured(self) -> bool:
        return self._input_guardrail is not None

    def is_output_guardrail_configured(self) -> bool:
        return self._output_guardrail is not None

    async def check_output(self, text: str, context: GuardrailContext) -> GuardrailResult:
        guardrail = self._require_output_guardrail()

        result = await guardrail.check(text, context)
        self._record_decision(stage="output", result=result, context=context)

        if result.verdict == Verdict.BLOCK:
            raise OutputGuardrailViolation(
                "Response blocked by output guardrail",
                details={
                    "guardrail": result.guardrail_name,
                    "findings": [finding.model_dump() for finding in result.findings],
                },
            )
        return result

    def _require_input_guardrail(self) -> InputGuardrail:
        if self._input_guardrail is None:
            raise AdapterNotConfiguredError("No InputGuardrail adapter is configured")
        return self._input_guardrail

    def _require_output_guardrail(self) -> OutputGuardrail:
        if self._output_guardrail is None:
            raise AdapterNotConfiguredError("No OutputGuardrail adapter is configured")
        return self._output_guardrail

    def _record_decision(self, *, stage: str, result: GuardrailResult, context: GuardrailContext) -> None:
        self._record_stage(
            stage=stage,
            provider_name=result.guardrail_name,
            verdict=result.verdict.value,
            latency_ms=result.latency_ms,
            details={
                "findings": [finding.model_dump() for finding in result.findings],
                "latency_ms": result.latency_ms,
                "risk_score": result.risk_score,
            },
            context=context,
        )

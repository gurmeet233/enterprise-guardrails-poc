"""`PIIService` — exposes PII/PHI detection and redaction as a standalone capability."""

import time

from backend.interfaces.pii_detector import PIIDetector
from backend.models.common import Verdict
from backend.models.guardrail import GuardrailContext
from backend.models.pii import PIIDetectionResult
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.services.guardrail_stage_recorder import GuardrailStageRecorder
from backend.utils.exceptions import AdapterNotConfiguredError


class PIIService(GuardrailStageRecorder):
    def __init__(
        self,
        pii_detector: PIIDetector | None,
        audit_log_repository: GuardrailAuditLogRepository,
    ) -> None:
        self._pii_detector = pii_detector
        self._audit_log_repository = audit_log_repository

    def is_configured(self) -> bool:
        return self._pii_detector is not None

    async def scan(self, text: str, context: GuardrailContext) -> PIIDetectionResult:
        detector = self._require_detector()
        result = await self._detect_timed(detector, text)
        self._record_decision(result=result, context=context)
        return result

    async def redact(self, text: str, context: GuardrailContext) -> tuple[str, PIIDetectionResult]:
        detector = self._require_detector()
        result = await self._detect_timed(detector, text)
        self._record_decision(result=result, context=context)
        redacted_text = await detector.redact(text, result.entities)
        return redacted_text, result

    async def _detect_timed(self, detector: PIIDetector, text: str) -> PIIDetectionResult:
        start = time.perf_counter()
        result = await detector.detect(text)
        latency_ms = (time.perf_counter() - start) * 1000
        # The detector itself doesn't measure its own latency — attached
        # here, at the one place that times the call.
        return result.model_copy(update={"latency_ms": latency_ms})

    def _require_detector(self) -> PIIDetector:
        if self._pii_detector is None:
            raise AdapterNotConfiguredError("No PIIDetector adapter is configured")
        return self._pii_detector

    def _record_decision(self, *, result: PIIDetectionResult, context: GuardrailContext) -> None:
        verdict = Verdict.FLAG if result.contains_pii else Verdict.ALLOW
        self._record_stage(
            stage="pii",
            provider_name=self._pii_detector.get_detector_name() if self._pii_detector else "none",
            verdict=verdict.value,
            latency_ms=result.latency_ms,
            details={
                "entities": [entity.model_dump() for entity in result.entities],
                "latency_ms": result.latency_ms,
            },
            context=context,
        )

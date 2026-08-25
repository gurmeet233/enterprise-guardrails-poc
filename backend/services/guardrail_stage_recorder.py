"""Shared stage-recording helper for guardrail-adjacent services.

`PIIService`, `PolicyService`, and `GuardrailService` each evaluate one
pipeline stage and then need to do the same three things: write a
`GuardrailAuditLogRecord`, record the stage's Prometheus metrics, and log
a structured "stage completed" line. Centralizing that here keeps each
service's own `_record_decision` down to just building its `details` dict
— the one thing that's actually specific to that stage.
"""

import json
import uuid
from datetime import UTC, datetime

from backend.config.logging_config import get_logger
from backend.models.common import Verdict
from backend.models.guardrail import GuardrailContext
from backend.models.orm import GuardrailAuditLogRecord
from backend.observability.metrics import GUARDRAIL_STAGE_LATENCY_SECONDS, GUARDRAIL_VERDICT_TOTAL
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository

logger = get_logger(__name__)

# Verdicts that mean "this stage stopped the request" — logged at WARNING
# instead of INFO so a live log tail (or level-based alerting) can tell a
# routine pass from an actual block without parsing the `verdict` field.
_BLOCKING_VERDICTS = {Verdict.BLOCK.value, Verdict.ESCALATE.value}


class GuardrailStageRecorder:
    """Mixin — the including class must set `self._audit_log_repository`."""

    _audit_log_repository: GuardrailAuditLogRepository

    def _record_stage(
        self,
        *,
        stage: str,
        provider_name: str,
        verdict: str,
        latency_ms: float | None,
        details: dict,
        context: GuardrailContext,
    ) -> None:
        GUARDRAIL_STAGE_LATENCY_SECONDS.labels(stage=stage, provider=provider_name).observe(
            (latency_ms or 0.0) / 1000
        )
        GUARDRAIL_VERDICT_TOTAL.labels(stage=stage, provider=provider_name, verdict=verdict).inc()

        self._audit_log_repository.create(
            GuardrailAuditLogRecord(
                id=str(uuid.uuid4()),
                request_id=context.request_id,
                stage=stage,
                provider_name=provider_name,
                verdict=verdict,
                details_json=json.dumps(details),
                created_at=datetime.now(UTC),
            )
        )

        log = logger.warning if verdict in _BLOCKING_VERDICTS else logger.info
        log(
            "guardrail_stage_completed",
            extra={
                "stage": stage,
                "provider": provider_name,
                "verdict": verdict,
                "latency_ms": latency_ms,
            },
        )

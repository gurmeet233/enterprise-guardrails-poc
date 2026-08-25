"""
`ChatService` — orchestrates a single chat turn through the guardrail
pipeline. Depends only on `GuardrailPipeline` and `RiskAssessmentService`
(injected via constructor), so unit tests can supply fakes and production
wiring can supply real collaborators without any change to this class.
"""

import time
import uuid

from backend.guardrails.pipeline import GuardrailPipeline
from backend.models.common import RiskLevel
from backend.models.guardrail import GuardrailContext
from backend.models.pipeline import PipelineRunResult
from backend.observability.metrics import RISK_SCORE
from backend.schemas.chat import ChatRequest, ChatResponse, ChatTrace
from backend.schemas.risk_assessment import RiskAssessmentCreate
from backend.services.risk_assessment_service import RiskAssessmentService
from backend.utils.context import get_request_id, get_user_id
from backend.utils.exceptions import RequestValidationError

# Approximates a 0.0-1.0 risk contribution for a policy verdict that made it
# past `PolicyService.evaluate` (BLOCK and ESCALATE never reach here — both raise).
_POLICY_VERDICT_SCORE: dict[str, float] = {
    "allow": 0.0,
    "log_only": 0.2,
    "flag": 0.5,
    "redact": 0.6,
}


class ChatService:
    def __init__(self, pipeline: GuardrailPipeline, risk_assessment_service: RiskAssessmentService) -> None:
        self._pipeline = pipeline
        self._risk_assessment_service = risk_assessment_service

    async def handle_chat(self, request: ChatRequest) -> ChatResponse:
        if not request.messages:
            raise RequestValidationError("At least one message is required")

        conversation_id = request.conversation_id or str(uuid.uuid4())
        request_id = get_request_id()
        context = GuardrailContext(
            request_id=request_id, conversation_id=conversation_id, user_id=get_user_id()
        )
        category = request.category or "enterprise"

        start = time.perf_counter()
        result = await self._pipeline.run(
            request.messages[-1].content, context, category=category, model=request.model
        )
        latency_ms = (time.perf_counter() - start) * 1000

        risk_level, risk_score = self._aggregate_risk(result)
        RISK_SCORE.observe(risk_score)
        self._risk_assessment_service.create_assessment(
            RiskAssessmentCreate(
                request_id=request_id,
                conversation_id=conversation_id,
                risk_level=risk_level,
                risk_score=risk_score,
                category=category,
                details={
                    "input_guardrail": (
                        result.input_guardrail.model_dump() if result.input_guardrail else None
                    ),
                    "policy_decision": (
                        result.policy_decision.model_dump() if result.policy_decision else None
                    ),
                    "pii_detection": result.pii_detection.model_dump() if result.pii_detection else None,
                    "output_guardrail": (
                        result.output_guardrail.model_dump() if result.output_guardrail else None
                    ),
                },
            )
        )

        return ChatResponse(
            conversation_id=conversation_id,
            request_id=request_id,
            reply=result.reply,
            model=result.model,
            risk_score=risk_score,
            risk_level=risk_level,
            latency_ms=latency_ms,
            trace=ChatTrace(
                input_guardrail=result.input_guardrail,
                policy_decision=result.policy_decision,
                pii_detection=result.pii_detection,
                output_guardrail=result.output_guardrail,
                llm_latency_ms=result.llm_latency_ms,
                detected_action=result.detected_action,
            ),
        )

    @staticmethod
    def _aggregate_risk(result: PipelineRunResult) -> tuple[RiskLevel, float]:
        scores = [0.0]
        if result.input_guardrail and result.input_guardrail.risk_score is not None:
            scores.append(result.input_guardrail.risk_score)
        if result.output_guardrail and result.output_guardrail.risk_score is not None:
            scores.append(result.output_guardrail.risk_score)
        if result.pii_detection and result.pii_detection.contains_pii:
            scores.append(0.6)
        if result.policy_decision:
            scores.append(_POLICY_VERDICT_SCORE.get(result.policy_decision.verdict.value, 0.5))

        risk_score = max(scores)
        if risk_score >= 0.8:
            risk_level = RiskLevel.CRITICAL
        elif risk_score >= 0.6:
            risk_level = RiskLevel.HIGH
        elif risk_score >= 0.3:
            risk_level = RiskLevel.MEDIUM
        elif risk_score > 0:
            risk_level = RiskLevel.LOW
        else:
            risk_level = RiskLevel.NONE
        return risk_level, risk_score

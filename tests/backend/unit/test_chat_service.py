"""
Unit tests for `ChatService.handle_chat`: verifies it extracts the latest
message, delegates to the pipeline, aggregates a risk score/level from the
trace, persists a `RiskAssessment` row, and shapes the result into a
`ChatResponse` carrying a per-request `request_id` (the dashboard's
"Audit ID"). The pipeline itself is faked here — its own stage-ordering
behavior is covered by `test_guardrail_pipeline.py`.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.models.common import RiskLevel, Verdict
from backend.models.guardrail import GuardrailContext, GuardrailResult
from backend.models.orm import Base
from backend.models.pii import PIIDetectionResult
from backend.models.pipeline import PipelineRunResult
from backend.models.policy import PolicyDecision
from backend.repositories.risk_assessment_repository import RiskAssessmentRepository
from backend.schemas.chat import ChatMessageIn, ChatRequest
from backend.services.chat_service import ChatService
from backend.services.risk_assessment_service import RiskAssessmentService
from backend.utils.exceptions import RequestValidationError

REQUEST = ChatRequest(messages=[ChatMessageIn(role="user", content="hello there")])


class _FakePipeline:
    def __init__(self, result: PipelineRunResult) -> None:
        self._result = result
        self.calls: list[tuple[str, GuardrailContext, str, str | None]] = []

    async def run(
        self,
        prompt: str,
        context: GuardrailContext,
        *,
        category: str = "enterprise",
        model: str | None = None,
    ) -> PipelineRunResult:
        self.calls.append((prompt, context, category, model))
        return self._result


def _make_risk_assessment_service() -> RiskAssessmentService:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return RiskAssessmentService(RiskAssessmentRepository(Session(bind=engine)))


@pytest.mark.asyncio
async def test_handle_chat_happy_path_builds_response_and_persists_risk() -> None:
    pipeline = _FakePipeline(PipelineRunResult(reply="hi!", model="gpt-4o"))
    risk_service = _make_risk_assessment_service()
    service = ChatService(pipeline=pipeline, risk_assessment_service=risk_service)

    response = await service.handle_chat(REQUEST)

    assert response.reply == "hi!"
    assert response.model == "gpt-4o"
    assert response.request_id == "-"  # no RequestContextMiddleware in a unit test
    assert response.risk_score == 0.0
    assert response.risk_level == RiskLevel.NONE
    assert response.conversation_id  # generated when not supplied
    assert pipeline.calls[0][0] == "hello there"
    assert pipeline.calls[0][2] == "enterprise"  # default category

    persisted = risk_service.list_assessments()
    assert len(persisted) == 1
    assert persisted[0].risk_level == RiskLevel.NONE
    assert persisted[0].request_id == response.request_id


@pytest.mark.asyncio
async def test_handle_chat_uses_supplied_conversation_id_and_category() -> None:
    pipeline = _FakePipeline(PipelineRunResult(reply="hi!", model="gpt-4o"))
    service = ChatService(pipeline=pipeline, risk_assessment_service=_make_risk_assessment_service())
    request = ChatRequest(
        conversation_id="conv-1",
        messages=[ChatMessageIn(role="user", content="hi")],
        category="healthcare",
    )

    response = await service.handle_chat(request)

    assert response.conversation_id == "conv-1"
    assert pipeline.calls[0][2] == "healthcare"


@pytest.mark.asyncio
async def test_handle_chat_aggregates_highest_risk_across_stages() -> None:
    result = PipelineRunResult(
        reply="hi!",
        model="gpt-4o",
        input_guardrail=GuardrailResult(
            verdict=Verdict.FLAG, guardrail_name="llama_prompt_guard", risk_score=0.4
        ),
        output_guardrail=GuardrailResult(verdict=Verdict.FLAG, guardrail_name="llama_guard", risk_score=0.9),
        pii_detection=PIIDetectionResult(entities=[], contains_pii=True),
        policy_decision=PolicyDecision(verdict=Verdict.ESCALATE, reason="needs approval"),
    )
    service = ChatService(
        pipeline=_FakePipeline(result), risk_assessment_service=_make_risk_assessment_service()
    )

    response = await service.handle_chat(REQUEST)

    assert response.risk_score == pytest.approx(0.9)
    assert response.risk_level == RiskLevel.CRITICAL


@pytest.mark.asyncio
async def test_handle_chat_without_messages_raises_request_validation_error() -> None:
    service = ChatService(
        pipeline=_FakePipeline(PipelineRunResult(reply="", model="gpt-4o")),
        risk_assessment_service=_make_risk_assessment_service(),
    )

    with pytest.raises(RequestValidationError):
        await service.handle_chat(ChatRequest(messages=[]))

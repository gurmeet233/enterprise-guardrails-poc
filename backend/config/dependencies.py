"""
FastAPI dependency-injection providers.

Routers/services declare their needs via `Depends(get_llm_provider)` etc.
and receive whatever concrete adapter `backend.guardrails.registry`
selected for the current configuration — never a hardcoded class. This
is the file to change if the DI strategy itself changes (e.g. to a
container library); nothing downstream would need to.
"""

from functools import lru_cache

from fastapi import Depends
from sqlalchemy.orm import Session

from backend.config.database import get_db
from backend.config.settings import get_settings
from backend.guardrails.pipeline import GuardrailPipeline
from backend.guardrails.registry import (
    create_input_guardrail,
    create_intent_classifier_llm,
    create_llm_provider,
    create_output_guardrail,
    create_pii_detector,
    create_policy_engine,
    create_validation_engine,
)
from backend.interfaces.input_guardrail import InputGuardrail
from backend.interfaces.llm_provider import LLMProvider
from backend.interfaces.output_guardrail import OutputGuardrail
from backend.interfaces.pii_detector import PIIDetector
from backend.interfaces.policy_engine import PolicyEngine
from backend.interfaces.validation_engine import ValidationEngine
from backend.observability.langfuse_tracer import LangfuseTracer, get_langfuse_tracer
from backend.repositories.audit_log_repository import AuditLogRepository
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.repositories.policy_pack_repository import PolicyPackRepository
from backend.repositories.request_log_repository import RequestLogRepository
from backend.repositories.risk_assessment_repository import RiskAssessmentRepository
from backend.services.audit_log_service import AuditLogService
from backend.services.chat_service import ChatService
from backend.services.guardrail_audit_log_query_service import GuardrailAuditLogQueryService
from backend.services.guardrail_service import GuardrailService
from backend.services.intent_classifier_service import IntentClassifierService
from backend.services.llm_service import LLMService
from backend.services.pii_service import PIIService
from backend.services.policy_pack_service import PolicyPackService
from backend.services.policy_service import PolicyService
from backend.services.request_log_service import RequestLogService
from backend.services.risk_assessment_service import RiskAssessmentService
from backend.services.validation_service import ValidationService

# These six are pure functions of `Settings` (itself a process-wide
# `@lru_cache` singleton — see `backend.config.settings.get_settings`), so
# each is cached the same way `get_langfuse_tracer` already is: a no-arg
# `@lru_cache` builder, built once per process rather than reconstructed
# (and, for OpenAIAdapter, its rate limiter/HTTP client reset) on every
# single request. `Settings` itself isn't hashable, which is why these
# call `get_settings()` directly instead of taking it as a `Depends()`
# parameter — a hashable arg is what `lru_cache` needs for its cache key.
# Test overrides (`app.dependency_overrides[get_llm_provider] = ...`)
# still work unaffected: FastAPI substitutes the whole function, so the
# cached implementation underneath is never invoked when overridden.


@lru_cache
def get_llm_provider() -> LLMProvider:
    return create_llm_provider(get_settings())


@lru_cache
def get_intent_classifier_llm() -> LLMProvider | None:
    return create_intent_classifier_llm(get_settings())


@lru_cache
def get_input_guardrail() -> InputGuardrail | None:
    return create_input_guardrail(get_settings())


@lru_cache
def get_output_guardrail() -> OutputGuardrail | None:
    return create_output_guardrail(get_settings())


@lru_cache
def get_pii_detector() -> PIIDetector | None:
    return create_pii_detector(get_settings())


@lru_cache
def get_policy_engine() -> PolicyEngine | None:
    return create_policy_engine(get_settings())


@lru_cache
def get_validation_engine() -> ValidationEngine | None:
    return create_validation_engine(get_settings())


# --- Service layer providers (compose adapters into use-case-facing services) ---


def get_guardrail_audit_log_repository(db: Session = Depends(get_db)) -> GuardrailAuditLogRepository:
    return GuardrailAuditLogRepository(db)


def get_guardrail_audit_log_query_service(
    repository: GuardrailAuditLogRepository = Depends(get_guardrail_audit_log_repository),
) -> GuardrailAuditLogQueryService:
    return GuardrailAuditLogQueryService(repository)


def get_guardrail_service(
    input_guardrail: InputGuardrail | None = Depends(get_input_guardrail),
    output_guardrail: OutputGuardrail | None = Depends(get_output_guardrail),
    audit_log_repository: GuardrailAuditLogRepository = Depends(get_guardrail_audit_log_repository),
) -> GuardrailService:
    return GuardrailService(
        input_guardrail=input_guardrail,
        output_guardrail=output_guardrail,
        audit_log_repository=audit_log_repository,
    )


def get_policy_service(
    policy_engine: PolicyEngine | None = Depends(get_policy_engine),
    audit_log_repository: GuardrailAuditLogRepository = Depends(get_guardrail_audit_log_repository),
) -> PolicyService:
    return PolicyService(policy_engine=policy_engine, audit_log_repository=audit_log_repository)


def get_intent_classifier_service(
    classifier_llm: LLMProvider | None = Depends(get_intent_classifier_llm),
) -> IntentClassifierService | None:
    return IntentClassifierService(classifier_llm=classifier_llm) if classifier_llm is not None else None


def get_llm_service(
    llm_provider: LLMProvider = Depends(get_llm_provider),
    audit_log_repository: GuardrailAuditLogRepository = Depends(get_guardrail_audit_log_repository),
    langfuse_tracer: LangfuseTracer | None = Depends(get_langfuse_tracer),
) -> LLMService:
    return LLMService(
        llm_provider=llm_provider,
        audit_log_repository=audit_log_repository,
        langfuse_tracer=langfuse_tracer,
    )


def get_pii_service(
    pii_detector: PIIDetector | None = Depends(get_pii_detector),
    audit_log_repository: GuardrailAuditLogRepository = Depends(get_guardrail_audit_log_repository),
) -> PIIService:
    return PIIService(pii_detector=pii_detector, audit_log_repository=audit_log_repository)


def get_validation_service(
    validation_engine: ValidationEngine | None = Depends(get_validation_engine),
) -> ValidationService:
    return ValidationService(validation_engine=validation_engine)


# --- Persistence providers (repository + service per persisted entity) ---


def get_audit_log_repository(db: Session = Depends(get_db)) -> AuditLogRepository:
    return AuditLogRepository(db)


def get_audit_log_service(
    repository: AuditLogRepository = Depends(get_audit_log_repository),
) -> AuditLogService:
    return AuditLogService(repository)


def get_request_log_repository(db: Session = Depends(get_db)) -> RequestLogRepository:
    return RequestLogRepository(db)


def get_request_log_service(
    repository: RequestLogRepository = Depends(get_request_log_repository),
) -> RequestLogService:
    return RequestLogService(repository)


def get_policy_pack_repository(db: Session = Depends(get_db)) -> PolicyPackRepository:
    return PolicyPackRepository(db)


def get_policy_pack_service(
    repository: PolicyPackRepository = Depends(get_policy_pack_repository),
    policy_engine: PolicyEngine | None = Depends(get_policy_engine),
) -> PolicyPackService:
    return PolicyPackService(repository, policy_engine=policy_engine)


def get_risk_assessment_repository(db: Session = Depends(get_db)) -> RiskAssessmentRepository:
    return RiskAssessmentRepository(db)


def get_risk_assessment_service(
    repository: RiskAssessmentRepository = Depends(get_risk_assessment_repository),
) -> RiskAssessmentService:
    return RiskAssessmentService(repository)


# --- Pipeline / chat orchestration (depends on the service providers above,
# not the raw adapters, so every stage's audit logging stays intact) ---


def get_guardrail_pipeline(
    guardrail_service: GuardrailService = Depends(get_guardrail_service),
    policy_service: PolicyService = Depends(get_policy_service),
    pii_service: PIIService = Depends(get_pii_service),
    llm_service: LLMService = Depends(get_llm_service),
    intent_classifier: IntentClassifierService | None = Depends(get_intent_classifier_service),
    langfuse_tracer: LangfuseTracer | None = Depends(get_langfuse_tracer),
) -> GuardrailPipeline:
    return GuardrailPipeline(
        guardrail_service=guardrail_service,
        policy_service=policy_service,
        pii_service=pii_service,
        llm_service=llm_service,
        intent_classifier=intent_classifier,
        langfuse_tracer=langfuse_tracer,
    )


def get_chat_service(
    pipeline: GuardrailPipeline = Depends(get_guardrail_pipeline),
    risk_assessment_service: RiskAssessmentService = Depends(get_risk_assessment_service),
) -> ChatService:
    return ChatService(pipeline=pipeline, risk_assessment_service=risk_assessment_service)

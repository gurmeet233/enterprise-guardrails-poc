"""
Aggregates all v1 routers under a single `APIRouter`.

Adding v2 later means creating `backend/api/v2/api.py` with its own
aggregation and mounting it alongside v1 in `main.py` — v1 keeps working
unchanged for clients that haven't migrated.
"""

from fastapi import APIRouter

from backend.routers.audit_log_router import router as audit_log_router
from backend.routers.chat_router import router as chat_router
from backend.routers.guardrail_audit_log_router import router as guardrail_audit_log_router
from backend.routers.guardrail_router import router as guardrail_router
from backend.routers.health_router import router as health_router
from backend.routers.pii_router import router as pii_router
from backend.routers.policy_pack_router import router as policy_pack_router
from backend.routers.policy_router import router as policy_router
from backend.routers.request_log_router import router as request_log_router
from backend.routers.risk_assessment_router import router as risk_assessment_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(chat_router)
api_router.include_router(guardrail_router)
api_router.include_router(pii_router)
api_router.include_router(policy_router)
api_router.include_router(policy_pack_router)
api_router.include_router(audit_log_router)
api_router.include_router(guardrail_audit_log_router)
api_router.include_router(request_log_router)
api_router.include_router(risk_assessment_router)

"""Liveness/readiness endpoints. No auth, no guardrail pipeline — just process health.

`GET /health` is unconditional liveness — "the process is up" — and is what
`docker-compose.yml`'s healthcheck and `depends_on: condition: service_healthy`
already key off, so its response shape/semantics stay exactly as they were.
`GET /health/ready` is new: an actual dependency check (database
connectivity), for a load balancer / k8s readiness probe that should pull a
pod out of rotation before it's handed real traffic, not just after the
process crashes.
"""

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from backend.config.database import get_db
from backend.config.settings import Settings, get_settings
from backend.schemas.common import HealthStatus, ReadinessCheck, ReadinessStatus

router = APIRouter(prefix="/health", tags=["health"])


@router.get("", response_model=HealthStatus)
async def get_health(settings: Settings = Depends(get_settings)) -> HealthStatus:
    return HealthStatus(
        status="ok",
        app_name=settings.app_name,
        app_env=settings.app_env.value,
        api_version=settings.api_version,
    )


@router.get(
    "/ready",
    response_model=ReadinessStatus,
    responses={503: {"model": ReadinessStatus, "description": "One or more dependency checks failed"}},
)
async def get_readiness(db: Session = Depends(get_db)) -> JSONResponse:
    checks = [_check_database(db)]
    overall = "ready" if all(c.status == "ok" for c in checks) else "not_ready"
    body = ReadinessStatus(status=overall, checks=checks)
    http_status = status.HTTP_200_OK if overall == "ready" else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=http_status, content=body.model_dump())


def _check_database(db: Session) -> ReadinessCheck:
    try:
        db.execute(text("SELECT 1"))
        return ReadinessCheck(name="database", status="ok")
    except Exception as exc:  # deliberately broad: any failure here means "not ready"
        return ReadinessCheck(name="database", status="error", detail=str(exc))

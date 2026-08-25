"""
Application entrypoint. Composition of the FastAPI app itself: mounts the
versioned API, registers middleware (order matters — outermost first) and
global exception handlers, and configures logging on startup.

Run with: `uvicorn backend.main:app --reload`
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware

from backend.api.v1.api import api_router
from backend.config.database import Base, get_engine
from backend.config.dependencies import get_intent_classifier_llm, get_llm_provider, get_policy_engine
from backend.config.logging_config import configure_logging, get_logger
from backend.config.settings import get_settings
from backend.middleware.error_handler import register_exception_handlers
from backend.middleware.logging_middleware import LoggingMiddleware
from backend.middleware.request_context import RequestContextMiddleware
from backend.middleware.security_headers import SecurityHeadersMiddleware
from backend.observability.langfuse_tracer import get_langfuse_tracer
from backend.observability.metrics import configure_metrics
from backend.observability.tracing import configure_tracing, instrument_app
from backend.scripts.seed_policy_packs import activate_default_policy_packs

settings = get_settings()
configure_logging(settings)
configure_tracing(settings)
logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # `Base.metadata.create_all` is a dev/test convenience so the app boots
    # with zero manual steps; it's a no-op for tables Alembic already
    # created. Real deployments should run `alembic upgrade head` before
    # startup — that remains the source of truth for schema evolution.
    Base.metadata.create_all(bind=get_engine())
    # OPA holds loaded policies only in its own process memory and forgets
    # them on every restart of *its* process — independent of this backend
    # and independent of `PolicyPack.is_active` in the database. Without
    # this, a category whose pack was activated in a previous run (or via
    # `scripts/seed-policy-packs.ps1`) silently falls back to "no active
    # policy for category '<x>' — default allow" the moment OPA restarts,
    # even though the backend never noticed anything was wrong. Re-seeding
    # and re-activating on every startup makes this self-healing: best
    # effort per category, never fatal to startup (see the function itself).
    # Disabled in tests (conftest.py) — every `TestClient(app)` instantiation
    # re-runs this lifespan, and doing a real OPA round-trip per category on
    # every single one of those would add real network calls and latency to
    # unrelated integration tests.
    if settings.policy_pack_auto_activate_on_startup:
        await activate_default_policy_packs(get_policy_engine())
    logger.info("application_startup", extra={"app_env": settings.app_env.value})
    yield
    # `get_llm_provider`/`get_intent_classifier_llm` are `@lru_cache`'d —
    # this releases each pooled HTTP client/connection pool built for the
    # process lifetime. The classifier LLM is a second, separate instance
    # (see `IntentClassifierService`), so it holds its own client to close.
    await get_llm_provider().aclose()
    classifier_llm = get_intent_classifier_llm()
    if classifier_llm is not None:
        await classifier_llm.aclose()
    # Langfuse's client normally relies on an `atexit` hook to flush its
    # background export thread, which is fine for a process that actually
    # reaches Python interpreter exit — but a container `SIGKILL` (deploy,
    # crash, orchestrator-initiated restart) skips `atexit` entirely, so any
    # buffered spans from the last few requests would be silently dropped.
    # Flushing here, on FastAPI's own graceful-shutdown path, closes that gap.
    langfuse_tracer = get_langfuse_tracer()
    if langfuse_tracer is not None:
        langfuse_tracer.shutdown()
    logger.info("application_shutdown")


app = FastAPI(
    title=settings.app_name,
    version=settings.api_version,
    description="Enterprise AI Guardrails Gateway — a provider-agnostic guardrails layer in front of any LLM",
    lifespan=lifespan,
)

# Middleware executes in reverse of registration order for requests (last added runs first).
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(LoggingMiddleware)
app.add_middleware(RequestContextMiddleware)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts_list)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization"],
)

register_exception_handlers(app)
instrument_app(app, settings)
configure_metrics(app, settings)

app.include_router(api_router, prefix=f"/api/{settings.api_version}")

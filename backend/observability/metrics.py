"""
Prometheus metrics — module-level singletons.

`prometheus_client` requires each metric be registered exactly once per
process; the `*Service` classes that record these are constructed fresh
per request (see `backend/config/dependencies.py`), so the metric objects
must live here, at import time, and never be constructed inside a service.

Recorded at the same seam each service already uses to write its
`GuardrailAuditLogRecord` audit row (`_record_decision`/`_record`), so
metrics and the audit trail always stay in lockstep — no separate
"record a metric" call site to forget.

Exposed at `GET /metrics` (see `configure_metrics`, called from
`backend/main.py`), disabled via `PROMETHEUS_ENABLED=false`.
"""

from fastapi import FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, Histogram, generate_latest

from backend.config.settings import Settings

# Generic HTTP-layer metrics — every route, not just the guardrail stages
# below. Recorded from `LoggingMiddleware` (the one seam that already times
# every request). `route` is the matched route's *path template* (e.g.
# "/api/v1/audit-logs/{log_id}"), not `request.url.path` — using the raw
# path would blow up cardinality with one label series per distinct ID.
# `HTTP_REQUESTS_IN_PROGRESS` only labels by `method`, not `route`: with
# `BaseHTTPMiddleware`, the route isn't resolved until *after* `call_next`
# returns (routing happens inside it), so there's no template available yet
# at increment time — only the raw path, which would reintroduce the same
# cardinality problem this comment just warned about.
HTTP_REQUESTS_TOTAL = Counter(
    "eagg_http_requests_total",
    "Total HTTP requests, by method, route template, and status code.",
    ["method", "route", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "eagg_http_request_duration_seconds",
    "HTTP request duration in seconds, by method and route template.",
    ["method", "route"],
)

HTTP_REQUESTS_IN_PROGRESS = Gauge(
    "eagg_http_requests_in_progress",
    "HTTP requests currently being handled, by method.",
    ["method"],
)

GUARDRAIL_STAGE_LATENCY_SECONDS = Histogram(
    "eagg_guardrail_stage_latency_seconds",
    "Latency of a single guardrail pipeline stage, in seconds.",
    ["stage", "provider"],
)

GUARDRAIL_VERDICT_TOTAL = Counter(
    "eagg_guardrail_verdict_total",
    "Count of guardrail/policy/LLM decisions, by stage, provider, and verdict.",
    ["stage", "provider", "verdict"],
)

LLM_TOKENS_TOTAL = Counter(
    "eagg_llm_tokens_total",
    "Total LLM tokens consumed, by model and token type (prompt|completion|total).",
    ["model", "token_type"],
)

RISK_SCORE = Histogram(
    "eagg_risk_score",
    "Aggregate risk score assigned to a chat request (0.0-1.0).",
    buckets=(0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0),
)


def configure_metrics(app: FastAPI, settings: Settings) -> None:
    """Registers `GET /metrics` directly on `app` — deliberately outside the
    versioned `/api/{version}` prefix, since Prometheus scrape targets expect
    a fixed, un-versioned path (ecosystem convention, not this app's own
    `/api/v1/...` convention). Called once from `backend/main.py`."""
    if not settings.prometheus_enabled:
        return

    @app.get("/metrics", include_in_schema=False)
    async def metrics() -> Response:
        body, content_type = generate_latest(), CONTENT_TYPE_LATEST
        return Response(content=body, media_type=content_type)

"""
OpenTelemetry distributed tracing setup.

Configures a process-wide `TracerProvider` exporting spans via OTLP/HTTP
(defaults to the `jaeger` service in docker-compose.yml), and
auto-instruments:
  - FastAPI: one span per inbound request
  - httpx: one span per outbound call to any adapter's vendor endpoint
    (OpenAI, Llama Prompt Guard, Llama Guard, OPA, Google DLP) — free,
    since every adapter already uses `httpx.AsyncClient`

Manual spans for each guardrail pipeline stage are created in
`backend/guardrails/pipeline.py`, nested under the request span.

If the configured OTLP endpoint is unreachable, the SDK's
`BatchSpanProcessor` drops spans in a background thread and logs a
warning — tracing failures never affect the actual request. Disabled
entirely via `OTEL_ENABLED=false` (set in tests to avoid exporter noise).
"""

from fastapi import FastAPI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from backend.config.logging_config import get_logger
from backend.config.settings import Settings

logger = get_logger(__name__)

# Endpoints that don't need a trace of their own — health checks and metric
# scrapes happen every few seconds and would otherwise dominate the trace volume.
_EXCLUDED_URLS = "health,metrics"

_configured = False


def configure_tracing(settings: Settings) -> None:
    """Sets the global `TracerProvider` and instruments httpx. Idempotent —
    safe to call more than once (e.g. across test module imports)."""
    global _configured
    if not settings.otel_enabled or _configured:
        return

    provider = TracerProvider(resource=Resource.create({"service.name": settings.otel_service_name}))
    provider.add_span_processor(
        BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint))
    )
    trace.set_tracer_provider(provider)

    if not HTTPXClientInstrumentor().is_instrumented_by_opentelemetry:
        HTTPXClientInstrumentor().instrument()

    _configured = True
    logger.info("tracing_configured", extra={"otlp_endpoint": settings.otel_exporter_otlp_endpoint})


def instrument_app(app: FastAPI, settings: Settings) -> None:
    """Wraps every inbound request in a span. Called once from `backend/main.py`
    after the app is constructed."""
    if settings.otel_enabled:
        FastAPIInstrumentor.instrument_app(app, excluded_urls=_EXCLUDED_URLS)

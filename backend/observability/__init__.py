"""
Cross-cutting telemetry — OpenTelemetry tracing (`tracing.py`), Prometheus
metrics (`metrics.py`), and best-effort Langfuse LLM tracing
(`langfuse_tracer.py`). None of these are "swappable providers" behind an
interface the way `LLMProvider`/`InputGuardrail`/etc. are — there's no
adapter pattern here, just infrastructure every request flows through.
Services import from this package directly, the same way `middleware/`
already reaches into `config/` directly.
"""

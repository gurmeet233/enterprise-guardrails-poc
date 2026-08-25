"""
Best-effort wrapper around the Langfuse SDK (v4, OpenTelemetry-native) for
tracing the whole guardrail pipeline: input guardrail, PII detection, intent
classification, policy evaluation, the LLM call, and the output guardrail —
each its own nested observation under one root trace per request, per
Langfuse's own best-practices guidance (one trace per logical unit of work,
not one trace per LLM call).

No-op unless `LANGFUSE_PUBLIC_KEY`/`LANGFUSE_SECRET_KEY` are set — the same
graceful-degradation convention every other optional integration in this
codebase follows (`PII_DETECTOR_ENABLED`, `POLICY_ENGINE_FORCE_MOCK`, etc.).
`get_langfuse_tracer()` returns `None` in that case, and every call site
guards on that explicitly (`if lf is not None: ...`) rather than a
null-object `LangfuseTracer` stand-in, so call sites stay honest about
tracing being optional infrastructure, not a silent fallback. (`NULL_OBSERVATION`
below is a different, narrower null object — for a single observation
within an already-configured tracer, not for the tracer itself.)

Any Langfuse SDK or network failure is caught and logged; it can never
fail the actual chat request — this is telemetry, not a guardrail
decision. Empirically verified: the SDK's own OTel export path already
retries/fails asynchronously in a background thread even when its host is
unreachable, but every method here still wraps its synchronous calls in
`try`/`except` as a defense against any SDK-API-level misuse too.

`get_langfuse_tracer()` is a process-wide singleton (`@lru_cache`, no
args — mirrors `backend.config.settings.get_settings`) rather than a
per-request `Depends()`, since the underlying `Langfuse` client owns a
background flush thread and must not be constructed more than once. When
OTel tracing is enabled, the client shares this process's `TracerProvider`
so every Langfuse observation nests directly under the matching
`guardrail.*` OTel span instead of starting a disconnected trace tree.

Deliberately does NOT forward the raw, pre-PII-redaction user prompt as any
observation's `input`: the input guardrail stage runs before
`PIIService.redact()`, so sending its literal `input_text` to Langfuse
(a third-party SaaS) would leak exactly the sensitive data this project
exists to keep from leaking. Every stage below only ever sends the
already-redacted `working_text`, category labels, verdicts, and counts —
never raw user content ahead of redaction. This is a deliberate scope
choice over Langfuse's `mask`/`mask_otel_spans` hooks: masking after the
fact still means the unredacted text was constructed and handed to the
SDK for export, whereas never building that payload in the first place
needs no trust in a masking function to catch every case.
"""

import sys
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any

from backend.config.logging_config import get_logger
from backend.config.settings import get_settings

logger = get_logger(__name__)

try:
    from langfuse import Langfuse
    from langfuse import propagate_attributes as _propagate_attributes
except ImportError:  # pragma: no cover — the dependency is always installed; defensive only
    Langfuse = None  # type: ignore[assignment, misc]
    _propagate_attributes = None  # type: ignore[assignment, misc]


class LangfuseTracer:
    def __init__(self, client: Any) -> None:
        self._client = client

    def trace_pipeline_run(
        self,
        *,
        name: str,
        session_id: str | None,
        user_id: str | None,
        tags: list[str],
        metadata: dict[str, Any],
    ):
        """Root span for one `GuardrailPipeline.run()` call. Every observation
        created inside the `with` block nests under this trace and inherits
        `session_id`/`user_id`/`tags`/`metadata` via `propagate_attributes` —
        set once here rather than repeated on each stage's own call.

        Deliberately takes no `input` — at the point this span opens, PII
        redaction hasn't run yet, so the only "input" available is the raw
        prompt. Call `update_trace(input=...)` once the redacted text is
        known instead (see `GuardrailPipeline.run`).
        """

        @contextmanager
        def _nested() -> Iterator[None]:
            # `propagate_attributes` is a *module-level* function (imported
            # as `from langfuse import propagate_attributes`), not a method
            # on the `Langfuse` client — it works purely via OTel context/
            # baggage, so it doesn't need a client instance at all.
            with self._resilient_cm(
                lambda: _propagate_attributes(
                    session_id=session_id, user_id=user_id, tags=tags, metadata=metadata
                )
            ):
                yield

        return self._chain(
            self._resilient_cm(lambda: self._client.start_as_current_observation(as_type="span", name=name)),
            _nested(),
        )

    def update_trace(self, *, input: str | None = None, output: str | None = None) -> None:
        try:
            kwargs: dict[str, Any] = {}
            if input is not None:
                kwargs["input"] = input
            if output is not None:
                kwargs["output"] = output
            if kwargs:
                self._client.set_current_trace_io(**kwargs)
        except Exception:
            logger.warning("langfuse_trace_failed", exc_info=True)

    def trace_guardrail(self, *, name: str, input: Any):
        return self._resilient_cm(
            lambda: self._client.start_as_current_observation(as_type="guardrail", name=name, input=input)
        )

    def trace_tool(self, *, name: str, input: Any):
        return self._resilient_cm(
            lambda: self._client.start_as_current_observation(as_type="tool", name=name, input=input)
        )

    def trace_generation_stage(self, *, name: str, model: str, input: Any):
        return self._resilient_cm(
            lambda: self._client.start_as_current_observation(
                as_type="generation", name=name, input=input, model=model
            )
        )

    @staticmethod
    @contextmanager
    def _chain(outer, inner) -> Iterator[None]:
        with outer, inner:
            yield

    @contextmanager
    def _resilient_cm(self, make_cm: Any) -> Iterator[Any]:
        """Wraps a real Langfuse context manager (`make_cm()` builds it lazily
        so construction failures are caught too) so that Langfuse SDK/network
        failures on enter or exit can never break the caller — but, unlike a
        naive `try: yield ... except Exception: yield` wrapper, never catches
        or re-wraps an exception the caller's own `with`-block raises.

        That distinction matters here specifically: every guardrail
        block/policy deny/escalate path in `GuardrailPipeline.run` raises
        *inside* one of these `with` blocks by design. A plain
        try/except-around-yield context manager would have to yield a
        second time to "handle" that exception, which breaks
        `@contextmanager`'s one-yield-per-enter/exit contract and crashes
        with "generator didn't stop after throw()" — turning a guardrail
        BLOCK into an unrelated 500. Only the enter/exit calls into the
        Langfuse SDK are guarded; the caller's exception always propagates
        unchanged.
        """
        try:
            cm = make_cm()
            value = cm.__enter__()
        except Exception:
            logger.warning("langfuse_trace_failed", exc_info=True)
            yield NULL_OBSERVATION
            return

        try:
            yield value
        except BaseException:
            try:
                handled = cm.__exit__(*sys.exc_info())
            except Exception:
                logger.warning("langfuse_trace_failed", exc_info=True)
                handled = False
            if not handled:
                raise
        else:
            try:
                cm.__exit__(None, None, None)
            except Exception:
                logger.warning("langfuse_trace_failed", exc_info=True)

    def trace_generation(
        self,
        *,
        name: str,
        model: str,
        input_messages: list[dict[str, Any]],
        output: str | None,
        usage_details: dict[str, int] | None,
        level: str = "DEFAULT",
        status_message: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        try:
            with self._client.start_as_current_observation(
                name=name,
                as_type="generation",
                input=input_messages,
                model=model,
                metadata=metadata,
            ) as generation:
                generation.update(
                    output=output,
                    usage_details=usage_details,
                    level=level,
                    status_message=status_message,
                )
        except Exception:
            logger.warning("langfuse_trace_failed", exc_info=True)

    def flush(self) -> None:
        try:
            self._client.flush()
        except Exception:
            logger.warning("langfuse_flush_failed", exc_info=True)

    def shutdown(self) -> None:
        try:
            self._client.shutdown()
        except Exception:
            logger.warning("langfuse_shutdown_failed", exc_info=True)


class NullObservation:
    """Stand-in for a real Langfuse observation, used both when
    `start_as_current_observation` itself raised and when no tracer is
    configured at all (`GuardrailPipeline` pairs this with
    `contextlib.nullcontext(NULL_OBSERVATION)` for that second case) — lets
    call sites do `observation.update(...)` unconditionally inside the
    `with` block without a second layer of try/except or an `is not None`
    check around every stage.
    """

    def update(self, *args: Any, **kwargs: Any) -> None:
        pass


NULL_OBSERVATION = NullObservation()


@lru_cache
def get_langfuse_tracer() -> LangfuseTracer | None:
    settings = get_settings()
    if Langfuse is None or not settings.langfuse_public_key or not settings.langfuse_secret_key:
        return None

    kwargs: dict[str, Any] = {
        "public_key": settings.langfuse_public_key,
        "secret_key": settings.langfuse_secret_key,
        "host": settings.langfuse_host,
        "environment": settings.app_env.value,
    }
    if settings.otel_enabled:
        from opentelemetry import trace

        kwargs["tracer_provider"] = trace.get_tracer_provider()

    try:
        client = Langfuse(**kwargs)
    except Exception:
        logger.warning("langfuse_client_init_failed", exc_info=True)
        return None
    return LangfuseTracer(client)

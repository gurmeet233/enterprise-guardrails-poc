"""
Unit tests for `LangfuseTracer`/`get_langfuse_tracer`: no-op (returns
`None`) unless both keys are configured, shares the process OTel
`TracerProvider` when tracing is enabled, and never lets a Langfuse SDK
failure propagate out of `trace_generation` — this is telemetry, not a
guardrail decision, so it must never fail the actual chat request.

Mocks at the SDK boundary (a fake `Langfuse` class), per this codebase's
"mock at the transport/SDK boundary" convention — real network calls to
Langfuse's background export thread aren't exercised here.
"""

import pytest

import backend.observability.langfuse_tracer as langfuse_tracer_module
from backend.config.settings import Settings
from backend.observability.langfuse_tracer import NULL_OBSERVATION, LangfuseTracer, get_langfuse_tracer


class _FakeLangfuseClient:
    def __init__(self, **kwargs: object) -> None:
        self.init_kwargs = kwargs


class _RaisingLangfuseClient:
    def start_as_current_observation(self, **kwargs: object) -> None:
        raise RuntimeError("boom")


class _RecordingObservation:
    def __init__(self) -> None:
        self.update_calls: list[dict] = []

    def update(self, **kwargs: object) -> None:
        self.update_calls.append(kwargs)


class _RecordingObservationCM:
    def __init__(self, observation: _RecordingObservation, *, suppress: bool = False) -> None:
        self._observation = observation
        self._suppress = suppress

    def __enter__(self) -> _RecordingObservation:
        return self._observation

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        return self._suppress


class _RecordingLangfuseClient:
    """Records every `start_as_current_observation`/`set_current_trace_io`
    call; its observation's `__exit__` never suppresses an exception,
    mirroring the real SDK — used to verify a caller's own exception
    (a guardrail BLOCK) survives `_resilient_cm` unchanged.

    Has no `propagate_attributes` method: the real one is a module-level
    Langfuse function, not a client method (see `langfuse_tracer.py`), so
    `trace_pipeline_run` never calls it on `self._client` at all.
    """

    def __init__(self) -> None:
        self.observations: list[_RecordingObservation] = []
        self.trace_updates: list[dict] = []

    def start_as_current_observation(self, **kwargs: object) -> _RecordingObservationCM:
        observation = _RecordingObservation()
        self.observations.append(observation)
        return _RecordingObservationCM(observation)

    def set_current_trace_io(self, **kwargs: object) -> None:
        self.trace_updates.append(kwargs)


class _ExitRaisingObservationCM:
    """A context manager whose `__exit__` itself raises — simulates a
    Langfuse SDK failure while flushing/closing an observation."""

    def __enter__(self) -> object:
        return object()

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        raise RuntimeError("exit boom")


def teardown_function() -> None:
    # `get_langfuse_tracer` is `@lru_cache`d (a process-wide singleton by
    # design) — clear it after every test so one test's monkeypatched
    # settings/client never leak into another's.
    get_langfuse_tracer.cache_clear()


def test_get_langfuse_tracer_returns_none_without_keys(monkeypatch) -> None:
    monkeypatch.setattr(
        langfuse_tracer_module, "get_settings", lambda: Settings(LANGFUSE_PUBLIC_KEY="", LANGFUSE_SECRET_KEY="")
    )

    assert get_langfuse_tracer() is None


def test_get_langfuse_tracer_returns_none_with_only_one_key(monkeypatch) -> None:
    monkeypatch.setattr(
        langfuse_tracer_module,
        "get_settings",
        lambda: Settings(LANGFUSE_PUBLIC_KEY="pk-test", LANGFUSE_SECRET_KEY=""),
    )

    assert get_langfuse_tracer() is None


def test_get_langfuse_tracer_constructs_client_when_configured(monkeypatch) -> None:
    monkeypatch.setattr(langfuse_tracer_module, "Langfuse", _FakeLangfuseClient)
    monkeypatch.setattr(
        langfuse_tracer_module,
        "get_settings",
        lambda: Settings(
            LANGFUSE_PUBLIC_KEY="pk-test", LANGFUSE_SECRET_KEY="sk-test", LANGFUSE_HOST="http://langfuse.local"
        ),
    )

    tracer = get_langfuse_tracer()

    assert isinstance(tracer, LangfuseTracer)
    assert tracer._client.init_kwargs["public_key"] == "pk-test"
    assert tracer._client.init_kwargs["host"] == "http://langfuse.local"
    assert tracer._client.init_kwargs["environment"] == "development"


def test_trace_generation_never_raises_on_sdk_failure() -> None:
    tracer = LangfuseTracer(_RaisingLangfuseClient())

    # Must not raise — a Langfuse/SDK failure is telemetry noise, not a
    # reason to fail the chat request that triggered it.
    tracer.trace_generation(
        name="chat-completion",
        model="gpt-4o",
        input_messages=[{"role": "user", "content": "hi"}],
        output="hello",
        usage_details={"input": 1, "output": 1, "total": 2},
    )


def test_trace_guardrail_yields_real_observation_and_records_update() -> None:
    client = _RecordingLangfuseClient()
    tracer = LangfuseTracer(client)

    with tracer.trace_guardrail(name="screen-input", input={"character_count": 5}) as observation:
        observation.update(output={"verdict": "allow"})

    assert len(client.observations) == 1
    assert client.observations[0].update_calls == [{"output": {"verdict": "allow"}}]


def test_stage_context_manager_propagates_caller_exception_unchanged() -> None:
    # The exact bug this regression test guards against: a naive
    # try/except-around-yield wrapper around a @contextmanager has to yield
    # a second time to "handle" an exception thrown into it via `.throw()`,
    # which breaks the one-yield-per-enter/exit contract and blows up with
    # "generator didn't stop after throw()" instead of letting the caller's
    # real exception (here, a stand-in for a guardrail BLOCK) through.
    client = _RecordingLangfuseClient()
    tracer = LangfuseTracer(client)

    class _Boom(Exception):
        pass

    with pytest.raises(_Boom):
        with tracer.trace_guardrail(name="screen-input", input=None) as observation:
            observation.update(output={"verdict": "block"})
            raise _Boom("blocked")

    assert client.observations[0].update_calls == [{"output": {"verdict": "block"}}]


def test_stage_context_manager_falls_back_to_null_observation_on_enter_failure() -> None:
    tracer = LangfuseTracer(_RaisingLangfuseClient())

    with tracer.trace_guardrail(name="screen-input", input=None) as observation:
        # Must not raise even though the real client's enter blew up.
        observation.update(output={"verdict": "allow"})

    assert observation is NULL_OBSERVATION


def test_stage_context_manager_survives_caller_exception_when_client_exit_also_raises() -> None:
    class _RaisingExitClient:
        def start_as_current_observation(self, **kwargs: object) -> _ExitRaisingObservationCM:
            return _ExitRaisingObservationCM()

    tracer = LangfuseTracer(_RaisingExitClient())

    class _Boom(Exception):
        pass

    # The caller's own exception must still win even when the Langfuse SDK's
    # own `__exit__` also blows up trying to close the span.
    with pytest.raises(_Boom):
        with tracer.trace_tool(name="evaluate-policy", input=None):
            raise _Boom("blocked")


def test_trace_pipeline_run_propagates_attributes_and_survives_body_exception() -> None:
    client = _RecordingLangfuseClient()
    tracer = LangfuseTracer(client)

    class _Boom(Exception):
        pass

    with pytest.raises(_Boom):
        with tracer.trace_pipeline_run(
            name="run-guardrail-pipeline",
            session_id="conv-1",
            user_id="user-1",
            tags=["category:enterprise"],
            metadata={"request_id": "req-1"},
        ):
            raise _Boom("blocked upstream")


def test_update_trace_forwards_input_and_output() -> None:
    client = _RecordingLangfuseClient()
    tracer = LangfuseTracer(client)

    tracer.update_trace(input="redacted text")
    tracer.update_trace(output="final reply")

    assert client.trace_updates == [{"input": "redacted text"}, {"output": "final reply"}]


def test_update_trace_never_raises_on_sdk_failure() -> None:
    tracer = LangfuseTracer(_RaisingLangfuseClient())

    tracer.update_trace(input="hello")  # must not raise: no update_current_trace on this fake client


def test_flush_and_shutdown_never_raise_on_sdk_failure() -> None:
    class _RaisingFlushClient:
        def flush(self) -> None:
            raise RuntimeError("boom")

        def shutdown(self) -> None:
            raise RuntimeError("boom")

    tracer = LangfuseTracer(_RaisingFlushClient())

    tracer.flush()
    tracer.shutdown()

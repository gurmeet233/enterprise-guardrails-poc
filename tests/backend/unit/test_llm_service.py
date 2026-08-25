"""
Unit tests for `LLMService`: verifies it delegates to the configured
`LLMProvider` and writes a `GuardrailAuditLogRecord` (stage=llm) for every
call — success or failure — mirroring `test_policy_service.py`.
"""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from prometheus_client import REGISTRY
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.interfaces.llm_provider import LLMProvider
from backend.models.common import Verdict
from backend.models.guardrail import GuardrailContext
from backend.models.llm import LLMChunk, LLMMessage, LLMRequest, LLMResponse, LLMUsage, ModelInfo
from backend.models.orm import Base
from backend.observability.langfuse_tracer import LangfuseTracer
from backend.repositories.guardrail_audit_log_repository import GuardrailAuditLogRepository
from backend.services.llm_service import LLMService
from backend.utils.exceptions import LLMProviderError, LLMTimeoutError

CONTEXT = GuardrailContext(request_id="req-1", conversation_id="conv-1")
REQUEST = LLMRequest(messages=[LLMMessage(role="user", content="hello")])


class _RecordingLangfuseTracer(LangfuseTracer):
    """A `LangfuseTracer` that records calls instead of talking to any SDK —
    constructed without a real client since `trace_generation` is fully
    overridden here."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def trace_generation(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


class _StubLLMProvider(LLMProvider):
    def __init__(
        self,
        response: LLMResponse | None = None,
        chunks: list[LLMChunk] | None = None,
        error: Exception | None = None,
    ) -> None:
        self._response = response
        self._chunks = chunks or []
        self._error = error

    async def generate(self, request: LLMRequest) -> LLMResponse:
        if self._error is not None:
            raise self._error
        assert self._response is not None
        return self._response

    async def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        if self._error is not None:
            raise self._error
        for chunk in self._chunks:
            yield chunk

    def get_model_info(self) -> ModelInfo:
        return ModelInfo(provider_name="openai", model_name="gpt-4o")

    def get_provider_name(self) -> str:
        return "openai"


def _make_repository() -> GuardrailAuditLogRepository:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return GuardrailAuditLogRepository(Session(bind=engine))


@pytest.mark.asyncio
async def test_generate_success_records_allow_audit_log() -> None:
    repository = _make_repository()
    response = LLMResponse(
        content="hi",
        model="gpt-4o",
        usage=LLMUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        finish_reason="stop",
        latency_ms=42.0,
        raw_provider_metadata={"retry_count": 0},
    )
    service = LLMService(llm_provider=_StubLLMProvider(response=response), audit_log_repository=repository)

    returned = await service.generate(REQUEST, CONTEXT)

    assert returned is response
    rows = repository.list()
    assert len(rows) == 1
    assert rows[0].stage == "llm"
    assert rows[0].verdict == "allow"
    assert rows[0].provider_name == "openai"
    assert rows[0].request_id == "req-1"
    details = json.loads(rows[0].details_json)
    assert details["model"] == "gpt-4o"
    assert details["usage"]["total_tokens"] == 2
    assert details["latency_ms"] == 42.0


@pytest.mark.asyncio
async def test_generate_failure_records_block_audit_log_and_reraises() -> None:
    repository = _make_repository()
    error = LLMTimeoutError("OpenAI timed out after 30s")
    service = LLMService(llm_provider=_StubLLMProvider(error=error), audit_log_repository=repository)

    with pytest.raises(LLMTimeoutError):
        await service.generate(REQUEST, CONTEXT)

    rows = repository.list()
    assert len(rows) == 1
    assert rows[0].verdict == "block"
    details = json.loads(rows[0].details_json)
    assert details["error_code"] == "LLM_TIMEOUT"


@pytest.mark.asyncio
async def test_generate_provider_error_records_block_audit_log() -> None:
    repository = _make_repository()
    error = LLMProviderError("OpenAI request failed with 500: boom")
    service = LLMService(llm_provider=_StubLLMProvider(error=error), audit_log_repository=repository)

    with pytest.raises(LLMProviderError):
        await service.generate(REQUEST, CONTEXT)

    rows = repository.list()
    assert rows[0].verdict == "block"
    assert json.loads(rows[0].details_json)["error_code"] == "LLM_PROVIDER_ERROR"


@pytest.mark.asyncio
async def test_stream_success_records_allow_audit_log_with_final_usage() -> None:
    repository = _make_repository()
    chunks = [
        LLMChunk(delta="Hel"),
        LLMChunk(delta="lo"),
        LLMChunk(delta="", is_final=True, usage=LLMUsage(prompt_tokens=3, completion_tokens=1, total_tokens=4)),
    ]
    service = LLMService(llm_provider=_StubLLMProvider(chunks=chunks), audit_log_repository=repository)

    received = [chunk async for chunk in service.stream(REQUEST, CONTEXT)]

    assert "".join(c.delta for c in received) == "Hello"
    rows = repository.list()
    assert len(rows) == 1
    assert rows[0].verdict == "allow"
    assert json.loads(rows[0].details_json)["usage"]["total_tokens"] == 4


@pytest.mark.asyncio
async def test_stream_failure_records_block_audit_log_and_reraises() -> None:
    repository = _make_repository()
    error = LLMProviderError("OpenAI streaming request failed: boom")
    service = LLMService(llm_provider=_StubLLMProvider(error=error), audit_log_repository=repository)

    with pytest.raises(LLMProviderError):
        async for _ in service.stream(REQUEST, CONTEXT):
            pass

    rows = repository.list()
    assert len(rows) == 1
    assert rows[0].verdict == "block"


@pytest.mark.asyncio
async def test_generate_success_traces_to_langfuse() -> None:
    response = LLMResponse(
        content="hi",
        model="gpt-4o",
        usage=LLMUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        latency_ms=42.0,
    )
    langfuse = _RecordingLangfuseTracer()
    service = LLMService(
        llm_provider=_StubLLMProvider(response=response),
        audit_log_repository=_make_repository(),
        langfuse_tracer=langfuse,
    )

    await service.generate(REQUEST, CONTEXT)

    assert len(langfuse.calls) == 1
    call = langfuse.calls[0]
    assert call["name"] == "generate-response"
    assert call["model"] == "gpt-4o"
    assert call["output"] == "hi"
    assert call["usage_details"] == {"input": 1, "output": 1, "total": 2}
    assert call["metadata"]["conversation_id"] == "conv-1"


@pytest.mark.asyncio
async def test_generate_failure_traces_error_to_langfuse() -> None:
    error = LLMTimeoutError("OpenAI timed out after 30s")
    langfuse = _RecordingLangfuseTracer()
    service = LLMService(
        llm_provider=_StubLLMProvider(error=error),
        audit_log_repository=_make_repository(),
        langfuse_tracer=langfuse,
    )

    with pytest.raises(LLMTimeoutError):
        await service.generate(REQUEST, CONTEXT)

    assert len(langfuse.calls) == 1
    assert langfuse.calls[0]["level"] == "ERROR"
    assert langfuse.calls[0]["status_message"] == error.message


@pytest.mark.asyncio
async def test_generate_success_without_langfuse_tracer_does_not_raise() -> None:
    # `langfuse_tracer` defaults to None — the common case, since Langfuse
    # is unconfigured unless both keys are set.
    response = LLMResponse(content="hi", model="gpt-4o")
    service = LLMService(llm_provider=_StubLLMProvider(response=response), audit_log_repository=_make_repository())

    returned = await service.generate(REQUEST, CONTEXT)

    assert returned is response


@pytest.mark.asyncio
async def test_generate_success_records_token_metrics() -> None:
    response = LLMResponse(
        content="hi",
        model="gpt-4o-metrics-test",
        usage=LLMUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
    )
    labels = {"model": "gpt-4o-metrics-test", "token_type": "total"}
    before = REGISTRY.get_sample_value("eagg_llm_tokens_total", labels) or 0.0

    service = LLMService(llm_provider=_StubLLMProvider(response=response), audit_log_repository=_make_repository())
    await service.generate(REQUEST, CONTEXT)

    assert REGISTRY.get_sample_value("eagg_llm_tokens_total", labels) == before + 15

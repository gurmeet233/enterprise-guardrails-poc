"""
Behavioral tests for `OpenAIAdapter`. `httpx.AsyncClient.post`/`.stream` are
monkeypatched to return canned responses so these run without a real
OpenAI account, per the "mock at the transport boundary" testing
convention (see `test_opa_adapter.py`).
"""

import asyncio
import time
from collections.abc import Callable

import httpx
import pytest

from backend.adapters.llm.openai_adapter import OpenAIAdapter
from backend.adapters.llm.rate_limiter import RateLimiter
from backend.models.llm import LLMMessage, LLMRequest
from backend.utils.exceptions import LLMProviderError, LLMTimeoutError


def _make_adapter(**overrides: object) -> OpenAIAdapter:
    defaults: dict = {
        "api_key": "test-key",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o",
        "timeout_seconds": 5,
        "max_retries": 2,
        "retry_backoff_base_seconds": 0.01,
        "retry_backoff_max_seconds": 0.02,
        # Effectively unlimited so ordinary tests never hit the shared,
        # process-wide rate limiter bucket (see `test_rate_limiter_*` below
        # for direct, clock-mocked coverage of that behavior).
        "rate_limit_requests_per_minute": 1_000_000,
        "max_concurrent_requests": 1_000_000,
    }
    defaults.update(overrides)
    return OpenAIAdapter(**defaults)


def _request(text: str = "hello") -> LLMRequest:
    return LLMRequest(messages=[LLMMessage(role="user", content=text)])


def _sequenced_post(responses: list[httpx.Response]) -> Callable:
    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        return responses.pop(0)

    return post


def _failing_post(side_effect: Exception) -> Callable:
    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        raise side_effect

    return post


def test_get_provider_name() -> None:
    assert _make_adapter().get_provider_name() == "openai"


def test_get_model_info_known_model() -> None:
    info = _make_adapter(model="gpt-4o").get_model_info()
    assert info.provider_name == "openai"
    assert info.model_name == "gpt-4o"
    assert info.context_window == 128_000
    assert info.supports_streaming is True


def test_get_model_info_unknown_model_has_no_context_window() -> None:
    info = _make_adapter(model="some-custom-finetune").get_model_info()
    assert info.context_window is None


@pytest.mark.asyncio
async def test_generate_success(monkeypatch: pytest.MonkeyPatch) -> None:
    body = {
        "id": "chatcmpl-1",
        "model": "gpt-4o",
        "choices": [{"message": {"content": "Hi there"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
    }
    monkeypatch.setattr(httpx.AsyncClient, "post", _sequenced_post([httpx.Response(200, json=body)]))

    response = await _make_adapter().generate(_request())

    assert response.content == "Hi there"
    assert response.model == "gpt-4o"
    assert response.finish_reason == "stop"
    assert response.usage is not None
    assert response.usage.total_tokens == 13
    assert response.latency_ms is not None and response.latency_ms >= 0
    assert response.raw_provider_metadata["retry_count"] == 0


@pytest.mark.asyncio
async def test_generate_retries_on_429_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = [
        httpx.Response(429, headers={"retry-after": "0"}),
        httpx.Response(
            200,
            json={"model": "gpt-4o", "choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]},
        ),
    ]
    monkeypatch.setattr(httpx.AsyncClient, "post", _sequenced_post(responses))

    response = await _make_adapter().generate(_request())

    assert response.content == "ok"
    assert response.raw_provider_metadata["retry_count"] == 1


@pytest.mark.asyncio
async def test_generate_retries_exhausted_raises_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = [httpx.Response(500, json={"error": {"message": "boom"}}) for _ in range(2)]
    monkeypatch.setattr(httpx.AsyncClient, "post", _sequenced_post(responses))

    with pytest.raises(LLMProviderError):
        await _make_adapter(max_retries=1).generate(_request())


@pytest.mark.asyncio
async def test_generate_non_retryable_error_fails_immediately(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        calls.append(1)
        return httpx.Response(401, json={"error": {"message": "invalid api key"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    with pytest.raises(LLMProviderError):
        await _make_adapter(max_retries=2).generate(_request())

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_generate_timeout_raises_llm_timeout_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx.AsyncClient, "post", _failing_post(httpx.ConnectTimeout("timed out"))
    )

    with pytest.raises(LLMTimeoutError):
        await _make_adapter(max_retries=0).generate(_request())


@pytest.mark.asyncio
async def test_generate_malformed_response_raises_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _sequenced_post([httpx.Response(200, json={})]))

    with pytest.raises(LLMProviderError):
        await _make_adapter().generate(_request())


class _FakeStreamResponse:
    def __init__(self, lines: list[str], status_code: int = 200) -> None:
        self.status_code = status_code
        self._lines = lines

    async def aiter_lines(self):  # type: ignore[no-untyped-def]
        for line in self._lines:
            yield line

    async def aread(self) -> bytes:
        return b'{"error": {"message": "unauthorized"}}'

    def json(self) -> dict:
        return {"error": {"message": "unauthorized"}}

    @property
    def text(self) -> str:
        return "unauthorized"


class _FakeStreamContextManager:
    def __init__(self, response: _FakeStreamResponse) -> None:
        self._response = response

    async def __aenter__(self) -> _FakeStreamResponse:
        return self._response

    async def __aexit__(self, *exc_info: object) -> bool:
        return False


def _mock_stream(lines: list[str], status_code: int = 200) -> Callable:
    def stream(self: httpx.AsyncClient, method: str, url: str, **kwargs: object) -> _FakeStreamContextManager:
        return _FakeStreamContextManager(_FakeStreamResponse(lines, status_code))

    return stream


@pytest.mark.asyncio
async def test_stream_yields_deltas_and_final_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    lines = [
        'data: {"choices":[{"delta":{"content":"Hel"}}]}',
        'data: {"choices":[{"delta":{"content":"lo"}}]}',
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}',
        'data: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7}}',
        "data: [DONE]",
    ]
    monkeypatch.setattr(httpx.AsyncClient, "stream", _mock_stream(lines))

    chunks = [chunk async for chunk in _make_adapter().stream(_request())]

    content = "".join(chunk.delta for chunk in chunks)
    assert content == "Hello"
    final_with_usage = next(chunk for chunk in chunks if chunk.usage is not None)
    assert final_with_usage.usage.total_tokens == 7
    assert any(chunk.is_final for chunk in chunks)


@pytest.mark.asyncio
async def test_stream_http_error_raises_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "stream", _mock_stream([], status_code=401))

    with pytest.raises(LLMProviderError):
        async for _ in _make_adapter().stream(_request()):
            pass


@pytest.mark.asyncio
async def test_rate_limiter_paces_requests_per_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_now = [1_000.0]
    monkeypatch.setattr(time, "monotonic", lambda: fake_now[0])

    sleep_calls: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleep_calls.append(seconds)
        fake_now[0] += seconds

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    limiter = RateLimiter(requests_per_minute=2, max_concurrent=5)
    async with limiter:
        pass
    async with limiter:
        pass
    async with limiter:
        pass

    assert len(sleep_calls) == 1
    assert sleep_calls[0] == pytest.approx(60.0, abs=0.01)


@pytest.mark.asyncio
async def test_rate_limiter_allows_burst_under_the_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_now = [2_000.0]
    monkeypatch.setattr(time, "monotonic", lambda: fake_now[0])

    async def fail_sleep(seconds: float) -> None:
        raise AssertionError("should not sleep")

    monkeypatch.setattr(asyncio, "sleep", fail_sleep)

    limiter = RateLimiter(requests_per_minute=5, max_concurrent=5)
    for _ in range(5):
        async with limiter:
            pass

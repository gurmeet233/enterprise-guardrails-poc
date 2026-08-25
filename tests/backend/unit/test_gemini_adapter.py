"""
Behavioral tests for `GeminiAdapter`. `httpx.AsyncClient.post`/`.stream` are
monkeypatched to return canned responses, and `google.auth.default` is
monkeypatched to a fake credential so these run without real GCP ADC, per
the "mock at the transport boundary" testing convention (see
`test_openai_adapter.py`).
"""

from collections.abc import Callable

import google.auth
import google.auth.exceptions
import httpx
import pytest

from backend.adapters.llm.gemini_adapter import GeminiAdapter
from backend.models.llm import LLMMessage, LLMRequest
from backend.utils.exceptions import LLMProviderError, LLMTimeoutError


class _FakeCredentials:
    def __init__(self, token: str = "fake-token", valid: bool = True) -> None:
        self.token = token
        self.valid = valid
        self.refresh_calls = 0

    def refresh(self, request: object) -> None:
        self.refresh_calls += 1
        self.valid = True
        self.token = "refreshed-token"


@pytest.fixture(autouse=True)
def _fake_adc(monkeypatch: pytest.MonkeyPatch) -> _FakeCredentials:
    credentials = _FakeCredentials()
    monkeypatch.setattr(google.auth, "default", lambda scopes=None: (credentials, "fake-project"))
    return credentials


def _make_adapter(**overrides: object) -> GeminiAdapter:
    defaults: dict = {
        "project_id": "test-project",
        "location": "us-central1",
        "model": "gemini-2.5-flash",
        "timeout_seconds": 5,
        "max_retries": 2,
        "retry_backoff_base_seconds": 0.01,
        "retry_backoff_max_seconds": 0.02,
        "rate_limit_requests_per_minute": 1_000_000,
        "max_concurrent_requests": 1_000_000,
    }
    defaults.update(overrides)
    return GeminiAdapter(**defaults)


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


def test_construction_does_not_resolve_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    # `get_llm_provider()` is called unconditionally at app shutdown
    # (`backend/main.py`) even if no chat request ever ran — construction
    # must not touch ADC, or a process that never used Gemini would fail
    # shutdown for an unrelated reason.
    def _fail_if_called(scopes: object = None) -> None:
        raise AssertionError("google.auth.default should not be called during __init__")

    monkeypatch.setattr(google.auth, "default", _fail_if_called)

    adapter = _make_adapter()

    assert adapter.get_provider_name() == "gemini"


@pytest.mark.asyncio
async def test_missing_credentials_raise_llm_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise_default_credentials_error(scopes: object = None) -> None:
        raise google.auth.exceptions.DefaultCredentialsError("no ADC found")

    monkeypatch.setattr(google.auth, "default", _raise_default_credentials_error)

    with pytest.raises(LLMProviderError):
        await _make_adapter().generate(_request())


def test_get_provider_name() -> None:
    assert _make_adapter().get_provider_name() == "gemini"


def test_get_model_info_known_model() -> None:
    info = _make_adapter(model="gemini-2.5-flash").get_model_info()
    assert info.provider_name == "gemini"
    assert info.model_name == "gemini-2.5-flash"
    assert info.context_window == 1_048_576
    assert info.supports_streaming is True


def test_get_model_info_unknown_model_has_no_context_window() -> None:
    info = _make_adapter(model="some-future-model").get_model_info()
    assert info.context_window is None


@pytest.mark.asyncio
async def test_generate_success(monkeypatch: pytest.MonkeyPatch) -> None:
    body = {
        "candidates": [
            {"content": {"role": "model", "parts": [{"text": "Hi there"}]}, "finishReason": "STOP"}
        ],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3, "totalTokenCount": 13},
        "modelVersion": "gemini-2.5-flash-001",
    }
    monkeypatch.setattr(httpx.AsyncClient, "post", _sequenced_post([httpx.Response(200, json=body)]))

    response = await _make_adapter().generate(_request())

    assert response.content == "Hi there"
    assert response.model == "gemini-2.5-flash"
    assert response.finish_reason == "STOP"
    assert response.usage is not None
    assert response.usage.total_tokens == 13
    assert response.latency_ms is not None and response.latency_ms >= 0
    assert response.raw_provider_metadata["retry_count"] == 0


@pytest.mark.asyncio
async def test_generate_maps_system_and_assistant_roles(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        captured.update(kwargs)
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}]}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    request = LLMRequest(
        messages=[
            LLMMessage(role="system", content="Be terse."),
            LLMMessage(role="user", content="Hi"),
            LLMMessage(role="assistant", content="Hello"),
        ]
    )
    await _make_adapter().generate(request)

    payload = captured["json"]
    assert payload["systemInstruction"] == {"parts": [{"text": "Be terse."}]}
    assert payload["contents"] == [
        {"role": "user", "parts": [{"text": "Hi"}]},
        {"role": "model", "parts": [{"text": "Hello"}]},
    ]


@pytest.mark.asyncio
async def test_generate_retries_on_429_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = [
        httpx.Response(429, headers={"retry-after": "0"}),
        httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}]},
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
        return httpx.Response(401, json={"error": {"message": "invalid credentials"}})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    with pytest.raises(LLMProviderError):
        await _make_adapter(max_retries=2).generate(_request())

    assert len(calls) == 1


@pytest.mark.asyncio
async def test_generate_timeout_raises_llm_timeout_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _failing_post(httpx.ConnectTimeout("timed out")))

    with pytest.raises(LLMTimeoutError):
        await _make_adapter(max_retries=0).generate(_request())


@pytest.mark.asyncio
async def test_generate_malformed_response_raises_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _sequenced_post([httpx.Response(200, json={})]))

    with pytest.raises(LLMProviderError):
        await _make_adapter().generate(_request())


@pytest.mark.asyncio
async def test_generate_refreshes_expired_credentials(
    monkeypatch: pytest.MonkeyPatch, _fake_adc: _FakeCredentials
) -> None:
    _fake_adc.valid = False
    captured: dict = {}

    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        captured.update(kwargs)
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}, "finishReason": "STOP"}]}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    await _make_adapter().generate(_request())

    assert _fake_adc.refresh_calls == 1
    assert captured["headers"]["Authorization"] == "Bearer refreshed-token"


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
        'data: {"candidates":[{"content":{"parts":[{"text":"Hel"}]}}]}',
        'data: {"candidates":[{"content":{"parts":[{"text":"lo"}]}}]}',
        'data: {"candidates":[{"content":{"parts":[{"text":""}]},"finishReason":"STOP"}],'
        '"usageMetadata":{"promptTokenCount":5,"candidatesTokenCount":2,"totalTokenCount":7}}',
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

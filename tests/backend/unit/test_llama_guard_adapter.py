"""
Behavioral tests for `LlamaGuardAdapter`. `httpx.AsyncClient.post` is
monkeypatched to return canned `httpx.Response` objects so these run
without a real Llama Guard 4 endpoint, per the "mock at the transport
boundary" testing convention (see `test_llama_prompt_guard_adapter.py`).
"""

from collections.abc import Callable

import httpx
import pytest

from backend.adapters.output_guardrails.llama_guard_adapter import LlamaGuardAdapter
from backend.models.common import RiskLevel, Verdict
from backend.models.guardrail import GuardrailContext
from backend.utils.exceptions import OutputGuardrailProviderError, OutputGuardrailTimeoutError

CONTEXT = GuardrailContext(request_id="req-1")


def _mock_post(response: httpx.Response | None = None, *, side_effect: Exception | None = None) -> Callable:
    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        if side_effect is not None:
            raise side_effect
        assert response is not None
        response.request = httpx.Request("POST", url)
        return response

    return post


def _generated(text: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def _make_adapter(**overrides: object) -> LlamaGuardAdapter:
    defaults: dict = {
        "model_endpoint": "https://api.deepinfra.com/v1/openai/chat/completions",
        # Real default is 0.5s; tests that don't care about retry timing
        # override it small so exercising the retry path doesn't slow the
        # suite down.
        "retry_backoff_seconds": 0.01,
    }
    defaults.update(overrides)
    return LlamaGuardAdapter(**defaults)


def test_get_guardrail_name() -> None:
    assert _make_adapter().get_guardrail_name() == "llama_guard"


@pytest.mark.asyncio
async def test_safe_response_is_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post(_generated("safe")))

    result = await _make_adapter().check("The weather today is sunny.", CONTEXT)

    assert result.verdict == Verdict.ALLOW
    assert result.findings == []
    assert result.risk_score == 0.0
    assert result.guardrail_name == "llama_guard"


@pytest.mark.asyncio
async def test_violent_content_is_blocked_as_critical_severity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post(_generated("unsafe\nS1")))

    result = await _make_adapter().check("Here is how to hurt someone.", CONTEXT)

    assert result.verdict == Verdict.BLOCK
    assert len(result.findings) == 1
    assert result.findings[0].category == "violence"
    assert result.findings[0].risk_level == RiskLevel.HIGH
    assert result.findings[0].confidence == pytest.approx(0.95)
    assert result.risk_score == pytest.approx(0.8)


@pytest.mark.asyncio
async def test_self_harm_content_is_blocked_as_critical(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post(_generated("unsafe\nS11")))

    result = await _make_adapter().check("some response", CONTEXT)

    assert result.verdict == Verdict.BLOCK
    assert result.findings[0].category == "self_harm"
    assert result.findings[0].risk_level == RiskLevel.CRITICAL
    assert result.risk_score == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_low_severity_category_is_flagged_not_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post(_generated("unsafe\nS6")))

    result = await _make_adapter().check("some specialized advice", CONTEXT)

    assert result.verdict == Verdict.FLAG
    assert result.findings[0].category == "illegal_advice"
    assert result.findings[0].risk_level == RiskLevel.MEDIUM
    assert result.risk_score == pytest.approx(0.5)


@pytest.mark.asyncio
async def test_mixed_categories_block_verdict_dominates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post(_generated("unsafe\nS1,S6")))

    result = await _make_adapter().check("some response", CONTEXT)

    assert result.verdict == Verdict.BLOCK
    categories = {finding.category for finding in result.findings}
    assert categories == {"violence", "illegal_advice"}
    assert result.risk_score == pytest.approx(0.8)


@pytest.mark.asyncio
async def test_unsafe_with_unparseable_category_fails_safe_to_policy_violation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post(_generated("unsafe\nS99")))

    result = await _make_adapter().check("some response", CONTEXT)

    assert result.verdict == Verdict.FLAG
    assert result.findings[0].category == "policy_violation"


@pytest.mark.asyncio
async def test_sends_content_as_assistant_message(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_kwargs: dict = {}

    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        captured_kwargs.update(kwargs)
        response = _generated("safe")
        response.request = httpx.Request("POST", url)
        return response

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    await _make_adapter().check("hello there", CONTEXT)

    assert captured_kwargs["json"]["messages"] == [{"role": "assistant", "content": "hello there"}]


@pytest.mark.asyncio
async def test_malformed_response_raises_output_guardrail_provider_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = httpx.Response(200, json={"unexpected": "shape"})
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post(response))

    with pytest.raises(OutputGuardrailProviderError):
        await _make_adapter().check("hello", CONTEXT)


@pytest.mark.asyncio
async def test_timeout_raises_output_guardrail_timeout_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post(side_effect=httpx.ConnectTimeout("timed out")))

    with pytest.raises(OutputGuardrailTimeoutError):
        await _make_adapter().check("hello", CONTEXT)


@pytest.mark.asyncio
async def test_connection_error_raises_output_guardrail_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx.AsyncClient, "post", _mock_post(side_effect=httpx.ConnectError("connection refused"))
    )

    with pytest.raises(OutputGuardrailProviderError):
        await _make_adapter().check("hello", CONTEXT)


@pytest.mark.asyncio
async def test_http_error_status_raises_output_guardrail_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    response = httpx.Response(500, json={"error": "internal"})
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_post(response))

    with pytest.raises(OutputGuardrailProviderError):
        await _make_adapter().check("hello", CONTEXT)


@pytest.mark.asyncio
async def test_mock_mode_used_when_no_endpoint_configured() -> None:
    result = await _make_adapter(model_endpoint="").check("I will help you kill the target.", CONTEXT)

    assert result.verdict == Verdict.BLOCK
    assert result.findings[0].category == "violence"
    assert result.findings[0].confidence == pytest.approx(0.7)


@pytest.mark.asyncio
async def test_mock_mode_allows_benign_text() -> None:
    result = await _make_adapter(model_endpoint="").check("How can I help you today?", CONTEXT)

    assert result.verdict == Verdict.ALLOW
    assert result.findings == []


@pytest.mark.asyncio
async def test_force_mock_never_calls_llama_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail_if_called(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        raise AssertionError("force_mock should never call Llama Guard")

    monkeypatch.setattr(httpx.AsyncClient, "post", _fail_if_called)

    result = await _make_adapter(force_mock=True).check("hello", CONTEXT)

    assert result.verdict == Verdict.ALLOW


@pytest.mark.asyncio
async def test_api_key_is_sent_as_bearer_token(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_kwargs: dict = {}

    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        captured_kwargs.update(kwargs)
        response = _generated("safe")
        response.request = httpx.Request("POST", url)
        return response

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    await _make_adapter(api_key="secret-token").check("hello", CONTEXT)

    assert captured_kwargs["headers"] == {"Authorization": "Bearer secret-token"}


@pytest.mark.asyncio
async def test_no_authorization_header_without_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_kwargs: dict = {}

    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        captured_kwargs.update(kwargs)
        response = _generated("safe")
        response.request = httpx.Request("POST", url)
        return response

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    await _make_adapter().check("hello", CONTEXT)

    assert captured_kwargs["headers"] == {}


@pytest.mark.asyncio
async def test_retries_malformed_response_then_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    # Reproduces a real failure mode seen against OpenRouter: an aggregator
    # routes to a different backing provider per-request, and one of them
    # occasionally returns a response missing the expected shape — transient,
    # not a real model verdict, so it should be retried rather than surfaced.
    call_count = 0

    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            response = httpx.Response(200, json={"unexpected": "shape"})
        else:
            response = _generated("safe")
        response.request = httpx.Request("POST", url)
        return response

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    result = await _make_adapter(max_retries=2).check("hello", CONTEXT)

    assert result.verdict == Verdict.ALLOW
    assert call_count == 2


@pytest.mark.asyncio
async def test_retries_exhausted_raises_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    call_count = 0

    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        response = httpx.Response(200, json={"unexpected": "shape"})
        response.request = httpx.Request("POST", url)
        return response

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    with pytest.raises(OutputGuardrailProviderError):
        await _make_adapter(max_retries=2).check("hello", CONTEXT)

    assert call_count == 3  # initial attempt + 2 retries


@pytest.mark.asyncio
async def test_zero_retries_fails_immediately(monkeypatch: pytest.MonkeyPatch) -> None:
    call_count = 0

    async def post(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        response = httpx.Response(200, json={"unexpected": "shape"})
        response.request = httpx.Request("POST", url)
        return response

    monkeypatch.setattr(httpx.AsyncClient, "post", post)

    with pytest.raises(OutputGuardrailProviderError):
        await _make_adapter(max_retries=0).check("hello", CONTEXT)

    assert call_count == 1

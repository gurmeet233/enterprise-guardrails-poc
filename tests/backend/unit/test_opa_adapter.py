"""
Behavioral tests for `OPAAdapter`. `httpx.AsyncClient.post`/`.put` are
monkeypatched to return canned `httpx.Response` objects so these run
without a real OPA instance, per the "mock at the transport boundary"
testing convention (see `test_llama_prompt_guard_adapter.py`).
"""

from collections.abc import Callable

import httpx
import pytest

from backend.adapters.policy.opa_adapter import OPAAdapter
from backend.models.common import Verdict
from backend.models.policy import PolicyEvaluationRequest
from backend.utils.exceptions import PolicyEngineProviderError, PolicyEngineTimeoutError


def _mock_method(response: httpx.Response | None = None, *, side_effect: Exception | None = None) -> Callable:
    async def method(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        if side_effect is not None:
            raise side_effect
        assert response is not None
        response.request = httpx.Request("POST", url)
        return response

    return method


def _make_adapter(**overrides: object) -> OPAAdapter:
    defaults: dict = {"opa_server_url": "http://localhost:8181"}
    defaults.update(overrides)
    return OPAAdapter(**defaults)


def test_get_engine_name() -> None:
    assert _make_adapter().get_engine_name() == "opa"


@pytest.mark.asyncio
async def test_evaluate_allow_from_opa(monkeypatch: pytest.MonkeyPatch) -> None:
    response = httpx.Response(200, json={"result": {"verdict": "allow", "matched_rules": [], "reason": "ok"}})
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_method(response))

    decision = await _make_adapter().evaluate(
        PolicyEvaluationRequest(action="view", resource="doc:1", category="enterprise")
    )

    assert decision.verdict == Verdict.ALLOW
    assert decision.matched_rules == []
    assert decision.reason == "ok"


@pytest.mark.asyncio
async def test_evaluate_block_with_matched_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    response = httpx.Response(
        200,
        json={
            "result": {
                "verdict": "block",
                "matched_rules": [{"rule_id": "hc-block-phi-export", "description": "blocks PHI export"}],
                "reason": "blocked by healthcare policy",
            }
        },
    )
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_method(response))

    decision = await _make_adapter().evaluate(
        PolicyEvaluationRequest(action="export", resource="phi_record", category="healthcare")
    )

    assert decision.verdict == Verdict.BLOCK
    assert len(decision.matched_rules) == 1
    assert decision.matched_rules[0].rule_id == "hc-block-phi-export"


@pytest.mark.asyncio
async def test_evaluate_redact_escalate_log_only_verdicts_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    for verdict in ("redact", "escalate", "log_only"):
        response = httpx.Response(200, json={"result": {"verdict": verdict, "matched_rules": [], "reason": None}})
        monkeypatch.setattr(httpx.AsyncClient, "post", _mock_method(response))

        decision = await _make_adapter().evaluate(
            PolicyEvaluationRequest(action="view", resource="x", category="enterprise")
        )

        assert decision.verdict == Verdict(verdict)


@pytest.mark.asyncio
async def test_evaluate_no_policy_loaded_defaults_to_allow(monkeypatch: pytest.MonkeyPatch) -> None:
    response = httpx.Response(200, json={})
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_method(response))

    decision = await _make_adapter().evaluate(
        PolicyEvaluationRequest(action="view", resource="x", category="unloaded_category")
    )

    assert decision.verdict == Verdict.ALLOW
    assert "unloaded_category" in decision.reason


@pytest.mark.asyncio
async def test_evaluate_connection_error_falls_back_to_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx.AsyncClient, "post", _mock_method(side_effect=httpx.ConnectError("connection refused"))
    )

    decision = await _make_adapter().evaluate(
        PolicyEvaluationRequest(action="export", resource="phi_record", category="healthcare")
    )

    assert decision.verdict == Verdict.BLOCK
    assert "OPA unreachable" in decision.reason


@pytest.mark.asyncio
async def test_evaluate_timeout_falls_back_to_mock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_method(side_effect=httpx.ConnectTimeout("timed out")))

    decision = await _make_adapter().evaluate(
        PolicyEvaluationRequest(action="read", resource="unmatched", category="enterprise")
    )

    assert decision.verdict == Verdict.ALLOW
    assert "OPA unreachable" in decision.reason


@pytest.mark.asyncio
async def test_evaluate_http_error_status_raises_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    response = httpx.Response(500, json={"error": "internal"})
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_method(response))

    with pytest.raises(PolicyEngineProviderError):
        await _make_adapter().evaluate(PolicyEvaluationRequest(action="view", resource="x"))


@pytest.mark.asyncio
async def test_evaluate_malformed_response_raises_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    response = httpx.Response(200, json=[1, 2, 3])
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_method(response))

    with pytest.raises(PolicyEngineProviderError):
        await _make_adapter().evaluate(PolicyEvaluationRequest(action="view", resource="x"))


@pytest.mark.asyncio
async def test_evaluate_unknown_verdict_raises_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    response = httpx.Response(200, json={"result": {"verdict": "maybe", "matched_rules": [], "reason": None}})
    monkeypatch.setattr(httpx.AsyncClient, "post", _mock_method(response))

    with pytest.raises(PolicyEngineProviderError):
        await _make_adapter().evaluate(PolicyEvaluationRequest(action="view", resource="x"))


@pytest.mark.asyncio
async def test_force_mock_never_calls_opa(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail_if_called(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        raise AssertionError("force_mock should never call OPA")

    monkeypatch.setattr(httpx.AsyncClient, "post", _fail_if_called)

    decision = await _make_adapter(force_mock=True).evaluate(
        PolicyEvaluationRequest(action="export", resource="phi_record", category="healthcare")
    )

    assert decision.verdict == Verdict.BLOCK
    assert "forced mock mode" in decision.reason


@pytest.mark.asyncio
async def test_mock_default_allow_when_no_rule_matches() -> None:
    decision = await _make_adapter(force_mock=True).evaluate(
        PolicyEvaluationRequest(action="read", resource="something_boring", category="enterprise")
    )

    assert decision.verdict == Verdict.ALLOW
    assert decision.matched_rules == []


@pytest.mark.asyncio
async def test_load_policies_success(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, bytes]] = []

    async def put(self: httpx.AsyncClient, url: str, **kwargs: object) -> httpx.Response:
        calls.append((url, kwargs.get("content")))
        response = httpx.Response(200, json={})
        response.request = httpx.Request("PUT", url)
        return response

    monkeypatch.setattr(httpx.AsyncClient, "put", put)

    await _make_adapter().load_policies(category="healthcare", rego_source="package eagg.policy.healthcare")

    assert len(calls) == 1
    assert calls[0][0].endswith("/v1/policies/eagg-policy-healthcare")
    assert calls[0][1] == b"package eagg.policy.healthcare"


@pytest.mark.asyncio
async def test_load_policies_connection_error_raises_provider_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        httpx.AsyncClient, "put", _mock_method(side_effect=httpx.ConnectError("connection refused"))
    )

    with pytest.raises(PolicyEngineProviderError):
        await _make_adapter().load_policies(category="hr", rego_source="package eagg.policy.hr")


@pytest.mark.asyncio
async def test_load_policies_timeout_raises_timeout_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(httpx.AsyncClient, "put", _mock_method(side_effect=httpx.ConnectTimeout("timed out")))

    with pytest.raises(PolicyEngineTimeoutError):
        await _make_adapter().load_policies(category="hr", rego_source="package eagg.policy.hr")

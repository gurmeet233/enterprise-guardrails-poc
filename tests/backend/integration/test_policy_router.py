"""
Integration tests for `POST /api/v1/policies/evaluate`. The real
`PolicyEngine` dependency is overridden with a fake, same pattern as
`test_pii_router.py`, so this exercises router -> service -> audit-log
wiring without a live OPA instance.
"""

from fastapi.testclient import TestClient

from backend.config.dependencies import get_policy_engine
from backend.interfaces.policy_engine import PolicyEngine
from backend.main import app
from backend.models.policy import PolicyDecision, PolicyEvaluationRequest, PolicyRuleMatch


class _FakePolicyEngine(PolicyEngine):
    def __init__(self, decision: PolicyDecision) -> None:
        self._decision = decision

    async def evaluate(self, request: PolicyEvaluationRequest) -> PolicyDecision:
        return self._decision

    async def load_policies(self, category: str, rego_source: str) -> None:
        raise NotImplementedError

    def get_engine_name(self) -> str:
        return "opa"


def test_evaluate_policy_allow_returns_200() -> None:
    app.dependency_overrides[get_policy_engine] = lambda: _FakePolicyEngine(
        PolicyDecision(verdict="allow", reason="no matching rule")
    )
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/policies/evaluate",
                json={"action": "view", "resource": "doc:1", "category": "enterprise"},
            )
            assert response.status_code == 200
            assert response.json()["decision"]["verdict"] == "allow"
    finally:
        app.dependency_overrides.pop(get_policy_engine, None)


def test_evaluate_policy_block_returns_403_with_error_envelope() -> None:
    decision = PolicyDecision(
        verdict="block",
        matched_rules=[PolicyRuleMatch(rule_id="hc-block-phi-export", description="blocks PHI export")],
        reason="blocked by healthcare policy",
    )
    app.dependency_overrides[get_policy_engine] = lambda: _FakePolicyEngine(decision)
    try:
        with TestClient(app) as client:
            response = client.post(
                "/api/v1/policies/evaluate",
                json={"action": "export", "resource": "phi_record", "category": "healthcare"},
            )
            assert response.status_code == 403
            body = response.json()
            assert body["error"]["code"] == "POLICY_DENIED"
            assert body["error"]["details"]["matched_rules"][0]["rule_id"] == "hc-block-phi-export"
    finally:
        app.dependency_overrides.pop(get_policy_engine, None)


def test_evaluate_policy_without_configured_engine_returns_501() -> None:
    app.dependency_overrides[get_policy_engine] = lambda: None
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/policies/evaluate", json={"action": "view", "resource": "doc:1"})
            assert response.status_code == 501
    finally:
        app.dependency_overrides.pop(get_policy_engine, None)

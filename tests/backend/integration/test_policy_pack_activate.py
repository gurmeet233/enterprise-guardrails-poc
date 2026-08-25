"""
Integration test for `POST /api/v1/policy-packs/{id}/activate`. The real
`PolicyEngine` dependency is overridden with a fake so this exercises
router -> service -> engine wiring (push rego, deactivate siblings)
without a live OPA instance.
"""

from fastapi.testclient import TestClient

from backend.config.dependencies import get_policy_engine
from backend.interfaces.policy_engine import PolicyEngine
from backend.main import app
from backend.models.policy import PolicyDecision, PolicyEvaluationRequest
from backend.utils.exceptions import PolicyEngineProviderError


class _FakePolicyEngine(PolicyEngine):
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.loaded: list[tuple[str, str]] = []

    async def evaluate(self, request: PolicyEvaluationRequest) -> PolicyDecision:
        raise NotImplementedError

    async def load_policies(self, category: str, rego_source: str) -> None:
        if self.fail:
            raise PolicyEngineProviderError("OPA unreachable")
        self.loaded.append((category, rego_source))

    def get_engine_name(self) -> str:
        return "opa"


def test_activate_policy_pack_pushes_rego_and_marks_active() -> None:
    fake_engine = _FakePolicyEngine()
    app.dependency_overrides[get_policy_engine] = lambda: fake_engine
    try:
        with TestClient(app) as client:
            create_response = client.post(
                "/api/v1/policy-packs",
                json={
                    "name": "healthcare-baseline",
                    "version": "1.0.0",
                    "category": "healthcare",
                    "is_active": False,
                    "rego_source": "package eagg.policy.healthcare",
                },
            )
            assert create_response.status_code == 201
            pack_id = create_response.json()["id"]

            activate_response = client.post(f"/api/v1/policy-packs/{pack_id}/activate")
            assert activate_response.status_code == 200
            assert activate_response.json()["is_active"] is True
            assert fake_engine.loaded == [("healthcare", "package eagg.policy.healthcare")]

            client.delete(f"/api/v1/policy-packs/{pack_id}")
    finally:
        app.dependency_overrides.pop(get_policy_engine, None)


def test_activate_policy_pack_surfaces_engine_failure_as_502() -> None:
    app.dependency_overrides[get_policy_engine] = lambda: _FakePolicyEngine(fail=True)
    try:
        with TestClient(app) as client:
            create_response = client.post(
                "/api/v1/policy-packs",
                json={"name": "hr-baseline", "version": "1.0.0", "category": "hr", "is_active": False},
            )
            pack_id = create_response.json()["id"]

            activate_response = client.post(f"/api/v1/policy-packs/{pack_id}/activate")
            assert activate_response.status_code == 502
            assert activate_response.json()["error"]["code"] == "POLICY_ENGINE_PROVIDER_ERROR"

            client.delete(f"/api/v1/policy-packs/{pack_id}")
    finally:
        app.dependency_overrides.pop(get_policy_engine, None)

"""
Integration tests for the REST skeleton over the new persistence models
(`AuditLog`, `RequestLog`, `PolicyPack`, `RiskAssessment`). Each uses
`with TestClient(app) as client:` so the lifespan's `create_all` runs
before any request — these endpoints do real SQLite reads/writes. `/chat`
is now implemented too (see `tests/backend/unit/test_chat_service.py` and
`test_guardrail_pipeline.py`) — it's not covered here since it requires a
real or mocked LLM provider, not just SQLite.
"""

from fastapi.testclient import TestClient

from backend.main import app


def test_audit_log_crud_flow() -> None:
    with TestClient(app) as client:
        create_response = client.post(
            "/api/v1/audit-logs",
            json={
                "action": "create",
                "entity_type": "policy_pack",
                "entity_id": "pack-1",
                "details": {"k": "v"},
            },
        )
        assert create_response.status_code == 201
        created = create_response.json()
        assert created["action"] == "create"
        assert created["details"] == {"k": "v"}

        get_response = client.get(f"/api/v1/audit-logs/{created['id']}")
        assert get_response.status_code == 200

        list_response = client.get("/api/v1/audit-logs")
        assert list_response.status_code == 200
        assert any(row["id"] == created["id"] for row in list_response.json())


def test_audit_log_not_found_returns_404() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/audit-logs/does-not-exist")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "RESOURCE_NOT_FOUND"


def test_risk_assessment_create_and_get() -> None:
    with TestClient(app) as client:
        create_response = client.post(
            "/api/v1/risk-assessments",
            json={"request_id": "req-1", "risk_level": "low", "risk_score": 0.1, "details": {}},
        )
        assert create_response.status_code == 201
        created = create_response.json()

        get_response = client.get(f"/api/v1/risk-assessments/{created['id']}")
        assert get_response.status_code == 200
        assert get_response.json()["risk_level"] == "low"


def test_policy_pack_full_crud_flow() -> None:
    with TestClient(app) as client:
        create_response = client.post(
            "/api/v1/policy-packs",
            json={"name": "baseline", "version": "1.0.0", "rules": [{"id": "r1"}]},
        )
        assert create_response.status_code == 201
        pack_id = create_response.json()["id"]

        update_response = client.patch(f"/api/v1/policy-packs/{pack_id}", json={"is_active": False})
        assert update_response.status_code == 200
        assert update_response.json()["is_active"] is False

        delete_response = client.delete(f"/api/v1/policy-packs/{pack_id}")
        assert delete_response.status_code == 204

        get_response = client.get(f"/api/v1/policy-packs/{pack_id}")
        assert get_response.status_code == 404


def test_request_logs_are_recorded_by_middleware() -> None:
    with TestClient(app) as client:
        client.get("/api/v1/health")
        list_response = client.get("/api/v1/request-logs")
        assert list_response.status_code == 200
        assert len(list_response.json()) >= 1

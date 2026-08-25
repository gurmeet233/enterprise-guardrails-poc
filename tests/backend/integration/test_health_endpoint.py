"""Integration smoke test — the health endpoint must work with zero configuration."""

from fastapi.testclient import TestClient

from backend.main import app


def test_health_endpoint_returns_ok() -> None:
    client = TestClient(app)
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"

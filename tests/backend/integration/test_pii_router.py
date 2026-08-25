"""
Integration tests for `POST /api/v1/pii/scan` and `/redact`. The real
`PIIDetector` dependency is overridden with a fake, same pattern as
`test_guardrail_router.py`, so this exercises router -> service ->
audit-log wiring without a live Google Sensitive Data Protection endpoint.
"""

from fastapi.testclient import TestClient

from backend.config.dependencies import get_pii_detector
from backend.interfaces.pii_detector import PIIDetector
from backend.main import app
from backend.models.common import RiskLevel
from backend.models.pii import PIIDetectionResult, PIIEntity


class _FakePIIDetector(PIIDetector):
    def __init__(self, result: PIIDetectionResult, redacted_text: str = "") -> None:
        self._result = result
        self._redacted_text = redacted_text

    async def detect(self, text: str) -> PIIDetectionResult:
        return self._result

    async def redact(self, text: str, entities: list[PIIEntity]) -> str:
        return self._redacted_text

    def get_detector_name(self) -> str:
        return "google_sensitive_data_protection"


def test_scan_pii_returns_detected_entities() -> None:
    entity = PIIEntity(
        entity_type="EMAIL", text="a@b.com", start_offset=6, end_offset=13,
        confidence=0.9, risk_level=RiskLevel.LOW,
    )
    fake_result = PIIDetectionResult(entities=[entity], contains_pii=True)
    app.dependency_overrides[get_pii_detector] = lambda: _FakePIIDetector(fake_result)
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/pii/scan", json={"text": "email a@b.com"})
            assert response.status_code == 200
            body = response.json()
            assert body["result"]["contains_pii"] is True
            assert body["result"]["entities"][0]["entity_type"] == "EMAIL"
    finally:
        app.dependency_overrides.pop(get_pii_detector, None)


def test_scan_pii_clean_text_returns_no_entities() -> None:
    app.dependency_overrides[get_pii_detector] = lambda: _FakePIIDetector(
        PIIDetectionResult(entities=[], contains_pii=False)
    )
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/pii/scan", json={"text": "nothing sensitive"})
            assert response.status_code == 200
            assert response.json()["result"]["contains_pii"] is False
    finally:
        app.dependency_overrides.pop(get_pii_detector, None)


def test_redact_pii_returns_masked_text_and_entity_count() -> None:
    entity = PIIEntity(entity_type="EMAIL", text="a@b.com", start_offset=6, end_offset=13, confidence=0.9)
    fake_result = PIIDetectionResult(entities=[entity], contains_pii=True)
    app.dependency_overrides[get_pii_detector] = lambda: _FakePIIDetector(
        fake_result, redacted_text="email [REDACTED]"
    )
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/pii/redact", json={"text": "email a@b.com"})
            assert response.status_code == 200
            body = response.json()
            assert body["redacted_text"] == "email [REDACTED]"
            assert body["entities_found"] == 1
    finally:
        app.dependency_overrides.pop(get_pii_detector, None)

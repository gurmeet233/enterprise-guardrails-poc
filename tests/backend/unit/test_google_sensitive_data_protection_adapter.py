"""
Behavioral tests for `GoogleSensitiveDataProtectionAdapter`.

Mock-mode tests (the bulk of coverage) exercise the local regex detector
directly — no GCP dependency needed. Real-mode tests monkeypatch the
module's lazily-imported `dlp_v2` with a fake client so the
inspect/error-handling code path is verified without the `google-cloud-dlp`
package installed or any network access.
"""

import types

import pytest

import backend.adapters.pii.google_sensitive_data_protection_adapter as adapter_module
from backend.adapters.pii.google_sensitive_data_protection_adapter import (
    GoogleSensitiveDataProtectionAdapter,
)
from backend.models.common import RiskLevel
from backend.models.pii import PIIMaskMode
from backend.utils.exceptions import PIIDetectionError, PIIDetectionTimeoutError


def _make_mock_adapter(**overrides: object) -> GoogleSensitiveDataProtectionAdapter:
    defaults: dict = {"project_id": "", "credentials_path": ""}
    defaults.update(overrides)
    return GoogleSensitiveDataProtectionAdapter(**defaults)


# --- Mode selection ---


def test_blank_credentials_selects_mock_mode() -> None:
    adapter = _make_mock_adapter()
    assert adapter._use_mock is True


def test_force_mock_overrides_configured_credentials() -> None:
    adapter = GoogleSensitiveDataProtectionAdapter(
        project_id="proj-1", credentials_path="/tmp/creds.json", force_mock=True
    )
    assert adapter._use_mock is True


def test_missing_dlp_package_selects_mock_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adapter_module, "dlp_v2", None)
    adapter = GoogleSensitiveDataProtectionAdapter(project_id="proj-1", credentials_path="/tmp/creds.json")
    assert adapter._use_mock is True


# --- Mock-mode detection: one test per required category ---


@pytest.mark.asyncio
async def test_detects_email() -> None:
    result = await _make_mock_adapter().detect("Contact me at jane.doe@example.com please")
    assert result.contains_pii is True
    assert result.entities[0].entity_type == "EMAIL"
    assert result.entities[0].text == "jane.doe@example.com"


@pytest.mark.asyncio
async def test_detects_phone() -> None:
    result = await _make_mock_adapter().detect("Call me at 415-555-0132 tomorrow")
    assert any(e.entity_type == "PHONE" for e in result.entities)


@pytest.mark.asyncio
async def test_detects_credit_card() -> None:
    result = await _make_mock_adapter().detect("Card number: 4111 1111 1111 1111")
    assert any(e.entity_type == "CREDIT_CARD" for e in result.entities)


@pytest.mark.asyncio
async def test_detects_passport() -> None:
    result = await _make_mock_adapter().detect("My passport number is X1234567")
    assert any(e.entity_type == "PASSPORT" for e in result.entities)


@pytest.mark.asyncio
async def test_detects_driving_license() -> None:
    result = await _make_mock_adapter().detect("License: DL-1234567")
    assert any(e.entity_type == "DRIVING_LICENSE" for e in result.entities)


@pytest.mark.asyncio
async def test_detects_ssn() -> None:
    result = await _make_mock_adapter().detect("SSN is 123-45-6789 on file")
    assert any(e.entity_type == "SSN" for e in result.entities)


@pytest.mark.asyncio
async def test_detects_bank_account() -> None:
    result = await _make_mock_adapter().detect("Wire funds to account 123456789012")
    assert any(e.entity_type == "BANK_ACCOUNT" for e in result.entities)


@pytest.mark.asyncio
async def test_detects_medical_record() -> None:
    result = await _make_mock_adapter().detect("Reference MRN-0045782 for the chart")
    assert any(e.entity_type == "MEDICAL_RECORD" for e in result.entities)


@pytest.mark.asyncio
async def test_detects_phi() -> None:
    result = await _make_mock_adapter().detect("Patient was diagnosed with type 2 diabetes last year")
    assert any(e.entity_type == "PHI" for e in result.entities)


@pytest.mark.asyncio
async def test_benign_text_has_no_entities() -> None:
    result = await _make_mock_adapter().detect("What's a good recipe for banana bread?")
    assert result.contains_pii is False
    assert result.entities == []


@pytest.mark.asyncio
async def test_overlapping_matches_are_deduped() -> None:
    # A bare 9-17 digit run also satisfies the bank-account heuristic; the
    # SSN pattern (with dashes) should win for this exact span, not both.
    result = await _make_mock_adapter().detect("SSN 123-45-6789 on file")
    spans = [(e.start_offset, e.end_offset) for e in result.entities]
    assert len(spans) == len(set(spans))


# --- Risk level configuration ---


@pytest.mark.asyncio
async def test_risk_level_overrides_are_applied() -> None:
    adapter = _make_mock_adapter(
        risk_level_overrides={"SSN": RiskLevel.CRITICAL}, default_risk_level=RiskLevel.LOW
    )
    result = await adapter.detect("SSN 123-45-6789")
    assert result.entities[0].risk_level == RiskLevel.CRITICAL


@pytest.mark.asyncio
async def test_default_risk_level_applies_when_no_override() -> None:
    adapter = _make_mock_adapter(risk_level_overrides={}, default_risk_level=RiskLevel.HIGH)
    result = await adapter.detect("jane@example.com")
    assert result.entities[0].risk_level == RiskLevel.HIGH


# --- Redaction modes ---


@pytest.mark.asyncio
async def test_redact_mode_replace() -> None:
    adapter = _make_mock_adapter(mask_mode=PIIMaskMode.REPLACE, replacement_text="[REDACTED]")
    text = "email jane@example.com now"
    result = await adapter.detect(text)
    redacted = await adapter.redact(text, result.entities)
    assert redacted == "email [REDACTED] now"


@pytest.mark.asyncio
async def test_redact_mode_redact_removes_span() -> None:
    adapter = _make_mock_adapter(mask_mode=PIIMaskMode.REDACT)
    text = "email jane@example.com now"
    result = await adapter.detect(text)
    redacted = await adapter.redact(text, result.entities)
    assert redacted == "email  now"


@pytest.mark.asyncio
async def test_redact_mode_mask_reveals_trailing_characters() -> None:
    adapter = _make_mock_adapter(mask_mode=PIIMaskMode.MASK, mask_character="*", mask_reveal_count=4)
    text = "card 4111 1111 1111 1111 exp"
    result = await adapter.detect(text)
    redacted = await adapter.redact(text, result.entities)
    assert redacted == "card ***************1111 exp"


@pytest.mark.asyncio
async def test_redact_mode_mask_fully_masks_short_entities() -> None:
    adapter = _make_mock_adapter(mask_mode=PIIMaskMode.MASK, mask_character="#", mask_reveal_count=4)
    text = "code AB123456"  # 8 chars, at/under reveal_count boundary case still handled
    result = await adapter.detect(text)
    redacted = await adapter.redact(text, result.entities)
    assert "AB123456" not in redacted


@pytest.mark.asyncio
async def test_redact_with_no_entities_returns_original_text() -> None:
    adapter = _make_mock_adapter()
    text = "nothing sensitive here"
    redacted = await adapter.redact(text, [])
    assert redacted == text


@pytest.mark.asyncio
async def test_redact_handles_multiple_entities_without_offset_drift() -> None:
    adapter = _make_mock_adapter(mask_mode=PIIMaskMode.REPLACE, replacement_text="[X]")
    text = "a@b.com then c@d.com"
    result = await adapter.detect(text)
    assert len(result.entities) == 2
    redacted = await adapter.redact(text, result.entities)
    assert redacted == "[X] then [X]"


def test_get_detector_name() -> None:
    assert _make_mock_adapter().get_detector_name() == "google_sensitive_data_protection"


# --- Real-mode path (fake DLP client, no network/package required) ---


def _fake_finding(info_type: str, likelihood: str, quote: str, start: int, end: int) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        info_type=types.SimpleNamespace(name=info_type),
        likelihood=types.SimpleNamespace(name=likelihood),
        quote=quote,
        location=types.SimpleNamespace(byte_range=types.SimpleNamespace(start=start, end=end)),
    )


def _install_fake_dlp(monkeypatch: pytest.MonkeyPatch, *, response=None, error: Exception | None = None) -> None:
    class _FakeClient:
        def inspect_content(self, request: dict) -> object:
            if error is not None:
                raise error
            return response

    fake_module = types.SimpleNamespace(
        DlpServiceClient=_FakeClient, Likelihood=types.SimpleNamespace(POSSIBLE="POSSIBLE")
    )
    monkeypatch.setattr(adapter_module, "dlp_v2", fake_module)


@pytest.mark.asyncio
async def test_real_mode_maps_findings_to_entities(monkeypatch: pytest.MonkeyPatch) -> None:
    response = types.SimpleNamespace(
        result=types.SimpleNamespace(
            findings=[_fake_finding("EMAIL_ADDRESS", "VERY_LIKELY", "jane@example.com", 11, 27)]
        )
    )
    _install_fake_dlp(monkeypatch, response=response)

    adapter = GoogleSensitiveDataProtectionAdapter(project_id="proj-1", credentials_path="/tmp/creds.json")
    assert adapter._use_mock is False

    result = await adapter.detect("Contact me: jane@example.com")

    assert result.contains_pii is True
    assert result.entities[0].entity_type == "EMAIL"
    assert result.entities[0].confidence == pytest.approx(0.95)


@pytest.mark.asyncio
async def test_real_mode_ignores_unmapped_info_types(monkeypatch: pytest.MonkeyPatch) -> None:
    response = types.SimpleNamespace(
        result=types.SimpleNamespace(findings=[_fake_finding("UNMAPPED_TYPE", "LIKELY", "x", 0, 1)])
    )
    _install_fake_dlp(monkeypatch, response=response)

    adapter = GoogleSensitiveDataProtectionAdapter(project_id="proj-1", credentials_path="/tmp/creds.json")
    result = await adapter.detect("x")

    assert result.entities == []
    assert result.contains_pii is False


@pytest.mark.asyncio
async def test_real_mode_client_error_raises_pii_detection_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_dlp(monkeypatch, error=RuntimeError("service unavailable"))
    adapter = GoogleSensitiveDataProtectionAdapter(project_id="proj-1", credentials_path="/tmp/creds.json")

    with pytest.raises(PIIDetectionError):
        await adapter.detect("hello")


@pytest.mark.asyncio
async def test_real_mode_timeout_raises_pii_detection_timeout_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    class _SlowClient:
        def inspect_content(self, request: dict) -> object:
            time.sleep(0.2)
            return types.SimpleNamespace(result=types.SimpleNamespace(findings=[]))

    fake_module = types.SimpleNamespace(
        DlpServiceClient=_SlowClient, Likelihood=types.SimpleNamespace(POSSIBLE="POSSIBLE")
    )
    monkeypatch.setattr(adapter_module, "dlp_v2", fake_module)

    adapter = GoogleSensitiveDataProtectionAdapter(
        project_id="proj-1", credentials_path="/tmp/creds.json", timeout_seconds=0.01
    )

    with pytest.raises(PIIDetectionTimeoutError):
        await adapter.detect("hello")

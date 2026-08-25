"""
Adapter for Google Cloud Sensitive Data Protection (the product formerly
branded Cloud DLP), used to detect and mask PII/PHI in user input and
model output before it's forwarded.

Implements `PIIDetector`. Calls the real `google-cloud-dlp` client when GCP
credentials are configured; otherwise — or when `force_mock=True` — falls
back to a local regex-based detector (`_use_mock`) so the gateway keeps
working, fully offline, without any GCP dependency installed or configured.
This is also what makes the adapter unit-testable without network access.
"""

import asyncio
import re
from typing import Any

from backend.interfaces.pii_detector import PIIDetector
from backend.models.common import RiskLevel
from backend.models.pii import PIIDetectionResult, PIIEntity, PIIMaskMode
from backend.utils.exceptions import PIIDetectionError, PIIDetectionTimeoutError

try:  # pragma: no cover - real-mode path; exercised via a fake client in tests
    from google.api_core.exceptions import GoogleAPICallError  # type: ignore[import-not-found]
    from google.cloud import dlp_v2  # type: ignore[attr-defined]
except ImportError:  # pragma: no cover
    dlp_v2 = None  # type: ignore[no-redef, assignment]
    GoogleAPICallError = Exception  # type: ignore[no-redef, misc, assignment]

# Canonical category (what the rest of the app sees on `PIIEntity.entity_type`)
# -> Google Sensitive Data Protection infoType name(s) requested/recognized.
_INFO_TYPES_BY_CATEGORY: dict[str, list[str]] = {
    "EMAIL": ["EMAIL_ADDRESS"],
    "PHONE": ["PHONE_NUMBER"],
    "CREDIT_CARD": ["CREDIT_CARD_NUMBER"],
    "PASSPORT": ["PASSPORT"],
    "DRIVING_LICENSE": ["US_DRIVERS_LICENSE_NUMBER"],
    "SSN": ["US_SOCIAL_SECURITY_NUMBER"],
    "BANK_ACCOUNT": ["US_BANK_ROUTING_MICR", "IBAN_CODE"],
    "MEDICAL_RECORD": ["MEDICAL_RECORD_NUMBER"],
    "PHI": ["US_HEALTHCARE_NPI"],
}
_CATEGORY_BY_INFO_TYPE = {
    info_type: category
    for category, info_types in _INFO_TYPES_BY_CATEGORY.items()
    for info_type in info_types
}

_LIKELIHOOD_CONFIDENCE = {
    "VERY_UNLIKELY": 0.1,
    "UNLIKELY": 0.3,
    "POSSIBLE": 0.6,
    "LIKELY": 0.8,
    "VERY_LIKELY": 0.95,
}

# Best-effort heuristics used only in mock mode (no GCP credentials
# configured, package unavailable, or `force_mock=True`). Real detection
# accuracy comes from Google Sensitive Data Protection once credentials are
# supplied — these patterns are intentionally permissive so the gateway
# still demonstrates end-to-end masking in a fully offline/dev environment.
_MOCK_PATTERNS: dict[str, re.Pattern[str]] = {
    "EMAIL": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "SSN": re.compile(r"(?<!\d)\d{3}-\d{2}-\d{4}(?!\d)"),
    "CREDIT_CARD": re.compile(r"(?<!\d)\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}(?!\d)"),
    "PHONE": re.compile(r"(?<!\d)(?:\+?\d{1,2}[-.\s])?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}(?!\d)"),
    "MEDICAL_RECORD": re.compile(r"(?<!\w)MRN[-:\s]?\d{6,10}(?!\w)", re.IGNORECASE),
    "DRIVING_LICENSE": re.compile(r"(?<!\w)DL[- ]?\d{6,9}(?!\w)", re.IGNORECASE),
    "PASSPORT": re.compile(r"(?<!\w)[A-Z]{1,2}\d{6,9}(?!\w)"),
    "PHI": re.compile(
        r"(?<!\w)(?:diagnosed with|patient id|prescription for)\s+[A-Za-z0-9 ,-]{2,40}", re.IGNORECASE
    ),
    "BANK_ACCOUNT": re.compile(r"(?<!\d)\d{9,17}(?!\d)"),
}
_MOCK_CONFIDENCE = 0.65


def _select_non_overlapping(candidates: list[tuple[int, int, str]]) -> list[tuple[int, int, str]]:
    """Greedily keep the earliest/longest match per overlapping span, so
    ambiguous mock-mode regexes (e.g. a bank-account digit run inside a
    phone number) don't produce duplicate overlapping findings."""
    ordered = sorted(candidates, key=lambda c: (c[0], -(c[1] - c[0])))
    accepted: list[tuple[int, int, str]] = []
    last_end = -1
    for start, end, category in ordered:
        if start >= last_end:
            accepted.append((start, end, category))
            last_end = end
    return accepted


def _dedupe_overlaps(entities: list[PIIEntity]) -> list[PIIEntity]:
    ordered = sorted(entities, key=lambda e: (e.start_offset, -(e.end_offset - e.start_offset)))
    accepted: list[PIIEntity] = []
    last_end = -1
    for entity in ordered:
        if entity.start_offset >= last_end:
            accepted.append(entity)
            last_end = entity.end_offset
    return accepted


class GoogleSensitiveDataProtectionAdapter(PIIDetector):
    def __init__(
        self,
        project_id: str,
        credentials_path: str,
        mask_mode: PIIMaskMode = PIIMaskMode.MASK,
        mask_character: str = "*",
        replacement_text: str = "[REDACTED]",
        mask_reveal_count: int = 4,
        risk_level_overrides: dict[str, RiskLevel] | None = None,
        default_risk_level: RiskLevel = RiskLevel.MEDIUM,
        timeout_seconds: int = 10,
        force_mock: bool = False,
    ) -> None:
        self._project_id = project_id
        # Not passed to the client directly — the Google SDK auto-discovers
        # credentials from the `GOOGLE_APPLICATION_CREDENTIALS` env var (ADC).
        # It's accepted here so presence/absence can decide mock vs. real mode.
        self._credentials_path = credentials_path
        self._mask_mode = mask_mode
        self._mask_character = mask_character or "*"
        self._replacement_text = replacement_text
        self._mask_reveal_count = max(mask_reveal_count, 0)
        self._risk_level_overrides = risk_level_overrides or {}
        self._default_risk_level = default_risk_level
        self._timeout_seconds = timeout_seconds
        self._use_mock = force_mock or dlp_v2 is None or not project_id or not credentials_path

    def get_detector_name(self) -> str:
        return "google_sensitive_data_protection"

    async def detect(self, text: str) -> PIIDetectionResult:
        entities = await self._mock_detect(text) if self._use_mock else await self._real_detect(text)
        entities = _dedupe_overlaps(entities)
        return PIIDetectionResult(entities=entities, contains_pii=bool(entities))

    async def redact(self, text: str, entities: list[PIIEntity]) -> str:
        if not entities:
            return text
        ordered = sorted(_dedupe_overlaps(entities), key=lambda e: e.start_offset, reverse=True)
        result = text
        for entity in ordered:
            result = result[: entity.start_offset] + self._mask_span(entity) + result[entity.end_offset :]
        return result

    def _mask_span(self, entity: PIIEntity) -> str:
        if self._mask_mode == PIIMaskMode.REDACT:
            return ""
        if self._mask_mode == PIIMaskMode.REPLACE:
            return self._replacement_text
        # MASK: keep the last `mask_reveal_count` characters visible.
        original = entity.text
        reveal = min(self._mask_reveal_count, len(original))
        masked_len = len(original) - reveal
        if masked_len <= 0:
            return self._mask_character * len(original)
        return (self._mask_character * masked_len) + original[len(original) - reveal :]

    def _risk_level_for(self, category: str) -> RiskLevel:
        return self._risk_level_overrides.get(category, self._default_risk_level)

    async def _mock_detect(self, text: str) -> list[PIIEntity]:
        candidates: list[tuple[int, int, str]] = []
        for category, pattern in _MOCK_PATTERNS.items():
            for match in pattern.finditer(text):
                candidates.append((match.start(), match.end(), category))
        accepted = _select_non_overlapping(candidates)
        return [
            PIIEntity(
                entity_type=category,
                text=text[start:end],
                start_offset=start,
                end_offset=end,
                confidence=_MOCK_CONFIDENCE,
                risk_level=self._risk_level_for(category),
            )
            for start, end, category in accepted
        ]

    async def _real_detect(self, text: str) -> list[PIIEntity]:
        try:
            response = await asyncio.wait_for(
                asyncio.to_thread(self._inspect_sync, text), timeout=self._timeout_seconds
            )
        except TimeoutError as exc:
            raise PIIDetectionTimeoutError(
                f"Google Sensitive Data Protection timed out after {self._timeout_seconds}s"
            ) from exc
        except GoogleAPICallError as exc:
            raise PIIDetectionError(f"Google Sensitive Data Protection request failed: {exc}") from exc
        except Exception as exc:  # defensive: never let a client-library quirk surface as a 500
            raise PIIDetectionError(f"Google Sensitive Data Protection request failed: {exc}") from exc

        entities: list[PIIEntity] = []
        for finding in response.result.findings:
            category = _CATEGORY_BY_INFO_TYPE.get(finding.info_type.name)
            if category is None:
                continue
            confidence = _LIKELIHOOD_CONFIDENCE.get(finding.likelihood.name, 0.5)
            entities.append(
                PIIEntity(
                    entity_type=category,
                    text=finding.quote,
                    start_offset=finding.location.byte_range.start,
                    end_offset=finding.location.byte_range.end,
                    confidence=confidence,
                    risk_level=self._risk_level_for(category),
                )
            )
        return entities

    def _inspect_sync(self, text: str) -> Any:
        # Return type is the real client's protobuf response, only known
        # when the optional `google-cloud-dlp` package is installed.
        client = dlp_v2.DlpServiceClient()
        parent = f"projects/{self._project_id}"
        info_types = [{"name": name} for names in _INFO_TYPES_BY_CATEGORY.values() for name in names]
        inspect_config = {
            "info_types": info_types,
            "include_quote": True,
            "min_likelihood": dlp_v2.Likelihood.POSSIBLE,
        }
        return client.inspect_content(
            request={"parent": parent, "inspect_config": inspect_config, "item": {"value": text}}
        )

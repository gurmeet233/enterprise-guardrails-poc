"""
`PIIDetector` — the abstraction for detecting and redacting personally
identifiable information in text, in either direction (user input or
model output). Concrete adapters: `GoogleDLPAdapter`, and future
equivalents, are interchangeable behind this contract.
"""

from abc import ABC, abstractmethod

from backend.models.pii import PIIDetectionResult, PIIEntity


class PIIDetector(ABC):
    @abstractmethod
    async def detect(self, text: str) -> PIIDetectionResult:
        """Scan `text` and return every PII entity found."""
        ...

    @abstractmethod
    async def redact(self, text: str, entities: list[PIIEntity]) -> str:
        """Return `text` with the given `entities` masked/redacted."""
        ...

    @abstractmethod
    def get_detector_name(self) -> str:
        """Return a short, stable identifier (e.g. "google_dlp") for logging/audit."""
        ...

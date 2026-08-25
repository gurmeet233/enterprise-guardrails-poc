"""`ValidationService` — exposes eval/red-team validation runs as a standalone capability."""

from backend.interfaces.validation_engine import ValidationEngine
from backend.models.validation import ValidationRequest, ValidationResult


class ValidationService:
    def __init__(self, validation_engine: ValidationEngine | None) -> None:
        self._validation_engine = validation_engine

    async def run(self, request: ValidationRequest) -> ValidationResult:
        raise NotImplementedError("ValidationService.run is not implemented yet")

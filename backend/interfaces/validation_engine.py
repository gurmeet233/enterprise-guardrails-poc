"""
`ValidationEngine` — the abstraction for pre-deployment / continuous
evaluation of prompts and responses against test suites (red-teaming,
regression, eval scoring). Concrete adapters: `PromptfooAdapter`, and
future equivalents, are interchangeable behind this contract.
"""

from abc import ABC, abstractmethod

from backend.models.validation import ValidationRequest, ValidationResult


class ValidationEngine(ABC):
    @abstractmethod
    async def validate(self, request: ValidationRequest) -> ValidationResult:
        """Run `request` through the configured test/eval suite and return a result."""
        ...

    @abstractmethod
    async def register_test_suite(self, suite_config: dict) -> None:
        """Register or update a named test suite definition."""
        ...

    @abstractmethod
    def get_engine_name(self) -> str:
        """Return a short, stable identifier (e.g. "promptfoo") for logging/audit."""
        ...

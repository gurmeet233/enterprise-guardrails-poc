"""
Placeholder adapter for Promptfoo, used to run prompts/responses through
configured eval and red-team test suites.

Implements `ValidationEngine`.
"""

from backend.interfaces.validation_engine import ValidationEngine
from backend.models.validation import ValidationRequest, ValidationResult


class PromptfooAdapter(ValidationEngine):
    def __init__(self, config_path: str) -> None:
        self._config_path = config_path

    async def validate(self, request: ValidationRequest) -> ValidationResult:
        raise NotImplementedError("PromptfooAdapter.validate is not implemented yet")

    async def register_test_suite(self, suite_config: dict) -> None:
        raise NotImplementedError("PromptfooAdapter.register_test_suite is not implemented yet")

    def get_engine_name(self) -> str:
        return "promptfoo"

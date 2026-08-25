"""
Confirms every placeholder adapter honors the "raise NotImplementedError"
contract required for this phase, so a future implementation PR can't
silently skip a method.
"""

import pytest

from backend.adapters.validation.promptfoo_adapter import PromptfooAdapter
from backend.models.validation import ValidationRequest


@pytest.mark.asyncio
async def test_promptfoo_adapter_validate_not_implemented() -> None:
    adapter = PromptfooAdapter(config_path="promptfoo.config.yaml")
    with pytest.raises(NotImplementedError):
        await adapter.validate(ValidationRequest(prompt="hello"))

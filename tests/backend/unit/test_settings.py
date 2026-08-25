"""
Smoke test proving `Settings` loads with defaults and the registry raises
the expected error for an unconfigured provider. Deliberately the only
test in this phase — business-logic test suites land with the
implementations they cover.
"""

import pytest

from backend.config.settings import LLMProviderName, Settings
from backend.guardrails.registry import create_llm_provider
from backend.utils.exceptions import AdapterNotConfiguredError


def test_settings_load_with_defaults() -> None:
    settings = Settings()
    assert settings.llm_provider == LLMProviderName.GEMINI
    assert settings.api_version == "v1"


def test_create_llm_provider_raises_for_unregistered_provider() -> None:
    settings = Settings(LLM_PROVIDER="mistral")
    with pytest.raises(AdapterNotConfiguredError):
        create_llm_provider(settings)

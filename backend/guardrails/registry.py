"""
Adapter registry — the composition root for every replaceable interface.

Each `create_*` factory reads `Settings` and returns the configured
concrete adapter, but callers (services, routers) only ever see the
interface type. Adding a new provider means adding one branch here and
one adapter class — nothing else in the codebase changes.
"""

from backend.adapters.input_guardrails.llama_prompt_guard_adapter import LlamaPromptGuardAdapter
from backend.adapters.llm.gemini_adapter import GeminiAdapter
from backend.adapters.llm.openai_adapter import OpenAIAdapter
from backend.adapters.output_guardrails.llama_guard_adapter import LlamaGuardAdapter
from backend.adapters.pii.google_sensitive_data_protection_adapter import (
    GoogleSensitiveDataProtectionAdapter,
)
from backend.adapters.policy.opa_adapter import OPAAdapter
from backend.adapters.validation.promptfoo_adapter import PromptfooAdapter
from backend.config.settings import (
    InputGuardrailProviderName,
    LLMProviderName,
    OutputGuardrailProviderName,
    PIIDetectorProviderName,
    PolicyEngineProviderName,
    Settings,
    ValidationEngineProviderName,
)
from backend.interfaces.input_guardrail import InputGuardrail
from backend.interfaces.llm_provider import LLMProvider
from backend.interfaces.output_guardrail import OutputGuardrail
from backend.interfaces.pii_detector import PIIDetector
from backend.interfaces.policy_engine import PolicyEngine
from backend.interfaces.validation_engine import ValidationEngine
from backend.utils.exceptions import AdapterNotConfiguredError


def create_llm_provider(settings: Settings) -> LLMProvider:
    if settings.llm_provider == LLMProviderName.OPENAI:
        return OpenAIAdapter(
            api_key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            retry_backoff_base_seconds=settings.llm_retry_backoff_base_seconds,
            retry_backoff_max_seconds=settings.llm_retry_backoff_max_seconds,
            rate_limit_requests_per_minute=settings.llm_rate_limit_requests_per_minute,
            max_concurrent_requests=settings.llm_max_concurrent_requests,
        )
    if settings.llm_provider == LLMProviderName.GEMINI:
        return GeminiAdapter(
            project_id=settings.gemini_project_id,
            location=settings.gemini_location,
            model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            retry_backoff_base_seconds=settings.llm_retry_backoff_base_seconds,
            retry_backoff_max_seconds=settings.llm_retry_backoff_max_seconds,
            rate_limit_requests_per_minute=settings.llm_rate_limit_requests_per_minute,
            max_concurrent_requests=settings.llm_max_concurrent_requests,
        )
    # Claude / Llama / Mistral adapters register here as they land —
    # business logic and callers never need to change.
    raise AdapterNotConfiguredError(f"No LLMProvider adapter registered for '{settings.llm_provider}'")


def create_intent_classifier_llm(settings: Settings) -> LLMProvider | None:
    """The LLM `IntentClassifierService` classifies an `action` with —
    deliberately always Gemini, independent of `settings.llm_provider`
    (see `Settings.intent_classifier_model`'s docstring)."""
    if not settings.intent_classification_enabled:
        return None
    return GeminiAdapter(
        project_id=settings.gemini_project_id,
        location=settings.gemini_location,
        model=settings.intent_classifier_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )


def create_input_guardrail(settings: Settings) -> InputGuardrail | None:
    if not settings.input_guardrail_enabled:
        return None
    if settings.input_guardrail_provider == InputGuardrailProviderName.LLAMA_PROMPT_GUARD:
        return LlamaPromptGuardAdapter(
            model_endpoint=settings.prompt_guard_api_base_url or settings.llama_api_base_url,
            model_name=settings.prompt_guard_model,
            timeout_seconds=settings.prompt_guard_timeout_seconds,
            block_threshold=settings.prompt_guard_block_threshold,
            flag_threshold=settings.prompt_guard_flag_threshold,
            api_key=settings.prompt_guard_api_key,
        )
    if settings.input_guardrail_provider == InputGuardrailProviderName.NONE:
        return None
    raise AdapterNotConfiguredError(
        f"No InputGuardrail adapter registered for '{settings.input_guardrail_provider}'"
    )


def create_output_guardrail(settings: Settings) -> OutputGuardrail | None:
    if not settings.output_guardrail_enabled:
        return None
    if settings.output_guardrail_provider == OutputGuardrailProviderName.LLAMA_GUARD:
        return LlamaGuardAdapter(
            model_endpoint=settings.llama_guard_api_base_url or settings.llama_api_base_url,
            model_name=settings.llama_guard_model,
            timeout_seconds=settings.llama_guard_timeout_seconds,
            force_mock=settings.llama_guard_force_mock,
            api_key=settings.llama_guard_api_key,
            max_retries=settings.llama_guard_max_retries,
            retry_backoff_seconds=settings.llama_guard_retry_backoff_seconds,
        )
    if settings.output_guardrail_provider == OutputGuardrailProviderName.NONE:
        return None
    raise AdapterNotConfiguredError(
        f"No OutputGuardrail adapter registered for '{settings.output_guardrail_provider}'"
    )


def create_pii_detector(settings: Settings) -> PIIDetector | None:
    if not settings.pii_detector_enabled:
        return None
    if settings.pii_detector_provider == PIIDetectorProviderName.GOOGLE_DLP:
        return GoogleSensitiveDataProtectionAdapter(
            project_id=settings.google_dlp_project_id,
            credentials_path=settings.google_application_credentials,
            mask_mode=settings.pii_mask_mode,
            mask_character=settings.pii_mask_character,
            replacement_text=settings.pii_replacement_text,
            mask_reveal_count=settings.pii_mask_reveal_count,
            risk_level_overrides=settings.pii_risk_level_overrides_map,
            default_risk_level=settings.pii_default_risk_level,
            timeout_seconds=settings.pii_timeout_seconds,
            force_mock=settings.pii_force_mock,
        )
    if settings.pii_detector_provider == PIIDetectorProviderName.NONE:
        return None
    raise AdapterNotConfiguredError(
        f"No PIIDetector adapter registered for '{settings.pii_detector_provider}'"
    )


def create_policy_engine(settings: Settings) -> PolicyEngine | None:
    if not settings.policy_engine_enabled:
        return None
    if settings.policy_engine_provider == PolicyEngineProviderName.OPA:
        return OPAAdapter(
            opa_server_url=settings.opa_server_url,
            timeout_seconds=settings.opa_timeout_seconds,
            force_mock=settings.policy_engine_force_mock,
        )
    if settings.policy_engine_provider == PolicyEngineProviderName.NONE:
        return None
    raise AdapterNotConfiguredError(
        f"No PolicyEngine adapter registered for '{settings.policy_engine_provider}'"
    )


def create_validation_engine(settings: Settings) -> ValidationEngine | None:
    if not settings.validation_engine_enabled:
        return None
    if settings.validation_engine_provider == ValidationEngineProviderName.PROMPTFOO:
        return PromptfooAdapter(config_path="promptfoo.config.yaml")
    if settings.validation_engine_provider == ValidationEngineProviderName.NONE:
        return None
    raise AdapterNotConfiguredError(
        f"No ValidationEngine adapter registered for '{settings.validation_engine_provider}'"
    )

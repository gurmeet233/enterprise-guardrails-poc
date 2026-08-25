"""
Centralized application configuration.

All configuration is sourced from environment variables (see `.env.example`)
via `pydantic-settings`. Nothing in this module contains business logic —
it only declares *what* is configurable and *what* the default/provider
selection is. Adapter selection (which concrete implementation of an
interface is wired up) is driven entirely by the `*_PROVIDER` fields here,
which is what allows swapping LLMs / guardrails / policy engines without
touching business logic.
"""

from enum import Enum
from functools import lru_cache
from pathlib import Path

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from backend.models.common import RiskLevel
from backend.models.pii import PIIMaskMode

# `pydantic-settings` resolves a relative `env_file` against the process's
# current working directory, not this module's location — so a bare
# `env_file=".env"` would load a *different* file depending on whether the
# process was started from the repo root or from `backend/` (e.g. the
# documented `cd backend && uvicorn ... --app-dir ..` local-dev flow has
# cwd=`backend/`). There is exactly one `.env`, at the repo root
# (`.env.example` lives there too) — anchor to it explicitly so which
# directory you happened to run from can't silently change (or entirely
# skip) which config gets loaded.
_ENV_FILE = Path(__file__).resolve().parent.parent.parent / ".env"


class AppEnv(str, Enum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


class LogFormat(str, Enum):
    JSON = "json"
    TEXT = "text"


class LLMProviderName(str, Enum):
    OPENAI = "openai"
    GEMINI = "gemini"
    CLAUDE = "claude"
    LLAMA = "llama"
    MISTRAL = "mistral"


class InputGuardrailProviderName(str, Enum):
    LLAMA_PROMPT_GUARD = "llama_prompt_guard"
    NONE = "none"


class OutputGuardrailProviderName(str, Enum):
    LLAMA_GUARD = "llama_guard"
    NONE = "none"


class PIIDetectorProviderName(str, Enum):
    GOOGLE_DLP = "google_dlp"
    NONE = "none"


class PolicyEngineProviderName(str, Enum):
    OPA = "opa"
    NONE = "none"


class ValidationEngineProviderName(str, Enum):
    PROMPTFOO = "promptfoo"
    NONE = "none"


class Settings(BaseSettings):
    """Root settings object. Import `get_settings()` rather than instantiating directly."""

    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # --- Application ---
    app_name: str = Field(default="Enterprise AI Guardrails Gateway", alias="APP_NAME")
    app_env: AppEnv = Field(default=AppEnv.DEVELOPMENT, alias="APP_ENV")
    app_debug: bool = Field(default=True, alias="APP_DEBUG")
    api_version: str = Field(default="v1", alias="API_VERSION")
    api_host: str = Field(default="0.0.0.0", alias="API_HOST")
    api_port: int = Field(default=8000, alias="API_PORT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: LogFormat = Field(default=LogFormat.JSON, alias="LOG_FORMAT")

    # --- Security ---
    secret_key: str = Field(default="change-me-in-production", alias="SECRET_KEY")
    allowed_origins: str = Field(default="http://localhost:5173", alias="ALLOWED_ORIGINS")
    allowed_hosts: str = Field(default="localhost,127.0.0.1", alias="ALLOWED_HOSTS")

    # --- Database ---
    database_url: str = Field(default="sqlite:///./data/eagg.db", alias="DATABASE_URL")

    # --- LLM provider ---
    llm_provider: LLMProviderName = Field(default=LLMProviderName.GEMINI, alias="LLM_PROVIDER")
    llm_model: str = Field(default="gemini-2.5-flash", alias="LLM_MODEL")
    llm_timeout_seconds: int = Field(default=30, alias="LLM_TIMEOUT_SECONDS")
    llm_max_retries: int = Field(default=2, alias="LLM_MAX_RETRIES")
    # Exponential backoff between retries: base * 2**attempt, capped, plus jitter.
    llm_retry_backoff_base_seconds: float = Field(default=0.5, alias="LLM_RETRY_BACKOFF_BASE_SECONDS")
    llm_retry_backoff_max_seconds: float = Field(default=8.0, alias="LLM_RETRY_BACKOFF_MAX_SECONDS")
    # Outbound rate limiting against the LLM vendor, shared process-wide (not per-request).
    llm_rate_limit_requests_per_minute: int = Field(default=60, alias="LLM_RATE_LIMIT_REQUESTS_PER_MINUTE")
    llm_max_concurrent_requests: int = Field(default=5, alias="LLM_MAX_CONCURRENT_REQUESTS")

    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_base_url: str = Field(default="https://api.openai.com/v1", alias="OPENAI_BASE_URL")
    # Vertex AI, not a GEMINI_API_KEY — authenticated via Application Default
    # Credentials (the Cloud Run service's own attached service account in
    # deployment; `gcloud auth application-default login` locally), not a
    # standalone API key. Grant that identity `roles/aiplatform.user`.
    gemini_project_id: str = Field(default="", alias="GEMINI_PROJECT_ID")
    gemini_location: str = Field(default="us-central1", alias="GEMINI_LOCATION")
    anthropic_api_key: str = Field(default="", alias="ANTHROPIC_API_KEY")
    llama_api_base_url: str = Field(default="", alias="LLAMA_API_BASE_URL")
    mistral_api_key: str = Field(default="", alias="MISTRAL_API_KEY")

    # --- Input guardrails ---
    input_guardrail_provider: InputGuardrailProviderName = Field(
        default=InputGuardrailProviderName.LLAMA_PROMPT_GUARD, alias="INPUT_GUARDRAIL_PROVIDER"
    )
    input_guardrail_enabled: bool = Field(default=True, alias="INPUT_GUARDRAIL_ENABLED")

    # Llama Prompt Guard 2 — a HuggingFace-style text-classification endpoint:
    # Hugging Face's own free Inference API
    # (`https://router.huggingface.co/hf-inference/models/<model>`), the
    # local self-hosted server (`local-prompt-guard/`), or any other
    # endpoint speaking the same `{"inputs": text}` contract. Falls back to
    # `llama_api_base_url` if unset, since it may share a host with other
    # Llama-family adapters.
    prompt_guard_api_base_url: str = Field(default="", alias="PROMPT_GUARD_API_BASE_URL")
    # Sent as `Authorization: Bearer <key>` — needed for HF's Inference API
    # (your HF token); the local self-hosted server needs no key.
    prompt_guard_api_key: str = Field(default="", alias="PROMPT_GUARD_API_KEY")
    prompt_guard_model: str = Field(default="meta-llama/Llama-Prompt-Guard-2-86M", alias="PROMPT_GUARD_MODEL")
    prompt_guard_timeout_seconds: int = Field(default=10, alias="PROMPT_GUARD_TIMEOUT_SECONDS")
    # Top unsafe-label confidence at/above which the prompt is BLOCKed.
    prompt_guard_block_threshold: float = Field(default=0.75, alias="PROMPT_GUARD_BLOCK_THRESHOLD")
    # Top unsafe-label confidence at/above which the prompt is FLAGged (but allowed through).
    prompt_guard_flag_threshold: float = Field(default=0.4, alias="PROMPT_GUARD_FLAG_THRESHOLD")

    # --- Output guardrails ---
    output_guardrail_provider: OutputGuardrailProviderName = Field(
        default=OutputGuardrailProviderName.LLAMA_GUARD, alias="OUTPUT_GUARDRAIL_PROVIDER"
    )
    output_guardrail_enabled: bool = Field(default=True, alias="OUTPUT_GUARDRAIL_ENABLED")

    # Llama Guard 4 — an OpenAI-compatible chat-completions endpoint (e.g.
    # DeepInfra's `https://api.deepinfra.com/v1/openai/chat/completions`, or
    # a self-hosted vLLM/TGI server exposing the same contract). Falls back
    # to `llama_api_base_url` if unset, mirroring `prompt_guard_api_base_url`
    # above.
    llama_guard_api_base_url: str = Field(default="", alias="LLAMA_GUARD_API_BASE_URL")
    # Sent as `Authorization: Bearer <key>` — only needed for a hosted provider
    # (e.g. DeepInfra); a self-hosted endpoint can leave this blank.
    llama_guard_api_key: str = Field(default="", alias="LLAMA_GUARD_API_KEY")
    llama_guard_model: str = Field(default="meta-llama/Llama-Guard-4-12B", alias="LLAMA_GUARD_MODEL")
    llama_guard_timeout_seconds: int = Field(default=10, alias="LLAMA_GUARD_TIMEOUT_SECONDS")
    # Aggregator providers (e.g. OpenRouter) route to a different backing
    # provider per-request — an occasional malformed response from whichever
    # one handled a given call is transient, not a real model verdict.
    llama_guard_max_retries: int = Field(default=2, alias="LLAMA_GUARD_MAX_RETRIES")
    llama_guard_retry_backoff_seconds: float = Field(default=0.5, alias="LLAMA_GUARD_RETRY_BACKOFF_SECONDS")
    # Forces the local heuristic classifier even if an endpoint is configured
    # — useful for demos/tests that must never make a network call (mirrors
    # `pii_force_mock`/`policy_engine_force_mock`).
    llama_guard_force_mock: bool = Field(default=False, alias="LLAMA_GUARD_FORCE_MOCK")

    # --- PII detection ---
    pii_detector_provider: PIIDetectorProviderName = Field(
        default=PIIDetectorProviderName.GOOGLE_DLP, alias="PII_DETECTOR_PROVIDER"
    )
    pii_detector_enabled: bool = Field(default=True, alias="PII_DETECTOR_ENABLED")
    google_dlp_project_id: str = Field(default="", alias="GOOGLE_DLP_PROJECT_ID")
    google_application_credentials: str = Field(default="", alias="GOOGLE_APPLICATION_CREDENTIALS")

    # How detected entities are neutralized before the prompt is forwarded.
    pii_mask_mode: PIIMaskMode = Field(default=PIIMaskMode.MASK, alias="PII_MASK_MODE")
    pii_mask_character: str = Field(default="*", alias="PII_MASK_CHARACTER")
    pii_replacement_text: str = Field(default="[REDACTED]", alias="PII_REPLACEMENT_TEXT")
    # Trailing characters of a masked entity left visible, e.g. a card "ending in 1234". 0 = fully mask.
    pii_mask_reveal_count: int = Field(default=4, alias="PII_MASK_REVEAL_COUNT")

    pii_default_risk_level: RiskLevel = Field(default=RiskLevel.MEDIUM, alias="PII_DEFAULT_RISK_LEVEL")
    # `ENTITY_TYPE:risk_level` pairs, comma-separated — lets ops tune which
    # categories are CRITICAL vs LOW without a code change.
    pii_risk_level_overrides: str = Field(
        default=(
            "SSN:critical,CREDIT_CARD:critical,BANK_ACCOUNT:high,MEDICAL_RECORD:high,PHI:high,"
            "PASSPORT:high,DRIVING_LICENSE:medium,EMAIL:low,PHONE:low"
        ),
        alias="PII_RISK_LEVEL_OVERRIDES",
    )
    pii_timeout_seconds: int = Field(default=10, alias="PII_TIMEOUT_SECONDS")
    # Forces the local heuristic detector even if GCP credentials are present
    # — useful for demos/tests that must never make a network call.
    pii_force_mock: bool = Field(default=False, alias="PII_FORCE_MOCK")

    # --- Policy engine ---
    policy_engine_provider: PolicyEngineProviderName = Field(
        default=PolicyEngineProviderName.OPA, alias="POLICY_ENGINE_PROVIDER"
    )
    policy_engine_enabled: bool = Field(default=True, alias="POLICY_ENGINE_ENABLED")
    opa_server_url: str = Field(default="http://localhost:8181", alias="OPA_SERVER_URL")
    opa_timeout_seconds: float = Field(default=5.0, alias="OPA_TIMEOUT_SECONDS")
    # Forces the local heuristic evaluator even when OPA is reachable — useful
    # for demos/tests that must never make a network call (mirrors `pii_force_mock`).
    policy_engine_force_mock: bool = Field(default=False, alias="POLICY_ENGINE_FORCE_MOCK")
    # Re-seeds/re-activates every default-category policy pack against OPA on
    # every backend startup (backend/main.py's lifespan) — OPA holds loaded
    # policies only in its own process memory and forgets them whenever *it*
    # restarts, independent of this backend. Off by default in tests
    # (conftest.py) since every `TestClient(app)` instantiation re-runs the
    # lifespan, and this would otherwise add a real OPA round-trip per stage
    # per test file — see backend/scripts/seed_policy_packs.py.
    policy_pack_auto_activate_on_startup: bool = Field(
        default=True, alias="POLICY_PACK_AUTO_ACTIVATE_ON_STARTUP"
    )

    # Classifies a real `action` (export/wire_transfer/terminate_employee/...)
    # for policy evaluation instead of the hardcoded "chat_completion" every
    # chat request used to send — see `IntentClassifierService`. Deliberately
    # always Vertex AI Gemini regardless of `LLM_PROVIDER`: a small, cheap,
    # low-token classification call, not the main chat completion.
    intent_classification_enabled: bool = Field(default=True, alias="INTENT_CLASSIFICATION_ENABLED")
    intent_classifier_model: str = Field(default="gemini-2.5-flash-lite", alias="INTENT_CLASSIFIER_MODEL")

    # --- Validation framework ---
    validation_engine_provider: ValidationEngineProviderName = Field(
        default=ValidationEngineProviderName.PROMPTFOO, alias="VALIDATION_ENGINE_PROVIDER"
    )
    validation_engine_enabled: bool = Field(default=False, alias="VALIDATION_ENGINE_ENABLED")

    # --- Observability: OpenTelemetry distributed tracing ---
    otel_enabled: bool = Field(default=True, alias="OTEL_ENABLED")
    otel_service_name: str = Field(default="eagg-backend", alias="OTEL_SERVICE_NAME")
    # Default points at the `jaeger` service in docker-compose.yml (OTLP/HTTP).
    otel_exporter_otlp_endpoint: str = Field(
        default="http://localhost:4318/v1/traces", alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )

    # --- Observability: Prometheus metrics ---
    prometheus_enabled: bool = Field(default=True, alias="PROMETHEUS_ENABLED")

    # --- Observability: Langfuse LLM tracing ---
    # No-op (LLMService skips tracing entirely) until both keys are set —
    # mirrors every other optional integration in this file.
    langfuse_public_key: str = Field(default="", alias="LANGFUSE_PUBLIC_KEY")
    langfuse_secret_key: str = Field(default="", alias="LANGFUSE_SECRET_KEY")
    langfuse_host: str = Field(default="https://cloud.langfuse.com", alias="LANGFUSE_HOST")

    @model_validator(mode="after")
    def _reject_wildcard_origin_with_credentials(self) -> "Settings":
        # `backend.main` always sets `allow_credentials=True` on
        # CORSMiddleware; pairing that with a wildcard origin is a known
        # CORS misconfiguration (any site could ride an authenticated
        # session). There's no separate "allow credentials" setting to
        # check against — it's hardcoded True — so a wildcard origin alone
        # is always the unsafe combination here.
        if self.allowed_origins.strip() == "*":
            raise ValueError(
                "ALLOWED_ORIGINS cannot be '*' — CORS is configured with allow_credentials=True "
                "(see backend/main.py), and a wildcard origin plus credentials is a known "
                "security misconfiguration. List explicit origins instead."
            )
        return self

    @property
    def allowed_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def allowed_hosts_list(self) -> list[str]:
        return [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]

    @property
    def pii_risk_level_overrides_map(self) -> dict[str, RiskLevel]:
        overrides: dict[str, RiskLevel] = {}
        for pair in self.pii_risk_level_overrides.split(","):
            pair = pair.strip()
            if not pair:
                continue
            entity_type, _, level = pair.partition(":")
            if entity_type and level:
                overrides[entity_type.strip().upper()] = RiskLevel(level.strip().lower())
        return overrides


@lru_cache
def get_settings() -> Settings:
    """Cached settings accessor — used as a FastAPI dependency for injection."""
    return Settings()

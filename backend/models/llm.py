"""
Domain models for the `LLMProvider` interface. Provider-agnostic by
design — no field here may assume a specific vendor's wire format, which
is what lets `LLMProviderAdapter` implementations differ (OpenAI, Gemini,
Claude, Llama, Mistral, ...) without changing callers.
"""

from pydantic import BaseModel, Field


class LLMMessage(BaseModel):
    role: str  # "system" | "user" | "assistant"
    content: str


class LLMRequest(BaseModel):
    messages: list[LLMMessage]
    model: str | None = None
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int | None = None
    metadata: dict = Field(default_factory=dict)


class LLMUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class LLMResponse(BaseModel):
    content: str
    model: str
    usage: LLMUsage | None = None
    finish_reason: str | None = None
    latency_ms: float | None = None
    raw_provider_metadata: dict = Field(default_factory=dict)


class LLMChunk(BaseModel):
    """A single chunk in a streamed `LLMProvider.stream(...)` response.

    `usage` is only populated on the final chunk (`is_final=True`) — most
    vendor streaming APIs, OpenAI included, report token counts once,
    after the last content delta, rather than per-chunk.
    """

    delta: str
    is_final: bool = False
    usage: LLMUsage | None = None


class ModelInfo(BaseModel):
    provider_name: str
    model_name: str
    context_window: int | None = None
    supports_streaming: bool = False

"""
`LLMProvider` — the abstraction every LLM vendor adapter must satisfy.

This is the seam that lets the gateway swap OpenAI for Gemini, Claude,
Llama, or Mistral without any change to services/routers: callers depend
only on this interface, never on a concrete adapter.
"""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from backend.models.llm import LLMChunk, LLMRequest, LLMResponse, ModelInfo


class LLMProvider(ABC):
    @abstractmethod
    async def generate(self, request: LLMRequest) -> LLMResponse:
        """Return a single, complete completion for `request`."""
        ...

    @abstractmethod
    def stream(self, request: LLMRequest) -> AsyncIterator[LLMChunk]:
        """Yield incremental `LLMChunk`s as the completion is produced.

        Declared without `async` here on purpose: concrete implementations
        are real async generators (`async def ... yield`), and mypy infers
        an `async def` abstract method with no `yield` in its body as
        returning `Coroutine[..., AsyncIterator[LLMChunk]]` instead —
        a mismatch against every actual override. Calling convention for
        callers is unaffected either way (`async for chunk in
        provider.stream(request):`); only the abstract declaration's own
        inferred type changes.
        """
        ...

    @abstractmethod
    def get_model_info(self) -> ModelInfo:
        """Return static metadata about the model/provider currently configured."""
        ...

    @abstractmethod
    def get_provider_name(self) -> str:
        """Return a short, stable identifier (e.g. "openai") for logging/audit."""
        ...

    async def aclose(self) -> None:
        """Release any held resources (e.g. a pooled HTTP client).

        Concrete, not abstract — a no-op default so adapters with nothing
        to release (mocks, future providers) don't need to implement it.
        Called once at application shutdown for whichever provider
        `backend.guardrails.registry.create_llm_provider` built (see
        `backend.main`'s lifespan).
        """
        return None

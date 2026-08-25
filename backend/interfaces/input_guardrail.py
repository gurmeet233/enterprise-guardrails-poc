"""
`InputGuardrail` — the abstraction for anything that inspects a user's
prompt *before* it reaches the LLM (e.g. prompt-injection/jailbreak
detection). Concrete adapters: `LlamaPromptGuardAdapter`, and future
equivalents, are interchangeable behind this contract.
"""

from abc import ABC, abstractmethod

from backend.models.guardrail import GuardrailContext, GuardrailResult


class InputGuardrail(ABC):
    @abstractmethod
    async def check(self, input_text: str, context: GuardrailContext) -> GuardrailResult:
        """Evaluate `input_text` and return a verdict + any findings."""
        ...

    @abstractmethod
    def get_guardrail_name(self) -> str:
        """Return a short, stable identifier (e.g. "llama_prompt_guard") for logging/audit."""
        ...

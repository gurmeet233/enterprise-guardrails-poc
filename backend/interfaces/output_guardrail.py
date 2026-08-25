"""
`OutputGuardrail` — the abstraction for anything that inspects an LLM's
response *before* it is returned to the caller (e.g. toxicity, self-harm,
or policy-violating content classification). Concrete adapters:
`LlamaGuardAdapter`, and future equivalents, are interchangeable behind
this contract.
"""

from abc import ABC, abstractmethod

from backend.models.guardrail import GuardrailContext, GuardrailResult


class OutputGuardrail(ABC):
    @abstractmethod
    async def check(self, output_text: str, context: GuardrailContext) -> GuardrailResult:
        """Evaluate `output_text` and return a verdict + any findings."""
        ...

    @abstractmethod
    def get_guardrail_name(self) -> str:
        """Return a short, stable identifier (e.g. "llama_guard") for logging/audit."""
        ...

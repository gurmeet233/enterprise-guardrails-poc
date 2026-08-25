"""
Abstract interfaces (ports) for every replaceable major service.

Each interface declares methods only — no implementation. Concrete
adapters live in `backend.adapters` and are wired up via
`backend.guardrails.registry` based on `backend.config.settings`.
"""

from backend.interfaces.input_guardrail import InputGuardrail
from backend.interfaces.llm_provider import LLMProvider
from backend.interfaces.output_guardrail import OutputGuardrail
from backend.interfaces.pii_detector import PIIDetector
from backend.interfaces.policy_engine import PolicyEngine
from backend.interfaces.validation_engine import ValidationEngine

__all__ = [
    "InputGuardrail",
    "LLMProvider",
    "OutputGuardrail",
    "PIIDetector",
    "PolicyEngine",
    "ValidationEngine",
]

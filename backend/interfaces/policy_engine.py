"""
`PolicyEngine` — the abstraction for centralized authorization/compliance
decisions (allow/deny/flag a request against org policy). Concrete
adapters: `OPAAdapter`, and future equivalents, are interchangeable
behind this contract.
"""

from abc import ABC, abstractmethod

from backend.models.policy import PolicyDecision, PolicyEvaluationRequest


class PolicyEngine(ABC):
    @abstractmethod
    async def evaluate(self, request: PolicyEvaluationRequest) -> PolicyDecision:
        """Evaluate `request` against the configured policy set and return a decision."""
        ...

    @abstractmethod
    async def load_policies(self, category: str, rego_source: str) -> None:
        """(Re)load the policy module governing `category` (e.g. "healthcare") from
        `rego_source`, replacing whatever was previously active for that category."""
        ...

    @abstractmethod
    def get_engine_name(self) -> str:
        """Return a short, stable identifier (e.g. "opa") for logging/audit."""
        ...

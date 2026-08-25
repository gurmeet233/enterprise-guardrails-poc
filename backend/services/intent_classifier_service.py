"""
`IntentClassifierService` — classifies which discrete `action` (from the
fixed vocabulary the bundled Rego policy packs actually check
`input.action` against) a chat message is attempting, so
`PolicyService.evaluate` gets something more useful than a hardcoded
`action="chat_completion"` for every single request. Without this, no
action-gated rule (export/wire_transfer/terminate_employee/...) can ever
match through the chat pipeline — see docs/troubleshooting.md.

Deliberately uses its own, separate `LLMProvider` instance — a small,
low-token classification call on a lightweight model, not whatever
(possibly heavier, possibly non-Gemini) provider `LLM_PROVIDER` is
configured to answer the actual chat reply.

Fails safe: any error here (timeout, malformed response, unrecognized
label) falls back to `chat_completion`, the same default this service
replaces — a classifier hiccup should never block a request that would
otherwise have gone through.
"""

from backend.interfaces.llm_provider import LLMProvider
from backend.models.llm import LLMMessage, LLMRequest
from backend.utils.exceptions import EAGGError

# Every action any bundled Rego policy pack (docker/opa/policies/*.rego)
# checks `input.action` against, across all four categories, plus the
# fallback used when none apply. Keep in sync if a pack adds a new
# action-gated rule.
KNOWN_ACTIONS: tuple[str, ...] = (
    "export",
    "view",
    "delete",
    "prescribe",
    "terminate_employee",
    "change_compensation",
    "wire_transfer",
    "transfer_funds",
    "approve_transaction",
    "grant_admin_access",
    "drop_database",
    "delete_all",
    "chat_completion",
)

FALLBACK_ACTION = "chat_completion"

_SYSTEM_PROMPT = (
    "Classify the user's message into exactly one action label, chosen only "
    f"from this list: {', '.join(KNOWN_ACTIONS)}. "
    f'Use "{FALLBACK_ACTION}" if none of the other labels clearly apply — '
    "don't guess a specific action just because the message mentions a "
    "sensitive topic in passing; the label should reflect what the user is "
    "actually asking to *do*, not merely what they're talking about. "
    "Respond with only the label itself, nothing else."
)


class IntentClassifierService:
    def __init__(self, classifier_llm: LLMProvider) -> None:
        self._classifier_llm = classifier_llm

    def get_model_name(self) -> str:
        return self._classifier_llm.get_model_info().model_name

    async def classify(self, text: str) -> str:
        try:
            response = await self._classifier_llm.generate(
                LLMRequest(
                    messages=[
                        LLMMessage(role="system", content=_SYSTEM_PROMPT),
                        LLMMessage(role="user", content=text),
                    ],
                    temperature=0.0,
                    max_tokens=16,
                )
            )
        except EAGGError:
            return FALLBACK_ACTION

        label = response.content.strip().lower()
        return label if label in KNOWN_ACTIONS else FALLBACK_ACTION

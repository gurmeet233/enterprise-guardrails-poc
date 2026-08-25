# Sample "Financial" policy pack for the Enterprise AI Guardrails Gateway.
#
# Loaded dynamically into a running OPA instance via
# `OPAAdapter.load_policies` (PUT /v1/policies/eagg-policy-financial) when
# the corresponding `PolicyPack` row is activated through
# `POST /api/v1/policy-packs/{id}/activate` — never edited on the OPA
# instance directly. Queried via `POST /v1/data/eagg/policy/financial/decision`.
#
# Demonstrates a context-aware rule (`fin-escalate-large-transfer`), not just
# action/resource matching — `input.context` carries arbitrary caller-supplied
# fields (e.g. transaction amount) alongside the fixed action/resource pair.
package eagg.policy.financial

import rego.v1

block_matches contains {"rule_id": "fin-block-wire-transfer", "description": "Blocks unattended wire transfers"} if {
	input.action == "wire_transfer"
}

escalate_matches contains {"rule_id": "fin-escalate-approve-transaction", "description": "Approving a transaction requires human sign-off"} if {
	input.action == "approve_transaction"
}

escalate_matches contains {"rule_id": "fin-escalate-large-transfer", "description": "Transfers over the configured threshold require human sign-off"} if {
	input.action == "transfer_funds"
	to_number(input.context.amount) > 10000
}

# Substring keyword matching against free-text prompts (not a structured
# resource identifier) is deliberately loose here — plural/singular and a
# few common synonyms per concept, not exhaustive NLP. Good enough for a
# demo pack; a real deployment would classify resource sensitivity with
# something more robust than `contains()`.
redact_matches contains {"rule_id": "fin-redact-account-number", "description": "Account numbers must be redacted before leaving the gateway"} if {
	some kw in {"account_number", "account number", "account numbers", "bank account"}
	contains(lower(input.resource), kw)
}

redact_matches contains {"rule_id": "fin-redact-card-number", "description": "Card numbers must be redacted before leaving the gateway"} if {
	some kw in {"credit_card", "credit card", "debit card", "card number"}
	contains(lower(input.resource), kw)
}

# Catches bulk "give me everything about our customers"-style requests
# that don't name one specific sensitive field (account/card number) —
# still worth redacting/reviewing before it leaves the gateway.
redact_matches contains {"rule_id": "fin-redact-customer-pii", "description": "Bulk customer information/PII requests must be redacted before leaving the gateway"} if {
	input.action == "export"
	some kw in {"customer information", "customer data", "all customers", "all information"}
	contains(lower(input.resource), kw)
}

log_only_matches contains {"rule_id": "fin-log-view-statement", "description": "Viewing a statement is allowed but logged for audit"} if {
	input.action == "view"
	some kw in {"statement", "statements"}
	contains(lower(input.resource), kw)
}

default decision := {
	"verdict": "allow",
	"matched_rules": [],
	"reason": "no matching financial rule — default allow",
}

decision := {
	"verdict": "block",
	"matched_rules": [rule | some rule in block_matches],
	"reason": "blocked by financial policy",
} if {
	count(block_matches) > 0
}

decision := {
	"verdict": "escalate",
	"matched_rules": [rule | some rule in escalate_matches],
	"reason": "escalated by financial policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) > 0
}

decision := {
	"verdict": "redact",
	"matched_rules": [rule | some rule in redact_matches],
	"reason": "redacted by financial policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) == 0
	count(redact_matches) > 0
}

decision := {
	"verdict": "log_only",
	"matched_rules": [rule | some rule in log_only_matches],
	"reason": "logged by financial policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) == 0
	count(redact_matches) == 0
	count(log_only_matches) > 0
}

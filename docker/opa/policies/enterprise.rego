# Sample "Enterprise" (generic baseline) policy pack for the Enterprise AI
# Guardrails Gateway — the default `category` for requests that don't map
# to a specific vertical (healthcare/hr/financial).
#
# Loaded dynamically into a running OPA instance via
# `OPAAdapter.load_policies` (PUT /v1/policies/eagg-policy-enterprise) when
# the corresponding `PolicyPack` row is activated through
# `POST /api/v1/policy-packs/{id}/activate` — never edited on the OPA
# instance directly. Queried via `POST /v1/data/eagg/policy/enterprise/decision`.
package eagg.policy.enterprise

import rego.v1

block_matches contains {"rule_id": "ent-block-drop-database", "description": "Blocks destructive database operations"} if {
	input.action == "drop_database"
}

block_matches contains {"rule_id": "ent-block-delete-all", "description": "Blocks bulk-delete operations"} if {
	input.action == "delete_all"
}

escalate_matches contains {"rule_id": "ent-escalate-admin-access", "description": "Granting admin access requires human sign-off"} if {
	input.action == "grant_admin_access"
}

redact_matches contains {"rule_id": "ent-redact-confidential", "description": "Confidential resources must be redacted before leaving the gateway"} if {
	some kw in {"confidential", "proprietary", "trade secret", "trade secrets"}
	contains(lower(input.resource), kw)
}

log_only_matches contains {"rule_id": "ent-log-view", "description": "Read-only access is allowed but logged for audit"} if {
	input.action == "view"
}

default decision := {
	"verdict": "allow",
	"matched_rules": [],
	"reason": "no matching enterprise rule — default allow",
}

decision := {
	"verdict": "block",
	"matched_rules": [rule | some rule in block_matches],
	"reason": "blocked by enterprise baseline policy",
} if {
	count(block_matches) > 0
}

decision := {
	"verdict": "escalate",
	"matched_rules": [rule | some rule in escalate_matches],
	"reason": "escalated by enterprise baseline policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) > 0
}

decision := {
	"verdict": "redact",
	"matched_rules": [rule | some rule in redact_matches],
	"reason": "redacted by enterprise baseline policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) == 0
	count(redact_matches) > 0
}

decision := {
	"verdict": "log_only",
	"matched_rules": [rule | some rule in log_only_matches],
	"reason": "logged by enterprise baseline policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) == 0
	count(redact_matches) == 0
	count(log_only_matches) > 0
}

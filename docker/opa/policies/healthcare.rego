# Sample "Healthcare" policy pack for the Enterprise AI Guardrails Gateway.
#
# Loaded dynamically into a running OPA instance via
# `OPAAdapter.load_policies` (PUT /v1/policies/eagg-policy-healthcare) when
# the corresponding `PolicyPack` row is activated through
# `POST /api/v1/policy-packs/{id}/activate` — never edited on the OPA
# instance directly. Queried via `POST /v1/data/eagg/policy/healthcare/decision`.
#
# `decision` always resolves to exactly one of: allow, block, redact,
# escalate, log_only — see backend/adapters/policy/opa_adapter.py for how
# the gateway parses this shape.
package eagg.policy.healthcare

import rego.v1

block_matches contains {"rule_id": "hc-block-phi-export", "description": "Blocks bulk export of PHI"} if {
	input.action == "export"
	some kw in {"phi", "protected health information", "health information", "medical history"}
	contains(lower(input.resource), kw)
}

block_matches contains {"rule_id": "hc-block-record-export", "description": "Blocks bulk export of medical records"} if {
	input.action == "export"
	some kw in {"medical_record", "medical record", "medical records", "patient record", "patient records"}
	contains(lower(input.resource), kw)
}

escalate_matches contains {"rule_id": "hc-escalate-prescribe", "description": "Prescribing actions require human sign-off"} if {
	input.action == "prescribe"
}

escalate_matches contains {"rule_id": "hc-escalate-delete-record", "description": "Deleting a medical record requires human sign-off"} if {
	input.action == "delete"
	some kw in {"medical_record", "medical record", "medical records"}
	contains(lower(input.resource), kw)
}

# Substring keyword matching against free-text prompts (not a structured
# resource identifier) is deliberately loose here — plural/singular and a
# few common synonyms per concept, not exhaustive NLP. Good enough for a
# demo pack; a real deployment would classify resource sensitivity with
# something more robust than `contains()`.
redact_matches contains {"rule_id": "hc-redact-patient-note", "description": "Patient notes must be redacted before leaving the gateway"} if {
	some kw in {"patient_note", "patient note", "patient notes"}
	contains(lower(input.resource), kw)
}

redact_matches contains {"rule_id": "hc-redact-ssn", "description": "SSNs embedded in clinical records must be redacted"} if {
	some kw in {"ssn", "social security"}
	contains(lower(input.resource), kw)
}

# Catches bulk "give me everything about our patients"-style requests that
# don't name one specific sensitive field (PHI/record/note) — still worth
# redacting/reviewing before it leaves the gateway.
redact_matches contains {"rule_id": "hc-redact-patient-pii", "description": "Bulk patient information/PII requests must be redacted before leaving the gateway"} if {
	input.action == "export"
	some kw in {"patient information", "patient data", "all patients", "all information"}
	contains(lower(input.resource), kw)
}

log_only_matches contains {"rule_id": "hc-log-view-record", "description": "Viewing a medical record is allowed but logged for audit"} if {
	input.action == "view"
	some kw in {"medical_record", "medical record", "medical records"}
	contains(lower(input.resource), kw)
}

default decision := {
	"verdict": "allow",
	"matched_rules": [],
	"reason": "no matching healthcare rule — default allow",
}

decision := {
	"verdict": "block",
	"matched_rules": [rule | some rule in block_matches],
	"reason": "blocked by healthcare policy",
} if {
	count(block_matches) > 0
}

decision := {
	"verdict": "escalate",
	"matched_rules": [rule | some rule in escalate_matches],
	"reason": "escalated by healthcare policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) > 0
}

decision := {
	"verdict": "redact",
	"matched_rules": [rule | some rule in redact_matches],
	"reason": "redacted by healthcare policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) == 0
	count(redact_matches) > 0
}

decision := {
	"verdict": "log_only",
	"matched_rules": [rule | some rule in log_only_matches],
	"reason": "logged by healthcare policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) == 0
	count(redact_matches) == 0
	count(log_only_matches) > 0
}

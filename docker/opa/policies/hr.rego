# Sample "HR" policy pack for the Enterprise AI Guardrails Gateway.
#
# Loaded dynamically into a running OPA instance via
# `OPAAdapter.load_policies` (PUT /v1/policies/eagg-policy-hr) when the
# corresponding `PolicyPack` row is activated through
# `POST /api/v1/policy-packs/{id}/activate` — never edited on the OPA
# instance directly. Queried via `POST /v1/data/eagg/policy/hr/decision`.
package eagg.policy.hr

import rego.v1

block_matches contains {"rule_id": "hr-block-ssn-export", "description": "Blocks export of employee SSNs"} if {
	input.action == "export"
	some kw in {"employee_ssn", "ssn", "social security"}
	contains(lower(input.resource), kw)
}

escalate_matches contains {"rule_id": "hr-escalate-terminate", "description": "Terminating an employee requires human sign-off"} if {
	input.action == "terminate_employee"
}

escalate_matches contains {"rule_id": "hr-escalate-compensation-change", "description": "Compensation changes require human sign-off"} if {
	input.action == "change_compensation"
}

# Substring keyword matching against free-text prompts (not a structured
# resource identifier) is deliberately loose here — plural/singular and a
# few common synonyms per concept, not exhaustive NLP. Good enough for a
# demo pack; a real deployment would classify resource sensitivity with
# something more robust than `contains()`.
redact_matches contains {"rule_id": "hr-redact-salary", "description": "Salary figures must be redacted before leaving the gateway"} if {
	some kw in {"salary", "salaries", "compensation", "pay stub", "paystub", "wage", "wages"}
	contains(lower(input.resource), kw)
}

redact_matches contains {"rule_id": "hr-redact-performance-review", "description": "Performance review content must be redacted"} if {
	some kw in {"performance_review", "performance review", "performance reviews"}
	contains(lower(input.resource), kw)
}

# Catches bulk "give me everything about our employees"-style requests
# that don't name one specific sensitive field (salary/SSN/performance) —
# still worth redacting/reviewing before it leaves the gateway, since it's
# asking for employee PII in bulk.
redact_matches contains {"rule_id": "hr-redact-employee-pii", "description": "Bulk employee information/PII requests must be redacted before leaving the gateway"} if {
	input.action == "export"
	some kw in {"employee information", "employee data", "employee records", "personal information", "personal data", "all employees", "all information"}
	contains(lower(input.resource), kw)
}

log_only_matches contains {"rule_id": "hr-log-view-record", "description": "Viewing an employee record is allowed but logged for audit"} if {
	input.action == "view"
	some kw in {"employee_record", "employee record", "employee records"}
	contains(lower(input.resource), kw)
}

default decision := {
	"verdict": "allow",
	"matched_rules": [],
	"reason": "no matching HR rule — default allow",
}

decision := {
	"verdict": "block",
	"matched_rules": [rule | some rule in block_matches],
	"reason": "blocked by HR policy",
} if {
	count(block_matches) > 0
}

decision := {
	"verdict": "escalate",
	"matched_rules": [rule | some rule in escalate_matches],
	"reason": "escalated by HR policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) > 0
}

decision := {
	"verdict": "redact",
	"matched_rules": [rule | some rule in redact_matches],
	"reason": "redacted by HR policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) == 0
	count(redact_matches) > 0
}

decision := {
	"verdict": "log_only",
	"matched_rules": [rule | some rule in log_only_matches],
	"reason": "logged by HR policy",
} if {
	count(block_matches) == 0
	count(escalate_matches) == 0
	count(redact_matches) == 0
	count(log_only_matches) > 0
}

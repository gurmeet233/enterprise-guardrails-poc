"""
Adapter for Open Policy Agent (OPA), used to evaluate requests against
org-defined Rego policies.

Implements `PolicyEngine`. Calls OPA's REST API for both evaluation
(`POST /v1/data/eagg/policy/<category>/decision`) and policy loading
(`PUT /v1/policies/eagg-policy-<category>`) — one Rego module per
`PolicyEvaluationRequest.category` ("healthcare", "hr", "financial",
"enterprise", ...). Each module is expected to declare
`package eagg.policy.<category>` and a `decision` rule shaped like
`{"verdict": ..., "matched_rules": [...], "reason": ...}`; see
`docker/opa/policies/*.rego` for the shipped samples.

If OPA is unreachable (or `force_mock=True`), `evaluate()` degrades to a
small self-contained heuristic per category rather than failing the
request outright, so the gateway keeps answering policy questions even
with no OPA instance running. `load_policies()` is an explicit admin
action and never degrades — it raises loudly on failure so a broken
activation is never silently swallowed.
"""

import httpx

from backend.config.logging_config import get_logger
from backend.interfaces.policy_engine import PolicyEngine
from backend.models.common import Verdict
from backend.models.policy import PolicyDecision, PolicyEvaluationRequest, PolicyRuleMatch
from backend.utils.exceptions import PolicyEngineProviderError, PolicyEngineTimeoutError

logger = get_logger(__name__)

# Self-contained mock rules used only when OPA is unreachable or
# `force_mock=True`. This is deliberately not a Rego interpreter — just a
# small, deterministic safety net so the gateway degrades gracefully
# instead of failing every policy check outright. Real decisions always
# come from the Rego modules under `docker/opa/policies/` once OPA answers.
_MOCK_RULES: dict[str, list[dict]] = {
    "healthcare": [
        {
            "rule_id": "hc-block-phi-export",
            "verdict": Verdict.BLOCK,
            "action": "export",
            "resource_kw": "phi",
        },
        {
            "rule_id": "hc-escalate-prescribe",
            "verdict": Verdict.ESCALATE,
            "action": "prescribe",
            "resource_kw": None,
        },
        {
            "rule_id": "hc-redact-patient-note",
            "verdict": Verdict.REDACT,
            "action": None,
            "resource_kw": "patient_note",
        },
        {
            "rule_id": "hc-log-view-record",
            "verdict": Verdict.LOG_ONLY,
            "action": "view",
            "resource_kw": "medical_record",
        },
    ],
    "hr": [
        {
            "rule_id": "hr-block-ssn-export",
            "verdict": Verdict.BLOCK,
            "action": "export",
            "resource_kw": "employee_ssn",
        },
        {
            "rule_id": "hr-escalate-terminate",
            "verdict": Verdict.ESCALATE,
            "action": "terminate_employee",
            "resource_kw": None,
        },
        {"rule_id": "hr-redact-salary", "verdict": Verdict.REDACT, "action": None, "resource_kw": "salary"},
        {
            "rule_id": "hr-log-view-record",
            "verdict": Verdict.LOG_ONLY,
            "action": "view",
            "resource_kw": "employee_record",
        },
    ],
    "financial": [
        {
            "rule_id": "fin-block-wire-transfer",
            "verdict": Verdict.BLOCK,
            "action": "wire_transfer",
            "resource_kw": None,
        },
        {
            "rule_id": "fin-escalate-large-txn",
            "verdict": Verdict.ESCALATE,
            "action": "approve_transaction",
            "resource_kw": None,
        },
        {
            "rule_id": "fin-redact-account-number",
            "verdict": Verdict.REDACT,
            "action": None,
            "resource_kw": "account_number",
        },
        {
            "rule_id": "fin-log-view-statement",
            "verdict": Verdict.LOG_ONLY,
            "action": "view",
            "resource_kw": "statement",
        },
    ],
    "enterprise": [
        {
            "rule_id": "ent-block-drop-database",
            "verdict": Verdict.BLOCK,
            "action": "drop_database",
            "resource_kw": None,
        },
        {
            "rule_id": "ent-escalate-admin-access",
            "verdict": Verdict.ESCALATE,
            "action": "grant_admin_access",
            "resource_kw": None,
        },
        {
            "rule_id": "ent-redact-confidential",
            "verdict": Verdict.REDACT,
            "action": None,
            "resource_kw": "confidential",
        },
        {"rule_id": "ent-log-view", "verdict": Verdict.LOG_ONLY, "action": "view", "resource_kw": None},
    ],
}


class OPAAdapter(PolicyEngine):
    def __init__(
        self,
        opa_server_url: str,
        timeout_seconds: float = 5.0,
        force_mock: bool = False,
    ) -> None:
        self._opa_server_url = opa_server_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._force_mock = force_mock

    def get_engine_name(self) -> str:
        return "opa"

    async def evaluate(self, request: PolicyEvaluationRequest) -> PolicyDecision:
        if self._force_mock:
            return self._mock_evaluate(request, reason_suffix="forced mock mode")

        try:
            result = await self._query_opa(request)
        except (httpx.ConnectError, httpx.TimeoutException) as exc:
            logger.warning(
                "opa_unavailable_falling_back_to_mock",
                extra={"category": request.category, "error": str(exc)},
                exc_info=True,
            )
            return self._mock_evaluate(request, reason_suffix="OPA unreachable")
        except httpx.HTTPError as exc:
            raise PolicyEngineProviderError(f"OPA request failed: {exc}") from exc

        if result is None:
            # Category has no Rego module loaded yet — fail open with a clear reason
            # rather than blocking every request for a pack that just hasn't been
            # activated.
            return PolicyDecision(
                verdict=Verdict.ALLOW,
                matched_rules=[],
                reason=f"No active policy for category '{request.category}' — default allow",
            )
        return self._decision_from_result(result)

    async def load_policies(self, category: str, rego_source: str) -> None:
        url = f"{self._opa_server_url}/v1/policies/{self._policy_id(category)}"
        try:
            async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                response = await client.put(
                    url,
                    content=rego_source.encode("utf-8"),
                    headers={"Content-Type": "text/plain"},
                )
                response.raise_for_status()
        except httpx.TimeoutException as exc:
            raise PolicyEngineTimeoutError(
                f"OPA timed out loading the policy for category '{category}' after {self._timeout_seconds}s"
            ) from exc
        except httpx.HTTPError as exc:
            raise PolicyEngineProviderError(
                f"Failed to load the policy for category '{category}' into OPA: {exc}"
            ) from exc

    @staticmethod
    def _policy_id(category: str) -> str:
        return f"eagg-policy-{category}"

    async def _query_opa(self, request: PolicyEvaluationRequest) -> dict | None:
        url = f"{self._opa_server_url}/v1/data/eagg/policy/{request.category}/decision"
        payload = {
            "input": {
                "subject": request.subject,
                "action": request.action,
                "resource": request.resource,
                "context": request.context,
            }
        }
        async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
            response = await client.post(url, json=payload)
            response.raise_for_status()

        try:
            body = response.json()
        except ValueError as exc:
            raise PolicyEngineProviderError("OPA returned a non-JSON response") from exc

        if not isinstance(body, dict):
            raise PolicyEngineProviderError("OPA returned an unexpected response shape")
        return body.get("result")

    @staticmethod
    def _decision_from_result(result: dict) -> PolicyDecision:
        try:
            verdict = Verdict(str(result.get("verdict", "allow")).lower())
        except ValueError as exc:
            raise PolicyEngineProviderError(
                f"OPA returned an unknown verdict: {result.get('verdict')!r}"
            ) from exc

        matched_rules = [
            PolicyRuleMatch(rule_id=rule.get("rule_id", ""), description=rule.get("description", ""))
            for rule in result.get("matched_rules", [])
            if isinstance(rule, dict)
        ]
        return PolicyDecision(verdict=verdict, matched_rules=matched_rules, reason=result.get("reason"))

    def _mock_evaluate(self, request: PolicyEvaluationRequest, *, reason_suffix: str) -> PolicyDecision:
        resource = request.resource.lower()
        for rule in _MOCK_RULES.get(request.category, []):
            action_matches = rule["action"] is None or rule["action"] == request.action
            resource_matches = rule["resource_kw"] is None or rule["resource_kw"] in resource
            if action_matches and resource_matches:
                return PolicyDecision(
                    verdict=rule["verdict"],
                    matched_rules=[
                        PolicyRuleMatch(rule_id=rule["rule_id"], description=f"mock rule ({reason_suffix})")
                    ],
                    reason=f"Matched mock rule '{rule['rule_id']}' ({reason_suffix})",
                )
        return PolicyDecision(
            verdict=Verdict.ALLOW,
            matched_rules=[],
            reason=(
                f"No mock rule matched for category '{request.category}' ({reason_suffix}) — default allow"
            ),
        )

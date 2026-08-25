# API Reference

All endpoints are versioned under `/api/v1` (except `GET /metrics`, which
is deliberately unversioned — see `backend/observability/metrics.py`).
Interactive, always-current docs are also available at `GET /docs`
(Swagger UI) and `GET /redoc` once the backend is running; this page is a
narrative companion, not a replacement.

## Error envelope

Every non-2xx response (except FastAPI's own 422 validation errors, which
have the same shape) uses one consistent JSON envelope
(`backend/middleware/error_handler.py`):

```json
{
  "error": {
    "code": "POLICY_DENIED",
    "message": "Request blocked by policy engine",
    "details": { "category": "healthcare", "matched_rules": [], "reason": "..." },
    "request_id": "b3f2b9b0-...-...-...-..."
  }
}
```

| `code` | HTTP status | Meaning |
|---|---|---|
| `INPUT_GUARDRAIL_VIOLATION` | 400 | The input guardrail blocked the prompt. |
| `POLICY_DENIED` | 403 | The policy engine returned `BLOCK`. |
| `POLICY_ESCALATION_REQUIRED` | 403 | The policy engine returned `ESCALATE` — the action needs human sign-off; no LLM reply was generated. Shares `POLICY_DENIED`'s status: both mean the request didn't complete, distinguished only by `code`, not `http_status` — a 2xx here would break any standard HTTP client's default success/error detection (`fetch`'s `response.ok`, axios's `validateStatus`, ...), which is exactly what happened before this was fixed. |
| `RESOURCE_NOT_FOUND` | 404 | No row with that ID. |
| `REQUEST_VALIDATION_ERROR` | 422 | Request body failed Pydantic validation (`details.errors` has the field-level list). |
| `LLM_PROVIDER_ERROR` / `LLM_TIMEOUT` | 502 / 504 | The LLM vendor call failed or timed out. |
| `INPUT_GUARDRAIL_PROVIDER_ERROR` / `INPUT_GUARDRAIL_TIMEOUT` | 502 / 504 | The input guardrail's own endpoint failed or timed out (distinct from it blocking a prompt). |
| `OUTPUT_GUARDRAIL_VIOLATION` | 502 | The output guardrail blocked the LLM's reply. |
| `OUTPUT_GUARDRAIL_PROVIDER_ERROR` / `OUTPUT_GUARDRAIL_TIMEOUT` | 502 / 504 | The output guardrail's own endpoint failed or timed out. |
| `PII_DETECTION_ERROR` / `PII_DETECTION_TIMEOUT` | 502 / 504 | The PII detector's own endpoint failed or timed out. |
| `POLICY_ENGINE_PROVIDER_ERROR` / `POLICY_ENGINE_TIMEOUT` | 502 / 504 | OPA itself failed or timed out (distinct from a policy decision). |
| `ADAPTER_NOT_CONFIGURED` / `ADAPTER_NOT_IMPLEMENTED` | 501 | No adapter registered for the configured provider name, or a placeholder adapter. |
| `INTERNAL_SERVER_ERROR` | 500 | Unhandled exception — see the backend logs (`request_id` correlates). |

On a guardrail-pipeline failure past the first stage, `details.partial_trace`
carries whatever stages *did* complete before the failure (see
[`docs/sequence-diagrams.md`](sequence-diagrams.md)), so a client can still
show "PII scan ran clean, policy check is what failed" instead of nothing.

## Chat (the primary pipeline entrypoint)

### `POST /api/v1/chat`

Runs one prompt through the full guardrail pipeline: Input Guardrail → PII
→ Policy → LLM → Output Guardrail.

Request:
```json
{
  "conversation_id": "optional-string",
  "messages": [{ "role": "user", "content": "..." }],
  "model": "optional, overrides LLM_MODEL for this call",
  "category": "healthcare | hr | financial | enterprise (default: enterprise)"
}
```

Response (200):
```json
{
  "conversation_id": "...",
  "request_id": "...",
  "reply": "...",
  "model": "gpt-4o",
  "risk_score": 0.0,
  "risk_level": "none | low | medium | high | critical",
  "latency_ms": 842.1,
  "trace": {
    "input_guardrail": { "verdict": "...", "guardrail_name": "...", "findings": [...], "latency_ms": 12.3 },
    "policy_decision": { "verdict": "...", "matched_rules": [...], "reason": "...", "latency_ms": 1.1 },
    "pii_detection": { "entities": [...], "contains_pii": false, "latency_ms": 0.4 },
    "output_guardrail": { "verdict": "...", "guardrail_name": "...", "findings": [...], "latency_ms": 8.7 },
    "llm_latency_ms": 780.2,
    "detected_action": "export"
  }
}
```

`trace.detected_action` is the action `IntentClassifierService` classified
the prompt as, fed to `PolicyEvaluationRequest.action` — `"chat_completion"`
if classification is disabled/unconfigured/failed (see
`docs/troubleshooting.md`'s "Policy evaluation always returns `allow`"
entry if this stays `"chat_completion"` unexpectedly).

Errors: any of the guardrail/policy/LLM error codes above, with
`details.partial_trace` attached.

## Standalone inspection endpoints

These exercise a single stage directly — useful for debugging a guardrail
in isolation, or a UI that wants to preview a PII scan before sending a
full chat request. None of them write a `RiskAssessment` row (only the
full `/chat` pipeline does).

| Endpoint | Purpose | Notes |
|---|---|---|
| `POST /api/v1/guardrails/input` | Run the input guardrail on arbitrary text | `{text, conversation_id?}` → `{direction: "input", result: GuardrailResult}` |
| `POST /api/v1/guardrails/output` | Run the output guardrail on arbitrary text | Same shape, `direction: "output"` |
| `POST /api/v1/pii/scan` | Detect PII without redacting | `{text, conversation_id?}` → `{result: PIIDetectionResult}` |
| `POST /api/v1/pii/redact` | Detect **and** redact | → `{redacted_text, entities_found}` |
| `POST /api/v1/policies/evaluate` | Evaluate an action/resource pair | `{action, resource, subject?, context?, category?}` → `{decision: PolicyDecision}` |

## Policy pack management

Full CRUD over versioned policy bundles — distinct from
`POST /policies/evaluate` above, which asks "is this allowed right now"
against whatever pack is currently active.

| Method | Path | Notes |
|---|---|---|
| `GET` | `/api/v1/policy-packs` | List. Filters: `category`, `is_active`; paginated (`limit` ≤ 500, `offset`). |
| `GET` | `/api/v1/policy-packs/{id}` | 404 if missing. |
| `POST` | `/api/v1/policy-packs` | Create (201). `rules` is a plain list serialized to `rules_json`; `rego_source` is the raw Rego module text. |
| `PATCH` | `/api/v1/policy-packs/{id}` | Partial update. 404 if missing. |
| `DELETE` | `/api/v1/policy-packs/{id}` | 204. 404 if missing. |
| `POST` | `/api/v1/policy-packs/{id}/activate` | Pushes `rego_source` to the configured `PolicyEngine` (OPA) and deactivates every other active pack in the same `category` in one statement. 404 if missing; `ADAPTER_NOT_CONFIGURED` if no policy engine is configured. |

## Read-only audit/log/risk endpoints

All four follow the same shape: `GET` (list, paginated + filterable) and
`GET /{id}` (404 if missing). None accept `PATCH`/`DELETE` — these are
append-only records.

| Endpoint | Filters | Written by |
|---|---|---|
| `GET /api/v1/audit-logs` | `actor`, `action`, `entity_type` | Admin/CRUD actions unrelated to any one guardrail run (e.g. policy pack edits) — `POST /api/v1/audit-logs` also exists for manually recording one. |
| `GET /api/v1/request-logs` | `method`, `status_code` | `LoggingMiddleware`, once per HTTP request. |
| `GET /api/v1/guardrail-audit-logs` | `stage` (`input`\|`pii`\|`policy`\|`llm`\|`output`), `verdict`, `provider_name` | Every stage service, via `GuardrailStageRecorder` — one row per stage per chat request. This is the audit trail the dashboard's recent-requests view reads from. |
| `GET /api/v1/risk-assessments` | `risk_level`, `category` | `ChatService`, once per completed (non-blocked) chat turn. `POST /api/v1/risk-assessments` also exists for recording one directly. |

## Health

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/health` | Unconditional liveness — "the process is up." Never fails for a downstream dependency outage; used by `docker-compose.yml`'s healthcheck. |
| `GET /api/v1/health/ready` | Readiness — currently checks database connectivity (`SELECT 1`). Returns 503 with `{"status": "not_ready", "checks": [...]}` if any check fails. Intended for a load balancer / Kubernetes readiness probe (see `k8s/13-backend-deployment.yaml`). |

## Metrics

`GET /metrics` (no `/api/v1` prefix, no auth) — Prometheus exposition
format. See [`docs/architecture.md`](architecture.md) and
`backend/observability/metrics.py` for the full metric list (per-stage
guardrail latency/verdict counters, LLM token counters, risk-score
histogram, and generic HTTP request/duration/in-flight metrics).

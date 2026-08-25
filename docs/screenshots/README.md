# Screenshots

Captured from a live local run (`INPUT_GUARDRAIL_ENABLED=false`,
`PII_FORCE_MOCK=true`, `POLICY_ENGINE_FORCE_MOCK=true`, no
`OPENAI_API_KEY` configured in the capture environment — hence the LLM
stage showing `Unavailable` in every completed-request screenshot; see
`docs/troubleshooting.md`). Everything else shown (PII detection, OPA
mock-rule matching, the explainability panel, the audit log table) is
real, unedited application output.

| File | Shows |
|---|---|
| `01-landing-page.jpg` | Landing page. |
| `02-dashboard-empty.jpg` | Runtime Governance Dashboard, idle state — industry selector, prompt input, empty side panels. |
| `03-dashboard-pipeline-result.jpg` | A benign Enterprise-category prompt run through the pipeline: Input Guardrail disabled, PII passed, OPA policy allowed (mock reasoning shown), LLM stage failed (no API key in this environment). |
| `04-explainability-panel.jpg` | The Explainability panel and OPA policy decision detail for the same request. |
| `05-healthcare-pii-policy-redact.jpg` | A Healthcare-category prompt containing an SSN and the `patient_note` keyword — PII flagged, and OPA's mock rule `hc-redact-patient-note` matched and returned `redact`. |
| `06-audit-log-table.jpg` | The Recent Requests audit log table, showing per-stage rows (PII Detection, OPA Policy, LLM) for both requests above, with their real audit IDs, providers, and verdicts. |

To regenerate: start the backend and frontend (see the root
[`README.md`](../../README.md#quick-start)), open the dashboard, and
submit a few prompts across different industry verticals.

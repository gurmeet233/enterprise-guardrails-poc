# Implementation Roadmap

This phase (Phase 0) delivers architecture only. Every phase below assumes
the previous one is merged. Each phase should land as its own PR(s) so
`adapters/*` implementations don't get entangled with unrelated ones.

## Phase 0 — Architecture
- Clean Architecture layout, six interfaces, six placeholder adapters, DI wiring, middleware, config, Docker/Compose skeleton, docs.
- Exit criteria: `uvicorn backend.main:app` boots, `/api/v1/health` returns 200, frontend renders and calls `/health`.

## Phase 0.5 — Persistence foundation (this phase)
- SQLAlchemy engine/session wiring (`backend/config/database.py`), Alembic configured and an initial migration covering all seven tables.
- New persisted entities with full repository → service → router CRUD: `AuditLog`, `RequestLog`, `PolicyPack`, `RiskAssessment` — real SQLite reads/writes, since none of this requires AI/guardrail logic.
- `LoggingMiddleware` now persists a `RequestLog` row per request in addition to its structured log line.
- Authentication placeholder (`backend/config/security.py::get_current_user`) — not enforced anywhere yet.
- Exit criteria: `alembic upgrade head` creates the schema; `uvicorn backend.main:app` still boots with zero manual steps (dev/test `create_all` fallback); the chat/guardrail/policy-evaluate endpoints are unchanged — still `501 NotImplementedError` placeholders.

## Phase 1 — First real LLM call (OpenAI)
- Implemented `OpenAIAdapter.generate` / `.stream` / `.get_model_info` against the real OpenAI API (retry with backoff, outbound rate limiting, timeout, token usage + latency capture).
- Implemented `GuardrailPipeline.run` for the full stage order — Input Guardrail → PII → Policy → LLM → Output Guardrail — not just the no-guardrails case originally scoped here; each optional stage is skipped when its adapter isn't configured rather than failing the request. `ChatService.handle_chat` works end-to-end and persists an aggregate `RiskAssessment` row per chat turn.
- Still open: conversation/message persistence (`ConversationRecord` / `MessageRecord`, already migrated in Phase 0.5) behind a repository — `ChatService` generates a `conversation_id` but doesn't yet persist turns.

## Phase 2 — Input guardrail
- Implement `LlamaPromptGuardAdapter.check`.
- Wire the `InputGuardrailViolation` short-circuit into `GuardrailPipeline.run`.
- Add the audit log write (`GuardrailAuditLogRecord`, already migrated in Phase 0.5) for every guardrail decision.

## Phase 3 — Output guardrail
- Implement `LlamaGuardAdapter.check`.
- Extend the pipeline to run it after `LLMProvider.generate` / before the response reaches the caller.

## Phase 4 — PII detection
- Implement `GoogleSensitiveDataProtectionAdapter.detect` / `.redact`, with a local regex-based mock mode when GCP credentials aren't configured.
- Decide (and document in an ADR) whether redaction happens on input, output, or both by default; expose it as config either way.

## Phase 5 — Policy engine (this phase)
- Implemented `OPAAdapter.evaluate` / `.load_policies` against a real OPA instance (`opa` service uncommented in `docker-compose.yml`); `evaluate()` degrades to a self-contained mock evaluator when OPA is unreachable or `POLICY_ENGINE_FORCE_MOCK=true` rather than failing every request.
- Shipped a starter Rego policy bundle under `docker/opa/policies/` — one module per vertical (`healthcare`, `hr`, `financial`, `enterprise`), each declaring `package eagg.policy.<category>` and a `decision` rule covering all five `Verdict`s (`allow`/`block`/`redact`/`escalate`/`log_only`).
- `PolicyPack` (existing CRUD) gained `category` and `rego_source` columns; `POST /policy-packs/{id}/activate` pushes a pack's Rego module into OPA and deactivates any sibling pack in the same category, so policies are loaded dynamically — no restart, no hardcoded logic in the backend.
- `PolicyService.evaluate` records a `GuardrailAuditLogRecord` (`stage="policy"`) for every decision and raises `PolicyDenialError` on `Verdict.BLOCK`; other verdicts pass through for the caller to act on.
- `backend/scripts/seed_policy_packs.py` loads the four sample packs as `PolicyPack` rows for a zero-manual-steps demo.

## Phase 6 — Validation / eval framework
- Landed as a standalone `promptfoo/` project (custom provider calling
  `/api/v1/chat` directly, six suites — prompt-injection, jailbreak,
  PII-leakage, policy-violations, hallucinations, regression — tiered
  `blocking`/`advisory`) plus `.github/workflows/promptfoo.yml`, rather
  than through `PromptfooAdapter`/`ValidationEngine` (still a placeholder
  — Promptfoo is a standalone CLI eval tool, not a request-path adapter,
  so wiring it behind `ValidationEngine` didn't fit the same shape as the
  other five interfaces). See `promptfoo/README.md` and `BENCHMARKS.md`.

## Phase 7 — Additional LLM providers
- Add `GeminiAdapter`, `ClaudeAdapter`, `LlamaAdapter`, `MistralAdapter` implementing `LLMProvider`.
- Each is a new file + one registry branch — confirms the abstraction held.

## Phase 8 — AuthN/AuthZ
- Replace `backend/config/security.py::get_current_user`'s hardcoded anonymous user with a real scheme (API key or OIDC) that populates `user_id_var` (currently hardcoded to `"-"` in `RequestContextMiddleware`).
- Feed real `subject` data into `PolicyEvaluationRequest`.

## Phase 9 — Frontend guardrails dashboard
- Landed ahead of schedule, once `/chat` had a real trace/risk score to render: enterprise dashboard (industry selector, prompt input, animated pipeline visualization, risk/PII/policy/latency/audit-ID panel, recent-requests audit log table) built against `/chat`, `/audit-logs`, and `/policy-packs`.
- Still open: policy management screens (create/edit/activate packs from the UI — currently read-only display of the active pack) and a dedicated audit log browser beyond the dashboard's recent-requests table.

## Phase 10 — Production hardening
- Rate limiting, request size limits, structured tracing (OpenTelemetry), secrets management (replace raw env vars with a secrets manager integration), load testing, and a migration off SQLite if concurrency demands it.

## Phase 11 — Finalization pass
- Refactor: extracted `GuardrailStageRecorder` (shared audit-log/metrics/
  logging across `PIIService`/`PolicyService`/`GuardrailService`/`LLMService`).
- DI: adapter factories in `config/dependencies.py` are now `@lru_cache`
  singletons (matching `get_langfuse_tracer`'s existing pattern);
  `OpenAIAdapter` shares one pooled `httpx.AsyncClient` + instance-level
  rate limiter instead of one per request, with a shutdown hook.
- APIs: filtering on every list endpoint, a real N+1 fix in policy-pack
  activation (one bulk `UPDATE`), 404 OpenAPI metadata, scoped CORS with
  a wildcard-origin-with-credentials guard at config load.
- Logging: stage-level structured logs (via the mixin), status-aware
  access-log levels, `exc_info` on genuine provider/timeout failures.
- Monitoring: generic HTTP request/duration/in-flight Prometheus metrics,
  Alertmanager + alert rules, a dependency-checking `/health/ready`.
- Infra: Alertmanager added to `docker-compose.yml`; `k8s/` (Kubernetes
  manifests via kustomize, pinned to 1 backend replica — see the SQLite
  note in §7 of `docs/architecture.md`); `.github/workflows/ci.yml`
  (backend lint/type-check/test, frontend lint/build, docker-compose
  validation).
- Docs: this file's framing, the root README, `docs/api.md`,
  `docs/sequence-diagrams.md`, `docs/deployment-guide.md`,
  `docs/troubleshooting.md`, `docs/demo-script.md`, `docs/screenshots/`.
- Explicitly **not** done, with reasoning recorded rather than silently
  skipped: moving guardrail-stage DB writes onto a worker thread pool
  (`run_in_threadpool`) — broke SQLite-backed test fixtures using
  `SingletonThreadPool`'s per-thread connection behavior; see
  `docs/troubleshooting.md`. Real fix is async SQLAlchemy end-to-end,
  which is a bigger change than a finalization pass should absorb.

## Non-goals for this document
- Exact ticket breakdown / estimates — owned by whoever picks up each phase.
- Vendor selection beyond what's already named (e.g. *which* policy bundle format) — deferred to that phase's design doc.

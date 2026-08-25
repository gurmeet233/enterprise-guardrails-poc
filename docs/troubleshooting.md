# Troubleshooting Guide

Organized by symptom. Most of these trace back to one of a handful of
root causes that show up repeatedly across this codebase — read the
"Why" on each one, not just the fix, since the same root cause often
explains more than one symptom.

## "Every chat request fails, even completely benign ones"

**Check `INPUT_GUARDRAIL_ENABLED` and `PROMPT_GUARD_API_BASE_URL` first.**
Unlike every other stage (PII, Policy, Output Guardrail), the input
guardrail (`LlamaPromptGuardAdapter`) has **no offline mock mode**. If
`INPUT_GUARDRAIL_ENABLED=true` (the default) and no reachable endpoint is
configured, it tries to POST to an empty/unset URL and every single
request fails with `INPUT_GUARDRAIL_PROVIDER_ERROR` (502) — not just
attack prompts, everything.

Fix: either configure a real, reachable `PROMPT_GUARD_API_BASE_URL` (an
OpenAI-compatible chat-completions endpoint — Groq hosts Llama Prompt
Guard 2 live), or set `INPUT_GUARDRAIL_ENABLED=false` if you don't have
one available (local dev, CI, a quick demo).

Contrast with Output Guardrail / PII / Policy: `LlamaGuardAdapter` and
`GoogleSensitiveDataProtectionAdapter` both auto-degrade to a deterministic
regex/keyword heuristic when unconfigured (no `force_mock` needed); `OPAAdapter`
auto-degrades to its own mock rules on connection failure. Only the input
guardrail has no such fallback.

## "Every chat request fails with `LLM_PROVIDER_ERROR`"

There is no LLM mock anywhere in this codebase — every suite/endpoint that
reaches the LLM stage needs a real, working provider, even ones only
nominally testing an earlier stage. Which fix applies depends on
`LLM_PROVIDER`:

- **`gemini` (the default)**: the error message names the real cause —
  `GeminiAdapter` authenticates via Application Default Credentials, not
  an API key, and raises a clear `LLMProviderError` (not a raw 500) when
  ADC can't be resolved. Run `gcloud auth application-default login`
  locally, or set `GOOGLE_APPLICATION_CREDENTIALS` to a service-account
  key; in deployment, grant the running identity `roles/aiplatform.user`
  and set `GEMINI_PROJECT_ID`. Credentials are resolved lazily on first
  use, not at construction, so a process that never serves a chat request
  never touches ADC at all — including at shutdown, when
  `get_llm_provider()` is called unconditionally to release pooled
  resources.
- **`openai`**: `OPENAI_API_KEY` is empty or unset (surfaces as `'Illegal
  header value'`). Set it in `.env` (or the `eagg-backend-secrets` k8s
  Secret / CI secret).

## "Policy evaluation always returns `allow`, never `block`"

**As of `IntentClassifierService`, this should no longer happen for a
prompt that clearly states an action** (e.g. "export the patient
records") — `GuardrailPipeline.run` now classifies a real `action` via a
small Gemini call and feeds that to policy, instead of the hardcoded
`action="chat_completion"` every chat request used to send. If BLOCK/
ESCALATE-gated rules still never fire through chat, check in order:

1. **`INTENT_CLASSIFICATION_ENABLED=true`** and **`POLICY_ENGINE_ENABLED=true`**
   — classification is skipped entirely if policy isn't configured, since
   there'd be nothing to feed the classified action to.
2. **`GEMINI_PROJECT_ID`/ADC are set up** — the classifier always uses
   Gemini via Vertex AI regardless of `LLM_PROVIDER` (see
   `Settings.intent_classifier_model`). If credentials aren't resolvable,
   classification fails *safely* (falls back to `chat_completion`,
   doesn't error the request) — check `trace.detected_action` on the
   chat response; if it's always `"chat_completion"` even for prompts
   that obviously state an action, this is almost certainly why.
3. **The prompt has to actually state the action**, not just mention a
   sensitive topic — "tell me about patient privacy policy" correctly
   classifies as `chat_completion`, not `export`; the classifier is
   deliberately conservative about this (see its system prompt in
   `backend/services/intent_classifier_service.py`) so it doesn't
   over-trigger BLOCK/ESCALATE on merely-related phrasing.
4. **Resource-content-only rules** (`REDACT`, e.g. `hr-redact-salary`) never
   needed a real action and always worked through chat — if only those
   fire and action-gated ones don't, that's still items 1-3 above, not a
   separate problem.

`POST /api/v1/policies/evaluate` (the standalone policy-check endpoint)
remains the way to test a specific action/resource/category combination
directly, bypassing classification entirely.

Also note: `ESCALATE` no longer passes through unenforced either — it now
raises `PolicyEscalationError` (`POLICY_ESCALATION_REQUIRED`, 403 — same
status as `PolicyDenialError`, since both mean "request didn't complete"
and only need `code` to distinguish them, not `http_status`) the
same way `BLOCK` raises `PolicyDenialError`, and `REDACT` no longer
silently does nothing — it adds a system instruction telling the LLM what
it must not reveal in its reply (see `GuardrailPipeline._build_redact_notice`),
rather than stripping text from the prompt (OPA gives no exact span to
strip).

## "PII/Policy mock rules aren't firing on my test prompt"

Both mocks match on **exact substrings**, case-insensitively for PII,
case-sensitively-lowered for policy:

- PII mock patterns (`backend/adapters/pii/google_sensitive_data_protection_adapter.py::_MOCK_PATTERNS`):
  `SSN` needs `\d{3}-\d{2}-\d{4}` (dashes, not spaces); `CREDIT_CARD` needs
  4 groups of 4 digits separated by `-` or space; `MEDICAL_RECORD` needs
  `MRN` prefix; `DRIVING_LICENSE` needs a `DL` prefix, not just any
  license-shaped string; `PASSPORT` matches 1-2 letters + 6-9 digits
  (careful: this can also match things you didn't intend).
- Policy mock rules (`backend/adapters/policy/opa_adapter.py::_MOCK_RULES`)
  match a literal keyword *substring* in the (already PII-redacted)
  resource text — e.g. `"patient_note"` for healthcare, `"salary"` for
  hr, `"account_number"` for financial, `"confidential"` for enterprise.
  A close paraphrase won't match; it needs the literal keyword.

Check `trace.pii_detection.entities` / `trace.policy_decision.matched_rules`
in the response (or the `guardrail-audit-logs` table) to see exactly what
did or didn't fire, rather than guessing from the reply text alone.

## "OPA policy pack activation succeeds but decisions still look like the mock"

Two independent things must both be true for real Rego decisions: (1) OPA
is reachable at `OPA_SERVER_URL` and (2) `POLICY_ENGINE_FORCE_MOCK=false`.
If OPA is reachable but simply has no policy loaded yet for that
`category`, `OPAAdapter.evaluate` returns a `default allow` decision
without an error (`"No active policy for category '...' — default
allow"`) — that's not the mock path, it's a legitimate "nothing loaded"
result. Run `python -m backend.scripts.seed_policy_packs` then
`POST /policy-packs/{id}/activate` for the category you're testing (see
`docs/deployment-guide.md`).

## "The backend won't start: `sqlite3.OperationalError` / `unable to open database file`"

The parent directory for `DATABASE_URL`'s path doesn't exist yet.
`backend/config/database.py::ensure_sqlite_directory` normally handles
this automatically — if you're calling `create_engine` some other way
(a custom script, a REPL), call that function first, or just
`mkdir -p` the directory yourself (`data/` at the repo root by default).

## "CORS requests from my frontend are rejected"

Check `ALLOWED_ORIGINS` matches your frontend's *exact* origin (scheme +
host + port) — `Settings` also **rejects `ALLOWED_ORIGINS=*` outright at
startup** (the app won't boot) if you try to combine a wildcard origin
with credentials, which `backend/main.py`'s `CORSMiddleware` always has
enabled. List explicit origins, comma-separated, instead. Also note
`allow_methods`/`allow_headers` are scoped to
`GET/POST/PATCH/DELETE` and `Content-Type/Authorization` — a `PUT` or a
custom header will be rejected by the browser preflight even if the
origin matches.

## "A background task / script can't see rows written by the app" (or vice versa)

Check `DATABASE_URL` matches between the two processes. A common trap:
running a one-off script with a different working directory, so a
relative `sqlite:///./data/eagg.db` resolves to a different file than the
one the running server uses. Use an absolute path, or run scripts from
the same working directory as the server.

## "Tests fail after touching `backend/config/dependencies.py` or an adapter"

The six adapter factories (`get_llm_provider`, `get_input_guardrail`, etc.)
are `@lru_cache`'d process-wide singletons. If a test needs a *different*
adapter behavior than another test in the same process, don't rely on
changing `Settings`/env vars mid-run — that cache won't see it. Use
`app.dependency_overrides[get_xxx] = lambda: my_fake` instead (see
`tests/backend/integration/test_*_router.py` for the established
pattern) — overrides replace the function wholesale, so the cached real
implementation is simply never invoked.

## "I added `run_in_threadpool` around a DB call and tests broke with `no such table`"

This is a known, deliberately-not-applied optimization — see
`docs/architecture.md` and the note in
`backend/services/guardrail_stage_recorder.py`'s history. SQLite's
default connection pool (`SingletonThreadPool`, used for `:memory:` URLs)
hands a *different*, unmigrated connection to a new thread. Several test
fixtures build their own ad-hoc `sqlite:///:memory:` engine without
`poolclass=StaticPool`, so moving a DB call onto a worker thread breaks
them. The real backend engine (`backend/config/database.py`) already uses
`StaticPool` for exactly this reason — but that only helps call sites that
go through `get_db()`/the real engine, not tests with their own hand-rolled
engine. If you need this again, either add `poolclass=StaticPool` to every
affected test fixture, or migrate to async SQLAlchemy instead.

## "Alerts aren't reaching anyone"

Expected out of the box. `docker/alertmanager/alertmanager.yml` ships
with a `null` receiver — no Slack/email/PagerDuty credentials belong in
this repo. Alerts are visible in Alertmanager's own UI
(http://localhost:9093) and Prometheus's Alerts tab, but nothing is
notified externally until you add a real receiver.

## "The frontend build/lint fails on a shadcn `ui/` component with a fast-refresh warning"

Expected to be silenced already — `.eslintrc.cjs` has an `overrides`
block turning off `react-refresh/only-export-components` specifically
for `src/components/ui/**`, since shadcn's generated primitives
intentionally co-export a component and its `cva(...)` variants function.
If you see this warning reappear on a *new* file outside `ui/`, that one
probably does need splitting (move the shared constant/function to its
own file) — the override is scoped narrowly on purpose.

## Where to look next

- Backend logs are structured JSON (`LOG_FORMAT=json`) with `request_id`/
  `user_id` on every line (`backend/config/logging_config.py`) — grep by
  `request_id` to follow one request across every log line it produced.
- `GET /api/v1/guardrail-audit-logs?request_id=...` (via the generic
  filter support — not request_id-filterable directly today, but every
  row carries it) or the Jaeger UI trace for the same `request_id` shows
  exactly which stage did what.
- `GET /api/v1/health/ready` for a quick dependency-connectivity check.

# Enterprise AI Guardrails Gateway (EAGG)

A provider-agnostic guardrails layer that sits in front of any LLM,
enforcing input/output guardrails, policy decisions, PII detection/
redaction, and audit logging on every request — before a prompt reaches a
model, and before a response reaches a caller.

## What this is

A finalized, production-shaped reference implementation: a FastAPI
backend (Clean Architecture — interfaces/adapters/services/routers) and a
React/TypeScript/Tailwind/shadcn dashboard, wired to real (if often
mock-capable) implementations of every stage:

| Stage | What it does | Real adapter | Offline mock? |
|---|---|---|---|
| Input Guardrail | Blocks prompt injection/jailbreak attempts | Llama Prompt Guard 2, via a HuggingFace-style text-classification endpoint (Hugging Face's own free Inference API, or self-hosted — see `local-prompt-guard/`) | **No** — see [`docs/troubleshooting.md`](docs/troubleshooting.md) |
| PII/PHI | Detects and redacts sensitive spans before the LLM sees them | Google Sensitive Data Protection | Yes, auto-enabled if unconfigured |
| Policy | Per-industry (healthcare/hr/financial/enterprise) allow/redact/block/escalate decisions | Open Policy Agent (Rego) | Yes, auto-degrades if OPA unreachable |
| LLM | Generates the reply | Gemini via Vertex AI (default; retry/backoff/rate-limit), OpenAI as an alternative `LLM_PROVIDER` | No mock — a real provider is always required |
| Output Guardrail | Blocks unsafe completions before they reach the caller | Llama Guard 4, via an OpenAI-compatible chat-completions endpoint (DeepInfra hosts it live — Groq deprecated its own Llama Guard 4 endpoint on 2026-03-05) | Yes, auto-enabled if unconfigured |
| Validation | Red-team/regression evals against the live pipeline | Promptfoo (see [`promptfoo/`](promptfoo/README.md)) | N/A — a separate eval tool, not a request-path stage |

Every stage's decision is Prometheus-instrumented, OpenTelemetry-traced,
and written to an audit log row — see
[`docs/architecture.md`](docs/architecture.md) for the full design and
[`docs/api.md`](docs/api.md) for every endpoint.

## Tech stack

| Layer         | Choice                                                          |
|---------------|------------------------------------------------------------------|
| Frontend      | React, TypeScript, Vite, Tailwind CSS, shadcn/ui                 |
| Backend       | Python, FastAPI                                                  |
| Database      | SQLite (via SQLAlchemy) — see [`docs/troubleshooting.md`](docs/troubleshooting.md) for its single-writer/single-replica implications |
| Policy engine | Open Policy Agent (Rego)                                         |
| Observability | OpenTelemetry + Jaeger, Prometheus + Grafana + Alertmanager, Langfuse (optional) |
| Evaluation    | Promptfoo (red-team + regression suites, see [`promptfoo/`](promptfoo/README.md)) |
| Container     | Docker, docker-compose (local), Kubernetes manifests (`k8s/`)   |
| LLM           | Gemini (Vertex AI) by default, OpenAI as an alternative `LLM_PROVIDER`; Claude, Llama, Mistral are drop-in adapters via the same `LLMProvider` interface |

## Quick start

### One-command local dev (Windows/PowerShell)

Two ways to run the same services, depending on where you want the
terminals to live:

**Standalone windows** — one PowerShell window per service, outside the editor:
```powershell
.\scripts\start-dev.ps1
```
Starts Docker Desktop (if not already running) -> OPA -> Jaeger ->
backend -> re-seeds/re-activates all 4 policy packs -> frontend, each
skipped if already up. See the script's own header comment for details.
Input Guardrail (Prompt Guard) uses Hugging Face's free Inference API by
default — nothing to start locally for it; see
`local-prompt-guard/README.md` only if you've deliberately switched to
the self-hosted alternative.

**VS Code integrated terminal panels** — each service in its own tab inside
VS Code's own Terminal panel, instead of separate OS windows: open the
Command Palette (`Ctrl+Shift+P`) → **Tasks: Run Task** → **Dev: Start
Everything** (or run each task individually — `OPA: Up`, `Jaeger: Up`,
`Backend: Serve`, `Frontend: Serve`, `OPA: Seed & Activate Policy
Packs`). Defined in `.vscode/tasks.json`; the seed/activate task waits on
backend + OPA itself (via the same `scripts/seed-policy-packs.ps1` the
standalone-window flow uses), so it's safe to launch everything at once
without manually sequencing anything. `Observability Stack: Up
(Prometheus/Alertmanager/Grafana)` is available too but deliberately not
part of "Dev: Start Everything" — it's genuinely optional metrics/
dashboards, not part of the core guardrail pipeline; run it by itself
when you want it (see the "Metrics & dashboards" section below).

### With Docker (recommended)

```bash
cp .env.example .env        # fill in GEMINI_PROJECT_ID at minimum (see note below)
docker compose up --build
# frontend:    http://localhost:5173
# backend:     http://localhost:8000/api/v1/health
# Jaeger UI:   http://localhost:16686
# Prometheus:  http://localhost:9090
# Grafana:     http://localhost:3000  (admin/admin)
# Alertmanager http://localhost:9093
# OPA:         http://localhost:8181
```

### Local development

```bash
# backend — uv manages the venv (backend/.venv) from backend/pyproject.toml + uv.lock
cd backend
uv sync --extra dev
cp ../.env.example ../.env
uv run alembic upgrade head              # creates backend/data/eagg.db with the current schema
uv run uvicorn backend.main:app --reload --app-dir ..

# frontend (separate terminal)
cd frontend
cp .env.example .env
npm install
npm run dev
```

**Minimum viable local config**: two stages have no offline mock, so
defaults alone won't get a chat request through locally:

- `INPUT_GUARDRAIL_ENABLED=true` with no `PROMPT_GUARD_API_BASE_URL`
  configured — every chat request fails (unlike PII/Policy/Output
  Guardrail, which all auto-degrade to a mock). Set
  `INPUT_GUARDRAIL_ENABLED=false` for a quick local run, or point it at a
  real endpoint.
- `LLM_PROVIDER=gemini` (the default) with no local GCP Application
  Default Credentials — `GeminiAdapter` authenticates via ADC, not an API
  key, and there's nothing to fall back to on a laptop that's never run
  `gcloud auth application-default login`. Either run that command once
  (or point `GOOGLE_APPLICATION_CREDENTIALS` at a service-account key), or
  set `LLM_PROVIDER=openai` + `OPENAI_API_KEY` locally instead.

See [`docs/troubleshooting.md`](docs/troubleshooting.md).

### Metrics & dashboards (optional)

Prometheus + Alertmanager + Grafana (`docker/prometheus/`, `docker/alertmanager/`,
`docker/grafana/`) are genuinely optional — not part of the guardrail
pipeline itself, just observability on top of it. `docker compose up --build`
starts them along with everything else; running the backend locally
instead (either quick-start above), bring just this stack up with:

```powershell
docker compose up -d prometheus alertmanager grafana
```

- Prometheus UI: http://localhost:9090 · Alertmanager: http://localhost:9093
- Grafana: http://localhost:3000 (anonymous viewer access is enabled; sign in
  as `admin`/`admin` to edit) — auto-provisioned with the Prometheus
  datasource and the `EAGG — Runtime Governance Overview` starter dashboard,
  nothing to click through.
- Requires the backend bound to `0.0.0.0`, not `127.0.0.1` (both
  `scripts/start-dev.ps1` and the `Backend: Serve` VS Code task already
  pass `--host 0.0.0.0`), and `host.docker.internal` present in `.env`'s
  `ALLOWED_HOSTS` (already in `.env.example`) — `docker/prometheus/prometheus.yml`
  scrapes the host-run backend via `host.docker.internal:8000` from inside
  its own container, and `TrustedHostMiddleware` 400s that request without
  the allow-listed host header.

### Tests

```bash
uv sync --project backend --extra dev
uv run --project backend pytest          # from the repo root — conftest.py + pytest.ini handle the rest
uv run --project backend ruff check backend && uv run --project backend ruff format --check backend && uv run --project backend mypy backend
```

```bash
cd frontend && npm run lint && npm run build
```

### Guardrail evaluation suites (Promptfoo)

```bash
cd promptfoo && npm install
bash scripts/run-local.sh   # or scripts/run-local.ps1 on Windows
```

See [`promptfoo/README.md`](promptfoo/README.md) and
[`promptfoo/BENCHMARKS.md`](promptfoo/BENCHMARKS.md).

### Kubernetes

```bash
kubectl apply -k k8s/
```

See [`docs/deployment-guide.md`](docs/deployment-guide.md) for the full
walkthrough (secrets, ingress host, observability via
`kube-prometheus-stack`).

## Configuration reference

Every environment variable is declared, defaulted, and commented in
[`.env.example`](.env.example) — copy it to `.env` and edit in place
rather than looking values up elsewhere. The broad groups: application
(`APP_*`, `API_*`, `LOG_*`), security (`SECRET_KEY`, `ALLOWED_ORIGINS`,
`ALLOWED_HOSTS`), database (`DATABASE_URL`), LLM (`LLM_*`,
`OPENAI_API_KEY`/`OPENAI_BASE_URL`), input guardrail (`INPUT_GUARDRAIL_*`,
`PROMPT_GUARD_*`), output guardrail (`OUTPUT_GUARDRAIL_*`,
`LLAMA_GUARD_*`), PII (`PII_*`, `GOOGLE_DLP_*`), policy
(`POLICY_ENGINE_*`, `OPA_SERVER_URL`), validation (`VALIDATION_ENGINE_*`),
and observability (`OTEL_*`, `PROMETHEUS_ENABLED`, `LANGFUSE_*`).

## Repository layout

```
enterprise-guardrails-poc/
├── backend/     FastAPI service — Clean Architecture layers, see below
├── frontend/    React + Vite + Tailwind + shadcn/ui dashboard
├── shared/      Contracts kept identical across frontend and backend
├── promptfoo/   Red-team/regression eval suites against the live pipeline
├── local-prompt-guard/  Self-hosted stand-in for a hosted Prompt Guard endpoint
├── scripts/     Repo-wide dev-convenience scripts (start-dev.ps1, seed-policy-packs.ps1)
├── .vscode/     tasks.json — same dev services as start-dev.ps1, as VS Code integrated-terminal tasks
├── docker/      Per-service Dockerfiles + nginx/prometheus/grafana/alertmanager/OPA config
├── k8s/         Kubernetes manifests (kustomize) — see docs/deployment-guide.md
├── docs/        Architecture, API reference, sequence diagrams, deployment/troubleshooting guides, ADRs
├── .github/workflows/  CI (backend lint/type-check/test, frontend lint/build, docker-compose validation) + Promptfoo evals
└── tests/       Backend (pytest) and frontend (reserved) test suites
```

## Folder guide

### Top level

| Folder | Purpose |
|---|---|
| `backend/` | The FastAPI gateway: routing, orchestration, interfaces, adapters, persistence models, configuration, middleware. Everything server-side lives here. |
| `frontend/` | The React SPA dashboard: prompt input, pipeline visualization, explainability panel, audit log table. |
| `shared/` | Type/constant definitions that must stay identical on both sides of the HTTP boundary (error codes, verdict enums), so a drift between frontend and backend expectations is caught at compile time, not runtime. |
| `promptfoo/` | Red-team (prompt-injection, jailbreak) and regression (PII leakage, policy violations, hallucinations, benign-prompt) eval suites against the live `/api/v1/chat` endpoint. |
| `local-prompt-guard/` | Standalone FastAPI server wrapping the real `Llama-Prompt-Guard-2-86M` locally, speaking the same OpenAI-compatible chat-completions shape as a hosted provider — a zero-account fallback for the Input Guardrail. See its own README. |
| `scripts/` | Repo-wide dev-convenience scripts: `start-dev.ps1` (standalone-window startup), `seed-policy-packs.ps1` (waits for backend+OPA, then seeds/activates all 4 policy packs — also used directly by `.vscode/tasks.json`), `lib/http-wait.ps1` (shared polling helpers both of the above dot-source). |
| `docker/` | One Dockerfile per service (`backend/`, `frontend/`), plus `nginx/`, `opa/policies/`, `prometheus/`, `grafana/`, `alertmanager/` config. `opa/Dockerfile` is a separate, cost-effective-deployment-only variant that bakes `opa/policies/*.rego` into the image at build time instead of relying on the backend to push them in dynamically — see `docs/deployment-guide.md` §3. |
| `k8s/` | Kustomize-based Kubernetes manifests (namespace, ConfigMap/Secret, Deployments/Services, Ingress) mirroring `docker-compose.yml`'s services. |
| `docs/` | Design and operational documentation — see the Documentation section below. |
| `tests/` | `backend/unit` and `backend/integration` pytest suites; `frontend/` is reserved for Vitest/RTL tests. |
| `docker-compose.yml` | Boots the full local stack: backend, frontend, OPA, Jaeger, Prometheus, Grafana, Alertmanager. |
| `.env.example` | Every environment variable the backend/frontend read, with safe defaults and comments — copy to `.env`. |
| `pytest.ini` / `conftest.py` | Let `pytest` run from the repo root and resolve `import backend.*` from `tests/`, without needing `cd backend` first. |

### `backend/` in detail

| Folder | Purpose |
|---|---|
| `api/` | API versioning root. `api/v1/api.py` aggregates that version's routers into one `APIRouter`; a future `api/v2/` would do the same without touching v1. |
| `routers/` | FastAPI route handlers: `chat_router.py`, `guardrail_router.py`, `pii_router.py`, `policy_router.py`, `policy_pack_router.py`, `audit_log_router.py`, `request_log_router.py`, `guardrail_audit_log_router.py`, `risk_assessment_router.py`, `health_router.py`. Thin — parse the request, call a service, return its result. |
| `services/` | Application/use-case layer: `ChatService` (orchestrates the full pipeline), `GuardrailService`, `PolicyService`, `PIIService`, `LLMService`, `ValidationService`, plus `AuditLogService` / `RequestLogService` / `PolicyPackService` / `RiskAssessmentService` / `GuardrailAuditLogQueryService` for the persisted entities. `guardrail_stage_recorder.py`'s `GuardrailStageRecorder` mixin centralizes the audit-log-write + Prometheus-metric + structured-log pattern every stage service shares. |
| `repositories/` | SQLAlchemy CRUD, one class per persisted entity, all extending `base.py::BaseRepository` (generic list/get/create/update/delete, plus keyword-based equality filtering). The only layer allowed to issue queries. |
| `guardrails/` | `registry.py` is the composition root — the only place that imports concrete adapter classes and picks one based on `Settings`. `pipeline.py` implements the multi-stage guardrail flow (Input → PII → Policy → LLM → Output) a chat request travels through, with OpenTelemetry spans per stage. |
| `interfaces/` | The six abstract "ports": `LLMProvider`, `InputGuardrail`, `OutputGuardrail`, `PolicyEngine`, `PIIDetector`, `ValidationEngine`. Methods only — this is what makes every one of these services replaceable without touching business logic. |
| `adapters/` | Concrete "plugs" implementing the interfaces above: `llm/openai_adapter.py`, `input_guardrails/llama_prompt_guard_adapter.py`, `output_guardrails/llama_guard_adapter.py`, `policy/opa_adapter.py`, `pii/google_sensitive_data_protection_adapter.py`, `validation/promptfoo_adapter.py` (placeholder — Promptfoo is run directly, see `promptfoo/`). |
| `models/` | Domain layer: provider-agnostic Pydantic DTOs used by the interfaces (`llm.py`, `guardrail.py`, `policy.py`, `pii.py`, `validation.py`, `common.py`) plus the SQLAlchemy ORM table definitions (`orm.py`). |
| `schemas/` | API-layer request/response Pydantic models — distinct from `models/` because an API contract and a domain object are allowed to evolve independently. |
| `config/` | `settings.py` (env-sourced config, incl. the CORS wildcard-origin-with-credentials guard), `dependencies.py` (FastAPI DI providers — adapter factories are `@lru_cache` singletons), `database.py` (SQLAlchemy engine/session + `get_db()`), `logging_config.py` (structured JSON logging). |
| `middleware/` | `request_context.py` (request ID + user ID via `ContextVar`), `logging_middleware.py` (access logs, HTTP Prometheus metrics, persists a `RequestLog` row), `error_handler.py` (global exception → JSON error envelope), `security_headers.py`. |
| `observability/` | `tracing.py` (OpenTelemetry), `metrics.py` (Prometheus — guardrail-stage and generic HTTP metrics, exposed at `GET /metrics`), `langfuse_tracer.py` (best-effort LLM call tracing, no-op unless configured). |
| `utils/` | `exceptions.py` (the `EAGGError` hierarchy every layer raises instead of bare exceptions) and `context.py` (the `ContextVar`s middleware populates). |
| `alembic.ini` / `alembic/` | Schema migrations. `env.py` reads `DATABASE_URL` from `Settings`, so it always targets the same database the app uses. |
| `main.py` | Composition of the FastAPI app: middleware, exception handlers, versioned API router, metrics/tracing instrumentation, and the startup/shutdown lifespan (closes the pooled LLM HTTP client on shutdown). |
| `data/` | SQLite database file lives here at runtime (git-ignored). |

### `frontend/` in detail

| Folder | Purpose |
|---|---|
| `src/components/ui/` | shadcn/ui components exactly as generated by the shadcn CLI. |
| `src/pages/` | Route-level components (`LandingPage.tsx`, `DashboardPage.tsx`). |
| `src/features/dashboard/` | Prompt input, pipeline visualization, explainability panel, audit log table, industry selector. |
| `src/features/layout/` | App shell, system status indicator. |
| `src/api/` | The only layer allowed to call `fetch` — typed request functions the rest of the app imports instead of hitting the network directly. |
| `src/hooks/` | React Query hooks (`useChatSubmit`, `useAuditLogs`, `useHealth`, `usePolicyPacks`). |
| `src/lib/` | Small framework-agnostic helpers. |
| `src/types/` | TypeScript types mirroring backend schemas. |

## Documentation

- [`docs/architecture.md`](docs/architecture.md) — layering, adapter pattern, DI composition root, request-flow and container diagrams (Mermaid).
- [`docs/api.md`](docs/api.md) — every REST endpoint, request/response shapes, the error envelope.
- [`docs/sequence-diagrams.md`](docs/sequence-diagrams.md) — request-flow sequence diagrams for the chat pipeline, blocked-request paths, and policy pack activation.
- [`docs/deployment-guide.md`](docs/deployment-guide.md) — local, docker-compose, and Kubernetes deployment paths.
- [`docs/troubleshooting.md`](docs/troubleshooting.md) — common failure modes and how to diagnose them.
- [`docs/coding-standards.md`](docs/coding-standards.md) — layering rules, typing, naming, testing expectations.
- [`docs/roadmap.md`](docs/roadmap.md) — phase-by-phase implementation history.
- [`docs/adr/`](docs/adr/) — architecture decision records.
- [`docs/demo-script.md`](docs/demo-script.md) — a narrated walkthrough script for a product demo recording.
- [`promptfoo/README.md`](promptfoo/README.md) / [`promptfoo/BENCHMARKS.md`](promptfoo/BENCHMARKS.md) — guardrail evaluation suites.

# EAGG Architecture

## 1. Goals and constraints

The Enterprise AI Guardrails Gateway (EAGG) sits between client applications
and one or more LLM providers, enforcing input/output guardrails, policy
decisions, PII handling, and validation before a request reaches a model or
a response reaches a caller.

Two constraints drive every structural decision in this codebase:

1. **Every major service is replaceable.** The LLM vendor, the guardrail
   models, the policy engine, the PII detector, and the validation engine
   must each be swappable via configuration — not code changes.
2. **The Clean Architecture + Adapter Pattern skeleton is load-bearing,
   not scaffolding.** Every interface now has a real adapter (OpenAI,
   Llama Prompt Guard 2, Llama Guard 4, OPA, Google Sensitive Data
   Protection) behind it — see the table in the root
   [`README.md`](../README.md#what-this-is) for which of those have an
   offline mock and which don't.

## 2. Layering (Clean Architecture)

```mermaid
flowchart TB
    subgraph Presentation["Presentation layer"]
        R["routers/ (FastAPI route handlers)"]
        API["api/ (versioning: /api/v1, /api/v2, ...)"]
    end

    subgraph Application["Application layer"]
        S["services/ (use-case orchestration)"]
        G["guardrails/ (pipeline orchestration + adapter registry)"]
    end

    subgraph Domain["Domain layer"]
        I["interfaces/ (ports — LLMProvider, InputGuardrail, OutputGuardrail,\nPolicyEngine, PIIDetector, ValidationEngine)"]
        M["models/ (provider-agnostic DTOs + ORM tables)"]
    end

    subgraph Infrastructure["Infrastructure layer"]
        A["adapters/ (concrete implementations per provider)"]
        REPO["repositories/ (SQLAlchemy CRUD per persisted entity)"]
        CFG["config/ (settings, DI providers, logging, DB engine/session)"]
        MW["middleware/ (request context, logging, errors, security headers)"]
    end

    API --> R --> S --> G
    S -.depends on.-> I
    G -.depends on.-> I
    A -.implements.-> I
    S --> REPO
    CFG -.wires.-> A
    CFG -.wires.-> S
    CFG -.wires.-> REPO
    S --> M
    A --> M
    REPO --> M
```

**Dependency rule:** arrows only point inward. `routers` depends on
`services`, `services` depend on `interfaces` (never on a concrete
`adapters` class) and, for persisted entities, on `repositories/` (never
on a SQLAlchemy `Session` directly). `adapters` depend on `interfaces` by
implementing them, and `repositories` depend on `models/orm` by querying
them. `config` is the only place allowed to know which concrete adapter
class exists, or how a database connection is built — that's the
composition root (`backend/guardrails/registry.py` +
`backend/config/dependencies.py` + `backend/config/database.py`).

## 3. Adapter Pattern — one interface, many providers

```mermaid
classDiagram
    class LLMProvider {
        <<interface>>
        +generate(request) LLMResponse
        +stream(request) AsyncIterator~LLMChunk~
        +get_model_info() ModelInfo
        +get_provider_name() str
    }
    class OpenAIAdapter
    class GeminiAdapter
    class ClaudeAdapter
    class LlamaAdapter
    class MistralAdapter

    LLMProvider <|.. OpenAIAdapter : implements (available now)
    LLMProvider <|.. GeminiAdapter : implements (future)
    LLMProvider <|.. ClaudeAdapter : implements (future)
    LLMProvider <|.. LlamaAdapter : implements (future)
    LLMProvider <|.. MistralAdapter : implements (future)
```

The same shape repeats for `InputGuardrail` → `LlamaPromptGuardAdapter`,
`OutputGuardrail` → `LlamaGuardAdapter`, `PolicyEngine` → `OPAAdapter`,
`PIIDetector` → `GoogleSensitiveDataProtectionAdapter`, and `ValidationEngine` →
`PromptfooAdapter`. Selecting which concrete class backs each interface is
a single `if/elif` in `backend/guardrails/registry.py`, driven by the
`*_PROVIDER` environment variables in `.env`.

## 4. Composition root — how DI wiring works

```mermaid
flowchart LR
    ENV[".env / environment variables"] --> SET["Settings (pydantic-settings)"]
    SET --> REG["guardrails/registry.py\n(create_llm_provider, create_input_guardrail, ...)"]
    REG --> DEP["config/dependencies.py\n(FastAPI Depends providers)"]
    DEP --> SVC["services/*Service"]
    SVC --> RTR["routers/*_router.py"]
```

Nothing in `services/` or `routers/` imports a class from `adapters/`
directly. They receive interface-typed instances through FastAPI's
`Depends(...)`, which resolves them via `config/dependencies.py`, which in
turn asks the registry to pick a concrete adapter based on `Settings`.

`GuardrailPipeline` (in `guardrails/`) is a partial exception to "one
interface, one adapter": it composes `GuardrailService`, `PolicyService`,
`PIIService`, and `LLMService` — the `*Service` wrappers, not the raw
adapters — because audit logging for every stage lives in that service
layer; calling adapters directly from the pipeline would run guardrails
without an audit trail. `ChatService` in turn composes `GuardrailPipeline`
plus `RiskAssessmentService`, to persist an aggregate risk score per chat
turn. This is the one place a service depends on another service rather
than only on interfaces/repositories — a deliberate exception to reuse the
existing audit-logging path instead of duplicating it.

**Singleton adapters.** `config/dependencies.py`'s six adapter factories
(`get_llm_provider`, `get_input_guardrail`, `get_output_guardrail`,
`get_pii_detector`, `get_policy_engine`, `get_validation_engine`) are each
`@lru_cache`'d, no-arg builders — the same pattern
`observability/langfuse_tracer.py::get_langfuse_tracer` already used, now
applied consistently. They're pure functions of `Settings` (itself a
process-wide `@lru_cache` singleton), so building each adapter once per
process — instead of once per request — is both cheaper and, for
`OpenAIAdapter`, load-bearing: its outbound rate limiter and pooled
`httpx.AsyncClient` only work at all if the instance persists across
requests. `LLMProvider.aclose()` (concrete, not abstract, so adapters with
nothing to release are unaffected) is called once from `main.py`'s
lifespan on shutdown to close that pooled client cleanly. Test overrides
(`app.dependency_overrides[get_llm_provider] = ...`) are unaffected —
FastAPI substitutes the whole function, so the cached real implementation
underneath is simply never called.

**Shared stage-recording.** `PIIService`, `PolicyService`,
`GuardrailService`, and `LLMService` each evaluate one pipeline stage and
then need to do the same three things: record Prometheus metrics, write a
`GuardrailAuditLogRecord`, and log a structured "stage completed" (or, for
a blocking verdict, "stage blocked") line. All four inherit
`services/guardrail_stage_recorder.py::GuardrailStageRecorder` for this —
each service's own `_record_decision`/`_record` method only builds the
stage-specific `details` dict and calls the shared `_record_stage`.

## 5. Request flow

```mermaid
sequenceDiagram
    participant Client
    participant Router as chat_router
    participant Chat as ChatService
    participant Pipeline as GuardrailPipeline
    participant InGuard as GuardrailService (input)
    participant PII as PIIService
    participant Policy as PolicyService
    participant LLM as LLMService
    participant OutGuard as GuardrailService (output)
    participant Risk as RiskAssessmentService

    Client->>Router: POST /api/v1/chat
    Router->>Chat: handle_chat(request)
    Chat->>Pipeline: run(prompt, context, category)
    Pipeline->>InGuard: check_input(prompt)
    InGuard-->>Pipeline: GuardrailResult (+ audit row)
    alt verdict == block
        InGuard-->>Chat: InputGuardrailViolation
        Chat-->>Client: 400 error envelope
    else not blocked
        Pipeline->>PII: redact(prompt)
        PII-->>Pipeline: redacted text + PIIDetectionResult (+ audit row)
        Pipeline->>Policy: evaluate(redacted text, category)
        Policy-->>Pipeline: PolicyDecision (+ audit row)
        alt verdict == block
            Policy-->>Chat: PolicyDenialError
            Chat-->>Client: 403 error envelope
        else not blocked
            Pipeline->>LLM: generate(redacted text)
            LLM-->>Pipeline: LLMResponse (+ audit row)
            Pipeline->>OutGuard: check_output(reply)
            OutGuard-->>Pipeline: GuardrailResult (+ audit row)
            alt verdict == block
                OutGuard-->>Chat: OutputGuardrailViolation
                Chat-->>Client: 502 error envelope
            else not blocked
                Pipeline-->>Chat: PipelineRunResult
                Chat->>Risk: create_assessment(aggregated risk)
                Chat-->>Client: 200 + reply + risk score + trace
            end
        end
    end
```

Input Guardrail, Policy, and PII stages are each individually optional
(`*_ENABLED` settings) — a disabled stage is skipped, not treated as a
failure. The LLM stage is not optional. Only the latest message in a chat
request is threaded through guardrails/PII/policy and sent to the model;
this pipeline serves a single prompt-in/response-out call, not multi-turn
conversation history.

## 6. Container view

```mermaid
flowchart TB
    subgraph Client
        FE["React + Vite + Tailwind + shadcn/ui\n(frontend/)"]
    end

    subgraph Gateway["EAGG Gateway (FastAPI, backend/)"]
        API["/api/v1 routers"]
        SVC["services + guardrails pipeline"]
        DB[("SQLite\nconversations, messages, audit log")]
    end

    subgraph External["Pluggable external services"]
        LLM["LLM provider\n(OpenAI now; Gemini/Claude/Llama/Mistral later)"]
        PG["Prompt-injection classifier\n(Llama Prompt Guard)"]
        LG["Output safety classifier\n(Llama Guard)"]
        DLP["PII detector\n(Google Cloud DLP)"]
        OPA["Policy engine\n(Open Policy Agent)"]
    end

    subgraph Observability["Observability stack (docker-compose.yml / k8s)"]
        JAEGER["Jaeger\n(OTLP traces)"]
        PROM["Prometheus\n(scrapes GET /metrics)"]
        GRAF["Grafana\n(dashboards over Prometheus)"]
        AM["Alertmanager\n(evaluates docker/prometheus/alert_rules.yml)"]
    end

    subgraph Eval["Offline, not on the request path"]
        PF["Promptfoo\n(red-team/regression suites, promptfoo/)"]
    end

    FE -- HTTPS/JSON --> API
    API --> SVC
    SVC --> DB
    SVC -. via LLMProvider interface .-> LLM
    SVC -. via InputGuardrail interface .-> PG
    SVC -. via OutputGuardrail interface .-> LG
    SVC -. via PIIDetector interface .-> DLP
    SVC -. via PolicyEngine interface .-> OPA
    SVC -- OTLP spans --> JAEGER
    SVC -- /metrics scrape --> PROM
    PROM --> GRAF
    PROM -- fires alerts --> AM
    PF -. red-teams over HTTP, like any other client .-> API
```

## 7. Why SQLite (for now)

SQLite is sufficient for the persistence needs of this phase (conversation
history, audit log, request log, policy packs, risk assessments) and
requires no separate service in `docker-compose.yml`.
`backend/config/settings.py::database_url` is the only place a future swap
to Postgres/MySQL touches — `backend/models/orm.py` uses SQLAlchemy's ORM
layer, which is not SQLite-specific.

Schema is versioned with Alembic (`backend/alembic/`), driven by the same
`database_url`. `backend/main.py`'s lifespan also calls
`Base.metadata.create_all` on startup as a dev/test convenience — so the
app boots with zero manual steps — but `alembic upgrade head` is the
source of truth for schema evolution in any real deployment.

SQLite's single-writer nature is why `k8s/13-backend-deployment.yaml`
pins the backend to `replicas: 1` (backed by a PVC in
`k8s/12-backend-pvc.yaml`) — multiple pods writing to the same SQLite
file is not a supported configuration. Horizontal scaling requires
migrating `database_url` to a real RDBMS first; see
[`docs/deployment-guide.md`](deployment-guide.md).

## 8. Persistence — repository pattern

Every persisted entity (`AuditLog`, `RequestLog`, `PolicyPack`,
`RiskAssessment`, plus the existing `ConversationRecord` / `MessageRecord`
/ `GuardrailAuditLogRecord`) follows the same shape:

```mermaid
flowchart LR
    RTR["*_router.py"] --> SVC["*Service (services/)"]
    SVC --> REPO["*Repository (repositories/)\nextends BaseRepository"]
    REPO --> ORM["ORM class (models/orm.py)"]
    CFG["config/database.py\nget_db() -> Session"] -.injected via Depends.-> REPO
```

`BaseRepository` (`backend/repositories/base.py`) implements `get` / `list`
/ `create` / `update` / `delete` once; each concrete repository only pins
`model = <ORMClass>`. Services own JSON (de)serialization for `*_json`
columns and translate a missing row into `ResourceNotFoundError` — the
ORM classes themselves stay schema-only, per the existing convention in
`models/orm.py`. Routers never import SQLAlchemy or a repository directly.

`RequestLog` rows are the one exception written outside this call chain:
`LoggingMiddleware` persists one per request directly through
`RequestLogService`, since there is no natural client-facing "create a
request log" action — see `middleware/logging_middleware.py`.

## 9. Folder-by-folder reference

See the "Folder Guide" section of the root [`README.md`](../README.md) for
a full explanation of every directory's responsibility.

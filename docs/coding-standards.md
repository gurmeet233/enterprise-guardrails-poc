# Coding Standards

## Backend (Python)

**Layering — the dependency rule is not optional.**
- `routers/` may import from `services/` and `schemas/`. Never from `adapters/` or `repositories/`.
- `services/` may import from `interfaces/`, `models/`, and `repositories/` (for persisted entities). Never from `adapters/`, and never a SQLAlchemy `Session` directly.
- `adapters/` implement `interfaces/` and may import from `models/`. Never from `services/` or `routers/`.
- `repositories/` implement CRUD for one ORM class each (`backend/repositories/base.py::BaseRepository`) and may import from `models/orm.py`. Never from `services/` or `routers/`. No query/business logic beyond `get`/`list`/`create`/`update`/`delete` belongs here — that's the service's job.
- `config/` is the only layer allowed to import concrete `adapters/` classes, or to build a SQLAlchemy engine/session (it is the composition root).
- If you find yourself importing an adapter outside `config/guardrails/registry.py` or `config/dependencies.py`, stop — that adapter should be reached through its interface instead. Same rule for a repository outside `config/dependencies.py` — reach it through its service.

**Typing**
- Every function signature is fully typed (parameters and return type). `mypy` runs with `disallow_untyped_defs = true`.
- Prefer built-in generics (`list[str]`, `dict[str, int]`, `X | None`) over `typing.List`/`Optional` (Python 3.11+ target).
- Domain DTOs and API schemas are Pydantic models — never plain dicts crossing a layer boundary.

**Interfaces and adapters**
- An interface (`backend/interfaces/*.py`) declares abstract methods only — no default implementation, no state.
- An adapter constructor takes only the configuration it needs (API keys, URLs) — never the global `Settings` object, so it stays testable without monkeypatching env vars.
- A new provider = one new adapter class + one new branch in `backend/guardrails/registry.py`. No other file should need to change.

**Errors**
- Raise a subclass of `backend.utils.exceptions.EAGGError`, never a bare `Exception` or `HTTPException`, from services/adapters. The global handler in `backend/middleware/error_handler.py` is the only place HTTP status codes get decided.

**Naming**
- Files: `snake_case.py`. Classes: `PascalCase`. Adapter classes are named `<Provider><Interface>Adapter` (e.g. `OpenAIAdapter` implements `LLMProvider`, `OPAAdapter` implements `PolicyEngine`).
- Interface methods use verbs that describe the domain action (`check`, `evaluate`, `detect`, `generate`), not implementation details (`call_api`, `send_request`).

**Testing**
- Unit tests mock at the interface boundary (fake an `LLMProvider`, not `httpx`).
- One integration test per router at minimum, hitting the real FastAPI app via `TestClient`.
- A new adapter ships with a test asserting every interface method currently raises `NotImplementedError` until its real implementation lands (see `tests/backend/unit/test_adapters_raise_not_implemented.py`), then that test is replaced by real behavioral tests in the same PR that implements it.
- A new repository/service pair for a persisted entity ships with a unit test against an isolated in-memory SQLite session (see `tests/backend/unit/test_repositories.py`) and an integration test through its router using `with TestClient(app) as client:` (see `tests/backend/integration/test_crud_routers.py`) — the `with` form is required so the lifespan's `create_all` runs first.

**Formatting/linting**
- `ruff` for linting, `ruff format` (or `black`, pick one) for formatting. Line length 110.
- No unused imports, no wildcard imports.

## Frontend (TypeScript/React)

- Components are function components with typed props; no `any`.
- `src/components/ui/` holds shadcn/ui components exactly as generated (via `npx shadcn add`) — don't hand-edit their internals; wrap or compose instead.
- `src/api/client.ts` is the only module allowed to call `fetch` directly. Feature code calls typed functions from `src/api/`, never raw `fetch`.
- Path alias `@/*` maps to `src/*` — use it instead of relative `../../..` chains.
- Shared types that mirror a backend schema live in `src/types/`, and — once duplicated on both sides — should move to `shared/types/`.

## Cross-cutting

- Never commit `.env`. `.env.example` must be updated in the same PR that introduces a new environment variable.
- A PR that adds a new adapter must also update `.env.example` with its config keys and `docs/architecture.md` if it changes a diagram.
- Commit messages: imperative mood, explain *why* over *what* (the diff already shows what).

# ADR 0002: Repository pattern + Alembic for the persistence foundation

**Status:** Accepted
**Date:** 2026-07-20

## Context

Phase 0 shipped `backend/models/orm.py` table definitions with no engine,
session, or migration tooling behind them — persistence was declared but
not wired up. This phase needed to add that wiring, plus four new
persisted entities (`AuditLog`, `RequestLog`, `PolicyPack`,
`RiskAssessment`) with working CRUD, while explicitly not implementing any
AI/guardrail logic yet (that stays gated behind the adapter interfaces per
ADR 0001).

Two questions needed a decision:

1. Should the new CRUD endpoints be fully mocked (no DB), or real reads/
   writes against SQLite?
2. What layer owns SQLAlchemy queries — services directly, or a new layer?

## Decision

- **CRUD is real, not mocked.** Persistence logic (create/read/update/
  delete a row) is not "AI or guardrail logic" — it's exactly the
  foundation this phase asked for. The existing `chat`/`guardrails`/
  `policies/evaluate` endpoints keep raising `NotImplementedError` (501)
  unchanged, since *those* genuinely depend on unimplemented adapters.
- **A new `repositories/` layer owns all SQLAlchemy queries.** One class
  per persisted entity, all extending `backend/repositories/base.py::BaseRepository`
  (generic `get`/`list`/`create`/`update`/`delete`). Services depend on a
  repository, never on a `Session` directly — mirroring how services
  already depend on `interfaces/`, never on `adapters/` directly.
- **Schema is owned by Alembic**, with `sqlalchemy.url` sourced from
  `Settings.database_url` at migration time (`backend/alembic/env.py`),
  so there is exactly one source of truth for the connection string.
  `Base.metadata.create_all` also runs in `main.py`'s lifespan as a
  dev/test convenience (idempotent, so it never conflicts with Alembic).
- **Not every entity gets the same verbs.** `AuditLog` and
  `RiskAssessment` are append-only (list/get/create — no update/delete,
  matching audit-trail semantics). `RequestLog` is read-only from the API
  (list/get only) because it's written internally by `LoggingMiddleware`,
  not submitted by a client. `PolicyPack` gets full CRUD since it's a
  genuine admin-managed resource.

## Consequences

- **Positive:** adding a sixth persisted entity later is additive — one
  ORM class, one repository, one service, one router, one migration —
  with zero changes to `config/database.py` or `repositories/base.py`.
- **Positive:** services stay unit-testable against a fake repository,
  without touching SQLite; repositories are separately testable against
  an in-memory SQLite session (see `tests/backend/unit/test_repositories.py`).
- **Negative:** two ways to get schema into a fresh database
  (`alembic upgrade head` vs. the `create_all` fallback) is one more thing
  to keep in sync mentally — mitigated by `create_all` being a strict
  superset no-op once Alembic has run, and by calling this out in
  `docs/architecture.md` §7.

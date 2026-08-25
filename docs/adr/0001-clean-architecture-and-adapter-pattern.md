# ADR 0001: Clean Architecture + Adapter Pattern for every replaceable service

**Status:** Accepted
**Date:** 2026-07-20

## Context

EAGG must support swapping its LLM vendor and every guardrail-related
service (input guardrail, output guardrail, policy engine, PII detector,
validation engine) without rewriting business logic. Enterprise adopters
will standardize on different vendors for each of these (e.g. Azure OpenAI
instead of OpenAI, a homegrown policy engine instead of OPA).

## Decision

- Structure the backend in four layers (presentation, application, domain,
  infrastructure) with a strict inward dependency rule (see
  `docs/architecture.md` §2).
- Declare each replaceable capability as an abstract interface
  (`backend/interfaces/*.py`) with methods only, no implementation.
- Implement each interface with one adapter class per vendor
  (`backend/adapters/**/*.py`).
- Select which adapter is active per-interface via environment variables,
  resolved once at `backend/guardrails/registry.py` (the composition
  root), and injected everywhere else via FastAPI `Depends`.

## Consequences

- **Positive:** adding a new LLM vendor or swapping a guardrail provider is
  additive (new file + one registry branch), with zero changes to
  `services/`, `routers/`, or business logic once it exists.
- **Positive:** every service is independently unit-testable via a fake
  implementing the relevant interface.
- **Negative:** more files/indirection than a single-file script; not
  worth it for a throwaway prototype, but justified given the explicit
  multi-vendor requirement.
- **Negative:** the composition root (`registry.py` + `dependencies.py`)
  must be kept in sync as new providers are added — there is no
  auto-discovery mechanism by design, to keep provider selection
  explicit and auditable.

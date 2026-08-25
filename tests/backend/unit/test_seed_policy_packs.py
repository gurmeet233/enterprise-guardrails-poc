"""
Unit tests for `activate_default_policy_packs`: this is the function
`backend.main`'s lifespan calls on every startup so OPA's in-memory
policies survive an OPA restart without anyone having to remember to
re-run `scripts/seed-policy-packs.ps1` — see the module docstring for why
that matters (OPA forgets loaded policies whenever *it* restarts,
independent of this backend and independent of `PolicyPack.is_active` in
the database).

Uses a real in-memory SQLite session (via monkeypatching the module's
`get_engine`/`get_session_factory`), per this codebase's "mock at the
transport/SDK boundary, not business logic" convention — the database
itself isn't a boundary worth faking here.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import backend.scripts.seed_policy_packs as seed_module
from backend.interfaces.policy_engine import PolicyEngine
from backend.models.policy import PolicyDecision, PolicyEvaluationRequest
from backend.repositories.policy_pack_repository import PolicyPackRepository
from backend.utils.exceptions import PolicyEngineProviderError

ALL_CATEGORIES = {"healthcare", "hr", "financial", "enterprise"}


class _StubPolicyEngine(PolicyEngine):
    def __init__(self, *, fail_categories: frozenset[str] = frozenset()) -> None:
        self.fail_categories = fail_categories
        self.loaded: list[tuple[str, str]] = []

    async def evaluate(self, request: PolicyEvaluationRequest) -> PolicyDecision:
        raise NotImplementedError

    async def load_policies(self, category: str, rego_source: str) -> None:
        if category in self.fail_categories:
            raise PolicyEngineProviderError("OPA unreachable")
        self.loaded.append((category, rego_source))

    def get_engine_name(self) -> str:
        return "opa"


def _use_in_memory_db(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = create_engine("sqlite:///:memory:")
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(seed_module, "get_engine", lambda: engine)
    monkeypatch.setattr(seed_module, "get_session_factory", lambda: factory)


@pytest.mark.asyncio
async def test_activate_default_policy_packs_seeds_and_activates_all_four(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_in_memory_db(monkeypatch)
    engine = _StubPolicyEngine()

    await seed_module.activate_default_policy_packs(engine)

    assert {category for category, _rego in engine.loaded} == ALL_CATEGORIES
    for _category, rego_source in engine.loaded:
        assert rego_source  # the real docker/opa/policies/*.rego content, not empty


@pytest.mark.asyncio
async def test_activate_default_policy_packs_marks_every_pack_active(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_in_memory_db(monkeypatch)
    engine = _StubPolicyEngine()

    await seed_module.activate_default_policy_packs(engine)

    session = seed_module.get_session_factory()()
    try:
        repository = PolicyPackRepository(session)
        rows = repository.list(limit=100)
        assert {row.category for row in rows} == ALL_CATEGORIES
        assert all(row.is_active for row in rows)
    finally:
        session.close()


@pytest.mark.asyncio
async def test_activate_default_policy_packs_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_in_memory_db(monkeypatch)
    engine = _StubPolicyEngine()

    await seed_module.activate_default_policy_packs(engine)
    await seed_module.activate_default_policy_packs(engine)

    session = seed_module.get_session_factory()()
    try:
        repository = PolicyPackRepository(session)
        rows = repository.list(limit=100)
        assert len(rows) == 4  # no duplicate rows from the second run
    finally:
        session.close()
    # OPA has no memory of what it was told last run — every run must
    # re-push every category regardless of what happened before.
    assert len(engine.loaded) == 8


@pytest.mark.asyncio
async def test_activate_default_policy_packs_skips_none_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_in_memory_db(monkeypatch)

    # Must not raise, and must not even touch the database, when the
    # policy engine isn't configured at all.
    await seed_module.activate_default_policy_packs(None)


@pytest.mark.asyncio
async def test_activate_default_policy_packs_one_category_failure_does_not_block_others(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_in_memory_db(monkeypatch)
    engine = _StubPolicyEngine(fail_categories=frozenset({"hr"}))

    await seed_module.activate_default_policy_packs(engine)

    loaded_categories = {category for category, _rego in engine.loaded}
    assert loaded_categories == ALL_CATEGORIES - {"hr"}

    session = seed_module.get_session_factory()()
    try:
        repository = PolicyPackRepository(session)
        rows = {row.category: row for row in repository.list(limit=100)}
        assert rows["hr"].is_active is False
        assert rows["healthcare"].is_active is True
        assert rows["financial"].is_active is True
        assert rows["enterprise"].is_active is True
    finally:
        session.close()

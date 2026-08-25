"""
Unit tests for `PolicyPackService.activate_pack`: verifies it pushes the
pack's `rego_source` to the configured `PolicyEngine`, marks the target
pack active, and deactivates any sibling pack in the same `category` —
using an in-memory SQLite repository per the repository/service testing
convention (see `test_guardrail_service.py`).
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from backend.interfaces.policy_engine import PolicyEngine
from backend.models.orm import Base
from backend.models.policy import PolicyDecision, PolicyEvaluationRequest
from backend.repositories.policy_pack_repository import PolicyPackRepository
from backend.schemas.policy_pack import PolicyPackCreate
from backend.services.policy_pack_service import PolicyPackService
from backend.utils.exceptions import AdapterNotConfiguredError, PolicyEngineProviderError


class _StubPolicyEngine(PolicyEngine):
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.loaded: list[tuple[str, str]] = []

    async def evaluate(self, request: PolicyEvaluationRequest) -> PolicyDecision:
        raise NotImplementedError

    async def load_policies(self, category: str, rego_source: str) -> None:
        if self.fail:
            raise PolicyEngineProviderError("OPA unreachable")
        self.loaded.append((category, rego_source))

    def get_engine_name(self) -> str:
        return "opa"


def _make_repository() -> PolicyPackRepository:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return PolicyPackRepository(Session(bind=engine))


@pytest.mark.asyncio
async def test_activate_pack_pushes_rego_and_marks_active() -> None:
    repository = _make_repository()
    engine = _StubPolicyEngine()
    service = PolicyPackService(repository, policy_engine=engine)
    pack = service.create_pack(
        PolicyPackCreate(name="hc", version="1.0.0", category="healthcare", rego_source="package eagg.policy.healthcare")
    )

    activated = await service.activate_pack(pack.id)

    assert activated.is_active is True
    assert engine.loaded == [("healthcare", "package eagg.policy.healthcare")]


@pytest.mark.asyncio
async def test_activate_pack_deactivates_sibling_in_same_category() -> None:
    repository = _make_repository()
    engine = _StubPolicyEngine()
    service = PolicyPackService(repository, policy_engine=engine)
    old_pack = service.create_pack(
        PolicyPackCreate(name="hc-v1", version="1.0.0", category="healthcare", is_active=True)
    )
    new_pack = service.create_pack(
        PolicyPackCreate(name="hc-v2", version="2.0.0", category="healthcare", is_active=False)
    )

    await service.activate_pack(new_pack.id)

    assert service.get_pack(new_pack.id).is_active is True
    assert service.get_pack(old_pack.id).is_active is False


@pytest.mark.asyncio
async def test_activate_pack_does_not_affect_other_categories() -> None:
    repository = _make_repository()
    engine = _StubPolicyEngine()
    service = PolicyPackService(repository, policy_engine=engine)
    hr_pack = service.create_pack(PolicyPackCreate(name="hr", version="1.0.0", category="hr", is_active=True))
    hc_pack = service.create_pack(PolicyPackCreate(name="hc", version="1.0.0", category="healthcare"))

    await service.activate_pack(hc_pack.id)

    assert service.get_pack(hr_pack.id).is_active is True


@pytest.mark.asyncio
async def test_activate_pack_without_configured_engine_raises() -> None:
    repository = _make_repository()
    service = PolicyPackService(repository, policy_engine=None)
    pack = service.create_pack(PolicyPackCreate(name="hc", version="1.0.0", category="healthcare"))

    with pytest.raises(AdapterNotConfiguredError):
        await service.activate_pack(pack.id)


@pytest.mark.asyncio
async def test_activate_pack_propagates_engine_failure_without_activating() -> None:
    repository = _make_repository()
    engine = _StubPolicyEngine(fail=True)
    service = PolicyPackService(repository, policy_engine=engine)
    pack = service.create_pack(
        PolicyPackCreate(name="hc", version="1.0.0", category="healthcare", is_active=False)
    )

    with pytest.raises(PolicyEngineProviderError):
        await service.activate_pack(pack.id)

    assert service.get_pack(pack.id).is_active is False

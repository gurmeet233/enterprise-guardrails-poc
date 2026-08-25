"""`PolicyPackService` — CRUD orchestration for versioned policy bundles.

Persistence/versioning of each pack's rule bundle, plus activation:
`activate_pack` pushes a pack's `rego_source` into the configured
`PolicyEngine` (e.g. OPA) and deactivates any other pack in the same
`category`, so exactly one pack per category is ever live at once.
"""

import json
import uuid
from datetime import UTC, datetime

from backend.interfaces.policy_engine import PolicyEngine
from backend.models.orm import PolicyPack
from backend.repositories.policy_pack_repository import PolicyPackRepository
from backend.schemas.policy_pack import PolicyPackCreate, PolicyPackRead, PolicyPackUpdate
from backend.utils.exceptions import AdapterNotConfiguredError, ResourceNotFoundError


class PolicyPackService:
    def __init__(self, repository: PolicyPackRepository, policy_engine: PolicyEngine | None = None) -> None:
        self._repository = repository
        self._policy_engine = policy_engine

    def list_packs(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        category: str | None = None,
        is_active: bool | None = None,
    ) -> list[PolicyPackRead]:
        rows = self._repository.list(limit=limit, offset=offset, category=category, is_active=is_active)
        return [self._to_schema(row) for row in rows]

    def get_pack(self, pack_id: str) -> PolicyPackRead:
        return self._to_schema(self._get_or_raise(pack_id))

    def create_pack(self, payload: PolicyPackCreate) -> PolicyPackRead:
        now = datetime.now(UTC)
        row = PolicyPack(
            id=str(uuid.uuid4()),
            name=payload.name,
            version=payload.version,
            description=payload.description,
            category=payload.category,
            is_active=payload.is_active,
            rules_json=json.dumps(payload.rules),
            rego_source=payload.rego_source,
            created_at=now,
            updated_at=now,
        )
        return self._to_schema(self._repository.create(row))

    def update_pack(self, pack_id: str, payload: PolicyPackUpdate) -> PolicyPackRead:
        row = self._get_or_raise(pack_id)
        updates = payload.model_dump(exclude_unset=True)
        if "rules" in updates:
            row.rules_json = json.dumps(updates.pop("rules"))
        for field, value in updates.items():
            setattr(row, field, value)
        row.updated_at = datetime.now(UTC)
        return self._to_schema(self._repository.update(row))

    def delete_pack(self, pack_id: str) -> None:
        self._repository.delete(self._get_or_raise(pack_id))

    async def activate_pack(self, pack_id: str) -> PolicyPackRead:
        if self._policy_engine is None:
            raise AdapterNotConfiguredError("No PolicyEngine adapter is configured")

        pack = self._get_or_raise(pack_id)
        await self._policy_engine.load_policies(category=pack.category, rego_source=pack.rego_source)

        now = datetime.now(UTC)
        self._repository.deactivate_siblings(category=pack.category, exclude_id=pack.id, updated_at=now)

        pack.is_active = True
        pack.updated_at = now
        return self._to_schema(self._repository.update(pack))

    def _get_or_raise(self, pack_id: str) -> PolicyPack:
        row = self._repository.get(pack_id)
        if row is None:
            raise ResourceNotFoundError(f"PolicyPack '{pack_id}' not found")
        return row

    @staticmethod
    def _to_schema(row: PolicyPack) -> PolicyPackRead:
        return PolicyPackRead(
            id=row.id,
            name=row.name,
            version=row.version,
            description=row.description,
            category=row.category,
            is_active=row.is_active,
            rules=json.loads(row.rules_json),
            rego_source=row.rego_source,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

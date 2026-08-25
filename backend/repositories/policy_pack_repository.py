"""Repository for `PolicyPack` rows."""

from datetime import datetime

from sqlalchemy import update

from backend.models.orm import PolicyPack
from backend.repositories.base import BaseRepository


class PolicyPackRepository(BaseRepository[PolicyPack]):
    model = PolicyPack

    def deactivate_siblings(self, *, category: str, exclude_id: str, updated_at: datetime) -> None:
        """Deactivate every other active pack in `category` in one statement.

        Used by activation (exactly one pack per category may be active) —
        a single bulk `UPDATE` instead of loading every sibling row and
        committing once per row, and with no row-count cap to silently
        truncate at.
        """
        stmt = (
            update(PolicyPack)
            .where(
                PolicyPack.category == category,
                PolicyPack.id != exclude_id,
                PolicyPack.is_active.is_(True),
            )
            .values(is_active=False, updated_at=updated_at)
        )
        self._db.execute(stmt)
        self._db.commit()

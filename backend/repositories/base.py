"""
Generic repository base — the CRUD primitives shared by every entity
repository below. Repositories are the only layer allowed to issue
SQLAlchemy queries; services orchestrate on top of them and never see a
`Session` directly, which keeps services testable with an in-memory fake
repository instead of a real database.
"""

from typing import Generic, TypeVar

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.models.orm import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    model: type[ModelT]

    def __init__(self, db: Session) -> None:
        self._db = db

    def get(self, entity_id: str) -> ModelT | None:
        return self._db.get(self.model, entity_id)

    def list(self, *, limit: int = 100, offset: int = 0, **filters: object) -> list[ModelT]:
        """List rows, newest first. Any keyword in `filters` with a non-`None`
        value is applied as an equality `WHERE` clause on the matching
        column — callers pass only the fields their endpoint exposes as a
        query param (see each router's `list_*` handler)."""
        stmt = select(self.model)
        for field, value in filters.items():
            if value is not None:
                stmt = stmt.where(getattr(self.model, field) == value)
        # Every concrete model used with this base has a `created_at` column
        # (see backend/models/orm.py) but `ModelT` is only bound to `Base`,
        # which doesn't declare one generically — mypy can't see that.
        stmt = stmt.order_by(self.model.created_at.desc())  # type: ignore[attr-defined]
        stmt = stmt.offset(offset).limit(limit)
        return list(self._db.scalars(stmt))

    def create(self, entity: ModelT) -> ModelT:
        self._db.add(entity)
        self._db.commit()
        self._db.refresh(entity)
        return entity

    def update(self, entity: ModelT) -> ModelT:
        self._db.commit()
        self._db.refresh(entity)
        return entity

    def delete(self, entity: ModelT) -> None:
        self._db.delete(entity)
        self._db.commit()

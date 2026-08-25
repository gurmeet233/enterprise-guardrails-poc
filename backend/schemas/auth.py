"""Placeholder schema for the authenticated caller.

Not enforced anywhere yet — see `backend.config.security.get_current_user`
and `docs/roadmap.md` Phase 8. Exists now so routers that will eventually
require auth can declare their dependency shape without churn later.
"""

from pydantic import BaseModel


class AuthenticatedUser(BaseModel):
    id: str
    roles: list[str] = []

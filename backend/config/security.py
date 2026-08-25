"""
Authentication placeholder.

No real verification happens yet — every caller resolves to the same
anonymous `AuthenticatedUser`. This exists so routers can already declare
`Depends(get_current_user)` in their signature; wiring in a real scheme
(API key or OIDC) later only means changing this one function's body plus
populating `backend.utils.context.user_id_var` here instead of in
`RequestContextMiddleware`. See `docs/roadmap.md` Phase 8.
"""

from backend.schemas.auth import AuthenticatedUser

_ANONYMOUS_USER = AuthenticatedUser(id="anonymous", roles=[])


def get_current_user() -> AuthenticatedUser:
    return _ANONYMOUS_USER

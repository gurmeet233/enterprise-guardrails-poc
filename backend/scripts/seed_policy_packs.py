"""
Loads the starter Rego bundle under `docker/opa/policies/` into the
database as `PolicyPack` rows, so `GET /api/v1/policy-packs` has something
to list and `POST /api/v1/policy-packs/{id}/activate` has something to
push to OPA, without anyone hand-crafting the CRUD payloads first.

`seed_default_policy_packs()` is idempotent (skips any category that
already has a pack) and never touches OPA — it only guarantees the DB rows
exist.

`activate_default_policy_packs()` additionally pushes every default
category's pack into OPA and marks it active. `backend.main`'s lifespan
calls this on every startup: OPA holds loaded policies only in its own
process memory and forgets them whenever *it* restarts, independently of
this backend and independently of whatever `PolicyPack.is_active` says in
the database — so "seed once, activate once" is not enough to guarantee
all 4 packs are actually loaded into whichever OPA instance answers the
next request. Re-running activation on every backend startup is the fix:
best-effort per category (a category whose OPA push fails is logged and
skipped, not fatal to startup — the pipeline already degrades to the
built-in mock rules for a category with no policy loaded).

Run standalone from the repo root: `python -m backend.scripts.seed_policy_packs`
(seeds only — use `scripts/seed-policy-packs.ps1` to also activate against
a already-running OPA from outside the app process).
"""

from pathlib import Path

from backend.config.database import Base, get_engine, get_session_factory
from backend.config.logging_config import get_logger
from backend.interfaces.policy_engine import PolicyEngine
from backend.repositories.policy_pack_repository import PolicyPackRepository
from backend.schemas.policy_pack import PolicyPackCreate
from backend.services.policy_pack_service import PolicyPackService

logger = get_logger(__name__)

REPO_ROOT = Path(__file__).resolve().parents[2]
POLICIES_DIR = REPO_ROOT / "docker" / "opa" / "policies"

_DEFAULT_PACKS = [
    ("healthcare", "Healthcare Compliance Pack", "healthcare.rego"),
    ("hr", "HR Compliance Pack", "hr.rego"),
    ("financial", "Financial Compliance Pack", "financial.rego"),
    ("enterprise", "Enterprise Baseline Pack", "enterprise.rego"),
]


def seed_default_policy_packs() -> None:
    Base.metadata.create_all(bind=get_engine())
    session = get_session_factory()()
    try:
        repository = PolicyPackRepository(session)
        service = PolicyPackService(repository)
        existing_categories = {row.category for row in repository.list(limit=1000)}

        for category, name, filename in _DEFAULT_PACKS:
            if category in existing_categories:
                print(f"skip  {category}: a PolicyPack already exists for this category")
                continue

            rego_source = (POLICIES_DIR / filename).read_text(encoding="utf-8")
            pack = service.create_pack(
                PolicyPackCreate(
                    name=name,
                    version="1.0.0",
                    category=category,
                    description=f"Starter {category} policy pack seeded from docker/opa/policies/{filename}",
                    is_active=False,
                    rego_source=rego_source,
                )
            )
            print(f"created {category}: PolicyPack {pack.id} ({pack.name})")

        print("\nDone. Activate a pack once OPA is reachable, e.g.:")
        print("  POST /api/v1/policy-packs/{id}/activate")
    finally:
        session.close()


async def activate_default_policy_packs(policy_engine: PolicyEngine | None) -> None:
    """Seed (if needed) then push every default-category pack into OPA and
    mark it active. Safe to call on every startup — idempotent, and a
    per-category OPA failure (e.g. OPA not up yet) is logged and skipped
    rather than raised, since this runs during app startup and must never
    prevent the backend itself from coming up.
    """
    if policy_engine is None:
        return

    try:
        seed_default_policy_packs()
    except OSError:
        # e.g. `docker/opa/policies/*.rego` missing from this deployment's
        # filesystem (a packaging gap, not a reason to fail app startup —
        # this is a nice-to-have data-population step, not a hard
        # dependency; already-seeded/activated categories are unaffected).
        logger.warning("policy_pack_seed_failed", exc_info=True)
        return

    session = get_session_factory()()
    try:
        repository = PolicyPackRepository(session)
        packs = {row.category: row for row in repository.list(limit=1000) if row.category}
        for category, _name, _filename in _DEFAULT_PACKS:
            pack = packs.get(category)
            if pack is None:
                continue
            try:
                await policy_engine.load_policies(category=pack.category, rego_source=pack.rego_source)
            except Exception:
                logger.warning(
                    "policy_pack_activation_failed", extra={"category": category}, exc_info=True
                )
                continue
            pack.is_active = True
            repository.update(pack)
            logger.info("policy_pack_activated", extra={"category": category, "pack_id": pack.id})
    finally:
        session.close()


if __name__ == "__main__":
    seed_default_policy_packs()

"""Policy pack management endpoints — full CRUD over versioned policy bundles.

Distinct from `POST /policies/evaluate` (`policy_router.py`), which asks
"is this action allowed right now?" against whatever pack is active. This
router manages the packs themselves.
"""

from fastapi import APIRouter, Depends, Query, status

from backend.config.dependencies import get_policy_pack_service
from backend.schemas.common import NOT_FOUND_RESPONSE
from backend.schemas.policy_pack import PolicyPackCreate, PolicyPackRead, PolicyPackUpdate
from backend.services.policy_pack_service import PolicyPackService

router = APIRouter(prefix="/policy-packs", tags=["policy-packs"])


@router.get("", response_model=list[PolicyPackRead])
async def list_policy_packs(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    category: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    service: PolicyPackService = Depends(get_policy_pack_service),
) -> list[PolicyPackRead]:
    return service.list_packs(limit=limit, offset=offset, category=category, is_active=is_active)


@router.get("/{pack_id}", response_model=PolicyPackRead, responses=NOT_FOUND_RESPONSE)
async def get_policy_pack(
    pack_id: str,
    service: PolicyPackService = Depends(get_policy_pack_service),
) -> PolicyPackRead:
    return service.get_pack(pack_id)


@router.post("", response_model=PolicyPackRead, status_code=status.HTTP_201_CREATED)
async def create_policy_pack(
    payload: PolicyPackCreate,
    service: PolicyPackService = Depends(get_policy_pack_service),
) -> PolicyPackRead:
    return service.create_pack(payload)


@router.patch("/{pack_id}", response_model=PolicyPackRead, responses=NOT_FOUND_RESPONSE)
async def update_policy_pack(
    pack_id: str,
    payload: PolicyPackUpdate,
    service: PolicyPackService = Depends(get_policy_pack_service),
) -> PolicyPackRead:
    return service.update_pack(pack_id, payload)


@router.delete("/{pack_id}", status_code=status.HTTP_204_NO_CONTENT, responses=NOT_FOUND_RESPONSE)
async def delete_policy_pack(
    pack_id: str,
    service: PolicyPackService = Depends(get_policy_pack_service),
) -> None:
    service.delete_pack(pack_id)


@router.post("/{pack_id}/activate", response_model=PolicyPackRead, responses=NOT_FOUND_RESPONSE)
async def activate_policy_pack(
    pack_id: str,
    service: PolicyPackService = Depends(get_policy_pack_service),
) -> PolicyPackRead:
    return await service.activate_pack(pack_id)

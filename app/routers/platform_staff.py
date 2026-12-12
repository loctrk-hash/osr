"""Platform staff listing API (Phase 3)."""
from __future__ import annotations

import aiomysql
from fastapi import APIRouter, Depends, Query

from app.deps import get_current_platform_user, get_mysql_pool
from app.services import platform_service

router = APIRouter(prefix="/api/platform/staff", tags=["platform-staff"])


@router.get("")
async def list_staff(
    shopId: str | None = Query(None, max_length=32),
    roleId: str | None = Query(None, max_length=32),
    keyword: str | None = Query(None, max_length=64),
    activeOnly: bool = Query(True),
    guestOnly: bool = Query(False),
    includeGuests: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    staff = await platform_service.list_shop_staff(
        pool,
        shop_id=shopId,
        role_id=roleId,
        keyword=keyword,
        active_only=activeOnly,
        guest_only=guestOnly,
        include_guests=includeGuests,
        limit=limit,
        offset=offset,
    )
    return {"staff": staff}

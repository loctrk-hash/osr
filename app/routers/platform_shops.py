"""Platform shop & manager management API (Phase 3).

All endpoints require a logged-in platform manager (see
``get_current_platform_user``).
"""
from __future__ import annotations

import aiomysql
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.config import Settings
from app.deps import get_app_settings, get_current_platform_user, get_mysql_pool
from app.services import audit_service, platform_service

router = APIRouter(prefix="/api/platform/shops", tags=["platform-shops"])

_STATUS_BY_CODE = {
    "shop_not_found": 404,
    "role_not_found": 404,
    "manager_not_found": 404,
    "user_create_failed": 500,
    "shop_id_generation_failed": 500,
    "invalid_params": 400,
}


def _http_error(exc: platform_service.PlatformServiceError) -> HTTPException:
    return HTTPException(
        status_code=_STATUS_BY_CODE.get(exc.code, 400),
        detail=exc.code,
    )


class CreateShopRequest(BaseModel):
    contact1: str = Field(min_length=1, max_length=128)
    shopName: str | None = Field(default=None, max_length=128)
    bossName: str | None = Field(default=None, max_length=128)
    bossTel: str | None = Field(default=None, max_length=32)
    contact2: str | None = Field(default=None, max_length=128)


class AssignManagerRequest(BaseModel):
    lineId: str = Field(min_length=1, max_length=64)
    roleId: str = Field(default="manager", min_length=1, max_length=32)


class ChangeManagerRequest(BaseModel):
    lineId: str = Field(min_length=1, max_length=64)
    roleId: str = Field(default="manager", min_length=1, max_length=32)


@router.post("", status_code=201)
async def create_shop(
    body: CreateShopRequest,
    request: Request,
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    ip, ua = audit_service._build_client_info(request)
    request_id = request.headers.get("x-request-id")

    try:
        return await platform_service.create_shop(
            pool,
            body.contact1,
            shop_name=body.shopName,
            boss_name=body.bossName,
            boss_tel=body.bossTel,
            contact2=body.contact2,
            actor_user_id=current_user["userId"],
            actor_user_name=current_user["userName"],
            actor_user_level=current_user["userLevel"],
            actor_ip=ip,
            actor_user_agent=ua,
            request_id=request.headers.get("x-request-id"),
        )
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc


@router.get("")
async def list_shops(
    includeDeleted: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    shops = await platform_service.list_shops(
        pool, include_deleted=includeDeleted, limit=limit, offset=offset
    )
    return {"shops": shops}


@router.get("/{shop_id}")
async def get_shop(
    shop_id: str,
    _: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    shop = await platform_service.get_shop(pool, shop_id)
    if not shop:
        raise HTTPException(status_code=404, detail="shop_not_found")
    return shop


@router.delete("/{shop_id}")
async def delete_shop(
    shop_id: str,
    _: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    try:
        return await platform_service.soft_delete_shop(pool, shop_id)
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc


@router.post("/{shop_id}/manager")
async def assign_manager(
    shop_id: str,
    body: AssignManagerRequest,
    request: Request,
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    ip, ua = audit_service._build_client_info(request)
    request_id = request.headers.get("x-request-id")

    try:
        return await platform_service.assign_shop_manager(
            pool,
            shop_id,
            body.lineId,
            body.roleId,
            actor_user_id=current_user["userId"],
            actor_user_name=current_user["userName"],
            actor_user_level=current_user["userLevel"],
            actor_ip=ip,
            actor_user_agent=ua,
            request_id=request.headers.get("x-request-id"),
        )
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc


@router.put("/{shop_id}/manager")
async def change_manager(
    shop_id: str,
    body: ChangeManagerRequest,
    request: Request,
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    ip, ua = audit_service._build_client_info(request)
    request_id = request.headers.get("x-request-id")

    try:
        return await platform_service.change_shop_manager(
            pool,
            shop_id,
            body.lineId,
            body.roleId,
            actor_user_id=current_user["userId"],
            actor_user_name=current_user["userName"],
            actor_user_level=current_user["userLevel"],
            actor_ip=ip,
            actor_user_agent=ua,
            request_id=request.headers.get("x-request-id"),
        )
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc


@router.delete("/{shop_id}/manager")
async def remove_manager(
    shop_id: str,
    request: Request,
    lineId: str = Query(..., min_length=1, max_length=64),
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    ip, ua = audit_service._build_client_info(request)
    request_id = request.headers.get("x-request-id")

    try:
        return await platform_service.remove_shop_manager(
            pool,
            shop_id,
            lineId,
            actor_user_id=current_user["userId"],
            actor_user_name=current_user["userName"],
            actor_user_level=current_user["userLevel"],
            actor_ip=ip,
            actor_user_agent=ua,
            request_id=request.headers.get("x-request-id"),
        )
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc

"""Platform manager account management API.

All endpoints require a logged-in platform manager.
Operations on other accounts require current userLevel >= target userLevel.
Self-protection: cannot deactivate/demote oneself.
"""
from __future__ import annotations

import aiomysql
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.config import Settings
from app.deps import get_current_platform_user, get_mysql_pool, get_app_settings
from app.services import audit_service, platform_service

router = APIRouter(prefix="/api/platform/accounts", tags=["platform-accounts"])

_STATUS_BY_CODE = {
    "invalid_params": 400,
    "user_exists": 409,
    "line_id_exists": 409,
    "user_not_found": 404,
    "password_too_short": 400,
    "invalid_user_level": 400,
    "self_protection": 403,
    "last_super_admin": 403,
    "insufficient_level": 403,
}


def _http_error(exc: platform_service.PlatformServiceError) -> HTTPException:
    return HTTPException(
        status_code=_STATUS_BY_CODE.get(exc.code, 400),
        detail=exc.code,
    )


def _check_permission(current: dict, target_level: int, target_id: str, action: str) -> None:
    """Check if current user can perform action on target account."""
    current_level = current["userLevel"]
    current_id = current["userId"]

    # Cannot act on self for dangerous actions
    if current_id == target_id and action in ("deactivate", "demote"):
        raise platform_service.PlatformServiceError("self_protection")

    # Must have level >= target
    if current_level < target_level:
        raise platform_service.PlatformServiceError("insufficient_level")

    # Only super admin (100) can manage other super admins
    if target_level == 100 and current_level < 100:
        raise platform_service.PlatformServiceError("insufficient_level")


class CreateAccountRequest(BaseModel):
    userId: str = Field(min_length=1, max_length=32)
    userName: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=8, max_length=128)
    userLevel: int = Field(default=25, ge=1, le=100)
    lineId: str | None = Field(default=None, max_length=64)


class UpdateAccountRequest(BaseModel):
    userName: str | None = Field(default=None, min_length=1, max_length=128)
    userLevel: int | None = Field(default=None, ge=1, le=100)
    lineId: str | None = Field(default=None, max_length=64)
    isActive: bool | None = None


class ResetPasswordRequest(BaseModel):
    newPassword: str = Field(min_length=8, max_length=128)


@router.post("", status_code=201)
async def create_account(
    body: CreateAccountRequest,
    request: Request,
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    # Only super admin (100) can create super admin accounts
    if body.userLevel == 100 and current_user["userLevel"] < 100:
        raise HTTPException(status_code=403, detail="insufficient_level")

    ip, ua = audit_service._build_client_info(request)
    request_id = request.headers.get("x-request-id")

    try:
        user = await platform_service.create_platform_user(
            pool,
            body.userId,
            body.userName,
            body.password,
            user_level=body.userLevel,
            line_id=body.lineId,
            settings=settings,
            actor_user_id=current_user["userId"],
            actor_user_name=current_user["userName"],
            actor_user_level=current_user["userLevel"],
            actor_ip=ip,
            actor_user_agent=ua,
            request_id=request_id,
        )
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc

    # Remove password hash from response
    user.pop("userPasswd", None)
    return user


@router.get("")
async def list_accounts(
    include_inactive: bool = Query(False),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    _: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    users = await platform_service.list_platform_users(
        pool, include_inactive=include_inactive, limit=limit, offset=offset
    )
    # Remove password hashes
    for u in users:
        u.pop("userPasswd", None)
    return {"accounts": users}


@router.get("/{user_id}")
async def get_account(
    user_id: str,
    _: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    user = await platform_service.get_platform_user(pool, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="user_not_found")
    user.pop("userPasswd", None)
    return user


@router.put("/{user_id}")
async def update_account(
    user_id: str,
    body: UpdateAccountRequest,
    request: Request,
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    target = await platform_service.get_platform_user(pool, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="user_not_found")

    target_level = target["userLevel"]

    # Check permission for level change
    if body.userLevel is not None and body.userLevel != target_level:
        try:
            _check_permission(current_user, target_level, user_id, "demote")
        except platform_service.PlatformServiceError as exc:
            raise _http_error(exc) from exc
        # Cannot promote above own level (except super admin creating 100)
        if body.userLevel > current_user["userLevel"] and not (current_user["userLevel"] == 100 and body.userLevel == 100):
            raise HTTPException(status_code=403, detail="insufficient_level")

    # Check permission for deactivation
    if body.isActive is False:
        try:
            _check_permission(current_user, target_level, user_id, "deactivate")
        except platform_service.PlatformServiceError as exc:
            raise _http_error(exc) from exc
        # Cannot deactivate last super admin
        if target_level == 100:
            super_count = await platform_service.count_super_admins(pool)
            if super_count <= 1:
                raise HTTPException(status_code=403, detail="last_super_admin")

    ip, ua = audit_service._build_client_info(request)
    request_id = request.headers.get("x-request-id")

    try:
        updated = await platform_service.update_platform_user(
            pool,
            user_id,
            user_name=body.userName,
            user_level=body.userLevel,
            line_id=body.lineId,
            is_active=body.isActive,
            actor_user_id=current_user["userId"],
            actor_user_name=current_user["userName"],
            actor_user_level=current_user["userLevel"],
            actor_ip=ip,
            actor_user_agent=ua,
            request_id=request_id,
        )
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc

    updated.pop("userPasswd", None)
    return updated


@router.delete("/{user_id}")
async def delete_account(
    user_id: str,
    request: Request,
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    target = await platform_service.get_platform_user(pool, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="user_not_found")

    target_level = target["userLevel"]

    try:
        _check_permission(current_user, target_level, user_id, "deactivate")
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc

    if target_level == 100:
        super_count = await platform_service.count_super_admins(pool)
        if super_count <= 1:
            raise HTTPException(status_code=403, detail="last_super_admin")

    ip, ua = audit_service._build_client_info(request)
    request_id = request.headers.get("x-request-id")

    try:
        await platform_service.delete_platform_user(
            pool,
            user_id,
            actor_user_id=current_user["userId"],
            actor_user_name=current_user["userName"],
            actor_user_level=current_user["userLevel"],
            actor_ip=ip,
            actor_user_agent=ua,
            request_id=request_id,
        )
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc

    return {"ok": True, "userId": user_id, "deactivated": True}


@router.post("/{user_id}/reset-password")
async def reset_password(
    user_id: str,
    body: ResetPasswordRequest,
    request: Request,
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    target = await platform_service.get_platform_user(pool, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="user_not_found")

    target_level = target["userLevel"]

    try:
        _check_permission(current_user, target_level, user_id, "reset_password")
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc

    ip, ua = audit_service._build_client_info(request)
    request_id = request.headers.get("x-request-id")

    try:
        await platform_service.reset_platform_user_password(
            pool,
            user_id,
            body.newPassword,
            settings,
            actor_user_id=current_user["userId"],
            actor_user_name=current_user["userName"],
            actor_user_level=current_user["userLevel"],
            actor_ip=ip,
            actor_user_agent=ua,
            request_id=request_id,
        )
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc

    return {"ok": True, "userId": user_id, "passwordReset": True}
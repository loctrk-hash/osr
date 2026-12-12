"""Platform role & role-auth management API (Phase 3)."""
from __future__ import annotations

import aiomysql
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.config import Settings
from app.deps import get_app_settings, get_current_platform_user, get_mysql_pool
from app.services import audit_service, platform_service

router = APIRouter(prefix="/api/platform/roles", tags=["platform-roles"])

_STATUS_BY_CODE = {
    "role_not_found": 404,
    "invalid_params": 400,
}


def _http_error(exc: platform_service.PlatformServiceError) -> HTTPException:
    return HTTPException(
        status_code=_STATUS_BY_CODE.get(exc.code, 400),
        detail=exc.code,
    )


class SetRoleAuthRequest(BaseModel):
    roleId: str = Field(min_length=1, max_length=32)
    programName: str = Field(min_length=1, max_length=128)
    isExecute: int = Field(ge=0, le=1)


@router.get("")
async def list_roles(
    _: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    return {"roles": await platform_service.list_roles(pool)}


@router.get("/auth")
async def list_role_auth(
    _: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    return {"roleAuth": await platform_service.list_role_auth(pool)}


@router.post("/auth")
async def set_role_auth(
    body: SetRoleAuthRequest,
    request: Request,
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
    settings: Settings = Depends(get_app_settings),
) -> dict:
    ip, ua = audit_service._build_client_info(request)
    request_id = request.headers.get("x-request-id")

    try:
        return await platform_service.set_role_auth(
            pool,
            body.roleId,
            body.programName,
            body.isExecute,
            actor_user_id=current_user["userId"],
            actor_user_name=current_user["userName"],
            actor_user_level=current_user["userLevel"],
            actor_ip=ip,
            actor_user_agent=ua,
            request_id=request.headers.get("x-request-id"),
        )
    except platform_service.PlatformServiceError as exc:
        raise _http_error(exc) from exc

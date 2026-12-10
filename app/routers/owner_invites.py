"""Owner-facing invitation review API (Phase 3).

Authentication: the caller sends a LIFF access token as
``Authorization: Bearer <token>``.  ``get_current_line_user`` resolves the
LINE user id, and every endpoint checks that this lineId is a manager of the
target shop (enforced in ``invite_service``).
"""
from __future__ import annotations

import aiomysql
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.deps import get_current_line_user, get_mysql_pool
from app.services import invite_service

router = APIRouter(prefix="/api/owner/invites", tags=["owner-invites"])

_STATUS_BY_CODE = {
    "forbidden": 403,
    "invite_not_found": 404,
    "shop_not_found": 404,
    "role_not_found": 404,
    "guest_not_found": 409,
    "invite_expired": 409,
    "invite_used": 409,
    "invalid_state": 409,
    "invalid_ttl": 400,
    "code_generation_failed": 500,
}


class CreateInviteRequest(BaseModel):
    shopId: str = Field(min_length=1, max_length=32)
    roleId: str = Field(min_length=1, max_length=32)


class ApproveInviteRequest(BaseModel):
    roleId: str = Field(min_length=1, max_length=32)


class RejectInviteRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=255)


def _http_error(exc: invite_service.InviteError) -> HTTPException:
    return HTTPException(
        status_code=_STATUS_BY_CODE.get(exc.code, 400),
        detail=exc.code,
    )


@router.get("/pending")
async def list_pending(
    line_user_id: str = Depends(get_current_line_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    try:
        invites = await invite_service.list_pending_for_owner(pool, line_user_id)
    except invite_service.InviteError as exc:
        raise _http_error(exc) from exc
    return {"invites": invites}


@router.get("/codes")
async def list_codes(
    line_user_id: str = Depends(get_current_line_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    try:
        codes = await invite_service.list_codes_for_owner(pool, line_user_id)
    except invite_service.InviteError as exc:
        raise _http_error(exc) from exc
    return {"codes": codes}


@router.post("", status_code=201)
async def create_invite(
    body: CreateInviteRequest,
    line_user_id: str = Depends(get_current_line_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    try:
        invite = await invite_service.create_invite(
            pool,
            line_user_id,
            body.shopId,
            body.roleId,
        )
    except invite_service.InviteError as exc:
        raise _http_error(exc) from exc
    return invite


@router.post("/{invite_id}/approve")
async def approve_invite(
    invite_id: int,
    body: ApproveInviteRequest,
    line_user_id: str = Depends(get_current_line_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    try:
        return await invite_service.approve_invite(
            pool,
            line_user_id,
            invite_id,
            body.roleId,
        )
    except invite_service.InviteError as exc:
        raise _http_error(exc) from exc


@router.post("/{invite_id}/reject")
async def reject_invite(
    invite_id: int,
    body: RejectInviteRequest,
    line_user_id: str = Depends(get_current_line_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    try:
        return await invite_service.reject_invite(
            pool,
            line_user_id,
            invite_id,
            body.reason,
        )
    except invite_service.InviteError as exc:
        raise _http_error(exc) from exc

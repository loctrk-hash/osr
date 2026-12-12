"""Platform manager authentication API."""
from __future__ import annotations

import aiomysql
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from redis.asyncio import Redis

from app.config import Settings
from app.deps import (
    get_app_settings,
    get_current_platform_user,
    get_mysql_pool,
    get_redis,
)
from app.services import audit_service, login_guard
from app.services.platform_auth import (
    PlatformAuthError,
    change_platform_password,
    verify_platform_manager,
)
from app.session import RedisSession, get_session

router = APIRouter(prefix="/api/platform/auth", tags=["platform-auth"])


class LoginRequest(BaseModel):
    userId: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    oldPassword: str = Field(min_length=1, max_length=128)
    newPassword: str = Field(min_length=8, max_length=128)


def _http_error(exc: PlatformAuthError) -> HTTPException:
    code_map = {
        "invalid_credentials": 401,
        "account_disabled": 403,
    }
    return HTTPException(status_code=code_map.get(exc.code, 400), detail=exc.code)


def _blocked_error(exc: login_guard.LoginBlocked) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail="too_many_attempts",
        headers={"Retry-After": login_guard.retry_after_seconds(exc)},
    )


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    pool: aiomysql.Pool = Depends(get_mysql_pool),
    settings: Settings = Depends(get_app_settings),
    session: RedisSession = Depends(get_session),
    redis: Redis = Depends(get_redis),
) -> dict:
    ip = login_guard.client_ip(request, settings)
    try:
        await login_guard.ensure_allowed(
            redis, settings, user_id=body.userId, ip=ip
        )
    except login_guard.LoginBlocked as exc:
        await login_guard.delay_blocked(settings)
        raise _blocked_error(exc) from exc

    try:
        user = await verify_platform_manager(pool, body.userId, body.password, settings)
    except PlatformAuthError as exc:
        count = await login_guard.record_failure(
            redis, settings, user_id=body.userId, ip=ip
        )
        login_guard.log_failure(
            user_id=body.userId,
            ip=ip,
            user_agent=request.headers.get("user-agent"),
            reason=exc.code,
            count=count,
        )
        await login_guard.delay_failure(settings)
        raise _http_error(exc) from exc

    await login_guard.clear_user(redis, settings, body.userId)

    # Store minimal user info in session
    session.set("platform_user", {
        "id": user["id"],
        "userId": user["userId"],
        "userName": user["userName"],
        "userLevel": user["userLevel"],
    })

    # Audit log - login success
    await audit_service.log_login(
        pool,
        actor_user_id=user["userId"],
        actor_user_name=user["userName"],
        actor_user_level=user["userLevel"],
        actor_ip=ip,
        actor_user_agent=request.headers.get("user-agent"),
        request_id=request.headers.get("x-request-id"),
    )

    return {"user": session.get("platform_user")}


@router.post("/logout")
async def logout(
    request: Request,
    platform_user: dict = Depends(get_current_platform_user),
    session: RedisSession = Depends(get_session),
) -> dict:
    # Audit log - logout
    pool = request.app.state.mysql_pool
    if pool:
        await audit_service.log_logout(
            pool,
            actor_user_id=platform_user["userId"],
            actor_user_name=platform_user["userName"],
            actor_user_level=platform_user["userLevel"],
            actor_ip=login_guard.client_ip(request, get_app_settings(Request)),
            actor_user_agent=request.headers.get("user-agent"),
            request_id=request.headers.get("x-request-id"),
        )

    session.clear()
    return {"ok": True}


@router.get("/me")
async def me(
    platform_user: dict = Depends(get_current_platform_user),
) -> dict:
    return {"user": platform_user}


@router.post("/change-password")
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    platform_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
    settings: Settings = Depends(get_app_settings),
    redis: Redis = Depends(get_redis),
) -> dict:
    user_id = platform_user["userId"]
    try:
        await login_guard.ensure_password_allowed(redis, settings, user_id=user_id)
    except login_guard.LoginBlocked as exc:
        await login_guard.delay_blocked(settings)
        raise _blocked_error(exc) from exc

    try:
        await change_platform_password(
            pool, user_id, body.oldPassword, body.newPassword, settings
        )
    except PlatformAuthError as exc:
        await login_guard.record_password_failure(redis, settings, user_id=user_id)
        login_guard.log_failure(
            user_id=user_id,
            ip=login_guard.client_ip(request, settings),
            user_agent=request.headers.get("user-agent"),
            reason=f"change_password:{exc.code}",
        )
        await login_guard.delay_failure(settings)
        raise _http_error(exc) from exc

    await login_guard.clear_password_failures(redis, settings, user_id=user_id)

    # Audit log - password change
    await audit_service.log_audit(
        pool,
        actor_user_id=user_id,
        actor_user_name=platform_user["userName"],
        actor_user_level=platform_user["userLevel"],
        actor_ip=ip,
        actor_user_agent=request.headers.get("user-agent"),
        target_type="platform_account",
        target_id=user_id,
        target_name=platform_user["userName"],
        action="password_change",
        old_values=None,
        new_values={"password_changed": True},
        request_id=request.headers.get("x-request-id"),
    )

    return {"ok": True}

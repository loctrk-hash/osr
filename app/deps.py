from __future__ import annotations

from typing import Any

import aiomysql
from fastapi import Depends, Header, HTTPException, Request
from redis.asyncio import Redis

from app.config import Settings
from app.line.client import LineClient
from app.mysql import set_session_timezone
from app.session import RedisSession, get_session
from app.services.web_auth import WebAuthError, resolve_line_user_id


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


def get_line_client(request: Request) -> LineClient:
    return request.app.state.line_client


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_mysql_pool(request: Request) -> aiomysql.Pool:
    pool = getattr(request.app.state, "mysql_pool", None)
    if pool is None:
        raise HTTPException(status_code=503, detail="MySQL is not available")
    return pool


async def get_current_line_user(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_app_settings),
) -> str:
    """Resolve the caller's lineId from a ``Bearer`` LIFF access token."""
    if not authorization:
        raise HTTPException(status_code=401, detail="missing Authorization header")

    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(status_code=401, detail="expected Bearer token")

    try:
        return await resolve_line_user_id(token.strip(), settings)
    except WebAuthError as exc:
        raise HTTPException(status_code=401, detail="invalid LINE access token") from exc


async def get_current_platform_user(
    request: Request,
    session: RedisSession = Depends(get_session),
) -> dict[str, Any]:
    """Resolve platform manager from session; raise 401 if not authenticated."""
    platform_user = session.get("platform_user")
    if not platform_user:
        raise HTTPException(status_code=401, detail="not authenticated")

    pool = getattr(request.app.state, "mysql_pool", None)
    if pool is None:
        raise HTTPException(status_code=503, detail="MySQL is not available")

    # Verify user still exists and is active
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, userId, userName, userLevel, isActive FROM pfUserInfo WHERE userId = %s",
                (platform_user["userId"],),
            )
            row = await cur.fetchone()
            if not row or not row["isActive"]:
                session.clear()
                raise HTTPException(status_code=401, detail="account disabled")

    return platform_user


class NotLoggedIn(Exception):
    """Raised by HTML page dependencies when the caller has no valid session."""

    def __init__(self, next_path: str | None = None) -> None:
        self.next_path = next_path
        super().__init__("not logged in")


class AdminUnavailable(RuntimeError):
    """MySQL (or another backing service) is not reachable for the admin UI."""


def safe_admin_next(path: str | None) -> str | None:
    """Only allow same-site ``/admin`` paths as post-login destination."""
    if not path or not path.startswith("/admin"):
        return None
    if path.startswith("/admin/login"):
        return None
    if path.startswith("//") or "\r" in path or "\n" in path:
        return None
    return path


async def require_platform_page_user(
    request: Request,
    session: RedisSession = Depends(get_session),
) -> dict[str, Any]:
    """Like ``get_current_platform_user`` but redirects instead of returning 401."""
    next_path = safe_admin_next(request.url.path)
    if not session.get("platform_user"):
        raise NotLoggedIn(next_path)

    try:
        return await get_current_platform_user(request, session)
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            raise NotLoggedIn(next_path) from exc
        if exc.status_code == 503:
            raise AdminUnavailable("MySQL is not available") from exc
        raise


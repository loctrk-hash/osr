from __future__ import annotations

import aiomysql
from fastapi import Depends, Header, HTTPException, Request
from redis.asyncio import Redis

from app.config import Settings
from app.line.client import LineClient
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

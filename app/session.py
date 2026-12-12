from __future__ import annotations

import json
import secrets
from typing import Any

from redis.asyncio import Redis
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.config import Settings

SESSION_COOKIE = "osr_sid"


class RedisSession:
    def __init__(self, sid: str, data: dict[str, Any]) -> None:
        self.sid = sid
        self._data = data
        self.dirty = False

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self.dirty = True

    def update(self, values: dict[str, Any]) -> None:
        self._data.update(values)
        self.dirty = True

    def pop(self, key: str, default: Any = None) -> Any:
        if key not in self._data:
            return default
        self.dirty = True
        return self._data.pop(key)

    def clear(self) -> None:
        self._data.clear()
        self.dirty = True

    def as_dict(self) -> dict[str, Any]:
        return dict(self._data)

    def __getitem__(self, key: str) -> Any:
        return self._data[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)

    def __contains__(self, key: str) -> bool:
        return key in self._data


def _session_key(settings: Settings, sid: str) -> str:
    return f"{settings.redis_prefix}session:{sid}"


def _valid_sid(sid: str | None) -> bool:
    return bool(sid) and 16 <= len(sid) <= 128


class RedisSessionMiddleware(BaseHTTPMiddleware):
    """Load/save the browser session from Redis and maintain the sid cookie."""

    def __init__(self, app, settings: Settings) -> None:
        super().__init__(app)
        self.settings = settings

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        redis: Redis = request.app.state.redis
        cookie_sid = request.cookies.get(SESSION_COOKIE)
        had_cookie = _valid_sid(cookie_sid)
        sid = cookie_sid if had_cookie else secrets.token_urlsafe(32)
        key = _session_key(self.settings, sid)

        raw = await redis.get(key) if had_cookie else None
        data: dict[str, Any] = {}
        if raw:
            try:
                loaded = json.loads(raw)
                if isinstance(loaded, dict):
                    data = loaded
            except json.JSONDecodeError:
                data = {}

        session = RedisSession(sid, data)
        request.state.session = session

        response = await call_next(request)

        # Create a session only when a route actually wrote to it, and refresh
        # the TTL of an existing session on every request.
        if session.dirty or raw is not None:
            if session.dirty or raw is None:
                await redis.set(
                    key,
                    json.dumps(session.as_dict()),
                    ex=self.settings.session_ttl_seconds,
                )
            else:
                await redis.expire(key, self.settings.session_ttl_seconds)

            response.set_cookie(
                SESSION_COOKIE,
                sid,
                max_age=self.settings.session_ttl_seconds,
                httponly=True,
                samesite="lax",
                path="/",
            )

        return response


async def get_session(request: Request) -> RedisSession:
    session = getattr(request.state, "session", None)
    if not isinstance(session, RedisSession):
        raise RuntimeError("RedisSessionMiddleware is not installed")
    return session

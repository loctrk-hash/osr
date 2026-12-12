"""Login throttling for platform manager authentication.

Failures are counted in Redis (one key per user id, one per client IP) so a
single bad actor cannot keep guessing passwords, and a flood of attempts is
slowed down before any expensive Argon2 work happens.

All keys use ``REDIS_PREFIX`` (project convention).
"""
from __future__ import annotations

import asyncio
import logging
import math

from fastapi import Request
from redis.asyncio import Redis

from app.config import Settings

logger = logging.getLogger(__name__)

SCOPE_LOGIN = "login"
SCOPE_PASSWORD = "chpw"


class LoginBlocked(RuntimeError):
    """Too many failed attempts; ``retry_after`` is in seconds."""

    def __init__(self, retry_after: int) -> None:
        self.retry_after = max(int(retry_after), 1)
        super().__init__("too many attempts")


def _user_key(settings: Settings, scope: str, user_id: str) -> str:
    # Lowercase so changing the case of the id cannot dodge the counter.
    return f"{settings.redis_prefix}login:fail:{scope}:user:{(user_id or '').strip().lower()}"


def _ip_key(settings: Settings, ip: str) -> str:
    return f"{settings.redis_prefix}login:fail:ip:{(ip or 'unknown').strip()}"


async def _count(redis: Redis, key: str) -> int:
    value = await redis.get(key)
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


async def _ttl(redis: Redis, key: str, default: int) -> int:
    ttl = await redis.ttl(key)
    if ttl is None or ttl < 1:
        return default
    return int(ttl)


async def _bump(redis: Redis, key: str, window: int) -> int:
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, window)
    return int(count)


def client_ip(request: Request, settings: Settings) -> str:
    """Best-effort client IP; ngrok forwards the real address via XFF."""
    if settings.trust_forwarded_for:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            first = forwarded.split(",")[0].strip()
            if first:
                return first[:64]
    host = request.client.host if request.client else "unknown"
    return (host or "unknown")[:64]


# ---------------------------------------------------------------------------
# login throttling
# ---------------------------------------------------------------------------


async def ensure_allowed(
    redis: Redis,
    settings: Settings,
    *,
    user_id: str,
    ip: str,
) -> None:
    """Raise ``LoginBlocked`` when the user or IP has exhausted its budget."""
    if settings.login_max_attempts > 0:
        key = _user_key(settings, SCOPE_LOGIN, user_id)
        if await _count(redis, key) >= settings.login_max_attempts:
            raise LoginBlocked(
                await _ttl(redis, key, settings.login_attempt_window_seconds)
            )

    if settings.login_max_attempts_per_ip > 0:
        key = _ip_key(settings, ip)
        if await _count(redis, key) >= settings.login_max_attempts_per_ip:
            raise LoginBlocked(
                await _ttl(redis, key, settings.login_attempt_window_seconds)
            )


async def record_failure(
    redis: Redis,
    settings: Settings,
    *,
    user_id: str,
    ip: str,
) -> int:
    """Count one failure for both the user and the client IP."""
    window = settings.login_attempt_window_seconds
    count = await _bump(redis, _user_key(settings, SCOPE_LOGIN, user_id), window)
    await _bump(redis, _ip_key(settings, ip), window)
    return count


async def clear_user(redis: Redis, settings: Settings, user_id: str) -> None:
    """Reset the per-user counter after a successful login."""
    await redis.delete(_user_key(settings, SCOPE_LOGIN, user_id))


# ---------------------------------------------------------------------------
# change-password throttling (old password guessing)
# ---------------------------------------------------------------------------


async def ensure_password_allowed(
    redis: Redis,
    settings: Settings,
    *,
    user_id: str,
) -> None:
    key = _user_key(settings, SCOPE_PASSWORD, user_id)
    if settings.login_max_attempts <= 0:
        return
    if await _count(redis, key) >= settings.login_max_attempts:
        raise LoginBlocked(await _ttl(redis, key, settings.login_attempt_window_seconds))


async def record_password_failure(
    redis: Redis,
    settings: Settings,
    *,
    user_id: str,
) -> int:
    return await _bump(
        redis,
        _user_key(settings, SCOPE_PASSWORD, user_id),
        settings.login_attempt_window_seconds,
    )


async def clear_password_failures(
    redis: Redis, settings: Settings, user_id: str
) -> None:
    await redis.delete(_user_key(settings, SCOPE_PASSWORD, user_id))


# ---------------------------------------------------------------------------
# delays & audit logging
# ---------------------------------------------------------------------------


async def delay_failure(settings: Settings) -> None:
    delay = max(settings.login_failure_delay_ms, 0) / 1000
    if delay:
        await asyncio.sleep(delay)


async def delay_blocked(settings: Settings) -> None:
    delay = max(settings.login_blocked_delay_ms, 0) / 1000
    if delay:
        await asyncio.sleep(delay)


def log_failure(
    *,
    user_id: str,
    ip: str,
    user_agent: str | None,
    reason: str,
    count: int | None = None,
) -> None:
    """Record a failed attempt without ever touching the password itself."""
    logger.warning(
        "platform login failed user=%r ip=%s ua=%r reason=%s count=%s",
        (user_id or "")[:64],
        ip,
        (user_agent or "")[:120],
        reason,
        count,
    )


def block_message(exc: LoginBlocked) -> str:
    minutes = max(math.ceil(exc.retry_after / 60), 1)
    return f"嘗試次數過多，請 {minutes} 分鐘後再試"


def retry_after_seconds(exc: LoginBlocked) -> str:
    return str(exc.retry_after)

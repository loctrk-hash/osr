"""Platform manager authentication (id/password + Redis session)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

import aiomysql
import argon2

from app.config import Settings
from app.mysql import set_session_timezone

# Argon2 is intentionally expensive (64 MiB, ~60-140 ms).  Run it in a worker
# thread so it never blocks the event loop, and cap concurrency so a burst of
# logins cannot exhaust memory.
_hash_semaphore: asyncio.Semaphore | None = None


def _hash_limit(settings: Settings) -> asyncio.Semaphore:
    global _hash_semaphore
    if _hash_semaphore is None:
        _hash_semaphore = asyncio.Semaphore(max(settings.argon2_max_concurrency, 1))
    return _hash_semaphore


class PlatformAuthError(RuntimeError):
    def __init__(self, code: str, message: str | None = None):
        self.code = code
        super().__init__(message or code)


# Argon2id hasher (singleton, configured from settings at runtime)
def _get_hasher(settings: Settings) -> argon2.PasswordHasher:
    return argon2.PasswordHasher(
        time_cost=settings.platform_argon2_time_cost,
        memory_cost=settings.platform_argon2_memory_cost,
        parallelism=settings.platform_argon2_parallelism,
        hash_len=32,
        salt_len=16,
        type=argon2.Type.ID,
    )


async def verify_password_hash(
    password_hash: str,
    password: str,
    settings: Settings,
) -> bool:
    """Verify a password hash off the event loop; returns False on mismatch."""
    hasher = _get_hasher(settings)
    async with _hash_limit(settings):
        try:
            return await asyncio.to_thread(hasher.verify, password_hash, password)
        except (argon2.exceptions.VerificationError, argon2.exceptions.InvalidHashError):
            return False


async def hash_password(password: str, settings: Settings) -> str:
    """Hash a new password off the event loop."""
    hasher = _get_hasher(settings)
    async with _hash_limit(settings):
        return await asyncio.to_thread(hasher.hash, password)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def verify_platform_manager(
    pool: aiomysql.Pool,
    user_id: str,
    password: str,
    settings: Settings,
) -> dict[str, Any]:
    """Verify credentials, return user row (without password) on success."""
    user_id = (user_id or "").strip()
    if not user_id or not password:
        raise PlatformAuthError("invalid_credentials")

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT id, userId, userName, userPasswd, userLevel, isActive, lastLoginAt "
                "FROM pfUserInfo WHERE userId = %s",
                (user_id,),
            )
            row = await cur.fetchone()
            if not row:
                raise PlatformAuthError("invalid_credentials")
            if not row["isActive"]:
                raise PlatformAuthError("account_disabled")

            if not await verify_password_hash(row["userPasswd"], password, settings):
                raise PlatformAuthError("invalid_credentials")

            # Update lastLoginAt
            now = _utc_now()
            await cur.execute(
                "UPDATE pfUserInfo SET lastLoginAt = %s WHERE id = %s",
                (now, row["id"]),
            )

    return {
        "id": row["id"],
        "userId": row["userId"],
        "userName": row["userName"],
        "userLevel": row["userLevel"],
        "lastLoginAt": now,
    }


async def change_platform_password(
    pool: aiomysql.Pool,
    user_id: str,
    old_password: str,
    new_password: str,
    settings: Settings,
) -> None:
    """Change password after verifying old one."""
    # Verify old password first
    await verify_platform_manager(pool, user_id, old_password, settings)

    new_hash = await hash_password(new_password, settings)

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor() as cur:
            await cur.execute(
                "UPDATE pfUserInfo SET userPasswd = %s WHERE userId = %s",
                (new_hash, user_id),
            )
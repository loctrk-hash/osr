"""Audit log service for platform management operations."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

import aiomysql

from app.config import Settings


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def log_audit(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    target_type: str,
    target_id: str,
    target_name: str | None,
    action: str,
    old_values: dict[str, Any] | None = None,
    new_values: dict[str, Any] | None = None,
    request_id: str | None = None,
) -> None:
    """Write an audit log entry."""
    actor_user_id = (actor_user_id or "").strip()
    if not actor_user_id:
        return

    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET time_zone = '+00:00'")
        async with conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO pfAuditLog
                (actorUserId, actorUserName, actorUserLevel, actorIp, actorUserAgent,
                 targetType, targetId, targetName, action, oldValues, newValues, requestId)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    actor_user_id,
                    actor_user_name,
                    actor_user_level,
                    actor_ip,
                    actor_user_agent,
                    target_type,
                    target_id,
                    target_name,
                    action,
                    json.dumps(old_values) if old_values is not None else None,
                    json.dumps(new_values) if new_values is not None else None,
                    request_id,
                ),
            )


# Convenience functions for common audit events


async def log_account_create(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    new_account: dict[str, Any],
    request_id: str | None = None,
) -> None:
    await log_audit(
        pool,
        actor_user_id=actor_user_id,
        actor_user_name=actor_user_name,
        actor_user_level=actor_user_level,
        actor_ip=actor_ip,
        actor_user_agent=actor_user_agent,
        target_type="platform_account",
        target_id=new_account["userId"],
        target_name=new_account.get("userName"),
        action="create",
        old_values=None,
        new_values=new_account,
        request_id=request_id,
    )


async def log_account_update(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    target_user_id: str,
    target_user_name: str,
    old_values: dict[str, Any],
    new_values: dict[str, Any],
    request_id: str | None = None,
) -> None:
    await log_audit(
        pool,
        actor_user_id=actor_user_id,
        actor_user_name=actor_user_name,
        actor_user_level=actor_user_level,
        actor_ip=actor_ip,
        actor_user_agent=actor_user_agent,
        target_type="platform_account",
        target_id=target_user_id,
        target_name=target_user_name,
        action="update",
        old_values=old_values,
        new_values=new_values,
        request_id=request_id,
    )


async def log_account_deactivate(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    target_user_id: str,
    target_user_name: str,
    request_id: str | None = None,
) -> None:
    await log_audit(
        pool,
        actor_user_id=actor_user_id,
        actor_user_name=actor_user_name,
        actor_user_level=actor_user_level,
        actor_ip=actor_ip,
        actor_user_agent=actor_user_agent,
        target_type="platform_account",
        target_id=target_user_id,
        target_name=target_user_name,
        action="deactivate",
        old_values={"isActive": 1},
        new_values={"isActive": 0},
        request_id=request_id,
    )


async def log_account_password_reset(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    target_user_id: str,
    target_user_name: str,
    request_id: str | None = None,
) -> None:
    await log_audit(
        pool,
        actor_user_id=actor_user_id,
        actor_user_name=actor_user_name,
        actor_user_level=actor_user_level,
        actor_ip=actor_ip,
        actor_user_agent=actor_user_agent,
        target_type="platform_account",
        target_id=target_user_id,
        target_name=target_user_name,
        action="password_reset",
        old_values=None,
        new_values={"password_reset": True},
        request_id=request_id,
    )


async def log_login(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    request_id: str | None = None,
) -> None:
    await log_audit(
        pool,
        actor_user_id=actor_user_id,
        actor_user_name=actor_user_name,
        actor_user_level=actor_user_level,
        actor_ip=actor_ip,
        actor_user_agent=actor_user_agent,
        target_type="platform_account",
        target_id=actor_user_id,
        target_name=actor_user_name,
        action="login",
        old_values=None,
        new_values=None,
        request_id=request_id,
    )


async def log_logout(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    request_id: str | None = None,
) -> None:
    await log_audit(
        pool,
        actor_user_id=actor_user_id,
        actor_user_name=actor_user_name,
        actor_user_level=actor_user_level,
        actor_ip=actor_ip,
        actor_user_agent=actor_user_agent,
        target_type="platform_account",
        target_id=actor_user_id,
        target_name=actor_user_name,
        action="logout",
        old_values=None,
        new_values=None,
        request_id=request_id,
    )


async def log_manager_assign(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    shop_id: str,
    target_line_id: str,
    target_role_id: str,
    request_id: str | None = None,
) -> None:
    await log_audit(
        pool,
        actor_user_id=actor_user_id,
        actor_user_name=actor_user_name,
        actor_user_level=actor_user_level,
        actor_ip=actor_ip,
        actor_user_agent=actor_user_agent,
        target_type="shop_manager",
        target_id=f"{shop_id}:{target_line_id}",
        target_name=f"Manager {target_line_id} at {shop_id}",
        action="assign_manager",
        old_values=None,
        new_values={"shopId": shop_id, "lineId": target_line_id, "roleId": target_role_id},
        request_id=request_id,
    )


async def log_manager_remove(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    shop_id: str,
    target_line_id: str,
    request_id: str | None = None,
) -> None:
    await log_audit(
        pool,
        actor_user_id=actor_user_id,
        actor_user_name=actor_user_name,
        actor_user_level=actor_user_level,
        actor_ip=actor_ip,
        actor_user_agent=actor_user_agent,
        target_type="shop_manager",
        target_id=f"{shop_id}:{target_line_id}",
        target_name=f"Manager {target_line_id} at {shop_id}",
        action="remove_manager",
        old_values={"shopId": shop_id, "lineId": target_line_id},
        new_values=None,
        request_id=request_id,
    )


async def log_role_auth_change(
    pool: aiomysql.Pool,
    *,
    actor_user_id: str,
    actor_user_name: str,
    actor_user_level: int,
    actor_ip: str | None,
    actor_user_agent: str | None,
    role_id: str,
    program_name: str,
    is_execute: int,
    request_id: str | None = None,
) -> None:
    await log_audit(
        pool,
        actor_user_id=actor_user_id,
        actor_user_name=actor_user_name,
        actor_user_level=actor_user_level,
        actor_ip=actor_ip,
        actor_user_agent=actor_user_agent,
        target_type="role_auth",
        target_id=f"{role_id}:{program_name}",
        target_name=f"{role_id}.{program_name}",
        action="set_role_auth",
        old_values=None,
        new_values={"roleId": role_id, "programName": program_name, "isExecute": is_execute},
        request_id=request_id,
    )


def _build_client_info(request) -> tuple[str | None, str | None]:
    """Extract client IP and User-Agent from request."""
    ip = None
    if hasattr(request, "headers"):
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            ip = forwarded.split(",")[0].strip()
        if not ip and hasattr(request, "client") and request.client:
            ip = request.client.host
    ua = None
    if hasattr(request, "headers"):
        ua = request.headers.get("user-agent")
    return ip, ua
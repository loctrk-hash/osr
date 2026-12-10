from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import aiomysql


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)  # MySQL DATETIME stored as UTC naive


async def ensure_shop_user(
    pool: aiomysql.Pool,
    line_user_id: str,
    display_name: str | None,
) -> dict[str, Any]:
    """
    Ensure a shopUserInfo row exists for this LINE user id.
    If not exists: create with defaultRole='guest', defaultShop NULL, nickName NULL.
    Always update lastLoginAt and optionally refresh lineDispName if provided.
    Returns a dict with keys: lineId, lineDispName, nickName, defaultShop, defaultRole, isActive.
    """
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET time_zone = '+00:00'")
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT lineId, lineDispName, nickName, defaultShop, defaultRole, isActive "
                "FROM shopUserInfo WHERE lineId = %s",
                (line_user_id,),
            )
            row = await cur.fetchone()
            now = _utc_now()

            if row is None:
                # Create new guest user
                await cur.execute(
                    "INSERT INTO shopUserInfo (lineId, lineDispName, nickName, defaultShop, defaultRole, lastLoginAt, isActive) "
                    "VALUES (%s, %s, NULL, NULL, 'guest', %s, 1)",
                    (line_user_id, display_name, now),
                )
                return {
                    "lineId": line_user_id,
                    "lineDispName": display_name,
                    "nickName": None,
                    "defaultShop": None,
                    "defaultRole": "guest",
                    "isActive": 1,
                }
            else:
                # Update lastLoginAt and optionally lineDispName
                new_display = display_name if display_name else row.get("lineDispName")
                await cur.execute(
                    "UPDATE shopUserInfo SET lastLoginAt = %s, lineDispName = %s WHERE lineId = %s",
                    (now, new_display, line_user_id),
                )
                row["lineDispName"] = new_display
                row["lastLoginAt"] = now
                # If defaultRole is NULL for some reason, treat as guest for Phase 1 safety? Or keep as is.
                # But per requirement, new users become guest; existing with NULL role: be safe.
                if not row.get("defaultRole"):
                    row["defaultRole"] = "guest"
                return dict(row)


async def list_user_shops(
    pool: aiomysql.Pool,
    line_user_id: str,
) -> list[dict[str, Any]]:
    """
    Return all shops the user belongs to via userShop.
    Each item: {shopId, shopName, roleId}
    """
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET time_zone = '+00:00'")
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """
                SELECT us.shopId, si.shopName, us.roleId
                FROM userShop us
                JOIN shopUserInfo su ON su.id = us.shopUserId
                LEFT JOIN shopInfo si ON si.shopId = us.shopId
                WHERE su.lineId = %s AND us.isActive = 1
                ORDER BY si.shopName
                """,
                (line_user_id,),
            )
            return [dict(row) for row in await cur.fetchall()]


async def switch_default_shop(
    pool: aiomysql.Pool,
    line_user_id: str,
    target_shop_id: str,
) -> dict[str, Any] | None:
    """
    Switch the user's defaultShop/defaultRole to the target shop.
    Requires that the user has an active userShop entry for that shop.
    Returns the updated shopUserInfo row (with new defaultShop/defaultRole), or None if not allowed.
    """
    target_shop_id = (target_shop_id or "").strip()
    if not target_shop_id:
        return None

    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET time_zone = '+00:00'")
        async with conn.cursor(aiomysql.DictCursor) as cur:
            # Verify the user has an active role in the target shop
            await cur.execute(
                """
                SELECT us.roleId, su.id AS user_id
                FROM userShop us
                JOIN shopUserInfo su ON su.id = us.shopUserId
                WHERE su.lineId = %s AND us.shopId = %s AND us.isActive = 1
                LIMIT 1
                """,
                (line_user_id, target_shop_id),
            )
            link = await cur.fetchone()
            if not link:
                return None

            role_id = link["roleId"]
            user_id = link["user_id"]

            # Update defaultShop and defaultRole
            await cur.execute(
                """
                UPDATE shopUserInfo
                SET defaultShop = %s, defaultRole = %s
                WHERE id = %s
                """,
                (target_shop_id, role_id, user_id),
            )

            # Fetch updated row
            await cur.execute(
                "SELECT lineId, lineDispName, nickName, defaultShop, defaultRole, isActive "
                "FROM shopUserInfo WHERE id = %s",
                (user_id,),
            )
            row = await cur.fetchone()
            return dict(row) if row else None

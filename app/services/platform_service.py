"""Platform management business logic (Phase 3).

Platform managers can create shops, assign/change/remove shop managers, list
shop staff and maintain the ``pfRoleAuth`` permission table.

Every function takes an ``aiomysql`` pool.  Connections are switched to UTC
before use because MySQL ``DATETIME`` values in ``osr_DB`` are stored as UTC.
"""
from __future__ import annotations

import secrets
import string
from datetime import datetime, timezone
from typing import Any

import aiomysql

from app.mysql import set_session_timezone
from app.services import audit_service

SHOP_ID_PREFIX = "shop"
SHOP_ID_TOTAL_LENGTH = 32

# Lowercase letters + digits, excluding confusing characters (l/1/o/0).
SHOP_ID_ALPHABET = "".join(
    ch for ch in (string.ascii_lowercase + string.digits) if ch not in "l1o0"
)

DEFAULT_SHOP_NAME = "未命名店家"
MAX_CREATE_SHOP_ATTEMPTS = 5


class PlatformServiceError(RuntimeError):
    """Domain error with a stable machine-readable ``code``."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def generate_shop_id() -> str:
    """Generate ``shop`` + random suffix (32 chars total)."""
    suffix_len = SHOP_ID_TOTAL_LENGTH - len(SHOP_ID_PREFIX)
    suffix = "".join(secrets.choice(SHOP_ID_ALPHABET) for _ in range(suffix_len))
    return f"{SHOP_ID_PREFIX}{suffix}"


# ---------------------------------------------------------------------------
# Shops
# ---------------------------------------------------------------------------


async def create_shop(
    pool: aiomysql.Pool,
    contact1: str,
    *,
    shop_name: str | None = None,
    boss_name: str | None = None,
    boss_tel: str | None = None,
    contact2: str | None = None,
    actor_user_id: str | None = None,
    actor_user_name: str | None = None,
    actor_user_level: int | None = None,
    actor_ip: str | None = None,
    actor_user_agent: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Create an empty shop (``pfShopControl`` + ``shopInfo``).

    ``contact1`` is required because it is NOT NULL in ``pfShopControl``.
    A random ``shopId`` in ``shop`` + 28 chars format is generated.
    """
    contact1 = (contact1 or "").strip()
    if not contact1:
        raise PlatformServiceError("invalid_params", "contact1 is required")

    shop_name = (shop_name or "").strip() or DEFAULT_SHOP_NAME
    now = _utc_now()

    last_error: Exception | None = None
    for _ in range(MAX_CREATE_SHOP_ATTEMPTS):
        shop_id = generate_shop_id()
        async with pool.acquire() as conn:
            await set_session_timezone(conn)
            await conn.begin()
            try:
                async with conn.cursor(aiomysql.DictCursor) as cur:
                    await cur.execute(
                        """
                        INSERT INTO pfShopControl
                          (shopId, shopName, bossName, bossTel, contact1, contact2,
                           isActive, createdAt, updatedAt)
                        VALUES (%s, %s, %s, %s, %s, %s, 1, %s, %s)
                        """,
                        (shop_id, shop_name, boss_name, boss_tel, contact1, contact2, now, now),
                    )
                    await cur.execute(
                        """
                        INSERT INTO shopInfo (shopId, shopName, isActive, createdAt, updatedAt)
                        VALUES (%s, %s, 1, %s, %s)
                        """,
                        (shop_id, shop_name, now, now),
                    )
                await conn.commit()
            except aiomysql.IntegrityError as exc:
                await conn.rollback()
                last_error = exc
                # 1062 = duplicate shopId; regenerate and retry.
                if exc.args and exc.args[0] == 1062:
                    continue
                raise
            except BaseException:
                await conn.rollback()
                raise

        # Audit log
        if actor_user_id:
            await audit_service.log_audit(
                pool,
                actor_user_id=actor_user_id,
                actor_user_name=actor_user_name or "",
                actor_user_level=actor_user_level or 0,
                actor_ip=actor_ip,
                actor_user_agent=actor_user_agent,
                target_type="shop",
                target_id=shop_id,
                target_name=shop_name,
                action="create",
                old_values=None,
                new_values={
                    "shopId": shop_id,
                    "shopName": shop_name,
                    "contact1": contact1,
                    "bossName": boss_name,
                    "bossTel": boss_tel,
                    "contact2": contact2,
                },
                request_id=request_id,
            )

        return {
            "shopId": shop_id,
            "shopName": shop_name,
            "contact1": contact1,
            "bossName": boss_name,
            "bossTel": boss_tel,
            "contact2": contact2,
            "isActive": 1,
            "createdAt": now,
        }

    raise PlatformServiceError("shop_id_generation_failed", repr(last_error))


async def list_shops(
    pool: aiomysql.Pool,
    *,
    include_deleted: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List shops; deleted shops are hidden unless ``include_deleted``."""
    where = "" if include_deleted else "WHERE c.isActive = 1"
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                f"""
                SELECT c.shopId, c.shopName, c.bossName, c.bossTel,
                       c.contact1, c.contact2, c.isActive, c.deletedAt,
                       c.createdAt, c.updatedAt,
                       s.shopName AS infoShopName, s.tel, s.addr
                FROM pfShopControl c
                LEFT JOIN shopInfo s ON s.shopId = c.shopId
                {where}
                ORDER BY c.createdAt DESC, c.id DESC
                LIMIT %s OFFSET %s
                """,
                (limit, offset),
            )
            return [dict(row) for row in await cur.fetchall()]


async def get_shop(pool: aiomysql.Pool, shop_id: str) -> dict[str, Any] | None:
    shop_id = (shop_id or "").strip()
    if not shop_id:
        return None
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """
                SELECT c.shopId, c.shopName, c.bossName, c.bossTel,
                       c.contact1, c.contact2, c.isActive, c.deletedAt,
                       c.createdAt, c.updatedAt,
                       s.shopName AS infoShopName, s.tel, s.addr
                FROM pfShopControl c
                LEFT JOIN shopInfo s ON s.shopId = c.shopId
                WHERE c.shopId = %s
                """,
                (shop_id,),
            )
            row = await cur.fetchone()
            return dict(row) if row else None


async def soft_delete_shop(pool: aiomysql.Pool, shop_id: str) -> dict[str, Any]:
    """Mark a shop as deleted (``isActive=0``, ``deletedAt=now``)."""
    shop_id = (shop_id or "").strip()
    if not shop_id:
        raise PlatformServiceError("shop_not_found")
    now = _utc_now()
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """
                UPDATE pfShopControl
                SET isActive = 0, deletedAt = %s, updatedAt = %s
                WHERE shopId = %s AND deletedAt IS NULL
                """,
                (now, now, shop_id),
            )
            if cur.rowcount == 0:
                raise PlatformServiceError("shop_not_found")
    return {"shopId": shop_id, "isActive": 0, "deletedAt": now}


# ---------------------------------------------------------------------------
# Managers
# ---------------------------------------------------------------------------


async def _ensure_shop_role(cur: Any, shop_id: str, role_id: str) -> None:
    await cur.execute(
        "SELECT shopId FROM pfShopControl WHERE shopId = %s AND isActive = 1",
        (shop_id,),
    )
    if not await cur.fetchone():
        raise PlatformServiceError("shop_not_found")

    await cur.execute(
        "SELECT roleId FROM pfShopRole WHERE roleId = %s AND isActive = 1",
        (role_id,),
    )
    if not await cur.fetchone():
        raise PlatformServiceError("role_not_found")


async def _ensure_shop_user(cur: Any, line_id: str) -> dict[str, Any]:
    """Ensure a ``shopUserInfo`` row exists and return its identity pointer."""
    await cur.execute(
        "INSERT IGNORE INTO shopUserInfo (lineId, defaultRole, isActive) "
        "VALUES (%s, 'guest', 1)",
        (line_id,),
    )
    await cur.execute(
        "SELECT id, defaultShop, defaultRole FROM shopUserInfo "
        "WHERE lineId = %s FOR UPDATE",
        (line_id,),
    )
    row = await cur.fetchone()
    if not row:
        raise PlatformServiceError("user_create_failed")
    return dict(row)


async def _link_user_role(
    cur: Any,
    shop_user_id: int,
    shop_id: str,
    role_id: str,
    *,
    set_default: bool,
) -> None:
    await cur.execute(
        """
        INSERT INTO userShop (shopUserId, shopId, roleId, isActive)
        VALUES (%s, %s, %s, 1)
        ON DUPLICATE KEY UPDATE roleId = VALUES(roleId), isActive = 1
        """,
        (shop_user_id, shop_id, role_id),
    )
    if set_default:
        await cur.execute(
            """
            UPDATE shopUserInfo
            SET defaultShop = %s, defaultRole = %s
            WHERE id = %s AND defaultShop IS NULL AND defaultRole IS NULL
            """,
            (shop_id, role_id, shop_user_id),
        )


async def assign_shop_manager(
    pool: aiomysql.Pool,
    shop_id: str,
    line_id: str,
    role_id: str = "manager",
    *,
    actor_user_id: str | None = None,
    actor_user_name: str | None = None,
    actor_user_level: int | None = None,
    actor_ip: str | None = None,
    actor_user_agent: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Assign ``line_id`` a role (default manager) at a shop."""
    shop_id = (shop_id or "").strip()
    line_id = (line_id or "").strip()
    role_id = (role_id or "").strip()
    if not shop_id or not line_id or not role_id:
        raise PlatformServiceError("invalid_params")

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await _ensure_shop_role(cur, shop_id, role_id)
                user = await _ensure_shop_user(cur, line_id)
                await _link_user_role(
                    cur,
                    user["id"],
                    shop_id,
                    role_id,
                    set_default=user["defaultShop"] is None and user["defaultRole"] is None,
                )
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    # Audit log
    if actor_user_id:
        await audit_service.log_manager_assign(
            pool,
            actor_user_id=actor_user_id,
            actor_user_name=actor_user_name or "",
            actor_user_level=actor_user_level or 0,
            actor_ip=actor_ip,
            actor_user_agent=actor_user_agent,
            shop_id=shop_id,
            target_line_id=line_id,
            target_role_id=role_id,
            request_id=request_id,
        )

    return {"shopId": shop_id, "lineId": line_id, "roleId": role_id}


async def change_shop_manager(
    pool: aiomysql.Pool,
    shop_id: str,
    new_line_id: str,
    role_id: str = "manager",
    *,
    actor_user_id: str | None = None,
    actor_user_name: str | None = None,
    actor_user_level: int | None = None,
    actor_ip: str | None = None,
    actor_user_agent: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Replace the shop's manager(s) with ``new_line_id``."""
    shop_id = (shop_id or "").strip()
    new_line_id = (new_line_id or "").strip()
    role_id = (role_id or "").strip()
    if not shop_id or not new_line_id or not role_id:
        raise PlatformServiceError("invalid_params")

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await _ensure_shop_role(cur, shop_id, role_id)
                # Deactivate existing managers of this shop.
                await cur.execute(
                    "UPDATE userShop SET isActive = 0 "
                    "WHERE shopId = %s AND roleId = 'manager'",
                    (shop_id,),
                )
                user = await _ensure_shop_user(cur, new_line_id)
                await _link_user_role(
                    cur,
                    user["id"],
                    shop_id,
                    role_id,
                    set_default=user["defaultShop"] is None and user["defaultRole"] is None,
                )
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    # Audit log
    if actor_user_id:
        await audit_service.log_manager_assign(
            pool,
            actor_user_id=actor_user_id,
            actor_user_name=actor_user_name or "",
            actor_user_level=actor_user_level or 0,
            actor_ip=actor_ip,
            actor_user_agent=actor_user_agent,
            shop_id=shop_id,
            target_line_id=new_line_id,
            target_role_id=role_id,
            request_id=request_id,
        )

    return {"shopId": shop_id, "lineId": new_line_id, "roleId": role_id}


async def remove_shop_manager(
    pool: aiomysql.Pool,
    shop_id: str,
    line_id: str,
    *,
    actor_user_id: str | None = None,
    actor_user_name: str | None = None,
    actor_user_level: int | None = None,
    actor_ip: str | None = None,
    actor_user_agent: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Remove a specific manager from a shop."""
    shop_id = (shop_id or "").strip()
    line_id = (line_id or "").strip()
    if not shop_id or not line_id:
        raise PlatformServiceError("invalid_params")

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    """
                    UPDATE userShop us
                    JOIN shopUserInfo su ON su.id = us.shopUserId
                    SET us.isActive = 0
                    WHERE us.shopId = %s AND su.lineId = %s AND us.roleId = 'manager'
                    """,
                    (shop_id, line_id),
                )
                if cur.rowcount == 0:
                    raise PlatformServiceError("manager_not_found")
                # Clear a dangling default manager pointer.
                await cur.execute(
                    """
                    UPDATE shopUserInfo su
                    JOIN userShop us ON us.shopUserId = su.id
                    SET su.defaultShop = NULL, su.defaultRole = 'guest'
                    WHERE su.lineId = %s AND su.defaultShop = %s
                      AND su.defaultRole = 'manager'
                    """,
                    (line_id, shop_id),
                )
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    # Audit log
    if actor_user_id:
        await audit_service.log_manager_remove(
            pool,
            actor_user_id=actor_user_id,
            actor_user_name=actor_user_name or "",
            actor_user_level=actor_user_level or 0,
            actor_ip=actor_ip,
            actor_user_agent=actor_user_agent,
            shop_id=shop_id,
            target_line_id=line_id,
            request_id=request_id,
        )

    return {"shopId": shop_id, "lineId": line_id, "removed": True}


# ---------------------------------------------------------------------------
# Staff listing
# ---------------------------------------------------------------------------


async def list_shop_staff(
    pool: aiomysql.Pool,
    *,
    shop_id: str | None = None,
    role_id: str | None = None,
    keyword: str | None = None,
    active_only: bool = True,
    guest_only: bool = False,
    include_guests: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List staff (``shopUserInfo`` joined with ``userShop``).

    Filters: ``shop_id``, ``role_id`` and a free-text ``keyword`` matched
    against lineId / lineDispName / nickName.

    - ``guest_only=True``: 只顯示 roleId='guest' 或 defaultRole='guest' 的使用者（含未加入店家者）
    - ``include_guests=True``: 包含未加入店家的 guest 使用者（預設不包含）
    """
    conditions: list[str] = []
    params: list[Any] = []

    # Base query: start from shopUserInfo, LEFT JOIN userShop to include guests without shop
    # If guest_only, we filter on (us.roleId = 'guest' OR su.defaultRole = 'guest')
    # If include_guests=False (default), we require us.shopUserId IS NOT NULL (has userShop record)
    # If include_guests=True, we allow us.shopUserId IS NULL

    if active_only:
        conditions.append("su.isActive = 1")

    if guest_only:
        # Guest users: either have userShop with roleId='guest' OR have defaultRole='guest' without userShop
        conditions.append("(us.roleId = 'guest' OR su.defaultRole = 'guest')")
        # Don't add shop_id filter for guest_only since guests may not have a shop
    else:
        if shop_id:
            conditions.append("us.shopId = %s")
            params.append(shop_id.strip())
        if role_id:
            conditions.append("us.roleId = %s")
            params.append(role_id.strip())

    if keyword:
        kw = f"%{keyword.strip()}%"
        conditions.append(
            "(su.lineId LIKE %s OR su.lineDispName LIKE %s OR su.nickName LIKE %s)"
        )
        params.extend([kw, kw, kw])

    # If not guest_only and not include_guests, require userShop record exists
    if not guest_only and not include_guests:
        conditions.append("us.shopUserId IS NOT NULL")

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    params.extend([limit, offset])

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                f"""
                SELECT su.id AS shopUserId, su.lineId, su.lineDispName, su.nickName,
                       su.phone, su.email, su.defaultShop, su.defaultRole,
                       su.lastLoginAt, su.isActive AS userActive,
                       us.shopId, us.roleId, us.isActive AS linkActive,
                       s.shopName
                FROM shopUserInfo su
                LEFT JOIN userShop us ON us.shopUserId = su.id
                LEFT JOIN shopInfo s ON s.shopId = us.shopId
                {where}
                ORDER BY s.shopName, COALESCE(us.roleId, su.defaultRole), su.lineId
                LIMIT %s OFFSET %s
                """,
                tuple(params),
            )
            return [dict(row) for row in await cur.fetchall()]


# ---------------------------------------------------------------------------
# Roles & role auth
# ---------------------------------------------------------------------------


async def list_roles(pool: aiomysql.Pool) -> list[dict[str, Any]]:
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT roleId, roleName, description, isActive "
                "FROM pfShopRole ORDER BY id"
            )
            return [dict(row) for row in await cur.fetchall()]


async def list_role_auth(pool: aiomysql.Pool) -> list[dict[str, Any]]:
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """
                SELECT ra.roleId, ra.programName, ra.isExecute, sr.roleName
                FROM pfRoleAuth ra
                JOIN pfShopRole sr ON sr.roleId = ra.roleId
                ORDER BY ra.roleId, ra.programName
                """
            )
            return [dict(row) for row in await cur.fetchall()]


async def set_role_auth(
    pool: aiomysql.Pool,
    role_id: str,
    program_name: str,
    is_execute: int,
    *,
    actor_user_id: str | None = None,
    actor_user_name: str | None = None,
    actor_user_level: int | None = None,
    actor_ip: str | None = None,
    actor_user_agent: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    role_id = (role_id or "").strip()
    program_name = (program_name or "").strip()
    if not role_id or not program_name:
        raise PlatformServiceError("invalid_params")
    if is_execute not in (0, 1):
        raise PlatformServiceError("invalid_params")

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT roleId FROM pfShopRole WHERE roleId = %s AND isActive = 1",
                (role_id,),
            )
            if not await cur.fetchone():
                raise PlatformServiceError("role_not_found")

            await cur.execute(
                """
                INSERT INTO pfRoleAuth (roleId, programName, isExecute)
                VALUES (%s, %s, %s)
                ON DUPLICATE KEY UPDATE isExecute = VALUES(isExecute)
                """,
                (role_id, program_name, is_execute),
            )

    # Audit log
    if actor_user_id:
        await audit_service.log_role_auth_change(
            pool,
            actor_user_id=actor_user_id,
            actor_user_name=actor_user_name or "",
            actor_user_level=actor_user_level or 0,
            actor_ip=actor_ip,
            actor_user_agent=actor_user_agent,
            role_id=role_id,
            program_name=program_name,
            is_execute=is_execute,
            request_id=request_id,
        )

    return {"roleId": role_id, "programName": program_name, "isExecute": is_execute}


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


async def get_dashboard_stats(pool: aiomysql.Pool) -> dict[str, Any]:
    """Aggregate numbers for the admin dashboard."""
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """
                SELECT
                  COALESCE(SUM(isActive = 1 AND deletedAt IS NULL), 0) AS activeShops,
                  COALESCE(SUM(deletedAt IS NOT NULL), 0) AS deletedShops
                FROM pfShopControl
                """
            )
            shop_row = await cur.fetchone() or {}

            await cur.execute(
                "SELECT COUNT(*) AS c FROM shopUserInfo WHERE isActive = 1"
            )
            staff_row = await cur.fetchone() or {}

            await cur.execute(
                """
                SELECT roleId, COUNT(*) AS c
                FROM userShop
                WHERE isActive = 1
                GROUP BY roleId
                """
            )
            role_rows = await cur.fetchall()

            await cur.execute(
                """
                SELECT COUNT(*) AS c
                FROM (
                  SELECT DISTINCT us.shopId
                  FROM userShop us
                  JOIN pfShopControl c ON c.shopId = us.shopId
                  WHERE us.isActive = 1 AND us.roleId = 'manager'
                    AND c.isActive = 1 AND c.deletedAt IS NULL
                ) t
                """
            )
            with_manager_row = await cur.fetchone() or {}

            await cur.execute("SELECT roleId FROM pfShopRole ORDER BY id")
            all_role_ids = [row["roleId"] for row in await cur.fetchall()]

    active_shops = int(shop_row.get("activeShops") or 0)
    with_manager = int(with_manager_row.get("c") or 0)
    role_counts = {role_id: 0 for role_id in all_role_ids}
    for row in role_rows:
        role_counts[row["roleId"]] = int(row["c"])

    return {
        "activeShops": active_shops,
        "deletedShops": int(shop_row.get("deletedShops") or 0),
        "staffCount": int(staff_row.get("c") or 0),
        "activeLinks": sum(role_counts.values()),
        "shopsWithManager": with_manager,
        "shopsWithoutManager": max(active_shops - with_manager, 0),
        "roleCounts": role_counts,
    }


# ---------------------------------------------------------------------------
# Platform account management
# ---------------------------------------------------------------------------


async def list_platform_users(
    pool: aiomysql.Pool,
    *,
    include_inactive: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List platform manager accounts."""
    where = "" if include_inactive else "WHERE isActive = 1"
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                f"""
                SELECT id, userId, userName, lineId, lineDispName, userLevel,
                       lastLoginAt, isActive, createdAt, updatedAt
                FROM pfUserInfo
                {where}
                ORDER BY userLevel DESC, createdAt
                LIMIT %s OFFSET %s
                """,
                (limit, offset),
            )
            return [dict(row) for row in await cur.fetchall()]


async def get_platform_user(pool: aiomysql.Pool, user_id: str) -> dict[str, Any] | None:
    """Get a single platform manager by userId."""
    user_id = (user_id or "").strip()
    if not user_id:
        return None
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                """
                SELECT id, userId, userName, lineId, lineDispName, userLevel,
                       lastLoginAt, isActive, createdAt, updatedAt
                FROM pfUserInfo
                WHERE userId = %s
                """,
                (user_id,),
            )
            row = await cur.fetchone()
            return dict(row) if row else None


async def create_platform_user(
    pool: aiomysql.Pool,
    user_id: str,
    user_name: str,
    password: str,
    *,
    user_level: int = 25,
    line_id: str | None = None,
    settings,
    actor_user_id: str | None = None,
    actor_user_name: str | None = None,
    actor_user_level: int | None = None,
    actor_ip: str | None = None,
    actor_user_agent: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Create a new platform manager account."""
    from app.services.platform_auth import hash_password

    user_id = (user_id or "").strip()
    user_name = (user_name or "").strip()
    password = (password or "").strip()
    line_id = (line_id or "").strip() or None

    if not user_id or not user_name or not password:
        raise PlatformServiceError("invalid_params")
    if len(password) < 8:
        raise PlatformServiceError("password_too_short")
    if not (1 <= user_level <= 100):
        raise PlatformServiceError("invalid_user_level")

    # Check uniqueness
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT userId FROM pfUserInfo WHERE userId = %s",
                (user_id,),
            )
            if await cur.fetchone():
                raise PlatformServiceError("user_exists")
            if line_id:
                await cur.execute(
                    "SELECT userId FROM pfUserInfo WHERE lineId = %s",
                    (line_id,),
                )
                if await cur.fetchone():
                    raise PlatformServiceError("line_id_exists")

    password_hash = await hash_password(password, settings)
    now = _utc_now()

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    """
                    INSERT INTO pfUserInfo
                    (userId, userName, userPasswd, lineId, userLevel, isActive, createdAt, updatedAt)
                    VALUES (%s, %s, %s, %s, %s, 1, %s, %s)
                    """,
                    (user_id, user_name, password_hash, line_id, user_level, now, now),
                )
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    # Audit log
    if actor_user_id:
        await audit_service.log_account_create(
            pool,
            actor_user_id=actor_user_id,
            actor_user_name=actor_user_name or "",
            actor_user_level=actor_user_level or 0,
            actor_ip=actor_ip,
            actor_user_agent=actor_user_agent,
            new_account={
                "userId": user_id,
                "userName": user_name,
                "userLevel": user_level,
            },
            request_id=request_id,
        )

    return await get_platform_user(pool, user_id)


async def update_platform_user(
    pool: aiomysql.Pool,
    user_id: str,
    *,
    user_name: str | None = None,
    user_level: int | None = None,
    line_id: str | None = None,
    is_active: bool | None = None,
    actor_user_id: str | None = None,
    actor_user_name: str | None = None,
    actor_user_level: int | None = None,
    actor_ip: str | None = None,
    actor_user_agent: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Update platform manager account (partial update)."""
    user_id = (user_id or "").strip()
    if not user_id:
        raise PlatformServiceError("invalid_params")

    # Get current values for audit log
    old_user = await get_platform_user(pool, user_id)
    if not old_user:
        raise PlatformServiceError("user_not_found")

    updates: list[str] = []
    params: list[Any] = []

    new_values = {}

    if user_name is not None:
        user_name = user_name.strip()
        if not user_name:
            raise PlatformServiceError("invalid_params")
        updates.append("userName = %s")
        params.append(user_name)
        new_values["userName"] = user_name

    if user_level is not None:
        if not (1 <= user_level <= 100):
            raise PlatformServiceError("invalid_user_level")
        updates.append("userLevel = %s")
        params.append(user_level)
        new_values["userLevel"] = user_level

    if line_id is not None:
        line_id = line_id.strip() or None
        if line_id:
            # Check uniqueness
            async with pool.acquire() as conn:
                await set_session_timezone(conn)
                async with conn.cursor() as cur:
                    await cur.execute(
                        "SELECT userId FROM pfUserInfo WHERE lineId = %s AND userId != %s",
                        (line_id, user_id),
                    )
                    if await cur.fetchone():
                        raise PlatformServiceError("line_id_exists")
        updates.append("lineId = %s")
        params.append(line_id)
        new_values["lineId"] = line_id

    if is_active is not None:
        updates.append("isActive = %s")
        params.append(1 if is_active else 0)
        new_values["isActive"] = 1 if is_active else 0

    if not updates:
        return old_user

    now = _utc_now()
    updates.append("updatedAt = %s")
    params.append(now)
    params.append(user_id)

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    f"UPDATE pfUserInfo SET {', '.join(updates)} WHERE userId = %s",
                    tuple(params),
                )
                if cur.rowcount == 0:
                    raise PlatformServiceError("user_not_found")
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    # Audit log
    if actor_user_id:
        # Prepare old values for changed fields only
        old_values = {}
        for key in new_values:
            old_values[key] = old_user.get(key)

        await audit_service.log_account_update(
            pool,
            actor_user_id=actor_user_id,
            actor_user_name=actor_user_name or "",
            actor_user_level=actor_user_level or 0,
            actor_ip=actor_ip,
            actor_user_agent=actor_user_agent,
            target_user_id=user_id,
            target_user_name=old_user.get("userName", ""),
            old_values=old_values,
            new_values=new_values,
            request_id=request_id,
        )

    return await get_platform_user(pool, user_id)


async def delete_platform_user(
    pool: aiomysql.Pool,
    user_id: str,
    *,
    actor_user_id: str | None = None,
    actor_user_name: str | None = None,
    actor_user_level: int | None = None,
    actor_ip: str | None = None,
    actor_user_agent: str | None = None,
    request_id: str | None = None,
) -> None:
    """Soft delete (deactivate) a platform manager account."""
    user_id = (user_id or "").strip()
    if not user_id:
        raise PlatformServiceError("invalid_params")

    # Get user for audit log
    old_user = await get_platform_user(pool, user_id)
    if not old_user:
        raise PlatformServiceError("user_not_found")

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE pfUserInfo SET isActive = 0, updatedAt = %s WHERE userId = %s",
                    (_utc_now(), user_id),
                )
                if cur.rowcount == 0:
                    raise PlatformServiceError("user_not_found")
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    # Audit log
    if actor_user_id:
        await audit_service.log_account_deactivate(
            pool,
            actor_user_id=actor_user_id,
            actor_user_name=actor_user_name or "",
            actor_user_level=actor_user_level or 0,
            actor_ip=actor_ip,
            actor_user_agent=actor_user_agent,
            target_user_id=user_id,
            target_user_name=old_user.get("userName", ""),
            request_id=request_id,
        )


async def reset_platform_user_password(
    pool: aiomysql.Pool,
    user_id: str,
    new_password: str,
    settings,
    *,
    actor_user_id: str | None = None,
    actor_user_name: str | None = None,
    actor_user_level: int | None = None,
    actor_ip: str | None = None,
    actor_user_agent: str | None = None,
    request_id: str | None = None,
) -> None:
    """Admin reset password (no old password required)."""
    from app.services.platform_auth import hash_password

    user_id = (user_id or "").strip()
    new_password = (new_password or "").strip()
    if not user_id or not new_password:
        raise PlatformServiceError("invalid_params")
    if len(new_password) < 8:
        raise PlatformServiceError("password_too_short")

    password_hash = await hash_password(new_password, settings)

    # Get user for audit log
    old_user = await get_platform_user(pool, user_id)
    if not old_user:
        raise PlatformServiceError("user_not_found")

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor() as cur:
                await cur.execute(
                    "UPDATE pfUserInfo SET userPasswd = %s, updatedAt = %s WHERE userId = %s",
                    (password_hash, _utc_now(), user_id),
                )
                if cur.rowcount == 0:
                    raise PlatformServiceError("user_not_found")
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    # Audit log
    if actor_user_id:
        await audit_service.log_account_password_reset(
            pool,
            actor_user_id=actor_user_id,
            actor_user_name=actor_user_name or "",
            actor_user_level=actor_user_level or 0,
            actor_ip=actor_ip,
            actor_user_agent=actor_user_agent,
            target_user_id=user_id,
            target_user_name=old_user.get("userName", ""),
            request_id=request_id,
        )


async def count_super_admins(pool: aiomysql.Pool) -> int:
    """Count active users with userLevel = 100."""
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT COUNT(*) FROM pfUserInfo WHERE userLevel = 100 AND isActive = 1"
            )
            row = await cur.fetchone()
            return row[0] if row else 0

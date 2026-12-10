"""Guest invitation service (Phase 3).

State machine for ``shopGuestInvite``::

    awaiting_guest --(guest submits code)--> submitted
    submitted      --(owner approves)------> approved
    submitted      --(owner rejects)-------> rejected

Every function takes an ``aiomysql`` pool.  Connections are switched to UTC
before use because MySQL ``DATETIME`` values in ``osr_DB`` are stored as UTC.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

import aiomysql

from app.mysql import set_session_timezone

INVITE_STATE_AWAITING = "awaiting_guest"
INVITE_STATE_SUBMITTED = "submitted"
INVITE_STATE_APPROVED = "approved"
INVITE_STATE_REJECTED = "rejected"

# Confusing characters (0/O/1/I) are intentionally excluded.
INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

DEFAULT_TTL_DAYS = 7
DEFAULT_CODE_LENGTH = 8
MAX_NICKNAME_LENGTH = 64
MAX_DESCRIPTION_LENGTH = 255


class InviteError(RuntimeError):
    """Domain error with a stable machine-readable ``code``."""

    def __init__(self, code: str, message: str | None = None) -> None:
        self.code = code
        super().__init__(message or code)


def _utc_now() -> datetime:
    # MySQL DATETIME columns store UTC naive values.
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _clean_code(code: str) -> str:
    return (code or "").strip().upper()


def _clean_optional_text(value: str | None, max_length: int) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    return value[:max_length]


def generate_invite_code(length: int = DEFAULT_CODE_LENGTH) -> str:
    length = max(4, min(int(length or DEFAULT_CODE_LENGTH), 32))
    return "".join(secrets.choice(INVITE_ALPHABET) for _ in range(length))


async def _is_manager(cur: Any, line_id: str, shop_id: str) -> bool:
    await cur.execute(
        """
        SELECT 1
        FROM userShop us
        JOIN shopUserInfo su ON su.id = us.shopUserId
        WHERE su.lineId = %s AND us.shopId = %s AND us.roleId = 'manager' AND us.isActive = 1
        LIMIT 1
        """,
        (line_id, shop_id),
    )
    if await cur.fetchone():
        return True
    await cur.execute(
        """
        SELECT 1 FROM shopUserInfo
        WHERE lineId = %s AND defaultShop = %s AND defaultRole = 'manager' AND isActive = 1
        LIMIT 1
        """,
        (line_id, shop_id),
    )
    return await cur.fetchone() is not None


async def _manager_shop_ids(cur: Any, line_id: str) -> list[str]:
    await cur.execute(
        """
        SELECT us.shopId
        FROM userShop us
        JOIN shopUserInfo su ON su.id = us.shopUserId
        WHERE su.lineId = %s AND us.roleId = 'manager' AND us.isActive = 1
        UNION
        SELECT defaultShop
        FROM shopUserInfo
        WHERE lineId = %s AND defaultRole = 'manager' AND defaultShop IS NOT NULL AND isActive = 1
        """,
        (line_id, line_id),
    )
    return [row["shopId"] for row in await cur.fetchall()]


def _in_clause(values: Iterable[str]) -> tuple[str, tuple[str, ...]]:
    values = tuple(values)
    placeholders = ", ".join(["%s"] * len(values))
    return placeholders, values


async def create_invite(
    pool: aiomysql.Pool,
    inviter_line_id: str,
    shop_id: str,
    requested_role_id: str,
    *,
    ttl_days: int | None = None,
    code_length: int | None = None,
) -> dict[str, Any]:
    """Create an invitation code for a shop.

    ``requested_role_id`` is the role the owner picked when creating the code;
    it is only a suggestion and can be changed at approval time.
    """
    shop_id = (shop_id or "").strip()
    requested_role_id = (requested_role_id or "").strip()
    if not shop_id:
        raise InviteError("shop_not_found", "shopId is required")
    if not requested_role_id:
        raise InviteError("role_not_found", "roleId is required")

    ttl_days = DEFAULT_TTL_DAYS if ttl_days is None else int(ttl_days)
    if ttl_days <= 0:
        raise InviteError("invalid_ttl", "ttl_days must be positive")
    code_length = DEFAULT_CODE_LENGTH if code_length is None else int(code_length)

    now = _utc_now()
    expired_at = now + timedelta(days=ttl_days)

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                "SELECT c.shopId, s.shopName FROM pfShopControl c "
                "LEFT JOIN shopInfo s ON s.shopId = c.shopId "
                "WHERE c.shopId = %s AND c.isActive = 1",
                (shop_id,),
            )
            shop = await cur.fetchone()
            if not shop:
                raise InviteError("shop_not_found")

            await cur.execute(
                "SELECT roleId FROM pfShopRole WHERE roleId = %s AND isActive = 1",
                (requested_role_id,),
            )
            if not await cur.fetchone():
                raise InviteError("role_not_found")

            if not await _is_manager(cur, inviter_line_id, shop_id):
                raise InviteError("forbidden")

            last_error: Exception | None = None
            for _ in range(5):
                code = generate_invite_code(code_length)
                try:
                    await cur.execute(
                        """
                        INSERT INTO shopGuestInvite
                          (shopId, inviterLineId, inviteCode, expiredAt, state, requestedRoleId)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (shop_id, inviter_line_id, code, expired_at, INVITE_STATE_AWAITING, requested_role_id),
                    )
                except aiomysql.IntegrityError as exc:
                    last_error = exc
                    # 1062 = duplicate inviteCode; retry with a new code.
                    if exc.args and exc.args[0] == 1062:
                        continue
                    raise
                else:
                    return {
                        "id": cur.lastrowid,
                        "shopId": shop_id,
                        "shopName": shop.get("shopName"),
                        "inviteCode": code,
                        "requestedRoleId": requested_role_id,
                        "state": INVITE_STATE_AWAITING,
                        "expiredAt": expired_at,
                        "createdAt": now,
                    }
            raise InviteError("code_generation_failed", repr(last_error))


async def submit_invite(
    pool: aiomysql.Pool,
    guest_line_id: str,
    code: str,
    nickname: str | None,
    description: str | None,
) -> dict[str, Any]:
    """Attach a guest submission to an existing invitation code."""
    cleaned = _clean_code(code)
    if len(cleaned) < 4 or not cleaned.isalnum():
        raise InviteError("invite_not_found")

    nickname = _clean_optional_text(nickname, MAX_NICKNAME_LENGTH)
    description = _clean_optional_text(description, MAX_DESCRIPTION_LENGTH)

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    "SELECT id, shopId, inviteCode, state, expiredAt, requestedRoleId "
                    "FROM shopGuestInvite WHERE inviteCode = %s FOR UPDATE",
                    (cleaned,),
                )
                invite = await cur.fetchone()
                if not invite:
                    raise InviteError("invite_not_found")
                if invite["state"] != INVITE_STATE_AWAITING:
                    raise InviteError("invite_used")
                now = _utc_now()
                if invite["expiredAt"] <= now:
                    raise InviteError("invite_expired")

                # Ensure the guest exists in shopUserInfo (idempotent).
                await cur.execute(
                    """
                    INSERT INTO shopUserInfo (lineId, defaultRole, lastLoginAt, isActive)
                    VALUES (%s, 'guest', %s, 1)
                    ON DUPLICATE KEY UPDATE lastLoginAt = VALUES(lastLoginAt)
                    """,
                    (guest_line_id, now),
                )

                await cur.execute(
                    """
                    UPDATE shopGuestInvite
                    SET guestLineId = %s,
                        guestNickName = %s,
                        guestDescription = %s,
                        state = %s,
                        submittedAt = %s
                    WHERE id = %s
                    """,
                    (
                        guest_line_id,
                        nickname,
                        description,
                        INVITE_STATE_SUBMITTED,
                        now,
                        invite["id"],
                    ),
                )

                await cur.execute(
                    "SELECT shopName FROM shopInfo WHERE shopId = %s",
                    (invite["shopId"],),
                )
                shop = await cur.fetchone()
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    return {
        "inviteId": invite["id"],
        "shopId": invite["shopId"],
        "shopName": (shop or {}).get("shopName"),
        "inviteCode": invite["inviteCode"],
        "requestedRoleId": invite["requestedRoleId"],
        "guestLineId": guest_line_id,
        "guestNickName": nickname,
        "guestDescription": description,
        "state": INVITE_STATE_SUBMITTED,
        "submittedAt": now,
    }


async def list_pending_for_owner(pool: aiomysql.Pool, owner_line_id: str) -> list[dict[str, Any]]:
    """Return submitted invitations for every shop the owner manages."""
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            shop_ids = await _manager_shop_ids(cur, owner_line_id)
            if not shop_ids:
                return []
            placeholders, params = _in_clause(shop_ids)
            await cur.execute(
                f"""
                SELECT i.id, i.shopId, s.shopName, i.inviteCode,
                       i.guestLineId, i.guestNickName, i.guestDescription,
                       i.requestedRoleId, i.submittedAt, i.expiredAt
                FROM shopGuestInvite i
                LEFT JOIN shopInfo s ON s.shopId = i.shopId
                WHERE i.shopId IN ({placeholders}) AND i.state = %s
                ORDER BY i.submittedAt ASC, i.id ASC
                """,
                (*params, INVITE_STATE_SUBMITTED),
            )
            return [dict(row) for row in await cur.fetchall()]


async def list_codes_for_owner(pool: aiomysql.Pool, owner_line_id: str) -> list[dict[str, Any]]:
    """Return unexpired invitation codes that guests have not submitted yet."""
    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        async with conn.cursor(aiomysql.DictCursor) as cur:
            shop_ids = await _manager_shop_ids(cur, owner_line_id)
            if not shop_ids:
                return []
            placeholders, params = _in_clause(shop_ids)
            await cur.execute(
                f"""
                SELECT i.id, i.shopId, s.shopName, i.inviteCode,
                       i.requestedRoleId, i.expiredAt, i.createdAt
                FROM shopGuestInvite i
                LEFT JOIN shopInfo s ON s.shopId = i.shopId
                WHERE i.shopId IN ({placeholders})
                  AND i.state = %s
                  AND i.expiredAt > UTC_TIMESTAMP()
                ORDER BY i.createdAt DESC, i.id DESC
                """,
                (*params, INVITE_STATE_AWAITING),
            )
            return [dict(row) for row in await cur.fetchall()]


async def _load_invite_for_review(
    cur: Any,
    owner_line_id: str,
    invite_id: int,
) -> dict[str, Any]:
    await cur.execute(
        "SELECT * FROM shopGuestInvite WHERE id = %s FOR UPDATE",
        (invite_id,),
    )
    invite = await cur.fetchone()
    if not invite:
        raise InviteError("invite_not_found")
    if not await _is_manager(cur, owner_line_id, invite["shopId"]):
        raise InviteError("forbidden")
    if invite["state"] != INVITE_STATE_SUBMITTED:
        raise InviteError("invalid_state")
    return dict(invite)


async def approve_invite(
    pool: aiomysql.Pool,
    owner_line_id: str,
    invite_id: int,
    role_id: str,
) -> dict[str, Any]:
    """Approve a submitted invitation and link the guest to the shop.

    The owner may choose a final ``role_id`` that differs from the one
    requested when the code was created.  Existing ``shopUserInfo.nickName``
    values are never overwritten.
    """
    role_id = (role_id or "").strip()
    if not role_id:
        raise InviteError("role_not_found")

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                invite = await _load_invite_for_review(cur, owner_line_id, invite_id)

                await cur.execute(
                    "SELECT roleId FROM pfShopRole WHERE roleId = %s AND isActive = 1",
                    (role_id,),
                )
                if not await cur.fetchone():
                    raise InviteError("role_not_found")

                await cur.execute(
                    "SELECT id, nickName, defaultShop, defaultRole "
                    "FROM shopUserInfo WHERE lineId = %s FOR UPDATE",
                    (invite["guestLineId"],),
                )
                guest = await cur.fetchone()
                if not guest:
                    raise InviteError("guest_not_found")

                await cur.execute(
                    """
                    INSERT INTO userShop (shopUserId, shopId, roleId, isActive)
                    VALUES (%s, %s, %s, 1)
                    ON DUPLICATE KEY UPDATE roleId = VALUES(roleId), isActive = 1
                    """,
                    (guest["id"], invite["shopId"], role_id),
                )

                default_shop_set = False
                if guest["defaultShop"] is None and guest["defaultRole"] is None:
                    # Rule 8b: only set the pointer on the first shop join.
                    await cur.execute(
                        """
                        UPDATE shopUserInfo
                        SET defaultShop = %s,
                            defaultRole = %s,
                            nickName = COALESCE(nickName, %s)
                        WHERE id = %s
                        """,
                        (invite["shopId"], role_id, invite["guestNickName"], guest["id"]),
                    )
                    default_shop_set = True
                elif guest["nickName"] is None and invite["guestNickName"]:
                    await cur.execute(
                        "UPDATE shopUserInfo SET nickName = %s WHERE id = %s",
                        (invite["guestNickName"], guest["id"]),
                    )

                now = _utc_now()
                await cur.execute(
                    """
                    UPDATE shopGuestInvite
                    SET state = %s, roleId = %s, reviewedAt = %s,
                        reviewedByLineId = %s, reviewNote = NULL
                    WHERE id = %s
                    """,
                    (INVITE_STATE_APPROVED, role_id, now, owner_line_id, invite_id),
                )
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    return {
        "inviteId": invite["id"],
        "shopId": invite["shopId"],
        "guestLineId": invite["guestLineId"],
        "roleId": role_id,
        "requestedRoleId": invite["requestedRoleId"],
        "defaultShopSet": default_shop_set,
        "state": INVITE_STATE_APPROVED,
        "reviewedAt": now,
    }


async def reject_invite(
    pool: aiomysql.Pool,
    owner_line_id: str,
    invite_id: int,
    reason: str | None = None,
) -> dict[str, Any]:
    reason = _clean_optional_text(reason, MAX_DESCRIPTION_LENGTH)

    async with pool.acquire() as conn:
        await set_session_timezone(conn)
        await conn.begin()
        try:
            async with conn.cursor(aiomysql.DictCursor) as cur:
                invite = await _load_invite_for_review(cur, owner_line_id, invite_id)
                now = _utc_now()
                await cur.execute(
                    """
                    UPDATE shopGuestInvite
                    SET state = %s, reviewedAt = %s, reviewedByLineId = %s, reviewNote = %s
                    WHERE id = %s
                    """,
                    (INVITE_STATE_REJECTED, now, owner_line_id, reason, invite_id),
                )
            await conn.commit()
        except BaseException:
            await conn.rollback()
            raise

    return {
        "inviteId": invite["id"],
        "shopId": invite["shopId"],
        "guestLineId": invite["guestLineId"],
        "state": INVITE_STATE_REJECTED,
        "reviewNote": reason,
        "reviewedAt": now,
    }

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.services import invite_service


class _Acquire:
    def __init__(self, conn: "ScriptedConnection") -> None:
        self._conn = conn

    async def __aenter__(self) -> "ScriptedConnection":
        return self._conn

    async def __aexit__(self, *exc_info) -> bool:
        return False


class ScriptedCursor:
    def __init__(self, script: list, lastrowid: int = 1) -> None:
        self.script = list(script)
        self.lastrowid = lastrowid
        self.executed: list[tuple[str, tuple | None]] = []
        self.current = None

    async def execute(self, sql: str, params: tuple | None = None) -> None:
        self.executed.append((sql, params))
        self.current = self.script.pop(0) if self.script else None

    async def fetchone(self):
        if isinstance(self.current, list):
            return self.current[0] if self.current else None
        return self.current

    async def fetchall(self):
        if isinstance(self.current, list):
            return self.current
        return [] if self.current is None else [self.current]

    async def close(self) -> None:
        return None

    async def __aenter__(self) -> "ScriptedCursor":
        return self

    async def __aexit__(self, *exc_info) -> bool:
        return False


class ScriptedConnection:
    def __init__(self, cursor: ScriptedCursor) -> None:
        self._cursor = cursor
        self.begins = 0
        self.commits = 0
        self.rollbacks = 0

    def cursor(self, *args, **kwargs) -> ScriptedCursor:
        return self._cursor

    async def begin(self) -> None:
        self.begins += 1

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        self.rollbacks += 1


class ScriptedPool:
    def __init__(self, script: list, lastrowid: int = 1) -> None:
        self.cursor = ScriptedCursor(script, lastrowid=lastrowid)
        self.conn = ScriptedConnection(self.cursor)

    def acquire(self) -> _Acquire:
        return _Acquire(self.conn)

    @property
    def executed(self) -> list[tuple[str, tuple | None]]:
        return self.cursor.executed


def _shops_sql(pool: ScriptedPool) -> list[str]:
    return [sql for sql, _ in pool.executed]


async def test_generate_invite_code_excludes_confusing_characters() -> None:
    allowed = set(invite_service.INVITE_ALPHABET)
    assert not ({"0", "O", "1", "I"} & allowed)

    for _ in range(200):
        code = invite_service.generate_invite_code(8)
        assert len(code) == 8
        assert set(code) <= allowed


async def test_create_invite_success() -> None:
    pool = ScriptedPool(
        [
            {"shopId": "shop1", "shopName": "One"},
            {"roleId": "FOH"},
            {"ok": 1},
        ],
        lastrowid=42,
    )

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        result = await invite_service.create_invite(
            pool, "Uowner", "shop1", "FOH", ttl_days=3, code_length=6
        )

    assert result["id"] == 42
    assert result["shopId"] == "shop1"
    assert result["requestedRoleId"] == "FOH"
    assert result["state"] == invite_service.INVITE_STATE_AWAITING
    assert len(result["inviteCode"]) == 6
    insert_sql, insert_params = pool.executed[-1]
    assert "INSERT INTO shopGuestInvite" in insert_sql
    assert insert_params[0] == "shop1"
    assert insert_params[1] == "Uowner"
    assert insert_params[5] == "FOH"


async def test_create_invite_forbidden_for_non_manager() -> None:
    pool = ScriptedPool(
        [
            {"shopId": "shop1", "shopName": "One"},
            {"roleId": "FOH"},
            None,
            None,
        ]
    )

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        with pytest.raises(invite_service.InviteError) as exc_info:
            await invite_service.create_invite(pool, "Ustranger", "shop1", "FOH")

    assert exc_info.value.code == "forbidden"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _invite_row(**overrides) -> dict:
    now = _utc_now()
    row = {
        "id": 7,
        "shopId": "shop1",
        "inviterLineId": "Uowner",
        "inviteCode": "ABCD2345",
        "expiredAt": now + timedelta(days=1),
        "guestLineId": None,
        "guestNickName": None,
        "guestDescription": None,
        "state": invite_service.INVITE_STATE_AWAITING,
        "requestedRoleId": "FOH",
        "roleId": None,
    }
    row.update(overrides)
    return row


async def test_submit_invite_success() -> None:
    pool = ScriptedPool(
        [
            _invite_row(),
            None,
            None,
            {"shopName": "One"},
        ]
    )

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        result = await invite_service.submit_invite(
            pool, "Uguest", " abcd2345 ", "小明", "我想加入"
        )

    assert result["inviteId"] == 7
    assert result["shopName"] == "One"
    assert result["state"] == invite_service.INVITE_STATE_SUBMITTED
    assert pool.conn.commits == 1
    assert pool.conn.rollbacks == 0
    update_sql, update_params = pool.executed[2]
    assert "UPDATE shopGuestInvite" in update_sql
    assert update_params[:3] == ("Uguest", "小明", "我想加入")


async def test_submit_invite_expired_rolls_back() -> None:
    pool = ScriptedPool(
        [_invite_row(expiredAt=_utc_now() - timedelta(minutes=1))]
    )

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        with pytest.raises(invite_service.InviteError) as exc_info:
            await invite_service.submit_invite(pool, "Uguest", "ABCD2345", None, None)

    assert exc_info.value.code == "invite_expired"
    assert pool.conn.rollbacks == 1


async def test_submit_invite_already_used() -> None:
    pool = ScriptedPool([_invite_row(state=invite_service.INVITE_STATE_SUBMITTED)])

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        with pytest.raises(invite_service.InviteError) as exc_info:
            await invite_service.submit_invite(pool, "Uguest", "ABCD2345", None, None)

    assert exc_info.value.code == "invite_used"


async def test_approve_invite_first_join_sets_defaults_and_nickname() -> None:
    pool = ScriptedPool(
        [
            _invite_row(
                state=invite_service.INVITE_STATE_SUBMITTED,
                guestLineId="Uguest",
                guestNickName="小明",
            ),
            {"ok": 1},
            {"roleId": "cashier"},
            {"id": 3, "nickName": None, "defaultShop": None, "defaultRole": None},
            None,
            None,
            None,
        ]
    )

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        result = await invite_service.approve_invite(pool, "Uowner", 7, "cashier")

    assert result["state"] == invite_service.INVITE_STATE_APPROVED
    assert result["roleId"] == "cashier"
    assert result["defaultShopSet"] is True
    assert pool.conn.commits == 1

    user_shop_sql, user_shop_params = pool.executed[4]
    assert "INSERT INTO userShop" in user_shop_sql
    assert user_shop_params == (3, "shop1", "cashier")

    profile_sql, profile_params = pool.executed[5]
    assert "UPDATE shopUserInfo" in profile_sql
    assert profile_params == ("shop1", "cashier", "小明", 3)


async def test_approve_invite_keeps_existing_nickname_and_default_shop() -> None:
    pool = ScriptedPool(
        [
            _invite_row(
                state=invite_service.INVITE_STATE_SUBMITTED,
                guestLineId="Uguest",
                guestNickName="小明",
            ),
            {"ok": 1},
            {"roleId": "FOH"},
            {"id": 3, "nickName": "Old", "defaultShop": "shop0", "defaultRole": "FOH"},
            None,
            None,
        ]
    )

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        result = await invite_service.approve_invite(pool, "Uowner", 7, "FOH")

    assert result["defaultShopSet"] is False
    assert pool.conn.commits == 1
    # No UPDATE shopUserInfo should be issued when the nickname already exists
    # and the default pointer is set.
    assert not any("UPDATE shopUserInfo" in sql for sql in _shops_sql(pool))


async def test_approve_invite_rejects_non_manager() -> None:
    pool = ScriptedPool(
        [
            _invite_row(state=invite_service.INVITE_STATE_SUBMITTED, guestLineId="Uguest"),
            None,
            None,
        ]
    )

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        with pytest.raises(invite_service.InviteError) as exc_info:
            await invite_service.approve_invite(pool, "Ustranger", 7, "FOH")

    assert exc_info.value.code == "forbidden"
    assert pool.conn.rollbacks == 1


async def test_reject_invite_success() -> None:
    pool = ScriptedPool(
        [
            _invite_row(state=invite_service.INVITE_STATE_SUBMITTED, guestLineId="Uguest"),
            {"ok": 1},
            None,
        ]
    )

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        result = await invite_service.reject_invite(pool, "Uowner", 7, "資料不完整")

    assert result["state"] == invite_service.INVITE_STATE_REJECTED
    assert result["reviewNote"] == "資料不完整"
    assert pool.conn.commits == 1


async def test_list_pending_returns_empty_for_non_manager() -> None:
    pool = ScriptedPool([[]])

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        result = await invite_service.list_pending_for_owner(pool, "Ustranger")

    assert result == []
    assert len(pool.executed) == 1


async def test_list_pending_returns_submitted_invites() -> None:
    pool = ScriptedPool(
        [
            [{"shopId": "shop1"}, {"shopId": "shop2"}],
            [
                {
                    "id": 7,
                    "shopId": "shop1",
                    "shopName": "One",
                    "inviteCode": "ABCD2345",
                    "guestLineId": "Uguest",
                    "guestNickName": "小明",
                    "guestDescription": "hi",
                    "requestedRoleId": "FOH",
                    "submittedAt": _utc_now(),
                    "expiredAt": _utc_now() + timedelta(days=1),
                }
            ],
        ]
    )

    with patch(
        "app.services.invite_service.set_session_timezone", new_callable=AsyncMock
    ):
        result = await invite_service.list_pending_for_owner(pool, "Uowner")

    assert len(result) == 1
    assert result[0]["inviteCode"] == "ABCD2345"
    sql, params = pool.executed[1]
    assert "IN (%s, %s)" in sql
    assert params[-1] == invite_service.INVITE_STATE_SUBMITTED

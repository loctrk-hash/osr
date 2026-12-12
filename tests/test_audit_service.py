"""Tests for audit service."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.config import Settings
from app.services import audit_service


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
        return self.current

    async def fetchall():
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

    def cursor(self, *args, **kwargs) -> ScriptedCursor:
        return self._cursor


class ScriptedPool:
    def __init__(self, script: list, lastrowid: int = 1) -> None:
        self.cursor = ScriptedCursor(script, lastrowid=lastrowid)
        self.conn = ScriptedConnection(self.cursor)

    def acquire(self) -> _Acquire:
        return _Acquire(self.conn)

    @property
    def executed(self) -> list[tuple[str, tuple | None]]:
        return self.cursor.executed


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        line_channel_secret="test-secret",
        line_channel_access_token="test-token",
        redis_prefix="test:",
    )


async def test_log_audit_basic() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.mysql.set_session_timezone", new_callable=AsyncMock):
        await audit_service.log_audit(
            pool,
            actor_user_id="actor1",
            actor_user_name="Actor One",
            actor_user_level=90,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            target_type="platform_account",
            target_id="target1",
            target_name="Target User",
            action="create",
            old_values=None,
            new_values={"userName": "newuser"},
            request_id="req-123",
        )

    assert len(pool.executed) == 2
    # First call is SET time_zone
    assert pool.executed[0][0] == "SET time_zone = '+00:00'"
    sql, params = pool.executed[1]
    assert "INSERT INTO pfAuditLog" in sql
    assert params[0] == "actor1"
    assert params[1] == "Actor One"
    assert params[2] == 90
    assert params[3] == "127.0.0.1"
    assert params[4] == "test-agent"
    assert params[5] == "platform_account"
    assert params[6] == "target1"
    assert params[7] == "Target User"
    assert params[8] == "create"
    assert params[9] is None  # old_values
    assert "userName" in params[10]  # new_values JSON
    assert params[11] == "req-123"


async def test_log_account_create() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.audit_service.log_audit") as mock_log:
        await audit_service.log_account_create(
            pool,
            actor_user_id="actor1",
            actor_user_name="Actor One",
            actor_user_level=90,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            new_account={
                "userId": "newuser",
                "userName": "New User",
                "userLevel": 25,
            },
            request_id="req-123",
        )

    mock_log.assert_awaited_once()
    call_args = mock_log.await_args
    assert call_args.kwargs["action"] == "create"
    assert call_args.kwargs["target_type"] == "platform_account"
    assert call_args.kwargs["target_id"] == "newuser"
    assert call_args.kwargs["new_values"]["userName"] == "New User"


async def test_log_account_update() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.audit_service.log_audit") as mock_log:
        await audit_service.log_account_update(
            pool,
            actor_user_id="actor1",
            actor_user_name="Actor One",
            actor_user_level=90,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            target_user_id="target1",
            target_user_name="Target User",
            old_values={"userLevel": 25},
            new_values={"userLevel": 50},
            request_id="req-123",
        )

    mock_log.assert_awaited_once()
    call_args = mock_log.await_args
    assert call_args.kwargs["action"] == "update"
    assert call_args.kwargs["old_values"] == {"userLevel": 25}
    assert call_args.kwargs["new_values"] == {"userLevel": 50}


async def test_log_account_deactivate() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.audit_service.log_audit") as mock_log:
        await audit_service.log_account_deactivate(
            pool,
            actor_user_id="actor1",
            actor_user_name="Actor One",
            actor_user_level=90,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            target_user_id="target1",
            target_user_name="Target User",
            request_id="req-123",
        )

    mock_log.assert_awaited_once()
    call_args = mock_log.await_args
    assert call_args.kwargs["action"] == "deactivate"
    assert call_args.kwargs["old_values"] == {"isActive": 1}
    assert call_args.kwargs["new_values"] == {"isActive": 0}


async def test_log_account_password_reset() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.audit_service.log_audit") as mock_log:
        await audit_service.log_account_password_reset(
            pool,
            actor_user_id="actor1",
            actor_user_name="Actor One",
            actor_user_level=90,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            target_user_id="target1",
            target_user_name="Target User",
            request_id="req-123",
        )

    mock_log.assert_awaited_once()
    call_args = mock_log.await_args
    assert call_args.kwargs["action"] == "password_reset"
    assert call_args.kwargs["new_values"] == {"password_reset": True}


async def test_log_login() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.audit_service.log_audit") as mock_log:
        await audit_service.log_login(
            pool,
            actor_user_id="user1",
            actor_user_name="User One",
            actor_user_level=25,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            request_id="req-123",
        )

    mock_log.assert_awaited_once()
    call_args = mock_log.await_args
    assert call_args.kwargs["action"] == "login"
    assert call_args.kwargs["target_type"] == "platform_account"
    assert call_args.kwargs["target_id"] == "user1"


async def test_log_logout() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.audit_service.log_audit") as mock_log:
        await audit_service.log_logout(
            pool,
            actor_user_id="user1",
            actor_user_name="User One",
            actor_user_level=25,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            request_id="req-123",
        )

    mock_log.assert_awaited_once()
    call_args = mock_log.await_args
    assert call_args.kwargs["action"] == "logout"
    assert call_args.kwargs["target_type"] == "platform_account"


async def test_log_manager_assign() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.audit_service.log_audit") as mock_log:
        await audit_service.log_manager_assign(
            pool,
            actor_user_id="actor1",
            actor_user_name="Actor One",
            actor_user_level=90,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            shop_id="shop123",
            target_line_id="U123",
            target_role_id="manager",
            request_id="req-123",
        )

    mock_log.assert_awaited_once()
    call_args = mock_log.await_args
    assert call_args.kwargs["action"] == "assign_manager"
    assert call_args.kwargs["target_type"] == "shop_manager"
    assert call_args.kwargs["target_id"] == "shop123:U123"


async def test_log_manager_remove() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.audit_service.log_audit") as mock_log:
        await audit_service.log_manager_remove(
            pool,
            actor_user_id="actor1",
            actor_user_name="Actor One",
            actor_user_level=90,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            shop_id="shop123",
            target_line_id="U123",
            request_id="req-123",
        )

    mock_log.assert_awaited_once()
    call_args = mock_log.await_args
    assert call_args.kwargs["action"] == "remove_manager"
    assert call_args.kwargs["target_type"] == "shop_manager"


async def test_log_role_auth_change() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.audit_service.log_audit") as mock_log:
        await audit_service.log_role_auth_change(
            pool,
            actor_user_id="actor1",
            actor_user_name="Actor One",
            actor_user_level=90,
            actor_ip="127.0.0.1",
            actor_user_agent="test-agent",
            role_id="manager",
            program_name="edit_order",
            is_execute=1,
            request_id="req-123",
        )

    mock_log.assert_awaited_once()
    call_args = mock_log.await_args
    assert call_args.kwargs["action"] == "set_role_auth"
    assert call_args.kwargs["target_type"] == "role_auth"
    assert call_args.kwargs["new_values"]["isExecute"] == 1


async def test_log_audit_skips_when_no_actor() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    # Should not raise and should not call execute
    await audit_service.log_audit(
        pool,
        actor_user_id="",
        actor_user_name="Actor",
        actor_user_level=90,
        actor_ip="127.0.0.1",
        actor_user_agent="test-agent",
        target_type="platform_account",
        target_id="target1",
        target_name="Target",
        action="create",
        old_values=None,
        new_values={"test": "value"},
    )

    assert len(pool.executed) == 0
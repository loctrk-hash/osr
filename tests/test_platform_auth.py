from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.config import Settings
from app.services import platform_auth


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

    async def fetchall(self):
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
        platform_argon2_memory_cost=8192,
        platform_argon2_time_cost=1,
        platform_argon2_parallelism=1,
    )


def _hashed_password(password: str, settings: Settings) -> str:
    return platform_auth._get_hasher(settings).hash(password)


async def test_verify_success_updates_last_login() -> None:
    settings = _settings()
    pool = ScriptedPool(
        [
            {
                "id": 1,
                "userId": "platManager",
                "userName": "PM",
                "userPasswd": _hashed_password("platManager", settings),
                "userLevel": 100,
                "isActive": 1,
                "lastLoginAt": None,
            },
            None,  # UPDATE lastLoginAt
        ]
    )

    with patch("app.services.platform_auth.set_session_timezone", new_callable=AsyncMock):
        user = await platform_auth.verify_platform_manager(
            pool, "platManager", "platManager", settings
        )

    assert user["userId"] == "platManager"
    assert user["userLevel"] == 100
    assert user["lastLoginAt"] is not None
    assert "password" not in user
    assert "userPasswd" not in user
    assert any("UPDATE pfUserInfo SET lastLoginAt" in sql for sql, _ in pool.executed)


async def test_verify_wrong_password() -> None:
    settings = _settings()
    pool = ScriptedPool(
        [
            {
                "id": 1,
                "userId": "platManager",
                "userPasswd": _hashed_password("platManager", settings),
                "userLevel": 100,
                "isActive": 1,
            }
        ]
    )

    with patch("app.services.platform_auth.set_session_timezone", new_callable=AsyncMock):
        with pytest.raises(platform_auth.PlatformAuthError) as exc_info:
            await platform_auth.verify_platform_manager(pool, "platManager", "wrong", settings)

    assert exc_info.value.code == "invalid_credentials"


async def test_verify_unknown_user() -> None:
    settings = _settings()
    pool = ScriptedPool([None])

    with patch("app.services.platform_auth.set_session_timezone", new_callable=AsyncMock):
        with pytest.raises(platform_auth.PlatformAuthError) as exc_info:
            await platform_auth.verify_platform_manager(pool, "ghost", "x", settings)

    assert exc_info.value.code == "invalid_credentials"


async def test_verify_disabled_account() -> None:
    settings = _settings()
    pool = ScriptedPool(
        [
            {
                "id": 1,
                "userId": "platManager",
                "userPasswd": _hashed_password("platManager", settings),
                "userLevel": 100,
                "isActive": 0,
            }
        ]
    )

    with patch("app.services.platform_auth.set_session_timezone", new_callable=AsyncMock):
        with pytest.raises(platform_auth.PlatformAuthError) as exc_info:
            await platform_auth.verify_platform_manager(
                pool, "platManager", "platManager", settings
            )

    assert exc_info.value.code == "account_disabled"


async def test_verify_blank_credentials_rejected() -> None:
    settings = _settings()
    pool = ScriptedPool([])

    with pytest.raises(platform_auth.PlatformAuthError) as exc_info:
        await platform_auth.verify_platform_manager(pool, "  ", "", settings)

    assert exc_info.value.code == "invalid_credentials"


async def test_change_password_updates_hash() -> None:
    settings = _settings()
    old_hash = _hashed_password("oldpass123", settings)
    pool = ScriptedPool(
        [
            {
                "id": 1,
                "userId": "platManager",
                "userName": "PM",
                "userPasswd": old_hash,
                "userLevel": 100,
                "isActive": 1,
            },
            None,  # UPDATE lastLoginAt (from verify)
            None,  # UPDATE userPasswd
        ]
    )

    with patch("app.services.platform_auth.set_session_timezone", new_callable=AsyncMock):
        await platform_auth.change_platform_password(
            pool, "platManager", "oldpass123", "newpass456", settings
        )

    update_sql, update_params = pool.executed[-1]
    assert "UPDATE pfUserInfo SET userPasswd" in update_sql
    new_hash = update_params[0]
    assert new_hash != old_hash
    # New hash verifies the new password.
    platform_auth._get_hasher(settings).verify(new_hash, "newpass456")


async def test_change_password_wrong_old_password() -> None:
    settings = _settings()
    pool = ScriptedPool(
        [
            {
                "id": 1,
                "userId": "platManager",
                "userPasswd": _hashed_password("oldpass123", settings),
                "userLevel": 100,
                "isActive": 1,
            }
        ]
    )

    with patch("app.services.platform_auth.set_session_timezone", new_callable=AsyncMock):
        with pytest.raises(platform_auth.PlatformAuthError) as exc_info:
            await platform_auth.change_platform_password(
                pool, "platManager", "wrong", "newpass456", settings
            )

    assert exc_info.value.code == "invalid_credentials"
    assert not any("UPDATE pfUserInfo SET userPasswd" in sql for sql, _ in pool.executed)

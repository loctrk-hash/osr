"""Tests for platform accounts API."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.deps import get_current_platform_user
from app.services.platform_service import PlatformServiceError

_USER_SUPER = {
    "id": 1,
    "userId": "platManager",
    "userName": "Platform Manager",
    "userLevel": 100,
}

_USER_ADMIN = {
    "id": 2,
    "userId": "admin1",
    "userName": "Admin One",
    "userLevel": 50,
}

_USER_NORMAL = {
    "id": 3,
    "userId": "user1",
    "userName": "User One",
    "userLevel": 25,
}

_TARGET = {
    "id": 4,
    "userId": "target1",
    "userName": "Target User",
    "userLevel": 25,
    "lineId": None,
    "lineDispName": None,
    "lastLoginAt": None,
    "isActive": 1,
    "createdAt": "2026-01-01T00:00:00",
    "updatedAt": "2026-01-01T00:00:00",
}


def _mock_db_user(user_dict):
    """Create a mock DB row matching pfUserInfo schema."""
    return {
        "id": user_dict["id"],
        "userId": user_dict["userId"],
        "userName": user_dict["userName"],
        "userPasswd": "hashed",
        "lineId": user_dict.get("lineId"),
        "lineDispName": user_dict.get("lineDispName"),
        "userLevel": user_dict["userLevel"],
        "lastLoginAt": user_dict.get("lastLoginAt"),
        "isActive": user_dict.get("isActive", 1),
    }


async def test_create_account_requires_super_admin_for_level_100(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_ADMIN
    app.state.mysql_pool = object()

    with patch("app.routers.platform_accounts.platform_service.create_platform_user") as mock:
        response = await client.post(
            "/api/platform/accounts",
            json={"userId": "newsuper", "userName": "New Super", "password": "password123", "userLevel": 100},
        )
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient_level"


async def test_create_account_success(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_SUPER
    app.state.mysql_pool = object()

    with patch("app.routers.platform_accounts.platform_service.create_platform_user") as mock:
        mock.return_value = _mock_db_user({**_TARGET, "id": 5, "userId": "newuser", "userName": "New User", "userLevel": 25})
        response = await client.post(
            "/api/platform/accounts",
            json={"userId": "newuser", "userName": "New User", "password": "password123", "userLevel": 25},
        )
    assert response.status_code == 201
    assert response.json()["userId"] == "newuser"
    assert response.json()["userName"] == "New User"
    assert "userPasswd" not in response.json()


async def test_list_accounts(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_SUPER
    app.state.mysql_pool = object()

    with patch("app.routers.platform_accounts.platform_service.list_platform_users") as mock:
        mock.return_value = [_mock_db_user(_USER_SUPER), _mock_db_user(_USER_ADMIN)]
        response = await client.get("/api/platform/accounts")
    assert response.status_code == 200
    data = response.json()
    assert len(data["accounts"]) == 2
    for acc in data["accounts"]:
        assert "userPasswd" not in acc


async def test_get_account(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_SUPER
    app.state.mysql_pool = object()

    with patch("app.routers.platform_accounts.platform_service.get_platform_user") as mock:
        mock.return_value = _mock_db_user(_USER_ADMIN)
        response = await client.get("/api/platform/accounts/admin1")
    assert response.status_code == 200
    assert response.json()["userId"] == "admin1"
    assert "userPasswd" not in response.json()


async def test_get_account_not_found(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_SUPER
    app.state.mysql_pool = object()

    with patch("app.routers.platform_accounts.platform_service.get_platform_user") as mock:
        mock.return_value = None
        response = await client.get("/api/platform/accounts/ghost")
    assert response.status_code == 404


async def test_update_account_self_protection(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_ADMIN
    app.state.mysql_pool = object()

    async def mock_get(pool, user_id):
        return _mock_db_user(_USER_ADMIN)

    with patch("app.routers.platform_accounts.platform_service.get_platform_user", side_effect=mock_get):
        response = await client.put(
            "/api/platform/accounts/admin1",
            json={"isActive": False},
        )
    assert response.status_code == 403
    assert response.json()["detail"] == "self_protection"


async def test_update_account_insufficient_level(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_NORMAL
    app.state.mysql_pool = object()

    async def mock_get(pool, user_id):
        return _mock_db_user(_USER_ADMIN)

    with patch("app.routers.platform_accounts.platform_service.get_platform_user", side_effect=mock_get):
        # Try to promote userLevel from 50 to 90 (requires level >= 50)
        response = await client.put(
            "/api/platform/accounts/admin1",
            json={"userLevel": 90},
        )
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient_level"


async def test_update_account_success(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_SUPER
    app.state.mysql_pool = object()

    updated_user = _mock_db_user({**_TARGET, "userName": "Updated Name"})
    with patch("app.routers.platform_accounts.platform_service.get_platform_user") as mock_get, \
         patch("app.routers.platform_accounts.platform_service.update_platform_user") as mock_update:
        mock_get.return_value = _mock_db_user(_TARGET)
        mock_update.return_value = updated_user
        response = await client.put(
            "/api/platform/accounts/target1",
            json={"userName": "Updated Name"},
        )
    assert response.status_code == 200
    assert response.json()["userName"] == "Updated Name"


async def test_deactivate_account_last_super_admin(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_ADMIN  # Different super admin
    app.state.mysql_pool = object()

    async def mock_get(pool, user_id):
        return _mock_db_user(_USER_SUPER)  # Target is platManager

    async def mock_count(pool):
        return 1

    with patch("app.routers.platform_accounts.platform_service.get_platform_user", side_effect=mock_get), \
         patch("app.routers.platform_accounts.platform_service.count_super_admins", side_effect=mock_count):
        # admin1 (level 50) tries to delete platManager (level 100) - insufficient level
        response = await client.delete("/api/platform/accounts/platManager")
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient_level"


async def test_deactivate_last_super_admin_by_other_super_admin(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: {**_USER_SUPER, "userId": "super2"}  # Different super admin
    app.state.mysql_pool = object()

    async def mock_get(pool, user_id):
        return _mock_db_user(_USER_SUPER)  # Target is platManager

    async def mock_count(pool):
        return 1  # Only one super admin left (platManager)

    with patch("app.routers.platform_accounts.platform_service.get_platform_user", side_effect=mock_get), \
         patch("app.routers.platform_accounts.platform_service.count_super_admins", side_effect=mock_count):
        response = await client.delete("/api/platform/accounts/platManager")
    assert response.status_code == 403
    assert response.json()["detail"] == "last_super_admin"


async def test_deactivate_account_success(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_SUPER
    app.state.mysql_pool = object()

    with patch("app.routers.platform_accounts.platform_service.get_platform_user") as mock_get, \
         patch("app.routers.platform_accounts.platform_service.count_super_admins") as mock_count, \
         patch("app.routers.platform_accounts.platform_service.delete_platform_user") as mock_delete:
        mock_get.return_value = _mock_db_user({**_TARGET, "userLevel": 50})
        mock_count.return_value = 1
        response = await client.delete("/api/platform/accounts/target1")
    assert response.status_code == 200
    assert response.json()["ok"] is True


async def test_reset_password_insufficient_level(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_NORMAL
    app.state.mysql_pool = object()

    async def mock_get(pool, user_id):
        return _mock_db_user(_USER_ADMIN)

    with patch("app.routers.platform_accounts.platform_service.get_platform_user", side_effect=mock_get):
        response = await client.post(
            "/api/platform/accounts/admin1/reset-password",
            json={"newPassword": "newpass123"},
        )
    assert response.status_code == 403
    assert response.json()["detail"] == "insufficient_level"


async def test_reset_password_success(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER_SUPER
    app.state.mysql_pool = object()

    with patch("app.routers.platform_accounts.platform_service.get_platform_user") as mock_get, \
         patch("app.routers.platform_accounts.platform_service.reset_platform_user_password") as mock_reset:
        mock_get.return_value = _mock_db_user(_TARGET)
        response = await client.post(
            "/api/platform/accounts/target1/reset-password",
            json={"newPassword": "newpass123"},
        )
    assert response.status_code == 200
    assert response.json()["ok"] is True
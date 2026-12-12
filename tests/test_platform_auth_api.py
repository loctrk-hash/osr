from __future__ import annotations

from unittest.mock import AsyncMock, patch

from app.deps import get_current_platform_user
from app.services.platform_auth import PlatformAuthError

_USER = {
    "id": 1,
    "userId": "platManager",
    "userName": "Platform Manager",
    "userLevel": 100,
}


def _login_response(*, userId: str = "platManager") -> dict:
    return {
        "id": 1,
        "userId": userId,
        "userName": "Platform Manager",
        "userLevel": 100,
        "lastLoginAt": None,
    }


async def test_login_returns_503_without_mysql(app, client) -> None:
    app.state.mysql_pool = None

    response = await client.post(
        "/api/platform/auth/login",
        json={"userId": "platManager", "password": "platManager"},
    )

    assert response.status_code == 503


async def test_login_success_sets_session(app, client) -> None:
    app.state.mysql_pool = object()  # type: ignore[assignment]
    with patch(
        "app.routers.platform_auth.verify_platform_manager",
        new_callable=AsyncMock,
        return_value=_login_response(),
    ) as mock_verify:
        response = await client.post(
            "/api/platform/auth/login",
            json={"userId": "platManager", "password": "platManager"},
        )

    assert response.status_code == 200
    assert response.json()["user"]["userId"] == "platManager"
    # Session cookie is set on login.
    assert "osr_sid" in response.cookies
    mock_verify.assert_awaited_once()


async def test_login_bad_credentials_maps_to_401(app, client) -> None:
    app.state.mysql_pool = object()  # type: ignore[assignment]
    with patch(
        "app.routers.platform_auth.verify_platform_manager",
        new_callable=AsyncMock,
        side_effect=PlatformAuthError("invalid_credentials"),
    ):
        response = await client.post(
            "/api/platform/auth/login",
            json={"userId": "platManager", "password": "nope"},
        )

    assert response.status_code == 401
    assert response.json()["detail"] == "invalid_credentials"
    assert "osr_sid" not in response.cookies


async def test_login_disabled_account_maps_to_403(app, client) -> None:
    app.state.mysql_pool = object()  # type: ignore[assignment]
    with patch(
        "app.routers.platform_auth.verify_platform_manager",
        new_callable=AsyncMock,
        side_effect=PlatformAuthError("account_disabled"),
    ):
        response = await client.post(
            "/api/platform/auth/login",
            json={"userId": "platManager", "password": "platManager"},
        )

    assert response.status_code == 403
    assert response.json()["detail"] == "account_disabled"


async def test_me_requires_auth(client) -> None:
    response = await client.get("/api/platform/auth/me")
    assert response.status_code == 401


async def test_me_returns_platform_user(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER
    response = await client.get("/api/platform/auth/me")
    assert response.status_code == 200
    assert response.json() == {"user": _USER}


async def test_logout_clears_session(app, client) -> None:
    app.state.mysql_pool = object()  # type: ignore[assignment]
    with patch(
        "app.routers.platform_auth.verify_platform_manager",
        new_callable=AsyncMock,
        return_value=_login_response(),
    ):
        await client.post(
            "/api/platform/auth/login",
            json={"userId": "platManager", "password": "platManager"},
        )

    response = await client.post("/api/platform/auth/logout")
    assert response.status_code == 200
    assert response.json() == {"ok": True}

    # After clearing the session the protected endpoint rejects the caller.
    me = await client.get("/api/platform/auth/me")
    assert me.status_code == 401


async def test_change_password_requires_auth(client) -> None:
    response = await client.post(
        "/api/platform/auth/change-password",
        json={"oldPassword": "a", "newPassword": "bbbbbbbb"},
    )
    assert response.status_code == 401


async def test_change_password_success(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER
    app.state.mysql_pool = object()  # type: ignore[assignment]
    with patch(
        "app.routers.platform_auth.change_platform_password",
        new_callable=AsyncMock,
    ) as mock_change:
        response = await client.post(
            "/api/platform/auth/change-password",
            json={"oldPassword": "platManager", "newPassword": "newSecret1"},
        )

    assert response.status_code == 200
    assert response.json() == {"ok": True}
    mock_change.assert_awaited_once()
    assert mock_change.await_args.args[1] == "platManager"
    assert mock_change.await_args.args[2] == "platManager"
    assert mock_change.await_args.args[3] == "newSecret1"


async def test_change_password_rejects_short_password(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER
    app.state.mysql_pool = object()  # type: ignore[assignment]
    response = await client.post(
        "/api/platform/auth/change-password",
        json={"oldPassword": "platManager", "newPassword": "short"},
    )
    assert response.status_code == 422


# ---------------------------------------------------------------------------
# login throttling (API)
# ---------------------------------------------------------------------------


async def test_api_login_blocks_after_repeated_failures(app, client) -> None:
    app.state.mysql_pool = object()  # type: ignore[assignment]
    with patch(
        "app.routers.platform_auth.verify_platform_manager",
        new_callable=AsyncMock,
        side_effect=PlatformAuthError("invalid_credentials"),
    ) as mock_verify:
        for _ in range(5):
            response = await client.post(
                "/api/platform/auth/login",
                json={"userId": "platManager", "password": "nope"},
            )
            assert response.status_code == 401

        blocked = await client.post(
            "/api/platform/auth/login",
            json={"userId": "platManager", "password": "nope"},
        )

    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "too_many_attempts"
    assert "Retry-After" in blocked.headers
    # The expensive Argon2 path must not run once the account is locked.
    assert mock_verify.await_count == 5


async def test_api_login_correct_password_is_blocked_too(app, client) -> None:
    app.state.mysql_pool = object()  # type: ignore[assignment]

    async def fake_verify(pool, user_id, password, settings):
        if password == "platManager":
            return _login_response()
        raise PlatformAuthError("invalid_credentials")

    with patch("app.routers.platform_auth.verify_platform_manager", side_effect=fake_verify):
        for _ in range(5):
            await client.post(
                "/api/platform/auth/login",
                json={"userId": "platManager", "password": "nope"},
            )
        response = await client.post(
            "/api/platform/auth/login",
            json={"userId": "platManager", "password": "platManager"},
        )

    assert response.status_code == 429
    assert response.json()["detail"] == "too_many_attempts"


async def test_api_login_success_clears_user_counter(app, client) -> None:
    app.state.mysql_pool = object()  # type: ignore[assignment]

    async def fake_verify(pool, user_id, password, settings):
        if password == "platManager":
            return _login_response()
        raise PlatformAuthError("invalid_credentials")

    with patch("app.routers.platform_auth.verify_platform_manager", side_effect=fake_verify):
        for _ in range(4):
            response = await client.post(
                "/api/platform/auth/login",
                json={"userId": "platManager", "password": "nope"},
            )
            assert response.status_code == 401

        success = await client.post(
            "/api/platform/auth/login",
            json={"userId": "platManager", "password": "platManager"},
        )
        assert success.status_code == 200

        # Counter was reset by the successful login.
        for _ in range(4):
            response = await client.post(
                "/api/platform/auth/login",
                json={"userId": "platManager", "password": "nope"},
            )
            assert response.status_code == 401


async def test_api_change_password_throttling(app, client) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER
    app.state.mysql_pool = object()  # type: ignore[assignment]
    with patch(
        "app.routers.platform_auth.change_platform_password",
        new_callable=AsyncMock,
        side_effect=PlatformAuthError("invalid_credentials"),
    ):
        for _ in range(5):
            response = await client.post(
                "/api/platform/auth/change-password",
                json={"oldPassword": "nope", "newPassword": "newpassword123"},
            )
            assert response.status_code == 401

        blocked = await client.post(
            "/api/platform/auth/change-password",
            json={"oldPassword": "nope", "newPassword": "newpassword123"},
        )

    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "too_many_attempts"

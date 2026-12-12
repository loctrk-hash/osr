from __future__ import annotations

import re
from datetime import datetime
from unittest.mock import AsyncMock, patch

from app.deps import require_platform_page_user
from app.services.platform_auth import PlatformAuthError
from app.services.platform_service import PlatformServiceError

_USER = {"id": 1, "userId": "platManager", "userName": "平台管理員", "userLevel": 100}
_SHOP = {
    "shopId": "shop" + "a" * 28,
    "shopName": "測試店",
    "bossName": "王老闆",
    "bossTel": "0912345678",
    "contact1": "王大明",
    "contact2": None,
    "isActive": 1,
    "deletedAt": None,
    "createdAt": datetime(2026, 12, 10, 3, 0),
    "updatedAt": datetime(2026, 12, 10, 3, 0),
    "infoShopName": "測試店",
    "tel": "0223456789",
    "addr": "台北市中山區",
}

_CSRF_RE = re.compile(r'name="csrf" value="([^"]+)"')


def _db(app) -> None:
    app.state.mysql_pool = object()


def _enable_admin(app) -> None:
    """Pretend a platform manager is logged in and MySQL is available."""
    app.dependency_overrides[require_platform_page_user] = lambda: _USER
    app.state.mysql_pool = object()


async def _csrf(client) -> str:
    response = await client.get("/admin/login")
    match = _CSRF_RE.search(response.text)
    assert match, "login page must contain a csrf token"
    return match.group(1)


def _patch_service(name: str, **kwargs):
    return patch(
        f"app.routers.admin.platform_service.{name}",
        new_callable=AsyncMock,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# routing, auth, static assets
# ---------------------------------------------------------------------------


async def test_admin_root_redirects_to_dashboard(client) -> None:
    response = await client.get("/admin")
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/dashboard"


async def test_dashboard_requires_login(client) -> None:
    response = await client.get("/admin/dashboard")
    assert response.status_code == 303
    assert response.headers["location"].startswith("/admin/login")


async def test_admin_css_is_served(client) -> None:
    response = await client.get("/static/admin.css")
    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]
    assert ".topbar" in response.text


async def test_login_page_renders(client) -> None:
    response = await client.get("/admin/login")
    assert response.status_code == 200
    assert "平台管理登入" in response.text
    assert _CSRF_RE.search(response.text)


async def test_login_page_redirects_when_already_logged_in(app, client) -> None:
    from app.session import RedisSession, get_session

    session = RedisSession("testsid-aaaaaaaaaaaaaaaa", {"platform_user": _USER})
    app.dependency_overrides[get_session] = lambda: session
    response = await client.get("/admin/login")
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/dashboard"


# ---------------------------------------------------------------------------
# login / logout
# ---------------------------------------------------------------------------


async def test_login_success(app, client) -> None:
    _db(app)
    token = await _csrf(client)
    with patch(
        "app.routers.admin.verify_platform_manager",
        new_callable=AsyncMock,
        return_value=dict(_USER, lastLoginAt=None),
    ):
        response = await client.post(
            "/admin/login",
            data={"userId": "platManager", "password": "platManager", "csrf": token},
        )

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/dashboard"


async def test_login_rejects_open_redirect(app, client) -> None:
    _db(app)
    token = await _csrf(client)
    with patch(
        "app.routers.admin.verify_platform_manager",
        new_callable=AsyncMock,
        return_value=dict(_USER, lastLoginAt=None),
    ):
        response = await client.post(
            "/admin/login",
            data={
                "userId": "platManager",
                "password": "platManager",
                "csrf": token,
                "next": "https://evil.example/phish",
            },
        )
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/dashboard"


async def test_login_honours_safe_next(app, client) -> None:
    _db(app)
    token = await _csrf(client)
    with patch(
        "app.routers.admin.verify_platform_manager",
        new_callable=AsyncMock,
        return_value=dict(_USER, lastLoginAt=None),
    ):
        response = await client.post(
            "/admin/login",
            data={
                "userId": "platManager",
                "password": "platManager",
                "csrf": token,
                "next": "/admin/shops",
            },
        )
    assert response.headers["location"] == "/admin/shops"


async def test_login_bad_password_shows_message(app, client) -> None:
    _db(app)
    token = await _csrf(client)
    with patch(
        "app.routers.admin.verify_platform_manager",
        new_callable=AsyncMock,
        side_effect=PlatformAuthError("invalid_credentials"),
    ):
        response = await client.post(
            "/admin/login",
            data={"userId": "platManager", "password": "nope", "csrf": token},
        )
    assert response.status_code == 303
    assert response.headers["location"].startswith("/admin/login")

    follow = await client.get(response.headers["location"])
    assert "帳號或密碼錯誤" in follow.text


async def test_login_without_csrf_is_rejected(app, client) -> None:
    _db(app)
    response = await client.post(
        "/admin/login", data={"userId": "platManager", "password": "platManager"}
    )
    assert response.status_code == 400


async def test_logout_clears_session(client) -> None:
    token = await _csrf(client)
    response = await client.post("/admin/logout", data={"csrf": token})
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"


# ---------------------------------------------------------------------------
# dashboard
# ---------------------------------------------------------------------------


async def test_dashboard_renders(app, client) -> None:
    _enable_admin(app)
    stats = {
        "activeShops": 3,
        "deletedShops": 1,
        "staffCount": 7,
        "activeLinks": 9,
        "shopsWithManager": 2,
        "shopsWithoutManager": 1,
        "roleCounts": {"guest": 1, "manager": 2, "FOH": 3, "cashier": 2, "host": 1},
    }
    roles = [
        {"roleId": "guest", "roleName": "訪客", "description": None, "isActive": 1},
        {"roleId": "manager", "roleName": "店長", "description": None, "isActive": 1},
    ]
    with (
        _patch_service("get_dashboard_stats", return_value=stats),
        _patch_service("list_roles", return_value=roles),
        _patch_service("list_shops", return_value=[_SHOP]),
    ):
        response = await client.get("/admin/dashboard")

    assert response.status_code == 200
    assert "總覽" in response.text
    assert "待指派店長" in response.text
    # UTC 03:00 -> Taipei 11:00
    assert "2026-12-10 11:00" in response.text


async def test_dashboard_uses_taipei_time(app, client) -> None:
    from app.routers.admin import _taipei

    assert _taipei(datetime(2026, 1, 1, 20, 30)) == "2026-01-02 04:30"
    assert _taipei(None) == "—"


# ---------------------------------------------------------------------------
# shops
# ---------------------------------------------------------------------------


async def test_shops_page_renders(app, client) -> None:
    _enable_admin(app)
    with _patch_service("list_shops", return_value=[_SHOP]) as mock_list:
        response = await client.get("/admin/shops", params={"includeDeleted": "true"})
    assert response.status_code == 200
    assert "測試店" in response.text
    assert mock_list.await_args.kwargs["include_deleted"] is True


async def test_create_shop_redirects_to_detail(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with _patch_service("create_shop", return_value=dict(_SHOP)) as mock_create:
        response = await client.post(
            "/admin/shops",
            data={"contact1": "王大明", "shopName": "測試店", "csrf": token},
        )
    assert response.status_code == 303
    assert response.headers["location"] == f"/admin/shops/{_SHOP['shopId']}"
    assert mock_create.await_args.args[1] == "王大明"


async def test_create_shop_error_flashes(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with _patch_service(
        "create_shop", side_effect=PlatformServiceError("invalid_params")
    ):
        response = await client.post(
            "/admin/shops", data={"contact1": " ", "csrf": token}
        )
        assert response.status_code == 303
        assert response.headers["location"] == "/admin/shops"
        with _patch_service("list_shops", return_value=[]):
            follow = await client.get("/admin/shops")
    assert "輸入資料不完整" in follow.text


async def test_shop_detail_not_found(app, client) -> None:
    _enable_admin(app)
    with _patch_service("get_shop", return_value=None):
        response = await client.get(f"/admin/shops/{_SHOP['shopId']}")
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/shops"


async def test_shop_detail_renders(app, client) -> None:
    _enable_admin(app)
    staff = [
        {
            "shopUserId": 1,
            "lineId": "Umanager",
            "lineDispName": "店長",
            "nickName": None,
            "phone": None,
            "email": None,
            "defaultShop": _SHOP["shopId"],
            "defaultRole": "manager",
            "lastLoginAt": None,
            "userActive": 1,
            "shopId": _SHOP["shopId"],
            "roleId": "manager",
            "linkActive": 1,
            "shopName": "測試店",
        },
        {
            "shopUserId": 2,
            "lineId": "Ucashier",
            "lineDispName": "收銀",
            "nickName": "小美",
            "phone": None,
            "email": None,
            "defaultShop": None,
            "defaultRole": "guest",
            "lastLoginAt": None,
            "userActive": 1,
            "shopId": _SHOP["shopId"],
            "roleId": "cashier",
            "linkActive": 0,
            "shopName": "測試店",
        },
    ]
    roles = [{"roleId": "manager", "roleName": "店長", "description": None, "isActive": 1}]
    with (
        _patch_service("get_shop", return_value=dict(_SHOP)),
        _patch_service("list_shop_staff", return_value=staff),
        _patch_service("list_roles", return_value=roles),
    ):
        response = await client.get(f"/admin/shops/{_SHOP['shopId']}")

    assert response.status_code == 200
    assert _SHOP["shopId"] in response.text
    assert "現任店長" in response.text
    assert "Umanager" in response.text
    assert "Ucashier" in response.text
    assert "已停用" in response.text


async def test_assign_manager(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with _patch_service("assign_shop_manager", return_value={}) as mock_assign:
        response = await client.post(
            f"/admin/shops/{_SHOP['shopId']}/manager/assign",
            data={"lineId": "Unew", "roleId": "manager", "csrf": token},
        )
    assert response.status_code == 303
    assert response.headers["location"] == f"/admin/shops/{_SHOP['shopId']}"
    assert mock_assign.await_args.args[1:] == (_SHOP["shopId"], "Unew", "manager")


async def test_change_manager(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with _patch_service("change_shop_manager", return_value={}) as mock_change:
        response = await client.post(
            f"/admin/shops/{_SHOP['shopId']}/manager/change",
            data={"lineId": "Unew", "csrf": token},
        )
    assert response.status_code == 303
    assert mock_change.await_args.args[1:] == (_SHOP["shopId"], "Unew", "manager")


async def test_remove_manager(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with (
        _patch_service("remove_shop_manager", return_value={}),
        _patch_service("get_shop", return_value=dict(_SHOP)),
        _patch_service("list_shop_staff", return_value=[]),
        _patch_service("list_roles", return_value=[]),
    ):
        response = await client.post(
            f"/admin/shops/{_SHOP['shopId']}/manager/remove",
            data={"lineId": "Uold", "csrf": token},
        )
        assert response.status_code == 303
        follow = await client.get(response.headers["location"])
    assert "已移除店長 Uold" in follow.text


async def test_remove_manager_not_found(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with (
        _patch_service(
            "remove_shop_manager", side_effect=PlatformServiceError("manager_not_found")
        ),
        _patch_service("get_shop", return_value=dict(_SHOP)),
        _patch_service("list_shop_staff", return_value=[]),
        _patch_service("list_roles", return_value=[]),
    ):
        response = await client.post(
            f"/admin/shops/{_SHOP['shopId']}/manager/remove",
            data={"lineId": "Uold", "csrf": token},
        )
        follow = await client.get(response.headers["location"])
    assert "該店長不存在" in follow.text


async def test_delete_shop_requires_confirmation(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with _patch_service("soft_delete_shop", return_value={}) as mock_delete:
        response = await client.post(
            f"/admin/shops/{_SHOP['shopId']}/delete",
            data={"csrf": token},
        )
    assert response.status_code == 303
    assert response.headers["location"] == f"/admin/shops/{_SHOP['shopId']}"
    mock_delete.assert_not_awaited()


async def test_delete_shop_confirmed(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with _patch_service("soft_delete_shop", return_value={}) as mock_delete:
        response = await client.post(
            f"/admin/shops/{_SHOP['shopId']}/delete",
            data={"confirm": "yes", "csrf": token},
        )
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/shops"
    mock_delete.assert_awaited_once()


# ---------------------------------------------------------------------------
# staff
# ---------------------------------------------------------------------------


async def test_staff_page_filters(app, client) -> None:
    _enable_admin(app)
    staff_rows = [
        {
            "shopUserId": 2,
            "lineId": "Ucashier",
            "lineDispName": "收銀",
            "nickName": "小美",
            "phone": None,
            "email": None,
            "defaultShop": None,
            "defaultRole": "guest",
            "lastLoginAt": None,
            "userActive": 1,
            "shopId": _SHOP["shopId"],
            "roleId": "cashier",
            "linkActive": 1,
            "shopName": "測試店",
        }
    ]
    with (
        _patch_service("list_shops", return_value=[_SHOP]),
        _patch_service("list_roles", return_value=[]),
        _patch_service("list_shop_staff", return_value=staff_rows) as mock_staff,
    ):
        response = await client.get(
            "/admin/staff",
            params={
                "shopId": _SHOP["shopId"],
                "roleId": "cashier",
                "keyword": "小美",
                "activeOnly": "false",
            },
        )

    assert response.status_code == 200
    assert "Ucashier" in response.text
    kwargs = mock_staff.await_args.kwargs
    assert kwargs["shop_id"] == _SHOP["shopId"]
    assert kwargs["role_id"] == "cashier"
    assert kwargs["keyword"] == "小美"
    assert kwargs["active_only"] is False


# ---------------------------------------------------------------------------
# roles & role auth
# ---------------------------------------------------------------------------


async def test_roles_page_matrix(app, client) -> None:
    _enable_admin(app)
    roles = [
        {"roleId": "manager", "roleName": "店長", "description": "最高權限", "isActive": 1},
        {"roleId": "cashier", "roleName": "收銀員", "description": None, "isActive": 1},
    ]
    role_auth = [
        {"roleId": "manager", "programName": "edit_order", "isExecute": 1, "roleName": "店長"},
        {"roleId": "cashier", "programName": "edit_order", "isExecute": 0, "roleName": "收銀員"},
        {"roleId": "manager", "programName": "custom_report", "isExecute": 1, "roleName": "店長"},
    ]
    with (
        _patch_service("list_roles", return_value=roles),
        _patch_service("list_role_auth", return_value=role_auth),
    ):
        response = await client.get("/admin/roles")

    assert response.status_code == 200
    assert "修改 order" in response.text
    assert "custom_report" in response.text
    assert "未設定" in response.text


async def test_set_role_auth(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with _patch_service("set_role_auth", return_value={}) as mock_set:
        response = await client.post(
            "/admin/roles/auth",
            data={
                "roleId": "cashier",
                "programName": "edit_order",
                "isExecute": "1",
                "csrf": token,
            },
        )
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/roles"
    assert mock_set.await_args.args[1:] == ("cashier", "edit_order", 1)


async def test_set_role_auth_role_not_found(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with (
        _patch_service("set_role_auth", side_effect=PlatformServiceError("role_not_found")),
        _patch_service("list_roles", return_value=[]),
        _patch_service("list_role_auth", return_value=[]),
    ):
        response = await client.post(
            "/admin/roles/auth",
            data={"roleId": "ghost", "programName": "x", "isExecute": "1", "csrf": token},
        )
        follow = await client.get(response.headers["location"])
    assert "角色不存在" in follow.text


# ---------------------------------------------------------------------------
# password
# ---------------------------------------------------------------------------


async def test_password_page_renders(app, client) -> None:
    _enable_admin(app)
    response = await client.get("/admin/password")
    assert response.status_code == 200
    assert "變更密碼" in response.text


async def test_password_mismatch(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    response = await client.post(
        "/admin/password",
        data={
            "oldPassword": "platManager",
            "newPassword": "newpassword1",
            "confirmPassword": "newpassword2",
            "csrf": token,
        },
    )
    assert response.status_code == 303
    follow = await client.get(response.headers["location"])
    assert "不一致" in follow.text


async def test_password_too_short(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    response = await client.post(
        "/admin/password",
        data={
            "oldPassword": "platManager",
            "newPassword": "short",
            "confirmPassword": "short",
            "csrf": token,
        },
    )
    follow = await client.get(response.headers["location"])
    assert "至少需要 8 個字元" in follow.text


async def test_password_change_success(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with patch(
        "app.routers.admin.change_platform_password",
        new_callable=AsyncMock,
    ) as mock_change:
        response = await client.post(
            "/admin/password",
            data={
                "oldPassword": "platManager",
                "newPassword": "newpassword1",
                "confirmPassword": "newpassword1",
                "csrf": token,
            },
        )
    assert response.status_code == 303
    mock_change.assert_awaited_once()
    follow = await client.get(response.headers["location"])
    assert "密碼已更新" in follow.text


async def test_password_change_wrong_old_password(app, client) -> None:
    _enable_admin(app)
    token = await _csrf(client)
    with patch(
        "app.routers.admin.change_platform_password",
        new_callable=AsyncMock,
        side_effect=PlatformAuthError("invalid_credentials"),
    ):
        response = await client.post(
            "/admin/password",
            data={
                "oldPassword": "wrongold",
                "newPassword": "newpassword1",
                "confirmPassword": "newpassword1",
                "csrf": token,
            },
        )
    follow = await client.get(response.headers["location"])
    assert "帳號或密碼錯誤" in follow.text


# ---------------------------------------------------------------------------
# login throttling
# ---------------------------------------------------------------------------


def _bad_login_patch():
    return patch(
        "app.routers.admin.verify_platform_manager",
        new_callable=AsyncMock,
        side_effect=PlatformAuthError("invalid_credentials"),
    )


async def test_login_blocks_after_repeated_failures(app, client) -> None:
    _db(app)
    token = await _csrf(client)
    with _bad_login_patch() as mock_verify:
        for _ in range(5):
            response = await client.post(
                "/admin/login",
                data={"userId": "platManager", "password": "nope", "csrf": token},
            )
            assert response.status_code == 303

        blocked = await client.post(
            "/admin/login",
            data={"userId": "platManager", "password": "nope", "csrf": token},
        )

    assert blocked.status_code == 429
    assert "嘗試次數過多" in blocked.text
    # The expensive Argon2 path must not run once the account is locked.
    assert mock_verify.await_count == 5


async def test_login_correct_password_is_blocked_too(app, client) -> None:
    _db(app)
    token = await _csrf(client)

    async def fake_verify(pool, user_id, password, settings):
        if password == "platManager":
            return dict(_USER)
        raise PlatformAuthError("invalid_credentials")

    with patch("app.routers.admin.verify_platform_manager", side_effect=fake_verify):
        for _ in range(5):
            await client.post(
                "/admin/login",
                data={"userId": "platManager", "password": "nope", "csrf": token},
            )
        response = await client.post(
            "/admin/login",
            data={"userId": "platManager", "password": "platManager", "csrf": token},
        )

    assert response.status_code == 429
    assert "登出" not in response.text


async def test_login_success_clears_user_counter(app, client) -> None:
    _db(app)
    token = await _csrf(client)

    async def fake_verify(pool, user_id, password, settings):
        if password == "platManager":
            return dict(_USER)
        raise PlatformAuthError("invalid_credentials")

    with patch("app.routers.admin.verify_platform_manager", side_effect=fake_verify):
        for _ in range(4):
            response = await client.post(
                "/admin/login",
                data={"userId": "platManager", "password": "nope", "csrf": token},
            )
            assert response.status_code == 303

        success = await client.post(
            "/admin/login",
            data={"userId": "platManager", "password": "platManager", "csrf": token},
        )
        assert success.status_code == 303

        # Counter was reset by the successful login, so another 4 failures are
        # still below the threshold instead of overflowing a 5th attempt.
        for _ in range(4):
            response = await client.post(
                "/admin/login",
                data={"userId": "platManager", "password": "nope", "csrf": token},
            )
            assert response.status_code == 303

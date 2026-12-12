from __future__ import annotations

from unittest.mock import AsyncMock, patch

from app.deps import get_current_platform_user
from app.services.platform_service import PlatformServiceError

_USER = {"id": 1, "userId": "platManager", "userName": "PM", "userLevel": 100}


def _auth(app) -> None:
    app.dependency_overrides[get_current_platform_user] = lambda: _USER
    app.state.mysql_pool = object()


# ---------------------------------------------------------------------------
# auth required
# ---------------------------------------------------------------------------


async def test_shops_requires_auth(client) -> None:
    response = await client.get("/api/platform/shops")
    assert response.status_code == 401


async def test_staff_requires_auth(client) -> None:
    response = await client.get("/api/platform/staff")
    assert response.status_code == 401


async def test_roles_requires_auth(client) -> None:
    response = await client.get("/api/platform/roles")
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# shops
# ---------------------------------------------------------------------------


async def test_create_shop(app, client) -> None:
    _auth(app)
    created = {"shopId": "shop" + "a" * 28, "shopName": "新店", "contact1": "王"}
    with patch(
        "app.routers.platform_shops.platform_service.create_shop",
        new_callable=AsyncMock,
        return_value=created,
    ) as mock_create:
        response = await client.post(
            "/api/platform/shops",
            json={"contact1": "王", "shopName": "新店"},
        )

    assert response.status_code == 201
    assert response.json() == created
    mock_create.assert_awaited_once()


async def test_create_shop_validation_error(app, client) -> None:
    _auth(app)
    response = await client.post("/api/platform/shops", json={})
    assert response.status_code == 422


async def test_list_shops(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_shops.platform_service.list_shops",
        new_callable=AsyncMock,
        return_value=[{"shopId": "shop1"}],
    ):
        response = await client.get("/api/platform/shops")
    assert response.status_code == 200
    assert response.json() == {"shops": [{"shopId": "shop1"}]}


async def test_get_shop_not_found(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_shops.platform_service.get_shop",
        new_callable=AsyncMock,
        return_value=None,
    ):
        response = await client.get("/api/platform/shops/shopX")
    assert response.status_code == 404
    assert response.json()["detail"] == "shop_not_found"


async def test_delete_shop(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_shops.platform_service.soft_delete_shop",
        new_callable=AsyncMock,
        return_value={"shopId": "shop1", "isActive": 0},
    ):
        response = await client.delete("/api/platform/shops/shop1")
    assert response.status_code == 200
    assert response.json()["isActive"] == 0


async def test_delete_shop_maps_not_found(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_shops.platform_service.soft_delete_shop",
        new_callable=AsyncMock,
        side_effect=PlatformServiceError("shop_not_found"),
    ):
        response = await client.delete("/api/platform/shops/shopX")
    assert response.status_code == 404


async def test_assign_manager(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_shops.platform_service.assign_shop_manager",
        new_callable=AsyncMock,
        return_value={"shopId": "shop1", "lineId": "U1", "roleId": "manager"},
    ) as mock_assign:
        response = await client.post(
            "/api/platform/shops/shop1/manager", json={"lineId": "U1"}
        )
    assert response.status_code == 200
    assert mock_assign.await_args.args[1:] == ("shop1", "U1", "manager")


async def test_change_manager(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_shops.platform_service.change_shop_manager",
        new_callable=AsyncMock,
        return_value={"shopId": "shop1", "lineId": "U2", "roleId": "manager"},
    ):
        response = await client.put(
            "/api/platform/shops/shop1/manager", json={"lineId": "U2"}
        )
    assert response.status_code == 200


async def test_remove_manager(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_shops.platform_service.remove_shop_manager",
        new_callable=AsyncMock,
        return_value={"shopId": "shop1", "lineId": "U1", "removed": True},
    ):
        response = await client.delete("/api/platform/shops/shop1/manager?lineId=U1")
    assert response.status_code == 200
    assert response.json()["removed"] is True


async def test_remove_manager_not_found(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_shops.platform_service.remove_shop_manager",
        new_callable=AsyncMock,
        side_effect=PlatformServiceError("manager_not_found"),
    ):
        response = await client.delete("/api/platform/shops/shop1/manager?lineId=U1")
    assert response.status_code == 404


# ---------------------------------------------------------------------------
# staff
# ---------------------------------------------------------------------------


async def test_list_staff(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_staff.platform_service.list_shop_staff",
        new_callable=AsyncMock,
        return_value=[{"lineId": "U1", "roleId": "FOH"}],
    ) as mock_list:
        response = await client.get(
            "/api/platform/staff", params={"shopId": "shop1", "roleId": "FOH"}
        )
    assert response.status_code == 200
    assert response.json() == {"staff": [{"lineId": "U1", "roleId": "FOH"}]}
    kwargs = mock_list.await_args.kwargs
    assert kwargs["shop_id"] == "shop1"
    assert kwargs["role_id"] == "FOH"


# ---------------------------------------------------------------------------
# roles / role auth
# ---------------------------------------------------------------------------


async def test_list_roles(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_roles.platform_service.list_roles",
        new_callable=AsyncMock,
        return_value=[{"roleId": "manager"}],
    ):
        response = await client.get("/api/platform/roles")
    assert response.status_code == 200
    assert response.json() == {"roles": [{"roleId": "manager"}]}


async def test_list_role_auth(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_roles.platform_service.list_role_auth",
        new_callable=AsyncMock,
        return_value=[{"roleId": "manager", "programName": "calc_order"}],
    ):
        response = await client.get("/api/platform/roles/auth")
    assert response.status_code == 200
    assert response.json()["roleAuth"][0]["programName"] == "calc_order"


async def test_set_role_auth(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_roles.platform_service.set_role_auth",
        new_callable=AsyncMock,
        return_value={"roleId": "cashier", "programName": "edit_order", "isExecute": 1},
    ) as mock_set:
        response = await client.post(
            "/api/platform/roles/auth",
            json={"roleId": "cashier", "programName": "edit_order", "isExecute": 1},
        )
    assert response.status_code == 200
    assert response.json()["isExecute"] == 1
    mock_set.assert_awaited_once_with(
        mock_set.await_args.args[0], "cashier", "edit_order", 1
    )


async def test_set_role_auth_maps_not_found(app, client) -> None:
    _auth(app)
    with patch(
        "app.routers.platform_roles.platform_service.set_role_auth",
        new_callable=AsyncMock,
        side_effect=PlatformServiceError("role_not_found"),
    ):
        response = await client.post(
            "/api/platform/roles/auth",
            json={"roleId": "ghost", "programName": "calc_order", "isExecute": 1},
        )
    assert response.status_code == 404

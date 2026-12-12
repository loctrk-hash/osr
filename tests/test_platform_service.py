from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.services import platform_service


class _Acquire:
    def __init__(self, conn: "ScriptedConnection") -> None:
        self._conn = conn

    async def __aenter__(self) -> "ScriptedConnection":
        return self._conn

    async def __aexit__(self, *exc_info) -> bool:
        return False


class ScriptedCursor:
    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.executed: list[tuple[str, tuple | None]] = []
        self.current = None
        self.rowcount = 1

    async def execute(self, sql: str, params: tuple | None = None) -> None:
        self.executed.append((sql, params))
        if sql.lstrip().upper().startswith("SELECT"):
            self.current = self.script.pop(0) if self.script else None

    async def fetchone(self):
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
    def __init__(self, script: list, *, rowcount: int = 1) -> None:
        self.cursor = ScriptedCursor(script)
        self.cursor.rowcount = rowcount
        self.conn = ScriptedConnection(self.cursor)

    def acquire(self) -> _Acquire:
        return _Acquire(self.conn)

    @property
    def executed(self) -> list[tuple[str, tuple | None]]:
        return self.cursor.executed


def _sql(pool: ScriptedPool) -> str:
    return "\n".join(sql for sql, _ in pool.executed)


def _patch_tz():
    return patch("app.services.platform_service.set_session_timezone", new_callable=AsyncMock)


# ---------------------------------------------------------------------------
# generate_shop_id
# ---------------------------------------------------------------------------


def test_generate_shop_id_format() -> None:
    for _ in range(200):
        shop_id = platform_service.generate_shop_id()
        assert shop_id.startswith("shop")
        assert len(shop_id) == 32
        assert set(shop_id[4:]) <= set(platform_service.SHOP_ID_ALPHABET)
        assert not ({"l", "1", "o", "0"} & set(shop_id[4:]))


# ---------------------------------------------------------------------------
# create_shop
# ---------------------------------------------------------------------------


async def test_create_shop_success() -> None:
    pool = ScriptedPool([])
    with _patch_tz():
        shop = await platform_service.create_shop(
            pool, "王大明", shop_name="測試店家", boss_tel="0912345678"
        )

    assert shop["shopId"].startswith("shop")
    assert len(shop["shopId"]) == 32
    assert shop["shopName"] == "測試店家"
    assert shop["contact1"] == "王大明"
    assert shop["bossTel"] == "0912345678"
    assert pool.conn.commits == 1
    sql = _sql(pool)
    assert "INSERT INTO pfShopControl" in sql
    assert "INSERT INTO shopInfo" in sql


async def test_create_shop_defaults_name() -> None:
    pool = ScriptedPool([])
    with _patch_tz():
        shop = await platform_service.create_shop(pool, "聯絡人")
    assert shop["shopName"] == platform_service.DEFAULT_SHOP_NAME


async def test_create_shop_requires_contact1() -> None:
    pool = ScriptedPool([])
    with pytest.raises(platform_service.PlatformServiceError) as exc:
        await platform_service.create_shop(pool, "   ")
    assert exc.value.code == "invalid_params"
    assert pool.executed == []


# ---------------------------------------------------------------------------
# list / get / delete shops
# ---------------------------------------------------------------------------


async def test_list_shops_hides_deleted_by_default() -> None:
    pool = ScriptedPool([[{"shopId": "shop1"}]])
    with _patch_tz():
        shops = await platform_service.list_shops(pool)
    assert shops == [{"shopId": "shop1"}]
    assert "WHERE c.isActive = 1" in _sql(pool)


async def test_list_shops_include_deleted() -> None:
    pool = ScriptedPool([[]])
    with _patch_tz():
        await platform_service.list_shops(pool, include_deleted=True)
    assert "WHERE c.isActive = 1" not in _sql(pool)


async def test_get_shop_found() -> None:
    pool = ScriptedPool([{"shopId": "shop1"}])
    with _patch_tz():
        shop = await platform_service.get_shop(pool, "shop1")
    assert shop == {"shopId": "shop1"}


async def test_get_shop_blank_returns_none() -> None:
    pool = ScriptedPool([])
    assert await platform_service.get_shop(pool, "  ") is None
    assert pool.executed == []


async def test_soft_delete_shop_success() -> None:
    pool = ScriptedPool([None], rowcount=1)
    with _patch_tz():
        result = await platform_service.soft_delete_shop(pool, "shop1")
    assert result["shopId"] == "shop1"
    assert result["isActive"] == 0
    assert "UPDATE pfShopControl" in _sql(pool)
    assert "deletedAt = %s" in _sql(pool)


async def test_soft_delete_shop_not_found() -> None:
    pool = ScriptedPool([None], rowcount=0)
    with _patch_tz():
        with pytest.raises(platform_service.PlatformServiceError) as exc:
            await platform_service.soft_delete_shop(pool, "shopX")
    assert exc.value.code == "shop_not_found"


# ---------------------------------------------------------------------------
# managers
# ---------------------------------------------------------------------------


async def test_assign_shop_manager_success_sets_default() -> None:
    pool = ScriptedPool(
        [
            {"shopId": "shop1"},
            {"roleId": "manager"},
            {"id": 5, "defaultShop": None, "defaultRole": None},
        ]
    )
    with _patch_tz():
        result = await platform_service.assign_shop_manager(pool, "shop1", "Umanager")

    assert result == {"shopId": "shop1", "lineId": "Umanager", "roleId": "manager"}
    sql = _sql(pool)
    assert "INSERT IGNORE INTO shopUserInfo" in sql
    assert "INSERT INTO userShop" in sql
    assert "SET defaultShop = %s, defaultRole = %s" in sql
    assert pool.conn.commits == 1


async def test_assign_shop_manager_keeps_existing_default() -> None:
    pool = ScriptedPool(
        [
            {"shopId": "shop1"},
            {"roleId": "manager"},
            {"id": 5, "defaultShop": "shop0", "defaultRole": "FOH"},
        ]
    )
    with _patch_tz():
        await platform_service.assign_shop_manager(pool, "shop1", "Umanager")
    assert "SET defaultShop = %s" not in _sql(pool)


async def test_assign_shop_manager_shop_not_found() -> None:
    pool = ScriptedPool([None])
    with _patch_tz():
        with pytest.raises(platform_service.PlatformServiceError) as exc:
            await platform_service.assign_shop_manager(pool, "shop1", "Umanager")
    assert exc.value.code == "shop_not_found"
    assert pool.conn.rollbacks == 1


async def test_assign_shop_manager_role_not_found() -> None:
    pool = ScriptedPool([{"shopId": "shop1"}, None])
    with _patch_tz():
        with pytest.raises(platform_service.PlatformServiceError) as exc:
            await platform_service.assign_shop_manager(pool, "shop1", "Umanager")
    assert exc.value.code == "role_not_found"


async def test_change_shop_manager_deactivates_existing() -> None:
    pool = ScriptedPool(
        [
            {"shopId": "shop1"},
            {"roleId": "manager"},
            {"id": 9, "defaultShop": None, "defaultRole": None},
        ]
    )
    with _patch_tz():
        result = await platform_service.change_shop_manager(pool, "shop1", "Unew")

    assert result["lineId"] == "Unew"
    sql = _sql(pool)
    assert "SET isActive = 0" in sql
    assert "WHERE shopId = %s AND roleId = 'manager'" in sql
    assert pool.conn.commits == 1


async def test_remove_shop_manager_success() -> None:
    pool = ScriptedPool([None, None], rowcount=1)
    with _patch_tz():
        result = await platform_service.remove_shop_manager(pool, "shop1", "Umanager")
    assert result == {"shopId": "shop1", "lineId": "Umanager", "removed": True}
    sql = _sql(pool)
    assert "UPDATE userShop us" in sql
    assert "SET us.isActive = 0" in sql
    assert pool.conn.commits == 1


async def test_remove_shop_manager_not_found() -> None:
    pool = ScriptedPool([None], rowcount=0)
    with _patch_tz():
        with pytest.raises(platform_service.PlatformServiceError) as exc:
            await platform_service.remove_shop_manager(pool, "shop1", "Umanager")
    assert exc.value.code == "manager_not_found"
    assert pool.conn.rollbacks == 1


# ---------------------------------------------------------------------------
# staff listing
# ---------------------------------------------------------------------------


async def test_list_shop_staff_no_filters() -> None:
    pool = ScriptedPool([[{"lineId": "U1"}]])
    with _patch_tz():
        staff = await platform_service.list_shop_staff(pool)
    assert staff == [{"lineId": "U1"}]
    sql, params = pool.executed[0]
    assert "us.isActive = 1" in sql
    assert params == (100, 0)


async def test_list_shop_staff_with_filters() -> None:
    pool = ScriptedPool([[]])
    with _patch_tz():
        await platform_service.list_shop_staff(
            pool, shop_id="shop1", role_id="FOH", keyword="小明", limit=10, offset=5
        )
    sql, params = pool.executed[0]
    assert "us.shopId = %s" in sql
    assert "us.roleId = %s" in sql
    assert "su.nickName LIKE %s" in sql
    assert params == ("shop1", "FOH", "%小明%", "%小明%", "%小明%", 10, 5)


# ---------------------------------------------------------------------------
# roles & role auth
# ---------------------------------------------------------------------------


async def test_list_roles() -> None:
    pool = ScriptedPool([[{"roleId": "manager"}]])
    with _patch_tz():
        roles = await platform_service.list_roles(pool)
    assert roles == [{"roleId": "manager"}]


async def test_list_role_auth() -> None:
    pool = ScriptedPool([[{"roleId": "manager", "programName": "calc_order"}]])
    with _patch_tz():
        auth = await platform_service.list_role_auth(pool)
    assert auth[0]["programName"] == "calc_order"
    assert "JOIN pfShopRole" in _sql(pool)


async def test_set_role_auth_success() -> None:
    pool = ScriptedPool([{"roleId": "cashier"}, None])
    with _patch_tz():
        result = await platform_service.set_role_auth(pool, "cashier", "edit_order", 1)
    assert result == {"roleId": "cashier", "programName": "edit_order", "isExecute": 1}
    assert "INSERT INTO pfRoleAuth" in _sql(pool)


async def test_set_role_auth_role_not_found() -> None:
    pool = ScriptedPool([None])
    with _patch_tz():
        with pytest.raises(platform_service.PlatformServiceError) as exc:
            await platform_service.set_role_auth(pool, "ghost", "calc_order", 1)
    assert exc.value.code == "role_not_found"


async def test_set_role_auth_invalid_params() -> None:
    pool = ScriptedPool([])
    with pytest.raises(platform_service.PlatformServiceError) as exc:
        await platform_service.set_role_auth(pool, "manager", "calc_order", 2)
    assert exc.value.code == "invalid_params"
    assert pool.executed == []

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

RICH_MENU_WIDTH = 2500
RICH_MENU_HEIGHT = 1686
RICH_MENU_COLUMNS = 3
RICH_MENU_ROWS = 2
CHAT_BAR_TEXT = "選單"

# Every rich menu action that is handled by the bot uses this postback prefix.
# Data stays short because LINE limits postback data to 300 characters.
POSTBACK_PREFIX = "osr:rm:"


@dataclass(frozen=True)
class MenuItemSpec:
    key: str
    label: str
    row: int
    column: int
    action: str = "postback"
    uri_setting: str | None = None


@dataclass(frozen=True)
class RichMenuSpec:
    role: str
    env_key: str
    name: str
    color: str
    items: tuple[MenuItemSpec, ...]


def _axis(index: int, total: int, count: int) -> tuple[int, int]:
    """Split an axis into ``count`` near-equal parts without gaps."""
    start = round(index * total / count)
    end = round((index + 1) * total / count)
    return start, end - start


def area_bounds(row: int, column: int) -> dict[str, int]:
    if not 0 <= row < RICH_MENU_ROWS:
        raise ValueError(f"row must be between 0 and {RICH_MENU_ROWS - 1}")
    if not 0 <= column < RICH_MENU_COLUMNS:
        raise ValueError(f"column must be between 0 and {RICH_MENU_COLUMNS - 1}")
    x, width = _axis(column, RICH_MENU_WIDTH, RICH_MENU_COLUMNS)
    y, height = _axis(row, RICH_MENU_HEIGHT, RICH_MENU_ROWS)
    return {"x": x, "y": y, "width": width, "height": height}


def _item(
    key: str,
    label: str,
    row: int,
    column: int,
    *,
    action: str = "postback",
    uri_setting: str | None = None,
) -> MenuItemSpec:
    return MenuItemSpec(
        key=key,
        label=label,
        row=row,
        column=column,
        action=action,
        uri_setting=uri_setting,
    )


def _enter_shop(row: int, column: int) -> MenuItemSpec:
    return _item(
        "enter_shop",
        "進入店內",
        row,
        column,
        action="uri",
        uri_setting="shop_web_base_url",
    )


def _snap_order(row: int, column: int) -> MenuItemSpec:
    return _item("snap_order", "訂單拍照", row, column)


def _edit_order(row: int, column: int) -> MenuItemSpec:
    return _item("edit_order", "修改訂單", row, column)


def _switch_shop(row: int, column: int) -> MenuItemSpec:
    return _item("switch_shop", "切換店家", row, column)


MENU_SPECS: tuple[RichMenuSpec, ...] = (
    RichMenuSpec(
        role="guest",
        env_key="rich_menu_id_guest",
        name="osr_richmenu_guest",
        color="#3A5A78",
        items=(
            _item("invite_code", "輸入邀請碼", 0, 0),
            _item("scan_qr", "掃描 QRcode", 0, 1),
        ),
    ),
    RichMenuSpec(
        role="manager",
        env_key="rich_menu_id_manager",
        name="osr_richmenu_manager",
        color="#1F6F4A",
        items=(
            _enter_shop(0, 0),
            _snap_order(0, 1),
            _switch_shop(0, 2),
        ),
    ),
    RichMenuSpec(
        role="foh",
        env_key="rich_menu_id_foh",
        name="osr_richmenu_foh",
        color="#2B5FA8",
        items=(
            _enter_shop(0, 0),
            _snap_order(0, 1),
            _switch_shop(0, 2),
        ),
    ),
    RichMenuSpec(
        role="cashier",
        env_key="rich_menu_id_cashier",
        name="osr_richmenu_cashier",
        color="#B06A1B",
        items=(
            _enter_shop(0, 0),
            _item("checkout", "結帳", 0, 1),
            _switch_shop(0, 2),
        ),
    ),
    RichMenuSpec(
        role="host",
        env_key="rich_menu_id_host",
        name="osr_richmenu_host",
        color="#6A4C93",
        items=(
            _enter_shop(0, 0),
            _snap_order(0, 1),
            _switch_shop(0, 2),
        ),
    ),
)
SPECS_BY_ROLE: dict[str, RichMenuSpec] = {spec.role.lower(): spec for spec in MENU_SPECS}

_ITEMS_BY_KEY: dict[str, MenuItemSpec] = {}
for _spec in MENU_SPECS:
    _used_cells: set[tuple[int, int]] = set()
    for _spec_item in _spec.items:
        if (_spec_item.row, _spec_item.column) in _used_cells:
            raise ValueError(
                f"duplicate cell in {_spec.name}: row={_spec_item.row} column={_spec_item.column}"
            )
        _used_cells.add((_spec_item.row, _spec_item.column))
        _existing = _ITEMS_BY_KEY.get(_spec_item.key)
        if _existing is not None and _existing.label != _spec_item.label:
            raise ValueError(
                f"postback key {_spec_item.key!r} has conflicting labels: "
                f"{_existing.label!r} vs {_spec_item.label!r}"
            )
        _ITEMS_BY_KEY[_spec_item.key] = _spec_item


def all_specs() -> tuple[RichMenuSpec, ...]:
    return MENU_SPECS


def spec_for_role(role: str | None) -> RichMenuSpec:
    """Return the menu for a role, falling back to the guest menu."""
    if not role:
        return SPECS_BY_ROLE["guest"]
    return SPECS_BY_ROLE.get(role.strip().lower(), SPECS_BY_ROLE["guest"])


def postback_data(key: str) -> str:
    return f"{POSTBACK_PREFIX}{key}"


def label_for_postback_data(data: str) -> str | None:
    if not data.startswith(POSTBACK_PREFIX):
        return None
    item = _ITEMS_BY_KEY.get(data[len(POSTBACK_PREFIX) :])
    return item.label if item is not None else None


def build_rich_menu_payload(spec: RichMenuSpec, shop_web_base_url: str = "") -> dict[str, Any]:
    """Build the JSON body for ``POST /v2/bot/richmenu``."""
    areas: list[dict[str, Any]] = []
    shop_url = (shop_web_base_url or "").strip()

    for item in spec.items:
        if item.action not in {"postback", "uri"}:
            raise ValueError(f"unsupported action {item.action!r} for {item.key!r}")

        if item.action == "uri":
            if not shop_url:
                # Keep the menu usable while SHOP_WEB_BASE_URL is not configured:
                # tapping the item comes back as a postback and the bot replies
                # with the menu label.
                action: dict[str, Any] = {
                    "type": "postback",
                    "data": postback_data(item.key),
                }
            else:
                action = {"type": "uri", "uri": shop_url}
        else:
            action = {"type": "postback", "data": postback_data(item.key)}

        areas.append({"bounds": area_bounds(item.row, item.column), "action": action})

    return {
        "size": {"width": RICH_MENU_WIDTH, "height": RICH_MENU_HEIGHT},
        "selected": True,
        "name": spec.name,
        "chatBarText": CHAT_BAR_TEXT,
        "areas": areas,
    }

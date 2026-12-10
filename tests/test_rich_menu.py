from __future__ import annotations

import json

import httpx

from app.line.client import LineClient
from app.services.rich_menu_definitions import (
    MENU_SPECS,
    RICH_MENU_HEIGHT,
    RICH_MENU_WIDTH,
    area_bounds,
    build_rich_menu_payload,
    label_for_postback_data,
    postback_data,
    spec_for_role,
)
from scripts.rich_menu import upsert_env
from tests.utils import (
    encode_payload,
    postback_payload,
    sign_body,
)


def test_menu_specs_have_expected_items() -> None:
    expected = {
        "guest": ["輸入邀請碼", "掃描 QRcode"],
        "manager": ["進入店內", "訂單拍照", "切換店家"],
        "foh": ["進入店內", "訂單拍照", "切換店家"],
        "cashier": ["進入店內", "結帳", "切換店家"],
        "host": ["進入店內", "訂單拍照", "切換店家"],
    }

    assert {spec.role for spec in MENU_SPECS} == set(expected)
    for spec in MENU_SPECS:
        assert [item.label for item in spec.items] == expected[spec.role]
        cells = [(item.row, item.column) for item in spec.items]
        assert len(cells) == len(set(cells))
        assert all(0 <= row < 2 and 0 <= column < 3 for row, column in cells)


def test_area_bounds_cover_the_canvas_without_overlap() -> None:
    for row in range(2):
        width = sum(area_bounds(row, column)["width"] for column in range(3))
        assert width == RICH_MENU_WIDTH

    for column in range(3):
        height = sum(area_bounds(row, column)["height"] for row in range(2))
        assert height == RICH_MENU_HEIGHT

    top_left = area_bounds(0, 0)
    top_middle = area_bounds(0, 1)
    top_right = area_bounds(0, 2)
    bottom_left = area_bounds(1, 0)
    assert top_left["x"] == 0
    assert top_left["x"] + top_left["width"] == top_middle["x"]
    assert top_middle["x"] + top_middle["width"] == top_right["x"]
    assert bottom_left["y"] == top_left["y"] + top_left["height"]


def test_guest_and_cashier_payloads_leave_unused_cells_blank() -> None:
    guest = build_rich_menu_payload(spec_for_role("guest"))
    assert guest["name"] == "osr_richmenu_guest"
    assert guest["chatBarText"] == "選單"
    assert guest["size"] == {"width": RICH_MENU_WIDTH, "height": RICH_MENU_HEIGHT}
    assert len(guest["areas"]) == 2
    assert [area["action"]["data"] for area in guest["areas"]] == [
        postback_data("invite_code"),
        postback_data("scan_qr"),
    ]

    cashier = build_rich_menu_payload(spec_for_role("cashier"))
    assert len(cashier["areas"]) == 3
    assert cashier["areas"][1]["action"]["data"] == postback_data("checkout")
    assert cashier["areas"][2]["action"]["data"] == postback_data("switch_shop")


def test_enter_shop_uses_uri_when_configured() -> None:
    payload = build_rich_menu_payload(
        spec_for_role("manager"), "https://example.com/shop"
    )
    enter_shop = payload["areas"][0]
    assert enter_shop["bounds"] == area_bounds(0, 0)
    assert enter_shop["action"] == {"type": "uri", "uri": "https://example.com/shop"}


def test_enter_shop_falls_back_to_postback_without_url() -> None:
    payload = build_rich_menu_payload(spec_for_role("manager"), "")
    assert payload["areas"][0]["action"] == {
        "type": "postback",
        "data": postback_data("enter_shop"),
    }
    assert label_for_postback_data(postback_data("enter_shop")) == "進入店內"


def test_label_lookup_rejects_unknown_data() -> None:
    assert label_for_postback_data(postback_data("snap_order")) == "訂單拍照"
    assert label_for_postback_data("hello") is None
    assert label_for_postback_data(postback_data("unknown")) is None


async def test_postback_replies_with_menu_label(client, line_client) -> None:
    body = encode_payload(postback_payload(postback_data("snap_order")))

    response = await client.post(
        "/webhook",
        content=body,
        headers={"X-Line-Signature": sign_body(body)},
    )

    assert response.status_code == 200
    assert line_client.replies == [("reply-token-1", "訂單拍照")]


async def test_unknown_postback_is_ignored(client, line_client) -> None:
    body = encode_payload(postback_payload(postback_data("unknown")))

    response = await client.post(
        "/webhook",
        content=body,
        headers={"X-Line-Signature": sign_body(body)},
    )

    assert response.status_code == 200
    assert line_client.replies == []


async def test_line_client_rich_menu_calls() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if path == "/v2/bot/richmenu" and request.method == "POST":
            return httpx.Response(200, json={"richMenuId": "richmenu-1"})
        if path == "/v2/bot/richmenu/list":
            return httpx.Response(
                200,
                json={
                    "richmenus": [
                        {"name": "osr_richmenu_guest", "richMenuId": "richmenu-1"}
                    ]
                },
            )
        if path.endswith("/content"):
            return httpx.Response(200, json={})
        if path == "/v2/bot/user/all/richmenu/richmenu-1":
            return httpx.Response(200, json={})
        if path == "/v2/bot/user/all/richmenu" and request.method == "GET":
            return httpx.Response(200, json={"richMenuId": "richmenu-1"})
        if path == "/v2/bot/user/all/richmenu" and request.method == "DELETE":
            return httpx.Response(200, json={})
        if path == "/v2/bot/richmenu/richmenu-1" and request.method == "DELETE":
            return httpx.Response(200, json={})
        return httpx.Response(404, json={"message": "unexpected"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        line = LineClient("test-token", http_client=http_client)
        rich_menu_id = await line.create_rich_menu({"name": "osr_richmenu_guest"})
        assert rich_menu_id == "richmenu-1"
        await line.upload_rich_menu_image(rich_menu_id, b"\x89PNG")
        menus = await line.list_rich_menus()
        await line.set_default_rich_menu(rich_menu_id)
        assert await line.get_default_rich_menu() == "richmenu-1"
        await line.unlink_default_rich_menu()
        await line.delete_rich_menu(rich_menu_id)

    assert menus == [{"name": "osr_richmenu_guest", "richMenuId": "richmenu-1"}]
    assert json.loads(requests[0].content) == {"name": "osr_richmenu_guest"}
    assert requests[0].headers["authorization"] == "Bearer test-token"
    assert requests[1].headers["content-type"] == "image/png"
    assert requests[1].content == b"\x89PNG"
    assert requests[1].url.host == "api-data.line.me"


def test_upsert_env_preserves_other_values(tmp_path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nRICH_MENU_ID_GUEST=old\nOTHER=1\n", encoding="utf-8"
    )

    upsert_env(
        env_file,
        {"RICH_MENU_ID_GUEST": "new", "RICH_MENU_ID_HOST": "host-id"},
    )

    text = env_file.read_text(encoding="utf-8")
    assert "# comment" in text
    assert "RICH_MENU_ID_GUEST=new" in text
    assert "OTHER=1" in text
    assert "RICH_MENU_ID_HOST=host-id" in text
    assert (tmp_path / ".env.bak").is_file()

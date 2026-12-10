from __future__ import annotations

from unittest.mock import AsyncMock, patch

from app.services.invite_service import InviteError
from tests.conftest import FakeLineClient
from tests.utils import encode_payload, message_payload, postback_payload, sign_body


async def _post(client, payload) -> None:
    body = encode_payload(payload)
    response = await client.post(
        "/webhook",
        content=body,
        headers={"X-Line-Signature": sign_body(body)},
    )
    assert response.status_code == 200


async def test_invite_postback_starts_conversation(app, client, line_client: FakeLineClient) -> None:
    app.state.mysql_pool = None

    await _post(client, postback_payload("osr:rm:invite_code"))

    assert line_client.replies[-1][1].startswith("請輸入邀請碼")
    stored = await app.state.redis.hgetall("test:invite_conv:Utestuser")
    assert stored["step"] == "await_code"


async def test_scan_qr_replies_not_available(app, client, line_client: FakeLineClient) -> None:
    app.state.mysql_pool = None

    await _post(client, postback_payload("osr:rm:scan_qr"))

    assert "尚未開放" in line_client.replies[-1][1]


async def test_invite_dialog_submits_code(app, client, line_client: FakeLineClient) -> None:
    app.state.mysql_pool = object()

    with (
        patch(
            "app.line.handlers.ensure_shop_user",
            new_callable=AsyncMock,
            return_value={"defaultRole": "guest"},
        ),
        patch(
            "app.line.handlers.invite_service.submit_invite",
            new_callable=AsyncMock,
            return_value={
                "inviteId": 7,
                "shopId": "shop1",
                "shopName": "One",
                "state": "submitted",
            },
        ) as mock_submit,
    ):
        await _post(client, postback_payload("osr:rm:invite_code"))
        await _post(client, message_payload("abcd2345"))
        assert "暱稱" in line_client.replies[-1][1]

        await _post(client, message_payload(" 小明 "))
        assert "自我介紹" in line_client.replies[-1][1]

        await _post(client, message_payload("跳過"))

    assert "已送出" in line_client.replies[-1][1]
    assert "One" in line_client.replies[-1][1]
    mock_submit.assert_awaited_once()
    args = mock_submit.await_args.args
    assert args[0] is app.state.mysql_pool
    assert args[1:] == ("Utestuser", "ABCD2345", "小明", None)
    assert not await app.state.redis.exists("test:invite_conv:Utestuser")


async def test_invite_dialog_cancel(app, client, line_client: FakeLineClient) -> None:
    app.state.mysql_pool = None

    await _post(client, postback_payload("osr:rm:invite_code"))
    await _post(client, message_payload("取消"))

    assert line_client.replies[-1][1].startswith("已取消")
    assert not await app.state.redis.exists("test:invite_conv:Utestuser")


async def test_invite_dialog_rejects_bad_code_format(
    app, client, line_client: FakeLineClient
) -> None:
    app.state.mysql_pool = None

    await _post(client, postback_payload("osr:rm:invite_code"))
    await _post(client, message_payload("12"))

    assert "格式不正確" in line_client.replies[-1][1]
    stored = await app.state.redis.hgetall("test:invite_conv:Utestuser")
    assert stored["step"] == "await_code"


async def test_invite_dialog_expired_code(app, client, line_client: FakeLineClient) -> None:
    app.state.mysql_pool = object()

    with (
        patch(
            "app.line.handlers.ensure_shop_user",
            new_callable=AsyncMock,
            return_value={"defaultRole": "guest"},
        ),
        patch(
            "app.line.handlers.invite_service.submit_invite",
            new_callable=AsyncMock,
            side_effect=InviteError("invite_expired"),
        ),
    ):
        await _post(client, postback_payload("osr:rm:invite_code"))
        await _post(client, message_payload("abcd2345"))
        await _post(client, message_payload("跳過"))
        await _post(client, message_payload("跳過"))

    assert "已過期" in line_client.replies[-1][1]
    assert not await app.state.redis.exists("test:invite_conv:Utestuser")


async def test_invite_dialog_without_mysql_reports_busy(
    app, client, line_client: FakeLineClient
) -> None:
    app.state.mysql_pool = None

    await _post(client, postback_payload("osr:rm:invite_code"))
    await _post(client, message_payload("abcd2345"))
    await _post(client, message_payload("跳過"))
    await _post(client, message_payload("跳過"))

    assert "暫時無法處理" in line_client.replies[-1][1]

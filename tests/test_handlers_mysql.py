from __future__ import annotations

from unittest.mock import AsyncMock, patch

from app.config import Settings
from app.main import create_app
from tests.conftest import FakeLineClient
from tests.utils import encode_payload, follow_payload, message_payload, sign_body


async def test_follow_with_mysql_pool_calls_ensure_and_links_rich_menu(
    fake_redis, line_client: FakeLineClient
):
    settings = Settings(
        _env_file=None,
        line_channel_secret="test-secret",
        line_channel_access_token="test-token",
        redis_prefix="test:",
        welcome_message="welcome",
        rich_menu_id_guest="richmenu-guest-test",
    )
    app = create_app(settings=settings, redis=fake_redis, line_client=line_client)
    app.state.mysql_pool = object()

    with patch("app.line.handlers.ensure_shop_user", new_callable=AsyncMock) as mock_ensure:
        mock_ensure.return_value = {"defaultRole": "guest", "lineId": "Utestuser", "displayName": "Tester"}

        body = encode_payload(follow_payload())
        from httpx import ASGITransport, AsyncClient

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.post(
                "/webhook",
                content=body,
                headers={"X-Line-Signature": sign_body(body)},
            )

        assert response.status_code == 200
        mock_ensure.assert_called_once()
        call_args = mock_ensure.call_args
        assert call_args[0][1] == "Utestuser"
        assert ("Utestuser", "richmenu-guest-test") in line_client.link_calls


async def test_follow_with_mysql_pool_none_skips_ensure(fake_redis, line_client: FakeLineClient):
    settings = Settings(
        _env_file=None,
        line_channel_secret="test-secret",
        line_channel_access_token="test-token",
        redis_prefix="test:",
        welcome_message="welcome",
    )
    app = create_app(settings=settings, redis=fake_redis, line_client=line_client)
    app.state.mysql_pool = None

    with patch("app.line.handlers.ensure_shop_user", new_callable=AsyncMock) as mock_ensure:
        body = encode_payload(follow_payload())
        from httpx import ASGITransport, AsyncClient

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.post(
                "/webhook",
                content=body,
                headers={"X-Line-Signature": sign_body(body)},
            )

        assert response.status_code == 200
        mock_ensure.assert_not_called()


async def test_message_test_with_mysql_pool_calls_ensure(fake_redis, line_client: FakeLineClient):
    settings = Settings(
        _env_file=None,
        line_channel_secret="test-secret",
        line_channel_access_token="test-token",
        redis_prefix="test:",
        welcome_message="welcome",
        rich_menu_id_manager="richmenu-mgr-test",
    )
    app = create_app(settings=settings, redis=fake_redis, line_client=line_client)
    app.state.mysql_pool = object()

    with patch("app.line.handlers.ensure_shop_user", new_callable=AsyncMock) as mock_ensure:
        mock_ensure.return_value = {"defaultRole": "manager", "lineId": "Utestuser"}

        body = encode_payload(message_payload("test"))
        from httpx import ASGITransport, AsyncClient

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.post(
                "/webhook",
                content=body,
                headers={"X-Line-Signature": sign_body(body)},
            )

        assert response.status_code == 200
        assert len(line_client.replies) == 1
        mock_ensure.assert_called_once()
        assert ("Utestuser", "richmenu-mgr-test") in line_client.link_calls

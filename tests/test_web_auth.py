from __future__ import annotations

from unittest.mock import AsyncMock, patch

import httpx
import pytest

from app.config import Settings
from app.services.web_auth import WebAuthError, resolve_line_user_id


def _settings() -> Settings:
    return Settings(_env_file=None, line_api_base_url="https://api.line.me")


async def test_resolve_line_user_id_calls_profile_api() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers.get("Authorization", "")
        return httpx.Response(200, json={"userId": "Uowner", "displayName": "Owner"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        user_id = await resolve_line_user_id("liff-token", _settings(), client=http_client)

    assert user_id == "Uowner"
    assert seen["url"] == "https://api.line.me/v2/profile"
    assert seen["authorization"] == "Bearer liff-token"


async def test_resolve_line_user_id_rejects_non_200() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(401, json={}))
    async with httpx.AsyncClient(transport=transport) as http_client:
        with pytest.raises(WebAuthError):
            await resolve_line_user_id("bad-token", _settings(), client=http_client)


async def test_owner_api_maps_invalid_token_to_401(app, client) -> None:
    with patch(
        "app.deps.resolve_line_user_id",
        new_callable=AsyncMock,
        side_effect=WebAuthError("nope"),
    ):
        response = await client.get(
            "/api/owner/invites/pending",
            headers={"Authorization": "Bearer bad-token"},
        )

    assert response.status_code == 401

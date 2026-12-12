from __future__ import annotations

from typing import Any

import fakeredis.aioredis
import httpx
import pytest
from fastapi import FastAPI

from app.config import Settings
from app.main import create_app


class FakeLineClient:
    def __init__(self) -> None:
        self.profile_calls: list[str] = []
        self.replies: list[tuple[str, str]] = []
        self.link_calls: list[tuple[str, str]] = []
        self.profile_error: Exception | None = None
        self.reply_error: Exception | None = None
        self.link_error: Exception | None = None

    async def get_profile(self, user_id: str) -> dict[str, Any]:
        self.profile_calls.append(user_id)
        if self.profile_error:
            raise self.profile_error
        return {
            "userId": user_id,
            "displayName": "Tester",
            "pictureUrl": "https://example.com/avatar.png",
            "statusMessage": "hello",
        }

    async def reply_text(self, reply_token: str, text: str) -> None:
        if self.reply_error:
            raise self.reply_error
        self.replies.append((reply_token, text))

    async def link_rich_menu(self, user_id: str, rich_menu_id: str) -> None:
        if self.link_error:
            raise self.link_error
        self.link_calls.append((user_id, rich_menu_id))

    async def aclose(self) -> None:
        return None


@pytest.fixture
def settings() -> Settings:
    return Settings(
        _env_file=None,
        line_channel_secret="test-secret",
        line_channel_access_token="test-token",
        redis_prefix="test:",
        welcome_message="welcome",
        login_failure_delay_ms=0,
        login_blocked_delay_ms=0,
    )


@pytest.fixture
async def fake_redis():
    redis = fakeredis.aioredis.FakeRedis(decode_responses=True)
    try:
        yield redis
    finally:
        await redis.aclose()


@pytest.fixture
def line_client() -> FakeLineClient:
    return FakeLineClient()


@pytest.fixture
def app(settings: Settings, fake_redis, line_client: FakeLineClient) -> FastAPI:
    return create_app(settings=settings, redis=fake_redis, line_client=line_client)


@pytest.fixture
async def client(app: FastAPI):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client

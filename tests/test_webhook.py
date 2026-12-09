from __future__ import annotations

import re

import httpx

from app.config import Settings
from app.main import create_app
from tests.utils import (
    encode_payload,
    follow_payload,
    message_payload,
    sign_body,
    unfollow_payload,
)

REPLY_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \([+-]\d{2}:\d{2}\)\nwelcome$"
)


async def test_healthz(client) -> None:
    response = await client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "redis": "ok"}


async def test_index_uses_redis_session(client, fake_redis) -> None:
    first = await client.get("/")
    assert first.status_code == 200
    sid = first.cookies.get("osr_sid")
    assert sid
    assert await fake_redis.keys("test:session:*") == [f"test:session:{sid}"]

    second = await client.get("/")
    assert second.status_code == 200
    assert second.cookies.get("osr_sid") == sid
    assert len(await fake_redis.keys("test:session:*")) == 1


async def test_follow_event_replies_welcome(client, fake_redis, line_client) -> None:
    payload = follow_payload()
    body = encode_payload(payload)

    response = await client.post(
        "/webhook",
        content=body,
        headers={"X-Line-Signature": sign_body(body)},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert line_client.replies == [("reply-token-1", "welcome")]
    assert line_client.profile_calls == ["Utestuser"]

    stored = await fake_redis.hgetall("test:user:Utestuser")
    assert stored["user_id"] == "Utestuser"
    assert stored["displayName"] == "Tester"
    assert stored["follow_status"] == "active"
    assert stored["first_follow_at"]
    assert await fake_redis.get("test:stat:follows") == "1"
    assert await fake_redis.ttl("test:user:Utestuser") > 0
    assert await fake_redis.ttl("test:event:" + payload["events"][0]["webhookEventId"]) > 0


async def test_duplicate_event_is_processed_once(client, fake_redis, line_client) -> None:
    payload = follow_payload(event_id="duplicate-event-id")
    body = encode_payload(payload)
    headers = {"X-Line-Signature": sign_body(body)}

    first = await client.post("/webhook", content=body, headers=headers)
    second = await client.post("/webhook", content=body, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(line_client.replies) == 1
    assert await fake_redis.get("test:stat:follows") == "1"


async def test_invalid_signature_is_rejected(client, fake_redis, line_client) -> None:
    body = encode_payload(follow_payload())

    response = await client.post(
        "/webhook",
        content=body,
        headers={"X-Line-Signature": "invalid"},
    )

    assert response.status_code == 403
    assert line_client.replies == []
    assert await fake_redis.keys("test:*") == []


async def test_empty_events_verification_request(client) -> None:
    body = encode_payload({"destination": "Udestination", "events": []})

    response = await client.post(
        "/webhook",
        content=body,
        headers={"X-Line-Signature": sign_body(body)},
    )

    assert response.status_code == 200


async def test_unfollow_event_updates_status(client, fake_redis) -> None:
    follow = encode_payload(follow_payload())
    await client.post("/webhook", content=follow, headers={"X-Line-Signature": sign_body(follow)})

    unfollow = encode_payload(unfollow_payload())
    response = await client.post(
        "/webhook",
        content=unfollow,
        headers={"X-Line-Signature": sign_body(unfollow)},
    )

    assert response.status_code == 200
    stored = await fake_redis.hgetall("test:user:Utestuser")
    assert stored["follow_status"] == "inactive"


async def test_test_command_replies_with_time_and_welcome(
    client, fake_redis, line_client
) -> None:
    body = encode_payload(message_payload("test"))

    response = await client.post(
        "/webhook",
        content=body,
        headers={"X-Line-Signature": sign_body(body)},
    )

    assert response.status_code == 200
    assert len(line_client.replies) == 1
    reply_token, text = line_client.replies[0]
    assert reply_token == "reply-token-1"
    assert REPLY_TIMESTAMP_RE.match(text), text

    stored = await fake_redis.hgetall("test:user:Utestuser")
    assert stored["user_id"] == "Utestuser"
    assert stored["displayName"] == "Tester"
    assert stored["follow_status"] == "active"
    assert stored["last_event_at"]


async def test_ping_command_is_case_insensitive(client, line_client) -> None:
    body = encode_payload(message_payload("  PING  "))

    response = await client.post(
        "/webhook",
        content=body,
        headers={"X-Line-Signature": sign_body(body)},
    )

    assert response.status_code == 200
    assert len(line_client.replies) == 1
    assert line_client.replies[0][1].endswith("\nwelcome")


async def test_other_message_is_ignored(client, fake_redis, line_client) -> None:
    body = encode_payload(message_payload("hello"))

    response = await client.post(
        "/webhook",
        content=body,
        headers={"X-Line-Signature": sign_body(body)},
    )

    assert response.status_code == 200
    assert line_client.replies == []
    # Unified ensure: user interaction still updates Redis user record (no reply)
    stored = await fake_redis.hgetall("test:user:Utestuser")
    assert stored.get("user_id") == "Utestuser"


async def test_duplicate_message_event_replies_once(client, line_client) -> None:
    body = encode_payload(message_payload("test", event_id="duplicate-message-id"))
    headers = {"X-Line-Signature": sign_body(body)}

    first = await client.post("/webhook", content=body, headers=headers)
    second = await client.post("/webhook", content=body, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(line_client.replies) == 1


async def test_missing_channel_secret_returns_500(fake_redis, line_client) -> None:
    settings = Settings(
        _env_file=None,
        line_channel_secret="",
        line_channel_access_token="test-token",
        redis_prefix="test:",
    )
    app = create_app(settings=settings, redis=fake_redis, line_client=line_client)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        body = encode_payload(follow_payload())
        response = await client.post(
            "/webhook",
            content=body,
            headers={"X-Line-Signature": sign_body(body)},
        )

    assert response.status_code == 500

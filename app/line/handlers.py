from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from redis.asyncio import Redis

from app.config import Settings
from app.line.client import LineAPIError, LineClient

logger = logging.getLogger(__name__)

PROFILE_FIELDS = ("displayName", "pictureUrl", "statusMessage")
TEST_COMMANDS = {"test", "ping"}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _now_local_display() -> str:
    now = datetime.now().astimezone()
    offset = now.strftime("%z")
    if len(offset) == 5:
        offset = f"{offset[:3]}:{offset[3:]}"
    return f"{now.strftime('%Y-%m-%d %H:%M:%S')} ({offset})"


def user_key(settings: Settings, user_id: str) -> str:
    return f"{settings.redis_prefix}user:{user_id}"


async def _store_user(
    redis: Redis,
    line: LineClient,
    settings: Settings,
    user_id: str,
    *,
    follow_status: str | None = "active",
    mark_follow: bool = False,
) -> dict[str, Any]:
    now = _now_iso()
    key = user_key(settings, user_id)

    profile: dict[str, Any] = {}
    try:
        profile = await line.get_profile(user_id)
    except (LineAPIError, httpx.HTTPError) as exc:
        logger.warning("failed to fetch profile for %s: %s", user_id, exc)

    mapping: dict[str, Any] = {
        "user_id": user_id,
        "last_event_at": now,
    }
    if follow_status is not None:
        mapping["follow_status"] = follow_status
    for field in PROFILE_FIELDS:
        if profile.get(field):
            mapping[field] = profile[field]

    await redis.hset(key, mapping=mapping)
    if mark_follow:
        await redis.hsetnx(key, "first_follow_at", now)
    await redis.expire(key, settings.user_data_ttl_seconds)
    return profile


async def handle_follow(
    redis: Redis,
    line: LineClient,
    settings: Settings,
    event: dict[str, Any],
) -> None:
    user_id = (event.get("source") or {}).get("userId")
    if not user_id:
        logger.warning("follow event has no userId (event=%s)", event.get("webhookEventId"))
        return

    profile = await _store_user(
        redis,
        line,
        settings,
        user_id,
        follow_status="active",
        mark_follow=True,
    )
    await redis.incr(f"{settings.redis_prefix}stat:follows")

    logger.info(
        "stored follow event: user=%s display_name=%s",
        user_id,
        profile.get("displayName", ""),
    )

    reply_token = event.get("replyToken")
    if not reply_token:
        logger.warning("follow event has no replyToken (user=%s)", user_id)
        return

    try:
        await line.reply_text(reply_token, settings.welcome_message)
    except (LineAPIError, httpx.HTTPError) as exc:
        logger.warning("failed to send welcome reply to %s: %s", user_id, exc)


async def handle_message(
    redis: Redis,
    line: LineClient,
    settings: Settings,
    event: dict[str, Any],
) -> None:
    message = event.get("message") or {}
    if message.get("type") != "text":
        return

    text = str(message.get("text", "")).strip().lower()
    if text not in TEST_COMMANDS:
        logger.debug("ignored message text (command=%r)", text[:20])
        return

    user_id = (event.get("source") or {}).get("userId")
    if user_id:
        await _store_user(redis, line, settings, user_id, follow_status="active")

    logger.info("test command received: command=%s user=%s", text, user_id)

    reply_token = event.get("replyToken")
    if not reply_token:
        logger.warning("message event has no replyToken (user=%s)", user_id)
        return

    reply_text = f"{_now_local_display()}\n{settings.welcome_message}"
    try:
        await line.reply_text(reply_token, reply_text)
    except (LineAPIError, httpx.HTTPError) as exc:
        logger.warning("failed to send test reply to %s: %s", user_id, exc)


async def handle_unfollow(
    redis: Redis,
    settings: Settings,
    event: dict[str, Any],
) -> None:
    user_id = (event.get("source") or {}).get("userId")
    if not user_id:
        logger.warning("unfollow event has no userId (event=%s)", event.get("webhookEventId"))
        return

    key = user_key(settings, user_id)
    await redis.hset(
        key,
        mapping={
            "user_id": user_id,
            "follow_status": "inactive",
            "last_event_at": _now_iso(),
        },
    )
    await redis.expire(key, settings.user_data_ttl_seconds)
    logger.info("stored unfollow event: user=%s", user_id)

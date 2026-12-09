from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from redis.asyncio import Redis

from app.config import Settings
from app.line.client import LineAPIError, LineClient
from app.services.rich_menu_definitions import label_for_postback_data
from app.services.rich_menu_service import rich_menu_id_for_role
from app.services.shop_user_service import ensure_shop_user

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
    mysql_pool=None,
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

    # Unified ensure + link rich menu
    if mysql_pool is not None:
        try:
            shop_user = await ensure_shop_user(mysql_pool, user_id, profile.get("displayName"))
            role = shop_user.get("defaultRole") or "guest"
            rich_menu_id = rich_menu_id_for_role(settings, role)
            if rich_menu_id:
                try:
                    await line.link_rich_menu(user_id, rich_menu_id)
                    logger.info("linked rich menu for user=%s role=%s", user_id, role)
                except (LineAPIError, httpx.HTTPError) as exc:
                    logger.warning("failed to link rich menu for %s: %s", user_id, exc)
        except Exception:
            logger.exception("failed to ensure/shop-user flow for user=%s", user_id)
    else:
        logger.warning("MySQL pool not available; skip shopUserInfo ensure for user=%s", user_id)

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
    mysql_pool=None,
) -> None:
    message = event.get("message") or {}
    if message.get("type") != "text":
        return

    text = str(message.get("text", "")).strip().lower()
    user_id = (event.get("source") or {}).get("userId")

    # Unified ensure on all message interactions (best-effort)
    if user_id:
        try:
            profile = await _store_user(redis, line, settings, user_id, follow_status="active")
        except Exception:
            logger.exception("failed to store/fetch profile for message user=%s", user_id)
            profile = {}
        if mysql_pool is not None:
            try:
                shop_user = await ensure_shop_user(mysql_pool, user_id, profile.get("displayName"))
                role = shop_user.get("defaultRole") or "guest"
                rich_menu_id = rich_menu_id_for_role(settings, role)
                if rich_menu_id:
                    try:
                        await line.link_rich_menu(user_id, rich_menu_id)
                    except (LineAPIError, httpx.HTTPError) as exc:
                        logger.warning("failed to link rich menu for %s: %s", user_id, exc)
            except Exception:
                logger.exception("failed to ensure shop user on message for user=%s", user_id)

    if text not in TEST_COMMANDS:
        logger.debug("ignored message text (command=%r)", text[:20])
        return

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


async def handle_postback(
    redis: Redis,
    line: LineClient,
    settings: Settings,
    event: dict[str, Any],
    mysql_pool=None,
) -> None:
    """Handle rich menu taps."""
    postback = event.get("postback") or {}
    data = str(postback.get("data") or "")
    user_id = (event.get("source") or {}).get("userId")
    label = label_for_postback_data(data)

    # Unified ensure on all interaction entries (best-effort)
    if user_id:
        try:
            profile = await _store_user(redis, line, settings, user_id, follow_status="active")
        except Exception:
            logger.exception("failed to store/fetch profile for postback user=%s", user_id)
            profile = {}
        if mysql_pool is not None:
            try:
                shop_user = await ensure_shop_user(mysql_pool, user_id, profile.get("displayName"))
                role = shop_user.get("defaultRole") or "guest"
                rich_menu_id = rich_menu_id_for_role(settings, role)
                if rich_menu_id:
                    try:
                        await line.link_rich_menu(user_id, rich_menu_id)
                    except (LineAPIError, httpx.HTTPError) as exc:
                        logger.warning("failed to link rich menu for %s: %s", user_id, exc)
            except Exception:
                logger.exception("failed to ensure shop user on postback for user=%s", user_id)

    if label is None:
        logger.debug("ignored postback data (user=%s)", user_id)
        return

    logger.info("menu postback: user=%s data=%r", user_id, data[:80])

    reply_token = event.get("replyToken")
    if not reply_token:
        logger.warning("postback event has no replyToken (user=%s)", user_id)
        return

    try:
        await line.reply_text(reply_token, label)
    except (LineAPIError, httpx.HTTPError) as exc:
        logger.warning("failed to send postback reply to %s: %s", user_id, exc)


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

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import httpx
from redis.asyncio import Redis

from app.config import Settings
from app.line.client import LineAPIError, LineClient
from app.services import invite_service
from app.services.invite_service import InviteError
from app.services.rich_menu_definitions import (
    label_for_postback_data,
    postback_data,
    POSTBACK_PREFIX,
)
from app.services.rich_menu_service import rich_menu_id_for_role
from app.services.shop_user_service import (
    ensure_shop_user,
    list_user_shops,
    switch_default_shop,
)

logger = logging.getLogger(__name__)

PROFILE_FIELDS = ("displayName", "pictureUrl", "statusMessage")
TEST_COMMANDS = {"test", "ping"}
CANCEL_COMMANDS = {"取消", "cancel"}
SKIP_COMMANDS = {"跳過", "skip"}

INVITE_STEP_CODE = "await_code"
INVITE_STEP_NICKNAME = "await_nickname"
INVITE_STEP_DESCRIPTION = "await_description"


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


async def _reply_text(
    line: LineClient,
    reply_token: str | None,
    text: str,
    user_id: str | None,
) -> None:
    if not reply_token:
        logger.warning("event has no replyToken (user=%s)", user_id)
        return
    try:
        await line.reply_text(reply_token, text)
    except (LineAPIError, httpx.HTTPError) as exc:
        logger.warning("failed to send reply to %s: %s", user_id, exc)


def invite_conversation_key(settings: Settings, user_id: str) -> str:
    return f"{settings.redis_prefix}invite_conv:{user_id}"


def _normalize_invite_code(raw: str) -> str:
    # Accept codes copied with spaces; LINE input often includes them.
    return "".join(str(raw or "").split()).upper()


async def _start_invite_conversation(redis: Redis, settings: Settings, user_id: str) -> str:
    key = invite_conversation_key(settings, user_id)
    await redis.delete(key)
    await redis.hset(key, mapping={"step": INVITE_STEP_CODE})
    await redis.expire(key, settings.invite_conversation_ttl_seconds)
    return key


async def _handle_invite_conversation(
    redis: Redis,
    line: LineClient,
    settings: Settings,
    event: dict[str, Any],
    user_id: str,
    raw_text: str,
    mysql_pool=None,
) -> bool:
    """Consume the message when the user is inside the invite-code dialogue."""
    key = invite_conversation_key(settings, user_id)
    step = await redis.hget(key, "step")
    if not step:
        return False

    reply_token = event.get("replyToken")
    text = raw_text.strip()
    lowered = text.lower()

    if lowered in CANCEL_COMMANDS:
        await redis.delete(key)
        await _reply_text(line, reply_token, "已取消邀請碼輸入。", user_id)
        return True

    if step == INVITE_STEP_CODE:
        code = _normalize_invite_code(text)
        if len(code) < 4 or len(code) > 32 or not code.isalnum():
            await redis.expire(key, settings.invite_conversation_ttl_seconds)
            await _reply_text(
                line,
                reply_token,
                "邀請碼格式不正確，請重新輸入（或輸入「取消」）。",
                user_id,
            )
            return True

        await redis.hset(key, mapping={"step": INVITE_STEP_NICKNAME, "code": code})
        await redis.expire(key, settings.invite_conversation_ttl_seconds)
        await _reply_text(
            line,
            reply_token,
            "請輸入要讓店長看到的暱稱（最多 64 字；可輸入「跳過」）。",
            user_id,
        )
        return True

    if step == INVITE_STEP_NICKNAME:
        nickname = None if lowered in SKIP_COMMANDS else text
        await redis.hset(key, mapping={"step": INVITE_STEP_DESCRIPTION})
        if nickname:
            await redis.hset(key, mapping={"nickname": nickname})
        else:
            await redis.hdel(key, "nickname")
        await redis.expire(key, settings.invite_conversation_ttl_seconds)
        await _reply_text(
            line,
            reply_token,
            "請輸入一句自我介紹（最多 255 字；可輸入「跳過」）。",
            user_id,
        )
        return True

    if step == INVITE_STEP_DESCRIPTION:
        description = None if lowered in SKIP_COMMANDS else text
        fields = await redis.hgetall(key)
        code = fields.get("code")

        if not code:
            await redis.delete(key)
            await _reply_text(
                line,
                reply_token,
                "邀請碼流程已失效，請重新點選「輸入邀請碼」。",
                user_id,
            )
            return True

        if mysql_pool is None:
            await redis.delete(key)
            await _reply_text(
                line,
                reply_token,
                "系統暫時無法處理，請稍後再試。",
                user_id,
            )
            return True

        try:
            result = await invite_service.submit_invite(
                mysql_pool,
                user_id,
                code,
                fields.get("nickname"),
                description,
            )
        except InviteError as exc:
            if exc.code in {"invite_not_found", "invalid_code"}:
                await redis.delete(key)
                await redis.hset(key, mapping={"step": INVITE_STEP_CODE})
                await redis.expire(key, settings.invite_conversation_ttl_seconds)
                await _reply_text(
                    line,
                    reply_token,
                    "邀請碼不正確，請重新輸入（或輸入「取消」）。",
                    user_id,
                )
            elif exc.code == "invite_expired":
                await redis.delete(key)
                await _reply_text(
                    line,
                    reply_token,
                    "此邀請碼已過期，請向店長重新索取。",
                    user_id,
                )
            elif exc.code in {"invite_used", "invalid_state"}:
                await redis.delete(key)
                await _reply_text(
                    line,
                    reply_token,
                    "此邀請碼已被使用或已送出，請向店長確認。",
                    user_id,
                )
            else:
                await redis.delete(key)
                logger.warning("invite submission failed for user=%s code=%s", user_id, exc.code)
                await _reply_text(
                    line,
                    reply_token,
                    "系統暫時無法處理，請稍後再試。",
                    user_id,
                )
            return True
        except Exception:
            await redis.delete(key)
            logger.exception("invite submission crashed for user=%s", user_id)
            await _reply_text(
                line,
                reply_token,
                "系統暫時無法處理，請稍後再試。",
                user_id,
            )
            return True

        await redis.delete(key)
        shop_name = result.get("shopName") or result.get("shopId") or "店家"
        await _reply_text(
            line,
            reply_token,
            f"已送出邀請碼 {code}，店家「{shop_name}」等待店長確認。",
            user_id,
        )
        logger.info("invite submitted: user=%s shop=%s", user_id, result.get("shopId"))
        return True

    # Unknown step: drop the conversation so the user can start again.
    await redis.delete(key)
    await _reply_text(
        line,
        reply_token,
        "邀請碼流程已失效，請重新點選「輸入邀請碼」。",
        user_id,
    )
    return True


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

    raw_text = str(message.get("text", "")).strip()
    text = raw_text.lower()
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

    # Invite-code dialogue consumes the message while it is active.
    if user_id and await _handle_invite_conversation(
        redis,
        line,
        settings,
        event,
        user_id,
        raw_text,
        mysql_pool,
    ):
        return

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

    reply_token = event.get("replyToken")

    if data == postback_data("invite_code"):
        if not user_id:
            logger.warning("invite-code postback has no userId")
            return
        await _start_invite_conversation(redis, settings, user_id)
        logger.info("started invite conversation: user=%s", user_id)
        await _reply_text(
            line,
            reply_token,
            "請輸入邀請碼（可輸入「取消」離開）。",
            user_id,
        )
        return

    if data == postback_data("scan_qr"):
        await _reply_text(
            line,
            reply_token,
            "掃描 QRcode 尚未開放，請改用「輸入邀請碼」。",
            user_id,
        )
        return

    if data == postback_data("switch_shop"):
        if not user_id:
            logger.warning("switch-shop postback has no userId")
            return
        if mysql_pool is None:
            await _reply_text(line, reply_token, "系統暫時無法切換店家，請稍後再試。", user_id)
            return
        try:
            shops = await list_user_shops(mysql_pool, user_id)
        except Exception:
            logger.exception("failed to list user shops for %s", user_id)
            await _reply_text(line, reply_token, "無法取得店家清單，請稍後再試。", user_id)
            return
        if not shops:
            await _reply_text(line, reply_token, "您尚未加入任何店家。", user_id)
            return
        # Build quick reply
        items = []
        for shop in shops[:13]:  # LINE quick reply max 13
            shop_id = shop["shopId"]
            shop_name = shop.get("shopName") or shop_id
            role_id = shop.get("roleId") or ""
            label = f"{shop_name} ({role_id})" if role_id else shop_name
            items.append({
                "type": "action",
                "action": {
                    "type": "postback",
                    "label": label[:20],  # LINE quick reply label limit
                    "data": f"{POSTBACK_PREFIX}switch_shop:confirm:{shop_id}",
                    "displayText": f"切換至 {shop_name}",
                },
            })
        if not reply_token:
            logger.warning("postback event has no replyToken (user=%s)", user_id)
            return
        try:
            await line.reply_messages(
                reply_token,
                [
                    {
                        "type": "text",
                        "text": "請選擇要切換的店家：",
                        "quickReply": {"items": items},
                    }
                ],
            )
        except (LineAPIError, httpx.HTTPError) as exc:
            logger.warning("failed to send switch shop reply to %s: %s", user_id, exc)
        return

    if data.startswith(f"{POSTBACK_PREFIX}switch_shop:confirm:"):
        if not user_id:
            logger.warning("switch-shop confirm has no userId")
            return
        if mysql_pool is None:
            await _reply_text(line, reply_token, "系統暫時無法切換店家，請稍後再試。", user_id)
            return
        target_shop_id = data[len(f"{POSTBACK_PREFIX}switch_shop:confirm:"):]
        try:
            updated = await switch_default_shop(mysql_pool, user_id, target_shop_id)
        except Exception:
            logger.exception("failed to switch default shop for %s to %s", user_id, target_shop_id)
            await _reply_text(line, reply_token, "切換店家失敗，請稍後再試。", user_id)
            return
        if not updated:
            await _reply_text(line, reply_token, "切換失敗：您未加入該店家或店家不存在。", user_id)
            return
        # Re-link rich menu
        role = updated.get("defaultRole") or "guest"
        rich_menu_id = rich_menu_id_for_role(settings, role)
        if rich_menu_id:
            try:
                await line.link_rich_menu(user_id, rich_menu_id)
            except (LineAPIError, httpx.HTTPError) as exc:
                logger.warning("failed to link rich menu after switch for %s: %s", user_id, exc)
        await _reply_text(
            line,
            reply_token,
            f"已切換至店家 {target_shop_id}（角色：{role}）。",
            user_id,
        )
        logger.info("switched shop for user=%s to %s role=%s", user_id, target_shop_id, role)
        return

    if label is None:
        logger.debug("ignored postback data (user=%s)", user_id)
        return

    logger.info("menu postback: user=%s data=%r", user_id, data[:80])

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

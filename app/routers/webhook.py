from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.config import Settings
from app.deps import get_app_settings, get_line_client, get_redis
from app.line.client import LineClient
from app.line.handlers import (
    handle_follow,
    handle_message,
    handle_postback,
    handle_unfollow,
)
from app.line.security import verify_signature

logger = logging.getLogger(__name__)
router = APIRouter()


def _event_id(event: dict[str, Any]) -> str:
    event_id = event.get("webhookEventId")
    if event_id:
        return str(event_id)
    source = event.get("source") or {}
    return f"{event.get('type')}:{event.get('timestamp')}:{source.get('userId', '')}"


@router.post("/webhook")
async def line_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    redis: Redis = Depends(get_redis),
    line: LineClient = Depends(get_line_client),
    settings: Settings = Depends(get_app_settings),
) -> JSONResponse:
    if not settings.line_channel_secret:
        logger.error("LINE_CHANNEL_SECRET is not configured; refusing webhook")
        return JSONResponse(
            status_code=500,
            content={"detail": "LINE_CHANNEL_SECRET is not configured"},
        )

    body = await request.body()
    signature = request.headers.get("X-Line-Signature")
    if not verify_signature(body, signature, settings.line_channel_secret):
        client_host = request.client.host if request.client else "unknown"
        logger.warning("rejected webhook with invalid signature from %s", client_host)
        return JSONResponse(status_code=403, content={"detail": "invalid signature"})

    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return JSONResponse(status_code=400, content={"detail": "invalid JSON"})

    events = payload.get("events")
    if not isinstance(events, list):
        return JSONResponse(status_code=400, content={"detail": "events must be a list"})

    for event in events:
        if not isinstance(event, dict):
            continue

        event_id = _event_id(event)
        dedupe_key = f"{settings.redis_prefix}event:{event_id}"
        is_first_delivery = await redis.set(
            dedupe_key,
            "1",
            nx=True,
            ex=settings.webhook_dedupe_ttl_seconds,
        )
        if not is_first_delivery:
            logger.info("skipped duplicate webhook event: %s", event_id)
            continue

        event_type = event.get("type")
        mysql_pool = getattr(request.app.state, "mysql_pool", None)
        if event_type == "follow":
            background_tasks.add_task(handle_follow, redis, line, settings, event, mysql_pool)
        elif event_type == "unfollow":
            background_tasks.add_task(handle_unfollow, redis, settings, event)
        elif event_type == "message":
            background_tasks.add_task(handle_message, redis, line, settings, event, mysql_pool)
        elif event_type == "postback":
            background_tasks.add_task(handle_postback, redis, line, settings, event, mysql_pool)
        else:
            logger.debug("ignored webhook event type: %s", event_type)

    return JSONResponse(status_code=200, content={"status": "ok"})

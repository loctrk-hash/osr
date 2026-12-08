from __future__ import annotations

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.deps import get_redis

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get("/healthz")
async def healthz(redis: Redis = Depends(get_redis)) -> JSONResponse:
    try:
        await redis.ping()
    except Exception:
        logger.exception("Redis health check failed")
        return JSONResponse(
            status_code=503,
            content={"status": "error", "redis": "unavailable"},
        )
    return JSONResponse(
        status_code=200,
        content={"status": "ok", "redis": "ok"},
    )

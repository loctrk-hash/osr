from __future__ import annotations

from fastapi import Request
from redis.asyncio import Redis

from app.config import Settings
from app.line.client import LineClient


def get_redis(request: Request) -> Redis:
    return request.app.state.redis


def get_line_client(request: Request) -> LineClient:
    return request.app.state.line_client


def get_app_settings(request: Request) -> Settings:
    return request.app.state.settings

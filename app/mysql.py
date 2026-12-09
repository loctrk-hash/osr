from __future__ import annotations

import aiomysql

from app.config import Settings


async def create_mysql_pool(settings: Settings) -> aiomysql.Pool:
    return await aiomysql.create_pool(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        db=settings.mysql_database,
        autocommit=True,
        charset="utf8mb4",
        minsize=1,
        maxsize=5,
    )


async def set_session_timezone(conn) -> None:
    async with conn.cursor() as cur:
        await cur.execute("SET time_zone = '+00:00'")

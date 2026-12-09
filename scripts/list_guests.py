#!/usr/bin/env python3
"""
List guest users (shopUserInfo with defaultRole='guest' or defaultShop/defaultRole NULL context)
for Phase 2 onboarding convenience.

Usage (from repo root):
  .venv/bin/python scripts/list_guests.py
  .venv/bin/python scripts/list_guests.py --limit 50
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import aiomysql

from app.config import get_settings
from app.mysql import create_mysql_pool


async def run(limit: int) -> int:
    settings = get_settings()
    pool = await create_mysql_pool(settings)
    try:
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                await cur.execute("SET time_zone = '+00:00'")
            async with conn.cursor(aiomysql.DictCursor) as cur:
                await cur.execute(
                    """
                    SELECT lineId, lineDispName, nickName, defaultShop, defaultRole, lastLoginAt, createdAt
                    FROM shopUserInfo
                    WHERE defaultRole = 'guest' OR (defaultShop IS NULL AND defaultRole IS NULL)
                    ORDER BY createdAt DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
                rows = await cur.fetchall()
        if not rows:
            print("No guests found.")
            return 0
        print(f"{'lineId':<30} {'lineDispName':<20} {'defaultRole':<12} {'defaultShop':<12} lastLoginAt")
        for r in rows:
            print(
                f"{(r['lineId'] or ''):<30} "
                f"{(r['lineDispName'] or '')[:20]:<20} "
                f"{(r['defaultRole'] or ''):<12} "
                f"{(r['defaultShop'] or ''):<12} "
                f"{r['lastLoginAt']}"
            )
        return 0
    finally:
        pool.close()
        await pool.wait_closed()


def main() -> None:
    parser = argparse.ArgumentParser(description="List guest shop users.")
    parser.add_argument("--limit", type=int, default=30)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args.limit)))


if __name__ == "__main__":
    main()

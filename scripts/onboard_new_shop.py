#!/usr/bin/env python3
"""
Phase 2 helper: onboard a new shop and assign an existing guest LINE user as manager.

Typical flow (matches project docs):
  1) Owner adds the LINE bot (becomes guest in shopUserInfo via bot flow).
  2) You run this script with the owner's LINE user id (lineId).
  3) Script creates pfShopControl + shopInfo, links user in userShop (role=manager),
     and sets shopUserInfo.defaultShop/defaultRole only if they are NULL (rule 8b).

Usage (from repo root):
  .venv/bin/python scripts/onboard_new_shop.py \\
    --owner-line-uid Uxxxx... \\
    --shop-id shop001 \\
    --shop-name "範例店" \\
    --contact1 "owner-contact" \\
    [--boss-name "..."] [--boss-tel "..."] [--contact2 "..."] [--shop-tel "..."] [--shop-addr "..."]

Add --dry-run to only check preconditions and print planned writes; nothing is written
(the transaction is rolled back before any INSERT/UPDATE).

Requires .env with MYSQL_* set.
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


async def run(args: argparse.Namespace) -> int:
    settings = get_settings()
    pool = await create_mysql_pool(settings)
    try:
        async with pool.acquire() as conn:
            await conn.begin()
            try:
                async with conn.cursor() as cur:
                    await cur.execute("SET time_zone = '+00:00'")

                async with conn.cursor(aiomysql.DictCursor) as cur:
                    # 1) Find owner in shopUserInfo
                    await cur.execute(
                        "SELECT id, lineId, defaultShop, defaultRole FROM shopUserInfo WHERE lineId = %s",
                        (args.owner_line_uid,),
                    )
                    owner = await cur.fetchone()
                    if not owner:
                        print(f"ERROR: shopUserInfo not found for lineId={args.owner_line_uid}", file=sys.stderr)
                        await conn.rollback()
                        return 1

                    # 2) Check shopId not exists
                    await cur.execute("SELECT id FROM pfShopControl WHERE shopId = %s", (args.shop_id,))
                    if await cur.fetchone():
                        print(f"ERROR: pfShopControl.shopId already exists: {args.shop_id}", file=sys.stderr)
                        await conn.rollback()
                        return 1
                    await cur.execute("SELECT id FROM shopInfo WHERE shopId = %s", (args.shop_id,))
                    if await cur.fetchone():
                        print(f"ERROR: shopInfo.shopId already exists: {args.shop_id}", file=sys.stderr)
                        await conn.rollback()
                        return 1

                    # 3) Ensure role 'manager' exists
                    await cur.execute("SELECT roleId FROM pfShopRole WHERE roleId = 'manager' AND isActive = 1")
                    if not await cur.fetchone():
                        print("ERROR: pfShopRole 'manager' not found or inactive", file=sys.stderr)
                        await conn.rollback()
                        return 1

                    # 4) Dry-run stops here: preconditions passed, nothing written
                    if args.dry_run:
                        print("[dry-run] Preconditions OK; no changes were written.")
                        print(
                            f"[dry-run] Would create pfShopControl shopId={args.shop_id} "
                            f"shopName={args.shop_name!r} contact1={args.contact1!r}"
                        )
                        print(
                            f"[dry-run] Would create shopInfo shopId={args.shop_id} "
                            f"shopName={args.shop_name!r} tel={args.shop_tel!r} addr={args.shop_addr!r}"
                        )
                        print(
                            f"[dry-run] Would ensure userShop for shopUserId={owner['id']} "
                            f"shopId={args.shop_id} roleId='manager'"
                        )
                        if owner["defaultShop"] is None and owner["defaultRole"] is None:
                            print(
                                f"[dry-run] Would set shopUserInfo.defaultShop={args.shop_id!r} "
                                "defaultRole='manager' (first join; rule 8b)"
                            )
                        else:
                            print(
                                f"[dry-run] Would NOT change shopUserInfo.defaultShop/defaultRole "
                                f"(current defaultShop={owner['defaultShop']!r}, "
                                f"defaultRole={owner['defaultRole']!r}; rule 8b)"
                            )
                        await conn.rollback()
                        return 0

                    # 5) Create pfShopControl
                    await cur.execute(
                        """
                        INSERT INTO pfShopControl (shopId, shopName, bossName, bossTel, contact1, contact2, isActive)
                        VALUES (%s, %s, %s, %s, %s, %s, 1)
                        """,
                        (
                            args.shop_id,
                            args.shop_name,
                            args.boss_name,
                            args.boss_tel,
                            args.contact1,
                            args.contact2,
                        ),
                    )

                    # 6) Create shopInfo
                    await cur.execute(
                        """
                        INSERT INTO shopInfo (shopId, shopName, tel, addr, isActive)
                        VALUES (%s, %s, %s, %s, 1)
                        """,
                        (args.shop_id, args.shop_name, args.shop_tel, args.shop_addr),
                    )

                    # 7) Insert into userShop (if not exists)
                    await cur.execute(
                        "SELECT id FROM userShop WHERE shopUserId = %s AND shopId = %s",
                        (owner["id"], args.shop_id),
                    )
                    if await cur.fetchone():
                        print(f"NOTE: userShop already exists for shopUserId={owner['id']} shopId={args.shop_id}")
                    else:
                        await cur.execute(
                            """
                            INSERT INTO userShop (shopUserId, shopId, roleId, isActive)
                            VALUES (%s, %s, 'manager', 1)
                            """,
                            (owner["id"], args.shop_id),
                        )

                    # 8) Apply rule 8b
                    if owner["defaultShop"] is None and owner["defaultRole"] is None:
                        await cur.execute(
                            "UPDATE shopUserInfo SET defaultShop = %s, defaultRole = 'manager' WHERE id = %s",
                            (args.shop_id, owner["id"]),
                        )
                        print("Updated shopUserInfo.defaultShop/defaultRole to manager for this shop (first join).")
                    else:
                        print(
                            f"NOTE: shopUserInfo already has defaultShop={owner['defaultShop']!r}, "
                            f"defaultRole={owner['defaultRole']!r}; not changed (rule 8b). "
                            "User may need to switch shop later."
                        )

                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

        print("Done. Owner should see manager rich menu on next interaction (or after triggering ensure).")
        return 0
    finally:
        pool.close()
        await pool.wait_closed()


def main() -> None:
    parser = argparse.ArgumentParser(description="Onboard a new shop and assign owner as manager.")
    parser.add_argument("--owner-line-uid", required=True, help="LINE user id of the owner (from shopUserInfo.lineId)")
    parser.add_argument("--shop-id", required=True, help="New shopId (ascii)")
    parser.add_argument("--shop-name", required=True, help="Shop display name")
    parser.add_argument("--contact1", required=True, help="pfShopControl.contact1 (required)")
    parser.add_argument("--boss-name", default=None)
    parser.add_argument("--boss-tel", default=None)
    parser.add_argument("--contact2", default=None)
    parser.add_argument("--shop-tel", default=None, help="shopInfo.tel")
    parser.add_argument("--shop-addr", default=None, help="shopInfo.addr")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only check preconditions and print planned writes; do not modify the database.",
    )
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()

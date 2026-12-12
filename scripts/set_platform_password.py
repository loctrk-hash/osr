#!/usr/bin/env python3
"""Break-glass script to reset platform manager password.

Usage:
    # Generate random secure password (24 chars, printed once to stdout)
    python scripts/set_platform_password.py --user platManager

    # Set specific password
    python scripts/set_platform_password.py --user platManager --password 'your-new-password'

    # Dry-run: show what would be done without writing
    python scripts/set_platform_password.py --user platManager --dry-run

    # Help
    python scripts/set_platform_password.py --help
"""
from __future__ import annotations

import argparse
import asyncio
import secrets
import string
import sys

import argon2

from app.config import Settings
from app.mysql import create_mysql_pool


ALPHABET = string.ascii_letters + string.digits
MIN_PASSWORD_LENGTH = 16
DEFAULT_PASSWORD_LENGTH = 24


def _get_hasher(settings: Settings) -> argon2.PasswordHasher:
    return argon2.PasswordHasher(
        time_cost=settings.platform_argon2_time_cost,
        memory_cost=settings.platform_argon2_memory_cost,
        parallelism=settings.platform_argon2_parallelism,
        hash_len=32,
        salt_len=16,
        type=argon2.Type.ID,
    )


def _generate_password(length: int = DEFAULT_PASSWORD_LENGTH) -> str:
    if length < MIN_PASSWORD_LENGTH:
        length = MIN_PASSWORD_LENGTH
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


async def main() -> int:
    parser = argparse.ArgumentParser(
        description="Reset platform manager password (break-glass)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument("--user", required=True, help="Platform manager userId")
    parser.add_argument("--password", help="Specific password to set (default: generate random)")
    parser.add_argument("--length", type=int, default=DEFAULT_PASSWORD_LENGTH, help=f"Random password length (default: {DEFAULT_PASSWORD_LENGTH})")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be done without writing to DB")
    args = parser.parse_args()

    settings = Settings()  # Reads from .env automatically
    pool = await create_mysql_pool(settings)

    try:
        async with pool.acquire() as conn:
            async with conn.cursor() as cur:
                # Check user exists and is active
                await cur.execute("SET time_zone = '+00:00'")
                await cur.execute(
                    "SELECT id, userId, userName, isActive FROM pfUserInfo WHERE userId = %s",
                    (args.user,),
                )
                row = await cur.fetchone()
                if not row:
                    print(f"❌ User '{args.user}' not found", file=sys.stderr)
                    return 1
                if not row[3]:  # isActive
                    print(f"❌ User '{args.user}' is disabled (isActive=0)", file=sys.stderr)
                    return 1

                user_id, user_id_db, user_name, is_active = row
                print(f"Found user: id={user_id}, userId={user_id_db}, userName={user_name}, isActive={is_active}")

                # Generate or use provided password
                if args.password:
                    new_password = args.password
                    if len(new_password) < 8:
                        print("❌ Password must be at least 8 characters", file=sys.stderr)
                        return 1
                    print("Using provided password")
                else:
                    new_password = _generate_password(args.length)
                    print(f"Generated random password ({len(new_password)} chars)")

                # Hash password
                hasher = _get_hasher(settings)
                new_hash = hasher.hash(new_password)

                if args.dry_run:
                    print(f"[DRY-RUN] Would UPDATE pfUserInfo SET userPasswd = <new hash> WHERE id = {user_id}")
                    print(f"[DRY-RUN] New password: {new_password}")
                    return 0

                # Update password
                await cur.execute(
                    "UPDATE pfUserInfo SET userPasswd = %s WHERE id = %s",
                    (new_hash, user_id),
                )
                print(f"✅ Password updated for user '{args.user}' (id={user_id})")
                print()
                print("⚠️  IMPORTANT: Save this password now - it will not be shown again!")
                print(f"Password: {new_password}")
                print()
                print("Test login:")
                print(f"  curl -X POST http://127.0.0.1:3030/api/platform/auth/login \\")
                print(f'       -H "Content-Type: application/json" \\')
                print(f'       -d \'{{"userId": "{args.user}", "password": "{new_password}"}}\'')

    except Exception as e:
        print(f"❌ Error: {e}", file=sys.stderr)
        return 1
    finally:
        pool.close()
        await pool.wait_closed()

    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
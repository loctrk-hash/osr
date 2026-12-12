#!/usr/bin/env python3
"""Manual verification script for /api/platform/* JSON API.

Usage:
    python scripts/test_platform_flow.py login [--user USER] [--password PASS]
    python scripts/test_platform_flow.py logout
    python scripts/test_platform_flow.py me
    python scripts/test_platform_flow.py create-shop --contact1 "聯絡人" [--shop-name "店名"] [--boss-name "老闆"] [--boss-tel "電話"] [--contact2 "第二聯絡人"]
    python scripts/test_platform_flow.py list-shops [--include-deleted] [--limit N] [--offset N]
    python scripts/test_platform_flow.py get-shop <shop_id>
    python scripts/test_platform_flow.py delete-shop <shop_id>
    python scripts/test_platform_flow.py assign-manager <shop_id> --line-id U... [--role-id manager]
    python scripts/test_platform_flow.py change-manager <shop_id> --line-id U... [--role-id manager]
    python scripts/test_platform_flow.py remove-manager <shop_id> --line-id U...
    python scripts/test_platform_flow.py list-staff [--shop-id SHOP] [--role-id ROLE] [--keyword KW] [--active-only/--no-active-only] [--limit N] [--offset N]
    python scripts/test_platform_flow.py list-roles
    python scripts/test_platform_flow.py list-role-auth
    python scripts/test_platform_flow.py set-role-auth --role-id ROLE --program-name PROG --execute 0|1
    python scripts/test_platform_flow.py change-password --old OLD --new NEW

Environment:
    BASE_URL (default: http://127.0.0.1:3030)
    COOKIE_JAR (default: /tmp/osr_platform_cookies.txt) - persists session across runs
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import httpx


DEFAULT_BASE = os.getenv("BASE_URL", "http://127.0.0.1:3030")
COOKIE_JAR = Path(os.getenv("COOKIE_JAR", "/tmp/osr_platform_cookies.txt"))


class PlatformClient:
    def __init__(self, base_url: str = DEFAULT_BASE) -> None:
        self.base_url = base_url.rstrip("/")
        self.client = httpx.Client(
            base_url=self.base_url,
            timeout=30.0,
            follow_redirects=False,
            cookies=self._load_cookies(),
        )

    def _load_cookies(self) -> dict[str, str]:
        if COOKIE_JAR.exists():
            try:
                with COOKIE_JAR.open() as f:
                    cookies = {}
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        parts = line.split("\t")
                        if len(parts) >= 2:
                            cookies[parts[0]] = parts[1]
                    return cookies
            except Exception:
                pass
        return {}

    def _save_cookies(self) -> None:
        # httpx CookiesJar may have multiple cookies with same name (different domain/path)
        # We just serialize the ones we can access
        with COOKIE_JAR.open("w") as f:
            for cookie in self.client.cookies.jar:
                f.write(f"{cookie.name}\t{cookie.value}\n")

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        url = f"{self.base_url}{path}"
        resp = self.client.request(method, url, **kwargs)
        self._save_cookies()
        return resp

    def login(self, user_id: str, password: str) -> dict:
        resp = self._request("POST", "/api/platform/auth/login", json={"userId": user_id, "password": password})
        return self._handle(resp)

    def logout(self) -> dict:
        resp = self._request("POST", "/api/platform/auth/logout")
        return self._handle(resp)

    def me(self) -> dict:
        resp = self._request("GET", "/api/platform/auth/me")
        return self._handle(resp)

    def change_password(self, old_password: str, new_password: str) -> dict:
        resp = self._request("POST", "/api/platform/auth/change-password", json={"oldPassword": old_password, "newPassword": new_password})
        return self._handle(resp)

    # Shops
    def create_shop(self, contact1: str, shop_name: str | None = None, boss_name: str | None = None, boss_tel: str | None = None, contact2: str | None = None) -> dict:
        data = {"contact1": contact1}
        if shop_name:
            data["shopName"] = shop_name
        if boss_name:
            data["bossName"] = boss_name
        if boss_tel:
            data["bossTel"] = boss_tel
        if contact2:
            data["contact2"] = contact2
        resp = self._request("POST", "/api/platform/shops", json=data)
        return self._handle(resp)

    def list_shops(self, include_deleted: bool = False, limit: int = 100, offset: int = 0) -> dict:
        params = {"includeDeleted": "true" if include_deleted else "false", "limit": limit, "offset": offset}
        resp = self._request("GET", "/api/platform/shops", params=params)
        return self._handle(resp)

    def get_shop(self, shop_id: str) -> dict:
        resp = self._request("GET", f"/api/platform/shops/{shop_id}")
        return self._handle(resp)

    def delete_shop(self, shop_id: str) -> dict:
        resp = self._request("DELETE", f"/api/platform/shops/{shop_id}")
        return self._handle(resp)

    def assign_manager(self, shop_id: str, line_id: str, role_id: str = "manager") -> dict:
        resp = self._request("POST", f"/api/platform/shops/{shop_id}/manager", json={"lineId": line_id, "roleId": role_id})
        return self._handle(resp)

    def change_manager(self, shop_id: str, line_id: str, role_id: str = "manager") -> dict:
        resp = self._request("PUT", f"/api/platform/shops/{shop_id}/manager", json={"lineId": line_id, "roleId": role_id})
        return self._handle(resp)

    def remove_manager(self, shop_id: str, line_id: str) -> dict:
        resp = self._request("DELETE", f"/api/platform/shops/{shop_id}/manager", params={"lineId": line_id})
        return self._handle(resp)

    # Staff
    def list_staff(self, shop_id: str | None = None, role_id: str | None = None, keyword: str | None = None, active_only: bool = True, limit: int = 100, offset: int = 0) -> dict:
        params = {"activeOnly": "true" if active_only else "false", "limit": limit, "offset": offset}
        if shop_id:
            params["shopId"] = shop_id
        if role_id:
            params["roleId"] = role_id
        if keyword:
            params["keyword"] = keyword
        resp = self._request("GET", "/api/platform/staff", params=params)
        return self._handle(resp)

    # Roles
    def list_roles(self) -> dict:
        resp = self._request("GET", "/api/platform/roles")
        return self._handle(resp)

    def list_role_auth(self) -> dict:
        resp = self._request("GET", "/api/platform/roles/auth")
        return self._handle(resp)

    def set_role_auth(self, role_id: str, program_name: str, is_execute: int) -> dict:
        resp = self._request("POST", "/api/platform/roles/auth", json={"roleId": role_id, "programName": program_name, "isExecute": is_execute})
        return self._handle(resp)

    @staticmethod
    def _handle(resp: httpx.Response) -> dict:
        try:
            data = resp.json()
        except Exception:
            data = {"_raw": resp.text}
        if resp.is_success:
            return data
        else:
            print(f"❌ HTTP {resp.status_code}: {json.dumps(data, ensure_ascii=False)}", file=sys.stderr)
            sys.exit(1)


def print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Platform API manual test client")
    parser.add_argument("--base-url", default=DEFAULT_BASE, help=f"Base URL (default: {DEFAULT_BASE})")
    sub = parser.add_subparsers(dest="cmd", required=True)

    # login
    p = sub.add_parser("login", help="Login as platform manager")
    p.add_argument("--user", default="platManager", help="User ID (default: platManager)")
    p.add_argument("--password", default="platManager", help="Password (default: platManager)")

    # logout
    sub.add_parser("logout", help="Logout")

    # me
    sub.add_parser("me", help="Get current user")

    # change-password
    p = sub.add_parser("change-password", help="Change password")
    p.add_argument("--old", required=True, help="Old password")
    p.add_argument("--new", required=True, help="New password (min 8 chars)")

    # create-shop
    p = sub.add_parser("create-shop", help="Create a new shop")
    p.add_argument("--contact1", required=True, help="Primary contact (required)")
    p.add_argument("--shop-name", help="Shop name")
    p.add_argument("--boss-name", help="Boss name")
    p.add_argument("--boss-tel", help="Boss telephone")
    p.add_argument("--contact2", help="Secondary contact")

    # list-shops
    p = sub.add_parser("list-shops", help="List shops")
    p.add_argument("--include-deleted", action="store_true", help="Include soft-deleted shops")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--offset", type=int, default=0)

    # get-shop
    p = sub.add_parser("get-shop", help="Get shop detail")
    p.add_argument("shop_id", help="Shop ID")

    # delete-shop
    p = sub.add_parser("delete-shop", help="Soft delete a shop")
    p.add_argument("shop_id", help="Shop ID")

    # assign-manager
    p = sub.add_parser("assign-manager", help="Assign a manager to shop")
    p.add_argument("shop_id", help="Shop ID")
    p.add_argument("--line-id", required=True, help="LINE userId")
    p.add_argument("--role-id", default="manager", help="Role ID (default: manager)")

    # change-manager
    p = sub.add_parser("change-manager", help="Change shop manager (deactivate existing)")
    p.add_argument("shop_id", help="Shop ID")
    p.add_argument("--line-id", required=True, help="LINE userId")
    p.add_argument("--role-id", default="manager", help="Role ID (default: manager)")

    # remove-manager
    p = sub.add_parser("remove-manager", help="Remove a manager from shop")
    p.add_argument("shop_id", help="Shop ID")
    p.add_argument("--line-id", required=True, help="LINE userId")

    # list-staff
    p = sub.add_parser("list-staff", help="List staff across shops")
    p.add_argument("--shop-id", help="Filter by shop ID")
    p.add_argument("--role-id", help="Filter by role ID")
    p.add_argument("--keyword", help="Search keyword (lineId/displayName/nickName)")
    p.add_argument("--active-only", action="store_true", default=True, help="Only active links (default)")
    p.add_argument("--no-active-only", action="store_false", dest="active_only", help="Include inactive links")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--offset", type=int, default=0)

    # list-roles
    sub.add_parser("list-roles", help="List all roles")

    # list-role-auth
    sub.add_parser("list-role-auth", help="List all role auth entries")

    # set-role-auth
    p = sub.add_parser("set-role-auth", help="Set role auth (upsert)")
    p.add_argument("--role-id", required=True, help="Role ID")
    p.add_argument("--program-name", required=True, help="Program name (e.g., edit_order)")
    p.add_argument("--execute", type=int, choices=[0, 1], required=True, help="1=enable, 0=disable")

    args = parser.parse_args()
    client = PlatformClient(args.base_url)

    if args.cmd == "login":
        print_json(client.login(args.user, args.password))
    elif args.cmd == "logout":
        print_json(client.logout())
    elif args.cmd == "me":
        print_json(client.me())
    elif args.cmd == "change-password":
        print_json(client.change_password(args.old, args.new))
    elif args.cmd == "create-shop":
        print_json(client.create_shop(args.contact1, args.shop_name, args.boss_name, args.boss_tel, args.contact2))
    elif args.cmd == "list-shops":
        print_json(client.list_shops(args.include_deleted, args.limit, args.offset))
    elif args.cmd == "get-shop":
        print_json(client.get_shop(args.shop_id))
    elif args.cmd == "delete-shop":
        print_json(client.delete_shop(args.shop_id))
    elif args.cmd == "assign-manager":
        print_json(client.assign_manager(args.shop_id, args.line_id, args.role_id))
    elif args.cmd == "change-manager":
        print_json(client.change_manager(args.shop_id, args.line_id, args.role_id))
    elif args.cmd == "remove-manager":
        print_json(client.remove_manager(args.shop_id, args.line_id))
    elif args.cmd == "list-staff":
        print_json(client.list_staff(args.shop_id, args.role_id, args.keyword, args.active_only, args.limit, args.offset))
    elif args.cmd == "list-roles":
        print_json(client.list_roles())
    elif args.cmd == "list-role-auth":
        print_json(client.list_role_auth())
    elif args.cmd == "set-role-auth":
        print_json(client.set_role_auth(args.role_id, args.program_name, args.execute))
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == "__main__":
    main()
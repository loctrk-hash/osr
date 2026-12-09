#!/usr/bin/env python3
"""Create, inspect, and remove the OSR role-based rich menus.

Examples:
    .venv/bin/python scripts/rich_menu.py images
    .venv/bin/python scripts/rich_menu.py create --dry-run
    .venv/bin/python scripts/rich_menu.py create
    .venv/bin/python scripts/rich_menu.py list
    .venv/bin/python scripts/rich_menu.py delete --yes

``create`` deletes existing menus whose name is owned by this app
(``osr_richmenu_*``) and recreates them, uploads the matching PNG, then writes
the new IDs back to ``.env`` (a ``.env.bak`` copy is kept).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import shutil
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import Settings  # noqa: E402
from app.line.client import LineAPIError, LineClient  # noqa: E402
from app.services.rich_menu_definitions import (  # noqa: E402
    RichMenuSpec,
    all_specs,
    build_rich_menu_payload,
    spec_for_role,
)
from app.services.rich_menu_image import (  # noqa: E402
    IMAGE_BYTES_LIMIT,
    render_all,
)

DEFAULT_IMAGE_DIR = ROOT_DIR / "assets" / "rich_menus"
ENV_KEY_RE = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=")


def _print_header(text: str) -> None:
    print(f"\n=== {text} ===")


def _image_paths(image_dir: Path) -> dict[str, Path]:
    return {
        spec.role.lower(): image_dir / f"{spec.role.lower()}.png"
        for spec in all_specs()
    }


def _ensure_images(image_dir: Path, font: str | None) -> dict[str, Path]:
    paths = _image_paths(image_dir)
    if font or any(not path.is_file() for path in paths.values()):
        _print_header(f"rendering images into {image_dir}")
        for spec, path in render_all(image_dir, font_path=font):
            print(f"  {spec.name}: {path} ({path.stat().st_size} bytes)")
    for path in paths.values():
        if path.stat().st_size > IMAGE_BYTES_LIMIT:
            raise SystemExit(f"{path} is larger than 1MB")
    return paths


def _find_owned_menus(existing: list[dict]) -> list[dict]:
    specs = {spec.name.lower() for spec in all_specs()}
    return [
        menu
        for menu in existing
        if str(menu.get("name") or "").lower() in specs
    ]


def upsert_env(path: Path, updates: dict[str, str]) -> None:
    """Replace keys in an existing .env (or append them), keeping comments."""
    mode = 0o600
    if path.is_file():
        backup = path.with_name(f"{path.name}.bak")
        mode = path.stat().st_mode & 0o777
        shutil.copy2(path, backup)
        lines = path.read_text(encoding="utf-8").splitlines()
    else:
        lines = []

    remaining = dict(updates)
    output: list[str] = []
    for line in lines:
        match = ENV_KEY_RE.match(line)
        if match and match.group(1) in remaining:
            key = match.group(1)
            output.append(f"{key}={remaining.pop(key)}")
        else:
            output.append(line)

    if remaining:
        if output and output[-1].strip():
            output.append("")
        output.append("# Rich Menu IDs (managed by scripts/rich_menu.py)")
        for key, value in remaining.items():
            output.append(f"{key}={value}")

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text("\n".join(output) + "\n", encoding="utf-8")
    os.chmod(temporary, mode)
    os.replace(temporary, path)


def _settings(env_file: Path) -> Settings:
    return Settings(_env_file=str(env_file))


def _require_token(settings: Settings) -> str:
    token = settings.line_channel_access_token.strip()
    if not token:
        raise SystemExit("LINE_CHANNEL_ACCESS_TOKEN is empty in the selected .env file")
    return token


async def _delete_owned_menus(client: LineClient, existing: list[dict]) -> list[dict]:
    owned = _find_owned_menus(existing)
    if not owned:
        return []
    owned_ids = {str(menu.get("richMenuId") or "") for menu in owned}
    default_id = await client.get_default_rich_menu()
    if default_id and default_id in owned_ids:
        # A rich menu that is the default for all users cannot be removed safely
        # without unsetting it first.
        await client.unlink_default_rich_menu()
    for menu in owned:
        rich_menu_id = str(menu.get("richMenuId") or "")
        if not rich_menu_id:
            continue
        print(f"deleting {menu.get('name')} ({rich_menu_id})")
        await client.delete_rich_menu(rich_menu_id)
    return owned


async def cmd_create(settings: Settings, args: argparse.Namespace) -> int:
    image_dir = Path(args.image_dir).expanduser()
    paths = _ensure_images(image_dir, args.font)
    payloads = {
        spec.role.lower(): build_rich_menu_payload(spec, settings.shop_web_base_url)
        for spec in all_specs()
    }

    if args.dry_run:
        _print_header("dry run (no LINE changes, .env untouched)")
        print(f"shop_web_base_url: {settings.shop_web_base_url!r}")
        existing: list[dict] = []
        if settings.line_channel_access_token:
            client = LineClient(
                settings.line_channel_access_token,
                settings.line_api_base_url,
                data_base_url=settings.line_api_data_base_url,
            )
            try:
                existing = await client.list_rich_menus()
            except Exception as exc:  # noqa: BLE001 - preview only
                print(f"warning: cannot list existing menus: {exc}")
            finally:
                await client.aclose()
        else:
            print("LINE_CHANNEL_ACCESS_TOKEN is empty; skipping existing menu listing")

        owned = _find_owned_menus(existing)
        if owned:
            print("would delete existing menus:")
            for menu in owned:
                print(f"  - {menu.get('name')} ({menu.get('richMenuId')})")
        else:
            print("no existing osr_richmenu_* menus found")

        for spec in all_specs():
            role = spec.role.lower()
            print(f"\nwould create {spec.name} from {paths[role]}")
            print(json.dumps(payloads[role], ensure_ascii=False, indent=2))
        if args.set_default_guest:
            print("\nwould set guest rich menu as the default for all users")
        return 0

    token = _require_token(settings)
    client = LineClient(
        token,
        settings.line_api_base_url,
        data_base_url=settings.line_api_data_base_url,
    )
    created: list[tuple[RichMenuSpec, str]] = []
    default_set = False
    try:
        existing = await client.list_rich_menus()
        await _delete_owned_menus(client, existing)

        for spec in all_specs():
            role = spec.role.lower()
            print(f"creating {spec.name}")
            rich_menu_id = await client.create_rich_menu(payloads[role])
            await client.upload_rich_menu_image(
                rich_menu_id, paths[role].read_bytes(), "image/png"
            )
            created.append((spec, rich_menu_id))
            print(f"  -> {rich_menu_id}")

        ids = {spec.role.lower(): rich_menu_id for spec, rich_menu_id in created}

        if args.set_default_guest:
            guest_id = ids[spec_for_role("guest").role.lower()]
            await client.set_default_rich_menu(guest_id)
            default_set = True
            print(f"set default rich menu: {guest_id}")

        updates = {
            spec.env_key.upper(): ids[spec.role.lower()] for spec in all_specs()
        }
        env_path = Path(args.env_file).expanduser()
        upsert_env(env_path, updates)
        print(f"updated {env_path} (backup: {env_path.name}.bak)")
        print("restart the service to pick up the new IDs: ./scripts/dev.sh restart")
        return 0
    except Exception:
        if default_set:
            try:
                await client.unlink_default_rich_menu()
            except Exception:  # noqa: BLE001 - best effort cleanup
                print("warning: failed to unlink the default rich menu")
        # Do not leave half-created menus behind.
        for spec, rich_menu_id in created:
            try:
                await client.delete_rich_menu(rich_menu_id)
            except Exception:  # noqa: BLE001 - best effort cleanup
                print(f"warning: failed to clean up {spec.name} ({rich_menu_id})")
        raise
    finally:
        await client.aclose()


async def cmd_list(settings: Settings, args: argparse.Namespace) -> int:
    token = _require_token(settings)
    client = LineClient(
        token,
        settings.line_api_base_url,
        data_base_url=settings.line_api_data_base_url,
    )
    try:
        existing = await client.list_rich_menus()
    finally:
        await client.aclose()

    _print_header("rich menus on LINE")
    if not existing:
        print("(none)")
    for menu in existing:
        size = menu.get("size") or {}
        print(
            f"{menu.get('richMenuId')}  {menu.get('name')!r}  "
            f"chatBarText={menu.get('chatBarText')!r}  "
            f"{size.get('width')}x{size.get('height')}"
        )

    _print_header(f"IDs in {Path(args.env_file).expanduser()}")
    for spec in all_specs():
        value = getattr(settings, spec.env_key, "")
        print(f"{spec.env_key.upper()}={value}")
    return 0


async def cmd_delete(settings: Settings, args: argparse.Namespace) -> int:
    token = _require_token(settings)
    client = LineClient(
        token,
        settings.line_api_base_url,
        data_base_url=settings.line_api_data_base_url,
    )
    try:
        existing = await client.list_rich_menus()
        owned = _find_owned_menus(existing)
        if not owned:
            print("no osr_richmenu_* menus found; nothing to delete")
            return 0
        if not args.yes:
            print("would delete:")
            for menu in owned:
                print(f"  - {menu.get('name')} ({menu.get('richMenuId')})")
            print("re-run with --yes to delete them")
            return 1
        await _delete_owned_menus(client, existing)
    finally:
        await client.aclose()

    updates = {spec.env_key.upper(): "" for spec in all_specs()}
    env_path = Path(args.env_file).expanduser()
    upsert_env(env_path, updates)
    print(f"cleared rich menu IDs in {env_path}")
    print("restart the service: ./scripts/dev.sh restart")
    return 0


async def cmd_images(settings: Settings, args: argparse.Namespace) -> int:
    del settings
    image_dir = Path(args.image_dir).expanduser()
    _print_header(f"rendering images into {image_dir}")
    for spec, path in render_all(image_dir, font_path=args.font):
        print(f"{spec.name}: {path} ({path.stat().st_size} bytes)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--env-file",
        default=str(ROOT_DIR / ".env"),
        help="path to the .env file (default: %(default)s)",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    images = subparsers.add_parser("images", help="render rich menu PNGs")
    images.add_argument("--image-dir", default=str(DEFAULT_IMAGE_DIR))
    images.add_argument("--font", default=None, help="path to a CJK TTF/OTF font")

    create = subparsers.add_parser("create", help="create and upload rich menus")
    create.add_argument("--dry-run", action="store_true", help="preview only")
    create.add_argument("--image-dir", default=str(DEFAULT_IMAGE_DIR))
    create.add_argument("--font", default=None, help="path to a CJK TTF/OTF font")
    create.add_argument(
        "--no-set-default-guest",
        dest="set_default_guest",
        action="store_false",
        help="do not set the guest menu as the default for all users",
    )
    create.set_defaults(set_default_guest=True)

    subparsers.add_parser("list", help="list rich menus and configured IDs")

    delete = subparsers.add_parser("delete", help="delete osr_richmenu_* menus")
    delete.add_argument("--yes", action="store_true", help="actually delete")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = _settings(Path(args.env_file).expanduser())
    commands = {
        "images": cmd_images,
        "create": cmd_create,
        "list": cmd_list,
        "delete": cmd_delete,
    }
    try:
        return asyncio.run(commands[args.command](settings, args))
    except LineAPIError as exc:
        print(f"LINE API error ({exc.status_code}): {exc.message}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

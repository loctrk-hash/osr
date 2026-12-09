from __future__ import annotations

from app.config import Settings


def rich_menu_id_for_role(settings: Settings, role: str | None) -> str | None:
    if not role:
        return settings.rich_menu_id_guest or None
    role_lower = role.strip().lower()
    if role_lower == "guest":
        return settings.rich_menu_id_guest or None
    if role_lower == "manager":
        return settings.rich_menu_id_manager or None
    if role_lower == "foh":
        return settings.rich_menu_id_foh or None
    if role_lower == "cashier":
        return settings.rich_menu_id_cashier or None
    if role_lower == "host":
        return settings.rich_menu_id_host or None
    # default fallback: guest menu if configured
    return settings.rich_menu_id_guest or None
"""LIFF access-token verification for the owner Web API (Phase 3).

The frontend (LIFF) obtains a LINE access token and sends it as
``Authorization: Bearer <token>``.  The backend resolves the LINE profile with
that token; the returned ``userId`` becomes the authenticated lineId.
"""
from __future__ import annotations

from typing import Any

import httpx

from app.config import Settings


class WebAuthError(RuntimeError):
    """Raised when a LIFF access token cannot be verified."""


async def fetch_line_profile(
    access_token: str,
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Call ``GET /v2/profile`` with a LIFF access token."""
    token = (access_token or "").strip()
    if not token:
        raise WebAuthError("missing access token")

    url = f"{settings.line_api_base_url.rstrip('/')}/v2/profile"
    headers = {"Authorization": f"Bearer {token}"}

    owns_client = client is None
    http_client = client or httpx.AsyncClient(timeout=10.0)
    try:
        response = await http_client.get(url, headers=headers)
    except httpx.HTTPError as exc:
        raise WebAuthError("cannot reach LINE profile API") from exc
    finally:
        if owns_client:
            await http_client.aclose()

    if response.status_code != 200:
        raise WebAuthError(f"LINE profile API returned {response.status_code}")

    try:
        payload = response.json()
    except ValueError as exc:
        raise WebAuthError("LINE profile API returned invalid JSON") from exc

    if not isinstance(payload, dict) or not payload.get("userId"):
        raise WebAuthError("LINE profile response has no userId")
    return payload


async def resolve_line_user_id(
    access_token: str,
    settings: Settings,
    *,
    client: httpx.AsyncClient | None = None,
) -> str:
    profile = await fetch_line_profile(access_token, settings, client=client)
    return str(profile["userId"])

#!/usr/bin/env python3
"""Send a signed fake LINE follow event to the local webhook.

Usage:
    .venv/bin/python scripts/simulate_follow.py
    .venv/bin/python scripts/simulate_follow.py --url https://<ngrok>/webhook
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import time
import uuid
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_USER_ID = "U0123456789abcdef0123456789abcdef"


def load_channel_secret() -> str:
    env = dotenv_values(ROOT_DIR / ".env")
    secret = env.get("LINE_CHANNEL_SECRET") or os.environ.get("LINE_CHANNEL_SECRET", "")
    if not secret:
        raise SystemExit(
            "LINE_CHANNEL_SECRET is empty. Fill it in .env or export it first."
        )
    return secret


def sign(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def build_payload(user_id: str, event_id: str) -> dict:
    return {
        "destination": "Udestination",
        "events": [
            {
                "type": "follow",
                "timestamp": int(time.time() * 1000),
                "webhookEventId": event_id,
                "deliveryContext": {"isRedelivery": False},
                "mode": "active",
                "source": {"type": "user", "userId": user_id},
                "replyToken": "0" * 32,
                "follow": {"isUnblocked": False},
            }
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:3030/webhook",
        help="Webhook URL (default: http://127.0.0.1:3030/webhook)",
    )
    parser.add_argument("--user-id", default=DEFAULT_USER_ID)
    parser.add_argument(
        "--event-id",
        default=f"simulate-{uuid.uuid4()}",
        help="webhookEventId; reuse the same value to test deduplication",
    )
    args = parser.parse_args()

    secret = load_channel_secret()
    body = json.dumps(build_payload(args.user_id, args.event_id), separators=(",", ":")).encode(
        "utf-8"
    )

    with httpx.Client(timeout=15.0) as client:
        response = client.post(
            args.url,
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Line-Signature": sign(body, secret),
            },
        )

    print(f"POST {args.url} -> {response.status_code}")
    print(response.text)
    return 0 if response.is_success else 1


if __name__ == "__main__":
    raise SystemExit(main())

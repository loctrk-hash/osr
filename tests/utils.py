from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from typing import Any

TEST_SECRET = "test-secret"


def sign_body(body: bytes, secret: str = TEST_SECRET) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).digest()
    return base64.b64encode(digest).decode("utf-8")


def follow_payload(
    *,
    user_id: str = "Utestuser",
    reply_token: str = "reply-token-1",
    event_id: str | None = None,
) -> dict[str, Any]:
    return {
        "destination": "Udestination",
        "events": [
            {
                "type": "follow",
                "timestamp": int(time.time() * 1000),
                "webhookEventId": event_id or str(uuid.uuid4()),
                "deliveryContext": {"isRedelivery": False},
                "mode": "active",
                "source": {"type": "user", "userId": user_id},
                "replyToken": reply_token,
                "follow": {"isUnblocked": False},
            }
        ],
    }


def unfollow_payload(
    *,
    user_id: str = "Utestuser",
    event_id: str | None = None,
) -> dict[str, Any]:
    return {
        "destination": "Udestination",
        "events": [
            {
                "type": "unfollow",
                "timestamp": int(time.time() * 1000),
                "webhookEventId": event_id or str(uuid.uuid4()),
                "deliveryContext": {"isRedelivery": False},
                "mode": "active",
                "source": {"type": "user", "userId": user_id},
            }
        ],
    }


def message_payload(
    text: str,
    *,
    user_id: str = "Utestuser",
    reply_token: str = "reply-token-1",
    event_id: str | None = None,
) -> dict[str, Any]:
    return {
        "destination": "Udestination",
        "events": [
            {
                "type": "message",
                "timestamp": int(time.time() * 1000),
                "webhookEventId": event_id or str(uuid.uuid4()),
                "deliveryContext": {"isRedelivery": False},
                "mode": "active",
                "source": {"type": "user", "userId": user_id},
                "replyToken": reply_token,
                "message": {
                    "type": "text",
                    "id": "1234567890",
                    "quoteToken": "quote-token",
                    "text": text,
                },
            }
        ],
    }


def postback_payload(
    data: str,
    *,
    user_id: str = "Utestuser",
    reply_token: str = "reply-token-1",
    event_id: str | None = None,
) -> dict[str, Any]:
    return {
        "destination": "Udestination",
        "events": [
            {
                "type": "postback",
                "timestamp": int(time.time() * 1000),
                "webhookEventId": event_id or str(uuid.uuid4()),
                "deliveryContext": {"isRedelivery": False},
                "mode": "active",
                "source": {"type": "user", "userId": user_id},
                "replyToken": reply_token,
                "postback": {"data": data},
            }
        ],
    }


def encode_payload(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")

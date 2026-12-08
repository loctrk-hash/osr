from __future__ import annotations

import pytest

from app.line.security import verify_signature
from tests.utils import TEST_SECRET, encode_payload, sign_body


def test_valid_signature() -> None:
    body = encode_payload({"events": []})
    assert verify_signature(body, sign_body(body), TEST_SECRET) is True


def test_invalid_signature() -> None:
    body = encode_payload({"events": []})
    assert verify_signature(body, "not-a-signature", TEST_SECRET) is False


def test_missing_signature() -> None:
    body = encode_payload({"events": []})
    assert verify_signature(body, None, TEST_SECRET) is False


def test_missing_secret() -> None:
    body = encode_payload({"events": []})
    assert verify_signature(body, sign_body(body), "") is False


@pytest.mark.parametrize("tampered", [b" ", b"x", b"{}"])
def test_tampered_body(tampered: bytes) -> None:
    body = encode_payload({"events": []})
    assert verify_signature(tampered, sign_body(body), TEST_SECRET) is False

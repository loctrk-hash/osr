from __future__ import annotations

import pytest
from starlette.requests import Request

from app.config import Settings
from app.services import login_guard


def _settings(**overrides) -> Settings:
    base = dict(
        _env_file=None,
        line_channel_secret="test-secret",
        line_channel_access_token="test-token",
        redis_prefix="test:",
        login_max_attempts=3,
        login_max_attempts_per_ip=5,
        login_attempt_window_seconds=900,
    )
    base.update(overrides)
    return Settings(**base)


def _request(*, client=("10.0.0.1", 1234), headers=None) -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/admin/login",
        "headers": [
            (key.lower().encode(), value.encode()) for key, value in (headers or {}).items()
        ],
    }
    if client is not None:
        scope["client"] = client
    return Request(scope)


async def test_record_failure_counts_user_and_ip(fake_redis) -> None:
    settings = _settings()

    assert await login_guard.record_failure(
        fake_redis, settings, user_id="platManager", ip="10.0.0.1"
    ) == 1

    user_key = "test:login:fail:login:user:platmanager"
    ip_key = "test:login:fail:ip:10.0.0.1"
    assert await fake_redis.get(user_key) == "1"
    assert await fake_redis.get(ip_key) == "1"
    # Every key carries REDIS_PREFIX.
    assert await fake_redis.ttl(user_key) > 0
    assert await fake_redis.ttl(ip_key) > 0


async def test_user_id_is_case_insensitive(fake_redis) -> None:
    settings = _settings()
    await login_guard.record_failure(fake_redis, settings, user_id="PlatManager", ip="1.1.1.1")
    await login_guard.record_failure(fake_redis, settings, user_id="platmanager", ip="1.1.1.1")
    assert await fake_redis.get("test:login:fail:login:user:platmanager") == "2"


async def test_ensure_allowed_blocks_after_max_user_attempts(fake_redis) -> None:
    settings = _settings()
    for _ in range(settings.login_max_attempts):
        await login_guard.record_failure(fake_redis, settings, user_id="platManager", ip="10.0.0.1")

    with pytest.raises(login_guard.LoginBlocked) as excinfo:
        await login_guard.ensure_allowed(
            fake_redis, settings, user_id="platManager", ip="10.0.0.1"
        )
    assert excinfo.value.retry_after > 0


async def test_ensure_allowed_blocks_after_max_ip_attempts(fake_redis) -> None:
    settings = _settings(login_max_attempts_per_ip=2)
    for user in ("alice", "bob"):
        await login_guard.record_failure(fake_redis, settings, user_id=user, ip="10.0.0.1")

    with pytest.raises(login_guard.LoginBlocked):
        await login_guard.ensure_allowed(
            fake_redis, settings, user_id="carol", ip="10.0.0.1"
        )

    # A different IP is unaffected.
    await login_guard.ensure_allowed(
        fake_redis, settings, user_id="carol", ip="10.0.0.2"
    )


async def test_clear_user_resets_user_but_keeps_ip(fake_redis) -> None:
    settings = _settings()
    await login_guard.record_failure(fake_redis, settings, user_id="platManager", ip="10.0.0.1")

    await login_guard.clear_user(fake_redis, settings, "platManager")

    assert await fake_redis.get("test:login:fail:login:user:platmanager") is None
    # IP budget must survive so a valid login cannot wash away a spray campaign.
    assert await fake_redis.get("test:login:fail:ip:10.0.0.1") == "1"


async def test_password_scope_is_separate_from_login(fake_redis) -> None:
    settings = _settings()
    for _ in range(settings.login_max_attempts):
        await login_guard.record_password_failure(fake_redis, settings, user_id="platManager")

    # Login attempts are still allowed.
    await login_guard.ensure_allowed(
        fake_redis, settings, user_id="platManager", ip="10.0.0.1"
    )

    with pytest.raises(login_guard.LoginBlocked):
        await login_guard.ensure_password_allowed(
            fake_redis, settings, user_id="platManager"
        )

    await login_guard.clear_password_failures(fake_redis, settings, "platManager")
    await login_guard.ensure_password_allowed(
        fake_redis, settings, user_id="platManager"
    )


async def test_ensure_allowed_can_be_disabled(fake_redis) -> None:
    settings = _settings(login_max_attempts=0, login_max_attempts_per_ip=0)
    for _ in range(5):
        await login_guard.record_failure(fake_redis, settings, user_id="x", ip="1.1.1.1")
    await login_guard.ensure_allowed(fake_redis, settings, user_id="x", ip="1.1.1.1")


def test_client_ip_uses_first_forwarded_for_entry() -> None:
    settings = _settings()
    request = _request(headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1"})
    assert login_guard.client_ip(request, settings) == "203.0.113.7"


def test_client_ip_ignores_forwarded_for_when_not_trusted() -> None:
    settings = _settings(trust_forwarded_for=False)
    request = _request(headers={"X-Forwarded-For": "203.0.113.7"})
    assert login_guard.client_ip(request, settings) == "10.0.0.1"


def test_client_ip_falls_back_to_peer_address() -> None:
    settings = _settings()
    request = _request(client=("192.0.2.5", 4321))
    assert login_guard.client_ip(request, settings) == "192.0.2.5"


def test_client_ip_handles_missing_client() -> None:
    settings = _settings()
    request = _request(client=None)
    assert login_guard.client_ip(request, settings) == "unknown"


def test_block_message_rounds_up_to_minutes() -> None:
    assert login_guard.block_message(login_guard.LoginBlocked(1)) == "嘗試次數過多，請 1 分鐘後再試"
    assert login_guard.block_message(login_guard.LoginBlocked(61)) == "嘗試次數過多，請 2 分鐘後再試"

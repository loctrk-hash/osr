#!/usr/bin/env python3
"""Stress test: 15 concurrent platform managers performing parallel operations.

Tests:
- Concurrent login (verifies Argon2 semaphore + thread offload)
- Concurrent shop creation
- Concurrent staff queries
- Concurrent role auth changes
- Health endpoint responsiveness during load

Usage:
    python scripts/stress_test.py [--users 15] [--duration 30] [--base-url http://127.0.0.1:3030]
"""
from __future__ import annotations

import argparse
import asyncio
import random
import statistics
import sys
import time
from dataclasses import dataclass
from typing import Any

import httpx


@dataclass
class Stats:
    total: int = 0
    success: int = 0
    failed: int = 0
    latencies: list[float] = None

    def __post_init__(self):
        self.latencies = []

    def record(self, latency: float, ok: bool):
        self.total += 1
        if ok:
            self.success += 1
        else:
            self.failed += 1
        self.latencies.append(latency)

    def summary(self) -> dict:
        if not self.latencies:
            return {"total": 0}
        return {
            "total": self.total,
            "success": self.success,
            "failed": self.failed,
            "success_rate": f"{self.success / self.total * 100:.1f}%",
            "avg_ms": f"{statistics.mean(self.latencies) * 1000:.1f}",
            "p50_ms": f"{statistics.median(self.latencies) * 1000:.1f}",
            "p95_ms": f"{sorted(self.latencies)[int(len(self.latencies) * 0.95)] * 1000:.1f}",
            "p99_ms": f"{sorted(self.latencies)[int(len(self.latencies) * 0.99)] * 1000:.1f}",
            "max_ms": f"{max(self.latencies) * 1000:.1f}",
        }


class StressClient:
    def __init__(self, base_url: str, user_id: int):
        self.base_url = base_url.rstrip("/")
        self.user_id = user_id
        self.client = httpx.AsyncClient(base_url=self.base_url, timeout=30.0)
        self.session_cookie = None

    async def login(self, username: str = "platManager", password: str = "platManager") -> tuple[bool, float]:
        start = time.perf_counter()
        try:
            resp = await self.client.post(
                "/api/platform/auth/login",
                json={"userId": username, "password": password},
            )
            latency = time.perf_counter() - start
            if resp.status_code == 200:
                self.session_cookie = resp.cookies.get("osr_sid")
                return True, latency
            return False, latency
        except Exception:
            return False, time.perf_counter() - start

    async def request(self, method: str, path: str, **kwargs) -> tuple[bool, float]:
        start = time.perf_counter()
        try:
            resp = await self.client.request(method, path, **kwargs)
            return resp.is_success, time.perf_counter() - start
        except Exception:
            return False, time.perf_counter() - start

    async def create_shop(self, shop_idx: int) -> tuple[bool, float]:
        return await self.request(
            "POST",
            "/api/platform/shops",
            json={
                "contact1": f"User{self.user_id}-Shop{shop_idx}",
                "shopName": f"StressShop-{self.user_id}-{shop_idx}",
            },
        )

    async def list_shops(self) -> tuple[bool, float]:
        return await self.request("GET", "/api/platform/shops")

    async def list_staff(self) -> tuple[bool, float]:
        return await self.request("GET", "/api/platform/staff")

    async def list_roles(self) -> tuple[bool, float]:
        return await self.request("GET", "/api/platform/roles")

    async def list_role_auth(self) -> tuple[bool, float]:
        return await self.request("GET", "/api/platform/roles/auth")

    async def healthz(self) -> tuple[bool, float]:
        return await self.request("GET", "/healthz")

    async def close(self):
        await self.client.aclose()


async def worker(
    base_url: str,
    user_id: int,
    duration: float,
    stats: dict[str, Stats],
    operations: list[str],
    login_ok: asyncio.Event,
) -> None:
    client = StressClient(base_url, user_id)

    # Login first
    ok, latency = await client.login()
    stats["login"].record(latency, ok)
    if not ok:
        print(f"  [User {user_id}] Login failed, skipping")
        await client.close()
        return

    login_ok.set()
    end_time = time.monotonic() + duration

    # Perform random operations
    op_weights = {
        "create_shop": 1,
        "list_shops": 3,
        "list_staff": 3,
        "list_roles": 2,
        "list_role_auth": 2,
        "healthz": 5,  # Health check most frequent
    }

    shop_counter = 0

    while time.monotonic() < end_time:
        op = random.choices(operations, weights=[op_weights[o] for o in operations])[0]

        if op == "create_shop":
            shop_counter += 1
            ok, lat = await client.create_shop(shop_counter)
        elif op == "list_shops":
            ok, lat = await client.list_shops()
        elif op == "list_staff":
            ok, lat = await client.list_staff()
        elif op == "list_roles":
            ok, lat = await client.list_roles()
        elif op == "list_role_auth":
            ok, lat = await client.list_role_auth()
        elif op == "healthz":
            ok, lat = await client.healthz()
        else:
            continue

        stats[op].record(lat, ok)

        # Small delay to not overwhelm
        await asyncio.sleep(random.uniform(0.05, 0.2))

    await client.close()


async def health_monitor(base_url: str, duration: float, stats: Stats, interval: float = 0.5) -> None:
    """Monitor /healthz from a separate client to detect event loop blocking."""
    client = httpx.AsyncClient(base_url=base_url, timeout=5.0)
    end_time = time.monotonic() + duration

    while time.monotonic() < end_time:
        start = time.perf_counter()
        try:
            resp = await client.get("/healthz")
            latency = time.perf_counter() - start
            stats.record(latency, resp.is_success)
        except Exception:
            stats.record(time.perf_counter() - start, False)
        await asyncio.sleep(interval)

    await client.aclose()


async def main():
    parser = argparse.ArgumentParser(description="Platform API stress test")
    parser.add_argument("--users", type=int, default=15, help="Number of concurrent users (default: 15)")
    parser.add_argument("--duration", type=int, default=30, help="Test duration in seconds (default: 30)")
    parser.add_argument("--base-url", default="http://127.0.0.1:3030", help="Base URL")
    parser.add_argument("--no-health-monitor", action="store_true", help="Disable healthz monitoring")
    args = parser.parse_args()

    base_url = args.base_url.rstrip("/")
    num_users = args.users
    duration = args.duration

    print(f"=== Stress Test ===")
    print(f"Base URL: {base_url}")
    print(f"Concurrent users: {num_users}")
    print(f"Duration: {duration}s")
    print()

    # Check service is up
    async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
        try:
            resp = await client.get("/healthz")
            if not resp.is_success:
                print(f"❌ Service not healthy: {resp.status_code}")
                return 1
        except Exception as e:
            print(f"❌ Cannot connect to {base_url}: {e}")
            return 1

    print("✅ Service is healthy, starting stress test...")
    print()

    # Stats collectors
    operations = ["create_shop", "list_shops", "list_staff", "list_roles", "list_role_auth", "healthz"]
    stats = {op: Stats() for op in operations}
    stats["login"] = Stats()

    health_stats = Stats()
    login_event = asyncio.Event()

    # Start health monitor
    monitor_task = None
    if not args.no_health_monitor:
        monitor_task = asyncio.create_task(health_monitor(base_url, duration, health_stats))

    # Start workers
    login_tasks = [
        asyncio.create_task(worker(base_url, i, duration, stats, operations, login_event))
        for i in range(num_users)
    ]

    # Wait for all workers
    await asyncio.gather(*login_tasks, return_exceptions=True)

    # Wait for monitor
    if monitor_task:
        await monitor_task

    # Print results
    print()
    print("=== Results ===")
    print()

    for op in ["login"] + operations:
        s = stats[op].summary()
        if s["total"] > 0:
            print(f"{op:15s}: {s['total']:4d} req  {s['success_rate']:>8s}  avg={s['avg_ms']:>6s}ms  p50={s['p50_ms']:>6s}ms  p95={s['p95_ms']:>6s}ms  p99={s['p99_ms']:>6s}ms  max={s['max_ms']:>6s}ms")

    if not args.no_health_monitor:
        h = health_stats.summary()
        print()
        print(f"{'healthz (mon)':15s}: {h['total']:4d} req  {h['success_rate']:>8s}  avg={h['avg_ms']:>6s}ms  p50={h['p50_ms']:>6s}ms  p95={h['p95_ms']:>6s}ms  p99={h['p99_ms']:>6s}ms  max={h['max_ms']:>6s}ms")

    # Check for event loop blocking indicators
    print()
    print("=== Analysis ===")

    login_s = stats["login"].summary()
    if login_s.get("p99_ms") and float(login_s["p99_ms"]) > 2000:
        print("⚠️  LOGIN p99 > 2s: Argon2 may be blocking or semaphore contention")
    else:
        print("✅ Login latency OK")

    health_s = health_stats.summary()
    if health_s.get("p99_ms") and float(health_s["p99_ms"]) > 500:
        print("⚠️  HEALTHZ p99 > 500ms: Event loop may be blocked during load")
    else:
        print("✅ Health endpoint responsive during load")

    total_ops = sum(stats[op].total for op in stats if stats[op].total > 0)
    total_failed = sum(stats[op].failed for op in stats)
    if total_failed > 0:
        print(f"⚠️  {total_failed}/{total_ops} requests failed ({total_failed/total_ops*100:.1f}%)")
    else:
        print(f"✅ All {total_ops} requests succeeded")

    return 0 if total_failed == 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
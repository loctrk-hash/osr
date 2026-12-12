from __future__ import annotations

import html
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from redis.asyncio import Redis

from app.config import Settings, get_settings
from app.deps import AdminUnavailable, NotLoggedIn, get_app_settings
from app.line.client import LineClient
from app.mysql import create_mysql_pool
from app.redis_client import create_redis
from app.routers import (
    admin,
    health,
    owner_invites,
    platform_accounts,
    platform_audit,
    platform_auth,
    platform_roles,
    platform_shops,
    platform_staff,
    webhook,
)
from app.session import RedisSession, RedisSessionMiddleware, get_session

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).resolve().parent


def _include_router_routes(app: FastAPI, router: APIRouter) -> None:
    """Manually include routes from a router (workaround for FastAPI 0.165+ include_router issue)."""
    for route in router.routes:
        if hasattr(route, "path") and hasattr(route, "methods"):
            app.router.routes.append(route)


def configure_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


def create_app(
    settings: Settings | None = None,
    redis: Redis | None = None,
    line_client: LineClient | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(
        title="OSR LINE Webhook",
        version="0.1.0",
    )
    app.state.settings = settings
    app.state.redis = redis
    app.state.line_client = line_client
    app.add_middleware(RedisSessionMiddleware, settings=settings)
    app.mount(
        "/static",
        StaticFiles(directory=str(_BASE_DIR / "static")),
        name="static",
    )

    @app.exception_handler(NotLoggedIn)
    async def _redirect_to_login(request, exc: NotLoggedIn) -> RedirectResponse:
        target = "/admin/login"
        if exc.next_path:
            target = f"{target}?next={quote(exc.next_path)}"
        return RedirectResponse(target, status_code=303)

    @app.exception_handler(AdminUnavailable)
    async def _admin_unavailable(request, exc: AdminUnavailable) -> HTMLResponse:
        logger.warning("admin UI unavailable: %s", exc)
        return HTMLResponse(
            status_code=503,
            content="""<!doctype html>
<html lang="zh-Hant"><head><meta charset="utf-8"><title>服務暫時無法使用</title>
<link rel="stylesheet" href="/static/admin.css"></head>
<body><main class="container container-narrow">
<div class="login-card"><h1>服務暫時無法使用</h1>
<p class="muted">管理後台目前無法連線資料庫，請稍後重新整理。</p></div>
</main></body></html>""",
        )

    # Manually include routes from all routers (workaround for FastAPI 0.165+ include_router issue)
    _include_router_routes(app, health.router)
    _include_router_routes(app, webhook.router)
    _include_router_routes(app, owner_invites.router)
    _include_router_routes(app, platform_auth.router)
    _include_router_routes(app, platform_shops.router)
    _include_router_routes(app, platform_staff.router)
    _include_router_routes(app, platform_roles.router)
    _include_router_routes(app, platform_accounts.router)
    _include_router_routes(app, platform_audit.router)
    _include_router_routes(app, admin.router)

    @app.get("/", response_class=HTMLResponse)
    async def index(
        session: RedisSession = Depends(get_session),
        settings: Settings = Depends(get_app_settings),
    ) -> HTMLResponse:
        session.set(
            "last_seen_at",
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
        safe_sid = html.escape(session.sid)
        return HTMLResponse(
            content=f"""<!doctype html>
<html lang="zh-Hant">
<head><meta charset="utf-8"><title>OSR LINE Webhook</title></head>
<body>
  <h1>OSR LINE Webhook</h1>
  <p>服務運作中。</p>
  <ul>
    <li>Webhook: <code>POST /webhook</code></li>
    <li>健康檢查: <a href="/healthz"><code>GET /healthz</code></a></li>
    <li>Session: <code>{safe_sid}</code></li>
  </ul>
  <p>LINE 使用者加入官方帳號後，會收到「{html.escape(settings.welcome_message)}」訊息。</p>
</body>
</html>"""
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if not hasattr(app.state, "mysql_pool"):
            app.state.mysql_pool = None
        if app.state.redis is None:
            app.state.redis = create_redis(settings)
        if app.state.line_client is None:
            app.state.line_client = LineClient(
                settings.line_channel_access_token,
                settings.line_api_base_url,
                data_base_url=settings.line_api_data_base_url,
            )
        # MySQL pool (Phase 1)
        if app.state.mysql_pool is None:
            try:
                app.state.mysql_pool = await create_mysql_pool(settings)
                logger.info("connected to MySQL at %s:%s db=%s", settings.mysql_host, settings.mysql_port, settings.mysql_database)
            except Exception:
                logger.exception("cannot connect to MySQL at %s:%s", settings.mysql_host, settings.mysql_port)
                app.state.mysql_pool = None

        try:
            await app.state.redis.ping()
            logger.info(
                "connected to Redis at %s:%s (prefix=%r)",
                settings.redis_host,
                settings.redis_port,
                settings.redis_prefix,
            )
        except Exception:
            logger.exception("cannot connect to Redis at %s:%s", settings.redis_host, settings.redis_port)
            raise

        if not settings.line_channel_secret or not settings.line_channel_access_token:
            logger.warning(
                "LINE credentials are incomplete; fill LINE_CHANNEL_SECRET and "
                "LINE_CHANNEL_ACCESS_TOKEN in .env before enabling the webhook"
            )

        logger.info("listening on %s:%s", settings.app_host, settings.app_port)
        yield

        await app.state.line_client.aclose()
        await app.state.redis.aclose()
        if getattr(app.state, "mysql_pool", None) is not None:
            app.state.mysql_pool.close()
            await app.state.mysql_pool.wait_closed()

    app.router.lifespan_context = lifespan
    return app


app = create_app()
"""Server-rendered platform admin UI (Jinja2).

Every page is rendered on the server; forms post back to HTML routes which call
``app.services.platform_service`` and then redirect (Post/Redirect/Get).  The
JSON API under ``/api/platform`` stays untouched.

Auth uses the shared Redis session (``platform_user`` key), so the browser only
holds an HttpOnly session cookie.  All mutating forms carry a CSRF token that
is compared against the one stored in the session.
"""
from __future__ import annotations

import csv
import io
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import aiomysql
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates

from app.config import Settings
from app.deps import (
    AdminUnavailable,
    get_app_settings,
    get_redis,
    require_platform_page_user,
    safe_admin_next,
)
from app.services import login_guard, platform_service
from app.services.platform_auth import (
    PlatformAuthError,
    change_platform_password,
    verify_platform_manager,
)
from app.session import RedisSession, get_session

router = APIRouter(prefix="/admin", include_in_schema=False)

_TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

_TAIPEI = timezone(timedelta(hours=8))


def _taipei(value: Any) -> str:
    """Render a naive UTC datetime in Asia/Taipei (display only)."""
    if value is None or value == "":
        return "—"
    if isinstance(value, str):
        return value.replace("T", " ")[:16]
    if not isinstance(value, datetime):
        return str(value)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(_TAIPEI).strftime("%Y-%m-%d %H:%M")


def _tojson_filter(value: Any) -> str:
    """JSON filter that handles datetime objects."""
    import json
    from datetime import datetime
    
    class DateTimeEncoder(json.JSONEncoder):
        def default(self, obj):
            if isinstance(obj, datetime):
                return obj.isoformat()
            return super().default(obj)
    
    return json.dumps(value, cls=DateTimeEncoder, ensure_ascii=False)


templates.env.filters["taipei"] = _taipei
templates.env.filters["tojson_filter"] = _tojson_filter

_MESSAGES = {
    "invalid_credentials": "帳號或密碼錯誤",
    "account_disabled": "此帳號已停用，請聯絡系統管理員",
    "shop_not_found": "找不到店家",
    "role_not_found": "角色不存在或已停用",
    "manager_not_found": "該店長不存在或已被移除",
    "user_create_failed": "建立店員資料失敗，請重試",
    "shop_id_generation_failed": "店家編號產生失敗，請重試",
    "invalid_params": "輸入資料不完整或格式不正確",
    "csrf_token_invalid": "表單已逾時，請重新整理頁面後再操作",
    "password_mismatch": "兩次輸入的新密碼不一致",
    "password_too_short": "新密碼至少需要 8 個字元",
    "delete_not_confirmed": "請勾選「確認刪除」後再送出",
    "unexpected": "系統發生錯誤，請稍後再試",
    "user_exists": "帳號已存在",
    "line_id_exists": "LINE ID 已被使用",
    "user_not_found": "找不到帳號",
    "invalid_user_level": "權限等級無效",
    "self_protection": "無法對自己執行此操作",
    "last_super_admin": "至少需保留一位超級管理員",
    "insufficient_level": "權限不足，無法操作該帳號",
}

_PROGRAM_ORDER = [
    "shop_manage",
    "view_biz",
    "create_product",
    "create_invite",
    "calc_order",
    "checkout_order",
    "photo_order",
    "edit_order",
]

_PROGRAM_LABELS = {
    "shop_manage": "店家管理程式",
    "view_biz": "看營業資訊",
    "create_product": "建立商品清單",
    "create_invite": "建立邀請碼",
    "calc_order": "計算 order",
    "checkout_order": "結帳 order",
    "photo_order": "拍照 order",
    "edit_order": "修改 order",
}


def message(code: str) -> str:
    return _MESSAGES.get(code, code)


def _admin_pool(request: Request) -> aiomysql.Pool:
    """Like ``get_mysql_pool`` but renders the admin error page when MySQL is down."""
    pool = getattr(request.app.state, "mysql_pool", None)
    if pool is None:
        raise AdminUnavailable("MySQL is not available")
    return pool


def _flash(session: RedisSession, level: str, text: str) -> None:
    session.set("admin_flash", {"level": level, "message": text})


def _csrf_token(session: RedisSession) -> str:
    token = session.get("admin_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session.set("admin_csrf", token)
    return token


def _verify_csrf(session: RedisSession, token: str) -> None:
    expected = session.get("admin_csrf")
    if not expected or not token or not secrets.compare_digest(str(expected), str(token)):
        raise HTTPException(status_code=400, detail="csrf_token_invalid")


def _render(
    request: Request,
    session: RedisSession,
    template: str,
    *,
    current_user: dict[str, Any] | None = None,
    status_code: int = 200,
    **context: Any,
) -> Any:
    payload: dict[str, Any] = {
        "current_user": current_user,
        "flash": session.pop("admin_flash", None),
        "csrf_token": _csrf_token(session),
        "active_nav": "",
    }
    payload.update(context)
    return templates.TemplateResponse(request, template, payload, status_code=status_code)


def _redirect(target: str, *, session: RedisSession | None = None, level: str = "ok", text: str | None = None) -> RedirectResponse:
    if session is not None and text:
        _flash(session, level, text)
    return RedirectResponse(target, status_code=303)


# ---------------------------------------------------------------------------
# Root & authentication
# ---------------------------------------------------------------------------


@router.get("")
async def admin_root() -> RedirectResponse:
    return RedirectResponse("/admin/dashboard", status_code=303)


@router.get("/")
async def admin_root_slash() -> RedirectResponse:
    return RedirectResponse("/admin/dashboard", status_code=303)


@router.get("/login")
async def login_page(
    request: Request,
    session: RedisSession = Depends(get_session),
) -> Any:
    if session.get("platform_user"):
        return RedirectResponse("/admin/dashboard", status_code=303)
    return _render(
        request,
        session,
        "login.html",
        next_path=safe_admin_next(request.query_params.get("next")) or "",
    )


@router.post("/login")
async def login_submit(
    request: Request,
    user_id: str = Form(..., alias="userId"),
    password: str = Form(...),
    csrf: str = Form(""),
    next_path: str = Form("", alias="next"),
    session: RedisSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> Any:
    _verify_csrf(session, csrf)
    redis = get_redis(request)
    ip = login_guard.client_ip(request, settings)
    user_agent = request.headers.get("user-agent")

    try:
        await login_guard.ensure_allowed(redis, settings, user_id=user_id, ip=ip)
    except login_guard.LoginBlocked as exc:
        await login_guard.delay_blocked(settings)
        _flash(session, "error", login_guard.block_message(exc))
        return _render(
            request,
            session,
            "login.html",
            status_code=429,
            next_path=safe_admin_next(next_path) or "",
        )

    try:
        user = await verify_platform_manager(pool, user_id, password, settings)
    except PlatformAuthError as exc:
        count = await login_guard.record_failure(redis, settings, user_id=user_id, ip=ip)
        login_guard.log_failure(
            user_id=user_id, ip=ip, user_agent=user_agent, reason=exc.code, count=count
        )
        await login_guard.delay_failure(settings)
        _flash(session, "error", message(exc.code))
        return RedirectResponse(
            f"/admin/login?userId={quote(user_id.strip())}", status_code=303
        )

    await login_guard.clear_user(redis, settings, user_id)
    session.set(
        "platform_user",
        {
            "id": user["id"],
            "userId": user["userId"],
            "userName": user["userName"],
            "userLevel": user["userLevel"],
        },
    )
    session.pop("admin_flash", None)
    return RedirectResponse(safe_admin_next(next_path) or "/admin/dashboard", status_code=303)


@router.post("/logout")
async def logout(
    csrf: str = Form(""),
    session: RedisSession = Depends(get_session),
) -> RedirectResponse:
    _verify_csrf(session, csrf)
    session.clear()
    return RedirectResponse("/admin/login", status_code=303)


@router.get("/password")
async def password_page(
    request: Request,
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
) -> Any:
    return _render(
        request,
        session,
        "password.html",
        current_user=current_user,
        active_nav="password",
    )


@router.post("/password")
async def password_submit(
    request: Request,
    old_password: str = Form(..., alias="oldPassword"),
    new_password: str = Form(..., alias="newPassword"),
    confirm_password: str = Form(..., alias="confirmPassword"),
    csrf: str = Form(""),
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)
    if new_password != confirm_password:
        return _redirect("/admin/password", session=session, level="error", text=message("password_mismatch"))
    if len(new_password) < 8:
        return _redirect("/admin/password", session=session, level="error", text=message("password_too_short"))

    redis = get_redis(request)
    user_id = current_user["userId"]
    try:
        await login_guard.ensure_password_allowed(redis, settings, user_id=user_id)
    except login_guard.LoginBlocked as exc:
        await login_guard.delay_blocked(settings)
        return _redirect(
            "/admin/password",
            session=session,
            level="error",
            text=login_guard.block_message(exc),
        )

    try:
        await change_platform_password(
            pool, user_id, old_password, new_password, settings
        )
    except PlatformAuthError as exc:
        await login_guard.record_password_failure(redis, settings, user_id=user_id)
        login_guard.log_failure(
            user_id=user_id,
            ip=login_guard.client_ip(request, settings),
            user_agent=request.headers.get("user-agent"),
            reason=f"change_password:{exc.code}",
        )
        await login_guard.delay_failure(settings)
        return _redirect("/admin/password", session=session, level="error", text=message(exc.code))

    await login_guard.clear_password_failures(redis, settings, user_id=user_id)
    return _redirect("/admin/password", session=session, text="密碼已更新")


# ---------------------------------------------------------------------------
# Platform Accounts
# ---------------------------------------------------------------------------


@router.get("/accounts")
async def accounts_page(
    request: Request,
    include_inactive: bool = Query(False),
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> Any:
    accounts = await platform_service.list_platform_users(
        pool, include_inactive=include_inactive, limit=200
    )
    # Remove password hashes
    for a in accounts:
        a.pop("userPasswd", None)

    # Determine if current user can manage each account
    current_level = current_user["userLevel"]
    current_id = current_user["userId"]
    for a in accounts:
        a["can_edit"] = (
            current_level >= a["userLevel"]
            and current_id != a["userId"]
            and not (a["userLevel"] == 100 and current_level < 100)
        )
        a["can_deactivate"] = (
            current_level >= a["userLevel"]
            and current_id != a["userId"]
            and not (a["userLevel"] == 100 and current_level < 100)
        )
        a["can_reset_pw"] = (
            current_level >= a["userLevel"]
            and not (a["userLevel"] == 100 and current_level < 100)
        )

    return _render(
        request,
        session,
        "accounts.html",
        current_user=current_user,
        active_nav="accounts",
        accounts=accounts,
        include_inactive=include_inactive,
    )


@router.post("/accounts")
async def accounts_create(
    request: Request,
    user_id: str = Form(..., alias="userId"),
    user_name: str = Form(..., alias="userName"),
    password: str = Form(...),
    confirm_password: str = Form(..., alias="confirmPassword"),
    user_level: int = Form(25, alias="userLevel"),
    line_id: str = Form("", alias="lineId"),
    csrf: str = Form(""),
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)

    if password != confirm_password:
        return _redirect("/admin/accounts", session=session, level="error", text=message("password_mismatch"))
    if len(password) < 8:
        return _redirect("/admin/accounts", session=session, level="error", text=message("password_too_short"))
    if not (1 <= user_level <= 100):
        return _redirect("/admin/accounts", session=session, level="error", text=message("invalid_user_level"))

    # Only super admin can create super admin
    if user_level == 100 and current_user["userLevel"] < 100:
        return _redirect("/admin/accounts", session=session, level="error", text=message("insufficient_level"))

    try:
        await platform_service.create_platform_user(
            pool,
            user_id.strip(),
            user_name.strip(),
            password,
            user_level=user_level,
            line_id=line_id.strip() or None,
            settings=settings,
        )
    except platform_service.PlatformServiceError as exc:
        return _redirect("/admin/accounts", session=session, level="error", text=message(exc.code))

    return _redirect("/admin/accounts", session=session, text=f"已建立帳號 {user_id.strip()}")


@router.post("/accounts/{target_user_id}/edit")
async def accounts_edit(
    target_user_id: str,
    request: Request,
    user_name: str = Form("", alias="userName"),
    user_level: str = Form("", alias="userLevel"),
    line_id: str = Form("", alias="lineId"),
    is_active: str = Form("", alias="isActive"),
    csrf: str = Form(""),
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)

    target = await platform_service.get_platform_user(pool, target_user_id)
    if not target:
        return _redirect("/admin/accounts", session=session, level="error", text=message("user_not_found"))

    target_level = target["userLevel"]
    current_level = current_user["userLevel"]
    current_id = current_user["userId"]

    # Permission check
    if current_level < target_level or (target["userLevel"] == 100 and current_level < 100):
        return _redirect("/admin/accounts", session=session, level="error", text=message("insufficient_level"))
    if current_id == target_user_id:
        return _redirect("/admin/accounts", session=session, level="error", text=message("self_protection"))

    try:
        updates: dict = {}
        if user_name.strip():
            updates["user_name"] = user_name.strip()
        if user_level.strip():
            new_level = int(user_level)
            if not (1 <= new_level <= 100):
                return _redirect("/admin/accounts", session=session, level="error", text=message("invalid_user_level"))
            if new_level > current_level and not (current_level == 100 and new_level == 100):
                return _redirect("/admin/accounts", session=session, level="error", text=message("insufficient_level"))
            updates["user_level"] = new_level
        if line_id.strip() or line_id == "":
            updates["line_id"] = line_id.strip() or None
        if is_active in ("true", "false"):
            new_active = is_active == "true"
            if new_active is False and target["userLevel"] == 100:
                super_count = await platform_service.count_super_admins(pool)
                if super_count <= 1:
                    return _redirect("/admin/accounts", session=session, level="error", text=message("last_super_admin"))
            updates["is_active"] = new_active

        if updates:
            await platform_service.update_platform_user(pool, target_user_id, **updates)
    except platform_service.PlatformServiceError as exc:
        return _redirect("/admin/accounts", session=session, level="error", text=message(exc.code))

    return _redirect("/admin/accounts", session=session, text=f"已更新帳號 {target_user_id}")


@router.post("/accounts/{target_user_id}/reset-password")
async def accounts_reset_password(
    target_user_id: str,
    request: Request,
    new_password: str = Form(..., alias="newPassword"),
    confirm_password: str = Form(..., alias="confirmPassword"),
    csrf: str = Form(""),
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    settings: Settings = Depends(get_app_settings),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)

    target = await platform_service.get_platform_user(pool, target_user_id)
    if not target:
        return _redirect("/admin/accounts", session=session, level="error", text=message("user_not_found"))

    target_level = target["userLevel"]
    current_level = current_user["userLevel"]

    if current_level < target_level or (target_level == 100 and current_level < 100):
        return _redirect("/admin/accounts", session=session, level="error", text=message("insufficient_level"))

    if new_password != confirm_password:
        return _redirect("/admin/accounts", session=session, level="error", text=message("password_mismatch"))
    if len(new_password) < 8:
        return _redirect("/admin/accounts", session=session, level="error", text=message("password_too_short"))

    try:
        await platform_service.reset_platform_user_password(
            pool, target_user_id, new_password, settings
        )
    except platform_service.PlatformServiceError as exc:
        return _redirect("/admin/accounts", session=session, level="error", text=message(exc.code))

    return _redirect("/admin/accounts", session=session, text=f"已重設密碼 {target_user_id}")


@router.post("/accounts/{target_user_id}/deactivate")
async def accounts_deactivate(
    target_user_id: str,
    request: Request,
    csrf: str = Form(""),
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)

    target = await platform_service.get_platform_user(pool, target_user_id)
    if not target:
        return _redirect("/admin/accounts", session=session, level="error", text=message("user_not_found"))

    target_level = target["userLevel"]
    current_level = current_user["userLevel"]
    current_id = current_user["userId"]

    if current_level < target_level or (target_level == 100 and current_level < 100):
        return _redirect("/admin/accounts", session=session, level="error", text=message("insufficient_level"))
    if current_id == target_user_id:
        return _redirect("/admin/accounts", session=session, level="error", text=message("self_protection"))

    if target_level == 100:
        super_count = await platform_service.count_super_admins(pool)
        if super_count <= 1:
            return _redirect("/admin/accounts", session=session, level="error", text=message("last_super_admin"))

    try:
        await platform_service.delete_platform_user(pool, target_user_id)
    except platform_service.PlatformServiceError as exc:
        return _redirect("/admin/accounts", session=session, level="error", text=message(exc.code))

    return _redirect("/admin/accounts", session=session, text=f"已停用帳號 {target_user_id}")


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


@router.get("/dashboard")
async def dashboard(
    request: Request,
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> Any:
    stats = await platform_service.get_dashboard_stats(pool)
    roles = await platform_service.list_roles(pool)
    recent = await platform_service.list_shops(pool, limit=5)
    max_role_count = max(stats["roleCounts"].values(), default=0) or 1
    return _render(
        request,
        session,
        "dashboard.html",
        current_user=current_user,
        active_nav="dashboard",
        stats=stats,
        roles=roles,
        recent=recent,
        max_role_count=max_role_count,
    )


# ---------------------------------------------------------------------------
# Shops
# ---------------------------------------------------------------------------


@router.get("/shops")
async def shops_page(
    request: Request,
    includeDeleted: bool = Query(False),
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> Any:
    shops = await platform_service.list_shops(
        pool, include_deleted=includeDeleted, limit=200
    )
    return _render(
        request,
        session,
        "shops.html",
        current_user=current_user,
        active_nav="shops",
        shops=shops,
        include_deleted=includeDeleted,
    )


@router.post("/shops")
async def shops_create(
    contact1: str = Form(...),
    shopName: str = Form(""),
    bossName: str = Form(""),
    bossTel: str = Form(""),
    contact2: str = Form(""),
    csrf: str = Form(""),
    _: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)
    try:
        shop = await platform_service.create_shop(
            pool,
            contact1,
            shop_name=shopName or None,
            boss_name=bossName or None,
            boss_tel=bossTel or None,
            contact2=contact2 or None,
        )
    except platform_service.PlatformServiceError as exc:
        return _redirect("/admin/shops", session=session, level="error", text=message(exc.code))
    return _redirect(
        f"/admin/shops/{quote(shop['shopId'])}",
        session=session,
        text=f"已建立店家 {shop['shopName']}（{shop['shopId']}）",
    )


@router.get("/shops/{shop_id}")
async def shop_detail(
    shop_id: str,
    request: Request,
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> Any:
    shop = await platform_service.get_shop(pool, shop_id)
    if not shop:
        return _redirect("/admin/shops", session=session, level="error", text=message("shop_not_found"))

    staff = await platform_service.list_shop_staff(
        pool, shop_id=shop_id, active_only=False, limit=200
    )
    roles = await platform_service.list_roles(pool)
    managers = [row for row in staff if row["roleId"] == "manager" and row["linkActive"] == 1]
    others = [row for row in staff if not (row["roleId"] == "manager" and row["linkActive"] == 1)]

    return _render(
        request,
        session,
        "shop_detail.html",
        current_user=current_user,
        active_nav="shops",
        shop=shop,
        managers=managers,
        others=others,
        roles=roles,
    )


@router.post("/shops/{shop_id}/manager/assign")
async def shop_manager_assign(
    shop_id: str,
    lineId: str = Form(...),
    roleId: str = Form("manager"),
    csrf: str = Form(""),
    _: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)
    try:
        await platform_service.assign_shop_manager(pool, shop_id, lineId, roleId)
    except platform_service.PlatformServiceError as exc:
        return _redirect(
            f"/admin/shops/{quote(shop_id)}", session=session, level="error", text=message(exc.code)
        )
    return _redirect(
        f"/admin/shops/{quote(shop_id)}",
        session=session,
        text=f"已指派 {lineId.strip()} 為 {roleId}",
    )


@router.post("/shops/{shop_id}/manager/change")
async def shop_manager_change(
    shop_id: str,
    lineId: str = Form(...),
    roleId: str = Form("manager"),
    csrf: str = Form(""),
    _: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)
    try:
        await platform_service.change_shop_manager(pool, shop_id, lineId, roleId)
    except platform_service.PlatformServiceError as exc:
        return _redirect(
            f"/admin/shops/{quote(shop_id)}", session=session, level="error", text=message(exc.code)
        )
    return _redirect(
        f"/admin/shops/{quote(shop_id)}",
        session=session,
        text=f"已更換店長為 {lineId.strip()}",
    )


@router.post("/shops/{shop_id}/manager/remove")
async def shop_manager_remove(
    shop_id: str,
    lineId: str = Form(...),
    csrf: str = Form(""),
    _: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)
    try:
        await platform_service.remove_shop_manager(pool, shop_id, lineId)
    except platform_service.PlatformServiceError as exc:
        return _redirect(
            f"/admin/shops/{quote(shop_id)}", session=session, level="error", text=message(exc.code)
        )
    return _redirect(
        f"/admin/shops/{quote(shop_id)}",
        session=session,
        text=f"已移除店長 {lineId.strip()}",
    )


@router.post("/shops/{shop_id}/delete")
async def shop_delete(
    shop_id: str,
    confirm: str = Form(""),
    csrf: str = Form(""),
    _: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)
    if confirm != "yes":
        return _redirect(
            f"/admin/shops/{quote(shop_id)}",
            session=session,
            level="error",
            text=message("delete_not_confirmed"),
        )
    try:
        await platform_service.soft_delete_shop(pool, shop_id)
    except platform_service.PlatformServiceError as exc:
        return _redirect("/admin/shops", session=session, level="error", text=message(exc.code))
    return _redirect("/admin/shops", session=session, text=f"已刪除店家 {shop_id}")


# ---------------------------------------------------------------------------
# Staff
# ---------------------------------------------------------------------------


@router.get("/staff")
async def staff_page(
    request: Request,
    shopId: str = Query(""),
    roleId: str = Query(""),
    keyword: str = Query(""),
    activeOnly: bool = Query(True),
    guestFilter: str = Query(""),  # "", "include_guests", "guest_only"
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> Any:
    # Derive boolean flags from guestFilter
    guestOnly = guestFilter == "guest_only"
    includeGuests = guestFilter == "include_guests"

    shops = await platform_service.list_shops(pool, limit=500)
    roles = await platform_service.list_roles(pool)
    staff = await platform_service.list_shop_staff(
        pool,
        shop_id=shopId or None,
        role_id=roleId or None,
        keyword=keyword or None,
        active_only=activeOnly,
        guest_only=guestOnly,
        include_guests=includeGuests,
        limit=500,
    )
    return _render(
        request,
        session,
        "staff.html",
        current_user=current_user,
        active_nav="staff",
        shops=shops,
        roles=roles,
        staff=staff,
        filters={
            "shopId": shopId,
            "roleId": roleId,
            "keyword": keyword,
            "activeOnly": activeOnly,
            "guestOnly": guestOnly,
            "includeGuests": includeGuests,
            "guestFilter": guestFilter,
        },
    )


# ---------------------------------------------------------------------------
# Roles & role auth
# ---------------------------------------------------------------------------


@router.get("/roles")
async def roles_page(
    request: Request,
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> Any:
    roles = await platform_service.list_roles(pool)
    role_auth = await platform_service.list_role_auth(pool)

    matrix: dict[str, dict[str, int]] = {}
    for row in role_auth:
        matrix.setdefault(row["programName"], {})[row["roleId"]] = int(row["isExecute"])

    known = [name for name in _PROGRAM_ORDER if name in matrix]
    extra = sorted(name for name in matrix if name not in _PROGRAM_ORDER)
    programs = known + extra

    return _render(
        request,
        session,
        "roles.html",
        current_user=current_user,
        active_nav="roles",
        roles=roles,
        programs=programs,
        matrix=matrix,
        program_labels=_PROGRAM_LABELS,
    )


@router.post("/roles/auth")
async def roles_set_auth(
    roleId: str = Form(...),
    programName: str = Form(...),
    isExecute: int = Form(...),
    csrf: str = Form(""),
    _: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> RedirectResponse:
    _verify_csrf(session, csrf)
    try:
        await platform_service.set_role_auth(pool, roleId, programName, isExecute)
    except platform_service.PlatformServiceError as exc:
        return _redirect("/admin/roles", session=session, level="error", text=message(exc.code))
    state = "啟用" if isExecute == 1 else "停用"
    return _redirect(
        "/admin/roles",
        session=session,
        text=f"已{state} {roleId} 的 {programName}",
    )


# ---------------------------------------------------------------------------
# Audit Log
# ---------------------------------------------------------------------------


@router.get("/audit")
async def audit_page(
    request: Request,
    actor_user_id: str = Query(None, max_length=32),
    target_type: str = Query(None, max_length=32),
    target_id: str = Query(None, max_length=64),
    action: str = Query(None, max_length=32),
    start_date: str = Query(None, description="YYYY-MM-DD"),
    end_date: str = Query(None, description="YYYY-MM-DD"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=200),
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    session: RedisSession = Depends(get_session),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> Any:
    # Only super admin (userLevel >= 90) can access audit logs
    if current_user["userLevel"] < 90:
        return _redirect("/admin/dashboard", session=session, level="error", text=message("insufficient_level"))

    # Build query conditions
    conditions = []
    params: list = []

    if actor_user_id:
        conditions.append("actorUserId = %s")
        params.append(actor_user_id.strip())
    if target_type:
        conditions.append("targetType = %s")
        params.append(target_type.strip())
    if target_id:
        conditions.append("targetId = %s")
        params.append(target_id.strip())
    if action:
        conditions.append("action = %s")
        params.append(action.strip())
    if start_date:
        conditions.append("createdAt >= %s")
        params.append(start_date + " 00:00:00")
    if end_date:
        conditions.append("createdAt <= %s")
        params.append(end_date + " 23:59:59")

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    offset = (page - 1) * limit

    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET time_zone = '+00:00'")
        async with conn.cursor(aiomysql.DictCursor) as cur:
            # Get total count
            await cur.execute(
                f"SELECT COUNT(*) as c FROM pfAuditLog {where}",
                tuple(params),
            )
            count_row = await cur.fetchone()
            total = count_row["c"] if count_row else 0

            # Get paginated results
            params_extended = params + [limit, offset]
            await cur.execute(
                f"""
                SELECT id, actorUserId, actorUserName, actorUserLevel, actorIp,
                       actorUserAgent, targetType, targetId, targetName, action,
                       oldValues, newValues, requestId, createdAt
                FROM pfAuditLog
                {where}
                ORDER BY createdAt DESC, id DESC
                LIMIT %s OFFSET %s
                """,
                tuple(params + [limit, offset]),
            )
            rows = await cur.fetchall()

    # Get unique values for filter dropdowns
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET time_zone = '+00:00'")
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute("SELECT DISTINCT actorUserId, actorUserName FROM pfAuditLog ORDER BY actorUserId")
            actors = await cur.fetchall()
            await cur.execute("SELECT DISTINCT targetType FROM pfAuditLog WHERE targetType IS NOT NULL ORDER BY targetType")
            target_types = await cur.fetchall()
            await cur.execute("SELECT DISTINCT action FROM pfAuditLog WHERE action IS NOT NULL ORDER BY action")
            actions = await cur.fetchall()

    total_pages = (total + limit - 1) // limit

    # Build pagination URLs
    base_query = {
        "actor_user_id": actor_user_id,
        "target_type": target_type,
        "target_id": target_id,
        "action": action,
        "start_date": start_date,
        "end_date": end_date,
    }
    # Remove None/empty values
    base_query = {k: v for k, v in base_query.items() if v}
    
    prev_url = None
    if page > 1:
        prev_query = {**base_query, "page": page - 1}
        prev_url = f"{request.url_for('audit_page')}?{urlencode(prev_query)}"
    
    next_url = None
    if page < total_pages:
        next_query = {**base_query, "page": page + 1}
        next_url = f"{request.url_for('audit_page')}?{urlencode(next_query)}"

    pagination={
        "page": page,
        "limit": limit,
        "total": total,
        "total_pages": total_pages,
        "prev_url": prev_url,
        "next_url": next_url,
        }

    return _render(
        request,
        session,
        "audit.html",
        current_user=current_user,
        active_nav="audit",
        audits=rows,
        actors=actors,
        target_types=target_types,
        actions=actions,
        filters={
            "actor_user_id": actor_user_id,
            "target_type": target_type,
            "target_id": target_id,
            "action": action,
            "start_date": start_date,
            "end_date": end_date,
        },
        pagination=pagination,
    )


@router.get("/audit/export")
async def audit_export(
    actor_user_id: str = Query(None, max_length=32),
    target_type: str = Query(None, max_length=32),
    target_id: str = Query(None, max_length=64),
    action: str = Query(None, max_length=32),
    start_date: str = Query(None),
    end_date: str = Query(None),
    current_user: dict[str, Any] = Depends(require_platform_page_user),
    pool: aiomysql.Pool = Depends(_admin_pool),
) -> Any:
    # Only super admin (userLevel >= 90) can access audit logs
    if current_user["userLevel"] < 90:
        return _redirect("/admin/dashboard", level="error", text=message("insufficient_level"))

    # Build query conditions (same as audit_page)
    conditions = []
    params: list = []

    if actor_user_id:
        conditions.append("actorUserId = %s")
        params.append(actor_user_id.strip())
    if target_type:
        conditions.append("targetType = %s")
        params.append(target_type.strip())
    if target_id:
        conditions.append("targetId = %s")
        params.append(target_id.strip())
    if action:
        conditions.append("action = %s")
        params.append(action.strip())
    if start_date:
        conditions.append("createdAt >= %s")
        params.append(start_date + " 00:00:00")
    if end_date:
        conditions.append("createdAt <= %s")
        params.append(end_date + " 23:59:59")

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            await cur.execute("SET time_zone = '+00:00'")
        async with conn.cursor(aiomysql.DictCursor) as cur:
            await cur.execute(
                f"""
                SELECT id, actorUserId, actorUserName, actorUserLevel, actorIp,
                       actorUserAgent, targetType, targetId, targetName, action,
                       oldValues, newValues, requestId, createdAt
                FROM pfAuditLog
                {where}
                ORDER BY createdAt DESC, id DESC
                """,
                tuple(params),
            )
            rows = await cur.fetchall()

    # Generate CSV
    import csv
    import io
    from fastapi.responses import StreamingResponse

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "ID", "操作者ID", "操作者名稱", "權限等級", "操作者IP", "User-Agent",
        "目標類型", "目標ID", "目標名稱", "動作", "舊值", "新值", "請求ID", "建立時間"
    ])
    for row in rows:
        writer.writerow([
            row["id"],
            row["actorUserId"],
            row["actorUserName"],
            row["actorUserLevel"],
            row["actorIp"] or "",
            row["actorUserAgent"] or "",
            row["targetType"],
            row["targetId"],
            row["targetName"] or "",
            row["action"],
            row["oldValues"] if row["oldValues"] else "",
            row["newValues"] if row["newValues"] else "",
            row["requestId"] or "",
            row["createdAt"].strftime("%Y-%m-%d %H:%M:%S") if row["createdAt"] else "",
        ])

    output.seek(0)
    filename = f"audit_log_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}.csv"
    return StreamingResponse(
        io.StringIO(output.getvalue()),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

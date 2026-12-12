"""Platform audit log query API."""
from __future__ import annotations

import aiomysql
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.config import Settings
from app.deps import get_app_settings, get_current_platform_user, get_mysql_pool

router = APIRouter(prefix="/api/platform/audit", tags=["platform-audit"])


class AuditLogResponse(BaseModel):
    id: int
    actorUserId: str
    actorUserName: str
    actorUserLevel: int
    actorIp: str | None
    actorUserAgent: str | None
    targetType: str
    targetId: str
    targetName: str | None
    action: str
    oldValues: dict | None
    newValues: dict | None
    requestId: str | None
    createdAt: str


@router.get("")
async def list_audit_logs(
    actor_user_id: str | None = Query(None, max_length=32),
    target_type: str | None = Query(None, max_length=32),
    target_id: str | None = Query(None, max_length=64),
    action: str | None = Query(None, max_length=32),
    start_date: str | None = Query(None, description="ISO format YYYY-MM-DD"),
    end_date: str | None = Query(None, description="ISO format YYYY-MM-DD"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(get_current_platform_user),
    pool: aiomysql.Pool = Depends(get_mysql_pool),
) -> dict:
    # Only super admin (userLevel >= 90) can access audit logs
    if current_user["userLevel"] < 90:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail="insufficient_level")

    conditions = []
    params: list = []

    if actor_user_id:
        conditions.append("actorUserId = %s")
        params.append(actor_user_id)
    if target_type:
        conditions.append("targetType = %s")
        params.append(target_type)
    if target_id:
        conditions.append("targetId = %s")
        params.append(target_id)
    if action:
        conditions.append("action = %s")
        params.append(action)
    if start_date:
        conditions.append("createdAt >= %s")
        params.append(start_date + " 00:00:00")
    if end_date:
        conditions.append("createdAt <= %s")
        params.append(end_date + " 23:59:59")

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    async with pool.acquire() as conn:
        cur = await conn.cursor()
        await cur.execute("SET time_zone = '+00:00'")
        await cur.close()
        cur = await conn.cursor(aiomysql.DictCursor)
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
            tuple(params_extended),
        )
        rows = await cur.fetchall()

    # Convert to response format
    audits = []
    for row in rows:
        audits.append({
            "id": row["id"],
            "actorUserId": row["actorUserId"],
            "actorUserName": row["actorUserName"],
            "actorUserLevel": row["actorUserLevel"],
            "actorIp": row["actorIp"],
            "actorUserAgent": row["actorUserAgent"],
            "targetType": row["targetType"],
            "targetId": row["targetId"],
            "targetName": row["targetName"],
            "action": row["action"],
            "oldValues": row["oldValues"],
            "newValues": row["newValues"],
            "requestId": row["requestId"],
            "createdAt": row["createdAt"].strftime("%Y-%m-%d %H:%M:%S") if row["createdAt"] else None,
        })

    return {"audits": audits, "total": total}

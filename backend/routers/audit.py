"""调用审计与配额查询接口（只读）

当前阶段只记录、不拦截：配额超限不拒绝请求，仅供前端展示与排查。
归属从登录态拿：普通用户只能看自己的日志与配额，admin 可查全部。
"""
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db
from deps import get_current_user
from errors import Ok
from models import AiCallLog, User
from services.access import is_admin
from services.audit import count_calls_today

router = APIRouter(prefix="/api", tags=["audit"])


class AiCallLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trace_id: str
    user_id: int | None
    model_used: str | None
    is_fallback: bool
    latency_ms: int | None
    status: str
    error_detail: dict | None
    created_at: datetime


class QuotaOut(BaseModel):
    user_id: int
    daily_quota: int
    used_today: int
    remaining: int
    # 当前阶段只审计不拦截，前端据此决定是否提示"即将超限"
    enforced: bool = False


@router.get("/audit/logs", response_model=Ok[list[AiCallLogOut]])
async def list_audit_logs(
    user_id: int | None = None,
    status: str | None = Query(default=None, pattern="^(success|failed)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """按时间倒序返回调用日志。

    普通用户强制只看自己的（传了别人的 user_id 也无效），admin 可按用户筛选。
    """
    stmt = select(AiCallLog).order_by(AiCallLog.id.desc())
    if is_admin(user):
        if user_id is not None:
            stmt = stmt.where(AiCallLog.user_id == user_id)
    else:
        stmt = stmt.where(AiCallLog.user_id == user.id)
    if status is not None:
        stmt = stmt.where(AiCallLog.status == status)
    stmt = stmt.offset(offset).limit(limit)
    result = await db.execute(stmt)
    return Ok(data=result.scalars().all())


@router.get("/quota", response_model=Ok[QuotaOut])
async def get_quota(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """今日已用调用次数与配额上限。仅统计成功的调用。"""
    used = await count_calls_today(db, user.id)
    return Ok(
        data=QuotaOut(
            user_id=user.id,
            daily_quota=user.daily_quota,
            used_today=used,
            remaining=max(user.daily_quota - used, 0),
        )
    )

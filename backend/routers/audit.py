"""调用审计与配额查询接口（只读）

当前阶段只记录、不拦截：配额超限不拒绝请求，仅供前端展示与排查。
鉴权补齐后，user_id 应改为从登录态获取，不再接受查询参数。
"""
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db
from errors import BizError, Ok
from models import AiCallLog, User
from services.audit import count_calls_today

router = APIRouter(prefix="/api", tags=["audit"])

# 无鉴权阶段的兜底用户，与 chat_sessions.create_chat_session 的默认值一致
DEFAULT_USER_ID = 1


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
    db: AsyncSession = Depends(get_db),
):
    """按时间倒序返回调用日志，可按用户与状态筛选。"""
    stmt = select(AiCallLog).order_by(AiCallLog.id.desc())
    if user_id is not None:
        stmt = stmt.where(AiCallLog.user_id == user_id)
    if status is not None:
        stmt = stmt.where(AiCallLog.status == status)
    stmt = stmt.offset(offset).limit(limit)
    result = await db.execute(stmt)
    return Ok(data=result.scalars().all())


@router.get("/quota", response_model=Ok[QuotaOut])
async def get_quota(
    user_id: int = DEFAULT_USER_ID,
    db: AsyncSession = Depends(get_db),
):
    """今日已用调用次数与配额上限。仅统计成功的调用。"""
    user = await db.get(User, user_id)
    if user is None:
        raise BizError("用户不存在", status_code=404)

    used = await count_calls_today(db, user_id)
    return Ok(
        data=QuotaOut(
            user_id=user_id,
            daily_quota=user.daily_quota,
            used_today=used,
            remaining=max(user.daily_quota - used, 0),
        )
    )

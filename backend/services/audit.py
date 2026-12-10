"""AI 调用审计：每次模型调用写一条 ai_call_logs。

记录字段对齐需求文档「可观测性与容错」：唯一追踪编号、耗时、使用的模型、
是否走了备用模型、状态与错误详情。

设计约束：
- 用独立数据库会话写入。流式响应期间请求级 session 已关闭，不能复用；
  后台任务（文档入库）也没有请求级 session。
- 审计失败绝不能影响主流程：写库异常只记日志后吞掉。
- 不记录 prompt / 回答正文，避免把用户内容写进日志表（只记错误类型与摘要）。
"""
import logging
import time
import uuid
from contextvars import ContextVar
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db import AsyncSessionLocal
from models import AiCallLog

logger = logging.getLogger(__name__)

# 当前请求归属的用户。embeddings 这类底层服务拿不到 user_id，
# 由路由层在入口处设置，调用链下游通过 contextvar 读取。
# 后台任务（文档入库）没有请求上下文，保持 None。
_current_user_id: ContextVar[int | None] = ContextVar("audit_user_id", default=None)


def set_current_user(user_id: int | None) -> None:
    """在请求入口设置当前用户，供下游调用点读取。"""
    _current_user_id.set(user_id)


def get_current_user() -> int | None:
    return _current_user_id.get()


def new_trace_id() -> str:
    return uuid.uuid4().hex


def _error_detail(exc: BaseException) -> dict:
    """只记类型与摘要，不记完整堆栈和用户内容。"""
    return {"type": type(exc).__name__, "message": str(exc)[:500]}


async def log_ai_call(
    *,
    model: str,
    status: str,
    latency_ms: int,
    user_id: int | None = None,
    is_fallback: bool = False,
    error_detail: dict | None = None,
    trace_id: str | None = None,
) -> None:
    """写一条调用日志。status: success / failed。"""
    if user_id is None:
        user_id = get_current_user()
    try:
        async with AsyncSessionLocal() as session:
            session.add(
                AiCallLog(
                    trace_id=trace_id or new_trace_id(),
                    user_id=user_id,
                    model_used=model,
                    is_fallback=is_fallback,
                    latency_ms=latency_ms,
                    status=status,
                    error_detail=error_detail,
                )
            )
            await session.commit()
    except Exception:  # noqa: BLE001 - 审计失败不能影响主流程
        logger.exception("写入 AI 调用日志失败（已忽略）")


class track_call:
    """异步上下文管理器：计时并在退出时写一条日志。

    用法：
        async with track_call(model=MODEL):
            resp = await client.chat.completions.create(...)

    正常退出记 success，抛异常记 failed 并把异常摘要写入 error_detail，
    异常本身照常向上抛（不改变原有错误处理行为）。
    """

    def __init__(
        self,
        *,
        model: str,
        user_id: int | None = None,
        is_fallback: bool = False,
        trace_id: str | None = None,
    ) -> None:
        self.model = model
        self.user_id = user_id
        self.is_fallback = is_fallback
        self.trace_id = trace_id or new_trace_id()
        self._start = 0.0

    async def __aenter__(self) -> "track_call":
        self._start = time.perf_counter()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> bool:
        latency_ms = int((time.perf_counter() - self._start) * 1000)
        if exc is None:
            await log_ai_call(
                model=self.model,
                status="success",
                latency_ms=latency_ms,
                user_id=self.user_id,
                is_fallback=self.is_fallback,
                trace_id=self.trace_id,
            )
        else:
            await log_ai_call(
                model=self.model,
                status="failed",
                latency_ms=latency_ms,
                user_id=self.user_id,
                is_fallback=self.is_fallback,
                error_detail=_error_detail(exc),
                trace_id=self.trace_id,
            )
        return False  # 不吞异常


def today_start() -> datetime:
    """今天 0 点（本地时区）。配额按自然日统计。"""
    now = datetime.now().astimezone()
    return now.replace(hour=0, minute=0, second=0, microsecond=0)


async def count_calls_today(db: AsyncSession, user_id: int) -> int:
    """统计某用户今天的成功调用次数（失败的调用不占配额）。"""
    stmt = select(func.count()).select_from(AiCallLog).where(
        AiCallLog.user_id == user_id,
        AiCallLog.status == "success",
        AiCallLog.created_at >= today_start(),
    )
    return int((await db.execute(stmt)).scalar_one())


__all__ = [
    "count_calls_today",
    "get_current_user",
    "log_ai_call",
    "new_trace_id",
    "set_current_user",
    "today_start",
    "track_call",
]

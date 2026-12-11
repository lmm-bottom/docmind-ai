"""请求级依赖：解析当前登录用户。

需要登录的接口统一写 ``user: User = Depends(get_current_user)``，
路由里不再自己读 Authorization 头，也不再有「默认 demo 用户」的兜底。
"""
from typing import NoReturn

from fastapi import Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db
from errors import BizError
from models import User
from services.security import TokenError, decode_access_token

# 前端靠这个码区分「token 失效，该跳登录页」与「账密错误，只弹提示」：
# 两者都是 401，但只有前者需要清登录态。
UNAUTHORIZED_CODE = 40100


def _raise_unauthorized(message: str) -> NoReturn:
    raise BizError(message, status_code=401, code=UNAUTHORIZED_CODE)


def extract_token(request: Request, query_token: str | None) -> str:
    """从请求里取 token：优先 Authorization 头，其次 ?token=。

    EventSource 不能自定义请求头，文档状态事件流只能把 token 拼在 URL 上；
    其余接口都走 Authorization 头，token 不会出现在访问日志里。
    """
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
        if token:
            return token
    if query_token:
        return query_token.strip()
    _raise_unauthorized("请先登录")


async def resolve_user(db: AsyncSession, raw_token: str | None) -> User:
    """把 token 换成 User；无效一律抛 401。

    单独抽出来是给 SSE 端点用的：那种长连接不能依赖 ``get_db``
    （连接会一直被占着），只能自己开短生命周期 session 校验完就关。
    """
    if not raw_token:
        _raise_unauthorized("请先登录")

    try:
        payload = decode_access_token(raw_token)
    except TokenError as exc:
        _raise_unauthorized(str(exc))

    try:
        user_id = int(payload.get("sub"))
    except (TypeError, ValueError):
        _raise_unauthorized("登录状态无效，请重新登录")

    user = await db.get(User, user_id)
    if user is None:
        # 用户被删了但 token 还没过期：按未登录处理，避免后续外键报错
        _raise_unauthorized("用户不存在，请重新登录")
    return user


async def get_current_user(
    request: Request,
    token: str | None = Query(default=None, include_in_schema=False),
    db: AsyncSession = Depends(get_db),
) -> User:
    return await resolve_user(db, extract_token(request, token))

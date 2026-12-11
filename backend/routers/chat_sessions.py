"""会话管理接口：会话的增删改查 + 历史消息读取

与 routers/chat.py 的分工：
- 本文件：会话与消息的持久化管理（不涉及大模型、检索、SSE）
- chat.py：POST /api/chat 流式问答（意图识别、向量检索、SSE 推送）
"""
from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db
from deps import get_current_user
from errors import BizError, Ok, success_body
from models import ChatMessage, ChatSession, User
from services.access import get_readable_kb

router = APIRouter(prefix="/api", tags=["chat-sessions"])


# ---------- 请求 / 响应模型 ----------


class ChatSessionCreate(BaseModel):
    kb_id: int | None = None
    title: str | None = Field(default=None, max_length=255)


class ChatSessionUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=255)


class ChatSessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    kb_id: int | None
    title: str | None
    created_at: datetime


class ChatMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int
    role: str
    content: str
    citations: list | None
    attachments: dict | None
    created_at: datetime


# ---------- 会话管理 ----------


async def _get_own_session(
    db: AsyncSession, session_id: int, user: User
) -> ChatSession:
    """取会话并校验归属。

    别人的会话一律回 404 而不是 403：会话 id 是自增的，用 403 等于告诉调用方
    「这个 id 存在」，可以被用来探测别人的数据量。
    """
    chat_session = await db.get(ChatSession, session_id)
    if chat_session is None or chat_session.user_id != user.id:
        raise BizError("会话不存在", status_code=404)
    return chat_session


@router.post("/chat/sessions", response_model=Ok[ChatSessionOut], status_code=201)
async def create_chat_session(
    payload: ChatSessionCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # 绑定知识库时校验可读性：否则可以把会话挂到别人的库上再借问答读内容
    if payload.kb_id is not None:
        await get_readable_kb(db, payload.kb_id, user)

    chat_session = ChatSession(
        user_id=user.id,
        kb_id=payload.kb_id,
        title=payload.title,
    )
    db.add(chat_session)
    await db.commit()
    await db.refresh(chat_session)
    return Ok(data=chat_session)


@router.get("/chat/sessions", response_model=Ok[list[ChatSessionOut]])
async def list_chat_sessions(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(
        select(ChatSession)
        .where(ChatSession.user_id == user.id)
        .order_by(ChatSession.id.desc())
    )
    return Ok(data=result.scalars().all())


@router.get(
    "/chat/sessions/{session_id}/messages",
    response_model=Ok[list[ChatMessageOut]],
)
async def list_chat_messages(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await _get_own_session(db, session_id, user)
    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id)
    )
    return Ok(data=result.scalars().all())


@router.patch("/chat/sessions/{session_id}", response_model=Ok[ChatSessionOut])
async def update_chat_session(
    session_id: int,
    payload: ChatSessionUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    chat_session = await _get_own_session(db, session_id, user)

    chat_session.title = payload.title.strip()
    await db.commit()
    await db.refresh(chat_session)
    return Ok(data=chat_session)


@router.post("/chat/delete/sessions/{session_id}")
async def delete_chat_session(
    session_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    chat_session = await _get_own_session(db, session_id, user)

    # chat_messages.session_id 外键是 ON DELETE CASCADE，消息随会话一起删除
    await db.delete(chat_session)
    await db.commit()
    return success_body("删除成功", data=None)

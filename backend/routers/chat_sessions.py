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
from errors import BizError, Ok, success_body
from models import ChatMessage, ChatSession, KnowledgeBase, User
router = APIRouter(prefix="/api", tags=["chat-sessions"])


# ---------- 请求 / 响应模型 ----------


class ChatSessionCreate(BaseModel):
    user_id: int = 1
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


@router.post("/chat/sessions", response_model=Ok[ChatSessionOut], status_code=201)
async def create_chat_session(
    payload: ChatSessionCreate,
    db: AsyncSession = Depends(get_db),
):
    if await db.get(User, payload.user_id) is None:
        raise BizError("user_id 对应的用户不存在", status_code=400)
    if payload.kb_id is not None and await db.get(KnowledgeBase, payload.kb_id) is None:
        raise BizError("kb_id 对应的知识库不存在", status_code=400)

    chat_session = ChatSession(
        user_id=payload.user_id,
        kb_id=payload.kb_id,
        title=payload.title,
    )
    db.add(chat_session)
    await db.commit()
    await db.refresh(chat_session)
    return Ok(data=chat_session)


@router.get("/chat/sessions", response_model=Ok[list[ChatSessionOut]])
async def list_chat_sessions(
    user_id: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(ChatSession).order_by(ChatSession.id.desc())
    if user_id is not None:
        stmt = stmt.where(ChatSession.user_id == user_id)
    result = await db.execute(stmt)
    return Ok(data=result.scalars().all())


@router.get(
    "/chat/sessions/{session_id}/messages",
    response_model=Ok[list[ChatMessageOut]],
)
async def list_chat_messages(session_id: int, db: AsyncSession = Depends(get_db)):
    if await db.get(ChatSession, session_id) is None:
        raise BizError("会话不存在", status_code=404)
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
    db: AsyncSession = Depends(get_db),
):
    chat_session = await db.get(ChatSession, session_id)
    if chat_session is None:
        raise BizError("会话不存在", status_code=404)

    chat_session.title = payload.title.strip()
    await db.commit()
    await db.refresh(chat_session)
    return Ok(data=chat_session)


@router.post("/chat/delete/sessions/{session_id}")
async def delete_chat_session(session_id: int, db: AsyncSession = Depends(get_db)):
    chat_session = await db.get(ChatSession, session_id)
    if chat_session is None:
        raise BizError("会话不存在", status_code=404)

    # chat_messages.session_id 外键是 ON DELETE CASCADE，消息随会话一起删除
    await db.delete(chat_session)
    await db.commit()
    return success_body("删除成功", data=None)

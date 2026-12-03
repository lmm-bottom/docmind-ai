"""对话接口：SSE 流式 + 会话/消息持久化"""
import os
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db import AsyncSessionLocal, get_db
from models import ChatMessage, ChatSession, KnowledgeBase, User

router = APIRouter(prefix="/api", tags=["chat"])

client = AsyncOpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY", ""),
    base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
)


# ---------- 请求 / 响应模型 ----------


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    # 传了 session_id 才会把本轮问答写入 chat_messages
    session_id: int | None = None
    kb_id: int | None = None


class ChatSessionCreate(BaseModel):
    user_id: int = 1
    kb_id: int | None = None
    title: str | None = Field(default=None, max_length=255)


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
    created_at: datetime


# ---------- 持久化辅助 ----------


async def _append_message(session_id: int, role: str, content: str) -> None:
    """流式响应期间不能复用请求级 session，这里单独开一个会话写库。"""
    async with AsyncSessionLocal() as session:
        session.add(
            ChatMessage(session_id=session_id, role=role, content=content)
        )
        # 首条用户消息自动作为会话标题
        if role == "user":
            chat_session = await session.get(ChatSession, session_id)
            if chat_session is not None and not chat_session.title:
                chat_session.title = content[:50]
        await session.commit()


# ---------- 会话管理 ----------


@router.post("/chat/sessions", response_model=ChatSessionOut, status_code=201)
async def create_chat_session(
    payload: ChatSessionCreate,
    db: AsyncSession = Depends(get_db),
):
    if await db.get(User, payload.user_id) is None:
        raise HTTPException(status_code=400, detail="user_id 对应的用户不存在")
    if payload.kb_id is not None and await db.get(KnowledgeBase, payload.kb_id) is None:
        raise HTTPException(status_code=400, detail="kb_id 对应的知识库不存在")

    chat_session = ChatSession(
        user_id=payload.user_id,
        kb_id=payload.kb_id,
        title=payload.title,
    )
    db.add(chat_session)
    await db.commit()
    await db.refresh(chat_session)
    return chat_session


@router.get("/chat/sessions", response_model=list[ChatSessionOut])
async def list_chat_sessions(
    user_id: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(ChatSession).order_by(ChatSession.id.desc())
    if user_id is not None:
        stmt = stmt.where(ChatSession.user_id == user_id)
    result = await db.execute(stmt)
    return result.scalars().all()


@router.get("/chat/sessions/{session_id}/messages", response_model=list[ChatMessageOut])
async def list_chat_messages(session_id: int, db: AsyncSession = Depends(get_db)):
    if await db.get(ChatSession, session_id) is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id)
    )
    return result.scalars().all()


# ---------- 流式对话 ----------


@router.post("/chat")
async def chat(req: ChatRequest, db: AsyncSession = Depends(get_db)):
    # 先校验外键，避免流开始后才报错
    if req.session_id is not None and await db.get(ChatSession, req.session_id) is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if req.kb_id is not None and await db.get(KnowledgeBase, req.kb_id) is None:
        raise HTTPException(status_code=404, detail="知识库不存在")

    # 请求级 session 在返回 StreamingResponse 前就关闭，用户消息先落库
    if req.session_id is not None:
        await _append_message(req.session_id, "user", req.message)

    async def generate():
        parts: list[str] = []
        try:
            stream = await client.chat.completions.create(
                model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
                messages=[{"role": "user", "content": req.message}],
                stream=True,
            )
            async for chunk in stream:
                content = chunk.choices[0].delta.content
                if content:
                    parts.append(content)
                    yield f"data: {content}\n\n"
            yield "data: [DONE]\n\n"
        finally:
            # 无论正常结束还是客户端中断，都把已生成的部分存下来
            if req.session_id is not None and parts:
                await _append_message(req.session_id, "assistant", "".join(parts))

    return StreamingResponse(generate(), media_type="text/event-stream")

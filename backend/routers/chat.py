"""对话接口：SSE 流式 + 知识库检索增强 + 会话/消息持久化"""
import json
import logging
import os
import re
from datetime import datetime

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import RAG_HISTORY_TURNS
from db import AsyncSessionLocal, get_db
from errors import BizError
from models import ChatMessage, ChatSession, Document, KnowledgeBase, User
from services.embeddings import EmbeddingError
from services.prompt import build_messages, citations_from_hits
from services.retrieval import retrieve

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])

client = AsyncOpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY", ""),
    base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
)

NO_ANSWER = "根据当前知识库中的内容，无法回答这个问题。"

# ---------- 文档列表意图（function calling） ----------

# 让模型自己判断「用户是不是想看文档列表」，比关键词匹配更能覆盖各种说法。
# 描述里必须写清「问内容」与「问清单」的区别，否则"文档里有哪些手机品牌"
# 这类问内容的问题会被误判成查列表。
LIST_DOCS_TOOL = {
    "type": "function",
    "function": {
        "name": "list_documents",
        "description": (
            "仅当用户想查看知识库里【有哪些文件】本身时调用，即询问文件的清单/名称/数量。"
            "例如：'知识库里有什么文档'、'列一下文件'、'有哪些资料'、'文档列表'、'一共几个文档'。"
            "以下情况【绝对不要】调用：用户问的是文档【里面的内容】或基于内容的问题，"
            "例如'文档里有哪些手机品牌'、'笔记里写了什么'、'总结一下这份文档'、"
            "'根据文档回答…'——这类问题要走检索问答，由 list_documents 之外的流程处理。"
            "普通闲聊、概念解释、写代码等问题也不要调用。"
        ),
        "parameters": {"type": "object", "properties": {}},
    },
}

INTENT_SYSTEM_PROMPT = (
    "你是意图分类器。判断用户是想看【文件清单】，还是想了解文档【里的内容】。\n"
    "- 问清单（有哪些文件、文件叫什么、一共几个）→ 调用 list_documents 工具。\n"
    "- 问内容（文档里有什么信息、某主题有哪些条目、总结/分析文档）→ 不要调用任何工具。\n"
    "注意：'文档里有哪些X' 中 X 是具体事物（如品牌、型号、人名）时，问的是内容，不是清单。"
)

# few-shot 示例：单纯靠描述模型仍会把"文档里有哪些手机品牌"误判成查清单，
# 用正反例对照才能稳定区分"问清单"与"问内容"。
INTENT_EXAMPLES: list[dict] = [
    {"role": "user", "content": "知识库里有什么文档"},
    {"role": "assistant", "content": "", "tool_calls": [
        {"id": "ex1", "type": "function",
         "function": {"name": "list_documents", "arguments": "{}"}}
    ]},
    {"role": "tool", "tool_call_id": "ex1", "content": "ok"},

    {"role": "user", "content": "我文档里都有哪些手机品牌"},
    {"role": "assistant", "content": "这是询问文档内容，不调用工具。"},

    {"role": "user", "content": "笔记里提到了哪些人名"},
    {"role": "assistant", "content": "这是询问文档内容，不调用工具。"},

    {"role": "user", "content": "帮我总结一下这份文档"},
    {"role": "assistant", "content": "这是询问文档内容，不调用工具。"},

    {"role": "user", "content": "列一下文件"},
    {"role": "assistant", "content": "", "tool_calls": [
        {"id": "ex2", "type": "function",
         "function": {"name": "list_documents", "arguments": "{}"}}
    ]},
    {"role": "tool", "tool_call_id": "ex2", "content": "ok"},
]

# 明确的清单问法直接判定，不走模型：既稳定（不受 LLM 随机性影响），也省一次调用。
# 要求「文档/文件/资料」本身是被列举的对象，
# 因此"我文档里都有哪些手机品牌"不会命中——那里被列举的是"手机品牌"。
_DOC_LIST_PATTERN = re.compile(
    r"(有哪些|有什么|列一下|列出|列举|查看|看看|显示|一共|总共|多少)\s*"
    r"(几个|个|份|篇|条)?\s*(文档|文件|资料|材料)"
    r"|(文档|文件|资料)\s*(列表|清单)"
    r"|(列一下|列出|列举)\s*.{0,6}(文档|文件|资料)"
)


def _sse(event: str, payload: dict) -> str:
    """组装带命名事件的 SSE 帧。

    用 event: 行区分结构化事件与普通文本增量（后者只有 data: 行），
    前端据此分流，避免把 JSON 当成回答文本显示。
    """
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _wants_doc_list(message: str) -> bool:
    """判断用户是否想看文档列表。

    先用正则拦掉明确的清单问法（稳定、省一次模型调用），
    拿不准的再交给 function calling 判断。
    识别失败（模型不可用等）一律当作「不是」，让请求退回普通问答流程，
    不因为意图识别挂掉而阻塞正常对话。
    """
    if _DOC_LIST_PATTERN.search(message):
        return True

    try:
        resp = await client.chat.completions.create(
            model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
            messages=[
                {"role": "system", "content": INTENT_SYSTEM_PROMPT},
                *INTENT_EXAMPLES,
                {"role": "user", "content": message},
            ],
            tools=[LIST_DOCS_TOOL],
            tool_choice="auto",
        )
    except Exception:  # noqa: BLE001 - 意图识别失败不应影响正常对话
        logger.exception("文档列表意图识别失败，按普通问答处理")
        return False

    calls = resp.choices[0].message.tool_calls or []
    return any(call.function.name == "list_documents" for call in calls)


async def _load_documents(db: AsyncSession, kb_id: int) -> list[dict]:
    """取某知识库的文档列表，字段与 DocumentOut 对齐。"""
    result = await db.execute(
        select(Document).where(Document.kb_id == kb_id).order_by(Document.id.desc())
    )
    return [
        {
            "id": doc.id,
            "filename": doc.filename,
            "status": doc.status,
            "chunk_count": doc.chunk_count,
            "error_msg": doc.error_msg,
            "created_at": doc.created_at.isoformat() if doc.created_at else None,
        }
        for doc in result.scalars().all()
    ]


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
    attachments: dict | None
    created_at: datetime


# ---------- 持久化辅助 ----------


async def _append_message(
    session_id: int,
    role: str,
    content: str,
    citations: list | None = None,
    attachments: dict | None = None,
) -> None:
    """流式响应期间不能复用请求级 session，这里单独开一个会话写库。"""
    async with AsyncSessionLocal() as session:
        session.add(
            ChatMessage(
                session_id=session_id,
                role=role,
                content=content,
                citations=citations,
                attachments=attachments,
            )
        )
        # 首条用户消息自动作为会话标题
        if role == "user":
            chat_session = await session.get(ChatSession, session_id)
            if chat_session is not None and not chat_session.title:
                chat_session.title = content[:50]
        await session.commit()


async def _load_history(
    db: AsyncSession, session_id: int, turns: int
) -> list[dict]:
    """取最近 N 轮对话作为上下文（不含本轮）。"""
    stmt = (
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id.desc())
        .limit(turns * 2)
    )
    messages = (await db.execute(stmt)).scalars().all()
    return [
        {"role": msg.role, "content": msg.content}
        for msg in reversed(messages)
        if msg.content
    ]


# ---------- 会话管理 ----------


@router.post("/chat/sessions", response_model=ChatSessionOut, status_code=201)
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
        raise BizError("会话不存在", status_code=404)
    result = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.id)
    )
    return result.scalars().all()


# ---------- 流式对话 ----------


@router.post("/chat")
async def chat(req: ChatRequest, db: AsyncSession = Depends(get_db)):
    # 1. 校验会话，并确定使用哪个知识库
    chat_session: ChatSession | None = None
    if req.session_id is not None:
        chat_session = await db.get(ChatSession, req.session_id)
        if chat_session is None:
            raise BizError("会话不存在", status_code=404)

    kb_id = req.kb_id if req.kb_id is not None else (
        chat_session.kb_id if chat_session is not None else None
    )
    if kb_id is not None and await db.get(KnowledgeBase, kb_id) is None:
        raise BizError("知识库不存在", status_code=404)

    # 2. 文档列表意图：命中则直接给列表（或让前端弹知识库选择卡片），不走检索与流式回答
    if await _wants_doc_list(req.message):
        if req.session_id is not None:
            await _append_message(req.session_id, "user", req.message)

        if kb_id is None:
            # 未选知识库：推事件让前端弹卡片，用户选完再带 kb_id 重发原问题
            prompt = "请先选择一个知识库，我再列出其中的文档。"
            if req.session_id is not None:
                await _append_message(req.session_id, "assistant", prompt)

            async def kb_select_stream():
                yield _sse("kb_select", {"message": req.message, "prompt": prompt})
                yield "data: [DONE]\n\n"

            return StreamingResponse(
                kb_select_stream(), media_type="text/event-stream"
            )

        kb = await db.get(KnowledgeBase, kb_id)
        documents = await _load_documents(db, kb_id)
        summary = (
            f"知识库「{kb.name}」暂无文档。"
            if not documents
            else f"知识库「{kb.name}」共有 {len(documents)} 个文档。"
        )
        # 落库快照：切会话/刷新后靠它还原列表，无需重新查询
        attachment = {
            "doc_list": {
                "kb_id": kb_id,
                "kb_name": kb.name,
                "documents": documents,
                "summary": summary,
            }
        }
        if req.session_id is not None:
            await _append_message(
                req.session_id, "assistant", summary, attachments=attachment
            )

        async def doc_list_stream():
            yield _sse("doc_list", attachment["doc_list"])
            yield "data: [DONE]\n\n"

        return StreamingResponse(doc_list_stream(), media_type="text/event-stream")

    # 3. 先取历史（必须在写入本轮用户消息之前）
    history = (
        await _load_history(db, req.session_id, RAG_HISTORY_TURNS)
        if req.session_id is not None
        else []
    )

    # 4. 命中知识库时做向量检索；检索失败直接报错，不静默降级
    hits = []
    if kb_id is not None:
        try:
            hits = await retrieve(db, kb_id, req.message)
        except EmbeddingError as exc:
            logger.exception("知识库 %s 检索失败", kb_id)
            raise BizError(
                "向量检索暂不可用，请稍后重试", status_code=503
            ) from exc

    citations = citations_from_hits(hits)

    # 5. 用户消息先落库（请求级 session 在流开始前会关闭）
    if req.session_id is not None:
        await _append_message(req.session_id, "user", req.message)

    # 6. 没有命中：固定话术，不调用大模型
    if kb_id is not None and not hits:
        if req.session_id is not None:
            await _append_message(
                req.session_id, "assistant", NO_ANSWER, citations=[]
            )

        async def no_hit_stream():
            yield f"data: {NO_ANSWER}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(no_hit_stream(), media_type="text/event-stream")

    # 6. 正常流式回答
    messages = build_messages(req.message, hits, history)

    async def generate():
        parts: list[str] = []
        try:
            # 引用来源必须先于正文推送：前端据此渲染出处，否则流结束后只能靠刷新还原
            if citations:
                yield _sse("citations", {"citations": citations})
            stream = await client.chat.completions.create(
                model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
                messages=messages,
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
                await _append_message(
                    req.session_id,
                    "assistant",
                    "".join(parts),
                    citations=citations or None,
                )

    return StreamingResponse(generate(), media_type="text/event-stream")

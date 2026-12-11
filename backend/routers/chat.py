"""流式对话接口：意图识别 + 知识库检索增强 + SSE 流式回答

与 routers/chat_sessions.py 的分工：
- 本文件：POST /api/chat（意图识别、向量检索、SSE 推送）
- chat_sessions.py：会话与消息的持久化管理
"""
import json
import logging
import os
import re

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from config import RAG_HISTORY_TURNS
from db import AsyncSessionLocal, get_db
from deps import get_current_user
from errors import BizError
from models import ChatMessage, ChatSession, Document, KnowledgeBase, User
from services.access import get_readable_kb, is_admin
from services.audit import set_current_user, track_call
from services.embeddings import EmbeddingError
from services.prompt import build_messages, citations_from_hits
from services.query_expand import has_cjk
from services.retrieval import retrieve

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])

client = AsyncOpenAI(
    api_key=os.getenv("DEEPSEEK_API_KEY", ""),
    base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
)

CHAT_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

NO_ANSWER = "根据当前知识库中的内容，无法回答这个问题。"
# 英文提问要用英文拒绝，否则中文提问配中文、英文提问配中文会很突兀
NO_ANSWER_EN = "Based on the current knowledge base, I can't answer this question."


def _no_answer_for(message: str) -> str:
    """按提问语言选拒绝话术。"""
    return NO_ANSWER if has_cjk(message) else NO_ANSWER_EN

# 未选知识库时的检索/列表范围：跨全部知识库
ALL_KB_NAME = "全部知识库"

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
    "你是意图分类器。判断用户是想看【文件清单】，还是想了解文档【里的内容】。"
    "中英文提问都要判断。\n"
    "- 问清单（有哪些文件、文件叫什么、一共几个 / list files, how many documents）"
    "→ 调用 list_documents 工具。\n"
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

    # 英文提问同样需要正反例：只给中文示例时，英文"问内容"容易被判成查清单
    {"role": "user", "content": "What documents are in the knowledge base?"},
    {"role": "assistant", "content": "", "tool_calls": [
        {"id": "ex3", "type": "function",
         "function": {"name": "list_documents", "arguments": "{}"}}
    ]},
    {"role": "tool", "tool_call_id": "ex3", "content": "ok"},

    {"role": "user", "content": "What phone brands are in the document?"},
    {"role": "assistant", "content": "这是询问文档内容，不调用工具。"},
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

# 英文的清单问法。要求「列举动作 + 文档」或「what/how many + 文档」紧邻，
# 避免把 "What phone brands are in the document?" 这类问内容的问题也拦下来。
_DOC_LIST_PATTERN_EN = re.compile(
    r"\b(?:list|show|display|enumerate)\b[^.?!]{0,20}\b(?:documents?|files?)\b"
    r"|\bhow\s+many\s+(?:documents?|files?)\b"
    r"|\bwhat\s+(?:documents?|files?)\b"
    r"|\b(?:documents?|files?)\s+list\b",
    re.IGNORECASE,
)


def _sse(event: str, payload: dict) -> str:
    """组装带命名事件的 SSE 帧。

    用 event: 行区分结构化事件与普通文本增量（后者只有 data: 行），
    前端据此分流，避免把 JSON 当成回答文本显示。
    """
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _wants_doc_list(message: str, user_id: int | None = None) -> bool:
    """判断用户是否想看文档列表。

    先用正则拦掉明确的清单问法（稳定、省一次模型调用），
    拿不准的再交给 function calling 判断。
    识别失败（模型不可用等）一律当作「不是」，让请求退回普通问答流程，
    不因为意图识别挂掉而阻塞正常对话。
    """
    if _DOC_LIST_PATTERN.search(message) or _DOC_LIST_PATTERN_EN.search(message):
        return True

    try:
        async with track_call(model=CHAT_MODEL, user_id=user_id):
            resp = await client.chat.completions.create(
                model=CHAT_MODEL,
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


async def _load_documents(
    db: AsyncSession, kb_id: int | None, user: User
) -> list[dict]:
    """取文档列表，字段与 DocumentOut 对齐。

    kb_id 为 None 时跨「当前用户可见的知识库」：自己的 + 公开的，
    再带上 kb_name 让前端标出所属库。
    """
    stmt = (
        select(Document, KnowledgeBase.name)
        .join(KnowledgeBase, KnowledgeBase.id == Document.kb_id)
        .order_by(Document.id.desc())
    )
    if kb_id is not None:
        stmt = stmt.where(Document.kb_id == kb_id)
    elif not is_admin(user):
        stmt = stmt.where(
            or_(
                KnowledgeBase.owner_id == user.id,
                KnowledgeBase.is_public.is_(True),
            )
        )

    rows = (await db.execute(stmt)).all()
    return [
        {
            "id": doc.id,
            "kb_id": doc.kb_id,
            "kb_name": kb_name,
            "filename": doc.filename,
            "status": doc.status,
            "chunk_count": doc.chunk_count,
            "error_msg": doc.error_msg,
            "created_at": doc.created_at.isoformat() if doc.created_at else None,
        }
        for doc, kb_name in rows
    ]


# ---------- 请求 / 响应模型 ----------


class ChatRequest(BaseModel):
    message: str = Field(min_length=1)
    # 传了 session_id 才会把本轮问答写入 chat_messages
    session_id: int | None = None
    kb_id: int | None = None
    # 工作台里勾选的「来源文档」：只在这些文档内检索。
    # 不传或空列表表示全部来源（与「未选知识库 = 全库」的语义一致）。
    doc_ids: list[int] | None = None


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


async def _readable_doc_ids(
    db: AsyncSession, doc_ids: list[int], user: User
) -> list[int]:
    """校验来源文档可读性，返回去重后的 id 列表。

    不能只校验「文档存在」：doc_id 也是自增的，拿别人的私有文档 id 来提问，
    等于让检索把它里面的内容读出来，这是实打实的越权。
    有任何一个不可读就整体 404，不做静默丢弃——静默丢会让用户以为
    「我明明勾了这篇」，结果答案却来自别的文档。
    """
    if not doc_ids:
        return []

    stmt = (
        select(Document.id)
        .join(KnowledgeBase, KnowledgeBase.id == Document.kb_id)
        .where(Document.id.in_(doc_ids))
    )
    if not is_admin(user):
        stmt = stmt.where(
            or_(KnowledgeBase.owner_id == user.id, KnowledgeBase.is_public.is_(True))
        )
    found = set((await db.execute(stmt)).scalars().all())

    if any(doc_id not in found for doc_id in doc_ids):
        raise BizError("部分来源文档不存在或无权访问", status_code=404)
    return sorted(found)


# ---------- 流式对话 ----------


@router.post("/chat")
async def chat(
    req: ChatRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # 1. 校验会话归属，并确定使用哪个知识库
    chat_session: ChatSession | None = None
    if req.session_id is not None:
        chat_session = await db.get(ChatSession, req.session_id)
        if chat_session is None or chat_session.user_id != user.id:
            raise BizError("会话不存在", status_code=404)

    kb_id = req.kb_id if req.kb_id is not None else (
        chat_session.kb_id if chat_session is not None else None
    )
    # 能聊天就能读到该库的全部切片，所以必须按可读性校验，不能只看库是否存在
    if kb_id is not None:
        await get_readable_kb(db, kb_id, user)

    # 工作台勾选的来源文档同样要先过一遍可读性校验
    doc_ids = await _readable_doc_ids(db, req.doc_ids or [], user)

    # 审计归属：写进 contextvar 后，下游的 embedding 调用也能读到，无需层层传参
    set_current_user(user.id)

    # 2. 文档列表意图：命中则直接给列表，不走检索与流式回答
    if await _wants_doc_list(req.message, user.id):
        if req.session_id is not None:
            await _append_message(req.session_id, "user", req.message)

        # kb_id 为 None 表示「全部知识库」，此时列出当前用户可见的所有文档
        kb = await db.get(KnowledgeBase, kb_id) if kb_id is not None else None
        kb_name = kb.name if kb is not None else ALL_KB_NAME
        documents = await _load_documents(db, kb_id, user)
        # 摘要跟随提问语言，否则英文提问配一句中文会显得很跳
        if has_cjk(req.message):
            summary = (
                f"{kb_name}暂无文档。"
                if not documents
                else f"{kb_name}共有 {len(documents)} 个文档。"
            )
        else:
            summary = (
                f"{kb_name} has no documents."
                if not documents
                else f"{kb_name} has {len(documents)} document(s)."
            )
        # 落库快照：切会话/刷新后靠它还原列表，无需重新查询
        attachment = {
            "doc_list": {
                "kb_id": kb_id,
                "kb_name": kb_name,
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

    # 4. 检索：kb_id 为 None 时跨「当前用户可见的知识库」；
    #    admin 不限范围，普通用户限制在自己的库 + 公开库，避免搜出别人的私有内容。
    try:
        hits = await retrieve(
            db,
            # 勾了来源文档时，文档集合比知识库更具体，kb_id 就是冗余条件了；
            # 两者同时传会出现「会话绑 A 库、却勾了 B 库的文档」这种自相矛盾，
            # 结果是一条都召不回，所以这里以 doc_ids 为准。
            None if doc_ids else kb_id,
            req.message,
            owner_id=None if is_admin(user) else user.id,
            doc_ids=doc_ids,
        )
    except EmbeddingError as exc:
        logger.exception("检索失败（kb_id=%s）", kb_id)
        raise BizError("向量检索暂不可用，请稍后重试", status_code=503) from exc

    citations = citations_from_hits(hits)

    # 5. 用户消息先落库（请求级 session 在流开始前会关闭）
    if req.session_id is not None:
        await _append_message(req.session_id, "user", req.message)

    # 6. 指定了知识库却没命中：固定话术，不调用大模型。
    # 「全部知识库」模式不拦——那是尽力而为的跨库搜索，没命中就交给模型
    # 正常回答（否则「你好」这类寒暄也会被拒答）。
    if kb_id is not None and not hits:
        no_answer = _no_answer_for(req.message)
        if req.session_id is not None:
            await _append_message(
                req.session_id, "assistant", no_answer, citations=[]
            )

        async def no_hit_stream():
            yield f"data: {no_answer}\n\n"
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
            # 审计覆盖「建流 + 消费完整个流」；客户端中断会记为 failed
            async with track_call(model=CHAT_MODEL, user_id=user.id):
                stream = await client.chat.completions.create(
                    model=CHAT_MODEL,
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

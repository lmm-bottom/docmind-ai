"""全局搜索：一次请求同时匹配知识库（名称/描述）与文档（文件名）

顶栏搜索框需要一个能同时搜知识库和文档的入口，原先只有知识库列表接口，
前端只能按名称/描述做本地过滤，导致「搜文档名搜不出来」。

英文关键词会先改写成中文再匹配：文档名基本都是中文，
用户输 "year-end summary" 时直接 ILIKE 永远打不中「李玫玫年终总结.docx」。
"""
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db
from deps import get_current_user
from errors import Ok
from models import Document, KnowledgeBase, User
from routers.knowledge_bases import KnowledgeBaseOut
from services.access import is_admin
from services.query_expand import needs_translation, translate_query

router = APIRouter(prefix="/api", tags=["search"])

# ILIKE 的通配符转义字符。用户输入里的 % _ 必须转义，
# 否则搜 "100%" 会退化成匹配所有记录。
_LIKE_ESCAPE = "\\"


def _like_pattern(q: str) -> str:
    escaped = q.replace(_LIKE_ESCAPE, _LIKE_ESCAPE * 2)
    escaped = escaped.replace("%", _LIKE_ESCAPE + "%").replace("_", _LIKE_ESCAPE + "_")
    return f"%{escaped}%"


async def _like_patterns(keyword: str) -> list[str]:
    """把关键词展开成多个 ILIKE 模式（含英文改写出的中文词）。

    改写结果是「关键词 空格 关键词」形式，整串拿去 ILIKE 打不中文件名，
    所以拆成单词逐个匹配；宁可多召回几条，也不要英文提问一条都搜不到。
    """
    terms = [keyword]
    if needs_translation(keyword):
        for variant in await translate_query(keyword):
            terms.append(variant)
            terms.extend(part for part in variant.split() if len(part) >= 2)

    seen: set[str] = set()
    patterns: list[str] = []
    for term in terms:
        term = term.strip()
        if term and term not in seen:
            seen.add(term)
            patterns.append(_like_pattern(term))
    return patterns


class DocumentHit(BaseModel):
    """命中的文档，带上所属知识库名称，前端可直接展示和跳转"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kb_id: int
    kb_name: str
    filename: str
    status: str
    chunk_count: int
    created_at: datetime


class SearchOut(BaseModel):
    knowledge_bases: list[KnowledgeBaseOut]
    documents: list[DocumentHit]


@router.get("/search", response_model=Ok[SearchOut])
async def search_all(
    q: str = Query(..., min_length=1, max_length=100, description="关键词"),
    limit: int = Query(20, ge=1, le=100, description="每类结果的上限"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """按关键词搜知识库与文档，两类结果各自独立限流。

    匹配规则：知识库看名称/描述，文档看文件名；都用 ILIKE 做大小写不敏感匹配。
    英文关键词会先用中文改写再匹配（文档名多为中文）。
    搜索范围与列表页一致：自己的库 + 公开库，admin 不限。
    没搜到就返回空数组，不用 404 —— 搜不到是正常结果，不是错误。
    """
    keyword = q.strip()
    if not keyword:
        return Ok(data=SearchOut(knowledge_bases=[], documents=[]))

    patterns = await _like_patterns(keyword)
    # 没这个条件，任何登录用户都能用搜索探出别人私有文档的文件名
    visible = (
        None
        if is_admin(user)
        else or_(
            KnowledgeBase.owner_id == user.id,
            KnowledgeBase.is_public.is_(True),
        )
    )

    kb_stmt = select(KnowledgeBase).where(
        or_(
            *[KnowledgeBase.name.ilike(p, escape=_LIKE_ESCAPE) for p in patterns],
            *[
                KnowledgeBase.description.ilike(p, escape=_LIKE_ESCAPE)
                for p in patterns
            ],
        )
    )
    if visible is not None:
        kb_stmt = kb_stmt.where(visible)
    kbs = (
        (await db.execute(kb_stmt.order_by(KnowledgeBase.id).limit(limit)))
        .scalars()
        .all()
    )

    # 文档需要 join 出知识库名，前端才能显示「这个文档属于哪个库」
    doc_stmt = (
        select(Document, KnowledgeBase.name)
        .join(KnowledgeBase, KnowledgeBase.id == Document.kb_id)
        .where(
            or_(*[Document.filename.ilike(p, escape=_LIKE_ESCAPE) for p in patterns])
        )
    )
    if visible is not None:
        doc_stmt = doc_stmt.where(visible)
    rows = (
        await db.execute(doc_stmt.order_by(Document.id.desc()).limit(limit))
    ).all()

    documents = [
        DocumentHit(
            id=doc.id,
            kb_id=doc.kb_id,
            kb_name=kb_name,
            filename=doc.filename,
            status=doc.status,
            chunk_count=doc.chunk_count,
            created_at=doc.created_at,
        )
        for doc, kb_name in rows
    ]

    return Ok(data=SearchOut(knowledge_bases=list(kbs), documents=documents))

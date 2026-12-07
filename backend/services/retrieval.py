"""向量检索：把用户问题变成向量，在指定知识库内做余弦相似度 top-k 召回。"""
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from config import RAG_MIN_SCORE, RAG_TOP_K
from models import DocChunk, Document
from services.embeddings import embed_query


@dataclass
class ChunkHit:
    chunk_id: int
    doc_id: int
    filename: str
    chunk_index: int
    content: str
    score: float


async def retrieve(
    db: AsyncSession,
    kb_id: int,
    query: str,
    top_k: int = RAG_TOP_K,
    min_score: float = RAG_MIN_SCORE,
) -> list[ChunkHit]:
    """返回知识库内与 query 最相关的 top_k 个分块。

    score 为余弦相似度（0~1 常见，1 最相似）；低于 min_score 的丢弃。
    """
    query_vec = await embed_query(query)

    # pgvector 的 <=> 是余弦距离，相似度 = 1 - 距离
    distance = DocChunk.embedding.cosine_distance(query_vec)

    stmt = (
        select(
            DocChunk.id,
            DocChunk.doc_id,
            DocChunk.chunk_index,
            DocChunk.content,
            Document.filename,
            distance.label("distance"),
        )
        .join(Document, Document.id == DocChunk.doc_id)
        .where(
            DocChunk.kb_id == kb_id,
            DocChunk.embedding.is_not(None),
            Document.status == "completed",
            distance <= 1 - min_score,
        )
        .order_by(distance)
        .limit(top_k)
    )

    rows = (await db.execute(stmt)).all()
    return [
        ChunkHit(
            chunk_id=chunk_id,
            doc_id=doc_id,
            filename=filename,
            chunk_index=chunk_index,
            content=content,
            score=1 - float(dist),
        )
        for chunk_id, doc_id, chunk_index, content, filename, dist in rows
    ]

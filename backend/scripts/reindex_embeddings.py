"""为 embedding 为空的历史切片补向量。

用法（在 backend 目录或任意目录均可）：
    python scripts/reindex_embeddings.py
"""
import asyncio
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv

load_dotenv(BACKEND_DIR / ".env")

from sqlalchemy import select, update

from db import AsyncSessionLocal, engine
from models import DocChunk, Document
from services.embeddings import embed_texts

BATCH_SIZE = 50


async def _fetch_pending() -> list[tuple[int, str]]:
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(DocChunk.id, DocChunk.content)
            .join(Document, Document.id == DocChunk.doc_id)
            .where(
                DocChunk.embedding.is_(None),
                Document.status == "completed",
            )
            .order_by(DocChunk.id)
        )
        return list(result.all())
# 将生成好的向量（Embedding）保存到数据库中，更新对应文档切片（DocChunk）的 embedding 字段

async def _save_vectors(items: list[tuple[int, list[float]]]) -> None:
    async with AsyncSessionLocal() as session:
        for chunk_id, vector in items:
            await session.execute(
                update(DocChunk)
                .where(DocChunk.id == chunk_id)
                .values(embedding=vector)
            )
        await session.commit()


async def main() -> None:
    pending = await _fetch_pending()
    print(f"待补向量的切片: {len(pending)}")
    if not pending:
        await engine.dispose()
        return

    done = 0
    for start in range(0, len(pending), BATCH_SIZE):
        batch = pending[start : start + BATCH_SIZE]
        vectors = await embed_texts([content for _, content in batch])
        await _save_vectors(list(zip([cid for cid, _ in batch], vectors)))
        done += len(batch)
        print(f"已完成 {done}/{len(pending)}")

    await engine.dispose()
    print("补向量完成")


if __name__ == "__main__":
    asyncio.run(main())

"""文档入库编排：后台解析 + 向量化 + 切片落库 + 状态流转。

不依赖 FastAPI HTTP 类型；由路由的 BackgroundTasks 调用。
后台任务使用独立数据库会话（请求级会话在响应返回后已关闭）。

状态每流转一次都会通过 services.events 广播给 SSE 订阅者，
前端据此实时更新，无需轮询。
"""
import logging
from typing import Any

from sqlalchemy import delete
from sqlalchemy.dialects.postgresql import insert

from db import AsyncSessionLocal
from models import DocChunk, Document
from services.embeddings import EmbeddingError, embed_texts
from services.events import publish
from services.parser import DocumentParseError, parse_document

logger = logging.getLogger(__name__)


def _doc_event(doc: Document, event: str) -> dict[str, Any]:
    """组装推给前端的事件体，字段与 DocumentOut 对齐。"""
    return {
        "event": event,
        "doc_id": doc.id,
        "kb_id": doc.kb_id,
        "filename": doc.filename,
        "status": doc.status,
        "chunk_count": doc.chunk_count,
        "error_msg": doc.error_msg,
        "created_at": doc.created_at.isoformat() if doc.created_at else None,
    }


async def ingest_document(doc_id: int, filename: str, content: bytes) -> None:
    """解析文档、向量化并将切片入库，更新文档状态。

    状态流转：processing -> completed / failed
    失败时把原因写入 documents.error_msg，不抛出（后台任务异常无调用方捕获）。
    """
    try:
        chunks = parse_document(filename, content)
    except DocumentParseError as exc:
        await _mark_failed(doc_id, str(exc))
        return
    except Exception as exc:  # noqa: BLE001 - 兜底，避免后台任务静默失败
        logger.exception("解析文档 %s 时发生未预期错误", doc_id)
        await _mark_failed(doc_id, f"解析失败: {exc}")
        return

    # 向量化在网络请求中进行，放在数据库事务之外，避免长时间占用连接
    try:
        vectors = await embed_texts([chunk.content for chunk in chunks])
    except EmbeddingError as exc:
        logger.exception("文档 %s 向量化失败", doc_id)
        await _mark_failed(doc_id, f"向量化失败: {exc}")
        return
    except Exception as exc:  # noqa: BLE001
        logger.exception("文档 %s 向量化时发生未预期错误", doc_id)
        await _mark_failed(doc_id, f"向量化失败: {exc}")
        return

    async with AsyncSessionLocal() as session:
        try:
            doc = await session.get(Document, doc_id)
            if doc is None:
                # 文档在解析期间已被删除：直接收手，不写任何切片
                return

            # 幂等：重新解析同一文档时先清掉旧切片
            await session.execute(
                delete(DocChunk).where(DocChunk.doc_id == doc_id)
            )

            if chunks:
                await session.execute(
                    insert(DocChunk),
                    [
                        {
                            "doc_id": doc_id,
                            "kb_id": doc.kb_id,
                            "chunk_index": idx,
                            "content": chunk.content,
                            # 切片起点页号：前端点引用时直接跳这页，不再靠文本反查
                            "page_no": chunk.page_no,
                            "embedding": vector,
                        }
                        for idx, (chunk, vector) in enumerate(zip(chunks, vectors))
                    ],
                )

            doc.status = "completed"
            doc.chunk_count = len(chunks)
            doc.error_msg = None
            await session.commit()
            logger.info("文档 %s 解析完成，切片数 %d", doc_id, len(chunks))

            # 提交后再广播，保证前端读到的一定是已落库的状态
            publish(doc.kb_id, _doc_event(doc, "document.updated"))
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            logger.exception("文档 %s 切片入库失败", doc_id)
            await _mark_failed(doc_id, f"入库失败: {exc}")


async def _mark_failed(doc_id: int, reason: str) -> None:
    """把文档标记为失败并记录原因，然后广播事件。"""
    async with AsyncSessionLocal() as session:
        doc = await session.get(Document, doc_id)
        if doc is None:
            # 文档已被删除，无需再更新和广播
            return
        doc.status = "failed"
        doc.error_msg = reason[:2000]
        await session.commit()
        publish(doc.kb_id, _doc_event(doc, "document.updated"))

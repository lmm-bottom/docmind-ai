"""文档接口：上传解析 + 查询 + 删除 + 状态事件流"""
import asyncio
import json
import logging
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, UploadFile, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.ext.asyncio import AsyncSession

from db import AsyncSessionLocal, get_db
from errors import BizError, Ok, success_body
from models import Document, KnowledgeBase
from services.events import publish, subscribe
from services.ingest import ingest_document
from services.parser import MAX_FILE_SIZE

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["documents"])

# 心跳间隔：定期发注释行，防止代理/网关因空闲而断开连接
HEARTBEAT_SECONDS = 15


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kb_id: int
    filename: str
    status: str
    error_msg: str | None
    chunk_count: int
    created_at: datetime


class DocumentDetail(DocumentOut):
    """文档详情：附带分块数量已含在 DocumentOut 中，后续可扩展分块预览"""


@router.post(
    "/knowledge-bases/{kb_id}/documents",
    response_model=Ok[DocumentOut],
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    kb_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """上传文档：先创建 processing 记录并立即返回，解析由后台任务异步完成。

    校验只做 KB 存在性与文件大小；格式校验在 services.parser 中，失败会写回
    documents.error_msg 并把状态置为 failed。
    """
    if await db.get(KnowledgeBase, kb_id) is None:
        raise BizError("知识库不存在", status_code=404)

    # 多读 1 个字节：既能准确判断是否超限，又避免把超大文件整个读进内存
    content = await file.read(MAX_FILE_SIZE + 1)
    await file.close()

    if len(content) > MAX_FILE_SIZE:
        raise BizError("文件不能超过 10MB", status_code=413)

    doc = Document(
        kb_id=kb_id,
        filename=file.filename or "untitled",
        status="processing",
        chunk_count=0,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    # 后台解析：用独立 session，避免请求级 session 关闭后失效
    background_tasks.add_task(ingest_document, doc.id, doc.filename, content)
    # 广播新增事件，其他标签页据此插入该行
    publish(
        kb_id,
        {
            "event": "document.created",
            "doc_id": doc.id,
            "kb_id": kb_id,
            "filename": doc.filename,
            "status": doc.status,
            "chunk_count": doc.chunk_count,
            "error_msg": doc.error_msg,
            "created_at": doc.created_at.isoformat() if doc.created_at else None,
        },
    )
    return Ok(data=doc)


@router.get("/documents/{doc_id}", response_model=Ok[DocumentDetail])
async def get_document(doc_id: int, db: AsyncSession = Depends(get_db)):
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise BizError("文档不存在", status_code=404)
    return Ok(data=doc)


class DocumentDeleteIn(BaseModel):
    """删除文档的请求体：只带一个 id，不用路径参数"""

    id: int


@router.post("/documents/delete")
async def delete_document(payload: DocumentDeleteIn, db: AsyncSession = Depends(get_db)):
    doc = await db.get(Document, payload.id)
    if doc is None:
        raise BizError("文档不存在", status_code=404)
    kb_id = doc.kb_id
    await db.delete(doc)
    await db.commit()
    # 广播删除事件，其他标签页据此同步移除该行
    publish(kb_id, {"event": "document.deleted", "doc_id": payload.id, "kb_id": kb_id})
    return success_body("删除成功")


@router.get("/knowledge-bases/{kb_id}/events")
async def document_events(kb_id: int, request: Request):
    """知识库文档状态事件流（SSE）。

    前端用 EventSource 订阅，替代轮询：解析状态一变就推送
    `document.updated` 事件。连接保持打开，靠心跳注释行防止被代理掐断。

    注意：EventSource 只能发 GET 且不能自定义请求头，所以这里不走 get_db 依赖，
    单独校验知识库存在性。
    """
    async with AsyncSessionLocal() as session:
        if await session.get(KnowledgeBase, kb_id) is None:
            raise BizError("知识库不存在", status_code=404)

    async def event_stream():
        async with subscribe(kb_id) as queue:
            # 先发一条注释行，让前端确认连接已建立
            yield ": connected\n\n"
            while True:
                # 客户端已断开：退出循环，subscribe 的 finally 会清理订阅
                if await request.is_disconnected():
                    logger.info("知识库 %s 的事件流客户端已断开", kb_id)
                    break
                try:
                    event = await asyncio.wait_for(
                        queue.get(), timeout=HEARTBEAT_SECONDS
                    )
                except asyncio.TimeoutError:
                    # 空闲时发心跳，避免连接被代理判定为超时
                    yield ": heartbeat\n\n"
                    continue
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # 关闭 Nginx 等反向代理的缓冲，否则事件会被攒着一起发
            "X-Accel-Buffering": "no",
        },
    )

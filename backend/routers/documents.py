"""文档接口：上传解析 + 查询 + 删除"""
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db
from models import Document, KnowledgeBase
from services.ingest import ingest_document

router = APIRouter(prefix="/api", tags=["documents"])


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
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    kb_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    """上传文档：先创建 processing 记录并立即返回，解析由后台任务异步完成。

    校验只做 KB 存在性；格式/大小校验在 services.parser 中，失败会写回
    documents.error_msg 并把状态置为 failed。
    """
    if await db.get(KnowledgeBase, kb_id) is None:
        raise HTTPException(status_code=404, detail="知识库不存在")

    content = await file.read()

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
    return doc


@router.get("/knowledge-bases/{kb_id}/documents", response_model=list[DocumentOut])
async def list_documents(kb_id: int, db: AsyncSession = Depends(get_db)):
    kb = await db.get(KnowledgeBase, kb_id)
    if kb is None:
        raise HTTPException(status_code=404, detail="知识库不存在")

    result = await db.execute(
        select(Document)
        .where(Document.kb_id == kb_id)
        .order_by(Document.id.desc())
    )
    return result.scalars().all()


@router.get("/documents/{doc_id}", response_model=DocumentDetail)
async def get_document(doc_id: int, db: AsyncSession = Depends(get_db)):
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    return doc


@router.delete("/documents/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(doc_id: int, db: AsyncSession = Depends(get_db)):
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="文档不存在")
    await db.delete(doc)
    await db.commit()

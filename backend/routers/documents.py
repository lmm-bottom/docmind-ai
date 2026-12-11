"""文档接口：上传解析 + 查询 + 删除 + 状态事件流"""
import asyncio
import json
import logging
from datetime import datetime

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from db import AsyncSessionLocal, get_db
from deps import extract_token, get_current_user, resolve_user
from errors import BizError, Ok, success_body
from models import DocChunk, Document, KnowledgeBase, User
from services.access import (
    get_readable_document,
    get_readable_kb,
    get_writable_document,
    get_writable_kb,
    is_admin,
)
from services.events import publish, subscribe
from services.ingest import ingest_document
from services.parser import MAX_FILE_SIZE
from services.storage import (
    absolute_path,
    media_type,
    remove_original,
    save_original,
)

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
    # 是否留着原始文件：前端据此决定用 pdf.js / docx-preview 还原版式，
    # 还是退回把分块拼成纯文本（旧版本上传的文档没有原始文件）
    source_available: bool = False
    created_at: datetime


class DocumentDetail(DocumentOut):
    """文档详情：附带分块数量已含在 DocumentOut 中，后续可扩展分块预览"""


class DocumentListItem(DocumentOut):
    """列表项：带上知识库名，跨库列表时前端要标出「这份文档属于哪个库」"""

    kb_name: str


class ChunkOut(BaseModel):
    """一个检索分块。预览面板按它分页，citation 的 chunk_index 可直接定位到段"""

    chunk_index: int
    # 切片起点页号（1-based）。只有 PDF 有，其它格式为 None
    page_no: int | None = None
    content: str


class DocumentContentOut(DocumentListItem):
    """文档正文：由分块按序拼回。

    原始文件能拿到时，前端用 /raw 走原版渲染（PDF / DOCX）；
    这份分块文本主要给两种情况兜底：旧版本上传、没有落盘文件的文档，
    以及引用定位（拿片段文本在 PDF 里找对应页）。
    """

    chunks: list[ChunkOut]
    char_count: int


@router.post(
    "/knowledge-bases/{kb_id}/documents",
    response_model=Ok[DocumentOut],
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    kb_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """上传文档：先创建 processing 记录并立即返回，解析由后台任务异步完成。

    校验只做 KB 归属/可写性与文件大小；格式校验在 services.parser 中，
    失败会写回 documents.error_msg 并把状态置为 failed。
    """
    await get_writable_kb(db, kb_id, user)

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

    # 落盘原始文件：预览要还原版式就得留着它。
    # 必须在拿到自增 id 之后写，文件名用 id 命名，避免中文名/空格/../ 带来的路径问题。
    doc.storage_path = save_original(doc.id, doc.filename, content)
    if doc.storage_path is not None:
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
async def get_document(
    doc_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return Ok(data=await get_readable_document(db, doc_id, user))


@router.get("/documents", response_model=Ok[list[DocumentListItem]])
async def list_documents(
    kb_id: int | None = Query(default=None, description="只列该知识库，不传则跨全部可见知识库"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """文档列表（带所属知识库名）。

    与 GET /knowledge-bases/{id} 的区别：那个接口只能一次看一个库，
    工作台的左侧文件树需要一次拿到所有可见文档，否则 N 个库要发 N 次请求。
    可见范围与全库检索一致：自己的库 + 公开库，admin 不限。
    """
    stmt = (
        select(Document, KnowledgeBase.name)
        .join(KnowledgeBase, KnowledgeBase.id == Document.kb_id)
        .order_by(Document.id.desc())
    )
    if kb_id is not None:
        # 指定了库就按库校验可读性，避免拿别人的私有库 id 来枚举文档
        await get_readable_kb(db, kb_id, user)
        stmt = stmt.where(Document.kb_id == kb_id)
    elif not is_admin(user):
        stmt = stmt.where(
            or_(
                KnowledgeBase.owner_id == user.id,
                KnowledgeBase.is_public.is_(True),
            )
        )

    rows = (await db.execute(stmt)).all()
    return Ok(
        data=[
            DocumentListItem(
                **DocumentOut.model_validate(doc).model_dump(),
                kb_name=kb_name,
            )
            for doc, kb_name in rows
        ]
    )


@router.get("/documents/{doc_id}/content", response_model=Ok[DocumentContentOut])
async def get_document_content(
    doc_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """文档正文（按分块还原）。

    原始文件能拿到时前端不走这里，而是用 /raw 做原版渲染；
    这份数据用于两种情况：旧版本上传、没有落盘文件的文档。
    每个分块附带 page_no，前端文本模式按 chunk_index 翻段，
    PDF 模式按 page_no 直接跳页（见 citation 里的同名字段）。
    """
    doc = await get_readable_document(db, doc_id, user)
    kb = await db.get(KnowledgeBase, doc.kb_id)

    rows = (
        await db.execute(
            select(DocChunk.chunk_index, DocChunk.page_no, DocChunk.content)
            .where(DocChunk.doc_id == doc_id)
            .order_by(DocChunk.chunk_index)
        )
    ).all()
    chunks = [
        ChunkOut(chunk_index=index, page_no=page_no, content=content)
        for index, page_no, content in rows
    ]

    return Ok(
        data=DocumentContentOut(
            **DocumentOut.model_validate(doc).model_dump(),
            kb_name=kb.name if kb is not None else "",
            chunks=chunks,
            char_count=sum(len(item.content) for item in chunks),
        )
    )


@router.get("/documents/{doc_id}/raw")
async def get_document_raw(
    doc_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """原始文件流，供前端用 pdf.js / docx-preview 渲染原版版式。

    为什么返回文件而不是返回 base64：PDF 动辄几 MB，塞进 JSON 会多出 33%
    体积还要整体解码；走二进制流浏览器能直接缓存、按需读取。
    前端用带 Authorization 的 fetch 取 blob，token 不会出现在 URL 里。
    """
    doc = await get_readable_document(db, doc_id, user)

    path = absolute_path(doc.storage_path)
    if path is None or not path.exists():
        # 旧版本上传的文档没有落盘文件，或者磁盘上的副本被清掉了
        raise BizError("该文档没有可用的原始文件", status_code=404)

    return FileResponse(
        path,
        media_type=media_type(doc.filename),
        filename=doc.filename,
        # inline：浏览器内联打开/交给前端渲染，而不是触发下载
        content_disposition_type="inline",
    )


class DocumentDeleteIn(BaseModel):
    """删除文档的请求体：只带一个 id，不用路径参数"""

    id: int


@router.post("/documents/delete")
async def delete_document(
    payload: DocumentDeleteIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    doc = await get_writable_document(db, payload.id, user)
    kb_id = doc.kb_id
    storage_path = doc.storage_path
    await db.delete(doc)
    await db.commit()
    # 先提交再删文件：反过来的话，提交失败会留下「库里有记录、盘上没文件」的坏状态
    remove_original(storage_path)
    # 广播删除事件，其他标签页据此同步移除该行
    publish(kb_id, {"event": "document.deleted", "doc_id": payload.id, "kb_id": kb_id})
    return success_body("删除成功")


@router.get("/knowledge-bases/{kb_id}/events")
async def document_events(
    kb_id: int,
    request: Request,
    token: str | None = Query(default=None, include_in_schema=False),
):
    """知识库文档状态事件流（SSE）。

    前端用 EventSource 订阅，替代轮询：解析状态一变就推送
    `document.updated` 事件。连接保持打开，靠心跳注释行防止被代理掐断。

    两处不得已的写法：
    - 鉴权不能走 ``Depends(get_current_user)``：那个依赖会持有请求级 session
      直到响应结束，而 SSE 是长连接，等于一条连接长期占着一个数据库连接。
      所以这里自己开短 session，校验完立刻关闭。
    - EventSource 不能自定义请求头，token 只能拼在 ``?token=`` 上。
    """
    async with AsyncSessionLocal() as session:
        user = await resolve_user(session, extract_token(request, token))
        await get_readable_kb(session, kb_id, user)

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

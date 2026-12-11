"""知识库 CRUD 接口"""
from datetime import datetime

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db
from deps import get_current_user
from errors import Ok, success_body
from models import Document, KnowledgeBase, User
from routers.documents import DocumentOut
from services.access import (
    get_readable_kb,
    get_writable_kb,
    is_admin,
)
from services.storage import remove_original

router = APIRouter(prefix="/api/knowledge-bases", tags=["knowledge-bases"])


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    is_public: bool = False


class KnowledgeBaseUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    is_public: bool | None = None


class KnowledgeBaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    owner_id: int
    name: str
    description: str | None
    is_public: bool
    created_at: datetime


class KnowledgeBaseDetailOut(KnowledgeBaseOut):

    documents: list[DocumentOut] = Field(default_factory=list)


@router.post(
    "",
    response_model=Ok[KnowledgeBaseOut],
    status_code=status.HTTP_201_CREATED,
)
async def create_knowledge_base(
    payload: KnowledgeBaseCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    # 归属只认 token 里的用户，不接受客户端自报 owner_id
    kb = KnowledgeBase(
        owner_id=user.id,
        name=payload.name,
        description=payload.description,
        is_public=payload.is_public,
    )
    db.add(kb)
    await db.commit()
    await db.refresh(kb)
    return Ok(data=kb)


@router.get("", response_model=Ok[list[KnowledgeBaseOut]])
async def list_knowledge_bases(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """列出当前用户可见的知识库：自己的 + 别人设为公开的。"""
    stmt = select(KnowledgeBase).order_by(KnowledgeBase.id)
    if not is_admin(user):
        stmt = stmt.where(
            or_(
                KnowledgeBase.owner_id == user.id,
                KnowledgeBase.is_public.is_(True),
            )
        )
    result = await db.execute(stmt)
    return Ok(data=result.scalars().all())


@router.get("/getDocs", response_model=Ok[KnowledgeBaseDetailOut])
async def get_knowledge_base_docs(
    id: int = Query(..., description="知识库 ID"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """知识库详情 + 文档列表：GET /api/knowledge-bases/getDocs?id=5。

    不用路径参数 {kb_id}，是因为它和 PATCH/DELETE 的 {kb_id} 撞在同一个
    命名空间里，读起来分不清是"取详情"还是"改库"，动作名显式写出来更清楚。
    """
    kb = await get_readable_kb(db, id, user)
    result = await db.execute(
        select(Document)
        .where(Document.kb_id == id)
        .order_by(Document.id.desc())
    )
    return Ok(
        data=KnowledgeBaseDetailOut(
            id=kb.id,
            owner_id=kb.owner_id,
            name=kb.name,
            description=kb.description,
            is_public=kb.is_public,
            created_at=kb.created_at,
            documents=result.scalars().all(),
        )
    )


@router.patch("/{kb_id}", response_model=Ok[KnowledgeBaseOut])
async def update_knowledge_base(
    kb_id: int,
    payload: KnowledgeBaseUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    kb = await get_writable_kb(db, kb_id, user)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(kb, field, value)
    await db.commit()
    await db.refresh(kb)
    return Ok(data=kb)


@router.delete("/{kb_id}")
async def delete_knowledge_base(
    kb_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    kb = await get_writable_kb(db, kb_id, user)
    # 先记下原始文件名：删库后 documents 会被级联删除，就查不到了
    storage_paths = (
        (
            await db.execute(
                select(Document.storage_path).where(
                    Document.kb_id == kb_id,
                    Document.storage_path.is_not(None),
                )
            )
        )
        .scalars()
        .all()
    )
    await db.delete(kb)
    await db.commit()
    # 提交成功后再清磁盘，避免提交失败却把文件删了
    for storage_path in storage_paths:
        remove_original(storage_path)
    return success_body("删除成功")

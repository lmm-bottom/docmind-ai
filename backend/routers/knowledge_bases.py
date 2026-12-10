"""知识库 CRUD 接口"""
from datetime import datetime

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db
from errors import BizError, Ok, success_body
from models import Document, KnowledgeBase, User
from routers.documents import DocumentOut

router = APIRouter(prefix="/api/knowledge-bases", tags=["knowledge-bases"])


class KnowledgeBaseCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    # 鉴权接入前先默认归属 demo 用户（由 init_db.py 创建）
    owner_id: int = 1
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


async def _get_or_404(db: AsyncSession, kb_id: int) -> KnowledgeBase:
    kb = await db.get(KnowledgeBase, kb_id)
    if kb is None:
        raise BizError("知识库不存在", status_code=404)
    return kb


@router.post(
    "",
    response_model=Ok[KnowledgeBaseOut],
    status_code=status.HTTP_201_CREATED,
)
async def create_knowledge_base(
    payload: KnowledgeBaseCreate,
    db: AsyncSession = Depends(get_db),
):
    owner = await db.get(User, payload.owner_id)
    if owner is None:
        raise BizError("owner_id 对应的用户不存在", status_code=400)

    kb = KnowledgeBase(
        owner_id=payload.owner_id,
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
    owner_id: int | None = None,
    db: AsyncSession = Depends(get_db),
):
    stmt = select(KnowledgeBase).order_by(KnowledgeBase.id)
    if owner_id is not None:
        stmt = stmt.where(KnowledgeBase.owner_id == owner_id)
    result = await db.execute(stmt)
    return Ok(data=result.scalars().all())


@router.get("/{kb_id}", response_model=Ok[KnowledgeBaseDetailOut])
async def get_knowledge_base(kb_id: int, db: AsyncSession = Depends(get_db)):
    kb = await _get_or_404(db, kb_id)
    result = await db.execute(
        select(Document)
        .where(Document.kb_id == kb_id)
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
    db: AsyncSession = Depends(get_db),
):
    kb = await _get_or_404(db, kb_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(kb, field, value)
    await db.commit()
    await db.refresh(kb)
    return Ok(data=kb)


@router.delete("/{kb_id}")
async def delete_knowledge_base(kb_id: int, db: AsyncSession = Depends(get_db)):
    kb = await _get_or_404(db, kb_id)
    await db.delete(kb)
    await db.commit()
    return success_body("删除成功")

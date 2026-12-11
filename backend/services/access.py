"""知识库 / 文档的归属校验。

规则（三档）：
- 自己的知识库：可读可写；
- 别人的公开库（is_public=True）：只读；
- admin 角色：全部可写（方便演示与运维）。

约定：**无权读取一律回 404 而不是 403**，避免用状态码探测「这个 id 是否存在」。
只有「能看见但不能改」才回 403。
"""
from sqlalchemy.ext.asyncio import AsyncSession

from errors import BizError
from models import Document, KnowledgeBase, User

ADMIN_ROLE = "admin"


def is_admin(user: User) -> bool:
    return user.role == ADMIN_ROLE


def can_read(kb: KnowledgeBase, user: User) -> bool:
    return is_admin(user) or kb.owner_id == user.id or kb.is_public


def can_write(kb: KnowledgeBase, user: User) -> bool:
    return is_admin(user) or kb.owner_id == user.id


async def get_readable_kb(
    db: AsyncSession, kb_id: int, user: User
) -> KnowledgeBase:
    kb = await db.get(KnowledgeBase, kb_id)
    if kb is None or not can_read(kb, user):
        raise BizError("知识库不存在", status_code=404)
    return kb


async def get_writable_kb(
    db: AsyncSession, kb_id: int, user: User
) -> KnowledgeBase:
    kb = await db.get(KnowledgeBase, kb_id)
    if kb is None:
        raise BizError("知识库不存在", status_code=404)
    if not can_write(kb, user):
        raise BizError("无权操作该知识库", status_code=403)
    return kb


async def get_readable_document(
    db: AsyncSession, doc_id: int, user: User
) -> Document:
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise BizError("文档不存在", status_code=404)
    kb = await db.get(KnowledgeBase, doc.kb_id)
    if kb is None or not can_read(kb, user):
        raise BizError("文档不存在", status_code=404)
    return doc


async def get_writable_document(
    db: AsyncSession, doc_id: int, user: User
) -> Document:
    doc = await db.get(Document, doc_id)
    if doc is None:
        raise BizError("文档不存在", status_code=404)
    kb = await db.get(KnowledgeBase, doc.kb_id)
    if kb is None:
        raise BizError("文档不存在", status_code=404)
    if not can_write(kb, user):
        raise BizError("无权操作该文档", status_code=403)
    return doc

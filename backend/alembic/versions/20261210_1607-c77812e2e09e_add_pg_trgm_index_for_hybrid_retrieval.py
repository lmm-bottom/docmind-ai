"""add pg_trgm index for hybrid retrieval

给 doc_chunks.content 建三元组 GIN 索引，供混合检索的关键词召回使用。

Revision ID: c77812e2e09e
Revises: 116f21586167
Create Date: 2026-12-10 16:07:40.414038

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c77812e2e09e'
down_revision: Union[str, Sequence[str], None] = '116f21586167'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # pg_trgm 是 contrib 扩展，pgvector/pgvector:pg16 镜像自带，无需换镜像
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    # gin_trgm_ops 让 <% (word_similarity) / % / ILIKE 都能走索引
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_doc_chunks_content_trgm "
        "ON doc_chunks USING gin (content gin_trgm_ops)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    # 只删索引，不删扩展：库级别的扩展可能被其他表或功能共用
    op.execute("DROP INDEX IF EXISTS ix_doc_chunks_content_trgm")

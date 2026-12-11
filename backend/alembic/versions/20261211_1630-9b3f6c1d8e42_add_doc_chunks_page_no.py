"""add doc_chunks.page_no for citation locating

引用定位要靠页码，不能再拿片段文本去全文里搜：切片是按字数切的，
和 PDF 的真实分页没有映射关系，搜出来的页码会偏。

page_no 记录切片起点所在的页（1-based）。可空：
- txt / md / docx 没有「页」的概念；
- 旧数据在迁移前入库，没有这个信息，前端会退回按段序号定位。

Revision ID: 9b3f6c1d8e42
Revises: d4f1a9c37b02
Create Date: 2026-12-11 16:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9b3f6c1d8e42'
down_revision: Union[str, Sequence[str], None] = 'd4f1a9c37b02'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "doc_chunks",
        sa.Column("page_no", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("doc_chunks", "page_no")

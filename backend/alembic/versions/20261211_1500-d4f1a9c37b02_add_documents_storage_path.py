"""add documents.storage_path for original file preview

原始文件落盘后，预览可以直接渲染 PDF / DOCX 的原版版式。
之前只解析不落盘，预览只能把 doc_chunks 拼回纯文本。

列可空：旧数据没有原始文件，预览会退回文本模式，不需要回填。

Revision ID: d4f1a9c37b02
Revises: c77812e2e09e
Create Date: 2026-12-11 15:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd4f1a9c37b02'
down_revision: Union[str, Sequence[str], None] = 'c77812e2e09e'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "documents",
        sa.Column("storage_path", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    # 只删列，不动磁盘上的文件：降级是回滚代码，不该顺带销毁用户数据
    op.drop_column("documents", "storage_path")

"""数据库连接：SQLAlchemy 2.0 async 引擎与会话工厂"""
import os

from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://docmind:docmind_secret@127.0.0.1:5432/docmind",
)

engine = create_async_engine(
    DATABASE_URL,
    echo=False,       # 调试时可设 True 看 SQL
    pool_pre_ping=True,
)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


async def get_db():
    """FastAPI 依赖注入用：每个请求一个会话"""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()


async def init_db():
    """建表。

    注意：表结构现由 Alembic 管理（backend/alembic），本函数只作兜底。
    - 已有库：请用 `alembic upgrade head` 应用迁移
    - 全新库：`alembic upgrade head` 同样能建出全部表
    - create_all 不会给已存在的表补列，改结构必须写迁移脚本
    """
    # 先确保 vector 扩展存在，再建表
    async with engine.begin() as conn:
        await conn.exec_driver_sql(
            "CREATE EXTENSION IF NOT EXISTS vector"
        )
    # 导入模型，让 Base.metadata 知道所有表
    from models import Base  # noqa: F401
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

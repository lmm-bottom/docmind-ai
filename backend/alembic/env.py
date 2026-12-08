"""Alembic 迁移入口。

本项目用 SQLAlchemy 2.0 async + asyncpg（没有装同步驱动），所以这里走
async 引擎方案：create_async_engine + connection.run_sync()。

数据库地址不写在 alembic.ini 里（避免把密码提交进版本库），
而是从 .env 的 DATABASE_URL 读，与 db.py 保持同一来源。
"""
import asyncio
import os
import sys
from logging.config import fileConfig
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context

# 让 alembic 无论从哪个工作目录调用都能 import 到 models / config
BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

load_dotenv(BACKEND_DIR / ".env")

# 必须在 load_dotenv 之后导入：config.py 依赖环境变量
from models import Base  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# autogenerate 靠它比对模型与库结构的差异
target_metadata = Base.metadata

# alembic.ini 里故意留空，这里用 .env 的值覆盖
DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://docmind:docmind_secret@127.0.0.1:5432/docmind",
)
config.set_main_option("sqlalchemy.url", DATABASE_URL)


def run_migrations_offline() -> None:
    """离线模式：不连库，只把 SQL 打到标准输出（用于审阅迁移内容）。"""
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        # 改列类型/长度时也让 autogenerate 检出，否则会漏掉
        compare_type=True,
        compare_server_default=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = create_async_engine(
        DATABASE_URL,
        poolclass=pool.NullPool,  # 迁移是一次性任务，不需要连接池
    )

    async with connectable.connect() as connection:
        # Alembic 的迁移上下文是同步的，借 run_sync 桥接
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()

import os

from dotenv import load_dotenv

# 必须在导入 db / routers 之前加载，db.py 在 import 时读取 DATABASE_URL
load_dotenv()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from db import engine
from errors import register_exception_handlers
from routers import (
    audit,
    auth,
    chat,
    chat_sessions,
    documents,
    knowledge_bases,
    search,
)

app = FastAPI(title="DocMind AI", version="0.2.0")

# 统一错误响应体：{"error_code", "error_message"}，状态码保持语义化
register_exception_handlers(app)

# 解决前后端端口不同导致的跨域报错
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(chat.router)
app.include_router(chat_sessions.router)
app.include_router(audit.router)
app.include_router(knowledge_bases.router)
app.include_router(documents.router)
app.include_router(search.router)


@app.get("/api/health", tags=["health"])
async def health():
    """探活：顺便确认数据库连接可用"""
    async with engine.connect() as conn:
        version = (await conn.execute(text("select version()"))).scalar()
    return {
        "status": "ok",
        "app_port": os.getenv("APP_PORT", "8000"),
        "database": version,
    }

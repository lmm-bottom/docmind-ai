"""初始化数据库：启用 vector 扩展、创建所有表，并写入 demo 用户

用法：python init_db.py
"""
import asyncio

from dotenv import load_dotenv

# 必须在导入 db 之前加载，db.py 在 import 时读取 DATABASE_URL
load_dotenv()

from sqlalchemy import select

from db import AsyncSessionLocal, init_db
from models import User

# 鉴权接入前，接口默认归属这个用户
DEMO_EMAIL = "demo@docmind.ai"


async def seed_demo_user() -> None:
    async with AsyncSessionLocal() as session:
        existing = await session.scalar(
            select(User).where(User.email == DEMO_EMAIL)
        )
        if existing is not None:
            print(f"demo 用户已存在，id={existing.id}")
            return
        user = User(
            email=DEMO_EMAIL,
            # 尚无登录功能，占位值；接入鉴权后改为真实 hash
            password_hash="!no-login",
            role="admin",
            daily_quota=1000,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        print(f"已创建 demo 用户，id={user.id}")


async def main():
    print("正在连接数据库并建表...")
    await init_db()
    await seed_demo_user()
    print("完成：vector 扩展已启用，7 张表已创建，demo 用户就绪。")


if __name__ == "__main__":
    asyncio.run(main())

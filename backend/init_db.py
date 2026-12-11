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
from services.security import hash_password

DEMO_EMAIL = "demo@docmind.ai"
# 演示账号默认密码。接入鉴权后 demo 用户必须有真实 bcrypt hash 才能登录，
# 之前的 "!no-login" 占位值登录不了，这个脚本会把它补成真实密码。
DEMO_PASSWORD = "demo123456"


async def seed_demo_user() -> None:
    async with AsyncSessionLocal() as session:
        existing = await session.scalar(
            select(User).where(User.email == DEMO_EMAIL)
        )
        if existing is not None:
            # 幂等：只在还是占位值（非 bcrypt 串）时补密码，
            # 已经改过密码的账号不要动，否则每次跑脚本都会把密码重置回默认值。
            if not existing.password_hash.startswith("$2"):
                existing.password_hash = hash_password(DEMO_PASSWORD)
                await session.commit()
                print(
                    f"demo 用户已存在（id={existing.id}），"
                    f"已补设登录密码：{DEMO_EMAIL} / {DEMO_PASSWORD}"
                )
            else:
                print(f"demo 用户已存在，id={existing.id}（密码已设置，未改动）")
            return

        user = User(
            email=DEMO_EMAIL,
            password_hash=hash_password(DEMO_PASSWORD),
            role="admin",
            daily_quota=1000,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        print(f"已创建 demo 用户，id={user.id}，账号 {DEMO_EMAIL} / {DEMO_PASSWORD}")


async def main():
    print("正在连接数据库并建表...")
    await init_db()
    await seed_demo_user()
    print("完成：vector 扩展已启用，7 张表已创建，demo 用户就绪。")


if __name__ == "__main__":
    asyncio.run(main())

"""开发启动脚本：从 .env 读取 APP_PORT 并启动服务（带热重载）

用法：
    python run.py

等价于以前的：
    uvicorn main:app --reload --env-file .env --port 8007
"""
import os

from dotenv import load_dotenv
import uvicorn

if __name__ == "__main__":
    load_dotenv()
    port = int(os.getenv("APP_PORT", "8000"))
    print(f"Starting DocMind AI backend on http://127.0.0.1:{port} ...")
    uvicorn.run(
        "main:app",
        host="127.0.0.1",
        port=port,
        reload=True,
    )

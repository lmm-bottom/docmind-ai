from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from pydantic import BaseModel

app = FastAPI()

# 解决前后端端口不同导致的跨域报错
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# 如果用通义千问，把 base_url 改成 "https://dashscope.aliyuncs.com/compatible-mode/v1"，model 改成 "qwen-plus"
client = AsyncOpenAI(
    api_key="sk-5e352457e6ec47be9d0eb6b76bf003af",
    base_url="https://api.deepseek.com/v1",
)

class ChatRequest(BaseModel):
    message: str

@app.post("/api/chat")
async def chat(req: ChatRequest):
    async def generate():
        stream = await client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": req.message}],
            stream=True,
        )
        async for chunk in stream:
            content = chunk.choices[0].delta.content
            if content:
                yield f"data: {content}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")

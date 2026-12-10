"""文本向量化服务。

默认走 DashScope（阿里云百炼）的 OpenAI 兼容接口：
    POST {DASHSCOPE_BASE_URL}/embeddings
    model=text-embedding-v4, dimensions=1024

对外只暴露两个函数，后续换 provider（fastembed / 其它）只需改本文件，
调用方不需要感知。
"""
import asyncio
import logging
import os

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)

from config import (
    EMBEDDING_BATCH_SIZE,
    EMBEDDING_DIM,
    EMBEDDING_MODEL,
    EMBEDDING_PROVIDER,
)
from services.audit import track_call

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
MAX_RETRIES = 3

_client: AsyncOpenAI | None = None


class EmbeddingError(Exception):
    """向量化失败，携带面向用户/日志的错误信息。"""


def _get_client() -> AsyncOpenAI:
    """惰性创建客户端，避免 import 时读取不到环境变量。"""
    global _client
    if _client is None:
        api_key = os.getenv("DASHSCOPE_API_KEY", "")
        if not api_key:
            raise EmbeddingError("未配置 DASHSCOPE_API_KEY")
        _client = AsyncOpenAI(
            api_key=api_key,
            base_url=os.getenv("DASHSCOPE_BASE_URL", DEFAULT_BASE_URL),
        )
    return _client


def _ensure_provider() -> None:
    if EMBEDDING_PROVIDER != "dashscope":
        raise EmbeddingError(
            f"暂不支持 EMBEDDING_PROVIDER={EMBEDDING_PROVIDER!r}，当前仅支持 dashscope"
        )


async def _embed_batch(batch: list[str]) -> list[list[float]]:
    """调用一次 embedding 接口（带有限重试）。"""
    _ensure_provider()
    last_exc: Exception | None = None

    for attempt in range(MAX_RETRIES):
        try:
            # 每次重试都是一次真实调用，各自记一条审计日志
            async with track_call(model=EMBEDDING_MODEL):
                resp = await _get_client().embeddings.create(
                    model=EMBEDDING_MODEL,
                    input=batch,
                    dimensions=EMBEDDING_DIM,
                )
            # 兼容接口不保证顺序，按 index 排回去
            items = sorted(resp.data, key=lambda item: item.index)
            vectors = [list(item.embedding) for item in items]
            if len(vectors) != len(batch):
                raise EmbeddingError(
                    f"向量数量不匹配：期望 {len(batch)}，实际 {len(vectors)}"
                )
            for vec in vectors:
                if len(vec) != EMBEDDING_DIM:
                    raise EmbeddingError(
                        f"向量维度不匹配：期望 {EMBEDDING_DIM}，实际 {len(vec)}"
                    )
            return vectors
        except (RateLimitError, APIConnectionError, APITimeoutError) as exc:
            last_exc = exc
        except APIStatusError as exc:
            last_exc = exc
            # 4xx 属于参数/鉴权/额度问题，重试没有意义
            if exc.status_code < 500:
                raise EmbeddingError(f"向量化调用失败: {exc}") from exc
        except EmbeddingError:
            raise
        except Exception as exc:  # noqa: BLE001 - 兜底，避免后台任务静默失败
            last_exc = exc

        if attempt < MAX_RETRIES - 1:
            delay = 1.5 ** attempt
            logger.warning(
                "embedding 第 %d 次失败，%.1fs 后重试: %s", attempt + 1, delay, last_exc
            )
            await asyncio.sleep(delay)

    raise EmbeddingError(f"向量化调用失败: {last_exc}") from last_exc


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """批量向量化，按 EMBEDDING_BATCH_SIZE 自动分批。"""
    if not texts:
        return []

    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        batch = texts[start : start + EMBEDDING_BATCH_SIZE]
        vectors.extend(await _embed_batch(batch))
    return vectors


async def embed_query(text: str) -> list[float]:
    """向量化单条查询文本。"""
    if not text.strip():
        raise EmbeddingError("查询文本为空")
    vectors = await embed_texts([text])
    return vectors[0]

"""环境配置集中读取。

注意：必须在 load_dotenv() 之后导入，否则读到的是默认值。
"""
import os
from pathlib import Path

# 原始文件存储目录：预览要还原版式就必须留着原文件（PDF/DOCX 由前端渲染）。
# 默认放在 backend/storage，用绝对路径是为了不依赖启动时的工作目录。
STORAGE_DIR = Path(
    os.getenv("STORAGE_DIR") or (Path(__file__).resolve().parent / "storage")
)

# 向量化
EMBEDDING_PROVIDER = os.getenv("EMBEDDING_PROVIDER", "dashscope")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-v4")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "1024"))
EMBEDDING_BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", "10"))

# 检索
RAG_TOP_K = int(os.getenv("RAG_TOP_K", "5"))
RAG_MIN_SCORE = float(os.getenv("RAG_MIN_SCORE", "0.35"))
RAG_MAX_CONTEXT_CHARS = int(os.getenv("RAG_MAX_CONTEXT_CHARS", "6000"))
RAG_HISTORY_TURNS = int(os.getenv("RAG_HISTORY_TURNS", "5"))

# 混合检索：向量 + pg_trgm 关键词双路召回，再用 RRF 融合
# 关掉就退回纯向量单路，方便对比效果
RAG_HYBRID_ENABLED = os.getenv("RAG_HYBRID_ENABLED", "true").lower() in (
    "1",
    "true",
    "yes",
    "on",
)
# 每路召回的候选数，融合后再截到 RAG_TOP_K
RAG_RECALL_K = int(os.getenv("RAG_RECALL_K", "20"))
# 关键词路门槛，对应 pg_trgm 的 word_similarity（0~1）
# 实测中文下 similarity() 只有 0.01~0.07，必须用 word_similarity()
# 0.2 是在剥离疑问词后、按现有文档语料定的：相关查询 0.25~1.0，无关查询 <0.1
RAG_KEYWORD_MIN_SIM = float(os.getenv("RAG_KEYWORD_MIN_SIM", "0.2"))

# 鉴权（JWT）
# 生产环境必须用环境变量覆盖这个默认值，否则任何人都能自己签 token。
JWT_SECRET = os.getenv("JWT_SECRET", "docmind-dev-secret-change-me")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
# 默认 7 天：知识库工具不像网银，过期太短会一直要求重登
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "10080"))

# 跨语言检索：英文提问先译成中文再检索。
# 跨语言余弦分比同语言低约 0.3（实测 0.29 vs 0.69），不译会被 RAG_MIN_SCORE 挡掉；
# 关键词路更是零重叠。只对不含中文的提问触发，中文提问没有额外开销。
RAG_QUERY_TRANSLATE_ENABLED = os.getenv(
    "RAG_QUERY_TRANSLATE_ENABLED", "true"
).lower() in ("1", "true", "yes", "on")
# 翻译用的模型，默认跟对话模型一致（短文本，成本可忽略）
RAG_TRANSLATE_MODEL = os.getenv("RAG_TRANSLATE_MODEL", os.getenv("DEEPSEEK_MODEL", "deepseek-chat"))
# 一次改写最多产出几条中文检索式：多几条能覆盖不同说法，太多会稀释排序
RAG_TRANSLATE_MAX_QUERIES = int(os.getenv("RAG_TRANSLATE_MAX_QUERIES", "2"))

"""环境配置集中读取。

注意：必须在 load_dotenv() 之后导入，否则读到的是默认值。
"""
import os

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

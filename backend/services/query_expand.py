"""跨语言查询扩展：把非中文提问改写成中文检索式，再参与检索。

为什么需要这一层（2026-12-10 实测，语料为中文文档）：
- text-embedding-v4 是多语言模型，跨语言确实"能"召回，但余弦分系统性偏低：
  英文问句对中文 chunk 的 top1 只有 0.29~0.31，而 RAG_MIN_SCORE=0.35，
  直接被门槛过滤掉，表现就是「英文提问一条都搜不到」。
- 关键词路更彻底：pg_trgm 按三元组匹配，英文和中文零重叠，永远召不回。
- 换成中文去检索就恢复正常，但**译法很关键**：
  字面译句（「她今年从事了什么工作？」）只有 0.27~0.29，
  关键词式（「今年 主要工作内容」）能到 0.34~0.50，后者还能顺带命中文件名。

策略：只对「完全不含中文」的提问触发改写，中文提问零额外开销。
改写最多产出 2 条中文检索式，与原句一起检索（原句能捞到中文文档里夹带的
英文词，如品牌名、型号），各路结果用 RRF 融合；改写失败就退回原句，
绝不影响主流程。
"""
import logging
import os
import re
from collections import OrderedDict

from openai import AsyncOpenAI

from config import (
    RAG_QUERY_TRANSLATE_ENABLED,
    RAG_TRANSLATE_MAX_QUERIES,
    RAG_TRANSLATE_MODEL,
)
from services.audit import track_call

logger = logging.getLogger(__name__)

# 中日韩统一表意文字 + 日文假名 + 韩文：只要出现一个就认为提问已是中文语境
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
# 至少两个连续字母才算「英文提问」，避免把 "123"、单个型号当成待翻译文本
_LATIN_WORD = re.compile(r"[A-Za-z]{2,}")
# 像型号/缩写的单个 token（全大写、带数字、含连字符），如 OPPO、XR-2000、A6+
# 这类词翻译没意义（模型多半原样返回），还会白花一次调用，直接跳过
_CODE_LIKE = re.compile(r"^[A-Z0-9][A-Z0-9\-_.+]*$")
# 模型偶尔会给输出加编号或项目符号，解析前先剥掉
_BULLET = re.compile(r"^\s*(?:[-*•]|\d+[.、)]|[（(]\d+[)）])\s*")

TRANSLATE_PROMPT = (
    "你是中文检索式改写器。把用户的问题改写成用于检索中文文档的短查询：\n"
    "1. 用中文，保留关键名词、动作和专有名词（品牌名、型号原样保留，如 OPPO、XR-2000）；\n"
    "2. 去掉疑问词、客套话、语气词，不要写成完整句子，用空格分隔关键词；\n"
    "3. 每行一条，最多 2 行：第 1 行是最直接的写法，第 2 行换一种说法或补上同义关键词；\n"
    "4. 只输出查询本身，不要编号、不要解释、不要引号。\n"
    "示例：\n"
    "Q: What did she work on this year?\n"
    "今年 主要工作内容\n"
    "年度工作总结\n"
    "Q: Which phone brands are mentioned?\n"
    "手机品牌\n"
    "手机品牌 有哪些"
)

# 同一条问题重复问很常见（尤其前端重试），缓存能省掉绝大部分改写调用
_CACHE_MAX = 256
_cache: OrderedDict[str, list[str]] = OrderedDict()

_client: AsyncOpenAI | None = None


def has_cjk(text: str) -> bool:
    """文本里是否含中文（广义 CJK）字符。"""
    return bool(_CJK.search(text))


def needs_translation(query: str) -> bool:
    """只有「不含中文且含英文单词」的提问才需要改写。

    中英混排（如「OPPO 有哪些手机」）不改写：中文部分已经能撑起检索，
    再改一次反而可能丢掉原句里的型号。
    单个型号/缩写（OPPO、XR-2000）也不改写：翻译没有意义，只会白花一次调用，
    这类词本来就靠关键词路精确命中。
    """
    if not RAG_QUERY_TRANSLATE_ENABLED:
        return False
    if has_cjk(query):
        return False
    stripped = query.strip()
    if " " not in stripped and _CODE_LIKE.match(stripped):
        return False
    return bool(_LATIN_WORD.search(query))


def _get_client() -> AsyncOpenAI:
    """惰性创建客户端，避免 import 时读不到环境变量。"""
    global _client
    if _client is None:
        _client = AsyncOpenAI(
            api_key=os.getenv("DEEPSEEK_API_KEY", ""),
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1"),
        )
    return _client


async def _rewrite(query: str) -> list[str]:
    """调一次模型做「中文检索式改写」，失败返回空列表（调用方退回原句）。"""
    try:
        async with track_call(model=RAG_TRANSLATE_MODEL):
            resp = await _get_client().chat.completions.create(
                model=RAG_TRANSLATE_MODEL,
                messages=[
                    {"role": "system", "content": TRANSLATE_PROMPT},
                    {"role": "user", "content": query},
                ],
                temperature=0,
                max_tokens=256,
            )
        text = (resp.choices[0].message.content or "").strip()
    except Exception:  # noqa: BLE001 - 改写只是增强项，失败不能影响问答
        logger.warning("查询改写失败，本次只用原句检索", exc_info=True)
        return []

    variants: list[str] = []
    for line in text.splitlines():
        # 模型偶尔会带编号/项目符号，剥掉
        cleaned = _BULLET.sub("", line).strip().strip('"\'“”‘’「」').strip()
        # 必须是含中文的短查询，否则说明没按格式输出，宁可不加这一路
        if not cleaned or not has_cjk(cleaned):
            continue
        if cleaned in variants:
            continue
        variants.append(cleaned)
        if len(variants) >= RAG_TRANSLATE_MAX_QUERIES:
            break

    if not variants:
        logger.warning("查询改写结果不含中文，已忽略：%r", text[:80])
    return variants


async def translate_query(query: str) -> list[str]:
    """英文提问 → 中文检索式列表；不需要改写或改写失败时返回空列表。"""
    if not needs_translation(query):
        return []

    key = query.strip().lower()
    cached = _cache.get(key)
    if cached is not None:
        _cache.move_to_end(key)
        return cached

    variants = await _rewrite(query)
    if variants:
        _cache[key] = variants
        # 简单的 FIFO 淘汰：改写结果只是加速用的，不要求严格的 LRU
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
    return variants


async def expand_queries(query: str) -> list[str]:
    """返回参与检索的查询串列表，中文改写在前（分数落在同语言区间）。"""
    variants = await translate_query(query)
    ordered = [v for v in variants if v != query.strip()]
    return [*ordered, query] if ordered else [query]

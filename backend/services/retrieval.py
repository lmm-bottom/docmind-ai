"""混合检索：向量召回 + pg_trgm 关键词召回，用 RRF 融合两路排名。

为什么要两路：纯向量召回的弱点是精确字符串——型号、单号、人名、缩写。
embedding 会把 XR-2000 和 XR-200 拉得很近，但用户要的是精确命中；
反过来纯关键词又搞不定同义改述。两路互补。

为什么用 RRF 而不是分数加权：余弦相似度和 trigram 相似度量纲完全不同，
归一化加权很脆弱；RRF 只看排名，不用调参，且天然让"两路都命中"的片段靠前。
"""
import logging
import re
from dataclasses import dataclass

from sqlalchemy import or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from config import (
    RAG_HYBRID_ENABLED,
    RAG_KEYWORD_MIN_SIM,
    RAG_MIN_SCORE,
    RAG_RECALL_K,
    RAG_TOP_K,
)
from models import DocChunk, Document, KnowledgeBase
from services.embeddings import embed_texts
from services.query_expand import expand_queries, has_cjk

logger = logging.getLogger(__name__)

# RRF 的平滑常数，原论文经验值 60，一般不用改
RRF_K = 60

# 关键词路要先剥掉疑问词和标点。
# 原因：word_similarity 的分子分母都跟 query 长度相关，query 越长被稀释越狠。
# 实测「分仓单号」= 1.0，但「分仓单号是多少」只有 0.5、「这个单子的分仓单号是多少」0.15。
# 剥掉这些不承载语义的词后能回到 1.0 / 0.33，无关查询仍稳定在 0.08 以下。
_QUERY_NOISE = re.compile(
    r"请问|帮我|查一下|看一下|一下|有哪些|有多少|是多少|是什么|有什么"
    r"|怎么样|怎么|如何|什么|哪些|多少|哪个|是否|可以|能不能"
    r"|吗|呢|的|了|啊|呀"
    r"|[？?！!，,。.、：:；;\s]"
)

# 英文提问同理，但按「词」剥：疑问词、助动词、冠词、介词都不承载检索语义。
# 不剥的话 word_similarity 会被 "what ... are there" 稀释（英文按词算，稀释得比中文更狠）。
_EN_NOISE = re.compile(
    r"\b(?:what|which|who|whom|whose|when|where|why|how|is|are|am|was|were|be|been|being"
    r"|do|does|did|the|a|an|of|in|on|at|to|for|from|with|about|into|and|or|but|not|any|some"
    r"|there|here|this|that|these|those|it|its|i|you|me|my|we|our|they|them|their|he|she|his|her"
    r"|can|could|should|would|will|shall|may|might|must|please|tell|list|show|give|explain"
    r"|many|much|mention|mentioned|according|document|documents|file|files|say|says|does)\b",
    re.IGNORECASE,
)
_EN_PUNCT = re.compile(r"[^0-9A-Za-z\u4e00-\u9fff]+")


def _normalize_for_keyword(query: str) -> str:
    """剥掉疑问词/标点，只留承载语义的部分给关键词路。

    中文按字剥（中文没有空格），英文按词剥后再把标点压成单空格。
    英文必须按词处理：直接套中文那套正则会把 "whatphonebrands" 粘成一串，
    三元组和原文对不上，等于白跑一趟。
    """
    if has_cjk(query):
        return _QUERY_NOISE.sub("", query)
    stripped = _EN_NOISE.sub(" ", query)
    return " ".join(_EN_PUNCT.sub(" ", stripped).split())


@dataclass
class ChunkHit:
    chunk_id: int
    doc_id: int
    kb_id: int
    # 所属知识库名：全库检索时引用来源要标出这段来自哪个库
    kb_name: str
    filename: str
    chunk_index: int
    # 切片起点页号（1-based）；只有 PDF 有，其它格式为 None。
    # 引用跳转直接用它，不用再拿片段文本去全文里搜页码。
    page_no: int | None
    content: str
    # 展示用相似度（0~1）：向量路是余弦相似度，关键词路是 word_similarity
    score: float
    # RRF 融合分，量级约 1/60，只用于排序，不要当"相似度"展示
    rrf_score: float = 0.0


async def retrieve(
    db: AsyncSession,
    kb_id: int | None,
    query: str,
    top_k: int = RAG_TOP_K,
    min_score: float = RAG_MIN_SCORE,
    owner_id: int | None = None,
    doc_ids: list[int] | None = None,
) -> list[ChunkHit]:
    """返回与 query 最相关的 top_k 个分块。

    kb_id 为 None 表示跨知识库检索（"全部知识库"模式）；
    owner_id 不为 None 时，跨库检索只会命中该用户自己的库与公开库——
    不加这个限制，任何登录用户都能把别人的私有文档检索出来。
    指定 kb_id 时由调用方先做归属校验，这里不再重复过滤。

    doc_ids 不为空时只在这些文档内检索（工作台左侧勾选的来源）。
    传空列表等价于不限制——「一篇都没勾」在 UI 上的语义就是全部来源。

    score 为展示用相似度（0~1，越大越相关）；低于门槛的丢弃。
    排序依据是 RRF 融合分，见 rrf_score。

    英文提问会先改写成中文检索式，与原句一起检索（见 services/query_expand.py）。
    """
    doc_ids = doc_ids or None
    # 查询变体：中文提问就是 [原句]，英文提问是 [中文检索式…, 原句]。
    # 中文检索式放前面：它的余弦分落在同语言区间，用它当展示分才有可比性。
    queries = await expand_queries(query)

    # 向量化失败会抛 EmbeddingError，由调用方决定怎么处理（当前是报 503）。
    # 多个变体合并成一次批量调用，只多花一条文本的钱。
    vectors = await embed_texts(queries)

    # 多语言变体的向量结果先合成一路：同一片段保留更高的余弦分，
    # 避免"排名靠前却显示更低相似度"，也让 RRF 不把同一片段重复计分。
    vector_hits = _merge_vector_lists(
        [
            await _vector_recall(
                db, kb_id, vec, RAG_RECALL_K, min_score, owner_id, doc_ids
            )
            for vec in vectors
        ],
        RAG_RECALL_K,
    )

    if not RAG_HYBRID_ENABLED:
        return _fuse([vector_hits], top_k)

    # 关键词路每个变体各跑一次：中文译文匹配中文语料，
    # 英文原句匹配文档里夹带的英文词（品牌名、型号、缩写）。
    # 同一个 AsyncSession 不能并发执行，就顺序跑——几千 chunk 都是毫秒级。
    keyword_lists = [
        await _keyword_recall(db, kb_id, q, RAG_RECALL_K, owner_id, doc_ids)
        for q in queries
    ]
    return _fuse([vector_hits, *keyword_lists], top_k)


def _merge_vector_lists(
    ranked_lists: list[list[ChunkHit]], limit: int
) -> list[ChunkHit]:
    """合并多个查询变体的向量召回结果：按 chunk_id 去重，取更高的余弦分。"""
    best: dict[int, ChunkHit] = {}
    for ranked in ranked_lists:
        for hit in ranked:
            current = best.get(hit.chunk_id)
            if current is None or hit.score > current.score:
                best[hit.chunk_id] = hit
    merged = sorted(best.values(), key=lambda h: h.score, reverse=True)
    return merged[:limit]


async def _vector_recall(
    db: AsyncSession,
    kb_id: int | None,
    query_vec: list[float],
    limit: int,
    min_score: float,
    owner_id: int | None = None,
    doc_ids: list[int] | None = None,
) -> list[ChunkHit]:
    """向量路：pgvector 余弦距离 top-N。

    kb_id 为 None 时不限库；owner_id 不为 None 时只在自己的库与公开库里找；
    doc_ids 不为空时再收窄到指定文档。
    """
    # pgvector 的 <=> 是余弦距离，相似度 = 1 - 距离
    distance = DocChunk.embedding.cosine_distance(query_vec)

    stmt = (
        select(
            DocChunk.id,
            DocChunk.doc_id,
            DocChunk.kb_id,
            KnowledgeBase.name,
            DocChunk.chunk_index,
            DocChunk.page_no,
            DocChunk.content,
            Document.filename,
            distance.label("distance"),
        )
        .join(Document, Document.id == DocChunk.doc_id)
        .join(KnowledgeBase, KnowledgeBase.id == DocChunk.kb_id)
        .where(
            DocChunk.embedding.is_not(None),
            Document.status == "completed",
            distance <= 1 - min_score,
        )
        .order_by(distance)
        .limit(limit)
    )
    if kb_id is not None:
        stmt = stmt.where(DocChunk.kb_id == kb_id)
    elif owner_id is not None:
        stmt = stmt.where(
            or_(
                KnowledgeBase.owner_id == owner_id,
                KnowledgeBase.is_public.is_(True),
            )
        )
    # 勾选了来源文档就只在这些文档里召回。这里用 in_ 而不是 JOIN：
    # doc_id 上已有索引，in 列表通常只有几个 id，走索引比再连一张表便宜。
    if doc_ids:
        stmt = stmt.where(DocChunk.doc_id.in_(doc_ids))

    rows = (await db.execute(stmt)).all()
    return [
        ChunkHit(
            chunk_id=chunk_id,
            doc_id=doc_id,
            kb_id=chunk_kb_id,
            kb_name=kb_name,
            filename=filename,
            chunk_index=chunk_index,
            page_no=page_no,
            content=content,
            score=1 - float(dist),
        )
        for (
            chunk_id,
            doc_id,
            chunk_kb_id,
            kb_name,
            chunk_index,
            page_no,
            content,
            filename,
            dist,
        ) in rows
    ]


# 用 word_similarity 而不是 similarity：similarity 把 query 和整个 chunk 的
# trigram 一起做归一化，短 query 对长 chunk 只有 0.01~0.07（实测），几乎召不回；
# word_similarity 算的是"query 与 chunk 中某段连续文本的最高相似度"，正是要的语义。
#
# 同时匹配文件名：文档标题往往不在正文里（"年终总结"只是文件名），
# 只比正文会漏掉"问主题/问文档名"的查询。实测「年终总结」对文件名 0.60、对正文 0.00。
#
# `:kb_id IS NULL OR c.kb_id = :kb_id` 让同一条 SQL 同时支持单库与全库，
# 避免维护两份几乎相同的语句。
# 必须 CAST：kb_id 传 NULL 时 asyncpg 推断不出参数类型，会报
# "could not determine data type of parameter"，向量路却不会（它走 ORM 有类型）。
_KEYWORD_SQL = text(
    """
    SELECT c.id, c.doc_id, c.kb_id, kb.name AS kb_name, c.chunk_index, c.page_no,
           c.content,
           d.filename,
           GREATEST(
               word_similarity(:q, c.content),
               word_similarity(:q, d.filename)
           ) AS sim
    FROM doc_chunks c
    JOIN documents d ON d.id = c.doc_id
    JOIN knowledge_bases kb ON kb.id = c.kb_id
    WHERE (
        CAST(:kb_id AS INTEGER) IS NULL
        OR c.kb_id = CAST(:kb_id AS INTEGER)
      )
      AND d.status = 'completed'
      AND (:q <% c.content OR :q <% d.filename)
      AND (
        CAST(:owner_id AS INTEGER) IS NULL
        OR CAST(:kb_id AS INTEGER) IS NOT NULL
        OR kb.owner_id = CAST(:owner_id AS INTEGER)
        OR kb.is_public
      )
      AND (
        CAST(:doc_ids AS TEXT) IS NULL
        OR c.doc_id = ANY(
            string_to_array(CAST(:doc_ids AS TEXT), ',')::int[]
        )
      )
    ORDER BY sim DESC
    LIMIT :limit
    """
)


async def _keyword_recall(
    db: AsyncSession,
    kb_id: int | None,
    query: str,
    limit: int,
    owner_id: int | None = None,
    doc_ids: list[int] | None = None,
) -> list[ChunkHit]:
    """关键词路：pg_trgm 三元组相似度 top-N（正文 + 文件名），走 GIN 索引。

    kb_id 为 None 时不限库；owner_id 不为 None 时只在自己的库与公开库里找；
    doc_ids 不为空时再收窄到指定文档。
    """
    # 剥掉疑问词后太短（<2 字）就没有 trigram 可匹配了，直接跳过这一路
    keyword_query = _normalize_for_keyword(query).strip()
    if len(keyword_query) < 2:
        return []

    # 用逗号串而不是数组参数：asyncpg 对 text() 里的 list 参数推断不出 int[] 类型，
    # 会报 "could not determine data type"；拼成 "1,2,3" 再转 int[] 最稳，
    # 而且这里拼进去的全是 int（Pydantic 已校验），没有注入风险。
    doc_ids_param = ",".join(str(i) for i in doc_ids) if doc_ids else None

    try:
        # `<%` 依赖 pg_trgm.word_similarity_threshold 这个 GUC，默认 0.6 偏严。
        # set_config(..., true) 只作用于当前事务，不会污染连接池里的其他请求。
        # 包在 savepoint 里：扩展没装（忘了跑迁移）时只回滚这一小段，
        # 外层事务仍可用，不会让整条问答链路因为一条可选召回路径挂掉。
        async with db.begin_nested():
            await db.execute(
                text(
                    "SELECT set_config("
                    "'pg_trgm.word_similarity_threshold', :v, true)"
                ),
                {"v": f"{RAG_KEYWORD_MIN_SIM}"},
            )
            rows = (
                await db.execute(
                    _KEYWORD_SQL,
                    {
                        "q": keyword_query,
                        "kb_id": kb_id,
                        "owner_id": owner_id,
                        "doc_ids": doc_ids_param,
                        "limit": limit,
                    },
                )
            ).all()
    except Exception:
        logger.warning("关键词召回失败，本次仅使用向量结果", exc_info=True)
        return []

    return [
        ChunkHit(
            chunk_id=chunk_id,
            doc_id=doc_id,
            kb_id=chunk_kb_id,
            kb_name=kb_name,
            filename=filename,
            chunk_index=chunk_index,
            page_no=page_no,
            content=content,
            score=float(sim),
        )
        for (
            chunk_id,
            doc_id,
            chunk_kb_id,
            kb_name,
            chunk_index,
            page_no,
            content,
            filename,
            sim,
        ) in rows
    ]


def _fuse(ranked_lists: list[list[ChunkHit]], top_k: int) -> list[ChunkHit]:
    """RRF 融合多路召回结果。

    score = Σ 1 / (RRF_K + rank)，rank 从 1 开始。两路都命中的片段自然更高。
    """
    scores: dict[int, float] = {}
    by_id: dict[int, ChunkHit] = {}

    for ranked in ranked_lists:
        for rank, hit in enumerate(ranked, 1):
            scores[hit.chunk_id] = scores.get(hit.chunk_id, 0.0) + 1.0 / (
                RRF_K + rank
            )
            # 同一片段被两路命中时保留先到的那一路的展示分。
            # 调用方固定把向量路放前面：余弦相似度是同一量纲，引用来源里
            # 各个片段的"相似度"才可比，不会出现排名靠后却显示更高分。
            by_id.setdefault(hit.chunk_id, hit)

    ordered = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:top_k]
    fused: list[ChunkHit] = []
    for chunk_id, rrf in ordered:
        hit = by_id[chunk_id]
        hit.rrf_score = round(rrf, 6)
        fused.append(hit)
    return fused

"""RAG Prompt 组装：系统提示词、参考资料上下文、引用信息。"""
from config import RAG_MAX_CONTEXT_CHARS
from services.retrieval import ChunkHit

RAG_SYSTEM_PROMPT = """你是 DocMind 知识库问答助手。
请严格遵守以下规则：
1. 只依据「参考资料」中的内容回答，不要编造资料之外的事实。
2. 如果参考资料不足以回答，明确回复“根据当前知识库中的内容，无法回答这个问题。”
3. 引用资料时，在相应句子末尾标注编号，例如 [1][2]。
4. 回答使用与用户提问相同的语言，保持简洁、准确。"""

GENERAL_SYSTEM_PROMPT = "你是 DocMind AI 智能助手，请用简洁、准确的语言回答用户问题。"


def _format_context(hits: list[ChunkHit]) -> str:
    """把命中分块拼成带编号的参考资料，超出预算时截断。"""
    blocks: list[str] = []
    total = 0
    for idx, hit in enumerate(hits, 1):
        header = f"[{idx}] 来源：{hit.filename}（片段 {hit.chunk_index}）"
        content = hit.content.strip()
        block = f"{header}\n{content}"

        remaining = RAG_MAX_CONTEXT_CHARS - total
        if remaining <= len(header) + 1:
            break
        if len(block) > remaining:
            block = block[:remaining]
        blocks.append(block)
        total += len(block) + 2

    return "\n\n".join(blocks)


def build_messages(
    question: str,
    hits: list[ChunkHit],
    history: list[dict] | None = None,
) -> list[dict]:
    """组装给 chat 模型的 messages 列表。

    有检索结果时使用 RAG 严格提示词；纯聊天使用通用提示词。
    """
    if hits:
        messages: list[dict] = [
            {"role": "system", "content": RAG_SYSTEM_PROMPT}
        ]
        context = _format_context(hits)
        messages.append(
            {
                "role": "system",
                "content": f"参考资料：\n\n{context}",
            }
        )
    else:
        messages = [{"role": "system", "content": GENERAL_SYSTEM_PROMPT}]

    if history:
        messages.extend(history)

    messages.append({"role": "user", "content": question})
    return messages


def citations_from_hits(hits: list[ChunkHit]) -> list[dict]:
    """转成可写入 chat_messages.citations (JSONB) 的结构。"""
    return [
        {
            "index": idx,
            "chunk_id": hit.chunk_id,
            "doc_id": hit.doc_id,
            "filename": hit.filename,
            "chunk_index": hit.chunk_index,
            "score": round(hit.score, 4),
            "snippet": hit.content[:200],
        }
        for idx, hit in enumerate(hits, 1)
    ]

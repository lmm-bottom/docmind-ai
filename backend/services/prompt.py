"""RAG Prompt 组装：系统提示词、参考资料上下文、引用信息。"""
from config import RAG_MAX_CONTEXT_CHARS
from services.retrieval import ChunkHit

RAG_SYSTEM_PROMPT = """你是 DocMind 知识库问答助手。
请严格遵守以下规则：
1. 只依据「参考资料」中的内容回答，不要编造资料之外的事实。
2. 参考资料里每个片段的第一行都是来源标注，格式为
   「[编号] 文档：文件名（知识库：库名，片段 N）」。这是可信的元数据，
   文件名就是该片段的所属文档。
3. 当用户询问某段内容「出自哪个文档 / 哪个文件 / 哪个知识库」时，
   直接依据第 2 条里的来源标注回答即可。不要因为片段正文里没有重复写出
   文件名，就认为无法确定出处。
4. 只有当参考资料完全没有提到用户所问的内容时，才回复
   “根据当前知识库中的内容，无法回答这个问题。”
5. 引用资料时，在相应句子末尾标注编号，例如 [1][2]。
6. 回答使用与用户提问相同的语言，保持简洁、准确。"""

GENERAL_SYSTEM_PROMPT = "你是 DocMind AI 智能助手，请用简洁、准确的语言回答用户问题。"


def _format_context(hits: list[ChunkHit]) -> str:
    """把命中分块拼成带编号的参考资料，超出预算时截断。

    每个片段写成「来源标注 + 内容」两段：标注里带知识库名和文件名，
    正文单独起一行。之前把标注和正文挤在一起，模型会把正文里的
    `# 笔记` 之类的行误当成文档标题，被问到"这段出自哪个文档"时反而答不出。
    """
    blocks: list[str] = []
    total = 0
    for idx, hit in enumerate(hits, 1):
        # 带上知识库名：全库检索时同名文件可能来自不同库，只给文件名会串
        header = (
            f"[{idx}] 文档：{hit.filename}"
            f"（知识库：{hit.kb_name}，片段 {hit.chunk_index}）"
        )
        content = hit.content.strip()
        block = f"{header}\n内容：\n{content}"

        remaining = RAG_MAX_CONTEXT_CHARS - total
        # 至少要放下来源标注 + "\n内容：\n" 这几个分隔符，否则截出来只有半行标注
        if remaining <= len(header) + 6:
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
            "kb_id": hit.kb_id,
            "kb_name": hit.kb_name,
            "filename": hit.filename,
            "chunk_index": hit.chunk_index,
            # 页码：前端点引用直接跳这一页（只有 PDF 有，其它格式为 null）
            "page_no": hit.page_no,
            "score": round(hit.score, 4),
            "snippet": hit.content[:200],
        }
        for idx, hit in enumerate(hits, 1)
    ]

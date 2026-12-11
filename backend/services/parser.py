"""文档解析与分块：纯业务函数，不依赖 FastAPI/HTTP 类型。

职责：
1. 格式与大小校验
2. 从上传内容提取纯文本（txt / md / pdf / docx）
3. 按语义边界切块，并记录每块起始所在的页

阶段二 v0.2 规则（对齐需求文档 3.3）：
- 支持 .txt / .md / .pdf / .docx，单文件 <= 10MB
- 目标 ~500 字/块，相邻块重叠 ~50 字
- PDF 无可提取文本视为失败（扫描件需 OCR，暂不支持）
- Word 仅支持 .docx（2007+），旧版 .doc 不支持

关于分块与页码（v0.3 改动）：
之前是纯按 500 字硬切，块边界和段落/页码都没有关系，导致「引用第 N 段」
既不是第 N 个段落也不是第 N 页，点引用跳过去经常落在相邻页。
现在改成：
- 优先在段落/换行处断开，其次句末标点，最后才硬切；
- PDF 按页提取文本，切块时记录起始偏移，反查它落在第几页（1-based）。
"""
import re
from dataclasses import dataclass
from io import BytesIO

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}
CHUNK_SIZE = 500
CHUNK_OVERLAP = 50

# 断点优先级：段落空行 > 单个换行 > 句末标点 > 英文句点
# 每一级都取「窗口后半段最后一个命中」，让块尽量贴近 CHUNK_SIZE，
# 又不至于为了凑长度把一句完整的话切开。
_BREAK_PATTERNS = (
    re.compile(r"\n\s*\n"),
    re.compile(r"\n"),
    re.compile(r"[。！？；!?;]"),
    re.compile(r"\.(?=\s)"),
)


class DocumentParseError(Exception):
    """文档解析失败，携带面向用户的错误信息。"""


@dataclass
class Chunk:
    """一个待入库的切片。

    page_no 是切片起点所在的页码（1-based）。只有 PDF 有真实页码；
    txt / md / docx 没有「页」的概念，统一为 None，前端会退回按段定位。
    """

    content: str
    page_no: int | None = None


def validate(filename: str, content: bytes) -> None:
    """校验扩展名与文件大小，失败抛 DocumentParseError。"""
    lower = filename.lower()
    if not any(lower.endswith(ext) for ext in ALLOWED_EXTENSIONS):
        raise DocumentParseError(
            f"不支持的文件格式，仅允许 {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )
    if len(content) == 0:
        raise DocumentParseError("文件内容为空")
    if len(content) > MAX_FILE_SIZE:
        raise DocumentParseError("文件超过 10MB 上限")


def extract_pages(filename: str, content: bytes) -> list[str]:
    """按页提取文本，失败抛 DocumentParseError。

    只有 PDF 有真实的分页；其它格式返回单元素列表，后续 page_no 为 None。
    PDF 的空页保留占位（""），否则页号和 pages 的下标就对不上了。
    """
    lower = filename.lower()
    if lower.endswith(".pdf"):
        # pypdf 从字节流读取，无需落盘
        from pypdf import PdfReader

        try:
            reader = PdfReader(BytesIO(content))
            pages = [(page.extract_text() or "") for page in reader.pages]
        except Exception as exc:  # noqa: BLE001 - 统一转成业务错误
            raise DocumentParseError(f"PDF 解析失败: {exc}") from exc
        if not any(page.strip() for page in pages):
            raise DocumentParseError("PDF 无可提取文本，可能是扫描件（暂不支持 OCR）")
        return pages

    if lower.endswith(".docx"):
        # python-docx 从字节流读取正文段落与表格，无需落盘
        from docx import Document as DocxDocument

        try:
            doc = DocxDocument(BytesIO(content))
            parts: list[str] = [p.text for p in doc.paragraphs]
            # 表格按行提取，单元格间用制表符分隔，保留基本结构
            for table in doc.tables:
                for row in table.rows:
                    parts.append("\t".join(cell.text for cell in row.cells))
            text = "\n".join(parts)
        except Exception as exc:  # noqa: BLE001 - 统一转成业务错误
            raise DocumentParseError(f"Word 文档解析失败: {exc}") from exc
        if not text.strip():
            raise DocumentParseError("Word 文档无可提取文本")
        return [text]

    # txt / md 都是纯文本
    try:
        return [content.decode("utf-8")]
    except UnicodeDecodeError:
        # 兼容部分非 UTF-8 的 txt
        return [content.decode("gbk", errors="replace")]


def extract_text(filename: str, content: bytes) -> str:
    """提取纯文本（各页用换行拼起来）。保留给不关心分页的调用方。"""
    return "\n".join(extract_pages(filename, content))


def _join_pages(pages: list[str]) -> tuple[str, list[int]]:
    """把各页拼成一条全文，同时记下每页在全文中的起始偏移。

    拼接用单个 "\n"，偏移计算必须和 join 的规则严格一致，
    否则 page_of_offset 会把块算到隔壁页。
    """
    starts: list[int] = []
    offset = 0
    for page in pages:
        starts.append(offset)
        offset += len(page) + 1
    return "\n".join(pages), starts


def _page_of_offset(starts: list[int], offset: int) -> int:
    """偏移落在第几页（1-based）：starts 单调递增，二分找最后一个 <= offset。"""
    lo, hi = 0, len(starts) - 1
    while lo < hi:
        mid = (lo + hi + 1) >> 1
        if starts[mid] <= offset:
            lo = mid
        else:
            hi = mid - 1
    return lo + 1


def _cut_at(text: str, start: int, limit: int) -> int:
    """在 [start, limit] 里找一个尽量靠后的语义断点，返回断点位置。

    找不到就返回 limit（硬切）。每一级都要求断点落在窗口的 30% 之后，
    避免开头正好是个换行时切出一个几十字的碎块。
    """
    window = text[start:limit]
    floor = int(len(window) * 0.3)
    for pattern in _BREAK_PATTERNS:
        cut = -1
        for match in pattern.finditer(window):
            if match.end() > floor:
                cut = match.end()
        if cut > 0:
            return start + cut
    return limit


def split_text(
    text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP
) -> list[tuple[str, int]]:
    """按语义边界切块，返回 (块内容, 块起点在原文中的偏移)。

    - 优先在段落/换行处断开，其次句末标点，最后才按长度硬切；
    - 相邻块保留 overlap 字重叠，避免一句话被切断后两边都检索不到；
    - 空文本返回空列表。
    """
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap 必须 >= 0 且 < size")
    if not text.strip():
        return []

    pieces: list[tuple[str, int]] = []
    length = len(text)
    start = 0
    while start < length:
        # 跳过块首的空白，让 start 落在真正的内容上（页码归属更准）
        while start < length and text[start].isspace():
            start += 1
        if start >= length:
            break

        limit = min(start + size, length)
        end = length if limit == length else _cut_at(text, start, limit)
        piece = text[start:end]
        if piece.strip():
            pieces.append((piece, start))

        if end >= length:
            break
        # 下一块回退 overlap 字，但至少前进 1 个字，防止 size<=overlap 时死循环
        start = _align_overlap_start(text, max(end - overlap, start + 1), end)
    return pieces


# 重叠起点的对齐符号：中文没有词边界，回退落在字中间无所谓；
# 英文落在单词中间会让块开头出现 "e meeting is." 这种半截词，看着像解析出错。
_WORD_BREAK = set(" \t\n，。！？；：、,.!?;:")


def _align_overlap_start(text: str, start: int, end: int) -> int:
    """把重叠起点挪到下一个词/句边界，最多让出半个 overlap 的距离。

    找不到合适位置就保持原样：宁可开头是个半截词，也不能把重叠吃掉太多。
    """
    limit = min(start + max((end - start) // 2, 1), end)
    probe = start
    while probe < limit and text[probe] not in _WORD_BREAK:
        probe += 1
    if probe >= limit:
        return start
    while probe < end and text[probe] in _WORD_BREAK and text[probe] != "\n":
        probe += 1
    return probe if probe < end else start


def split_pages(
    pages: list[str],
    size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
    paged: bool = False,
) -> list[Chunk]:
    """按页文本切块，并给每块标上起始页号。

    paged=True 表示这份文档有真实分页（PDF）。单页格式（txt / md / docx）
    没有页码概念，page_no 统一为 None，前端会退回「按段序号定位」。
    注意不能靠 len(pages) > 1 判断：只有一页的 PDF 依然是有页码的。
    """
    full, starts = _join_pages(pages)
    chunks: list[Chunk] = []
    for content, offset in split_text(full, size, overlap):
        page_no = _page_of_offset(starts, offset) if paged else None
        chunks.append(Chunk(content=content, page_no=page_no))
    return chunks


def parse_document(filename: str, content: bytes) -> list[Chunk]:
    """组合入口：校验 -> 按页提取 -> 按语义边界切块。"""
    validate(filename, content)
    pages = extract_pages(filename, content)
    paged = filename.lower().endswith(".pdf")
    return split_pages(pages, paged=paged)

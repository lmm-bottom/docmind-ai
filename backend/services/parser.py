"""文档解析与分块：纯业务函数，不依赖 FastAPI/HTTP 类型。

职责：
1. 格式与大小校验
2. 从上传内容提取纯文本（txt / md / pdf / docx）
3. 按固定长度 + 重叠的滑动窗口切块

阶段二 v0.2 规则（对齐需求文档 3.3）：
- 支持 .txt / .md / .pdf / .docx，单文件 <= 10MB
- 目标 ~500 字/块，相邻块重叠 ~50 字
- PDF 无可提取文本视为失败（扫描件需 OCR，暂不支持）
- Word 仅支持 .docx（2007+），旧版 .doc 不支持
"""
from io import BytesIO

MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB
ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}
CHUNK_SIZE = 500
CHUNK_OVERLAP = 50


class DocumentParseError(Exception):
    """文档解析失败，携带面向用户的错误信息。"""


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


def extract_text(filename: str, content: bytes) -> str:
    """提取纯文本。失败抛 DocumentParseError。"""
    lower = filename.lower()
    if lower.endswith(".pdf"):
        # pypdf 从字节流读取，无需落盘
        from pypdf import PdfReader

        try:
            reader = PdfReader(BytesIO(content))
            text = "\n".join(
                page.extract_text() or "" for page in reader.pages
            )
        except Exception as exc:  # noqa: BLE001 - 统一转成业务错误
            raise DocumentParseError(f"PDF 解析失败: {exc}") from exc
        if not text.strip():
            raise DocumentParseError("PDF 无可提取文本，可能是扫描件（暂不支持 OCR）")
        return text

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
        return text

    # txt / md 都是纯文本
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        # 兼容部分非 UTF-8 的 txt
        return content.decode("gbk", errors="replace")


def split_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """固定长度 + 重叠滑窗切块。

    - 先按长度切出 size 字的块，下一块回退 overlap 字，保证语义连续。
    - 空文本返回空列表。
    """
    if overlap < 0 or overlap >= size:
        raise ValueError("overlap 必须 >= 0 且 < size")
    text = text.strip()
    if not text:
        return []

    chunks: list[str] = []
    step = size - overlap
    start = 0
    length = len(text)
    while start < length:
        chunk = text[start : start + size]
        if chunk.strip():  # 跳过纯空白块
            chunks.append(chunk)
        if start + size >= length:
            break
        start += step
    return chunks


def parse_document(filename: str, content: bytes) -> list[str]:
    """组合入口：校验 -> 提取 -> 切块，返回块列表。"""
    validate(filename, content)
    text = extract_text(filename, content)
    return split_text(text)

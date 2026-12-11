"""原始文件存储：上传时落盘，预览时读回。

为什么现在要落盘：预览要「还原样式」就必须有原始文件。之前只解析不落盘，
预览只能把 doc_chunks 拼回纯文本，分页、表格、图片、字体全部丢失。
落盘后 PDF 交给 pdf.js 逐页渲染、DOCX 交给 docx-preview 渲染，
前端拿到的才是原版版式。

约定：
- 落盘名固定为 ``<doc_id><ext>``，不用用户上传的文件名。中文名、空格、
  ``../`` 都会给路径带来麻烦，而 id 本身唯一，扩展名才是渲染时唯一需要的信息。
- 数据库里只存相对文件名（如 ``12.pdf``），绝对目录由 ``STORAGE_DIR`` 决定，
  这样换机器 / 换目录不需要改数据。
"""
import logging
import mimetypes
from pathlib import Path

from config import STORAGE_DIR

logger = logging.getLogger(__name__)

# 与 services.parser.ALLOWED_EXTENSIONS 保持一致：只有能解析的格式才值得存
ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx"}

# 兜底 MIME：Windows 的注册表不一定认识 .md，会给 None
_FALLBACK_MEDIA = {
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/markdown; charset=utf-8",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _extension(filename: str) -> str:
    """取小写扩展名，不在白名单里就返回空串。"""
    suffix = Path(filename).suffix.lower()
    return suffix if suffix in ALLOWED_EXTENSIONS else ""


def save_original(doc_id: int, filename: str, content: bytes) -> str | None:
    """把原始文件写到 ``STORAGE_DIR/<doc_id><ext>``，返回相对文件名。

    写失败只记日志并返回 None：文档已经入库、切片也已生成，
    不能因为「存一份预览用的副本」失败就让整个上传失败，前端会退回文本预览。
    """
    ext = _extension(filename)
    if not ext:
        return None

    target = STORAGE_DIR / f"{doc_id}{ext}"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    except OSError:
        logger.exception("保存原始文件失败：doc=%s", doc_id)
        return None
    return target.name


def absolute_path(storage_path: str | None) -> Path | None:
    """相对文件名 -> 绝对路径；越界（目录穿越）返回 None。"""
    if not storage_path:
        return None
    root = STORAGE_DIR.resolve()
    candidate = (root / storage_path).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        logger.warning("非法的存储路径，已忽略：%r", storage_path)
        return None
    return candidate


def remove_original(storage_path: str | None) -> None:
    """删除原始文件。文件不存在视为成功——删除接口要幂等。"""
    path = absolute_path(storage_path)
    if path is None or not path.exists():
        return
    try:
        path.unlink()
    except OSError:
        # 删不掉也不能让数据库删除失败，否则会留下「库里没了、盘上还在」的幽灵文件，
        # 但至少日志里能查到
        logger.warning("删除原始文件失败：%s", path)


def media_type(filename: str) -> str:
    """按扩展名给 Content-Type，让浏览器直接内联打开而不是当下载。"""
    ext = _extension(filename)
    if ext in _FALLBACK_MEDIA:
        return _FALLBACK_MEDIA[ext]
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"

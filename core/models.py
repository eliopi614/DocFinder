"""Shared metadata and category rules (V2.0: Word / Excel / PPT / PDF only)."""

from dataclasses import dataclass, field
import os
import stat
from os.path import splitext
from typing import Iterable

CATEGORY_ALL = "all"
CATEGORY_WORD = "word"
CATEGORY_EXCEL = "excel"
CATEGORY_PPT = "ppt"
CATEGORY_PDF = "pdf"
CATEGORY_FOLDER = "folder"
CATEGORY_OTHER = "other"

CATEGORIES = (CATEGORY_WORD, CATEGORY_EXCEL, CATEGORY_PPT, CATEGORY_PDF,
              CATEGORY_FOLDER, CATEGORY_OTHER)

_KIND_BY_EXT = {
    ".doc": CATEGORY_WORD, ".docx": CATEGORY_WORD,
    ".xls": CATEGORY_EXCEL, ".xlsx": CATEGORY_EXCEL,
    ".ppt": CATEGORY_PPT, ".pptx": CATEGORY_PPT,
    ".pdf": CATEGORY_PDF,
}
# 自动扫描 / 建库严格只认这 7 种后缀
WORK_EXTENSIONS = frozenset(_KIND_BY_EXT)
WORK_FILETYPES = [
    ("Office / PDF 文档", "*.doc *.docx *.ppt *.pptx *.pdf *.xls *.xlsx"),
    ("Word", "*.doc *.docx"), ("Excel", "*.xls *.xlsx"),
    ("PPT", "*.ppt *.pptx"), ("PDF", "*.pdf"),
]


@dataclass
class ItemMeta:
    manual_tags: list[str] = field(default_factory=list)
    ai_tags: list[str] = field(default_factory=list)
    summary: str = ""
    doc_date: str = ""
    doc_type: str = ""
    entities: list[str] = field(default_factory=list)
    updated_at: str = ""


def is_work_document(path: str, info: os.stat_result | None = None) -> bool:
    name = str(path).replace("\\", "/").rsplit("/", 1)[-1]
    if name.startswith("~$") or name.startswith("."):
        return False
    if splitext(name)[1].lower() not in WORK_EXTENSIONS:
        return False
    if info is None:
        try:
            info = os.lstat(path)
        except OSError:
            return True  # Also classify filenames and paths from a saved index.
    return not (stat.S_ISDIR(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN)


def classify_path(path: str, is_dir: bool = False) -> str:
    if is_dir:
        return CATEGORY_FOLDER
    return _KIND_BY_EXT.get(splitext(str(path))[1].lower(), CATEGORY_OTHER)


def normalize_tags(tags: Iterable[str]) -> list[str]:
    """Trim and deduplicate tags while preserving the first spelling and order."""
    normalized = {}
    for tag in tags:
        if not isinstance(tag, str):
            continue
        tag = tag.strip().lstrip("#").strip()
        if tag:
            normalized.setdefault(tag.casefold(), tag)
    return list(normalized.values())

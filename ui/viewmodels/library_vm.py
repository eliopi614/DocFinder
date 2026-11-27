"""资料库管理纯逻辑：常用文件夹、三种收录方式、分页与跨页勾选。

纯逻辑模块：不导入 tkinter，不读磁盘。候选项由 ``core.library.scan_new_documents``
之类的调用方扫描后传入，这里只负责选择状态、分页与汇总。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from typing import Iterable, Mapping

from ui import copy_text as copy

PAGE_SIZE = 300

MODE_ALL = "all"
MODE_AI = "ai"
MODE_MANUAL = "manual"
MODES = (MODE_ALL, MODE_AI, MODE_MANUAL)

CATEGORY_EXTENSIONS: dict[str, frozenset[str]] = {
    "word": frozenset({".doc", ".docx"}),
    "excel": frozenset({".xls", ".xlsx"}),
    "ppt": frozenset({".ppt", ".pptx"}),
    "pdf": frozenset({".pdf"}),
}
DEFAULT_CATEGORIES = ("word", "excel", "ppt", "pdf")

AI_RECOMMENDED = "recommended"
AI_REVIEW = "review"
AI_IGNORED = "ignored"

AI_DISABLED_REASON = "需启用 AI"


def _path_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _display_path(path: str) -> str:
    return os.path.normpath(os.path.abspath(path))


def normalize_extension(ext: str) -> str:
    """把 ``txt`` / ``.TXT`` 统一成 ``.txt``；无效输入返回空串。"""
    text = str(ext or "").strip().lower()
    if not text:
        return ""
    if not text.startswith("."):
        text = "." + text
    if len(text) == 1 or any(sep in text for sep in ("/", "\\", " ")):
        return ""
    return text


@dataclass(frozen=True)
class FolderEntry:
    path: str
    is_watch: bool = False

    @property
    def key(self) -> str:
        return _path_key(self.path)


@dataclass(frozen=True)
class LibraryCandidate:
    path: str
    name: str
    category: str = "other"
    size: int = 0
    mtime: float = 0.0
    ai_suggestion: str = ""

    @property
    def key(self) -> str:
        return _path_key(self.path)

    @property
    def extension(self) -> str:
        return os.path.splitext(self.path)[1].lower()


@dataclass(frozen=True)
class LibraryPage:
    entries: tuple[LibraryCandidate, ...]
    page_index: int
    total_pages: int
    checked_count: int
    total_count: int
    page_size: int = PAGE_SIZE

    @property
    def has_previous(self) -> bool:
        return self.page_index > 1

    @property
    def has_next(self) -> bool:
        return self.page_index < self.total_pages

    @property
    def page_label(self) -> str:
        return copy.LIBRARY_PAGE_REPORT.format(
            count=self.page_index, pages=self.total_pages, checked_count=self.checked_count
        )


@dataclass(frozen=True)
class ImportResultSummary:
    added: int = 0
    skipped: int = 0
    empty: int = 0
    read_failed: int = 0
    failed: int = 0
    report_text: str = ""

    @property
    def total(self) -> int:
        return self.added + self.skipped + self.empty + self.read_failed + self.failed


class LibraryViewModel:
    """资料库管理窗口的全部选择与分页状态。"""

    def __init__(self, *, mode: str = MODE_ALL) -> None:
        self._folders: dict[str, FolderEntry] = {}
        self.mode = mode if mode in MODES else MODE_ALL
        self.categories: set[str] = set(DEFAULT_CATEGORIES)
        self.custom_extensions: list[str] = []
        self._candidates: dict[str, LibraryCandidate] = {}
        self.checked_paths: set[str] = set()
        self.skipped_existing = 0
        self.page = 1
        self.scanned = False

    # ------------------------------------------------------------------
    # 常用文件夹与 ★ 标记
    # ------------------------------------------------------------------
    def add_folder(self, path: str, *, is_watch: bool = False) -> bool:
        """按规范化路径去重地加入文件夹，返回是否新增。"""
        if not path:
            return False
        key = _path_key(path)
        if key in self._folders:
            return False
        self._folders[key] = FolderEntry(_display_path(path), is_watch=bool(is_watch))
        return True

    def remove_folder(self, path: str) -> bool:
        return self._folders.pop(_path_key(path), None) is not None

    def toggle_watch(self, path: str) -> bool:
        """切换 ★ 常用标记，返回切换后的状态；路径不存在时返回 False。"""
        entry = self._folders.get(_path_key(path))
        if entry is None:
            return False
        updated = replace(entry, is_watch=not entry.is_watch)
        self._folders[entry.key] = updated
        return updated.is_watch

    def watch_dirs(self) -> list[str]:
        return [entry.path for entry in self._folders.values() if entry.is_watch]

    def scan_dirs(self) -> list[str]:
        return [entry.path for entry in self._folders.values()]

    def folders(self) -> list[FolderEntry]:
        return list(self._folders.values())

    # ------------------------------------------------------------------
    # 文件类型筛选
    # ------------------------------------------------------------------
    @property
    def enabled_extensions(self) -> frozenset[str]:
        extensions: set[str] = set(self.custom_extensions)
        for category in self.categories:
            extensions.update(CATEGORY_EXTENSIONS.get(category, ()))
        return frozenset(extensions)

    def toggle_category(self, category: str) -> bool:
        """切换一个办公文档族，返回切换后是否启用。"""
        if category in self.categories:
            self.categories.discard(category)
            return False
        self.categories.add(category)
        return True

    def add_custom_extension(self, ext: str) -> str:
        """加入自定义扩展名（如 ``.txt``），返回规范化后的值。"""
        normalized = normalize_extension(ext)
        if not normalized:
            return ""
        if normalized not in self.custom_extensions:
            self.custom_extensions.append(normalized)
        return normalized

    def _is_enabled(self, candidate: LibraryCandidate) -> bool:
        return candidate.extension in self.enabled_extensions

    # ------------------------------------------------------------------
    # 收录方式
    # ------------------------------------------------------------------
    def set_mode(self, mode: str, *, ai_enabled: bool = True) -> tuple[bool, str]:
        """切换收录方式；AI 未启用时拒绝 ``ai`` 模式并清空旧扫描结果。"""
        if mode not in MODES:
            return False, "未知收录方式"
        if mode == MODE_AI and not ai_enabled:
            return False, AI_DISABLED_REASON
        if mode != self.mode:
            self.mode = mode
            self._candidates.clear()
            self.checked_paths.clear()
            self.page = 1
            self.scanned = False
            self.skipped_existing = 0
        return True, ""

    def is_mode_enabled(self, mode: str, *, ai_enabled: bool = True) -> tuple[bool, str]:
        if mode not in MODES:
            return False, "未知收录方式"
        if mode == MODE_AI and not ai_enabled:
            return False, AI_DISABLED_REASON
        return True, ""

    # ------------------------------------------------------------------
    # 扫描候选
    # ------------------------------------------------------------------
    def load_candidates(
        self,
        candidates: Iterable[Mapping[str, object]],
        *,
        skipped_existing: int = 0,
    ) -> int:
        """载入扫描结果，按当前收录方式决定默认勾选。"""
        self._candidates = {}
        self.checked_paths = set()
        self.skipped_existing = max(0, int(skipped_existing))
        self.page = 1
        self.scanned = True

        for raw in candidates:
            path = str(raw.get("path") or "")
            if not path:
                continue
            suggestion = str(raw.get("ai_suggestion") or "")
            candidate = LibraryCandidate(
                path=path,
                name=str(raw.get("name") or os.path.basename(path)),
                category=str(raw.get("category") or "other"),
                size=int(raw.get("size") or 0),
                mtime=float(raw.get("mtime") or 0.0),
                ai_suggestion=suggestion,
            )
            if candidate.key in self._candidates:
                continue
            self._candidates[candidate.key] = candidate

        for candidate in self._candidates.values():
            if self.mode == MODE_ALL:
                self.checked_paths.add(candidate.key)
            elif self.mode == MODE_AI and candidate.ai_suggestion == AI_RECOMMENDED:
                self.checked_paths.add(candidate.key)
        return len(self._candidates)

    def apply_ai_batch(self, batch_result: Mapping[str, Iterable[object]]) -> dict[str, int]:
        """消费 ``core.full_scan`` 的批次结果并更新 AI 建议。"""
        counts = {"recommended": 0, "review": 0, "ignored": 0}
        sections = (
            ("work_confirmed", AI_RECOMMENDED, "recommended"),
            ("need_review", AI_REVIEW, "review"),
            ("ignored", AI_IGNORED, "ignored"),
        )
        for section, suggestion, bucket in sections:
            for entry in batch_result.get(section, ()) or ():
                path = entry.get("path") if isinstance(entry, Mapping) else None
                if not path:
                    continue
                key = _path_key(str(path))
                candidate = self._candidates.get(key)
                if candidate is None:
                    continue
                self._candidates[key] = replace(candidate, ai_suggestion=suggestion)
                counts[bucket] += 1
                if suggestion == AI_RECOMMENDED:
                    self.checked_paths.add(key)
                elif suggestion == AI_IGNORED:
                    self.checked_paths.discard(key)
        return counts

    # ------------------------------------------------------------------
    # 分页与跨页勾选
    # ------------------------------------------------------------------
    def _visible_candidates(self) -> list[LibraryCandidate]:
        return [c for c in self._candidates.values() if self._is_enabled(c)]

    def _total_pages(self, total: int) -> int:
        return max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE)

    def get_page(self, page_index: int | None = None) -> LibraryPage:
        visible = self._visible_candidates()
        total_pages = self._total_pages(len(visible))
        if page_index is not None:
            self.page = max(1, min(int(page_index), total_pages))
        self.page = max(1, min(self.page, total_pages))
        start = (self.page - 1) * PAGE_SIZE
        return LibraryPage(
            entries=tuple(visible[start:start + PAGE_SIZE]),
            page_index=self.page,
            total_pages=total_pages,
            checked_count=len(self.checked_paths),
            total_count=len(visible),
        )

    def next_page(self) -> LibraryPage:
        return self.get_page(self.page + 1)

    def previous_page(self) -> LibraryPage:
        return self.get_page(self.page - 1)

    def prev_page(self) -> LibraryPage:
        return self.previous_page()

    def go_to_page(self, page_index: int) -> LibraryPage:
        return self.get_page(page_index)

    # ------------------------------------------------------------------
    # 表头与勾选动作
    # ------------------------------------------------------------------
    def check_current_page(self) -> int:
        page = self.get_page()
        self.checked_paths.update(entry.key for entry in page.entries)
        return len(page.entries)

    def check_all(self) -> int:
        visible = self._visible_candidates()
        self.checked_paths.update(candidate.key for candidate in visible)
        return len(visible)

    def check_ai_recommended(self) -> int:
        candidates = [
            candidate for candidate in self._visible_candidates()
            if candidate.ai_suggestion == AI_RECOMMENDED
        ]
        self.checked_paths.update(candidate.key for candidate in candidates)
        return len(candidates)

    def clear_checked(self) -> None:
        self.checked_paths.clear()

    def toggle_check(self, path: str) -> bool:
        key = _path_key(path)
        if key not in self._candidates:
            return False
        if key in self.checked_paths:
            self.checked_paths.discard(key)
            return False
        self.checked_paths.add(key)
        return True

    def checked_candidates(self) -> list[LibraryCandidate]:
        return [
            candidate
            for key, candidate in self._candidates.items()
            if key in self.checked_paths
        ]

    def category_counts(self) -> dict[str, int]:
        """按类型统计候选数量（A 模式下给用户看分布）。"""
        counts: dict[str, int] = {}
        for candidate in self._candidates.values():
            counts[candidate.category] = counts.get(candidate.category, 0) + 1
        return counts

    # ------------------------------------------------------------------
    # 底部按钮与关闭确认
    # ------------------------------------------------------------------
    def can_import(self) -> tuple[bool, str]:
        count = len(self.checked_paths)
        if count <= 0:
            return False, "先勾选要收录的文件"
        return True, f"收录 {count:,} 个文件"

    def should_confirm_close(self) -> tuple[bool, str]:
        count = len(self.checked_paths)
        if count <= 0:
            return False, ""
        return True, f"有 {count:,} 个勾选的文件还没收录，确定关闭？"

    def build_import_summary(
        self,
        result: Mapping[str, object],
        *,
        empty_count: int = 0,
        read_failed_count: int = 0,
    ) -> ImportResultSummary:
        failed_raw = result.get("failed") or 0
        failed = failed_raw if isinstance(failed_raw, int) else len(failed_raw)
        added = int(result.get("added") or 0)
        skipped = int(result.get("skipped") or 0)
        return ImportResultSummary(
            added=added,
            skipped=skipped,
            empty=max(0, int(empty_count)),
            read_failed=max(0, int(read_failed_count)),
            failed=max(0, int(failed)),
            report_text=copy.LIBRARY_IMPORT_REPORT.format(
                added=added, skipped=skipped, failed_count=max(0, int(failed))
            ),
        )

"""资料库管理核心面板（V3.0 手册 4.3）。

``DfLibraryPanel`` 同时服务两种宿主：

- ``layout_mode="full"``：资料库管理窗口的左右两栏主体；
- ``layout_mode="compact"``：新手引导第 ③ 步单窗口内嵌的紧凑排版。

面板只负责发现、勾选与收录；检查文件夹变化由外层 ``LibraryDialog``
负责。红线：扫描与检查变化只发现、只提醒，绝不自动入库，也绝不自动
调用 AI。
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from core.ai_client import RATE_LIMIT_MESSAGE
from core.config import ai_allowed, load_config, save_config
from core.db import _path_key
from core.full_scan import classify_candidates_with_ai
from core.library import import_documents, scan_new_documents
from core.models import WORK_FILETYPES, classify_path
from core.quota import QuotaTracker
from ui import copy_text as copy
from ui.dialog_focus import owned_message
from ui.kit.feedback import DfBanner, DfEmptyState, DfProgress, DfToast
from ui.kit.scroll import DfScrollFrame
from ui.kit.table import flat_menu
from ui.kit.widgets import DfButton, DfCard, DfChip
from ui.theme import COLORS as C, S, SIZES, SPACE, font_tuple
from ui.viewmodels.library_vm import (
    AI_IGNORED,
    AI_RECOMMENDED,
    AI_REVIEW,
    DEFAULT_CATEGORIES,
    MODE_AI,
    MODE_ALL,
    MODE_MANUAL,
    PAGE_SIZE,
    ImportResultSummary,
    LibraryViewModel,
)

__all__ = ("DfLibraryPanel", "TYPE_LABELS", "CATEGORY_LABELS", "PAGE_SIZE")

CATEGORY_LABELS = (("word", "Word"), ("excel", "Excel"), ("ppt", "PPT"), ("pdf", "PDF"))
TYPE_LABELS = dict(word="Word", excel="Excel", ppt="PPT", pdf="PDF",
                   folder=copy.FOLDER_TYPE, other=copy.OTHER_TYPE)
AI_LABELS = {
    AI_RECOMMENDED: copy.LIB_AI_TAG_RECOMMENDED,
    AI_REVIEW: copy.LIB_AI_TAG_REVIEW,
    AI_IGNORED: copy.LIB_AI_TAG_IGNORED,
}
LEGACY_MODES = {"A": MODE_ALL, "B": MODE_AI, "C": MODE_MANUAL}
ALL_MODES = (MODE_ALL, MODE_AI, MODE_MANUAL)


def _shorten(text, limit=34):
    text = str(text or "")
    return text if len(text) <= limit else "…" + text[-(limit - 1):]


class DfLibraryPanel(tk.Frame):
    """资料库管理的全部发现 / 勾选 / 收录交互（full 与 compact 共用）。"""

    def __init__(
        self,
        master,
        db,
        config_path: str,
        *,
        layout_mode: str = "full",
        roots: list[str] | None = None,
        initial_mode: str = "all",
        autostart: bool = False,
        from_onboarding: bool = False,
        quota=None,
        on_import=None,
        on_complete=None,
        on_quota=None,
        on_open_tasks=None,
        on_ai_organize=None,
        on_state_changed=None,
    ):
        super().__init__(master, bg=C["bg.page"])
        self.layout_mode = "compact" if str(layout_mode).lower() == "compact" else "full"
        self.db = db
        self.config_path = config_path
        self.from_onboarding = bool(from_onboarding)
        self.on_import = on_import
        self.on_complete = on_complete
        self.on_quota = on_quota
        self.on_open_tasks = on_open_tasks
        self.on_ai_organize = on_ai_organize
        self.on_state_changed = on_state_changed

        self.cfg = load_config(config_path)
        self.ai_allowed = bool(self.cfg.get("ai_consent_granted"))
        self.quota = quota if quota is not None else QuotaTracker(
            os.path.join(os.path.dirname(config_path), "ai_stats.json")
        )

        self.vm = LibraryViewModel(mode=self._normalize_mode(initial_mode))
        stored_categories = self.cfg.get("library_categories")
        if stored_categories is None:
            stored_categories = DEFAULT_CATEGORIES
        self.vm.categories = {
            cat for cat in stored_categories if cat in dict(CATEGORY_LABELS)
        }
        for ext in self.cfg.get("library_custom_extensions") or ():
            self.vm.add_custom_extension(ext)
        self._seed_folders(roots)

        # 任务状态 ---------------------------------------------------------
        self.stop = None
        self.events = queue.SimpleQueue()
        self._phase = "idle"
        self._raw: dict[str, dict] = {}
        self._pending_paths: list[str] = []
        self._imported: list[str] = []
        self._summary: ImportResultSummary | None = None
        self._show_result = False
        self._last_import_cancelled = False
        self._ai_notice_pending = False
        self.page_size = PAGE_SIZE

        self._status = tk.StringVar(value="")
        self._progress_text = tk.StringVar(value=copy.LIBRARY_SCAN_START_HINT)
        self._checked_summary = tk.StringVar(value="")
        self._page_info = tk.StringVar(value="")
        self._stats_title = tk.StringVar(value="")
        self._stats_dist = tk.StringVar(value="")
        self._stats_skipped = tk.StringVar(value="")
        self.auto_fast_ai = tk.BooleanVar(value=False)

        self.views: dict[str, tk.Frame] = {}
        self.mode_buttons: list[DfButton] = []
        self._mode_keys: list[str] = []
        self._category_vars: dict[str, tk.BooleanVar] = {}
        self._folder_scroll = None
        self._folder_list = None
        self._ext_chips = None
        self._ai_hint = None
        self._auto_check = None
        self._table_hint = None
        self._empty_frame = None
        self._result_banner = None
        self._result_detail = None
        self._tasks_button = None
        self._ai_button = None
        self._done_button = None
        self._import_button = None
        self._back_button = None
        self._add_files_button = None
        self.scan_button = None
        self.prev_button = None
        self.next_button = None

        self._build()
        self._render_all()
        if autostart:
            self.after_idle(self.start_scan)

    # ==================================================================
    # 公开接口（新手引导第 ③ 步直接调用）
    # ==================================================================
    def refresh_ai_consent(self) -> None:
        enabled = ai_allowed(self.config_path)
        changed = enabled != self.ai_allowed
        self.ai_allowed = enabled
        if not enabled and self.vm.mode == MODE_AI:
            if self.is_busy():
                self.stop_active_task()
            else:
                self.vm.set_mode(MODE_ALL, ai_enabled=False)
        if changed or self.vm.mode == MODE_AI:
            self._render_modes()
            self._render_auto_ai()
            self._render_table()
            self._sync_view()
            self._refresh_import_buttons()
            self._notify()

    def start_scan(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if self.is_busy():
            return
        roots = [path for path in self.vm.scan_dirs() if os.path.isdir(path)]
        if not roots:
            self._message(messagebox.showwarning, copy.WATCH_FOLDERS_UNAVAILABLE,
                          copy.WATCH_FOLDERS_REQUIRED)
            return
        mode = self.vm.mode
        if mode == MODE_AI:
            if not self.ai_allowed:
                self.refresh_ai_consent()
                self._message(messagebox.showinfo, copy.AI_DISABLED, copy.LIBRARY_AI_ENABLE_HINT)
                return
            if self._ai_notice_pending:
                # 只有用户本次显式切到「AI 帮我挑」才重复确认隐私说明；
                # 初始模式来自既有设置 / 引导选择，视为已经确认过。
                confirmed = self._message(
                    messagebox.askyesno,
                    copy.LIB_MODE_AI_CONFIRM_TITLE,
                    copy.LIB_MODE_AI_CONFIRM_MSG,
                )
                if not confirmed:
                    return
                self._ai_notice_pending = False
        allowed = set(self.vm.enabled_extensions)
        cfg = load_config(self.config_path)
        self._reset_result()
        self._reset_scan()
        doubao_exe = cfg.get("doubao_exe")

        def job(cancelled, emit):
            items, skipped = scan_new_documents(self.db, roots, cancelled)
            items = [item for item in items
                     if os.path.splitext(str(item.get("path") or ""))[1].lower() in allowed]
            emit("discovery", (items, skipped))
            if mode != MODE_AI or not items or cancelled():
                return items, skipped, None
            with self.quota.task("inventory", allowed=lambda: ai_allowed(self.config_path)) as usage:
                def progress(done, *rest):
                    usage.files = done
                    emit("progress", (done, *rest))

                def batch_done(batch, done):
                    usage.files = done
                    emit("batch", batch)

                classified = classify_candidates_with_ai(
                    items, doubao_exe, cancelled=cancelled,
                    on_batch=batch_done, on_progress=progress,
                    on_log=lambda line: emit("log", line),
                    on_grouped=lambda count: emit("grouped", count),
                )
            return items, skipped, classified

        self._start("scan", copy.LIBRARY_SCANNING, job)

    def start_import(self) -> None:
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        if self.is_busy():
            return
        checked = self.vm.checked_candidates()
        if not checked:
            self._refresh_import_buttons()
            return
        items = []
        for candidate in checked:
            raw = dict(self._raw.get(candidate.key, {}))
            raw.update(path=candidate.path, name=candidate.name, category=candidate.category)
            if candidate.ai_suggestion:
                raw["ai_suggestion"] = candidate.ai_suggestion
            items.append(raw)
        self._pending_paths = [candidate.path for candidate in checked]
        total = len(items)
        self._reset_result()

        def job(cancelled, emit):
            return import_documents(
                self.db, items, cancelled,
                on_progress=lambda done, _path: emit("import_progress", (done, total)),
            )

        self._start("import", copy.LIBRARY_IMPORTING, job)

    def stop_active_task(self) -> None:
        if self.stop is not None:
            self.stop.set()
            self._progress_text.set(copy.LIBRARY_STOPPING)
            self._status.set(copy.LIBRARY_STOPPING)

    def is_busy(self) -> bool:
        return self.stop is not None

    @property
    def busy(self) -> bool:
        return self.is_busy()

    @property
    def import_progress(self) -> tuple[int, int]:
        return getattr(self, "_import_progress", (0, 0))

    def has_folders(self) -> bool:
        return bool(self.vm.scan_dirs())

    def get_mode(self) -> str:
        return self.vm.mode

    def should_confirm_close(self) -> tuple[bool, str]:
        if self.is_busy():
            return False, ""
        count = len(self.vm.checked_paths)
        if count <= 0:
            return False, ""
        return True, copy.LIB_CLOSE_CONFIRM_FMT.format(count=count)

    def want_auto_fast_ai(self) -> bool:
        return bool(
            self.layout_mode == "compact"
            and self.ai_allowed
            and self.auto_fast_ai.get()
        )

    def imported_paths(self) -> list[str]:
        return list(self._imported)

    # 供外层窗口使用的附加只读信息 -------------------------------------
    def checked_count(self) -> int:
        return len(self.vm.checked_paths)

    def import_button_text(self) -> tuple[str, bool]:
        count = len(self.vm.checked_paths)
        if count <= 0:
            return copy.LIB_IMPORT_BTN_ZERO, False
        if self.vm.mode == MODE_ALL:
            return copy.LIB_IMPORT_ALL_BTN_FMT.format(count=count), True
        return copy.LIB_IMPORT_BTN_FMT.format(count=count), True

    def sync_roots(self) -> list[str]:
        return self.vm.watch_dirs() or self.vm.scan_dirs()

    def review_changes(self) -> None:
        """「查看并选择收录」：切到「我自己挑」后重新扫描，绝不自动入库。"""
        if self.is_busy():
            return
        self._choose_mode(MODE_MANUAL)
        self.start_scan()

    @property
    def last_summary(self):
        return self._summary

    @property
    def last_import_cancelled(self) -> bool:
        return self._last_import_cancelled

    # ==================================================================
    # 初始化辅助
    # ==================================================================
    def _normalize_mode(self, value) -> str:
        mode = LEGACY_MODES.get(str(value), str(value))
        if mode not in ALL_MODES:
            fallback = LEGACY_MODES.get(
                str(self.cfg.get("library_default_mode")), str(self.cfg.get("library_default_mode"))
            )
            mode = fallback if fallback in ALL_MODES else MODE_ALL
        if mode == MODE_AI and not self.ai_allowed:
            mode = MODE_ALL
        return mode

    def _seed_folders(self, roots):
        source = roots if roots is not None else self.cfg.get("watch_dirs") or []
        watch_keys = {_path_key(str(path)) for path in (self.cfg.get("watch_dirs") or []) if path}
        for path in source:
            if not path:
                continue
            key = _path_key(str(path))
            is_watch = True if roots is not None else ((key in watch_keys) or not watch_keys)
            self.vm.add_folder(str(path), is_watch=is_watch)

    def _store_config(self, **updates) -> bool:
        try:
            cfg = load_config(self.config_path)
            cfg.update(updates)
            save_config(self.config_path, cfg)
            self.cfg = cfg
            return True
        except OSError as exc:
            self._message(messagebox.showerror, copy.LIBRARY_SAVE_ROOTS_ERROR, str(exc))
            return False

    def _top(self):
        try:
            return self.winfo_toplevel()
        except tk.TclError:
            return self

    def _message(self, show, *args):
        try:
            return owned_message(self._top(), show, *args)
        except tk.TclError:
            return None

    def _notify(self) -> None:
        if callable(self.on_state_changed):
            self.on_state_changed()

    # ==================================================================
    # 布局
    # ==================================================================
    def _build(self):
        if self.layout_mode == "full":
            self._build_full()
        else:
            self._build_compact()

    def _build_full(self):
        columns = tk.Frame(self, bg=C["bg.page"])
        columns.pack(fill="both", expand=True)

        left = tk.Frame(columns, bg=C["bg.subtle"], width=S(300))
        left.pack(side="left", fill="y")
        left.pack_propagate(False)
        right = tk.Frame(columns, bg=C["bg.page"])
        right.pack(side="left", fill="both", expand=True, padx=(S(SPACE["l"]), 0))

        self.scan_button = DfButton(
            left, text=copy.LIB_SCAN_FOLDERS_BTN, variant="primary",
            command=self.start_scan, full_width=True,
        )
        self.scan_button.pack(side="bottom", fill="x", pady=(S(SPACE["m"]), 0))

        holder = tk.Frame(left, bg=C["bg.subtle"])
        holder.pack(fill="both", expand=True)
        self._build_folder_card(holder)
        self._build_type_card(holder)

        header = tk.Frame(right, bg=C["bg.page"])
        header.pack(fill="x")
        tk.Label(header, text=copy.LIB_MODE_LABEL, bg=C["bg.page"], fg=C["text.primary"],
                 font=font_tuple("section"), bd=0, padx=0, pady=0).pack(side="left",
                                                                       padx=(0, S(SPACE["m"])))
        mode_bar = tk.Frame(header, bg=C["bg.page"])
        mode_bar.pack(side="left")
        self._build_mode_buttons(mode_bar)

        self.view_host = tk.Frame(right, bg=C["bg.page"])
        self.view_host.pack(fill="both", expand=True, pady=(S(SPACE["m"]), 0))
        self._build_empty_view(self.view_host)
        self._build_stats_view(self.view_host)
        self._build_table_view(self.view_host)
        self._build_progress_view(self.view_host)
        self._build_result_view(self.view_host)

    def _build_compact(self):
        host = tk.Frame(self, bg=C["bg.page"])
        host.pack(fill="both", expand=True)
        self._build_setup_view(host)
        self._build_table_view(host)
        self._build_progress_view(host)
        self._build_result_view(host)

    # -- 左栏卡片 ------------------------------------------------------
    def _build_folder_card(self, parent):
        card = DfCard(parent)
        card.pack(fill="x", pady=(0, S(SPACE["s"])))
        inner = tk.Frame(card, bg=C["bg.surface"])
        inner.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["m"]))
        self._build_folder_section(inner, height=150)
        return card

    def _build_type_card(self, parent):
        card = DfCard(parent)
        card.pack(fill="x")
        inner = tk.Frame(card, bg=C["bg.surface"])
        inner.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["m"]))
        self._build_type_section(inner)
        return card

    def _build_folder_section(self, parent, *, height):
        tk.Label(parent, text=copy.LIB_FOLDERS_TITLE, bg=C["bg.surface"], fg=C["text.primary"],
                 font=font_tuple("section"), bd=0, padx=0, pady=0).pack(fill="x")
        self._folder_scroll = DfScrollFrame(parent)
        self._folder_scroll.configure(height=S(height))
        self._folder_scroll.pack_propagate(False)
        self._folder_scroll.grid_propagate(False)
        self._folder_scroll.pack(fill="x", pady=(S(SPACE["xs"]), 0))
        self._folder_list = self._folder_scroll.content
        add_button = DfButton(parent, text=copy.LIB_ADD_FOLDER_BTN, size="sm",
                              command=self._add_folder)
        add_button.pack(fill="x", pady=(S(SPACE["s"]), 0))
        tk.Label(parent, text=copy.LIB_WATCH_STAR_HINT, bg=C["bg.surface"], fg=C["text.tertiary"],
                 font=font_tuple("caption"), anchor="w", justify="left",
                 wraplength=S(250), bd=0, padx=0, pady=0).pack(fill="x",
                                                                pady=(S(SPACE["xs"]), 0))

    def _build_type_section(self, parent, *, columns=2):
        tk.Label(parent, text=copy.LIB_FILE_TYPES_TITLE, bg=C["bg.surface"], fg=C["text.primary"],
                 font=font_tuple("section"), bd=0, padx=0, pady=0).pack(fill="x")
        row = tk.Frame(parent, bg=C["bg.surface"])
        row.pack(fill="x", pady=(S(SPACE["xs"]), 0))
        for index, (key, label) in enumerate(CATEGORY_LABELS):
            var = tk.BooleanVar(value=key in self.vm.categories)
            check = ttk.Checkbutton(
                row, text=label, variable=var, style="Df.TCheckbutton",
                command=lambda k=key, v=var: self._toggle_category(k, v),
            )
            check.grid(row=index // columns, column=index % columns, sticky="w",
                       padx=(0, S(SPACE["m"])), pady=(0, S(SPACE["xs"])))
            self._category_vars[key] = var
        self._ext_chips = tk.Frame(parent, bg=C["bg.surface"])
        self._ext_chips.pack(fill="x", pady=(S(SPACE["xs"]), 0))
        DfButton(parent, text=copy.LIB_ADD_EXT_BTN, size="sm", variant="link",
                 command=self._add_extension).pack(anchor="w", pady=(S(SPACE["xs"]), 0))

    def _build_mode_buttons(self, parent):
        for mode, label in (
            (MODE_ALL, copy.LIB_MODE_ALL),
            (MODE_AI, copy.LIB_MODE_AI),
            (MODE_MANUAL, copy.LIB_MODE_MANUAL),
        ):
            button = DfButton(parent, text=label, size="sm", variant="secondary",
                              command=lambda m=mode: self._choose_mode(m))
            button.pack(side="left", padx=(0, S(SPACE["xs"])))
            self.mode_buttons.append(button)
            self._mode_keys.append(mode)
        self._ai_hint = tk.Label(parent, text=copy.LIB_MODE_AI_DISABLED_HINT,
                                 bg=parent.cget("bg"), fg=C["text.tertiary"],
                                 font=font_tuple("caption"), bd=0, padx=0, pady=0)
        self._ai_hint.pack(side="left", padx=(S(SPACE["s"]), 0))

    # -- 视图 ----------------------------------------------------------
    def _build_setup_view(self, host):
        scroll = DfScrollFrame(host)
        card = DfCard(scroll.content)
        card.pack(fill="both", expand=True)
        inner = tk.Frame(card, bg=C["bg.surface"])
        inner.pack(fill="both", expand=True, padx=S(SPACE["m"]), pady=S(SPACE["m"]))
        self._build_folder_section(inner, height=120)
        separator = tk.Frame(inner, bg=C["border.default"], height=S(1))
        separator.pack(fill="x", pady=S(SPACE["s"]))
        self._build_type_section(inner, columns=4)
        separator = tk.Frame(inner, bg=C["border.default"], height=S(1))
        separator.pack(fill="x", pady=S(SPACE["s"]))
        tk.Label(inner, text=copy.LIB_MODE_LABEL, bg=C["bg.surface"], fg=C["text.primary"],
                 font=font_tuple("section"), bd=0, padx=0, pady=0).pack(fill="x")
        mode_bar = tk.Frame(inner, bg=C["bg.surface"])
        mode_bar.pack(fill="x", pady=(S(SPACE["xs"]), 0))
        self._build_mode_buttons(mode_bar)
        self._auto_check = ttk.Checkbutton(
            inner, text=copy.WIZARD_AUTO_FAST_AI, variable=self.auto_fast_ai,
            style="Df.TCheckbutton",
        )
        self.scan_button = DfButton(
            inner, text=copy.LIB_SCAN_FOLDERS_BTN, variant="primary",
            command=self.start_scan, full_width=True,
        )
        self.scan_button.pack(fill="x", pady=(S(SPACE["s"]), 0))
        self.views["setup"] = scroll

    def _build_empty_view(self, host):
        frame = tk.Frame(host, bg=C["bg.page"])
        self._empty_frame = frame
        self.views["empty"] = frame
        self._render_empty()

    def _render_empty(self):
        if self._empty_frame is None:
            return
        for child in self._empty_frame.winfo_children():
            child.destroy()
        actions = [(copy.ADD_OTHER_FILES, self._add_files)] if self.vm.mode == MODE_MANUAL else None
        DfEmptyState(
            self._empty_frame, "folder", copy.LIB_EMPTY_CANDIDATES,
            copy.LIBRARY_SCAN_START_HINT, actions=actions,
        ).pack(fill="both", expand=True)

    def _build_stats_view(self, host):
        frame = tk.Frame(host, bg=C["bg.page"])
        card = DfCard(frame)
        card.pack(fill="x", padx=S(SPACE["s"]), pady=S(SPACE["s"]))
        inner = tk.Frame(card, bg=C["bg.surface"])
        inner.pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["l"]))
        tk.Label(inner, textvariable=self._stats_title, bg=C["bg.surface"],
                 fg=C["text.primary"], font=font_tuple("display"), anchor="w",
                 bd=0, padx=0, pady=0).pack(fill="x")
        tk.Label(inner, textvariable=self._stats_dist, bg=C["bg.surface"],
                 fg=C["text.secondary"], font=font_tuple("body"), anchor="w",
                 justify="left", wraplength=S(540), bd=0, padx=0, pady=0).pack(
            fill="x", pady=(S(SPACE["s"]), 0))
        tk.Label(inner, textvariable=self._stats_skipped, bg=C["bg.surface"],
                 fg=C["text.tertiary"], font=font_tuple("caption"), anchor="w",
                 justify="left", wraplength=S(540), bd=0, padx=0, pady=0).pack(
            fill="x", pady=(S(SPACE["xs"]), 0))
        self.views["stats"] = frame

    def _build_table_view(self, host):
        frame = tk.Frame(host, bg=C["bg.page"])
        top = tk.Frame(frame, bg=C["bg.page"])
        top.pack(fill="x")
        if self.layout_mode == "compact":
            self._back_button = DfButton(
                top, text=copy.WIZARD_BACK_ARROW, size="sm", variant="ghost",
                command=self._back_to_setup,
            )
            self._back_button.pack(side="left")
        self._add_files_button = DfButton(
            top, text=copy.ADD_OTHER_FILES, size="sm", variant="secondary",
            command=self._add_files,
        )
        self._add_files_button.pack(side="left", padx=(S(SPACE["s"]), 0))
        tk.Label(top, textvariable=self._status, bg=C["bg.page"], fg=C["text.secondary"],
                 font=font_tuple("caption"), anchor="e", justify="right",
                 wraplength=S(420), bd=0, padx=0, pady=0).pack(side="right")

        card = DfCard(frame)
        card.pack(fill="both", expand=True, pady=(S(SPACE["s"]), 0))
        inner = tk.Frame(card, bg=C["bg.surface"])
        inner.pack(fill="both", expand=True)
        inner.columnconfigure(0, weight=1)
        inner.rowconfigure(0, weight=1)

        columns = ("check", "name", "type", "folder", "ai")
        self.tree = ttk.Treeview(
            inner, columns=columns, show="headings", style="Df.Treeview",
            selectmode="none", height=8,
        )
        specs = (
            ("check", "☐▾", 44, 36, False, "center"),
            ("name", copy.FILE_NAME, 240, 140, True, "w"),
            ("type", copy.FILE_TYPE, 70, 56, False, "center"),
            ("folder", copy.LIB_COL_FOLDER, 260, 120, True, "w"),
            ("ai", copy.LIB_COL_AI_ADVICE, 150, 90, False, "w"),
        )
        for column, heading, width, min_width, stretch, anchor in specs:
            self.tree.heading(column, text=heading, anchor=anchor)
            self.tree.column(column, width=S(width), minwidth=S(min_width),
                             stretch=stretch, anchor=anchor)
        self.tree.heading("check", text="☐▾", command=self._open_check_menu)
        self.tree.tag_configure("plain", background=C["bg.surface"])
        self.tree.tag_configure("checked", background=C["bg.checkedRow"])
        yscroll = ttk.Scrollbar(inner, style="Df.Vertical.TScrollbar", orient="vertical",
                                command=self.tree.yview)
        self.tree.configure(yscrollcommand=yscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<Button-1>", self._table_click)
        self.tree.bind("<space>", self._table_space)

        self._table_hint = tk.Label(
            inner, text=copy.LIB_EMPTY_NO_NEW, bg=C["bg.surface"], fg=C["text.tertiary"],
            font=font_tuple("body"), bd=0, padx=0, pady=0,
        )

        bottom = tk.Frame(inner, bg=C["bg.surface"])
        bottom.grid(row=1, column=0, columnspan=2, sticky="ew",
                    padx=S(SPACE["s"]), pady=S(SPACE["s"]))
        tk.Label(bottom, textvariable=self._checked_summary, bg=C["bg.surface"],
                 fg=C["text.secondary"], font=font_tuple("caption"), anchor="w",
                 bd=0, padx=0, pady=0).pack(side="left")
        if self.layout_mode == "compact":
            self._import_button = DfButton(bottom, text=copy.LIB_IMPORT_BTN_ZERO,
                                           variant="primary", size="sm",
                                           command=self.start_import)
        pager = tk.Frame(bottom, bg=C["bg.surface"])
        self.prev_button = DfButton(pager, text=copy.LIB_PREV_PAGE, size="sm",
                                    command=lambda: self._page(-1))
        self.prev_button.pack(side="left")
        tk.Label(pager, textvariable=self._page_info, bg=C["bg.surface"],
                 fg=C["text.secondary"], font=font_tuple("caption"), bd=0, padx=S(SPACE["s"]),
                 pady=0).pack(side="left")
        self.next_button = DfButton(pager, text=copy.LIB_NEXT_PAGE, size="sm",
                                    command=lambda: self._page(1))
        self.next_button.pack(side="left")
        pager.pack(side="right")
        if self._import_button is not None:
            self._import_button.pack(side="right", padx=(0, S(SPACE["m"])))

        self.views["table"] = frame

    def _build_progress_view(self, host):
        frame = tk.Frame(host, bg=C["bg.page"])
        card = DfCard(frame)
        card.pack(fill="x", padx=S(SPACE["s"]), pady=S(SPACE["l"]))
        inner = tk.Frame(card, bg=C["bg.surface"])
        inner.pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["l"]))
        tk.Label(inner, textvariable=self._progress_text, bg=C["bg.surface"],
                 fg=C["text.primary"], font=font_tuple("body"), anchor="w", justify="left",
                 wraplength=S(560), bd=0, padx=0, pady=0).pack(fill="x")
        self.progress_bar = DfProgress(inner)
        self.progress_bar.pack(fill="x", pady=(S(SPACE["m"]), S(SPACE["s"])))
        controls = tk.Frame(inner, bg=C["bg.surface"])
        controls.pack(fill="x")
        DfButton(controls, text=copy.TASK_STOP_BTN, size="sm",
                 command=self.stop_active_task).pack(side="right")
        tk.Label(inner, textvariable=self._status, bg=C["bg.surface"],
                 fg=C["text.tertiary"], font=font_tuple("caption"), anchor="w", justify="left",
                 wraplength=S(560), bd=0, padx=0, pady=0).pack(fill="x",
                                                                pady=(S(SPACE["s"]), 0))
        self.views["progress"] = frame

    def _build_result_view(self, host):
        frame = tk.Frame(host, bg=C["bg.page"])
        card = DfCard(frame)
        card.pack(fill="x", padx=S(SPACE["s"]), pady=S(SPACE["l"]))
        inner = tk.Frame(card, bg=C["bg.surface"])
        inner.pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["l"]))
        self._result_banner = DfBanner(
            inner, copy.LIB_RESULT_BANNER_FMT.format(added=0), kind="success",
        )
        self._result_banner.pack(fill="x")
        self._result_detail = tk.Label(
            inner, text="", bg=C["bg.surface"], fg=C["text.secondary"],
            font=font_tuple("body"), anchor="w", justify="left", wraplength=S(540),
            bd=0, padx=0, pady=0,
        )
        self._result_detail.pack(fill="x", pady=(S(SPACE["s"]), 0))
        actions = tk.Frame(inner, bg=C["bg.surface"])
        actions.pack(fill="x", pady=(S(SPACE["m"]), 0))
        self._done_button = DfButton(actions, text=copy.LIB_RESULT_DONE, size="sm",
                                     command=self._finish_result)
        self._done_button.pack(side="right")
        self._ai_button = DfButton(actions, text=copy.LIB_RESULT_AI_ORGANIZE, size="sm",
                                   variant="ai", command=self._organize_with_ai)
        self._ai_button.pack(side="right", padx=(0, S(SPACE["s"])))
        if callable(self.on_open_tasks):
            self._tasks_button = DfButton(actions, text=copy.LIB_RESULT_VIEW_TASKS, size="sm",
                                          variant="link", command=self.on_open_tasks)
            self._tasks_button.pack(side="left")
        self.views["result"] = frame

    # ==================================================================
    # 渲染
    # ==================================================================
    def _render_all(self):
        self._render_folders()
        self._render_types()
        self._render_modes()
        self._render_auto_ai()
        self._render_empty()
        self._render_table()
        self._render_stats()
        self._sync_view()
        self._refresh_import_buttons()
        self._notify()

    def _render_folders(self):
        if self._folder_list is None:
            return
        for child in self._folder_list.winfo_children():
            child.destroy()
        idle = not self.is_busy()
        for entry in self.vm.folders():
            row = tk.Frame(self._folder_list, bg=C["bg.surface"])
            row.pack(fill="x", pady=(0, S(SPACE["xs"])))
            star = DfButton(
                row, text=copy.LIB_WATCH_STAR_ON if entry.is_watch else copy.LIB_WATCH_STAR_OFF,
                size="sm", variant="ghost", min_width=26,
                command=lambda path=entry.path: self._toggle_watch(path),
            )
            star.pack(side="left", padx=(0, S(SPACE["xs"])))
            star.set_enabled(idle)
            texts = tk.Frame(row, bg=C["bg.surface"])
            texts.pack(side="left", fill="x", expand=True)
            name = os.path.basename(entry.path.rstrip("\\/")) or entry.path
            tk.Label(texts, text=name, bg=C["bg.surface"], fg=C["text.primary"],
                     font=font_tuple("bodyStrong"), anchor="w", bd=0, padx=0, pady=0).pack(fill="x")
            tk.Label(texts, text=_shorten(entry.path, 30), bg=C["bg.surface"],
                     fg=C["text.tertiary"], font=font_tuple("caption"), anchor="w",
                     bd=0, padx=0, pady=0).pack(fill="x")
            remove = DfButton(row, text=copy.LIB_REMOVE_FOLDER_BTN, size="sm", variant="link",
                              command=lambda path=entry.path: self._remove_folder(path))
            remove.pack(side="right")
            remove.set_enabled(idle)

    def _render_types(self):
        for key, var in self._category_vars.items():
            var.set(key in self.vm.categories)
        if self._ext_chips is None:
            return
        for child in self._ext_chips.winfo_children():
            child.destroy()
        for ext in self.vm.custom_extensions:
            chip = DfChip(self._ext_chips, text=ext, removable=True,
                          command=lambda value=ext: self._remove_extension(value))
            chip.pack(side="left", padx=(0, S(SPACE["xs"])), pady=(0, S(SPACE["xs"])))

    def _render_modes(self):
        idle = not self.is_busy()
        for button, mode in zip(self.mode_buttons, self._mode_keys):
            button.variant = "primary" if self.vm.mode == mode else "secondary"
            allowed = idle and (mode != MODE_AI or self.ai_allowed)
            button.set_enabled(allowed)
            button.redraw()
        if self._ai_hint is not None:
            if self.ai_allowed:
                self._ai_hint.pack_forget()
            elif not self._ai_hint.winfo_manager():
                self._ai_hint.pack(side="left", padx=(S(SPACE["s"]), 0))

    def _render_auto_ai(self):
        if self._auto_check is None:
            return
        if self.ai_allowed:
            if not self._auto_check.winfo_manager():
                self._auto_check.pack(fill="x", pady=(S(SPACE["s"]), 0),
                                      before=self.scan_button)
        else:
            self.auto_fast_ai.set(False)
            if self._auto_check.winfo_manager():
                self._auto_check.pack_forget()

    def _render_stats(self):
        counts = self.vm.category_counts()
        total = sum(counts.values())
        self._stats_title.set(copy.LIB_ALL_STATS_TITLE_FMT.format(total=total))
        parts = [f"{label} {counts.get(key, 0)}" for key, label in CATEGORY_LABELS]
        if counts.get("other"):
            parts.append(f"{copy.OTHER_TYPE} {counts.get('other', 0)}")
        self._stats_dist.set(" · ".join(parts))
        if total <= 0 and self.vm.skipped_existing <= 0:
            self._stats_skipped.set(copy.LIB_EMPTY_NO_NEW)
        else:
            self._stats_skipped.set(
                copy.LIB_ALL_STATS_SKIPPED_FMT.format(skipped=self.vm.skipped_existing)
            )

    def _render_table(self):
        if not hasattr(self, "tree"):
            return
        show_ai = self.vm.mode == MODE_AI
        self.tree.configure(displaycolumns=("check", "name", "type", "folder", "ai")
                            if show_ai else ("check", "name", "type", "folder"))
        show_add = self.vm.mode == MODE_MANUAL
        if show_add and not self._add_files_button.winfo_manager():
            self._add_files_button.pack(side="left", padx=(S(SPACE["s"]), 0))
        elif not show_add and self._add_files_button.winfo_manager():
            self._add_files_button.pack_forget()
        page = self.vm.get_page()
        self.tree.delete(*self.tree.get_children())
        for candidate in page.entries:
            checked = candidate.key in self.vm.checked_paths
            values = (
                copy.CHECKED_MARK if checked else copy.UNCHECKED_MARK,
                candidate.name,
                TYPE_LABELS.get(candidate.category, copy.OTHER_TYPE),
                _shorten(os.path.dirname(candidate.path), 48),
                AI_LABELS.get(candidate.ai_suggestion, ""),
            )
            self.tree.insert("", "end", iid=candidate.key, values=values,
                             tags=("checked" if checked else "plain",))
        if page.total_count <= 0 and self.vm.scanned:
            self._table_hint.place(relx=.5, rely=.4, anchor="center")
        else:
            self._table_hint.place_forget()
        self._update_pager(page)

    def _update_pager(self, page=None):
        page = page or self.vm.get_page()
        self._checked_summary.set(
            copy.LIB_CHECKED_SUMMARY_FMT.format(checked=page.checked_count, total=page.total_count)
        )
        self._page_info.set(
            copy.LIB_PAGE_INFO_FMT.format(page=page.page_index, pages=page.total_pages)
        )
        idle = not self.is_busy()
        if self.prev_button is not None:
            self.prev_button.set_enabled(idle and page.has_previous)
        if self.next_button is not None:
            self.next_button.set_enabled(idle and page.has_next)

    def _sync_view(self):
        if self.stop is not None:
            name = "progress"
        elif self._show_result and self._summary is not None:
            name = "result"
        elif not self.vm.scanned:
            name = "setup" if self.layout_mode == "compact" else "empty"
        elif self.layout_mode == "compact":
            # 紧凑模式只有一栏，扫描结果统一用候选表呈现（含「全部收录」）。
            name = "table"
        elif self.vm.mode == MODE_ALL:
            name = "stats"
        else:
            name = "table"
        self._activate(name)

    def _activate(self, name):
        for key, frame in self.views.items():
            if not frame.winfo_exists():
                continue
            if key == name:
                if not frame.winfo_manager():
                    frame.pack(fill="both", expand=True)
            elif frame.winfo_manager():
                frame.pack_forget()

    def _refresh_import_buttons(self):
        if self.scan_button is not None:
            self.scan_button.set_enabled(not self.is_busy())
        if self._import_button is not None:
            text, enabled = self.import_button_text()
            self._import_button.configure(text=text)
            self._import_button.set_enabled(enabled and not self.is_busy())

    # ==================================================================
    # 文件夹 / 类型 / 模式
    # ==================================================================
    def _toggle_watch(self, path):
        if self.is_busy():
            return
        state = self.vm.toggle_watch(path)
        self._store_config(watch_dirs=self.vm.watch_dirs())
        self._render_folders()
        self._notify()
        DfToast.show(self, copy.LIB_WATCH_ON_TOAST if state else copy.LIB_WATCH_OFF_TOAST)

    def _add_folder(self):
        if self.is_busy():
            return
        path = filedialog.askdirectory(parent=self._top(), mustexist=True,
                                       title=copy.CHOOSE_FOLDERS)
        if not path:
            return
        if self.vm.add_folder(path, is_watch=True):
            self._store_config(watch_dirs=self.vm.watch_dirs())
            self._reset_scan()
            self._render_all()

    def _remove_folder(self, path):
        if self.is_busy():
            return
        if self.vm.remove_folder(path):
            self._store_config(watch_dirs=self.vm.watch_dirs())
            self._reset_scan()
            self._render_all()

    def _toggle_category(self, category, var):
        if self.is_busy():
            var.set(category in self.vm.categories)
            return
        enabled = self.vm.toggle_category(category)
        var.set(enabled)
        categories = [key for key, _label in CATEGORY_LABELS if key in self.vm.categories]
        self._store_config(library_categories=categories)
        self._reset_scan()
        self._render_all()

    def _add_extension(self):
        if self.is_busy():
            return
        text = simpledialog.askstring(copy.LIB_ADD_EXT_TITLE, copy.LIB_ADD_EXT_PROMPT,
                                      parent=self._top())
        if text is None:
            return
        ext = self.vm.add_custom_extension(text)
        if not ext:
            self._message(messagebox.showwarning, copy.LIB_ADD_EXT_TITLE, copy.LIB_ADD_EXT_INVALID)
            return
        self._store_config(library_custom_extensions=list(self.vm.custom_extensions))
        self._reset_scan()
        self._render_all()

    def _remove_extension(self, ext):
        if self.is_busy():
            return
        if ext in self.vm.custom_extensions:
            self.vm.custom_extensions.remove(ext)
            self._store_config(library_custom_extensions=list(self.vm.custom_extensions))
            self._reset_scan()
            self._render_all()

    def _choose_mode(self, mode):
        if self.is_busy():
            return
        if mode == self.vm.mode:
            if mode == MODE_AI:
                self._ai_notice_pending = True
            return
        ok, _reason = self.vm.is_mode_enabled(mode, ai_enabled=self.ai_allowed)
        if not ok:
            self._message(messagebox.showinfo, copy.AI_DISABLED, copy.LIBRARY_AI_ENABLE_HINT)
            return
        self.vm.set_mode(mode, ai_enabled=self.ai_allowed)
        self._ai_notice_pending = mode == MODE_AI
        self._store_config(library_default_mode=mode)
        self._reset_result()
        self._render_all()

    def _back_to_setup(self):
        if self.is_busy():
            return
        self._reset_scan()
        self._render_all()

    # ==================================================================
    # 候选表交互
    # ==================================================================
    def _open_check_menu(self):
        menu = flat_menu(self)
        total = self.vm.get_page().total_count
        menu.add_command(label=copy.LIB_CHECK_MENU_PAGE,
                         command=lambda: self._check_action("page"))
        menu.add_command(label=copy.LIB_CHECK_MENU_ALL_FMT.format(total=total),
                         command=lambda: self._check_action("all"))
        if self.vm.mode == MODE_AI:
            menu.add_command(label=copy.LIB_CHECK_MENU_AI,
                             command=lambda: self._check_action("ai"))
        menu.add_separator()
        menu.add_command(label=copy.LIB_CHECK_MENU_CLEAR,
                         command=lambda: self._check_action("clear"))
        x = self.tree.winfo_rootx()
        y = self.tree.winfo_rooty() + S(SIZES["row.height"])
        menu.post(x, y)
        menu.bind("<Unmap>", lambda event: menu.after_idle(menu.destroy))

    def _check_action(self, action):
        if self.is_busy():
            return
        if action == "page":
            self.vm.check_current_page()
        elif action == "all":
            self.vm.check_all()
        elif action == "ai":
            self.vm.check_ai_recommended()
        else:
            self.vm.clear_checked()
        self._render_table()
        self._refresh_import_buttons()
        self._notify()

    def _table_click(self, event):
        if self.is_busy():
            return None
        if (self.tree.identify_region(event.x, event.y) == "cell"
                and self.tree.identify_column(event.x) == "#1"):
            key = self.tree.identify_row(event.y)
            if key:
                self._toggle_row(key)
            return "break"
        return None

    def _table_space(self, _event):
        key = self.tree.focus()
        if key:
            self._toggle_row(key)
        return "break"

    def _toggle_row(self, key):
        if self.is_busy():
            return
        self.vm.toggle_check(key)
        checked = key in self.vm.checked_paths
        self.tree.set(key, "check", copy.CHECKED_MARK if checked else copy.UNCHECKED_MARK)
        self.tree.item(key, tags=("checked" if checked else "plain",))
        self._update_pager()
        self._refresh_import_buttons()
        self._notify()

    def _page(self, delta):
        if self.is_busy():
            return
        if delta > 0:
            self.vm.next_page()
        else:
            self.vm.previous_page()
        self._render_table()

    def _add_files(self):
        if self.is_busy():
            return
        paths = filedialog.askopenfilenames(
            parent=self._top(), title=copy.CHOOSE_FILES_TO_IMPORT,
            filetypes=[*WORK_FILETYPES, (copy.ALL_FILES, "*.*")],
        )
        if not paths:
            return
        indexed = self.db.indexed_keys()
        ignored = 0
        fresh: list[dict] = []
        for path in paths:
            key = _path_key(path)
            if key in indexed:
                ignored += 1
                continue
            if key in self._raw:
                fresh.append(self._raw[key])
                continue
            raw = dict(path=os.path.abspath(path), name=os.path.basename(path),
                       category=classify_path(path))
            self._raw[key] = raw
            fresh.append(raw)
        self._status.set(copy.LIBRARY_MANUAL_ADD_REPORT.format(ignored=ignored))
        if fresh:
            previous = set(self.vm.checked_paths)
            combined = list(self._raw.values())
            self.vm.load_candidates(combined, skipped_existing=self.vm.skipped_existing)
            self.vm.clear_checked()
            for raw in combined:
                key = _path_key(raw["path"])
                if key in previous or raw in fresh:
                    self.vm.toggle_check(raw["path"])
            self._render_all()

    # ==================================================================
    # 扫描 / 收录任务
    # ==================================================================
    def _start(self, phase, title, job):
        stop = self.stop = threading.Event()
        self._phase = phase
        self._progress_text.set(title)
        self._status.set("")
        self.progress_bar.set_value(0, 0)
        if phase == "scan":
            self.progress_bar.start_indeterminate()
        self._show_result = False
        self._render_modes()
        self._render_folders()
        self._sync_view()
        self._refresh_import_buttons()
        self._notify()

        def worker():
            try:
                payload = job(stop.is_set, lambda kind, data: self.events.put((kind, data)))
            except Exception as exc:  # noqa: BLE001 - surfaced through the UI
                self.events.put(("error", str(exc)))
            else:
                self.events.put(("done", payload))

        threading.Thread(target=worker, daemon=True).start()
        self.after(60, self._poll, phase)

    def _poll(self, phase):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        for _ in range(80):
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                self.after(60, self._poll, phase)
                return
            if kind == "discovery":
                self._on_discovery(payload)
            elif kind == "progress":
                self._on_progress(payload)
            elif kind == "import_progress":
                self._on_progress(payload)
            elif kind == "batch":
                self._on_batch(payload)
            elif kind == "log":
                self._status.set(str(payload))
            elif kind == "grouped":
                if payload:
                    self._progress_text.set(
                        f"{copy.LIBRARY_CLASSIFYING} 已跳过 {payload} 个重复文件。"
                    )
            else:
                stop = self.stop
                cancelled = bool(stop and stop.is_set())
                self.stop = None
                self.progress_bar.stop()
                if kind == "error":
                    self._end_task_error(phase, str(payload))
                elif phase == "import":
                    self._finish_import(payload, cancelled)
                else:
                    self._finish_scan(None if cancelled else payload, cancelled)
                return
        self.after(60, self._poll, phase)

    def _on_discovery(self, payload):
        items, skipped = payload
        found = len(items)
        self._import_progress = (0, found)
        self._raw = {_path_key(item["path"]): dict(item) for item in items}
        self.vm.load_candidates(items, skipped_existing=skipped)
        self.progress_bar.stop()
        self.progress_bar.set_value(0, max(1, found))
        self._progress_text.set(
            copy.LIBRARY_DISCOVERED.format(discovered=found, skipped=skipped)
        )
        if self.vm.mode == MODE_AI and found:
            self._progress_text.set(copy.LIBRARY_CLASSIFYING)

    def _on_progress(self, payload):
        done, total = payload[0], payload[1] if len(payload) > 1 else None
        self._import_progress = (int(done or 0), int(total or 0))
        self.progress_bar.set_value(done, total)

    def _on_batch(self, batch):
        self.vm.apply_ai_batch(batch)
        for section in ("work_confirmed", "need_review", "ignored"):
            for entry in batch.get(section) or ():
                path = entry.get("path") if isinstance(entry, dict) else None
                if not path:
                    continue
                key = _path_key(str(path))
                if key in self._raw:
                    merged = dict(self._raw[key])
                    merged.update(entry)
                    self._raw[key] = merged

    def _finish_scan(self, payload, cancelled):
        if payload is not None:
            _items, _skipped, classified = payload
            errors = (classified or {}).get("errors") or []
            if errors:
                self._message(messagebox.showwarning, copy.LIBRARY_CLASSIFICATION_PARTIAL_ERROR,
                              "\n\n".join(errors))
        if cancelled and self.vm.mode != MODE_ALL:
            self._status.set(copy.LIBRARY_SCAN_STOPPED)
        self._show_result = False
        self._render_all()
        if self.vm.mode == MODE_AI and callable(self.on_quota):
            self.on_quota()
        if self.from_onboarding and not cancelled and self.vm.mode == MODE_ALL:
            if self.vm.checked_paths:
                self.start_import()
            elif callable(self.on_complete):
                summary = self.vm.build_import_summary(
                    dict(added=0, skipped=self.vm.skipped_existing, failed=[])
                )
                self._summary = summary
                self.on_complete(summary)

    def _end_task_error(self, phase, message):
        text = copy.AI_RATE_LIMIT if message.startswith(RATE_LIMIT_MESSAGE) else copy.LIBRARY_ACTION_ERROR_HINT
        self._status.set(text)
        self._render_all()
        title = copy.LIBRARY_AI_SCAN_ERROR if phase == "scan" else copy.ACTION_ERROR
        detail = copy.AI_RATE_LIMIT if message.startswith(RATE_LIMIT_MESSAGE) else message
        self._message(messagebox.showerror, title, detail)

    def _finish_import(self, result, cancelled):
        result = result or dict(added=0, skipped=0, failed=[])
        failed = list(result.get("failed") or ())
        summary = self.vm.build_import_summary(result)
        failed_keys = {_path_key(str(path)) for path in failed}
        self._imported = ([] if cancelled else
                          [path for path in self._pending_paths
                           if _path_key(path) not in failed_keys])
        self._summary = summary
        self._last_import_cancelled = bool(cancelled)
        self._show_result = True

        banner = copy.LIB_RESULT_BANNER_FMT.format(added=summary.added)
        if cancelled:
            banner = copy.LIBRARY_IMPORT_STOPPED.splitlines()[0] + " " + banner
        self._result_banner.set_text(banner)
        self._result_detail.configure(text=copy.LIB_RESULT_DETAIL_FMT.format(
            skipped=summary.skipped, empty=summary.empty, unreadable=summary.read_failed,
        ))
        show_ai = self.ai_allowed and callable(self.on_ai_organize) and bool(self._imported)
        if show_ai:
            if not self._ai_button.winfo_manager():
                self._ai_button.pack(side="right", padx=(0, S(SPACE["s"])),
                                     before=self._done_button)
        elif self._ai_button.winfo_manager():
            self._ai_button.pack_forget()

        self._status.set(summary.report_text if summary.report_text else banner)
        self.vm.load_candidates([], skipped_existing=0)
        self.vm.clear_checked()
        self._raw.clear()
        self._render_all()

        if failed:
            note = "\n".join(failed[:15])
            if len(failed) > 15:
                note += copy.LIBRARY_MORE_ERRORS.format(count=len(failed) - 15)
            self._message(messagebox.showwarning, copy.LIBRARY_IMPORT_RESULT, note)

        if callable(self.on_import):
            self.on_import()
        if callable(self.on_complete) and not cancelled:
            self.on_complete(summary)

    def _organize_with_ai(self):
        if callable(self.on_ai_organize) and self._imported:
            self.on_ai_organize(list(self._imported))

    def _finish_result(self):
        self._show_result = False
        self._summary = None
        self._imported = []
        self._reset_scan()
        self._render_all()

    def _reset_scan(self):
        self.vm.load_candidates([], skipped_existing=0)
        self.vm.clear_checked()
        self.vm.scanned = False
        self.vm.page = 1
        self._raw.clear()

    def _reset_result(self):
        self._show_result = False
        self._summary = None
        self._imported = []

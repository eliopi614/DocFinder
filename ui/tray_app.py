"""DocFinder V3.0 main window and native Windows tray (handbook 4.1 / 4.6 / 4.7)."""

from __future__ import annotations

from collections import deque
from datetime import datetime
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Dict, Iterable, List, Optional
import webbrowser

from core.ai_client import DEFAULT_DOUBAO_EXE, DoubaoError, RATE_LIMIT_MESSAGE
from core.config import ai_allowed, get_app_dir, get_data_dir, load_config, save_config
from core.db import _path_key
from core.file_removal import remove_selected
from core.quota import QuotaTracker
from ui import copy_text as copy
from ui.app_icon import apply_window_icon
from ui.delete_dialog import DeleteConfirmDialog, DeleteDecision
from ui.dialog_focus import owned_message, refocus
from ui.kit.date_picker import DfDateRangePicker
from ui.kit.dialogs import DfConfirmSheet
from ui.kit.dpi import center_window, set_window_size, sync_scale
from ui.kit.feedback import DfBanner, DfEmptyState, DfToast
from ui.kit.style import apply_v3_style
from ui.kit.table import DfTable, TableRow, flat_menu
from ui.kit.widgets import (
    DfButton,
    DfCard,
    DfChip,
    DfHelpTip,
    DfSearchBox,
    DfSegmented,
)
from ui.library_dialog import LibraryDialog, front_dialog
from ui.main_window.ai_confirm import (
    AIConfirmDialog,
    AIPrivacyDialog,
    CheckedListDialog,
)
from ui.main_window.detail_panel import DetailPanel, _format_size
from ui.task_center import TaskCenterDrawer
from ui.theme import COLORS as C, S, SIZES, SPACE, STATUS_PILLS, font_tuple
from ui.viewmodels.ai_planner import AIPlan, build_ai_plan
from ui.viewmodels.failure_vm import (
    CAT_READ_FAILED,
    FailureItem,
    classify_failure,
)
from ui.viewmodels.selection import SelectionViewModel, VISIBLE_LIMIT
from ui.viewmodels.status_map import (
    format_display_name,
    map_file_status,
    resolve_doc_type_family,
)
from ui.viewmodels.task_vm import TaskCenterViewModel, TaskRecord, TaskState

_CREDITS_NOTICE = copy.CREDITS_NOTICE
_AI_NAMES = {
    "coarse": copy.AI_FAST_NAME,
    "fine": copy.AI_FINE_NAME,
    "direct": copy.AI_DEEP_NAME,
}
_TYPE_TEXT = dict(copy.TYPE_CHIPS)
_STATUS_CODES = [code for code, _label in copy.FILTER_STATUS_OPTIONS]
_STATUS_LABELS = [label for _code, label in copy.FILTER_STATUS_OPTIONS]
_SORT_CODES = [code for code, _label in copy.SORT_OPTIONS]
_SORT_LABELS = [label for _code, label in copy.SORT_OPTIONS]
_GITHUB_URL = "https://github.com/eliopi614/DocFinder"


def _default_db_path() -> str:
    return os.path.join(get_data_dir(), "docfinder.db")


def _as_list(value) -> List[str]:
    if not value:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value if str(v).strip()]
    if isinstance(value, str):
        return [p for p in value.replace(";", ",").split(",") if p.strip()]
    return [str(value)]


def _format_short_mtime(mtime: float) -> str:
    if not mtime:
        return "—"
    try:
        dt = datetime.fromtimestamp(float(mtime))
    except (OSError, ValueError, OverflowError):
        return "—"
    if dt.year == datetime.now().year:
        return dt.strftime("%m-%d")
    return dt.strftime("%Y-%m-%d")


class _TaskFeedbackBridge:
    """Lightweight compatibility bridge syncing progress/logs into TaskCenterViewModel."""

    def __init__(self, task_vm: TaskCenterViewModel):
        self._vm = task_vm
        self.progress_state = (0, 0, 0, 0, copy.BATCH_UNIT)
        self.skipped = 0

    def begin(self, message: str) -> None:
        self.skipped = 0
        self.progress_state = (0, 0, 0, 0, copy.BATCH_UNIT)
        self.write(message)

    def set_grouped(self, skipped: int) -> None:
        self.skipped = int(skipped or 0)

    def set_progress(self, done: int, total: int, part: int = 0, parts: int = 0, unit: str = copy.BATCH_UNIT) -> None:
        self.progress_state = (done, total, part, parts, unit)

    def finish(self) -> None:
        pass

    def write(self, message: str) -> None:
        self.write_many((message,))

    def write_many(self, messages: Iterable[str]) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        for msg in messages:
            cleaned = str(msg).replace("\n", " · ")[:1200]
            self._vm.append_log(f"[{stamp}] {cleaned}")


class DocFinderApp:
    """DocFinder V3.0 main search window + native Windows tray."""

    def __init__(self, db_path: Optional[str] = None, *, show_requested=None, quit_requested=None) -> None:
        self.db_path = db_path or _default_db_path()
        self.db = None
        self._db_error = ""
        self.quota = QuotaTracker(os.path.join(os.path.dirname(self._config_path()), "ai_stats.json"))

        self._search_job = None
        self._onboarding_job = None
        self._quit_job = None
        self._ai_busy = False
        self._tray_icon = None
        self._tray_ready = False

        self._rows: Dict[str, dict] = {}
        self._matched_rows: Dict[str, dict] = {}
        self._syncing = False
        self._removing = False
        self._remove_dialog = None
        self._onboarding_win = None
        self._settings_win = None
        self._library_win = None
        self._tag_dialog_busy = False
        self._tag_stop: threading.Event | None = None
        self._tag_level: str | None = None
        self._active_task_id: str | None = None
        self._pending_task_queue: deque[tuple[str, tuple[str, ...], str]] = deque()

        self._ai_reading: set[str] = set()
        self._ai_failed: set[str] = set()
        self._ai_rate_limited: set[str] = set()
        self._last_failed_mode: dict[str, str] = {}
        self._last_failure_reason: dict[str, str] = {}

        self._pending_row_refreshes: Dict[str, str] = {}
        self._pending_overview_refresh = False
        self._pending_results_refresh = False
        self._pending_progress_state = None
        self._last_ui_flush = 0.0
        self._closed = False
        self._events: queue.SimpleQueue = queue.SimpleQueue()
        self._ai_event_slots = threading.BoundedSemaphore(256)
        self._pending_ai_logs: deque[str] = deque(maxlen=60)
        self._tray_quit_requested = threading.Event()
        self._show_requested = show_requested
        self._quit_requested = quit_requested
        self._data_version = None

        self._date_from = ""
        self._date_to = ""
        self._search_mode = 0  # 0 = local, 1 = AI
        self._last_ai_query = ""
        self._active_ai_search = False
        self._ai_preferred_category = ""
        self._fallback_or_active = False
        self._filter_wrapped = False
        self._total_library_count = 0
        self._ai_enabled = False
        self._ai_engine_ready = False
        self._hover_folder = ""

        # Pure-logic ViewModels
        self.selection_vm = SelectionViewModel(visible_limit=VISIBLE_LIMIT)
        self.task_vm = TaskCenterViewModel()
        self.feedback = _TaskFeedbackBridge(self.task_vm)
        self._checked: dict[str, str] = {}

        # Load persisted preferences
        cfg = load_config(self._config_path())
        self._detail_width = S(cfg.get("detail_panel_width", SIZES["detail.width"]))
        self._extra_columns = tuple(cfg.get("extra_columns", []))
        self._narrow: bool | None = None
        self._detail_expanded = True
        self._drawer_open = False

        # Tk root initialization
        self.root = tk.Tk()
        sync_scale(self.root)
        apply_v3_style(self.root)
        self.root.title(copy.MAIN_WINDOW_TITLE)
        self.root.configure(bg=C["bg.page"])
        set_window_size(
            self.root,
            SIZES["window.width"],
            SIZES["window.height"],
            minimum=(SIZES["window.minWidth"], SIZES["window.minHeight"]),
        )

        self.tags_and_name_only = tk.BooleanVar(master=self.root, value=bool(cfg.get("search_only_name_tags", True)))
        self.category_var = tk.StringVar(master=self.root, value="all")
        self.state_filter = tk.StringVar(master=self.root, value="all")
        self.sort_var = tk.StringVar(master=self.root, value="mtime_desc")
        self.status_var = tk.StringVar(master=self.root, value=copy.MAIN_READY)

        self.icon_path = self._set_app_icon()
        self._load_db()
        self._build_ui()
        self._bind_shortcuts()
        self._refresh_overview()
        self._setup_tray()
        self._maybe_open_onboarding()
        if self.db is not None:
            self._data_version = self.db.data_version()
        self._version_job = self.root.after(1500, self._poll_data_version)
        self._event_job = self.root.after(80, self._poll_events)

    # ------------------------------------------------------------------
    # Config & persistence helpers
    # ------------------------------------------------------------------
    def _set_app_icon(self):
        return apply_window_icon(self.root, self._app_dir())

    def _load_db(self) -> None:
        try:
            from core.db import DocFinderDB

            self.db = DocFinderDB(self.db_path)
        except Exception as exc:
            self.db = None
            self._db_error = str(exc)

    def _app_dir(self) -> str:
        return get_app_dir()

    def _config_path(self) -> str:
        if self.db_path:
            return os.path.join(os.path.dirname(os.path.abspath(self.db_path)), "config.json")
        return os.path.join(get_data_dir(self._app_dir()), "config.json")

    def _update_config(self, **updates) -> None:
        try:
            cfg = load_config(self._config_path())
            cfg.update(updates)
            save_config(self._config_path(), cfg)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # UI construction (handbook 4.1)
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self._build_top_bar()
        self._build_filter_bar()
        self._build_status_bar()
        self._build_task_drawer()
        self._build_body()

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Configure>", self._on_root_resize)

        if self.db is None:
            self._set_status(
                copy.DATABASE_NOT_READY.format(count=self._db_error or copy.DATABASE_MODULE_UNAVAILABLE),
                error=True,
            )

    def _build_top_bar(self) -> None:
        deck = tk.Frame(self.root, bg=C["bg.surface"], bd=0)
        deck.pack(fill="x")

        row = tk.Frame(deck, bg=C["bg.surface"], bd=0)
        row.pack(fill="x", padx=S(SPACE["l"]), pady=(S(SPACE["m"]), 0))

        self.mode_segmented = DfSegmented(row, self._on_search_mode_change)
        self.mode_segmented.pack(side="left", padx=(0, S(SPACE["s"])))

        # Right navigation (4 ghost buttons: Tasks, Library, Settings, More)
        nav = tk.Frame(row, bg=C["bg.surface"], bd=0)
        nav.pack(side="right", padx=(S(SPACE["m"]), 0))

        self.tasks_nav_btn = DfButton(
            nav, copy.NAV_TASKS, self._toggle_task_drawer,
            variant="ghost", size="sm", background=C["bg.surface"],
        )
        self.tasks_nav_btn.pack(side="left", padx=(S(SPACE["xs"]), 0))

        self.library_nav_btn = DfButton(
            nav, copy.NAV_LIBRARY, self._open_library,
            icon="folder", variant="ghost", size="sm", background=C["bg.surface"],
        )
        self.library_nav_btn.pack(side="left", padx=(S(SPACE["xs"]), 0))

        self.settings_nav_btn = DfButton(
            nav, copy.NAV_SETTINGS, self._open_settings,
            icon="settings", variant="ghost", size="sm", background=C["bg.surface"],
        )
        self.settings_nav_btn.pack(side="left", padx=(S(SPACE["xs"]), 0))

        self.more_nav_btn = DfButton(
            nav, copy.NAV_MORE, self._open_more_menu,
            variant="ghost", size="md", min_width=32, padding=SPACE["xs"],
            background=C["bg.surface"],
        )
        self.more_nav_btn.pack(side="left", padx=(S(SPACE["xs"]), 0))

        # Search box
        self.search_box = DfSearchBox(
            row,
            copy.SEARCH_PLACEHOLDER_LOCAL,
            on_change=self._on_query_change,
            on_submit=self._on_search_submit,
        )
        self.search_box.pack(side="left", fill="x", expand=True)
        self.search_var = self.search_box.value
        self.search_entry = self.search_box.entry

        # Secondary option row under search box
        self.search_subrow = tk.Frame(deck, bg=C["bg.surface"], bd=0)
        self.search_subrow.pack(fill="x", padx=S(SPACE["l"]), pady=(S(5), S(SPACE["s"])))

        self.local_opts_frame = tk.Frame(self.search_subrow, bg=C["bg.surface"], bd=0)
        self.local_opts_frame.pack(fill="x")
        self.only_check = ttk.Checkbutton(
            self.local_opts_frame,
            variable=self.tags_and_name_only,
            text="",
            style="Df.TCheckbutton",
            command=self._on_only_name_tags_toggle,
        )
        self.only_check.pack(side="left")
        only_lbl = tk.Label(
            self.local_opts_frame, text=copy.SEARCH_ONLY_NAME_TAGS,
            bg=C["bg.surface"], fg=C["text.primary"], font=font_tuple("body"),
            cursor="hand2", bd=0,
        )
        only_lbl.pack(side="left", padx=(S(4), 0))
        only_lbl.bind("<Button-1>", lambda _e: self.only_check.invoke())
        self.only_tip = DfHelpTip(self.local_opts_frame, "only_name_tags")
        self.only_tip.pack(side="left", padx=(S(SPACE["s"]), 0))

        # AI search feedback / privacy hint strip (packed dynamically in AI search mode)
        self.ai_search_strip = tk.Frame(self.search_subrow, bg=C["bg.surface"], bd=0)
        # Local zero-result OR fallback hint strip (packed dynamically in local mode)
        self.local_fallback_strip = tk.Frame(self.search_subrow, bg=C["bg.surface"], bd=0)

        tk.Frame(deck, bg=C["border.default"], height=S(1)).pack(fill="x")

    def _build_filter_bar(self) -> None:
        deck = tk.Frame(self.root, bg=C["bg.surface"], bd=0)
        deck.pack(fill="x")
        self._filter_deck = deck

        self._filter_row1 = tk.Frame(deck, bg=C["bg.surface"], bd=0)
        self._filter_row1.pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["s"]))

        self._filter_row2 = tk.Frame(deck, bg=C["bg.surface"], bd=0)

        # Left group: file type chips
        self._type_group = tk.Frame(self._filter_row1, bg=C["bg.surface"], bd=0)
        self._type_group.pack(side="left")
        self.type_chips: dict[str, DfChip] = {}
        for kind, text in copy.TYPE_CHIPS:
            chip = DfChip(self._type_group, text, lambda k=kind: self._pick_type(k), selected=(kind == "all"))
            chip.pack(side="left", padx=(0, S(SPACE["xs"])))
            self.type_chips[kind] = chip

        # Trailing edge: explicit refresh button + result count (packed right-to-left)
        self._result_group = tk.Frame(self._filter_row1, bg=C["bg.surface"], bd=0)
        self._result_group.pack(side="right", padx=(S(SPACE["s"]), 0))
        self.result_count_label = tk.Label(
            self._result_group, text=copy.RESULT_COUNT_EXACT_FMT.format(total=0),
            bg=C["bg.surface"], fg=C["text.secondary"], font=font_tuple("caption"), bd=0,
        )
        self.result_count_label.pack(side="right")
        self.refresh_btn = DfButton(
            self._result_group, copy.FILTER_REFRESH_BTN, self._sync_clicked,
            variant="ghost", size="sm", padding=SPACE["xs"], background=C["bg.surface"],
        )
        self.refresh_btn.pack(side="right", padx=(0, S(SPACE["s"])))

        # Middle controls group: status + sort + dual date-range picker (parent is deck so it can pack into row1 or row2)
        self._controls_group = tk.Frame(deck, bg=C["bg.surface"], bd=0)
        self._controls_group.pack(in_=self._filter_row1, side="left", padx=(S(SPACE["s"]), 0))

        # Status filter combobox
        tk.Label(
            self._controls_group, text=copy.FILTER_STATUS_LABEL, bg=C["bg.surface"], fg=C["text.secondary"],
            font=font_tuple("caption"), bd=0,
        ).pack(side="left", padx=(0, S(SPACE["xs"])))
        self.status_combo = ttk.Combobox(
            self._controls_group, state="readonly", style="Df.TCombobox",
            values=_STATUS_LABELS,
            width=max(len(t) for t in _STATUS_LABELS) + 2,
        )
        self.status_combo.current(0)
        self.status_combo.pack(side="left")
        self.status_combo.bind("<<ComboboxSelected>>", self._on_status_combo_selected)
        self.state_filter.trace_add("write", self._sync_status_combo_from_var)

        # Sort combobox
        tk.Label(
            self._controls_group, text=copy.SORT_LABEL, bg=C["bg.surface"], fg=C["text.secondary"],
            font=font_tuple("caption"), bd=0,
        ).pack(side="left", padx=(S(SPACE["s"]), S(SPACE["xs"])))
        self.sort_combo = ttk.Combobox(
            self._controls_group, state="readonly", style="Df.TCombobox",
            values=_SORT_LABELS,
            width=max(len(t) for t in _SORT_LABELS) + 4,
        )
        self.sort_combo.current(0)
        self.sort_combo.pack(side="left")
        self.sort_combo.bind("<<ComboboxSelected>>", self._on_sort_combo_selected)

        # Dual date-range picker right after sort combobox
        self.date_picker = DfDateRangePicker(
            self._controls_group,
            on_change=self._on_date_range_change,
            background=C["bg.surface"],
        )
        self.date_picker.pack(side="left", padx=(S(SPACE["s"]), 0))

        tk.Frame(deck, bg=C["border.default"], height=S(1)).pack(fill="x")

    def _build_status_bar(self) -> None:
        self.status_bar = tk.Frame(self.root, bg=C["bg.surface"], height=S(SIZES["statusbar.height"]), bd=0)
        self.status_bar.pack(side="bottom", fill="x")
        self.status_bar.pack_propagate(False)
        tk.Frame(self.root, bg=C["border.default"], height=S(1)).pack(side="bottom", fill="x")

        # Segment 1: Library total (temporarily shows hovered folder path)
        self.index_status = tk.Label(
            self.status_bar, text=copy.STATUSBAR_LIBRARY_FMT.format(total=0),
            bg=C["bg.surface"], fg=C["text.secondary"], font=font_tuple("caption"), bd=0,
        )
        self.index_status.pack(side="left", padx=S(SPACE["l"]))
        tk.Frame(self.status_bar, bg=C["border.default"], width=S(1)).pack(side="left", fill="y", pady=S(SPACE["xs"]))

        # Segment 2: Doubao AI status
        self.ai_status_label = tk.Label(
            self.status_bar, text=copy.STATUSBAR_AI_DISABLED,
            bg=C["bg.surface"], fg=C["text.secondary"], font=font_tuple("caption"),
            cursor="hand2", bd=0,
        )
        self.ai_status_label.pack(side="left", padx=S(SPACE["m"]))
        self.ai_status_label.bind("<Button-1>", lambda _e: self._open_settings())
        tk.Frame(self.status_bar, bg=C["border.default"], width=S(1)).pack(side="left", fill="y", pady=S(SPACE["xs"]))

        # Segment 3: Local quota calls today
        self.quota_button = DfButton(
            self.status_bar, copy.STATUSBAR_QUOTA_FMT.format(count=0), self._open_credits,
            variant="link", size="sm", background=C["bg.surface"],
        )
        self.quota_button.pack(side="left", padx=S(SPACE["s"]))

        # Segment 4: Task pill on the right
        task_seg = tk.Frame(self.status_bar, bg=C["bg.surface"], bd=0)
        task_seg.pack(side="right", padx=(0, S(SPACE["l"])))
        tk.Frame(task_seg, bg=C["border.default"], width=S(1)).pack(side="left", fill="y", pady=S(SPACE["xs"]))
        self.task_pill_label = tk.Label(
            task_seg, text=copy.STATUSBAR_TASK_IDLE,
            bg=C["bg.surface"], fg=C["text.secondary"], font=font_tuple("caption"),
            cursor="hand2", bd=0,
        )
        self.task_pill_label.pack(side="left", padx=(S(SPACE["s"]), S(SPACE["xs"])))
        self.task_pill_label.bind("<Button-1>", lambda _e: self._toggle_task_drawer())
        self.task_pill_view = DfButton(
            task_seg, copy.STATUSBAR_VIEW, self._open_task_drawer,
            variant="link", size="sm", background=C["bg.surface"],
        )
        self.task_pill_view.pack(side="left")

    def _build_task_drawer(self) -> None:
        self.task_drawer = TaskCenterDrawer(
            self.root,
            self.task_vm,
            on_collapse=self._close_task_drawer,
            on_stop_task=self._stop_active_task,
            on_resume_task=self._resume_task,
            on_view_result=self._view_task_result,
            on_deep_read=lambda paths: self._start_ai_flow("direct", paths=paths),
            on_retry_ai=self._retry_failed_ai_items,
            on_manual_tag=lambda paths: self._open_tag_dialog_for(paths),
            on_open_file=self._open_path,
            on_locate_file=self._reveal_path,
            on_filter_empty=self._filter_to_empty,
            on_retry_recycle=lambda paths: self._open_delete_dialog(paths),
            on_remove_missing=self._remove_missing_from_library,
            on_open_credits=self._open_credits,
            on_open_log_folder=self._open_data_folder,
            on_toast=self._show_toast,
        )

    def _build_body(self) -> None:
        self.body_area = tk.Frame(self.root, bg=C["bg.page"], bd=0)
        self.body_area.pack(fill="both", expand=True, padx=S(SPACE["l"]), pady=S(SPACE["m"]))

        self.pane = ttk.Panedwindow(self.body_area, orient="horizontal", style="Df.TPanedwindow")
        self.pane.pack(fill="both", expand=True)
        self.pane.bind("<Configure>", lambda _e: self._position_sash())
        self.pane.bind("<ButtonRelease-1>", self._save_sash)

        # Left side: table + empty state + sticky bottom batch bar
        self.left_pane = tk.Frame(self.pane, bg=C["bg.page"], bd=0)
        self.pane.add(self.left_pane, weight=1)

        self.batch_bar = DfCard(self.left_pane, height=S(SIZES["batchbar.height"]))
        self.batch_bar.pack_propagate(False)

        self.list_host = tk.Frame(self.left_pane, bg=C["bg.page"], bd=0)
        self.list_host.pack(fill="both", expand=True)

        self.table = DfTable(
            self.list_host,
            on_view=self._on_table_view,
            on_check=self._on_table_check,
            on_open=self._on_table_open,
            on_context=self._on_table_context,
            on_hover=self._on_table_hover,
            on_check_menu=self._on_check_menu_action,
            on_columns_change=self._on_extra_columns_changed,
            extra_columns=self._extra_columns,
        )
        self.table.pack(fill="both", expand=True)
        self.tree = self.table.tree

        self.empty_host = DfCard(self.list_host)

        # Right side: fixed right_host inside Panedwindow (prevents left_pane collapse on toggle)
        self.right_host = tk.Frame(self.pane, bg=C["bg.page"], bd=0)
        self.pane.add(self.right_host, weight=0)

        self.details = DetailPanel(
            self.right_host,
            on_collapse=self._toggle_detail,
            on_open=self._open_path,
            on_open_folder=self._reveal_path,
            on_copy_path=self._copy_path,
            on_edit_tags=lambda p: self._open_tag_dialog_for((p,)),
            on_ai_action=lambda mode, p: self._start_ai_flow(mode, paths=(p,)),
            on_open_tasks=lambda: self._open_task_drawer(tab="progress"),
            on_open_credits=self._open_credits,
            on_ai_disabled_click=self._show_ai_disabled_empty,
        )
        self.rail = DfCard(self.right_host, width=S(SIZES["detail.collapsedRail"]))
        self.rail.pack_propagate(False)
        rail_arrow = tk.Label(
            self.rail, text="‹", bg=C["bg.surface"], fg=C["primary"],
            font=font_tuple("display"), anchor="center", cursor="hand2", takefocus=True, bd=0,
        )
        rail_arrow.pack(fill="x", pady=(S(SPACE["s"]), 0))
        rail_label = tk.Label(
            self.rail, text=copy.DETAIL_COLLAPSE_RAIL_TEXT, bg=C["bg.surface"], fg=C["primary"],
            font=font_tuple("caption"), anchor="n", cursor="hand2", takefocus=True, bd=0,
        )
        rail_label.pack(fill="both", expand=True, pady=(S(SPACE["xs"]), 0))
        for w in (self.rail, rail_arrow, rail_label):
            w.configure(cursor="hand2")
            for ev in ("<Button-1>", "<Return>", "<space>"):
                w.bind(ev, self._expand_detail)

        self.details.pack(fill="both", expand=True)

    def _bind_shortcuts(self) -> None:
        self.root.bind("<Control-f>", self._focus_search)
        self.root.bind("<Control-q>", lambda _e: self._quit())
        self.root.bind("<F5>", lambda _e: self._refresh_results())
        self.root.bind("<Escape>", self._on_escape)
        self.root.bind("<Control-t>", self._shortcut_edit_tags)
        self.table.tree.bind("<Delete>", lambda _e: self._confirm_removal())

    # ------------------------------------------------------------------
    # Responsive detail panel & sash management
    # ------------------------------------------------------------------
    def _on_root_resize(self, event) -> None:
        if event.widget is not self.root:
            return
        narrow = event.width < S(SIZES["detail.collapseWidth"])
        if narrow != self._narrow:
            self._narrow = narrow
            self._detail_expanded = not narrow
            self._layout_detail()
        self._update_filter_bar_layout(event.width)

    def _update_filter_bar_layout(self, width: int) -> None:
        wrap = width < S(1160)
        if wrap == self._filter_wrapped:
            return
        self._filter_wrapped = wrap
        self._controls_group.pack_forget()
        if wrap:
            self._filter_row2.pack(
                in_=self._filter_deck,
                after=self._filter_row1,
                fill="x",
                padx=S(SPACE["l"]),
                pady=(0, S(SPACE["s"])),
            )
            self._controls_group.pack(in_=self._filter_row2, side="left")
        else:
            self._filter_row2.pack_forget()
            self._controls_group.pack(in_=self._filter_row1, side="left", padx=(S(SPACE["s"]), 0))

    def _layout_detail(self) -> None:
        show_inline = self._detail_expanded and not self._narrow
        if show_inline:
            self.details.place_forget()
            self.rail.pack_forget()
            self.details.pack(fill="both", expand=True)
        elif self._detail_expanded and self._narrow:
            self.details.pack_forget()
            self.rail.pack(fill="both", expand=True)
            width = min(self._detail_width, max(S(SIZES["detail.minWidth"]), self.body_area.winfo_width() - S(60)))
            self.details.place(in_=self.body_area, relx=1.0, relheight=1.0, width=width, anchor="ne")
            self.details.lift()
        else:
            self.details.place_forget()
            self.details.pack_forget()
            self.rail.pack(fill="both", expand=True)
        self.root.after_idle(self._position_sash)

    def _position_sash(self) -> None:
        if len(self.pane.panes()) != 2:
            return
        pane_w = self.pane.winfo_width()
        if pane_w <= S(100):
            return
        show_pane = self._detail_expanded and not self._narrow
        width = self._detail_width if show_pane else S(SIZES["detail.collapsedRail"])
        maximum = pane_w - S(SPACE["xs"])
        if show_pane:
            min_table = S(SIZES["col.checkType"] + SIZES["col.nameMin"] + SIZES["col.status"] + SIZES["col.mtime"])
            width = min(width, max(S(SIZES["detail.minWidth"]), maximum - min_table))
        try:
            self.pane.sashpos(0, max(S(200), maximum - width))
        except tk.TclError:
            pass

    def _save_sash(self, _event=None) -> None:
        if self._detail_expanded and not self._narrow and len(self.pane.panes()) == 2:
            width = self.pane.winfo_width() - self.pane.sashpos(0) - S(SPACE["xs"])
            clamped = min(S(SIZES["detail.maxWidth"]), max(S(SIZES["detail.minWidth"]), width))
            self._detail_width = clamped
            logical = int(round(clamped / max(0.5, S(100) / 100.0)))
            self._update_config(detail_panel_width=max(320, min(520, logical)))
        self._position_sash()

    def _toggle_detail(self) -> None:
        self._detail_expanded = not self._detail_expanded
        self._layout_detail()

    def _expand_detail(self, _event=None):
        if not self._detail_expanded:
            self._detail_expanded = True
            self._layout_detail()
        return "break"

    # ------------------------------------------------------------------
    # Top bar navigation & More menu (handbook 4.1.2)
    # ------------------------------------------------------------------
    def _open_more_menu(self) -> None:
        menu = flat_menu(self.more_nav_btn)
        handlers = {
            "sync": self._sync_clicked,
            "unreadable": self._open_unreadable_in_tasks,
            "credits": self._open_credits,
            "onboarding": self._open_onboarding,
            "help": self._open_help,
            "about": self._open_about,
            "quit": self._quit,
        }
        for key, label_text in copy.MORE_MENU_ITEMS:
            if label_text == "---":
                menu.add_separator()
            else:
                menu.add_command(label=label_text, command=handlers.get(key))
        try:
            menu.tk_popup(
                self.more_nav_btn.winfo_rootx(),
                self.more_nav_btn.winfo_rooty() + self.more_nav_btn.winfo_height(),
            )
        finally:
            menu.grab_release()
        menu.bind("<Unmap>", lambda _e: menu.after_idle(menu.destroy))

    def _open_unreadable_in_tasks(self) -> None:
        if self.db is not None:
            try:
                rows = self.db.search(limit=None, ai_level="read_failed", fold_duplicates=False)
                items = [
                    classify_failure(row["path"], "本地未提取到正文", source="ai", is_read_failed=True)
                    for row in rows
                ]
                self.task_drawer.add_failures(items)
            except Exception:
                pass
        self._open_task_drawer(tab="attention", filter_category=CAT_READ_FAILED)

    def _open_help(self) -> None:
        owned_message(self.root, messagebox.showinfo, copy.HELP_TITLE, copy.HELP_BODY)

    def _open_about(self) -> None:
        body = f"{copy.APP_TITLE_V3}\n{copy.SETTINGS_CREDITS}\n\n{_GITHUB_URL}"
        if owned_message(self.root, messagebox.askyesno, copy.ABOUT_TITLE,
                         body + f"\n\n{copy.ABOUT_OPEN_GITHUB}？"):
            try:
                webbrowser.open(_GITHUB_URL)
            except Exception:
                owned_message(self.root, messagebox.showinfo, copy.BROWSER_ERROR, copy.GITHUB_FALLBACK)

    # ------------------------------------------------------------------
    # Task Center drawer toggles & status bar sync
    # ------------------------------------------------------------------
    def _open_task_drawer(self, tab: str = "progress", *, filter_category: str | None = None) -> None:
        if not self._drawer_open:
            self._drawer_open = True
            self.task_drawer.pack(side="bottom", fill="x", before=self.body_area)
        self.task_drawer.select_tab(tab, filter_category=filter_category)

    def _close_task_drawer(self) -> None:
        if self._drawer_open:
            self._drawer_open = False
            self.task_drawer.pack_forget()

    def _toggle_task_drawer(self) -> None:
        if self._drawer_open:
            self._close_task_drawer()
        else:
            self._open_task_drawer("progress")

    def _refresh_task_indicators(self) -> None:
        active = self.task_vm.active_task
        queued_count = len(self.task_vm.queued_tasks)
        running_count = (1 if active is not None else 0) + queued_count
        if running_count > 0:
            self.tasks_nav_btn.set_text(copy.TASK_NAV_BADGE_FMT.format(label=copy.NAV_TASKS, count=running_count))
        else:
            self.tasks_nav_btn.set_text(copy.NAV_TASKS)

        if active is not None:
            self.task_pill_label.configure(
                text=copy.STATUSBAR_TASK_RUNNING_FMT.format(done=active.done, total=active.total),
                fg=STATUS_PILLS["ai"]["fg"],
            )
        else:
            fail_n = self.task_drawer.failure_count()
            if fail_n > 0:
                self.task_pill_label.configure(
                    text=copy.TASK_TAB_NEEDS_ATTENTION_FMT.format(count=fail_n),
                    fg=STATUS_PILLS["warning"]["fg"],
                )
            else:
                self.task_pill_label.configure(text=copy.STATUSBAR_TASK_IDLE, fg=C["text.secondary"])

        if self._drawer_open:
            self.task_drawer.refresh_progress()
            if self.task_drawer.active_tab == "logs":
                self.task_drawer.refresh_logs()

    # ------------------------------------------------------------------
    # Onboarding / Library / Settings windows
    # ------------------------------------------------------------------
    def _maybe_open_onboarding(self) -> None:
        if self.db is not None and not load_config(self._config_path()).get("onboarding_done"):
            self._onboarding_job = self.root.after(250, self._open_onboarding)

    def _open_onboarding(self) -> None:
        if self._onboarding_job is not None:
            self.root.after_cancel(self._onboarding_job)
            self._onboarding_job = None
        from ui.onboarding import OnboardingWizard

        if refocus(self._onboarding_win):
            front_dialog(self._onboarding_win)
            return
        self._onboarding_win = OnboardingWizard(
            self.root, self._app_dir(), self.db, self._config_path(),
            open_library=self._open_library, on_done=self._index_changed,
            on_config_changed=self._refresh_ai_status,
            quota=self.quota, on_quota=self._refresh_quota,
            on_ai_organize=self._organize_paths_fast,
        )

    def _open_library(self, *, master=None, **options):
        owner = self.root if master is None else master
        if refocus(self._library_win):
            front_dialog(self._library_win)
            if options.get("from_onboarding") and self._library_win.master is not owner:
                owned_message(self._library_win, messagebox.showinfo, copy.LIBRARY_ALREADY_OPEN,
                              copy.LIBRARY_ALREADY_OPEN_HINT)
                return None
            return self._library_win
        if self.db is None:
            self._set_status(copy.LIBRARY_DATABASE_ERROR, error=True)
            return None
        self._library_win = LibraryDialog(
            owner, self.db, self._config_path(),
            on_import=self._index_changed, quota=self.quota,
            on_quota=self._refresh_quota,
            on_open_tasks=self._open_task_center,
            on_ai_organize=self._organize_paths_fast,
            **options,
        )
        return self._library_win

    def _open_settings(self) -> None:
        from ui.settings_dialog import SettingsDialog

        if refocus(self._settings_win):
            front_dialog(self._settings_win)
            return
        total_files = 0
        if self.db is not None:
            try:
                total_files = len(self.db.indexed_keys())
            except Exception:
                total_files = 0
        self._settings_win = SettingsDialog(
            self.root, config_path=self._config_path(),
            on_saved=self._refresh_ai_status, app_dir=self._app_dir(),
            on_reread_all=self._confirm_reread_all,
            on_rerun_wizard=self._open_onboarding,
            on_ai_disabled=self._stop_running_ai_from_settings,
            quota=self.quota,
            total_files_count=total_files,
        )

    def _open_task_center(self) -> None:
        if not self.task_drawer.is_open:
            self._toggle_task_drawer()

    def _stop_running_ai_from_settings(self) -> None:
        if self._tag_stop is not None:
            self._tag_stop.set()
        self._refresh_ai_status()

    def _organize_paths_fast(self, paths: list[str]) -> None:
        if paths and self._ai_enabled:
            self._start_ai_tag("coarse", paths=list(paths))

    # ------------------------------------------------------------------
    # AI status, quota & overview refresh
    # ------------------------------------------------------------------
    def _refresh_ai_status(self) -> None:
        config = load_config(self._config_path())
        configured = config.get("doubao_exe")
        path = os.path.normpath(os.path.expandvars(configured or DEFAULT_DOUBAO_EXE))
        ready = (
            path.lower().endswith((".exe", ".cmd", ".bat"))
            and os.path.isfile(path)
            and "\\doubao\\application\\doubao.exe" not in path.lower()
        )
        enabled = bool(config.get("ai_consent_granted", False))
        self._ai_enabled = enabled
        self._ai_engine_ready = ready

        if not enabled:
            self.ai_status_label.configure(text=copy.STATUSBAR_AI_DISABLED, fg=C["text.secondary"])
            if self._tag_stop is not None:
                self._tag_stop.set()
        elif ready:
            self.ai_status_label.configure(text=copy.STATUSBAR_AI_CONNECTED, fg=STATUS_PILLS["success"]["fg"])
        else:
            self.ai_status_label.configure(text=copy.STATUSBAR_AI_NEED_LOGIN, fg=STATUS_PILLS["warning"]["fg"])

        # Update AI search box disabled state if currently in AI search mode
        if self._search_mode == 1:
            self.search_entry.configure(state="normal" if enabled else "disabled")
            if not enabled:
                self._show_ai_disabled_empty()
            else:
                self._refresh_empty_state()

        self._refresh_batch_bar()
        self._refresh_details()
        if self._library_win is not None and self._library_win.winfo_exists():
            self._library_win.refresh_ai_consent()

    def _refresh_quota(self) -> None:
        totals = self.quota.today()
        calls = int(totals.get("calls", 0))
        self.quota_button.set_text(copy.STATUSBAR_QUOTA_FMT.format(count=calls))

    def _open_credits(self) -> None:
        owned_message(self.root, messagebox.showinfo, copy.CLAIM_DAILY_AI, _CREDITS_NOTICE)

    def _require_ai(self) -> bool:
        if ai_allowed(self._config_path()):
            return True
        self._refresh_ai_status()
        self._set_status(copy.AI_DISABLED_SETTINGS_HINT, error=True)
        return False

    def _refresh_overview(self) -> None:
        self._refresh_ai_status()
        self._refresh_quota()
        if self.db is None:
            return
        try:
            total, _summarized, _tagged = self.db.index_counts()
        except Exception as exc:
            self._set_status(copy.LIBRARY_COUNT_ERROR.format(exc=exc), error=True)
            return
        self._total_library_count = int(total)
        if not self._hover_folder:
            self.index_status.configure(text=copy.STATUSBAR_LIBRARY_FMT.format(total=self._total_library_count))
        self._refresh_task_indicators()

    def _index_changed(self) -> None:
        self._refresh_overview()
        self._refresh_results()

    # ------------------------------------------------------------------
    # Search mode, filters & sorting (handbook 4.1.2 / 4.1.3)
    # ------------------------------------------------------------------
    def _focus_search(self, _event=None):
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")
        return "break"

    def _on_search_mode_change(self, mode: int) -> None:
        self._search_mode = int(mode)
        self._cancel_search_job()
        self._clear_ai_search_strip()
        self._clear_local_fallback_strip()
        self._active_ai_search = False
        self._ai_preferred_category = ""
        self._fallback_or_active = False
        self._set_date_range("", "", refresh=False)
        if self._search_mode == 1:
            self.local_opts_frame.pack_forget()
            self.ai_search_strip.pack(fill="x")
            self.search_box.set_placeholder(copy.SEARCH_PLACEHOLDER_AI)
            if not self._ai_enabled:
                self.search_entry.configure(state="disabled")
                self._show_ai_disabled_empty()
            else:
                self.search_entry.configure(state="normal")
                self._maybe_show_ai_search_privacy_hint()
                self._refresh_empty_state()
        else:
            self.ai_search_strip.pack_forget()
            self.local_opts_frame.pack(fill="x")
            self.search_entry.configure(state="normal")
            self.search_box.set_placeholder(copy.SEARCH_PLACEHOLDER_LOCAL)
            if self.sort_var.get() == "relevance":
                self._set_sort_mode("mtime_desc")
            self._refresh_results()

    def _clear_ai_search_strip(self) -> None:
        for child in self.ai_search_strip.winfo_children():
            child.destroy()

    def _clear_local_fallback_strip(self) -> None:
        for child in self.local_fallback_strip.winfo_children():
            child.destroy()
        if self.local_fallback_strip.winfo_manager():
            self.local_fallback_strip.pack_forget()

    def _set_sort_mode(self, code: str) -> None:
        if code in _SORT_CODES:
            self.sort_var.set(code)
            idx = _SORT_CODES.index(code)
            if self.sort_combo.current() != idx:
                self.sort_combo.current(idx)

    def _set_date_range(self, date_from: str, date_to: str, *, refresh: bool = False) -> None:
        self.date_picker.set_range(date_from or "", date_to or "", notify=False)
        self._date_from, self._date_to = self.date_picker.get_range()
        if refresh:
            self._refresh_results()

    def _on_date_range_change(self, date_from: str, date_to: str) -> None:
        self._date_from = date_from
        self._date_to = date_to
        self._refresh_results()

    def _maybe_show_ai_search_privacy_hint(self) -> None:
        if load_config(self._config_path()).get("ai_search_hint_dismissed"):
            return
        self._clear_ai_search_strip()
        row = tk.Frame(self.ai_search_strip, bg=C["bg.surface"], bd=0)
        row.pack(fill="x")
        tk.Label(
            row, text=copy.AI_SEARCH_PRIVACY_HINT, bg=C["bg.surface"], fg=C["text.tertiary"],
            font=font_tuple("caption"), bd=0,
        ).pack(side="left")

        def dismiss():
            self._update_config(ai_search_hint_dismissed=True)
            row.destroy()

        DfButton(
            row, copy.AI_SEARCH_HINT_DISMISS, dismiss,
            variant="link", size="sm", background=C["bg.surface"],
        ).pack(side="left", padx=(S(SPACE["s"]), 0))

    def _on_only_name_tags_toggle(self) -> None:
        self._update_config(search_only_name_tags=bool(self.tags_and_name_only.get()))
        self._refresh_results()

    def _pick_type(self, kind: str) -> None:
        current = self.category_var.get()
        if kind == current:
            return
        if current in self.type_chips:
            self.type_chips[current].set_selected(False)
        self.category_var.set(kind)
        if kind in self.type_chips:
            self.type_chips[kind].set_selected(True)
        self._refresh_results()

    def _on_status_combo_selected(self, _event=None) -> None:
        idx = self.status_combo.current()
        if 0 <= idx < len(_STATUS_CODES):
            code = _STATUS_CODES[idx]
            if self.state_filter.get() != code:
                self.state_filter.set(code)
            self._refresh_results()

    def _sync_status_combo_from_var(self, *_args) -> None:
        code = self.state_filter.get()
        if code in _STATUS_CODES:
            idx = _STATUS_CODES.index(code)
            if self.status_combo.current() != idx:
                self.status_combo.current(idx)

    def _on_sort_combo_selected(self, _event=None) -> None:
        idx = self.sort_combo.current()
        if 0 <= idx < len(_SORT_CODES):
            self.sort_var.set(_SORT_CODES[idx])
            self._refresh_results()

    def _cancel_search_job(self) -> None:
        if self._search_job is not None:
            try:
                self.root.after_cancel(self._search_job)
            except tk.TclError:
                pass
            self._search_job = None

    def _on_query_change(self) -> None:
        if self._search_mode == 1:
            if not self.search_var.get().strip():
                self._active_ai_search = False
                self._ai_preferred_category = ""
                self._set_date_range("", "", refresh=False)
                self._clear_ai_search_strip()
                self._refresh_results()
            return  # AI search does not debounce; only submits on Enter
        self._cancel_search_job()
        self._search_job = self.root.after(250, self._refresh_results)

    def _on_search_submit(self) -> None:
        self._cancel_search_job()
        if self._search_mode == 1:
            self._ai_search()
        else:
            self._refresh_results()

    def _filter_signature(self):
        return (
            self.search_var.get().strip(),
            self.category_var.get(),
            self.state_filter.get(),
            self.sort_var.get(),
            self._date_from,
            self._date_to,
            bool(self.tags_and_name_only.get()),
            self._search_mode,
            self._active_ai_search,
            self._ai_preferred_category,
        )

    def _query_db_rows(
        self,
        *,
        query: str,
        category: str,
        state: str,
        pending_only: bool,
        match_mode: str,
        tags_and_name_only: bool,
        preferred_category: str = "",
    ) -> List[dict]:
        db_category = "all" if category in ("text", "other") else category
        db_state = "all" if state in ("reading", "ai_failed", "rate_limited") else state
        rows = self.db.search(
            query,
            db_category,
            self._date_from,
            self._date_to,
            None,
            ai_level=db_state,
            pending_only=pending_only,
            tags_and_name_only=tags_and_name_only,
            fold_duplicates=True,
            match_mode=match_mode,
            preferred_category=preferred_category,
        )
        if category in ("text", "other"):
            rows = [
                r for r in rows
                if resolve_doc_type_family(r.get("path") or r.get("name", ""), r.get("category", "")) == category
            ]
        if state in ("reading", "ai_failed", "rate_limited"):
            filtered = []
            for r in rows:
                sv = self._status_for_row(r)
                if sv.code == state:
                    filtered.append(r)
            rows = filtered
        return rows

    def _search_rows(self, *, limit=None, pending_only=False) -> List[dict]:
        query = self.search_var.get().strip()
        category = self.category_var.get()
        state = self.state_filter.get()
        is_ai_result = (self._search_mode == 1 and self._active_ai_search and bool(query))
        self._fallback_or_active = False

        if is_ai_result:
            rows = self._query_db_rows(
                query=query,
                category=category,
                state=state,
                pending_only=pending_only,
                match_mode="or",
                tags_and_name_only=False,
                preferred_category=self._ai_preferred_category,
            )
        else:
            rows = self._query_db_rows(
                query=query,
                category=category,
                state=state,
                pending_only=pending_only,
                match_mode="and",
                tags_and_name_only=bool(self.tags_and_name_only.get()),
            )
            terms = [t for t in query.split() if t]
            if not rows and len(terms) >= 2:
                fallback_rows = self._query_db_rows(
                    query=query,
                    category=category,
                    state=state,
                    pending_only=pending_only,
                    match_mode="or",
                    tags_and_name_only=bool(self.tags_and_name_only.get()),
                )
                if fallback_rows:
                    rows = fallback_rows
                    self._fallback_or_active = True

        sort_mode = self.sort_var.get()
        if sort_mode == "relevance" or self._fallback_or_active:
            pass  # Preserve DB hit_count + preferred_category + BM25 relevance ranking
        elif sort_mode == "mtime_desc":
            rows.sort(key=lambda r: float(r.get("mtime") or 0.0), reverse=True)
        elif sort_mode == "name_asc":
            rows.sort(key=lambda r: str(r.get("name") or "").casefold())
        elif sort_mode == "size_desc":
            rows.sort(key=lambda r: int(r.get("size") or 0), reverse=True)

        if limit is not None:
            return rows[:limit]
        return rows

    def _status_for_row(self, row: dict):
        key = _path_key(row["path"])
        return map_file_status(
            row,
            is_reading=key in self._ai_reading,
            is_ai_failed=key in self._ai_failed,
            is_rate_limited=key in self._ai_rate_limited,
        )

    def _make_table_row(self, key: str, row: dict) -> TableRow:
        sv = self._status_for_row(row)
        kind = resolve_doc_type_family(row.get("path") or row.get("name", ""), row.get("category", ""))
        manual = _as_list(row.get("manual_tags"))
        ai = _as_list(row.get("ai_tags"))
        all_tags = manual + ai
        tag_text = "，".join(all_tags[:3]) + ("…" if len(all_tags) > 3 else "")
        display_name = format_display_name(
            row.get("name", ""),
            has_manual_tags=bool(manual),
            duplicate_count=int(row.get("duplicate_count") or 0),
        ).replace(" ✎", "")
        folder = os.path.dirname(str(row.get("path") or ""))
        return TableRow(
            key=key,
            kind=kind,
            name=display_name,
            status=sv.list_text,
            tags=tag_text,
            modified=_format_short_mtime(float(row.get("mtime") or 0.0)),
            status_key=sv.code,
            size=_format_size(int(row.get("size") or 0)),
            folder=folder,
        )

    def _refresh_results(self, *, show_status: bool = True) -> bool:
        self._cancel_search_job()
        if self.db is None:
            return False
        if self._search_mode == 1 and not self._ai_enabled:
            self._show_ai_disabled_empty()
            return True
        try:
            all_rows = self._search_rows(limit=None)
        except Exception as exc:
            self._set_status(copy.SEARCH_ERROR.format(exc=exc), error=True)
            return False

        matched_ids: list[str] = []
        matched_map: dict[str, dict] = {}
        dup_counts: dict[str, int] = {}
        for row in all_rows:
            if row.get("is_dir"):
                continue
            key = _path_key(row["path"])
            matched_ids.append(key)
            matched_map[key] = row
            dc = int(row.get("duplicate_count") or 0)
            if dc > 0:
                dup_counts[key] = dc

        cleared = self.selection_vm.set_results(
            matched_ids,
            filter_signature=self._filter_signature(),
            visible_limit=VISIBLE_LIMIT,
            duplicate_counts=dup_counts,
        )
        self._matched_rows = matched_map

        visible_ids = matched_ids[:VISIBLE_LIMIT]
        self._rows = {key: matched_map[key] for key in visible_ids}
        table_rows = [self._make_table_row(key, self._rows[key]) for key in visible_ids]
        self.table.replace_rows(table_rows)
        self._sync_table_selection_from_vm()

        total = len(matched_ids)
        shown = len(visible_ids)
        if total > shown:
            self.result_count_label.configure(text=copy.RESULT_COUNT_FMT.format(total=total, shown=shown))
        else:
            self.result_count_label.configure(text=copy.RESULT_COUNT_EXACT_FMT.format(total=total))

        if cleared:
            self._show_toast(copy.BATCH_CLEARED_TOAST, duration_ms=3000)

        self._clear_local_fallback_strip()
        if self._search_mode == 0 and self._fallback_or_active:
            DfBanner(self.local_fallback_strip, copy.SEARCH_FALLBACK_OR_HINT, kind="info").pack(fill="x")
            self.local_fallback_strip.pack(fill="x", pady=(S(SPACE["xs"]), 0))

        self._refresh_empty_state()
        self._refresh_details()
        self._refresh_batch_bar()

        if show_status and not self._syncing and not self._ai_busy:
            query = self.search_var.get().strip()
            scope = _TYPE_TEXT.get(self.category_var.get(), copy.ALL_TYPES)
            keyword = copy.SEARCH_KEYWORD.format(query=query) if query else ""
            if not total:
                self._set_status(copy.SEARCH_NO_RESULTS.format(scope=scope, keyword=keyword))
            elif self._fallback_or_active:
                self._set_status(copy.SEARCH_FALLBACK_OR_HINT)
            else:
                self._set_status(copy.SEARCH_RESULTS.format(scope=scope, keyword=keyword, rows_count=total))
        return True

    # ------------------------------------------------------------------
    # Four empty states (handbook 4.1.9)
    # ------------------------------------------------------------------
    def _show_empty_state(self, icon_name: str, title: str, desc: str, actions) -> None:
        self.table.pack_forget()
        for child in self.empty_host.winfo_children():
            child.destroy()
        DfEmptyState(self.empty_host, icon_name, title, desc, actions=actions).pack(fill="both", expand=True)
        self.empty_host.pack(fill="both", expand=True)

    def _hide_empty_state(self) -> None:
        self.empty_host.pack_forget()
        if not self.table.winfo_manager():
            self.table.pack(fill="both", expand=True)

    def _show_ai_disabled_empty(self) -> None:
        self._show_empty_state(
            "lock",
            copy.EMPTY_AI_TITLE,
            copy.EMPTY_AI_DESC,
            actions=[
                (copy.EMPTY_AI_PRIMARY, self._open_settings),
                (copy.EMPTY_AI_SECONDARY, lambda: AIPrivacyDialog(self.root, app_dir=self._app_dir())),
            ],
        )

    def _refresh_empty_state(self) -> None:
        if self._search_mode == 1 and not self._ai_enabled:
            self._show_ai_disabled_empty()
            return
        if self._rows:
            self._hide_empty_state()
            return
        if self._total_library_count == 0:
            self._show_empty_state(
                "folder",
                copy.EMPTY_LIB_TITLE,
                copy.EMPTY_LIB_DESC,
                actions=[
                    (copy.EMPTY_LIB_PRIMARY, self._open_library),
                    (copy.EMPTY_LIB_SECONDARY, self._open_onboarding),
                ],
            )
            return
        query = self.search_var.get().strip()
        if query:
            actions = []
            if self.tags_and_name_only.get():
                actions.append((copy.EMPTY_SEARCH_INCLUDE_SUMMARY, self._enable_summary_search))
            if self._ai_enabled:
                actions.append((copy.EMPTY_SEARCH_TRY_AI, self._switch_to_ai_search_with_query))
            self._show_empty_state(
                "search",
                copy.EMPTY_SEARCH_TITLE_FMT.format(query=query),
                copy.EMPTY_SEARCH_DESC,
                actions=actions,
            )
            return
        type_label = _TYPE_TEXT.get(self.category_var.get(), copy.ALL_TYPES)
        state_idx = _STATUS_CODES.index(self.state_filter.get()) if self.state_filter.get() in _STATUS_CODES else 0
        scope_text = f"{type_label} · {_STATUS_LABELS[state_idx]}"
        self._show_empty_state(
            "filter",
            copy.EMPTY_FILTER_TITLE,
            copy.EMPTY_FILTER_DESC_FMT.format(scope=scope_text),
            actions=[(copy.EMPTY_FILTER_CLEAR, self._clear_filters)],
        )

    def _enable_summary_search(self) -> None:
        self.tags_and_name_only.set(False)
        self._on_only_name_tags_toggle()

    def _switch_to_ai_search_with_query(self) -> None:
        self.mode_segmented.select(1)
        self._ai_search()

    def _clear_filters(self) -> None:
        self._pick_type("all")
        self.state_filter.set("all")
        self._ai_preferred_category = ""
        self._set_date_range("", "", refresh=False)
        self._refresh_results()

    def _filter_to_empty(self) -> None:
        self.state_filter.set("empty")
        self._refresh_results()

    # ------------------------------------------------------------------
    # Unified selection model & sticky bottom batch bar (4.1.4 / 4.1.5)
    # ------------------------------------------------------------------
    def _sync_table_selection_from_vm(self) -> None:
        self._checked = {
            key: self._matched_rows[key]["path"]
            for key in self.selection_vm.checked_ids
            if key in self._matched_rows
        }
        visible_checked = self.selection_vm.checked_ids & self.table.rows.keys()
        self.table.set_checked(visible_checked, notify=False)
        self.table.set_header_counts(len(self.selection_vm.checked_ids), len(self.selection_vm.matched_ids))
        if self.selection_vm.focused_id in self.table.rows:
            self.table.view(self.selection_vm.focused_id, notify=False)
        else:
            self.table.view(None, notify=False)

    def _on_table_view(self, key: str | None) -> None:
        if key is None:
            self.selection_vm.focused_id = None
        else:
            self.selection_vm.focus_row(key)
        self._refresh_details()

    def _on_table_check(self, visible_checked: frozenset[str]) -> None:
        hidden_checked = self.selection_vm.checked_ids - set(self.table.rows.keys())
        self.selection_vm.checked_ids = set(hidden_checked) | set(visible_checked)
        self._sync_table_selection_from_vm()
        self._refresh_batch_bar()

    def _on_table_open(self, key: str) -> None:
        row = self._rows.get(key)
        if row:
            self._open_path(row["path"])

    def _on_table_hover(self, key: str | None) -> None:
        row = self._rows.get(key) if key else None
        if row and row.get("path"):
            folder = os.path.dirname(str(row["path"]))
            self._hover_folder = folder
            self.index_status.configure(text=copy.STATUSBAR_HOVER_FOLDER_FMT.format(folder=folder))
        else:
            self._hover_folder = ""
            self.index_status.configure(text=copy.STATUSBAR_LIBRARY_FMT.format(total=self._total_library_count))

    def _on_extra_columns_changed(self, cols: tuple[str, ...]) -> None:
        self._extra_columns = tuple(cols)
        self._update_config(extra_columns=list(cols))

    def _on_check_menu_action(self, action: str) -> None:
        if action == "visible":
            self.selection_vm.select_visible()
        elif action == "top_100":
            self.selection_vm.clear_selection()
            self.selection_vm.select_top_n(100)
        elif action == "top_200":
            self.selection_vm.clear_selection()
            self.selection_vm.select_top_n(200)
        elif action == "top_500":
            self.selection_vm.clear_selection()
            self.selection_vm.select_top_n(500)
        elif action == "all_matched":
            self.selection_vm.select_all_matched()
        elif action == "clear":
            self.selection_vm.clear_selection()
        self._sync_table_selection_from_vm()
        self._refresh_batch_bar()

    def _on_table_context(self, menu: tk.Menu, _targets, clicked_key: str) -> None:
        name_lookup = {k: r.get("name", k) for k, r in self._matched_rows.items()}
        ctx = self.selection_vm.resolve_context_target(clicked_key, name_lookup=name_lookup)
        paths = tuple(
            self._matched_rows[k]["path"]
            for k in ctx.target_ids
            if k in self._matched_rows
        )
        if not paths:
            return

        menu.add_command(label=ctx.header_text, state="disabled")
        menu.add_command(label=copy.DETAIL_OPEN, command=lambda ps=paths: [self._open_path(p) for p in ps[:5]])
        if not ctx.is_batch:
            menu.add_command(label=copy.DETAIL_OPEN_FOLDER, command=lambda p=paths[0]: self._reveal_path(p))
            menu.add_command(label=copy.DETAIL_COPY_PATH, command=lambda p=paths[0]: self._copy_path(p))
        menu.add_separator()
        menu.add_command(label=copy.DETAIL_EDIT, command=lambda ps=paths: self._open_tag_dialog_for(ps))

        ai_sub = flat_menu(menu)
        for mode, label_text in (
            ("smart", copy.AI_MENU_SMART),
            ("coarse", copy.AI_MENU_FAST),
            ("fine", copy.AI_MENU_FINE),
            ("direct", copy.AI_MENU_DEEP),
        ):
            ai_sub.add_command(
                label=label_text,
                command=lambda m=mode, ps=paths: self._start_ai_flow(m, paths=ps),
            )
        menu.add_cascade(label=copy.BATCH_AI_ACTION, menu=ai_sub)
        menu.add_separator()
        menu.add_command(label=copy.BATCH_DELETE_ACTION, command=lambda ids=ctx.target_ids: self._open_delete_dialog_for_ids(ids))

    def _refresh_batch_bar(self) -> None:
        for child in self.batch_bar.winfo_children():
            child.destroy()
        summary = self.selection_vm.summary()
        if summary.total_checked <= 0:
            self.batch_bar.pack_forget()
            return

        if not self.batch_bar.winfo_manager():
            self.batch_bar.pack(side="bottom", before=self.list_host, fill="x", pady=(S(SPACE["xs"]), 0))

        row = tk.Frame(self.batch_bar, bg=C["bg.surface"], bd=0)
        row.pack(fill="both", expand=True, padx=S(SPACE["s"]))

        tk.Label(
            row, text=summary.banner_text, bg=C["bg.surface"], fg=C["text.primary"],
            font=font_tuple("bodyStrong"), bd=0,
        ).pack(side="left", padx=(S(SPACE["xs"]), S(SPACE["s"])))

        if summary.hidden_checked > 0:
            DfButton(
                row, copy.BATCH_VIEW_LIST, self._open_checked_list_dialog,
                variant="link", size="sm", background=C["bg.surface"],
            ).pack(side="left", padx=(0, S(SPACE["s"])))

        checked_paths = tuple(self._checked.values())
        if self._ai_enabled:
            ai_btn = DfButton(
                row, copy.BATCH_AI_ACTION,
                lambda ps=checked_paths: self._start_ai_flow("smart", paths=ps),
                variant="ai", size="sm", dropdown=True,
            )
            ai_btn.dropdown_command = lambda b=ai_btn, ps=checked_paths: self._popup_ai_menu(b, ps)
            ai_btn.pack(side="left", padx=(0, S(SPACE["xs"])))
        else:
            locked_btn = DfButton(
                row, copy.BATCH_AI_ACTION, self._show_ai_disabled_empty,
                icon="lock", variant="secondary", size="sm",
            )
            locked_btn.pack(side="left", padx=(0, S(SPACE["xs"])))
            tk.Label(
                row, text=copy.AI_NOT_ENABLED_SHORT, bg=C["bg.surface"], fg=C["text.tertiary"],
                font=font_tuple("caption"), bd=0,
            ).pack(side="left", padx=(0, S(SPACE["s"])))

        DfButton(
            row, copy.BATCH_TAG_ACTION, lambda ps=checked_paths: self._open_tag_dialog_for(ps),
            variant="secondary", size="sm",
        ).pack(side="left", padx=(0, S(SPACE["xs"])))

        DfButton(
            row, copy.BATCH_DELETE_ACTION, self._confirm_removal,
            variant="secondary", size="sm",
        ).pack(side="left", padx=(0, S(SPACE["xs"])))

        DfButton(
            row, copy.BATCH_CLEAR_ACTION, lambda: self._on_check_menu_action("clear"),
            variant="link", size="sm", background=C["bg.surface"],
        ).pack(side="left", padx=(0, S(SPACE["xs"])))

        if summary.duplicate_hint:
            tk.Label(
                row, text=summary.duplicate_hint, bg=C["bg.surface"], fg=C["text.secondary"],
                font=font_tuple("caption"), anchor="w", bd=0,
            ).pack(side="left", fill="x", expand=True, padx=(S(SPACE["s"]), 0))

    def _popup_ai_menu(self, button: DfButton, paths: tuple[str, ...]) -> None:
        menu = flat_menu(button)
        for mode, label_text in (
            ("smart", copy.AI_MENU_SMART),
            ("coarse", copy.AI_MENU_FAST),
            ("fine", copy.AI_MENU_FINE),
            ("direct", copy.AI_MENU_DEEP),
        ):
            menu.add_command(label=label_text, command=lambda m=mode, ps=paths: self._start_ai_flow(m, paths=ps))
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()
        menu.bind("<Unmap>", lambda _e: menu.after_idle(menu.destroy))

    def _open_checked_list_dialog(self) -> None:
        items = [(k, self._matched_rows[k]["path"]) for k in self.selection_vm.delete_target_ids() if k in self._matched_rows]

        def on_uncheck(key: str):
            self.selection_vm.uncheck(key)
            self._sync_table_selection_from_vm()
            self._refresh_batch_bar()

        CheckedListDialog(self.root, items, on_uncheck=on_uncheck, app_dir=self._app_dir())

    def _on_escape(self, _event=None):
        if self._drawer_open:
            self._close_task_drawer()
            return "break"
        action = self.selection_vm.handle_escape()
        if action == "cleared_selection":
            self._sync_table_selection_from_vm()
            self._refresh_batch_bar()
        else:
            self.search_var.set("")
            self._active_ai_search = False
            self._ai_preferred_category = ""
            self._set_date_range("", "", refresh=False)
            self._refresh_results()
        return "break"

    def _shortcut_edit_tags(self, _event=None):
        ids = self.selection_vm.delete_target_ids()
        paths = tuple(self._matched_rows[k]["path"] for k in ids if k in self._matched_rows)
        if paths:
            self._open_tag_dialog_for(paths)
        return "break"

    # ------------------------------------------------------------------
    # Detail panel sync
    # ------------------------------------------------------------------
    def _detail_row(self) -> dict | None:
        fid = self.selection_vm.focused_id
        if fid and fid in self._matched_rows:
            return self._matched_rows[fid]
        return None

    def _refresh_details(self) -> None:
        row = self._detail_row()
        if row is None:
            self.details.show(None)
            return
        key = _path_key(row["path"])
        sv = self._status_for_row(row)
        copies = ()
        if self.db is not None and row.get("duplicate_count"):
            try:
                copies = tuple(self.db.duplicate_paths(row.get("content_hash", ""), row["path"]))
            except Exception:
                copies = ()
        self.details.show(
            row,
            sv,
            copies,
            ai_enabled=self._ai_enabled,
            failure_reason=self._last_failure_reason.get(key, ""),
        )

    # ------------------------------------------------------------------
    # File actions: open / reveal / copy / tag
    # ------------------------------------------------------------------
    def _open_path(self, path: str) -> None:
        if not path:
            return
        try:
            os.startfile(path)
        except FileNotFoundError:
            self._set_status(copy.FILE_MISSING.format(path=path), error=True)
        except OSError as exc:
            self._set_status(copy.OPEN_ERROR.format(exc=exc), error=True)

    def _reveal_path(self, path: str) -> None:
        if not path:
            return
        try:
            if os.path.isdir(path):
                subprocess.Popen(["explorer", path])
            else:
                subprocess.Popen(["explorer", "/select,", path])
        except OSError as exc:
            self._set_status(copy.REVEAL_ERROR.format(exc=exc), error=True)

    def _copy_path(self, path: str) -> None:
        if not path:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(path)
        self._show_toast(copy.DETAIL_PATH_COPIED, duration_ms=2000)

    def _open_data_folder(self) -> None:
        folder = os.path.dirname(self._config_path())
        os.makedirs(folder, exist_ok=True)
        self._reveal_path(folder)

    def _open_tag_dialog_for(self, paths: Iterable[str]) -> None:
        target_paths = [str(p) for p in paths if p]
        if not target_paths:
            return
        try:
            from ui.tag_dialog import show_tag_dialog
        except Exception as exc:
            self._set_status(copy.TAG_WINDOW_ERROR.format(exc=exc), error=True)
            return
        if self._tag_dialog_busy:
            return
        self._tag_dialog_busy = True
        try:
            show_tag_dialog(target_paths, self.db_path, master=self.root)
        except Exception as exc:
            self._set_status(copy.TAG_FILES_ERROR.format(exc=exc), error=True)
            return
        finally:
            self._tag_dialog_busy = False
        self._index_changed()

    # ------------------------------------------------------------------
    # Safe delete flow (handbook 4.6)
    # ------------------------------------------------------------------
    def _confirm_removal(self) -> None:
        if self._removing or self.db is None or refocus(self._remove_dialog):
            return
        scope = self.selection_vm.delete_scope()
        if not scope.target_ids:
            owned_message(self.root, messagebox.showinfo, copy.REMOVE_SELECTED_FILES, copy.REMOVE_SELECTION_REQUIRED)
            return
        self._open_delete_dialog_for_ids(scope.target_ids)

    def _open_delete_dialog_for_ids(self, target_ids: Iterable[str]) -> None:
        ids = tuple(target_ids)
        paths = tuple(self._matched_rows[k]["path"] for k in ids if k in self._matched_rows)
        dup_paths: list[str] = []
        if self.db is not None:
            for k in ids:
                row = self._matched_rows.get(k)
                if row and row.get("duplicate_count"):
                    try:
                        dup_paths.extend(self.db.duplicate_paths(row.get("content_hash", ""), row["path"]))
                    except Exception:
                        pass
        self._open_delete_dialog(paths, duplicate_paths=dup_paths)

    def _open_delete_dialog(self, paths: Iterable[str], *, duplicate_paths: Iterable[str] = ()) -> None:
        target_paths = tuple(dict.fromkeys(str(p) for p in paths if p))
        if not target_paths or self._removing or self.db is None:
            return
        self._remove_dialog = DeleteConfirmDialog(
            self.root,
            target_paths,
            duplicate_paths=duplicate_paths,
            on_confirm=self._execute_removal,
            app_dir=self._app_dir(),
        )

    def _execute_removal(self, decision: DeleteDecision) -> None:
        if not decision.paths or self.db is None:
            return
        self._removing = True
        owner = self.root.winfo_id()
        task_rec = self.task_vm.submit_task("remove", copy.REMOVE_TASK, decision.paths)
        self.task_vm.start_task(task_rec.task_id)
        self._refresh_task_indicators()

        def worker():
            try:
                removed, failed = remove_selected(self.db, decision.paths, recycle=decision.recycle, owner=owner)
            except Exception as exc:
                removed, failed = [], [(copy.REMOVE_TASK, str(exc))]
            self._post(self._removal_done, task_rec.task_id, removed, failed, decision.recycle)

        threading.Thread(target=worker, daemon=True).start()

    def _removal_done(self, task_id: str, removed: list[str], failed: list[tuple[str, str]], recycle: bool) -> None:
        self._removing = False
        self.task_vm.complete_task(
            task_id,
            {"succeeded": len(removed), "failed": len(failed), "failures": failed},
        )
        for path in removed:
            self.selection_vm.uncheck(_path_key(path))
        self._index_changed()

        if failed:
            src = "recycle" if recycle else "remove"
            failure_items = [classify_failure(p, err, source=src) for p, err in failed]
            self.task_drawer.add_failures(failure_items)
            msg = (
                copy.DELETE_TOAST_RECYCLE_PARTIAL_FMT.format(removed=len(removed), failed=len(failed))
                if recycle
                else copy.DELETE_TOAST_LIBRARY_PARTIAL_FMT.format(removed=len(removed), failed=len(failed))
            )
            self._show_toast(msg, duration_ms=4500, action=(copy.STATUSBAR_VIEW, lambda: self._open_task_drawer("attention")))
            self._set_status(msg, error=True)
        else:
            msg = (
                copy.DELETE_TOAST_RECYCLE_OK_FMT.format(removed=len(removed))
                if recycle
                else copy.DELETE_TOAST_LIBRARY_OK_FMT.format(removed=len(removed))
            )
            self._show_toast(msg, duration_ms=3000)
            self._set_status(msg)
        self._refresh_task_indicators()

    def _remove_missing_from_library(self, paths: tuple[str, ...]) -> None:
        if not paths or self.db is None:
            return
        self._execute_removal(DeleteDecision(recycle=False, paths=paths, include_duplicates=False))

    # ------------------------------------------------------------------
    # AI search (handbook 4.1.3)
    # ------------------------------------------------------------------
    def _ai_search(self) -> None:
        if self._ai_busy or not self._require_ai():
            return
        query = self.search_var.get().strip()
        if not query:
            self._set_status(copy.AI_QUERY_REQUIRED, error=True)
            self.search_entry.focus_set()
            return
        self._ai_busy = True
        self._last_ai_query = query
        self._clear_ai_search_strip()
        DfBanner(self.ai_search_strip, copy.AI_SEARCH_PARSING_BANNER, kind="ai").pack(fill="x")
        self._set_status(copy.AI_QUERY_STARTING, busy=True)

        def worker() -> None:
            parsed = {}
            error = ""
            try:
                from core.ai_client import parse_nl_query

                cli = load_config(self._config_path()).get("doubao_exe")
                with self.quota.task("search", allowed=lambda: ai_allowed(self._config_path())):
                    parsed = parse_nl_query(query, doubao_exe=cli) or {}
            except Exception as exc:
                error = str(exc)
            self._post(self._ai_search_done, query, parsed, error)

        threading.Thread(target=worker, daemon=True).start()

    def _ai_search_done(self, query: str, parsed: dict, error: str) -> None:
        self._ai_busy = False
        self._refresh_ai_status()
        self._refresh_quota()
        self._clear_ai_search_strip()

        if error:
            DfBanner(
                self.ai_search_strip,
                copy.AI_SEARCH_FAIL_BANNER,
                kind="danger",
                actions=[
                    (copy.AI_SEARCH_FALLBACK_LOCAL, lambda q=query: self._fallback_to_local_search(q)),
                    (copy.AI_SEARCH_RETRY, self._ai_search),
                ],
            ).pack(fill="x")
            self._set_status(copy.AI_QUERY_FALLBACK.format(error=error), error=True)
            return

        keywords = (
            parsed.get("keywords")
            or parsed.get("query")
            or parsed.get("terms")
            or parsed.get("keyword")
            or []
        )
        if isinstance(keywords, (list, tuple)):
            keyword_text = " ".join(str(k).strip() for k in keywords if str(k).strip())
        else:
            keyword_text = str(keywords).strip()

        category = str(parsed.get("category") or "all").strip().lower()
        category_explicit = bool(parsed.get("category_explicit", False))
        if category_explicit and category in _TYPE_TEXT and category != "all":
            self._pick_type(category)
            self._ai_preferred_category = ""
        else:
            self._pick_type("all")
            self._ai_preferred_category = category if (category in _TYPE_TEXT and category != "all") else ""
        self._active_ai_search = True
        self._set_sort_mode("relevance")
        if keyword_text:
            self.search_var.set(keyword_text)
        self._set_date_range(
            str(parsed.get("date_from") or "").strip(),
            str(parsed.get("date_to") or "").strip(),
            refresh=False,
        )
        date_hint = f"{self._date_from} ~ {self._date_to}".strip(" ~")

        parts = []
        if keyword_text:
            parts.append(copy.AI_SEARCH_KEYWORD_PART_FMT.format(keywords=keyword_text))
        if date_hint:
            parts.append(copy.AI_SEARCH_DATE_PART_FMT.format(date_range=date_hint))
        if category_explicit and category in _TYPE_TEXT and category != "all":
            parts.append(copy.AI_SEARCH_TYPE_PART_FMT.format(label=_TYPE_TEXT[category]))
        elif self._ai_preferred_category in _TYPE_TEXT:
            parts.append(copy.AI_SEARCH_PREFERRED_TYPE_FMT.format(label=_TYPE_TEXT[self._ai_preferred_category]))

        DfBanner(
            self.ai_search_strip,
            copy.AI_SEARCH_PARSED_FMT.format(summary=" · ".join(parts) or query),
            kind="info",
            actions=[
                (copy.AI_SEARCH_EDIT_CONDITIONS, self._focus_search),
                (copy.AI_SEARCH_SWITCH_LOCAL, lambda q=keyword_text or query: self._fallback_to_local_search(q)),
            ],
        ).pack(fill="x")

        if self._refresh_results(show_status=False):
            self._set_status(copy.AI_QUERY_RESULTS.format(note=" · ".join(parts) or query, rows_count=len(self._rows)))

    def _fallback_to_local_search(self, query: str) -> None:
        self.search_var.set(query)
        self.mode_segmented.select(0)

    # ------------------------------------------------------------------
    # AI organize flow via ai_planner + AIConfirmDialog + TaskCenterVM
    # ------------------------------------------------------------------
    def _build_records_for_paths(self, paths: Iterable[str]) -> list[dict]:
        records = []
        for path in paths:
            key = _path_key(path)
            row = self._matched_rows.get(key)
            if row is None and self.db is not None:
                row = self.db.get_item(path)
            if row is None:
                row = {"path": path, "name": os.path.basename(path), "ai_level": "none"}
            rec = dict(row)
            rec["is_reading"] = key in self._ai_reading
            rec["ai_failed"] = key in self._ai_failed
            rec["rate_limited"] = key in self._ai_rate_limited
            rec["last_failed_mode"] = self._last_failed_mode.get(key, "")
            records.append(rec)
        return records

    def _start_ai_flow(self, mode: str, *, paths: Iterable[str] | None = None,
                       force_reread: bool = False, skip_confirm: bool = False) -> None:
        if self.db is None:
            return
        if not self._ai_enabled:
            self._show_ai_disabled_empty()
            return
        target_paths = tuple(paths) if paths is not None else tuple(self._checked.values())
        if not target_paths:
            if mode == "coarse":
                target_paths = tuple(r["path"] for r in self._search_rows(pending_only=True) if not r.get("is_dir"))
            if not target_paths:
                owned_message(self.root, messagebox.showinfo, copy.AI_SELECT_FILES,
                              copy.AI_SELECTION_REQUIRED.format(count=copy.BATCH_AI_ACTION))
                return

        cfg = load_config(self._config_path())
        today_calls = int(self.quota.today().get("calls", 0))
        records = self._build_records_for_paths(target_paths)
        plan = build_ai_plan(
            records,
            mode=mode,
            force_reread=force_reread,
            skip_confirm_under_50=bool(cfg.get("ai_skip_confirm_under_50", False)) or skip_confirm,
            ai_enabled=self._ai_enabled,
            today_ai_calls=today_calls,
        )

        if plan.pending_deep_read and plan.total_to_send == 0:
            items = [
                classify_failure(p, "本地未提取到正文", source="ai", is_read_failed=True)
                for p in plan.pending_deep_read
            ]
            self.task_drawer.add_failures(items)

        if plan.confirm_required and not skip_confirm:
            dialog = AIConfirmDialog(
                self.root,
                plan,
                today_calls=today_calls,
                on_open_credits=self._open_credits,
                app_dir=self._app_dir(),
            )
            self.root.wait_window(dialog)
            if dialog.confirmed_plan is None:
                return
            if dialog.remember_skip_var.get() and plan.allow_remember_skip_confirm:
                self._update_config(ai_skip_confirm_under_50=True)
            plan = dialog.confirmed_plan

        if plan.total_to_send <= 0:
            if plan.pending_deep_read:
                self._open_task_drawer("attention", filter_category=CAT_READ_FAILED)
            else:
                self._show_toast(copy.AI_CONFIRM_NOTHING_TO_SEND)
            return

        self._enqueue_plan(plan)

    def _enqueue_plan(self, plan: AIPlan) -> None:
        if plan.pending_deep_read:
            items = [
                classify_failure(p, "本地未提取到正文", source="ai", is_read_failed=True)
                for p in plan.pending_deep_read
            ]
            self.task_drawer.add_failures(items)

        batches = (
            ("coarse", (*plan.coarse_items, *plan.retry_coarse_items)),
            ("fine", (*plan.fine_items, *plan.retry_fine_items)),
            ("direct", plan.direct_items),
        )
        enqueued_any = False
        for level, paths in batches:
            if not paths:
                continue
            title = f"{_AI_NAMES[level]} {len(paths):,} 个文件"
            rec = self.task_vm.submit_task(level, title, paths)
            self._pending_task_queue.append((rec.task_id, paths, level))
            enqueued_any = True

        if enqueued_any:
            if self._tag_stop is not None:
                self._show_toast(copy.TASK_QUEUED_TOAST)
            else:
                self._pump_next_ai_task()
            self._refresh_task_indicators()

    def _pump_next_ai_task(self) -> None:
        if self._tag_stop is not None or not self._pending_task_queue:
            return
        task_id, paths, level = self._pending_task_queue.popleft()
        self._start_ai_tag(level, paths=list(paths), task_id=task_id)

    def _confirm_reread_all(self) -> None:
        if self._tag_stop is not None or self.db is None or not self._require_ai():
            return
        owner = self._settings_win if self._settings_win and self._settings_win.winfo_exists() else self.root
        paths = [row["path"] for row in self.db.search(limit=None) if not row["is_dir"]]
        if not paths:
            owned_message(owner, messagebox.showinfo, copy.REREAD_ALL_TITLE, copy.REREAD_NO_FILES)
            return
        if owned_message(owner, messagebox.askyesno, copy.REREAD_ALL_TITLE,
                         copy.REREAD_CONFIRM_COUNT.format(paths_count=len(paths))):
            self._start_ai_tag("fine", paths=paths)

    def _start_ai_tag(self, level: str, *, paths: list[str] | None = None, task_id: str | None = None) -> None:
        from core.library import ai_tag_documents

        if self._tag_stop is not None or self.db is None or not self._require_ai():
            return
        name = _AI_NAMES[level]
        paths = list(self._checked.values()) if paths is None else list(paths)
        if not paths:
            if level == "coarse":
                paths = [r["path"] for r in self._search_rows(pending_only=True) if not r.get("is_dir")]
            if not paths:
                self._set_status(copy.FAST_NO_PENDING_FILES)
                return

        if task_id is None:
            rec = self.task_vm.submit_task(level, f"{name} {len(paths):,} 个文件", paths)
            task_id = rec.task_id
        self.task_vm.start_task(task_id)
        self._active_task_id = task_id

        cli = load_config(self._config_path()).get("doubao_exe")
        stop = self._tag_stop = threading.Event()
        self._tag_level = level
        self.feedback.begin(copy.PREPARE_AI_COUNT.format(name=name, paths_count=len(paths)))
        self._set_status(copy.PREPARE_AI.format(name=name), busy=True)
        self._refresh_task_indicators()

        def worker():
            failures = []
            done = failure_count = 0
            error = ""
            complete_summary = {}

            def on_item(path, meta, item_error):
                nonlocal done, failure_count
                usage.files += 1
                if item_error is not None:
                    failure_count += 1
                    if len(failures) < 200:
                        failures.append((path, item_error[:1200]))
                elif meta is not None:
                    done += 1
                self._post_ai(self._ai_tag_item_done, path, item_error)

            def on_complete(summary):
                nonlocal complete_summary
                complete_summary = dict(summary or {})

            try:
                with self.quota.task(level, allowed=lambda: ai_allowed(self._config_path())) as usage:
                    ai_tag_documents(
                        self.db, paths, cli, force=True, ai_level=level, cancelled=stop.is_set,
                        failure_limit=0,
                        on_start=lambda group: self._post_ai(self._ai_tag_started, group),
                        on_item=on_item,
                        on_progress=lambda *state: self._post_ai(self._ai_progress, *state),
                        on_grouped=lambda count: self._post_ai(self.feedback.set_grouped, count),
                        on_log=lambda line: self._post_ai(self._pending_ai_logs.append, line),
                        on_complete=on_complete,
                    )
            except DoubaoError as exc:
                error = str(exc)
            except Exception as exc:
                error = str(exc)
            self._post_ai(
                self._ai_tag_finished, done, failures, stop.is_set(), error, failure_count, complete_summary,
            )

        threading.Thread(target=worker, daemon=True).start()

    def _ai_tag_started(self, group) -> None:
        for path in group:
            key = _path_key(path)
            self._ai_failed.discard(key)
            self._ai_rate_limited.discard(key)
            self._ai_reading.add(key)
            if key in self._rows:
                self._pending_row_refreshes[key] = path
        if self._active_task_id and group:
            active = self.task_vm.active_task
            if active is not None:
                self.task_vm.update_progress(self._active_task_id, active.done, active.total, group[0])
        if self._tag_stop is not None and not self._tag_stop.is_set() and group:
            self._set_status(copy.AI_READING_FILE.format(count=os.path.basename(group[0])), busy=True)

    def _ai_tag_item_done(self, path: str, error: str | None) -> None:
        key = _path_key(path)
        self._ai_reading.discard(key)
        self._ai_failed.discard(key)
        self._ai_rate_limited.discard(key)
        if error:
            level = self._tag_level or "fine"
            item = classify_failure(path, error, source="ai", last_ai_mode=level)
            self._last_failed_mode[key] = level
            self._last_failure_reason[key] = item.plain_reason
            if item.category == "rate_limited":
                self._ai_rate_limited.add(key)
            elif item.category == "ai_failed":
                self._ai_failed.add(key)
            self._pending_ai_logs.append(f"{os.path.basename(path)}：{error}")
        if key in self._rows:
            self._pending_row_refreshes[key] = path

    def _ai_progress(self, done: int, total: int, part: int, parts: int) -> None:
        self._pending_progress_state = (done, total, part, parts)
        if self._active_task_id:
            active = self.task_vm.active_task
            cur = active.current_item if active else ""
            self.task_vm.update_progress(self._active_task_id, done, total, cur)
        if done:
            self._pending_overview_refresh = True
            if self.state_filter.get() in ("none", "coarse", "fine", "read_failed", "empty"):
                self._pending_results_refresh = True

    def _ai_tag_finished(self, done: int, failures, stopped: bool, error: str,
                         failure_count=None, complete_summary=None) -> None:
        self._flush_pending_progress()
        if self._pending_ai_logs:
            self.feedback.write_many(self._pending_ai_logs)
            self._pending_ai_logs.clear()
        failure_count = len(failures) if failure_count is None else failure_count
        self._pending_row_refreshes.clear()
        self._pending_overview_refresh = False
        self._pending_results_refresh = False
        self._pending_progress_state = None
        level = self._tag_level or "fine"
        name = _AI_NAMES.get(level, copy.AI_FINE_NAME)
        task_id = self._active_task_id
        self._tag_stop = self._tag_level = self._active_task_id = None
        self._ai_reading.clear()
        self.feedback.finish()
        self._pending_results_refresh = True
        self._pending_overview_refresh = True

        rate_limited = bool(error.startswith(RATE_LIMIT_MESSAGE))
        if task_id:
            summary_payload = dict(complete_summary or {})
            summary_payload.setdefault("succeeded", done)
            summary_payload.setdefault("failed", failure_count)
            summary_payload.setdefault("failures", failures)
            summary_payload.setdefault("stopped", stopped)
            summary_payload.setdefault("error", error)
            summary_payload.setdefault("rate_limited", rate_limited)
            self.task_vm.complete_task(task_id, summary_payload)

        if failures:
            failure_items = [classify_failure(p, err, source="ai", last_ai_mode=level) for p, err in failures]
            self.task_drawer.add_failures(failure_items)

        summary = copy.AI_TASK_SUMMARY.format(
            name=name,
            count=copy.AI_STOPPED if stopped else copy.AI_FINISHED,
            done=done,
            failure_count=failure_count,
        )
        self.feedback.write(summary)
        if error:
            self.feedback.write(error)
        self._set_status(copy.AI_RATE_LIMIT if rate_limited else summary, error=bool(failures or error))

        toast_msg = copy.TASK_DONE_TOAST_FMT.format(succeeded=done, failed=failure_count)
        action = (copy.STATUSBAR_VIEW, lambda: self._open_task_drawer("attention" if failure_count else "progress"))
        self._show_toast(toast_msg, duration_ms=4000, action=action)

        self._refresh_task_indicators()
        if not stopped and not rate_limited:
            self._pump_next_ai_task()

    def _stop_active_task(self, _task_id: str) -> None:
        if self._tag_stop is not None:
            self._tag_stop.set()
            self._set_status(copy.AI_STOP_HINT, busy=True)

    def _resume_task(self, task_id: str) -> None:
        payload = self.task_vm.build_resume_payload(task_id)
        if not payload:
            return
        kind = payload["kind"]
        paths = payload["paths"]
        if kind in ("coarse", "fine", "direct") and paths:
            self._start_ai_flow(kind, paths=paths)

    def _view_task_result(self, task: TaskRecord) -> None:
        if task.failed > 0:
            self._open_task_drawer("attention")
        else:
            self._open_task_drawer("logs")

    def _retry_failed_ai_items(self, items: tuple[FailureItem, ...]) -> None:
        """Retry AI failures using their original mode — never auto-upgrading to deep read."""
        by_mode: dict[str, list[str]] = {}
        for item in items:
            mode = item.last_ai_mode if item.last_ai_mode in ("coarse", "fine") else "fine"
            by_mode.setdefault(mode, []).append(item.path)
        for mode, paths in by_mode.items():
            self._start_ai_flow(mode, paths=paths)

    # ------------------------------------------------------------------
    # Folder sync (handbook 4.1.2)
    # ------------------------------------------------------------------
    def _sync_clicked(self) -> None:
        from core.scanner import sync_directories

        if self._syncing:
            return
        if self.db is None:
            self._set_status(copy.SYNC_DATABASE_ERROR, error=True)
            return
        roots = load_config(self._config_path()).get("watch_dirs", [])
        if not roots:
            self._set_status(copy.SYNC_CONFIGURE_FOLDERS, error=True)
            return
        self._syncing = True
        self.refresh_btn.set_text(copy.FILTER_REFRESHING_BTN)
        self.refresh_btn.set_enabled(False)
        rec = self.task_vm.submit_task("sync", copy.CHECK_FOLDER_CHANGES, total=len(roots))
        self.task_vm.start_task(rec.task_id)
        self._set_status(copy.SYNC_STARTING, busy=True)
        self._refresh_task_indicators()

        def worker():
            result, error = {}, ""
            try:
                if not any(os.path.isdir(root) for root in roots):
                    raise OSError(copy.SYNC_NO_ACCESSIBLE_FOLDERS)
                result = sync_directories(self.db, roots)
            except Exception as exc:
                error = str(exc)
            try:
                self.db.record_sync(datetime.now().isoformat(timespec="seconds"), not error)
            except Exception as exc:
                error = copy.SYNC_RECORD_ERROR.format(error=error, exc=exc).strip()
            self._post(self._sync_done, rec.task_id, result, error)

        threading.Thread(target=worker, daemon=True).start()

    def _sync_done(self, task_id: str, result: dict, error: str) -> None:
        self._syncing = False
        self.refresh_btn.set_text(copy.FILTER_REFRESH_BTN)
        self.refresh_btn.set_enabled(True)
        self.task_vm.complete_task(
            task_id,
            {"succeeded": int(result.get("updated", 0)), "error": error},
        )
        self._refresh_results(show_status=False)
        self._refresh_overview()
        if error:
            msg = copy.SYNC_ERROR.format(error=error)
            self._set_status(msg, error=True)
            self._show_toast(msg, duration_ms=4000)
            return
        msg = copy.SYNC_RESULT.format(
            updated=result["updated"],
            removed=result["removed"],
            new_documents=result["new_documents"],
        )
        self._set_status(msg)
        self._show_toast(msg, duration_ms=4000)

    # ------------------------------------------------------------------
    # Event loop throttling & coalesced UI refresh (preserved from V2.7.4)
    # ------------------------------------------------------------------
    def _poll_data_version(self) -> None:
        self._refresh_quota()
        if self.db is not None:
            try:
                current = self.db.data_version()
                if current != self._data_version and self._refresh_results(show_status=False):
                    self._data_version = current
                    self._refresh_overview()
            except Exception as exc:
                self._set_status(copy.LIBRARY_UPDATE_ERROR.format(exc=exc), error=True)
        self._version_job = self.root.after(1500, self._poll_data_version)

    def _poll_events(self) -> None:
        if self._tray_quit_requested.is_set() or (
            self._quit_requested is not None and self._quit_requested.is_set()
        ):
            self._tray_quit_requested.clear()
            if self._quit_requested is not None:
                self._quit_requested.clear()
            self._quit()
            if self._closed:
                return
        if self._show_requested is not None and self._show_requested.is_set():
            self._show_requested.clear()
            self._show_window()
        deadline = time.monotonic() + 0.025
        for _ in range(40):
            try:
                action, args = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                action(*args)
            except Exception as exc:
                self._set_status(copy.UPDATE_UI_ERROR.format(exc=exc), error=True)
            if getattr(self, "_closed", False):
                return
            if time.monotonic() >= deadline:
                break
        try:
            self._flush_pending_ui(deadline=deadline)
        except Exception as exc:
            self._set_status(copy.REFRESH_UI_ERROR.format(exc=exc), error=True)
        if getattr(self, "_closed", False):
            return
        self._event_job = self.root.after(80, self._poll_events)

    def _flush_pending_progress(self) -> None:
        if self._pending_progress_state is not None:
            done, total, part, parts = self._pending_progress_state
            self._pending_progress_state = None
            self.feedback.set_progress(done, total, part, parts, copy.BATCH_UNIT)
            self._refresh_task_indicators()

    def _flush_pending_ui(self, *, deadline=float("inf")) -> None:
        if self._pending_ai_logs:
            self.feedback.write_many(self._pending_ai_logs)
            self._pending_ai_logs.clear()
        self._flush_pending_progress()
        now = time.monotonic()
        if now >= deadline or now - self._last_ui_flush < 0.08:
            return

        if self._pending_results_refresh:
            self._last_ui_flush = now
            self._pending_results_refresh = False
            if self._refresh_results(show_status=False):
                self._pending_row_refreshes.clear()
        elif self._pending_row_refreshes and self.db is not None:
            self._last_ui_flush = now
            keys = list(self._pending_row_refreshes)[:25]
            rows = self.db.get_items_by_key([key for key in keys if key in self._rows])
            detail_row = self._detail_row()
            detail_key = _path_key(detail_row["path"]) if detail_row else None
            need_detail = False
            for key in keys:
                if time.monotonic() >= deadline:
                    break
                self._pending_row_refreshes.pop(key, None)
                row = rows.get(key)
                if row is not None:
                    row["duplicate_count"] = self._rows[key].get("duplicate_count", 0)
                    self._rows[key] = row
                    self._matched_rows[key] = row
                    self.table.update_row(self._make_table_row(key, row))
                    need_detail |= key == detail_key
            if need_detail:
                self._refresh_details()
        if self._pending_overview_refresh and time.monotonic() < deadline:
            self._last_ui_flush = time.monotonic()
            self._pending_overview_refresh = False
            self._refresh_overview()

    def _post_ai(self, action, *args) -> None:
        while not self._ai_event_slots.acquire(timeout=0.1):
            if self._closed:
                return

        def deliver():
            try:
                action(*args)
            finally:
                self._ai_event_slots.release()

        self._post(deliver)

    def _post(self, action, *args) -> None:
        self._events.put((action, args))

    # ------------------------------------------------------------------
    # Tray & window lifecycle (handbook 4.1.11)
    # ------------------------------------------------------------------
    def _setup_tray(self) -> None:
        if os.environ.get("DOCFINDER_HOST_TRAY") == "1":
            # Native DocFinder.exe launcher owns the tray icon (so Windows 11 shows "DocFinder").
            self._tray_ready = True
            self._tray_icon = None
            return
        if os.name == "nt":
            try:
                from ui.win_tray import NativeWinTray

                tray = NativeWinTray(
                    tooltip=copy.TRAY_TOOLTIP,
                    on_open=lambda: self._post(self._show_window),
                    on_quit=self._tray_quit_requested.set,
                    icon_path=self.icon_path,
                )
                if tray.start():
                    self._tray_icon = tray
                    self._tray_ready = True
                    try:
                        from ui.app_icon import promote_tray_icon

                        self.root.after(1200, lambda: promote_tray_icon(self._app_dir()))
                    except Exception:
                        pass
                    return
            except Exception:
                pass
        self._tray_ready = False
        self._tray_icon = None

    def _show_window(self) -> None:
        try:
            self.root.deiconify()
            self.root.state("normal")
            center_window(self.root)
            self.root.lift()
            self.root.focus_force()
            self.search_entry.focus_set()
            self.search_entry.select_range(0, "end")
        except Exception:
            pass

    def _on_close(self) -> None:
        cfg = load_config(self._config_path())
        if not cfg.get("close_to_tray", True):
            self._quit()
            return
        if self._tray_ready:
            if not cfg.get("first_tray_hint_shown", False):
                self._update_config(first_tray_hint_shown=True)
                self._show_toast(copy.FIRST_TRAY_TOAST, duration_ms=3500)
            self.root.withdraw()
            self._set_status(copy.TRAY_HIDDEN)
            return
        try:
            self.root.iconify()
            self._set_status(copy.TASKBAR_MINIMIZED)
        except Exception:
            self.root.destroy()

    def _quit(self, *, force_confirmed: bool = False) -> None:
        library = self._library_win
        library_busy = library is not None and library.winfo_exists() and library.stop is not None
        wizard = self._onboarding_win
        login_stop = (wizard.login_stop if wizard is not None and wizard.winfo_exists() else None)
        if login_stop is not None:
            login_stop.set()

        has_tasks = bool(
            self._tag_stop is not None
            or self._syncing
            or library_busy
            or self._ai_busy
            or self._removing
            or login_stop is not None
        )
        if has_tasks:
            if self._tag_stop is not None and not force_confirmed and not getattr(self, "_quit_pending", False):
                active = self.task_vm.active_task
                msg = (
                    copy.QUIT_CONFIRM_MSG_FMT.format(done=active.done, total=active.total)
                    if active is not None
                    else copy.QUIT_CONFIRM_GENERIC_MSG
                )
                sheet = DfConfirmSheet(
                    self.root,
                    copy.QUIT_CONFIRM_TITLE,
                    msg,
                    confirm_text=copy.QUIT_CONFIRM_STOP,
                    confirm_variant="danger",
                    app_dir=self._app_dir(),
                )
                self.root.wait_window(sheet)
                if not sheet.result:
                    return
            if self._tag_stop is not None:
                self._tag_stop.set()
            if library_busy:
                library._cancel()
            self._set_status(copy.EXIT_WAIT_TASKS, busy=True)
            if not getattr(self, "_quit_pending", False):
                self._quit_pending = True
                self._quit_job = self.root.after(160, self._wait_to_quit)
            return

        self._closed = True
        for job in (
            self._version_job,
            self._event_job,
            self._onboarding_job,
            self._search_job,
            self._quit_job,
        ):
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
        self.root.destroy()

    def _wait_to_quit(self) -> None:
        self._quit_job = None
        self._quit_pending = False
        self._quit(force_confirmed=True)

    def _show_toast(self, text: str, *, duration_ms: int = 3000, action=None) -> None:
        try:
            if not self._closed and self.root.winfo_exists() and self.root.winfo_ismapped():
                DfToast.show(self.root, text, duration_ms=duration_ms, action=action)
        except tk.TclError:
            pass

    def _set_status(self, text: str, error: bool = False, *, busy: bool = False) -> None:
        icon = copy.ERROR_PREFIX if error else "" if busy else copy.SUCCESS_PREFIX
        self.status_var.set(icon + text)

    def run(self) -> None:
        try:
            self.root.mainloop()
        finally:
            if self._tray_icon is not None:
                try:
                    self._tray_icon.stop()
                except Exception:
                    pass
            if self.db is not None:
                self.db.close()

    def apply_startup_args(self, search_text: str = "", category: str = "all") -> None:
        if search_text:
            self.search_var.set(search_text)
        if category in _TYPE_TEXT:
            self._pick_type(category)
        self._refresh_overview()
        self._refresh_results()


def run_tray_app(db_path: Optional[str] = None, *, show_requested=None, quit_requested=None) -> None:
    """Global entrypoint: create and run the main tray search app."""
    app = DocFinderApp(db_path, show_requested=show_requested, quit_requested=quit_requested)
    app.apply_startup_args()
    app.run()


if __name__ == "__main__":
    run_tray_app(sys.argv[1] if len(sys.argv) > 1 else None)

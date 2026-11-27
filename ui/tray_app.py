"""DocFinder Tk search window and native Windows tray."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText
from typing import Dict, List, Optional

from core.ai_client import DoubaoError, RATE_LIMIT_MESSAGE
from core.file_removal import remove_selected
from core.config import ai_allowed, load_config
from core.quota import QuotaTracker
from core.db import _path_key
from ui.app_icon import apply_window_icon
from ui.dialog_focus import owned_message, refocus
from ui.library_dialog import LibraryDialog, TYPE_LABELS, front_dialog
from ui.task_feedback import TaskFeedback
from ui.hover_tooltip import HoverTooltip

_BG = "#F3F5F9"
_CARD = "#FFFFFF"
_BORDER = "#E4E8EF"
_TEXT = "#1F2430"
_MUTED = "#7B8294"
_ACCENT = "#2563EB"
_ACCENT_HOVER = "#1D4ED8"
_ROW_ALT = "#F8FAFD"
_SELECT = "#DBE6FB"
_DANGER = "#B91C1C"
_SUCCESS = "#15803D"
_WARNING = "#9A490A"

_FONT = ("Microsoft YaHei UI", 10)
_FONT_SM = ("Microsoft YaHei UI", 9)
_FONT_TITLE = ("Microsoft YaHei UI", 14, "bold")
_FONT_ENTRY = ("Microsoft YaHei UI", 12)

_CREDITS_NOTICE = ("该活动仅支持在豆包电脑版手动领取。DocFinder 的豆包 CLI 与豆包电脑版共用额度，"
                   "日常使用 DocFinder 无需打开豆包电脑版。")
_AI_NAMES = {"coarse": "AI 粗读", "fine": "AI 精读", "direct": "AI 直读"}
_DISCLAIMER = (
    "① 本地存储，无私自上传。AI 会将文件名、正文或搜索语句交给豆包 CLI"
    "（DeepSeek V4.1 Flash，速度快、额度省，暂不支持换模型），敏感文件请勿使用 AI。\n"
    "② 在工作区内移动目录后可同步保留标签和摘要；修改文件内容后不会自动重读，"
    "可右键「查看/修改文件信息」手动修改。\n"
    "③ 连续提交过多文件可能触发豆包风控。建议每次精读 ≤ 500 个文件，多次精读间隔一段时间。"
)

_CATEGORY_LABELS = [("all", "全部"), *(
    (key, TYPE_LABELS[key]) for key in ("word", "excel", "ppt", "pdf", "other")
)]
_CATEGORY_TEXT = dict(_CATEGORY_LABELS)
_STATE_LABELS = (
    ("all", "全部状态"), ("none", "未总结"), ("coarse", "仅粗读"),
    ("fine", "已精读"), ("read_failed", "读取失败"), ("empty", "空文档"), ("manual", "有手动标签"),
)


def _default_db_path() -> str:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "data", "docfinder.db")


def _as_list(value) -> List[str]:
    if not value:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(v) for v in value if str(v).strip()]
    if isinstance(value, str):
        return [p for p in value.replace(";", ",").split(",") if p.strip()]
    return [str(value)]


class FileDetails(tk.Frame):
    def __init__(self, master, actions, copy_actions):
        super().__init__(master, bg=_CARD, highlightbackground=_BORDER, highlightthickness=1,
                         width=320)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(6, weight=1)
        self.name = tk.Label(self, bg=_CARD, fg=_TEXT, font=_FONT, justify="left", anchor="w")
        self.name.grid(sticky="ew", padx=10, pady=(8, 3))
        self.badge = tk.Label(self, bg=_SELECT, fg=_TEXT, font=_FONT_SM, padx=5)
        self.badge.grid(sticky="w", padx=10)
        controls = tk.Frame(self, bg=_CARD)
        controls.grid(sticky="ew", padx=10, pady=6)
        self.buttons = []
        for caption, action in actions:
            button = ttk.Button(controls, text=caption, command=action)
            button.pack(side="left", padx=(0, 4))
            self.buttons.append(button)
        self.tags = self._text_section("标签", 3, 3)
        self.summary = self._text_section("AI 摘要", 5, 3)
        self.path = self._text_section("文件路径", 7, 2)
        self.copies = tk.Frame(self, bg=_CARD)
        header = tk.Frame(self.copies, bg=_CARD)
        header.pack(fill="x")
        ttk.Label(header, text="同内容副本").pack(side="left")
        for text, action in copy_actions:
            ttk.Button(header, text=text, command=lambda fn=action: self._copy_action(fn)).pack(side="right")
        table = tk.Frame(self.copies, bg=_CARD)
        table.pack(fill="both", expand=True)
        self.copy_list = tk.Listbox(table, height=3, width=1, exportselection=False)
        xscroll = ttk.Scrollbar(table, orient="horizontal", command=self.copy_list.xview)
        yscroll = ttk.Scrollbar(table, command=self.copy_list.yview)
        self.copy_list.configure(xscrollcommand=xscroll.set, yscrollcommand=yscroll.set)
        xscroll.pack(side="bottom", fill="x")
        yscroll.pack(side="right", fill="y")
        self.copy_list.pack(fill="both", expand=True)
        self.copies.grid(row=9, sticky="ew", padx=10, pady=(0, 4))
        self.bind("<Configure>", lambda event: self.name.configure(wraplength=max(80, event.width - 22)))
        self.show(None)

    def _text_section(self, label, row, height):
        tk.Label(self, text=label, bg=_CARD, fg=_MUTED, font=_FONT_SM).grid(
            row=row, sticky="w", padx=10)
        widget = ScrolledText(self, height=height, width=1, wrap="word", bg=_CARD, fg=_TEXT,
                              relief="flat", font=_FONT_SM, padx=3, pady=2)
        widget.configure(state="disabled")
        widget.grid(row=row + 1, sticky="nsew", padx=10, pady=(1, 3))
        return widget

    def _copy_action(self, action):
        selected = self.copy_list.curselection()
        if selected:
            action(row={"path": self.copy_list.get(selected[0])})

    def show(self, item, badge="", copies=()):
        copies = tuple(copies)
        if tuple(self.copy_list.get(0, "end")) != copies:
            self.copy_list.delete(0, "end")
            for path in copies:
                self.copy_list.insert("end", path)
            if copies:
                self.copy_list.selection_set(0)
        if copies:
            self.copies.grid()
        else:
            self.copies.grid_remove()
        self.name.configure(text=item["name"] if item else "选择文件查看详情")
        self.badge.configure(text=badge)
        if item:
            self.badge.grid()
        else:
            self.badge.grid_remove()
        for button in self.buttons:
            button.configure(state="normal" if item else "disabled")
        fields = ("", "", "")
        if item:
            tags = "\n".join(f"{label}：{' · '.join(item[field]) or '—'}" for label, field in
                             (("手动标签", "manual_tags"), ("AI 标签", "ai_tags")))
            fields = (tags, item["summary"] or "暂无 AI 摘要", item["path"])
        for widget, value in zip((self.tags, self.summary, self.path), fields):
            if widget.get("1.0", "end-1c") == value:
                continue
            widget.configure(state="normal")
            widget.delete("1.0", "end")
            widget.insert("1.0", value)
            widget.configure(state="disabled")


class DocFinderApp:
    """搜索主窗口 + 托盘。"""

    def __init__(self, db_path: Optional[str] = None, *, show_requested=None) -> None:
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
        self._syncing = False
        self._removing = False
        self._remove_dialog = None
        self._onboarding_win = None
        self._settings_win = None
        self._library_win = None
        self._tag_dialog_busy = False
        self._tag_stop = None
        self._tag_level = None
        self._checked = {}
        self._fully_checked_context = None
        self._ai_reading = set()
        self._ai_failed = set()
        self._events = queue.SimpleQueue()
        self._show_requested = show_requested
        self._data_version = None
        self._date_from = ""
        self._date_to = ""

        self.root = tk.Tk()
        self.root.title("DocFinder V2.6 · AI 文档搜索")
        self.root.configure(bg=_BG)
        self.root.geometry("1180x720")
        self.root.minsize(960, 620)

        self.icon_path = self._set_app_icon()
        self._init_style()
        self._load_db()
        self._build_ui()
        self._refresh_overview()
        self._setup_tray()
        self._maybe_open_onboarding()
        if self.db is not None:
            self._data_version = self.db.data_version()
        self._version_job = self.root.after(1500, self._poll_data_version)
        self._event_job = self.root.after(80, self._poll_events)

    # ------------------------------------------------------------------ #
    # 初始化
    # ------------------------------------------------------------------ #
    def _set_app_icon(self):
        return apply_window_icon(self.root, self._app_dir())

    def _init_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Results.Treeview",
            background=_CARD,
            fieldbackground=_CARD,
            foreground=_TEXT,
            font=_FONT_SM,
            rowheight=26,
            borderwidth=0,
        )
        style.configure(
            "Results.Treeview.Heading",
            background="#EEF2F8",
            foreground="#4A5163",
            font=_FONT_SM,
            relief="flat",
            borderwidth=0,
            padding=(6, 6),
        )
        style.map(
            "Results.Treeview",
            background=[("selected", _SELECT)],
            foreground=[("selected", _TEXT)],
        )
        style.layout("Results.Treeview", [("Results.Treeview.treearea", {"sticky": "nswe"})])

    def _load_db(self) -> None:
        try:
            from core.db import DocFinderDB

            self.db = DocFinderDB(self.db_path)
        except Exception as exc:  # core 尚未就绪时给出提示而不是崩溃
            self.db = None
            self._db_error = str(exc)

    def _app_dir(self) -> str:
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _config_path(self) -> str:
        return os.path.join(self._app_dir(), "data", "config.json")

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
        )

    def _open_library(self, *, master=None, **options):
        owner = self.root if master is None else master
        if refocus(self._library_win):
            front_dialog(self._library_win)
            if options.get("from_onboarding") and self._library_win.master is not owner:
                owned_message(self._library_win, messagebox.showinfo, "资料库已打开",
                              "请处理完当前资料库窗口，再回到向导开始首次建库。")
                return None
            return self._library_win
        if self.db is None:
            self._set_status("数据库未就绪，无法打开资料库", error=True)
            return None
        self._library_win = LibraryDialog(owner, self.db, self._config_path(),
                                          on_import=self._index_changed, quota=self.quota,
                                          on_quota=self._refresh_quota, **options)
        return self._library_win

    def _open_settings(self) -> None:
        from ui.onboarding import SettingsDialog

        if refocus(self._settings_win):
            front_dialog(self._settings_win)
            return
        self._settings_win = SettingsDialog(
            self.root, config_path=self._config_path(), on_saved=self._refresh_ai_status, app_dir=self._app_dir(),
            on_reread_all=self._confirm_reread_all
        )

    def _refresh_ai_status(self) -> None:
        from core.ai_client import DEFAULT_DOUBAO_EXE

        config = load_config(self._config_path())
        configured = config.get("doubao_exe")
        path = os.path.normpath(os.path.expandvars(configured or DEFAULT_DOUBAO_EXE))
        ready = (path.lower().endswith((".exe", ".cmd", ".bat")) and os.path.isfile(path)
                 and "\\doubao\\application\\doubao.exe" not in path.lower())
        enabled = config["ai_consent_granted"]
        label = "🤖 豆包 CLI：已配置" if ready else "🤖 豆包 CLI：未配置"
        if not enabled:
            label = "AI 已关闭 · 设置"
            if self._tag_stop is not None:
                self._tag_stop.set()
        self.ai_status.configure(
            text=label, fg=_SUCCESS if ready and enabled else _WARNING,
            command=self._open_settings if not enabled else self._open_onboarding if not ready else "",
            cursor="arrow" if ready and enabled else "hand2",
        )
        self.ai_btn.configure(state="normal" if enabled and not self._ai_busy else "disabled")
        for level, button in self.ai_buttons.items():
            available = enabled and (self._tag_stop is None or
                                     (self._tag_level == level and not self._tag_stop.is_set()))
            button.configure(state="normal" if available else "disabled")
        if self._library_win is not None and self._library_win.winfo_exists():
            self._library_win.refresh_ai_consent()

    def _refresh_quota(self):
        totals = self.quota.today()
        last = totals.get("last", {})
        text = f"今日 AI 调用 {totals.get('calls', 0)} 次（上次任务 {last.get('calls', 0)} 次）"
        changes = last.get("balance_change", {})
        change = next(((key, changes[key]) for key in ("credits", "quota") if key in changes), None)
        if change:
            _source, amount = change
            text += f" · 上次已观测额度{'减少' if amount >= 0 else '增加'} {abs(amount):g}"
        elif "usage" in last.get("usage", {}):
            text += f" · 上次 usage {last['usage']['usage']:g}"
        if self.quota.last_error:
            text += " · 仅本次运行"
        self.quota_button.configure(text=text)

    def _open_credits(self):
        owned_message(self.root, messagebox.showinfo, "每日领额度", _CREDITS_NOTICE)

    def _require_ai(self):
        if ai_allowed(self._config_path()):
            return True
        self._refresh_ai_status()
        self._set_status("AI 功能已关闭，可在「设置」重新开启。", error=True)
        return False

    def _refresh_overview(self) -> None:
        self._refresh_ai_status()
        self._refresh_quota()
        if self.db is None:
            return
        try:
            total, summarized, tagged = self.db.index_counts()
            last_sync = self.db.get_last_sync()
        except Exception as exc:
            self._set_status(f"读取建库状态失败：{exc}", error=True)
            return
        self.index_status.configure(
            text=f"📦 已建库：{total:,} 项（🤖 AI已总结 {summarized:,} · 🏷️ 手动标签 {tagged:,}）"
        )
        if last_sync:
            finished_at, succeeded = last_sync
            time_text = datetime.fromisoformat(finished_at).strftime("%H:%M")
            self.sync_status.configure(
                text=f"🕒 最近同步：{time_text} " + ("✅ 成功" if succeeded else "❌ 失败"),
                fg=_SUCCESS if succeeded else _DANGER,
            )

    def _index_changed(self) -> None:
        self._refresh_results()
        self._refresh_overview()

    def _poll_data_version(self) -> None:
        self._refresh_quota()
        if self.db is not None:
            try:
                current = self.db.data_version()
                if current != self._data_version and self._refresh_results(show_status=False):
                    self._data_version = current
                    self._refresh_overview()
            except Exception as exc:
                self._set_status(f"无法检查资料库更新：{exc}", error=True)
        self._version_job = self.root.after(1500, self._poll_data_version)

    def _poll_events(self) -> None:
        if self._show_requested is not None and self._show_requested.is_set():
            self._show_requested.clear()
            self._show_window()
        for _ in range(80):
            try:
                action, args = self._events.get_nowait()
            except queue.Empty:
                break
            try:
                action(*args)
            except Exception as exc:
                self._set_status(f"无法更新界面：{exc}", error=True)
            if getattr(self, "_closed", False):
                return
        self._event_job = self.root.after(80, self._poll_events)

    def _post(self, action, *args):
        self._events.put((action, args))

    def _build_ui(self) -> None:
        container = tk.Frame(self.root, bg=_BG)
        container.pack(fill="both", expand=True, padx=14, pady=12)

        footer = tk.Frame(container, bg=_BG)
        footer.pack(side="bottom", fill="x")
        self.feedback = TaskFeedback(footer)
        self.feedback.pack(fill="x", pady=(6, 0))

        # ---- 状态栏 ----
        self.status_var = tk.StringVar(value="就绪")
        self.status_label = tk.Label(
            footer,
            textvariable=self.status_var,
            font=_FONT_SM,
            bg=_BG,
            fg=_MUTED,
            anchor="w",
        )
        self.status_label.pack(fill="x", pady=(8, 0))
        notice = tk.Frame(footer, bg="#EAF0F9")
        notice.pack(fill="x", pady=(5, 0))
        tk.Label(notice, text="【重要提醒】", bg="#EAF0F9", fg=_TEXT,
                 font=("Microsoft YaHei UI", 9, "bold"), anchor="w").pack(anchor="w", padx=8)
        self.disclaimer = tk.Label(notice, text=_DISCLAIMER, bg="#EAF0F9", fg=_TEXT,
                                   font=_FONT_SM, anchor="w", justify="left", padx=8, pady=2)
        self.disclaimer.pack(fill="x")
        self.disclaimer.bind("<Configure>", lambda event:
                             self.disclaimer.configure(wraplength=max(200, event.width - 16)))

        # ---- 顶部品牌 + 搜索行 ----
        header = tk.Frame(container, bg=_BG)
        header.pack(fill="x")

        tk.Label(
            header,
            text="DocFinder",
            font=_FONT_TITLE,
            bg=_BG,
            fg=_TEXT,
        ).pack(side="left")
        actions = tk.Frame(container, bg=_BG)
        actions.pack(fill="x", pady=(8, 0))
        action_specs = (
            ("AI 粗读", lambda: self._toggle_ai_tag("coarse"),
             "只看文件名，最省额度。优先处理勾选项，未勾选时处理当前筛选中未总结的文件。"),
            ("AI 精读", lambda: self._toggle_ai_tag("fine"),
             "分批阅读勾选文件的正文节选，比粗读更耗额度。相似文件只读一份，再点一次可以停止。"),
            ("AI 直读", lambda: self._toggle_ai_tag("direct"),
             "把勾选文件的副本交给豆包逐份读取，可能更耗额度。推荐用于读取失败的扫描 PDF 或旧 DOC。"),
            ("资料库管理", self._open_library, "从指定目录查找新文档，选择全部入库、交给 AI 筛选或自己勾选。"),
            ("同步", self._sync_clicked, "检查默认工作区中已入库文件的移动和删除，并统计发现的新文档。"),
            ("新手向导", self._open_onboarding, "分四步配置豆包、托盘与右键菜单、工作区，并完成首次建库。"),
            ("每日领额度", self._open_credits, "查看如何在豆包电脑版手动领取免费额度。"),
            ("设置", self._open_settings, "更换豆包 CLI 路径，或设置点 X 时是隐藏到托盘还是退出。"),
        )
        buttons = []
        for label, command, tooltip in action_specs:
            button = self._flat_button(actions, label, "#EEF2FA", "#2F4C7C", "#DFE7F5", command, tooltip)
            button.pack(side="left", padx=(0, 6))
            buttons.append(button)
        self.coarse_btn, self.fine_btn, self.direct_btn, _, self.sync_btn, *_ = buttons
        self.ai_buttons = dict(zip(_AI_NAMES, buttons[:3]))
        self.remove_button = self._flat_button(
            actions, "删除所选", "#FBE9E9", "#923838", "#F5D3D3", self._confirm_removal,
            "优先处理勾选的文件，未勾选时处理高亮行。确认后可仅移除索引，或将原文件移至回收站。",
        )
        self.remove_button.pack(side="right")

        search_row = tk.Frame(container, bg=_BG)
        search_row.pack(fill="x", pady=(8, 0))

        entry_wrap = tk.Frame(
            search_row,
            bg=_CARD,
            highlightbackground=_BORDER,
            highlightthickness=1,
        )
        entry_wrap.pack(side="left", fill="x", expand=True)

        tk.Label(
            entry_wrap,
            text="搜",
            font=_FONT_SM,
            bg=_CARD,
            fg="#A3AABA",
        ).pack(side="left", padx=(10, 4))

        self.search_var = tk.StringVar()
        self.search_entry = tk.Entry(
            entry_wrap,
            textvariable=self.search_var,
            font=_FONT_ENTRY,
            bg=_CARD,
            fg=_TEXT,
            relief="flat",
            highlightthickness=0,
            insertbackground=_TEXT,
        )
        self.search_entry.pack(side="left", fill="x", expand=True, ipady=8, padx=(0, 8))
        self.search_var.trace_add("write", lambda *_: self._on_query_change())
        self.search_entry.bind("<Return>", lambda _e: self._refresh_results())
        self.search_entry.bind("<Escape>", lambda _e: self._clear_query())

        self.ai_btn = self._flat_button(
            search_row, "AI 搜", _ACCENT, "#FFFFFF", _ACCENT_HOVER, self._ai_search,
            "用一句话搜索，例如「两个月前签的合同」。会调用一次豆包 AI 解析日期和关键词。",
        )
        self.ai_btn.pack(side="left", padx=(8, 0))
        self.tags_and_name_only = tk.BooleanVar(value=True)
        only = ttk.Checkbutton(search_row, text="仅搜名称与标签", variable=self.tags_and_name_only,
                               command=self._refresh_results)
        only.pack(side="left", padx=(8, 0))
        HoverTooltip(only, "取消勾选后将扩大范围，检索已保存的完整 AI 摘要。")
        overview = tk.Frame(container, bg=_CARD, highlightbackground=_BORDER, highlightthickness=1)
        overview.pack(fill="x", pady=(8, 0))
        self.index_status = tk.Label(overview, text="📦 已建库：—", bg=_CARD, fg=_TEXT, font=_FONT_SM)
        self.index_status.pack(side="left", padx=8, pady=6)
        ttk.Separator(overview, orient="vertical").pack(side="left", fill="y", pady=6)
        self.ai_status = tk.Button(
            overview, bg=_CARD, activebackground=_CARD, font=_FONT_SM, relief="flat", bd=0,
            padx=8, command=self._open_onboarding,
        )
        self.ai_status.pack(side="left")
        HoverTooltip(self.ai_status, "检查已配置的豆包 CLI 路径。未配置时，点击打开新手向导。")
        ttk.Separator(overview, orient="vertical").pack(side="left", fill="y", pady=6)
        self.sync_status = tk.Label(overview, text="🕒 最近同步：暂无记录", bg=_CARD, fg=_MUTED, font=_FONT_SM)
        self.sync_status.pack(side="left", padx=8)
        self.quota_button = tk.Button(overview, bg=_CARD, activebackground=_CARD, fg=_ACCENT,
                                     relief="flat", bd=0, cursor="hand2", font=_FONT_SM,
                                     command=self._open_credits)
        self.quota_button.pack(side="left", padx=6)
        HoverTooltip(self.quota_button, "只统计 DocFinder 的 AI 调用。点击可查看领取免费额度的方法。")

        # ---- 分类筛选行 ----
        cat_row = tk.Frame(container, bg=_BG)
        cat_row.pack(fill="x", pady=(10, 8))

        self.category_var = tk.StringVar(value="all")
        for key, label in _CATEGORY_LABELS:
            rb = tk.Radiobutton(
                cat_row,
                text=label,
                value=key,
                variable=self.category_var,
                command=self._refresh_results,
                font=_FONT_SM,
                bg=_BG,
                fg="#4B5266",
                activebackground=_BG,
                activeforeground=_ACCENT,
                selectcolor=_BG,
                relief="flat",
                bd=0,
                highlightthickness=0,
                cursor="hand2",
                padx=6,
            )
            rb.pack(side="left", padx=(0, 10))
            HoverTooltip(rb, "显示所有类型的搜索结果。" if key == "all" else f"只显示「{label}」类搜索结果。")

        state_row = tk.Frame(container, bg=_BG)
        state_row.pack(fill="x", pady=(0, 8))
        self.state_filter = tk.StringVar(value="all")
        for key, label in _STATE_LABELS:
            button = tk.Radiobutton(state_row, text=label, value=key, bg=_BG,
                                    activebackground=_BG, variable=self.state_filter,
                                    command=self._refresh_results, font=_FONT_SM)
            button.pack(side="left", padx=(0, 5))
        self.checked_label = tk.StringVar(value="已勾选 0 项")
        tk.Label(state_row, textvariable=self.checked_label, bg=_BG, fg=_TEXT, font=_FONT_SM).pack(
            side="right", padx=(6, 0))
        for count in (500, 200, 100):
            button = ttk.Button(state_row, text=f"选{count}", width=6,
                                command=lambda amount=count: self._check_visible(amount))
            button.pack(side="right", padx=(4, 0))
            HoverTooltip(button, f"勾选当前筛选结果的前 {count} 个文件。")

        # ---- 结果列表 ----
        pane = self.pane = ttk.PanedWindow(container, orient="horizontal")
        table_wrap = tk.Frame(pane, bg=_CARD, highlightbackground=_BORDER, highlightthickness=1)
        pane.add(table_wrap, weight=1)
        self.details = FileDetails(pane, (
            ("打开文件", lambda: self._detail_action(self._open_selected)),
            ("定位文件夹", lambda: self._detail_action(self._reveal_selected)),
            ("查看/修改文件信息", lambda: self._detail_action(self._edit_tags_selected)),
        ), (("定位文件夹", self._reveal_selected), ("打开", self._open_selected)))
        pane.add(self.details, weight=0)

        def initial_sash(event):
            if event.width > 450:
                pane.sashpos(0, event.width - 325)
                pane.unbind("<Configure>", sash_binding)

        sash_binding = pane.bind("<Configure>", initial_sash)

        columns = ("checked", "type", "state", "name", "tags", "summary", "path")
        self.tree = ttk.Treeview(
            table_wrap,
            columns=columns,
            show="headings",
            style="Results.Treeview",
            selectmode="extended",
        )
        headings = {
            "checked": ("☑", 36, "center"),
            "type": ("类型", 72, "center"),
            "state": ("状态", 110, "center"),
            "name": ("名称", 250, "w"),
            "tags": ("标签", 170, "w"),
            "summary": ("摘要", 300, "w"),
            "path": ("路径", 420, "w"),
        }
        for col, (text, width, anchor) in headings.items():
            self.tree.heading(col, text=text)
            self.tree.column(col, width=width, anchor=anchor, stretch=col not in ("checked", "type", "state"))

        self.tree.heading("checked", text="☐", command=self._toggle_check_all)
        hsb = ttk.Scrollbar(table_wrap, orient="horizontal", command=self.tree.xview)
        self.tree.configure(xscrollcommand=hsb.set)
        hsb.pack(side="bottom", fill="x")
        vsb = ttk.Scrollbar(table_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.tag_configure("odd", background=_CARD)
        self.tree.tag_configure("even", background=_ROW_ALT)

        self.tree.bind("<<TreeviewSelect>>", lambda _event: self._refresh_details())
        self.tree.bind("<Button-1>", self._check_click)
        self.tree.bind("<space>", lambda _event: self._toggle_check(self.tree.focus()))
        self.tree.bind("<Double-1>", self._open_selected)
        self.tree.bind("<Button-3>", self._show_context_menu)
        self.tree.bind("<Return>", self._open_selected)

        pane.pack(fill="both", expand=True)

        # ---- 右键菜单 ----
        self.menu = tk.Menu(self.root, tearoff=0, font=_FONT_SM)
        self.menu.add_command(label="打开", command=self._open_selected)
        self.menu.add_command(label="定位到文件夹", command=self._reveal_selected)
        self.menu.add_separator()
        self.menu.add_command(label="查看/修改文件信息", command=self._edit_tags_selected)
        self.menu.add_command(label="删除", command=self._confirm_removal)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Control-q>", lambda _e: self._quit())

        if self.db is None:
            self._set_status(
                f"数据库未就绪：{self._db_error or 'core.db 不可用'}", error=True
            )

    def _flat_button(self, parent, text, bg, fg, hover, command, tooltip):
        btn = tk.Button(
            parent,
            text=text,
            font=_FONT,
            bg=bg,
            fg=fg,
            activebackground=hover,
            activeforeground=fg,
            relief="flat",
            bd=0,
            padx=16,
            pady=7,
            cursor="hand2",
            command=command,
        )
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover) if str(btn["state"]) != "disabled" else None)
        btn.bind("<Leave>", lambda _e: btn.configure(bg=bg) if str(btn["state"]) != "disabled" else None)
        HoverTooltip(btn, tooltip)
        return btn

    # ------------------------------------------------------------------ #
    # 搜索
    # ------------------------------------------------------------------ #
    def _on_query_change(self) -> None:
        # 手动改关键词即视为放弃上一次 AI 解析出的时间范围
        self._date_from = ""
        self._date_to = ""
        if self._search_job is not None:
            try:
                self.root.after_cancel(self._search_job)
            except Exception:
                pass
        self._search_job = self.root.after(220, self._refresh_results)

    def _clear_query(self) -> None:
        self.search_var.set("")

    def _refresh_results(self, *, show_status=True) -> bool:
        if self._search_job is not None:
            self.root.after_cancel(self._search_job)
            self._search_job = None
        if self.db is None:
            return False
        query = self.search_var.get().strip()
        category = self.category_var.get()
        try:
            rows = self._search_rows(limit=300)
        except Exception as exc:
            self._set_status(f"搜索失败：{exc}", error=True)
            return False
        self._render(rows or [], query, category, show_status=show_status)
        return True

    def _search_rows(self, *, limit=None, pending_only=False):
        return self.db.search(
            self.search_var.get().strip(), self.category_var.get(), self._date_from, self._date_to,
            limit, ai_level=self.state_filter.get(), pending_only=pending_only,
            tags_and_name_only=self.tags_and_name_only.get(), fold_duplicates=True,
        )

    def _matching_files(self, *, pending_only=False):
        if self.db is None:
            return []
        try:
            return [row["path"] for row in self._search_rows(pending_only=pending_only) if not row["is_dir"]]
        except Exception as exc:
            self._set_status(f"读取当前筛选结果失败：{exc}", error=True)
            return None

    def _render(self, rows: List[dict], query: str, category: str, *, show_status=True) -> None:
        selected = self.tree.selection()
        focused = self.tree.focus()
        scroll = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        self._rows = {}
        for idx, row in enumerate(rows):
            iid = _path_key(row["path"])
            self._rows[iid] = row
            self.tree.insert("", "end", iid=iid, values=self._row_values(iid, row),
                             tags=("even" if idx % 2 else "odd",))
        self.tree.selection_set(*(iid for iid in selected if iid in self._rows))
        if focused in self._rows:
            self.tree.focus(focused)
        self.tree.yview_moveto(scroll)
        self._refresh_details()
        self._set_check_count()

        if not show_status or self._syncing or self._ai_busy:
            return
        keyword = f"，关键词「{query}」" if query else ""
        scope = _CATEGORY_TEXT.get(category, "全部")
        if not rows:
            self._set_status(f"{scope}{keyword}：没有匹配结果")
        else:
            self._set_status(f"{scope}{keyword}：命中 {len(rows)} 项（双击打开，右键更多操作）")

    def _row_values(self, key, row):
        tags = " ".join(["#" + tag for tag in _as_list(row["manual_tags"])] + _as_list(row["ai_tags"]))
        summary = row["summary"]
        copies = row.get("duplicate_count", 0)
        name = f"{row['name']} (+{copies}个同内容副本)" if copies else row["name"]
        if key in self._ai_reading:
            state = "⏳ AI 阅读中"
        elif row["ai_level"] == "empty":
            state = "空文档"
        elif row["ai_level"] == "read_failed":
            state = "⚠️ 读取失败"
        elif key in self._ai_failed:
            state = "❌ AI 失败"
        elif row["ai_level"] == "fine":
            state = "🤖 精读"
        elif row["ai_level"] == "coarse":
            state = "📝 粗读"
        elif tags:
            state = "🏷️ 已打标"
        else:
            state = "📄 仅索引"
        return ("☑" if key in self._checked else "☐", TYPE_LABELS.get(row["category"], "其他"),
                state, name, tags, summary, row["path"])

    def _refresh_ai_row(self, path):
        key = _path_key(path)
        if key in self._rows:
            row = self.db.get_item(path)
            if row is not None:
                row["duplicate_count"] = self._rows[key].get("duplicate_count", 0)
                self._rows[key] = row
                self.tree.item(key, values=self._row_values(key, row))
                if self._detail_row() is row:
                    self._refresh_details()

    def _check_context(self):
        return (self.search_var.get().strip(), self.category_var.get(), self.state_filter.get(),
                self._date_from, self._date_to, self.tags_and_name_only.get())

    def _set_check_count(self):
        self.checked_label.set(f"已勾选 {len(self._checked)} 项")
        visible = [key for key, row in self._rows.items() if not row["is_dir"]]
        complete = len(self._rows) < 300 or self._fully_checked_context == self._check_context()
        checked = complete and visible and all(key in self._checked for key in visible)
        self.tree.heading("checked", text="☑" if checked else "☐")

    def _toggle_check_all(self):
        if self.tree.heading("checked", "text") == "☑":
            self._clear_checks()
        else:
            self._check_visible()

    def _check_visible(self, limit=None):
        paths = self._matching_files()
        if paths is None:
            return
        if limit is not None:
            paths = paths[:limit]
            self._clear_checks()
        else:
            self._fully_checked_context = self._check_context()
        self._checked.update((_path_key(path), path) for path in paths)
        for key in self._checked.keys() & self._rows.keys():
            self.tree.set(key, "checked", "☑")
        self._set_check_count()

    def _clear_checks(self):
        for key in self._checked.keys() & self._rows.keys():
            self.tree.set(key, "checked", "☐")
        self._checked.clear()
        self._fully_checked_context = None
        self._set_check_count()

    def _toggle_check(self, key):
        if key in self._rows and not self._rows[key]["is_dir"]:
            if key in self._checked:
                del self._checked[key]
                self._fully_checked_context = None
            else:
                self._checked[key] = self._rows[key]["path"]
            self.tree.set(key, "checked", "☑" if key in self._checked else "☐")
            self._set_check_count()
        return "break"

    def _check_click(self, event):
        if self.tree.identify_region(event.x, event.y) == "cell" and self.tree.identify_column(event.x) == "#1":
            key = self.tree.identify_row(event.y)
            if key:
                self.tree.focus_set()
                self.tree.focus(key)
                self.tree.selection_set(key)
                return self._toggle_check(key)

    def _detail_row(self):
        focus = self.tree.focus()
        if focus in self.tree.selection():
            return self._rows.get(focus)
        return self._selected_row()

    def _refresh_details(self):
        row = self._detail_row()
        badge = ""
        if row:
            _, kind, state, *_ = self._row_values(_path_key(row["path"]), row)
            badge = f"{kind}  ·  {state}"
        copies = self.db.duplicate_paths(row["content_hash"], row["path"]) if row and row.get("duplicate_count") else ()
        self.details.show(row, badge, copies)

    def _detail_action(self, action):
        row = self._detail_row()
        if row:
            action(row=row)

    def _selected_row(self) -> Optional[dict]:
        sel = self.tree.selection()
        if not sel:
            return None
        return self._rows.get(sel[0])

    def _selected_rows(self) -> List[dict]:
        return [self._rows[i] for i in self.tree.selection() if i in self._rows]

    # ------------------------------------------------------------------ #
    # 打开 / 定位 / 标签
    # ------------------------------------------------------------------ #
    def _open_selected(self, event=None, *, row=None) -> None:
        if event is not None and event.num == 1 and self.tree.identify_column(event.x) == "#1":
            return
        rows = [row] if row is not None else self._selected_rows()
        if not rows:
            return
        for row in rows:
            path = str(row.get("path") or "")
            if not path:
                continue
            try:
                os.startfile(path)  # noqa: S606 - Windows 专用
            except FileNotFoundError:
                self._set_status(f"文件不存在：{path}", error=True)
            except OSError as exc:
                self._set_status(f"打开失败：{exc}", error=True)

    def _reveal_selected(self, *, row=None) -> None:
        row = row if row is not None else self._selected_row()
        if not row:
            return
        path = str(row.get("path") or "")
        if not path:
            return
        try:
            if os.path.isdir(path):
                subprocess.Popen(["explorer", path])
            else:
                subprocess.Popen(["explorer", "/select,", path])
        except OSError as exc:
            self._set_status(f"定位失败：{exc}", error=True)

    def _edit_tags_selected(self, *, row=None) -> None:
        rows = [row] if row is not None else self._selected_rows()
        if not rows:
            return
        paths = [str(r.get("path") or "") for r in rows if r.get("path")]
        if not paths:
            return
        try:
            from ui.tag_dialog import show_tag_dialog
        except Exception as exc:
            self._set_status(f"标签弹窗不可用：{exc}", error=True)
            return
        if self._tag_dialog_busy:
            return
        self._tag_dialog_busy = True
        try:
            show_tag_dialog(paths, self.db_path, master=self.root)
        except Exception as exc:
            self._set_status(f"打标失败：{exc}", error=True)
            return
        finally:
            self._tag_dialog_busy = False
        self._index_changed()

    def _confirm_removal(self):
        if self._removing or self.db is None or refocus(self._remove_dialog):
            return
        paths = tuple(self._checked.values()) or tuple(
            row["path"] for row in self._selected_rows() if not row["is_dir"]
        )
        if not paths:
            owned_message(self.root, messagebox.showinfo, "删除所选", "请先勾选要删除的文件")
            return
        dialog = self._remove_dialog = tk.Toplevel(self.root)
        dialog.transient(self.root)
        dialog.title("确认删除所选文件")
        dialog.geometry("630x340")
        dialog.resizable(False, False)
        apply_window_icon(dialog, self._app_dir())
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"确认处理所选的 {len(paths)} 个文件？",
                  font=_FONT_TITLE).pack(anchor="w")
        footer = ttk.Frame(body)
        footer.pack(side="bottom", fill="x")
        cancel = ttk.Button(footer, text="取消", command=dialog.destroy)
        cancel.pack(side="right")
        for label, recycle in (("仅从资料库移除", False), ("连同原文件移至回收站", True)):
            ttk.Button(footer, text=label,
                       command=lambda choice=recycle: self._start_removal(dialog, paths, choice)
                       ).pack(side="left", padx=(0, 8))
        ttk.Label(body, text="仅移除：文件留在原位置。移至回收站：原路径将失去该文件。"
                  "如果 Windows 提示要永久删除，请取消该提示。",
                  wraplength=580).pack(anchor="w", pady=8)
        listing = ScrolledText(body, height=5, wrap="word", font=_FONT_SM)
        listing.pack(fill="both", expand=True, pady=(0, 10))
        listing.insert("1.0", "\n".join(paths))
        listing.configure(state="disabled")
        dialog.bind("<Escape>", lambda _event: dialog.destroy())
        dialog.grab_set()
        front_dialog(dialog)
        cancel.focus_set()

    def _start_removal(self, dialog, paths, recycle):
        dialog.destroy()
        self._removing = True
        self.remove_button.configure(state="disabled")
        self._set_status("正在处理所选文件…", busy=True)
        owner = self.root.winfo_id()

        def worker():
            try:
                removed, failed = remove_selected(self.db, paths, recycle=recycle, owner=owner)
            except Exception as exc:
                removed, failed = [], [("批量操作", str(exc))]
            self._post(self._removal_done, removed, failed, recycle)

        threading.Thread(target=worker, daemon=True).start()

    def _removal_done(self, removed, failed, recycle):
        self._removing = False
        self.remove_button.configure(state="normal")
        for path in removed:
            self._checked.pop(_path_key(path), None)
        self._fully_checked_context = None
        self._index_changed()
        summary = f"已移至回收站并移除 {len(removed)} 项" if recycle else f"已从资料库移除 {len(removed)} 项"
        if failed:
            failure = f"{len(failed)} 项处理失败"
            if removed:
                self._set_status(f"{summary}，{failure}")
            else:
                self._set_status(failure, error=True)
            window = tk.Toplevel(self.root)
            window.transient(self.root)
            window.title(failure)
            window.geometry("650x380")
            apply_window_icon(window, self._app_dir())
            listing = ScrolledText(window, wrap="word", font=_FONT_SM)
            listing.pack(fill="both", expand=True, padx=12, pady=12)
            listing.insert("1.0", "\n\n".join(f"{path}\n{error}" for path, error in failed))
            listing.configure(state="disabled")
            ttk.Button(window, text="关闭", command=window.destroy).pack(pady=(0, 10))
            front_dialog(window)
        else:
            self._set_status(summary)

    def _show_context_menu(self, event) -> None:
        row_id = self.tree.identify_row(event.y)
        if row_id:
            if row_id not in self.tree.selection():
                self.tree.selection_set(row_id)
            self.tree.focus(row_id)
            self.menu.tk_popup(event.x_root, event.y_root)

    # ------------------------------------------------------------------ #
    # AI 搜
    # ------------------------------------------------------------------ #
    def _ai_search(self) -> None:
        if self._ai_busy or not self._require_ai():
            return
        query = self.search_var.get().strip()
        if not query:
            self._set_status("请先输入一句话描述，例如「上个月和华为签的合同」", error=True)
            self.search_entry.focus_set()
            return
        self._ai_busy = True
        self.ai_btn.configure(state="disabled", text="解析中…")
        self._set_status("正在调用本机豆包 AI 解析查询…", busy=True)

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
        self.ai_btn.configure(text="AI 搜")
        self._refresh_ai_status()
        self._refresh_quota()
        if error:
            self._refresh_results(show_status=False)
            self._set_status(f"AI 解析失败（已退回普通搜索）：{error}", error=True)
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

        category = str(parsed.get("category") or "").strip()
        if category in _CATEGORY_TEXT:
            self.category_var.set(category)
        if keyword_text:
            self.search_var.set(keyword_text)
        # search_var 的 trace 会清空日期，这里在赋值之后再回填
        self._date_from = str(parsed.get("date_from") or "").strip()
        self._date_to = str(parsed.get("date_to") or "").strip()
        date_hint = f"{self._date_from} ~ {self._date_to}".strip(" ~")
        note = f"AI 解析：{keyword_text or query}"
        if date_hint:
            note += f"（时间范围 {date_hint}）"
        if self._refresh_results(show_status=False):
            self._set_status(f"{note}，命中 {len(self._rows)} 项")

    def _toggle_ai_tag(self, level):
        if self._tag_stop is not None:
            self._tag_stop.set()
            button = self.ai_buttons[level]
            button.configure(state="disabled", text="正在停止…")
            self._set_status("等待当前批次或文档组完成后停止。", busy=True)
        else:
            self._start_ai_tag(level)

    def _confirm_reread_all(self):
        if self._tag_stop is not None or self.db is None or not self._require_ai():
            return
        owner = self._settings_win if self._settings_win and self._settings_win.winfo_exists() else self.root
        paths = [row["path"] for row in self.db.search(limit=None) if not row["is_dir"]]
        if not paths:
            owned_message(owner, messagebox.showinfo, "全量重跑精读", "资料库暂无可精读文件。")
            return
        if owned_message(owner, messagebox.askyesno, "按 V2.6 新规则全量重跑精读",
                         f"将处理资料库中全部 {len(paths)} 个文件，更新 AI 摘要和 AI 标签，"
                         "保留手动标签。此操作会消耗豆包额度，是否继续？"):
            self._start_ai_tag("fine", paths=paths)

    def _start_ai_tag(self, level, *, paths=None):
        from core.library import ai_tag_documents

        if self._tag_stop is not None or self.db is None or not self._require_ai():
            return
        name = _AI_NAMES[level]
        paths = list(self._checked.values()) if paths is None else paths
        if level != "coarse" and not paths:
            owned_message(self.root, messagebox.showinfo, "请选择文档",
                          f"请先勾选要{name[3:]}的文件，或点击列表第一列的表头。")
            return
        if not paths:
            paths = self._matching_files(pending_only=True)
            if paths is None:
                return
        if not paths:
            self._set_status("当前筛选没有可以粗读的未总结文件。")
            return

        cli = load_config(self._config_path()).get("doubao_exe")
        stop = self._tag_stop = threading.Event()
        self._tag_level = level
        for key, button in self.ai_buttons.items():
            if key == level:
                button.configure(text=f"停止{name}")
            else:
                button.configure(state="disabled")
        self.feedback.begin(f"准备{name}，选中 {len(paths)} 个文件。")
        self._set_status(f"正在准备{name}…", busy=True)

        def worker():
            failures = []
            done = 0
            error = ""

            def on_item(path, meta, item_error):
                nonlocal done
                usage.files += 1
                if item_error is not None:
                    failures.append((path, item_error))
                elif meta is not None:
                    done += 1
                self._post(self._ai_tag_item_done, path, item_error)

            try:
                with self.quota.task(level, allowed=lambda: ai_allowed(self._config_path())) as usage:
                    ai_tag_documents(
                        self.db, paths, cli, force=True, ai_level=level, cancelled=stop.is_set,
                        on_start=lambda group: self._post(self._ai_tag_started, group),
                        on_item=on_item,
                        on_progress=lambda *state: self._post(self._ai_progress, *state),
                        on_grouped=lambda count: self._post(self.feedback.set_grouped, count),
                        on_log=lambda line: self._post(self.feedback.write, line),
                    )
            except DoubaoError as exc:
                error = str(exc)
            except Exception as exc:
                error = str(exc)
            self._post(self._ai_tag_finished, done, failures, stop.is_set(), error)

        threading.Thread(target=worker, daemon=True).start()

    def _ai_tag_started(self, group):
        for path in group:
            key = _path_key(path)
            self._ai_failed.discard(key)
            self._ai_reading.add(key)
            self._refresh_ai_row(path)
        if not self._tag_stop.is_set():
            self._set_status(f"AI 正在阅读 {os.path.basename(group[0])}", busy=True)

    def _ai_tag_item_done(self, path, error):
        key = _path_key(path)
        self._ai_reading.discard(key)
        self._ai_failed.discard(key)
        if error:
            self._ai_failed.add(key)
            self.feedback.write(f"{os.path.basename(path)}：{error}")
        self._refresh_ai_row(path)

    def _ai_progress(self, done, total, part, parts):
        self.feedback.set_progress(done, total, part, parts, "批")
        if done:
            self._refresh_overview()
            if self.state_filter.get() in ("none", "coarse", "fine", "read_failed", "empty"):
                self._refresh_results(show_status=False)

    def _ai_tag_finished(self, done, failures, stopped, error):
        name = _AI_NAMES[self._tag_level]
        self._tag_stop = self._tag_level = None
        self._ai_reading.clear()
        for level, button in self.ai_buttons.items():
            button.configure(text=_AI_NAMES[level])
        self.feedback.finish()
        self._refresh_results(show_status=False)
        self._refresh_overview()
        summary = f"{name}{'已停止' if stopped else '结束'} · 完成 {done} 项，失败 {len(failures)} 项"
        self._set_status(RATE_LIMIT_MESSAGE if error.startswith(RATE_LIMIT_MESSAGE) else summary,
                         error=bool(failures or error))
        self.feedback.write(summary)
        if error:
            self.feedback.write(error)
        if failures or error:
            from tkinter.scrolledtext import ScrolledText

            if refocus(getattr(self, "_ai_error_win", None)):
                self._ai_error_win.destroy()
            window = self._ai_error_win = tk.Toplevel(self.root)
            window.transient(self.root)
            apply_window_icon(window, self._app_dir())
            window.title("AI 读取失败详情")
            window.geometry("740x420")
            ttk.Label(window, text=summary, padding=10).pack(anchor="w")
            details = ScrolledText(window, wrap="word", font=_FONT_SM)
            details.pack(fill="both", expand=True, padx=10)
            reports = [f"{path}\n{detail}" for path, detail in failures]
            if error:
                reports.insert(0, error)
            details.insert("1.0", "\n\n".join(reports))
            details.configure(state="disabled")
            ttk.Button(window, text="关闭", command=window.destroy).pack(pady=8)
            front_dialog(window)

    def _sync_clicked(self) -> None:
        from core.scanner import sync_directories

        if self._syncing:
            return
        if self.db is None:
            self._set_status("数据库未就绪，无法同步", error=True)
            return
        roots = load_config(self._config_path()).get("watch_dirs", [])
        if not roots:
            self._set_status("请先在资料库管理中设置默认工作区。", error=True)
            return
        self._syncing = True
        self.sync_btn.configure(state="disabled", text="同步中…")
        self._set_status("正在同步默认工作区…", busy=True)

        def worker():
            result, error = {}, ""
            try:
                if not any(os.path.isdir(root) for root in roots):
                    raise OSError("默认工作区的目录均不可访问。")
                result = sync_directories(self.db, roots)
            except Exception as exc:
                error = str(exc)
            try:
                self.db.record_sync(datetime.now().isoformat(timespec="seconds"), not error)
            except Exception as exc:
                error = f"{error} 无法记录同步结果：{exc}".strip()
            self._post(self._sync_done, result, error)

        threading.Thread(target=worker, daemon=True).start()

    def _sync_done(self, result, error):
        self._syncing = False
        self.sync_btn.configure(state="normal", text="同步")
        self._refresh_results(show_status=False)
        self._refresh_overview()
        if error:
            self._set_status(f"同步失败：{error}", error=True)
            return
        self._set_status(
            f"同步完成，更新位置 {result['updated']} 项，移除索引 {result['removed']} 项。"
            f"另发现 {result['new_documents']} 个未入库新文档，可在资料库管理入库"
        )

    # ------------------------------------------------------------------ #
    # 托盘（Windows 原生零依赖 Shell_NotifyIconW）
    # ------------------------------------------------------------------ #
    def _setup_tray(self) -> None:
        if os.name == "nt":
            try:
                from ui.win_tray import NativeWinTray

                tray = NativeWinTray(
                    tooltip="DocFinder · 左键搜索 / 右键菜单",
                    on_open=lambda: self._post(self._show_window),
                    on_quit=lambda: self._post(self._quit),
                    icon_path=self.icon_path,
                )
                if tray.start():
                    self._tray_icon = tray
                    self._tray_ready = True
                    return
            except Exception:
                pass
        self._tray_ready = False
        self._tray_icon = None

    def _show_window(self) -> None:
        try:
            self.root.deiconify()
            self.root.state("normal")
            self.root.lift()
            self.root.focus_force()
            self.search_entry.focus_set()
            self.search_entry.select_range(0, "end")
        except Exception:
            pass

    def _on_close(self) -> None:
        if not load_config(self._config_path()).get("close_to_tray", True):
            self._quit()
            return
        if self._tray_ready:
            self.root.withdraw()
            self._set_status("已最小化到右下角托盘：左键直接搜索，右键可退出")
            return
        try:
            self.root.iconify()
            self._set_status("已最小化到任务栏（Ctrl+Q 退出）")
        except Exception:
            self.root.destroy()

    def _quit(self) -> None:
        library = self._library_win
        library_busy = library is not None and library.winfo_exists() and library.stop is not None
        if self._tag_stop is not None or self._syncing or library_busy or self._ai_busy or self._removing:
            if self._tag_stop is not None:
                self._tag_stop.set()
            if library_busy:
                library._cancel()
            self._set_status("等待当前后台操作结束后退出…", busy=True)
            if not getattr(self, "_quit_pending", False):
                self._quit_pending = True
                self._quit_job = self.root.after(160, self._wait_to_quit)
            return
        self._closed = True
        for job in (self._version_job, self._event_job, self._onboarding_job,
                    self._search_job, self._quit_job):
            if job is not None:
                self.root.after_cancel(job)
        self.root.destroy()

    def _wait_to_quit(self):
        self._quit_job = None
        self._quit_pending = False
        self._quit()

    def _set_status(self, text: str, error: bool = False, *, busy=False) -> None:
        icon, color = ("❌ ", _DANGER) if error else ("", _ACCENT) if busy else ("✅ ", _SUCCESS)
        self.status_var.set(icon + text)
        self.status_label.configure(fg=color)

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
        if category in _CATEGORY_TEXT:
            self.category_var.set(category)
        self._refresh_results()


def run_tray_app(db_path: Optional[str] = None, *, show_requested=None) -> None:
    """全局入口：创建并运行托盘搜索应用。"""
    app = DocFinderApp(db_path, show_requested=show_requested)
    app.apply_startup_args()
    app.run()


if __name__ == "__main__":
    run_tray_app(sys.argv[1] if len(sys.argv) > 1 else None)

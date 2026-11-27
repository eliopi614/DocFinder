"""Bottom collapsible Task Center drawer (V3.0 handbook section 4.7).

Combines progress display, grouped needs-attention failure remediation,
and bounded (500-line) monospace task log into one expandable drawer.
Strictly consumes ``TaskCenterViewModel`` and ``failure_vm.group_failures``.
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import filedialog
from typing import Callable, Iterable

from ui import copy_text as copy
from ui.kit.feedback import DfProgress
from ui.kit.scroll import DfScrollFrame
from ui.kit.style import DfScrolledText
from ui.kit.widgets import DfButton, DfCard, DfStatusPill
from ui.theme import COLORS as C, S, SPACE, STATUS_PILLS, font_tuple
from ui.viewmodels.failure_vm import (
    CAT_AI_FAILED,
    CAT_EMPTY,
    CAT_FILE_LOCKED,
    CAT_FILE_MISSING,
    CAT_RATE_LIMITED,
    CAT_READ_FAILED,
    CAT_RECYCLE_FAILED,
    FailureGroup,
    FailureItem,
    group_failures,
)
from ui.viewmodels.task_vm import MAX_LOG_LINES, TaskCenterViewModel, TaskRecord, TaskState

DEFAULT_DRAWER_HEIGHT = 280
MIN_DRAWER_HEIGHT = 160
MAX_DRAWER_HEIGHT = 480
MAX_GROUP_ITEMS_SHOWN = 80


class TaskCenterDrawer(tk.Frame):
    """Expandable bottom drawer with three tabs: Progress / Needs Attention / Logs."""

    def __init__(
        self,
        parent,
        task_vm: TaskCenterViewModel,
        *,
        on_collapse: Callable[[], None] | None = None,
        on_stop_task: Callable[[str], None] | None = None,
        on_resume_task: Callable[[str], None] | None = None,
        on_view_result: Callable[[TaskRecord], None] | None = None,
        on_deep_read: Callable[[tuple[str, ...]], None] | None = None,
        on_retry_ai: Callable[[tuple[FailureItem, ...]], None] | None = None,
        on_manual_tag: Callable[[tuple[str, ...]], None] | None = None,
        on_open_file: Callable[[str], None] | None = None,
        on_locate_file: Callable[[str], None] | None = None,
        on_filter_empty: Callable[[], None] | None = None,
        on_retry_recycle: Callable[[tuple[str, ...]], None] | None = None,
        on_remove_missing: Callable[[tuple[str, ...]], None] | None = None,
        on_open_credits: Callable[[], None] | None = None,
        on_open_log_folder: Callable[[], None] | None = None,
        on_toast: Callable[[str], None] | None = None,
    ):
        self._drawer_height = S(DEFAULT_DRAWER_HEIGHT)
        super().__init__(parent, bg=C["bg.surface"], height=self._drawer_height, bd=0, highlightthickness=0)
        self.pack_propagate(False)

        self.task_vm = task_vm
        self.on_collapse = on_collapse
        self.on_stop_task = on_stop_task
        self.on_resume_task = on_resume_task
        self.on_view_result = on_view_result
        self.on_deep_read = on_deep_read
        self.on_retry_ai = on_retry_ai
        self.on_manual_tag = on_manual_tag
        self.on_open_file = on_open_file
        self.on_locate_file = on_locate_file
        self.on_filter_empty = on_filter_empty
        self.on_retry_recycle = on_retry_recycle
        self.on_remove_missing = on_remove_missing
        self.on_open_credits = on_open_credits
        self.on_open_log_folder = on_open_log_folder
        self.on_toast = on_toast

        self.active_tab = "progress"
        self._failure_items: list[FailureItem] = []
        self._expanded_groups: set[str] = {CAT_READ_FAILED}
        self._filter_category: str | None = None
        self._drag_start_y = 0
        self._drag_start_height = self._drawer_height

        self._build_chrome()
        self.refresh_all()

    # ------------------------------------------------------------------
    # Layout & chrome
    # ------------------------------------------------------------------
    def _build_chrome(self):
        # Top resize handle
        self.handle = tk.Frame(self, bg=C["border.default"], height=S(4), cursor="sb_v_double_arrow")
        self.handle.pack(fill="x")
        self.handle.bind("<ButtonPress-1>", self._begin_drag)
        self.handle.bind("<B1-Motion>", self._do_drag)

        # Header bar with tabs and collapse button
        header = tk.Frame(self, bg=C["bg.surface"], bd=0)
        header.pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["xs"]))

        tk.Label(
            header, text=copy.TASK_CENTER_TITLE, bg=C["bg.surface"], fg=C["text.primary"],
            font=font_tuple("section"), bd=0, padx=0, pady=0,
        ).pack(side="left", padx=(0, S(SPACE["m"])))

        self.tab_buttons: dict[str, DfButton] = {}
        for tab_key, label_text in (
            ("progress", copy.TASK_TAB_PROGRESS),
            ("attention", copy.TASK_TAB_NEEDS_ATTENTION),
            ("logs", copy.TASK_TAB_LOGS),
        ):
            btn = DfButton(
                header, label_text, lambda k=tab_key: self.select_tab(k),
                variant="ghost", size="sm", background=C["bg.surface"],
            )
            btn.pack(side="left", padx=(0, S(SPACE["xs"])))
            self.tab_buttons[tab_key] = btn

        self.collapse_btn = DfButton(
            header, copy.TASK_DRAWER_COLLAPSE, self._collapse,
            variant="ghost", size="sm", background=C["bg.surface"],
        )
        self.collapse_btn.pack(side="right")

        tk.Frame(self, bg=C["border.default"], height=S(1)).pack(fill="x")

        # Body container holding the three tab pages
        self.pages_host = tk.Frame(self, bg=C["bg.page"], bd=0)
        self.pages_host.pack(fill="both", expand=True)

        # Tab 1: Progress
        self.progress_page = DfScrollFrame(self.pages_host)
        self.progress_page.configure(bg=C["bg.page"])
        self.progress_page.canvas.configure(bg=C["bg.page"])
        self.progress_page.content.configure(bg=C["bg.page"])

        # Tab 2: Needs attention
        self.attention_page = DfScrollFrame(self.pages_host)
        self.attention_page.configure(bg=C["bg.page"])
        self.attention_page.canvas.configure(bg=C["bg.page"])
        self.attention_page.content.configure(bg=C["bg.page"])

        # Tab 3: Logs
        self.logs_page = tk.Frame(self.pages_host, bg=C["bg.page"], bd=0)
        log_bar = tk.Frame(self.logs_page, bg=C["bg.page"], bd=0)
        log_bar.pack(fill="x", padx=S(SPACE["l"]), pady=(S(SPACE["s"]), S(SPACE["xs"])))
        self.copy_logs_btn = DfButton(
            log_bar, copy.TASK_COPY_ALL_LOGS, self._copy_all_logs,
            variant="secondary", size="sm",
        )
        self.copy_logs_btn.pack(side="left", padx=(0, S(SPACE["s"])))
        self.open_log_dir_btn = DfButton(
            log_bar, copy.TASK_OPEN_LOG_FOLDER, self._open_log_folder,
            variant="secondary", size="sm",
        )
        self.open_log_dir_btn.pack(side="left")

        self.log_text = DfScrolledText(
            self.logs_page, wrap="word", font=font_tuple("mono"),
            padx=S(SPACE["s"]), pady=S(SPACE["xs"]),
        )
        self.log_text.pack(fill="both", expand=True, padx=S(SPACE["l"]), pady=(0, S(SPACE["s"])))
        self.log_text.configure(state="disabled")

        self._pages = {
            "progress": self.progress_page,
            "attention": self.attention_page,
            "logs": self.logs_page,
        }
        self._show_active_page()

    def _begin_drag(self, event):
        self._drag_start_y = event.y_root
        self._drag_start_height = self._drawer_height

    def _do_drag(self, event):
        delta = self._drag_start_y - event.y_root
        new_h = max(S(MIN_DRAWER_HEIGHT), min(S(MAX_DRAWER_HEIGHT), self._drag_start_height + delta))
        if new_h != self._drawer_height:
            self._drawer_height = new_h
            self.configure(height=new_h)

    def _collapse(self):
        if self.on_collapse:
            self.on_collapse()

    # ------------------------------------------------------------------
    # Public state updates
    # ------------------------------------------------------------------
    def select_tab(self, tab_key: str, *, filter_category: str | None = None) -> None:
        if tab_key not in self._pages:
            return
        self.active_tab = tab_key
        if filter_category is not None:
            self._filter_category = filter_category
            self._expanded_groups.add(filter_category)
        elif tab_key != "attention":
            self._filter_category = None
        self._show_active_page()
        if tab_key == "progress":
            self.refresh_progress()
        elif tab_key == "attention":
            self.refresh_attention()
        elif tab_key == "logs":
            self.refresh_logs()

    def set_failures(self, items: Iterable[FailureItem]) -> None:
        self._failure_items = list(items)
        self._update_tab_labels()
        if self.active_tab == "attention":
            self.refresh_attention()

    def add_failures(self, items: Iterable[FailureItem]) -> None:
        by_key = {(item.path, item.category): item for item in self._failure_items}
        for item in items:
            by_key[(item.path, item.category)] = item
        self._failure_items = list(by_key.values())
        self._update_tab_labels()
        if self.active_tab == "attention":
            self.refresh_attention()

    def failure_count(self) -> int:
        return len(self._failure_items)

    def refresh_all(self) -> None:
        self._update_tab_labels()
        self.refresh_progress()
        self.refresh_attention()
        self.refresh_logs()

    def _show_active_page(self) -> None:
        for key, page in self._pages.items():
            if key == self.active_tab:
                page.pack(fill="both", expand=True)
            else:
                page.pack_forget()
        for key, btn in self.tab_buttons.items():
            btn.variant = "primary" if key == self.active_tab else "ghost"
            btn.redraw()

    def _update_tab_labels(self) -> None:
        count = len(self._failure_items)
        label_text = (
            copy.TASK_TAB_NEEDS_ATTENTION_FMT.format(count=count)
            if count > 0
            else copy.TASK_TAB_NEEDS_ATTENTION
        )
        self.tab_buttons["attention"].set_text(label_text)

    # ------------------------------------------------------------------
    # Tab 1: Progress
    # ------------------------------------------------------------------
    def refresh_progress(self) -> None:
        host = self.progress_page.content
        for child in host.winfo_children():
            child.destroy()

        active = self.task_vm.active_task
        queued = self.task_vm.queued_tasks
        history = self.task_vm.history

        if active is None and not queued and not history:
            tk.Label(
                host, text=copy.TASK_NO_ACTIVE, bg=C["bg.page"], fg=C["text.tertiary"],
                font=font_tuple("body"), anchor="w", bd=0,
            ).pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["l"]))
            return

        if active is not None:
            self._render_active_task(host, active)

        for task in queued:
            card = DfCard(host)
            card.pack(fill="x", padx=S(SPACE["l"]), pady=(S(SPACE["s"]), 0))
            row = tk.Frame(card, bg=C["bg.surface"], bd=0)
            row.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["s"]))
            DfStatusPill(row, copy.TASK_QUEUED_LABEL, "neutral").pack(side="left", padx=(0, S(SPACE["s"])))
            tk.Label(
                row, text=f"{task.title} ({task.total:,})", bg=C["bg.surface"], fg=C["text.primary"],
                font=font_tuple("body"), anchor="w",
            ).pack(side="left", fill="x", expand=True)

        for task in reversed(history[-12:]):
            self._render_history_task(host, task)

    def _render_active_task(self, host: tk.Frame, task: TaskRecord) -> None:
        card = DfCard(host)
        card.pack(fill="x", padx=S(SPACE["l"]), pady=(S(SPACE["s"]), 0))
        inner = tk.Frame(card, bg=C["bg.surface"], bd=0)
        inner.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["s"]))

        top = tk.Frame(inner, bg=C["bg.surface"], bd=0)
        top.pack(fill="x")
        tk.Label(
            top, text=f"↻ {task.title}", bg=C["bg.surface"], fg=C["text.primary"],
            font=font_tuple("bodyStrong"), anchor="w",
        ).pack(side="left")
        tk.Label(
            top, text=f"{task.done} / {task.total}", bg=C["bg.surface"], fg=C["text.secondary"],
            font=font_tuple("captionStrong"), anchor="e",
        ).pack(side="right")

        bar = DfProgress(inner, maximum=max(1, task.total))
        if task.total > 0:
            bar.set_value(task.done, task.total)
        else:
            bar.start_indeterminate()
        bar.pack(fill="x", pady=(S(SPACE["xs"]), S(SPACE["xs"])))

        bottom = tk.Frame(inner, bg=C["bg.surface"], bd=0)
        bottom.pack(fill="x")
        current_name = os.path.basename(task.current_item) if task.current_item else "…"
        meta_text = copy.TASK_ACTIVE_META_FMT.format(
            item=current_name, succeeded=task.succeeded, skipped=task.skipped, failed=task.failed,
        )
        tk.Label(
            bottom, text=meta_text, bg=C["bg.surface"], fg=C["text.secondary"],
            font=font_tuple("caption"), anchor="w",
        ).pack(side="left", fill="x", expand=True)

        stopping = task.state == TaskState.STOPPING
        stop_btn = DfButton(
            bottom,
            copy.TASK_STOPPING_BTN if stopping else copy.TASK_STOP_BTN,
            lambda tid=task.task_id: self._handle_stop(tid),
            variant="secondary",
            size="sm",
        )
        if stopping:
            stop_btn.set_enabled(False)
        stop_btn.pack(side="right")

        if stopping:
            tk.Label(
                inner, text=copy.TASK_STOP_NOTE, bg=C["bg.surface"], fg=C["text.tertiary"],
                font=font_tuple("caption"), anchor="w",
            ).pack(fill="x", pady=(S(SPACE["xs"]), 0))

    def _render_history_task(self, host: tk.Frame, task: TaskRecord) -> None:
        card = DfCard(host)
        card.pack(fill="x", padx=S(SPACE["l"]), pady=(S(SPACE["s"]), 0))
        row = tk.Frame(card, bg=C["bg.surface"], bd=0)
        row.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["s"]))

        if task.state == TaskState.PARTIAL:
            text = copy.TASK_PARTIAL_FMT.format(title=task.title, done=task.done, total=task.total)
            fg = STATUS_PILLS["warning"]["fg"]
        elif task.state == TaskState.FAILED:
            text = copy.TASK_FAILED_FMT.format(title=task.title, succeeded=task.succeeded, failed=task.failed)
            fg = STATUS_PILLS["danger"]["fg"]
        else:
            text = copy.TASK_COMPLETED_FMT.format(title=task.title, succeeded=task.succeeded)
            fg = STATUS_PILLS["success"]["fg"]

        tk.Label(
            row, text=text, bg=C["bg.surface"], fg=fg,
            font=font_tuple("body"), anchor="w",
        ).pack(side="left", fill="x", expand=True)

        if task.can_resume and task.remaining_paths:
            DfButton(
                row,
                copy.TASK_RESUME_FMT.format(count=len(task.remaining_paths)),
                lambda tid=task.task_id: self.on_resume_task and self.on_resume_task(tid),
                variant="primary",
                size="sm",
            ).pack(side="right", padx=(S(SPACE["s"]), 0))
        elif self.on_view_result:
            DfButton(
                row,
                copy.TASK_VIEW_RESULT,
                lambda rec=task: self.on_view_result(rec),
                variant="link",
                size="sm",
                background=C["bg.surface"],
            ).pack(side="right")

    def _handle_stop(self, task_id: str) -> None:
        self.task_vm.request_stop(task_id)
        if self.on_stop_task:
            self.on_stop_task(task_id)
        self.refresh_progress()

    # ------------------------------------------------------------------
    # Tab 2: Needs attention (grouped failures)
    # ------------------------------------------------------------------
    def refresh_attention(self) -> None:
        host = self.attention_page.content
        for child in host.winfo_children():
            child.destroy()

        groups = group_failures(self._failure_items)
        if self._filter_category:
            filtered = [g for g in groups if g.category == self._filter_category]
            if filtered:
                groups = filtered

        if not groups:
            tk.Label(
                host, text=copy.TASK_NO_NEEDS_ATTENTION, bg=C["bg.page"], fg=C["text.tertiary"],
                font=font_tuple("body"), anchor="w", bd=0,
            ).pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["l"]))
            return

        for group in groups:
            self._render_failure_group(host, group)

    def _render_failure_group(self, host: tk.Frame, group: FailureGroup) -> None:
        card = DfCard(host)
        card.pack(fill="x", padx=S(SPACE["l"]), pady=(S(SPACE["s"]), 0))
        inner = tk.Frame(card, bg=C["bg.surface"], bd=0)
        inner.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["s"]))

        expanded = group.category in self._expanded_groups
        header = tk.Frame(inner, bg=C["bg.surface"], bd=0)
        header.pack(fill="x")

        arrow = "▾" if expanded else "▸"
        toggle_btn = DfButton(
            header,
            f"{arrow} {group.title}（{len(group.items)}）",
            lambda cat=group.category: self._toggle_group(cat),
            variant="ghost",
            size="sm",
            background=C["bg.surface"],
        )
        toggle_btn.pack(side="left")

        DfStatusPill(header, group.title, group.pill_token).pack(side="left", padx=(S(SPACE["xs"]), S(SPACE["s"])))

        tk.Label(
            header, text=group.description, bg=C["bg.surface"], fg=C["text.secondary"],
            font=font_tuple("caption"), anchor="w",
        ).pack(side="left", fill="x", expand=True)

        # Remedy buttons row (strictly driven by FailureGroup)
        actions = tk.Frame(inner, bg=C["bg.surface"], bd=0)
        actions.pack(fill="x", pady=(S(SPACE["xs"]), 0))

        primary_variant = "ai" if group.allow_deep_read else "secondary"
        DfButton(
            actions,
            group.primary_remedy,
            lambda g=group: self._invoke_primary_remedy(g),
            variant=primary_variant,
            size="sm",
        ).pack(side="left", padx=(0, S(SPACE["xs"])))

        for remedy in group.secondary_remedies:
            DfButton(
                actions,
                remedy,
                lambda g=group, r=remedy: self._invoke_secondary_remedy(g, r),
                variant="secondary",
                size="sm",
            ).pack(side="left", padx=(0, S(SPACE["xs"])))

        if expanded:
            for item in group.items[:MAX_GROUP_ITEMS_SHOWN]:
                row = tk.Frame(inner, bg=C["bg.subtle"], bd=0)
                row.pack(fill="x", pady=(S(SPACE["xs"]), 0))
                tk.Label(
                    row, text=item.name or item.path, bg=C["bg.subtle"], fg=C["text.primary"],
                    font=font_tuple("captionStrong"), anchor="w",
                ).pack(side="left", padx=(S(SPACE["s"]), S(SPACE["s"])), pady=S(SPACE["xs"]))
                folder = os.path.dirname(item.path)
                if folder:
                    tk.Label(
                        row, text=folder, bg=C["bg.subtle"], fg=C["text.tertiary"],
                        font=font_tuple("caption"), anchor="w",
                    ).pack(side="left", fill="x", expand=True)
                DfButton(
                    row, copy.DETAIL_COPY_LOCATE,
                    lambda p=item.path: self.on_locate_file and self.on_locate_file(p),
                    variant="link", size="sm", background=C["bg.subtle"],
                ).pack(side="right", padx=(0, S(SPACE["xs"])))
                DfButton(
                    row, copy.DETAIL_COPY_OPEN,
                    lambda p=item.path: self.on_open_file and self.on_open_file(p),
                    variant="link", size="sm", background=C["bg.subtle"],
                ).pack(side="right")

    def _toggle_group(self, category: str) -> None:
        if category in self._expanded_groups:
            self._expanded_groups.discard(category)
        else:
            self._expanded_groups.add(category)
        self.refresh_attention()

    def _invoke_primary_remedy(self, group: FailureGroup) -> None:
        paths = tuple(item.path for item in group.items if item.path)
        if group.category == CAT_READ_FAILED and group.allow_deep_read:
            if self.on_deep_read:
                self.on_deep_read(paths)
        elif group.category in (CAT_AI_FAILED, CAT_RATE_LIMITED):
            if self.on_retry_ai:
                self.on_retry_ai(group.items)
        elif group.category == CAT_EMPTY:
            if self.on_filter_empty:
                self.on_filter_empty()
        elif group.category in (CAT_RECYCLE_FAILED, CAT_FILE_LOCKED):
            if self.on_retry_recycle:
                self.on_retry_recycle(paths)
        elif group.category == CAT_FILE_MISSING:
            if self.on_remove_missing:
                self.on_remove_missing(paths)
        else:
            self.select_tab("logs")

    def _invoke_secondary_remedy(self, group: FailureGroup, remedy: str) -> None:
        paths = tuple(item.path for item in group.items if item.path)
        if remedy == "只手动打标签":
            if self.on_manual_tag:
                self.on_manual_tag(paths)
        elif remedy == copy.TASK_EXPORT_LIST:
            self._export_group_list(group)
        elif remedy == "查看原因":
            self.select_tab("logs")
        elif remedy == copy.CLAIM_DAILY_AI:
            if self.on_open_credits:
                self.on_open_credits()
        elif remedy == copy.DETAIL_OPEN_FOLDER and paths:
            if self.on_locate_file:
                self.on_locate_file(paths[0])

    def _export_group_list(self, group: FailureGroup) -> None:
        target = filedialog.asksaveasfilename(
            parent=self.winfo_toplevel(),
            title=copy.TASK_EXPORT_TITLE,
            defaultextension=".txt",
            filetypes=[("Text", "*.txt"), (copy.ALL_FILES, "*.*")],
        )
        if not target:
            return
        lines = [f"{item.path}\t{item.plain_reason}" for item in group.items]
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        if self.on_toast:
            self.on_toast(copy.TASK_EXPORT_DONE_FMT.format(count=len(lines), path=os.path.basename(target)))

    # ------------------------------------------------------------------
    # Tab 3: Logs (bounded to MAX_LOG_LINES = 500)
    # ------------------------------------------------------------------
    def refresh_logs(self) -> None:
        lines = self.task_vm.logs[-MAX_LOG_LINES:]
        text = "\n".join(lines) if lines else copy.TASK_LOG_EMPTY
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.insert("1.0", text)
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def _copy_all_logs(self) -> None:
        content = "\n".join(self.task_vm.logs[-MAX_LOG_LINES:])
        top = self.winfo_toplevel()
        top.clipboard_clear()
        top.clipboard_append(content)
        if self.on_toast:
            self.on_toast(copy.TASK_COPIED_TOAST)

    def _open_log_folder(self) -> None:
        if self.on_open_log_folder:
            self.on_open_log_folder()

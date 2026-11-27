"""资料库管理窗口：外层窗口外壳 + ``DfLibraryPanel``（手册 4.3）。

窗口本身只负责三件事：
1. 承载 ``DfLibraryPanel(layout_mode="full")`` 的左右两栏主体；
2. 底部「检查文件夹变化」提示与同步入口；
3. 「关闭」与带数量的收录主按钮、关闭前确认。

红线：检查文件夹变化只发现、只提醒，绝不自动入库，也绝不自动跑 AI。
"""

import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core.db import _path_key
from core.scanner import sync_directories
from ui import copy_text as copy
from ui.kit.dialogs import DfConfirmSheet
from ui.kit.dpi import set_window_size
from ui.kit.feedback import DfBanner
from ui.kit.widgets import DfButton
from ui.library_panel import DfLibraryPanel, PAGE_SIZE, TYPE_LABELS  # noqa: F401 - 兼容既有公开符号
from ui.theme import COLORS as C, S, SIZES, SPACE, font_tuple
from ui.app_icon import apply_window_icon
from ui.dialog_focus import owned_message, refocus

MODES = (("A", copy.MODE_ALL), ("B", copy.MODE_AI), ("C", copy.MODE_MANUAL))

__all__ = ("LibraryDialog", "WorkspaceList", "front_dialog", "MODES", "TYPE_LABELS", "PAGE_SIZE")


def front_dialog(window):
    refocus(window)
    window.attributes("-topmost", True)
    previous = getattr(window, "_front_job", None)
    if previous is not None:
        window.after_cancel(previous)

    def lower():
        window._front_job = None
        window.attributes("-topmost", False)

    def cancel(event):
        if event.widget is window and window._front_job is not None:
            window.after_cancel(window._front_job)
            window._front_job = None

    if not hasattr(window, "_front_job"):
        window.bind("<Destroy>", cancel, add="+")
    window._front_job = window.after(200, lower)


class WorkspaceList(ttk.Frame):
    """新手引导第二步沿用的多选目录列表（保持既有行为）。"""

    def __init__(self, master, roots, on_change):
        super().__init__(master)
        self.on_change = on_change
        self.listbox = tk.Listbox(self, height=3, selectmode="extended", exportselection=False)
        scroll = ttk.Scrollbar(self, style="Df.Vertical.TScrollbar", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        scroll.pack(side="left", fill="y")
        controls = ttk.Frame(self)
        controls.pack(side="left", padx=(S(8), 0))
        self.add = DfButton(controls, text=copy.ADD_FOLDER, command=self._add)
        self.remove = DfButton(controls, text=copy.REMOVE_SELECTED, command=self._remove)
        self.add.pack(fill="x")
        self.remove.pack(fill="x", pady=(S(4), 0))
        for path in roots:
            self.listbox.insert("end", path)

    def paths(self):
        return list(self.listbox.get(0, "end"))

    def set_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        for widget in (self.listbox, self.add, self.remove):
            widget.configure(state=state)

    def _add(self):
        path = filedialog.askdirectory(parent=self, mustexist=True, title=copy.CHOOSE_FOLDERS)
        if path and _path_key(path) not in {_path_key(root) for root in self.paths()}:
            self.listbox.insert("end", os.path.normpath(path))
            self.on_change()

    def _remove(self):
        selected = self.listbox.curselection()
        for index in reversed(selected):
            self.listbox.delete(index)
        if selected:
            self.on_change()


class LibraryDialog(tk.Toplevel):
    """资料库管理窗口（1000×680），主体为 full 模式面板。"""

    def __init__(self, master, db, config_path, *, roots=None, mode="A", autostart=False,
                 from_onboarding=False, on_import=None, on_complete=None, quota=None,
                 on_quota=None, on_open_tasks=None, on_ai_organize=None):
        super().__init__(master)
        self.configure(bg=C["bg.page"])
        self.transient(master)
        apply_window_icon(self)
        self.title(copy.LIBRARY_WINDOW_TITLE)
        set_window_size(self, SIZES["library.width"], SIZES["library.height"],
                        minimum=(780, 520), center_on=master)

        self.db = db
        self.config_path = config_path
        self.from_onboarding = bool(from_onboarding)
        self.on_import = on_import
        self.on_complete = on_complete
        self.on_quota = on_quota
        self.on_open_tasks = on_open_tasks
        self.on_ai_organize = on_ai_organize

        self._syncing = False
        self._sync_events = queue.SimpleQueue()
        self._sync_banner = None
        self._last_check_text = copy.LIB_SYNC_FOOTER_IDLE

        self._build_body()
        self._build_footer()
        self.panel = DfLibraryPanel(
            self.panel_host, db, config_path, layout_mode="full", roots=roots,
            initial_mode=mode, autostart=autostart, from_onboarding=from_onboarding,
            quota=quota, on_import=self._import_done, on_complete=self._panel_complete,
            on_quota=on_quota, on_open_tasks=on_open_tasks,
            on_ai_organize=on_ai_organize, on_state_changed=self._refresh_footer,
        )
        self.panel.pack(fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.refresh_ai_consent()
        front_dialog(self)

    # -- 与既有调用方兼容的公开符号 -------------------------------------
    @property
    def stop(self):
        panel = getattr(self, "panel", None)
        return getattr(panel, "stop", None) if panel is not None else None

    @property
    def mode_buttons(self):
        panel = getattr(self, "panel", None)
        return panel.mode_buttons if panel is not None else []

    def refresh_ai_consent(self):
        panel = getattr(self, "panel", None)
        if panel is not None:
            panel.refresh_ai_consent()
        self._refresh_footer()

    # -- 布局 ----------------------------------------------------------
    def _build_body(self):
        self.footer = tk.Frame(self, bg=C["bg.page"], bd=0)
        self.footer.pack(side="bottom", fill="x", padx=S(SPACE["l"]), pady=S(SPACE["l"]))
        self.sync_area = tk.Frame(self, bg=C["bg.page"], bd=0)
        self.sync_area.pack(side="bottom", fill="x", padx=S(SPACE["l"]))
        self.panel_host = tk.Frame(self, bg=C["bg.page"], bd=0)
        self.panel_host.pack(fill="both", expand=True, padx=S(SPACE["l"]),
                             pady=(S(SPACE["l"]), 0))

    def _build_footer(self):
        self.sync_label = tk.Label(
            self.footer, text=self._last_check_text, bg=C["bg.page"],
            fg=C["text.secondary"], font=font_tuple("caption"), anchor="w",
            bd=0, padx=0, pady=0,
        )
        self.sync_label.pack(side="left", padx=(0, S(SPACE["s"])))
        self.check_button = DfButton(
            self.footer, text=copy.CHECK_FOLDER_CHANGES, size="sm", variant="secondary",
            command=self._check_changes,
        )
        self.check_button.pack(side="left")

        self.import_button = DfButton(
            self.footer, text=copy.LIB_IMPORT_BTN_ZERO, variant="primary",
            command=lambda: self.panel.start_import(),
        )
        self.import_button.pack(side="right")
        self.close_button = DfButton(
            self.footer, text=copy.CLOSE, variant="secondary", command=self._on_close,
        )
        self.close_button.pack(side="right", padx=(0, S(SPACE["s"])))

    # -- 底部状态 ------------------------------------------------------
    def _refresh_footer(self):
        if not hasattr(self, "import_button"):
            return
        panel = getattr(self, "panel", None)
        if panel is None:
            return
        text, enabled = panel.import_button_text()
        busy = panel.is_busy()
        self.import_button.configure(text=text)
        self.import_button.set_enabled(enabled and not busy and not self._syncing)
        self.check_button.set_enabled(not busy and not self._syncing)
        self.sync_label.configure(
            text=copy.SYNC_BUTTON_RUNNING if self._syncing else self._last_check_text
        )

    # -- 扫描 / 收录（兼容旧调用） --------------------------------------
    def _scan(self):
        self.panel.start_scan()

    def _import(self):
        self.panel.start_import()

    def _import_done(self):
        if callable(self.on_import):
            self.on_import()

    def _panel_complete(self, summary):
        if (self.from_onboarding and callable(self.on_complete)
                and not self.panel.last_import_cancelled
                and summary.failed == 0):
            self.on_complete(self)

    # -- 检查文件夹变化（只发现、只提醒） -------------------------------
    def _check_changes(self):
        if self._syncing or self.panel.is_busy():
            return
        roots = self.panel.sync_roots()
        roots = [path for path in roots if os.path.isdir(path)]
        if not roots:
            owned_message(self, messagebox.showwarning, copy.WATCH_FOLDERS_UNAVAILABLE,
                          copy.WATCH_FOLDERS_REQUIRED)
            return
        self._syncing = True
        self._hide_sync_banner()
        self._refresh_footer()

        def worker():
            try:
                counts = sync_directories(self.db, roots)
            except Exception as exc:  # noqa: BLE001 - reported in the footer
                self._sync_events.put(("error", str(exc)))
            else:
                self._sync_events.put(("done", counts))

        threading.Thread(target=worker, daemon=True).start()
        self.after(80, self._poll_sync)

    def _poll_sync(self):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            kind, payload = self._sync_events.get_nowait()
        except queue.Empty:
            self.after(80, self._poll_sync)
            return
        self._syncing = False
        if kind == "error":
            owned_message(self, messagebox.showwarning, copy.ACTION_ERROR,
                          copy.LIBRARY_UPDATE_ERROR.format(exc=payload))
        else:
            counts = payload or {}
            new_count = int(counts.get("new_documents", 0) or 0)
            updated = int(counts.get("updated", 0) or 0)
            removed = int(counts.get("removed", 0) or 0)
            self._last_check_text = copy.LIB_SYNC_FOOTER_FMT.format(
                time_text=time.strftime("%H:%M"), new_count=new_count,
            )
            if new_count or updated or removed:
                self._show_sync_banner(new_count, updated, removed)
            if updated or removed:
                self._import_done()
        self._refresh_footer()

    def _show_sync_banner(self, new_count, updated, removed):
        self._hide_sync_banner()
        message = copy.LIB_SYNC_PROMPT_FMT.format(
            new_count=new_count, updated=updated, removed=removed,
        )
        self._sync_banner = DfBanner(
            self.sync_area, message, kind="info",
            actions=[
                (copy.LIB_SYNC_SELECT_IMPORT, self._review_changes),
                (copy.LIB_SYNC_IGNORE, self._hide_sync_banner),
            ],
        )
        self._sync_banner.pack(fill="x")

    def _hide_sync_banner(self):
        if self._sync_banner is not None:
            self._sync_banner.destroy()
            self._sync_banner = None

    def _review_changes(self):
        self._hide_sync_banner()
        self.panel.review_changes()

    # -- 关闭 ----------------------------------------------------------
    def _on_close(self):
        if self.panel.is_busy():
            self.panel.stop_active_task()
            return
        if self._syncing:
            return
        confirm, message = self.panel.should_confirm_close()
        if confirm:
            sheet = DfConfirmSheet(
                self, copy.LIB_CLOSE_CONFIRM_TITLE, message,
                confirm_text=copy.CLOSE, cancel_text=copy.CANCEL,
            )
            self.wait_window(sheet)
            if not sheet.result:
                return
        self.destroy()

    def _cancel(self):
        panel = getattr(self, "panel", None)
        if panel is not None and panel.is_busy():
            panel.stop_active_task()
        else:
            self.destroy()

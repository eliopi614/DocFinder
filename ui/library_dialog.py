"""Workspace library dialog with background discovery, review and import."""

import os
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from core.ai_client import RATE_LIMIT_MESSAGE
from core.config import ai_allowed, load_config, save_config
from core.quota import QuotaTracker
from core.db import _path_key
from core.full_scan import classify_candidates_with_ai
from core.library import import_documents, scan_new_documents
from core.models import WORK_FILETYPES, classify_path
from ui.app_icon import apply_window_icon
from ui.dialog_focus import owned_message, refocus
from ui.task_feedback import TaskFeedback

MODES = (("A", "A 全量入库"), ("B", "B AI 粗读入库"), ("C", "C 手动选择入库"))
TYPE_LABELS = dict(word="Word", excel="Excel", ppt="PPT", pdf="PDF", folder="文件夹", other="其他")
PAGE_SIZE = 300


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
    def __init__(self, master, roots, on_change):
        super().__init__(master)
        self.on_change = on_change
        self.listbox = tk.Listbox(self, height=3, selectmode="extended", exportselection=False)
        scroll = ttk.Scrollbar(self, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        scroll.pack(side="left", fill="y")
        controls = ttk.Frame(self)
        controls.pack(side="left", padx=(8, 0))
        self.add = ttk.Button(controls, text="添加目录", command=self._add)
        self.remove = ttk.Button(controls, text="移除所选", command=self._remove)
        self.add.pack(fill="x")
        self.remove.pack(fill="x", pady=(4, 0))
        for path in roots:
            self.listbox.insert("end", path)

    def paths(self):
        return list(self.listbox.get(0, "end"))

    def set_enabled(self, enabled):
        state = "normal" if enabled else "disabled"
        for widget in (self.listbox, self.add, self.remove):
            widget.configure(state=state)

    def _add(self):
        path = filedialog.askdirectory(parent=self, mustexist=True, title="选择工作区目录")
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
    def __init__(self, master, db, config_path, *, roots=None, mode="A", autostart=False,
                 from_onboarding=False, on_import=None, on_complete=None, quota=None, on_quota=None):
        super().__init__(master)
        self.transient(master)
        apply_window_icon(self)
        self.title("DocFinder · 资料库管理")
        self.geometry("1010x640")
        self.minsize(720, 480)
        self.db = db
        self.config_path = config_path
        self.from_onboarding = from_onboarding
        self.on_import = on_import
        self.on_complete = on_complete
        self.quota = quota if quota is not None else QuotaTracker(
            os.path.join(os.path.dirname(config_path), "ai_stats.json"))
        self.on_quota = on_quota
        self.items = {}
        self.checked = set()
        self.work = set()
        self.page = 0
        self.skipped = 0
        self.discovered = 0
        self.scanned = False
        self.stop = None
        self.events = queue.SimpleQueue()

        cfg = load_config(config_path)
        self.ai_allowed = cfg["ai_consent_granted"]
        self.mode = tk.StringVar(value=mode if mode != "B" or self.ai_allowed else "A")
        self.save_roots = tk.BooleanVar(value=False)
        self.only_work = tk.BooleanVar(value=False)
        self.scan_status = tk.StringVar(value="请选择工作区，再扫描新文档。")
        self.status = tk.StringVar()
        self.page_label = tk.StringVar()
        self._build(cfg.get("watch_dirs", []) if roots is None else roots)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.refresh_ai_consent()
        self._render()
        front_dialog(self)
        if autostart:
            self.after_idle(self._scan)

    def _build(self, roots):
        body = ttk.Frame(self, padding=12)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="工作区目录").pack(anchor="w")
        self.workspace = WorkspaceList(body, roots, self._invalidate)
        self.workspace.pack(fill="x", pady=(4, 5))
        options = ttk.Frame(body)
        options.pack(fill="x")
        self.mode_buttons = []
        for key, label in MODES:
            button = ttk.Radiobutton(options, value=key, text=label, variable=self.mode,
                                     command=self._invalidate)
            button.pack(side="left", padx=(0, 10))
            self.mode_buttons.append(button)
        self.save_check = ttk.Checkbutton(options, text="保存为默认工作区", variable=self.save_roots)
        self.save_check.pack(side="left")
        self.scan_button = ttk.Button(options, text="扫描新文档", command=self._scan)
        self.scan_button.pack(side="right")
        self.consent_hint = ttk.Label(body, text="AI 粗读已关闭，可在主界面「设置」重新开启。")
        ttk.Label(body, textvariable=self.scan_status).pack(anchor="w", pady=(8, 4))

        commands = ttk.Frame(body)
        commands.pack(fill="x", pady=(0, 4))
        self.select_all = ttk.Button(commands, text="全选", command=lambda: self._select(True))
        self.select_none = ttk.Button(commands, text="取消全选", command=lambda: self._select(False))
        self.filter = ttk.Checkbutton(commands, text="仅看 AI 判定工作文档",
                                      variable=self.only_work, command=self._reset_page)
        self.add_files = ttk.Button(commands, text="添加其他文件…", command=self._add_files)
        for widget in (self.select_all, self.select_none, self.filter, self.add_files):
            widget.pack(side="left", padx=(0, 6))
        self.next = ttk.Button(commands, text="下一页", command=lambda: self._page(1))
        self.prev = ttk.Button(commands, text="上一页", command=lambda: self._page(-1))
        self.next.pack(side="right")
        ttk.Label(commands, textvariable=self.page_label, padding=(6, 0)).pack(side="right")
        self.prev.pack(side="right")

        table = ttk.Frame(body)
        table.pack(fill="both", expand=True)
        columns = ("checked", "name", "type", "ai", "path")
        self.tree = ttk.Treeview(table, columns=columns, show="headings", selectmode="browse")
        for key, label, width in zip(columns, ("☑", "文件名", "类型", "AI 建议", "路径"),
                                     (36, 200, 64, 240, 370)):
            self.tree.heading(key, text=label)
            self.tree.column(key, width=width, stretch=key not in ("checked", "type"),
                             anchor="center" if key in ("checked", "type") else "w")
        yscroll = ttk.Scrollbar(table, command=self.tree.yview)
        xscroll = ttk.Scrollbar(table, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=yscroll.set, xscrollcommand=xscroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        xscroll.grid(row=1, column=0, sticky="ew")
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        self.tree.bind("<Button-1>", self._click)
        self.tree.bind("<space>", lambda _event: self._toggle(self.tree.focus()))

        footer = ttk.Frame(body)
        footer.pack(fill="x", pady=(8, 0))
        self.feedback = TaskFeedback(footer)
        self.feedback.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.cancel_button = ttk.Button(footer, text="取消", command=self._cancel)
        self.cancel_button.pack(side="right", padx=(6, 0))
        self.confirm = ttk.Button(footer, text="确认入库所选", command=self._import)
        self.confirm.pack(side="right")
        ttk.Label(body, textvariable=self.status).pack(anchor="w", pady=(4, 0))

    def _invalidate(self):
        self.items.clear()
        self.checked.clear()
        self.work.clear()
        self.only_work.set(False)
        self.scanned = False
        self.scan_status.set("工作区或入库方式已更改，请扫描新文档。")
        self.status.set("")
        self._reset_page()

    def refresh_ai_consent(self):
        enabled = ai_allowed(self.config_path)
        if enabled == self.ai_allowed and enabled:
            return
        self.ai_allowed = enabled
        if enabled:
            self.consent_hint.pack_forget()
        else:
            self.consent_hint.pack(fill="x", before=self.feedback.master)
            if self.mode.get() == "B" and self.stop is not None:
                self.stop.set()
            elif self.mode.get() == "B":
                self.mode.set("A")
                self._invalidate()
        self._controls()

    def _scan(self):
        if self.stop is not None:
            return
        roots = self.workspace.paths()
        if not roots or not any(os.path.isdir(root) for root in roots):
            owned_message(self, messagebox.showwarning, "工作区不可用", "请添加至少一个可访问的目录。")
            return
        cfg = load_config(self.config_path)
        if self.mode.get() == "B" and not cfg["ai_consent_granted"]:
            self.refresh_ai_consent()
            owned_message(self, messagebox.showinfo, "AI 已关闭", "请在「设置」重新开启 AI 粗读。")
            return
        if not self._save_workspace(roots, cfg):
            return
        self._invalidate()
        mode = self.mode.get()

        def job(cancelled, emit):
            items, skipped = scan_new_documents(self.db, roots, cancelled)
            emit("discovery", (len(items), skipped))
            if mode != "B" or not items or cancelled():
                return items, skipped, None
            with self.quota.task("inventory", allowed=lambda: ai_allowed(self.config_path)) as usage:
                def progress(done, *state):
                    usage.files = done
                    emit("progress", (done, *state))

                def batch_done(batch, done):
                    usage.files = done
                    emit("batch", batch)

                classified = classify_candidates_with_ai(
                    items, cfg.get("doubao_exe"), cancelled=cancelled,
                    on_batch=batch_done, on_progress=progress,
                    on_log=lambda line: emit("log", line),
                    on_grouped=lambda count: emit("grouped", count),
                )
            return items, skipped, classified

        self._start("scan", "正在扫描工作区…", job)

    def _save_workspace(self, roots, cfg=None):
        if not self.save_roots.get():
            return True
        try:
            cfg = load_config(self.config_path) if cfg is None else cfg
            cfg.update(watch_dirs=roots, config_version=2)
            save_config(self.config_path, cfg)
        except OSError as exc:
            owned_message(self, messagebox.showerror, "无法保存工作区", str(exc))
            return False
        return True

    def _finish_scan(self, payload):
        items, self.skipped, classified = payload
        self.discovered = len(items)
        self.scanned = True
        self.scan_status.set(f"发现 {self.discovered} 个未入库文档，已跳过 {self.skipped} 个已入库文档")
        mode = self.mode.get()
        if classified is None:
            self.items = {_path_key(item["path"]): item for item in items}
            self.checked = set(self.items) if mode == "A" else set()
        self.status.set("")
        self._render()
        if classified and classified["errors"]:
            owned_message(self, messagebox.showwarning, "部分 AI 分类失败", "\n\n".join(classified["errors"]))
        if mode == "A" and self.from_onboarding:
            self._import()
        elif not items and self.from_onboarding and mode == "B":
            self._finish_import(dict(added=0, skipped=0, failed=[]), False)

    def _show_batch(self, batch):
        for section in ("work_confirmed", "need_review", "ignored"):
            for item in batch[section]:
                key = _path_key(item["path"])
                self.items[key] = dict(item, reason="AI 建议忽略") if section == "ignored" else item
                if section == "work_confirmed":
                    self.work.add(key)
                    self.checked.add(key)
        self._render()

    def _add_files(self):
        paths = filedialog.askopenfilenames(parent=self, title="手动选择要入库的文件",
                                            filetypes=[*WORK_FILETYPES, ("所有文件", "*.*")])
        if not paths:
            return
        indexed = self.db.indexed_keys()
        ignored = 0
        for path in paths:
            key = _path_key(path)
            if key in indexed:
                ignored += 1
                continue
            self.items.setdefault(key, dict(path=path, name=os.path.basename(path),
                                            category=classify_path(path)))
            self.checked.add(key)
        self.status.set(f"手动选择已处理，跳过 {ignored} 个已入库文件。")
        self._reset_page()

    def _import(self):
        if self.stop is not None:
            return
        items = [item for key, item in self.items.items() if key in self.checked]
        empty_setup = self.from_onboarding and self.scanned and not self.items
        if not items and not empty_setup:
            return
        if not self._save_workspace(self.workspace.paths()):
            return
        if not items:
            self._finish_import(dict(added=0, skipped=0, failed=[]), False)
            return
        self._start("import", "正在入库…", lambda cancelled, emit: import_documents(
            self.db, items, cancelled,
            on_progress=lambda done, _: emit("progress", (done, len(items))),
        ))

    def _finish_import(self, result, cancelled):
        if self.on_import:
            self.on_import()
        failed = result["failed"]
        note = f"新增 {result['added']} 项，跳过已入库 {result['skipped']} 项，失败 {len(failed)} 项。"
        if cancelled:
            note = "已停止，已保存的结果会保留。\n" + note
        if failed:
            note += "\n\n" + "\n".join(failed[:15])
            if len(failed) > 15:
                note += f"\n另有 {len(failed) - 15} 项失败。"
        owned_message(self, messagebox.showwarning if failed else messagebox.showinfo, "入库结果", note)
        self.feedback.write(note.splitlines()[0])
        self.status.set(note.splitlines()[0])
        indexed = self.db.indexed_keys()
        for key in self.items.keys() & indexed:
            del self.items[key]
            self.checked.discard(key)
            self.work.discard(key)
        self._reset_page()
        if self.from_onboarding and not cancelled and not failed and self.on_complete:
            self.on_complete(self)

    def _start(self, phase, title, job):
        stop = self.stop = threading.Event()
        self.status.set(title)
        self.feedback.begin(title)
        self._render()

        def worker():
            try:
                payload = job(stop.is_set, lambda kind, data: self.events.put((kind, data)))
            except Exception as exc:
                self.events.put(("error", str(exc)))
            else:
                self.events.put(("done", payload))

        threading.Thread(target=worker, daemon=True).start()
        self.after(60, self._poll, phase)

    def _poll(self, phase):
        for _ in range(80):
            try:
                kind, payload = self.events.get_nowait()
            except queue.Empty:
                self.after(60, self._poll, phase)
                return
            if kind == "discovery":
                found, skipped = payload
                self.scan_status.set(f"发现 {found} 个未入库文档，已跳过 {skipped} 个已入库文档")
                if self.mode.get() == "B" and found:
                    self.status.set("正在让豆包分类，停止将在当前批次完成后生效。")
                else:
                    self.feedback.set_progress(found, found)
            elif kind == "progress":
                self.feedback.set_progress(*payload)
            elif kind == "batch":
                self._show_batch(payload)
            elif kind == "log":
                self.feedback.write(payload)
            elif kind == "grouped":
                self.feedback.set_grouped(payload)
            else:
                cancelled = self.stop.is_set()
                self.stop = None
                self.feedback.finish()
                if phase == "scan" and self.mode.get() == "B" and self.on_quota:
                    self.on_quota()
                self._render()
                if kind == "error":
                    self.feedback.write(payload)
                    self.status.set(RATE_LIMIT_MESSAGE if payload.startswith(RATE_LIMIT_MESSAGE)
                                    else "操作失败，请查看错误详情。")
                    owned_message(self, messagebox.showerror, "AI 粗读失败" if phase == "scan" and
                                  self.mode.get() == "B" else "操作失败", payload)
                elif phase == "import":
                    self._finish_import(payload, cancelled)
                elif cancelled:
                    self.status.set("已停止扫描，已返回的批次仍可确认入库。")
                else:
                    self._finish_scan(payload)
                return
        self.after(60, self._poll, phase)

    def _cancel(self):
        if self.stop is None:
            self.destroy()
        else:
            self.stop.set()
            self.status.set("正在停止，等待当前文件或批次结束…")

    def _visible(self):
        return [key for key in self.items if not self.only_work.get() or key in self.work]

    def _select(self, enabled):
        if enabled:
            self.checked.update(self._visible())
        else:
            self.checked.clear()
        self._render()

    def _toggle(self, iid):
        if self.stop is None and iid in self.items:
            self.checked.symmetric_difference_update({iid})
            self.tree.set(iid, "checked", "☑" if iid in self.checked else "☐")
            self._controls()
        return "break"

    def _click(self, event):
        if self.tree.identify_region(event.x, event.y) == "cell" and self.tree.identify_column(event.x) == "#1":
            return self._toggle(self.tree.identify_row(event.y))

    def _reset_page(self):
        self.page = 0
        self._render()

    def _page(self, delta):
        self.page += delta
        self._render()

    def _controls(self, pages=None):
        if pages is None:
            pages = max(1, (len(self._visible()) + PAGE_SIZE - 1) // PAGE_SIZE)
        idle = self.stop is None
        mode = self.mode.get()
        self.workspace.set_enabled(idle)
        for index, button in enumerate(self.mode_buttons):
            button.configure(state="normal" if idle and (index != 1 or self.ai_allowed) else "disabled")
        for widget in (self.save_check, self.scan_button,
                       self.select_all, self.select_none):
            widget.configure(state="normal" if idle else "disabled")
        for widget, enabled in ((self.filter, mode == "B"), (self.add_files, mode == "C"),
                                (self.prev, self.page > 0), (self.next, self.page + 1 < pages),
                                (self.confirm, self.checked or (self.from_onboarding and
                                 self.scanned and not self.items))):
            view_control = widget in (self.filter, self.prev, self.next)
            widget.configure(state="normal" if enabled and (idle or view_control) else "disabled")
        self.page_label.set(f"{self.page + 1} / {pages} 页 · 已勾选 {len(self.checked)} 项")

    def _render(self):
        visible = self._visible()
        pages = max(1, (len(visible) + PAGE_SIZE - 1) // PAGE_SIZE)
        self.page = min(max(self.page, 0), pages - 1)
        self.tree.configure(displaycolumns=("checked", "name", "type", "ai", "path")
                            if self.mode.get() == "B" else ("checked", "name", "type", "path"))
        scroll = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        start = self.page * PAGE_SIZE
        for key in visible[start:start + PAGE_SIZE]:
            item = self.items[key]
            advice = " · ".join(part for part in (
                " / ".join(item.get("suggested_tags", [])), item.get("summary"), item.get("reason")
            ) if part)
            self.tree.insert("", "end", iid=key, values=(
                "☑" if key in self.checked else "☐", item["name"],
                TYPE_LABELS.get(item["category"], "其他"), advice, item["path"],
            ))
        self.tree.yview_moveto(scroll)
        self._controls(pages)

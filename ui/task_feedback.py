"""Shared progress display and bounded, non-modal task log."""

from collections import deque
from datetime import datetime
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from ui.app_icon import apply_window_icon
from ui.dialog_focus import refocus


class TaskFeedback(ttk.Frame):
    def __init__(self, master):
        super().__init__(master)
        self.progress = ttk.Progressbar(self, length=125)
        self.progress.pack(side="left", fill="x", expand=True)
        self.text = ttk.Label(self, padding=(8, 0))
        self.text.pack(side="left")
        self.log_button = ttk.Button(self, text="查看日志", command=self._open_log)
        self.log_button.pack(side="left")
        self.lines = deque(maxlen=300)
        self.window = None
        self.log_text = None
        self.skipped = 0
        self.progress_state = (0, 0, 0, 0, "批")
        self.text.configure(text="进度：—")

    def begin(self, message):
        self.lines.clear()
        self.skipped = 0
        self.progress_state = (0, 0, 0, 0, "批")
        if self.log_text is not None:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.configure(state="disabled")
        self.progress.stop()
        self.progress.configure(mode="indeterminate", value=0)
        self.progress.start(15)
        self.text.configure(text="正在准备…")
        self.write(message)

    def set_grouped(self, skipped):
        self.skipped = skipped
        self.set_progress(*self.progress_state)

    def set_progress(self, done, total, part=0, parts=0, unit="批"):
        self.progress_state = (done, total, part, parts, unit)
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=max(1, total), value=done)
        percent = done / total * 100 if total else 0
        text = f"进度：{done} / {total} ({percent:.1f}%)"
        if parts:
            text += f" · 第 {part}/{parts} {unit}"
        if self.skipped:
            text += f" · 合并 {self.skipped} 个副本"
        self.text.configure(text=text)

    def finish(self):
        self.progress.stop()

    def write(self, message):
        line = f"[{datetime.now():%H:%M:%S}] {message.replace(chr(10), ' · ')}\n"
        trim = len(self.lines) == self.lines.maxlen
        self.lines.append(line)
        if self.log_text is not None:
            self.log_text.configure(state="normal")
            if trim:
                self.log_text.delete("1.0", "2.0")
            self.log_text.insert("end", line)
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

    def _open_log(self):
        if refocus(self.window):
            return
        self.window = tk.Toplevel(self)
        self.window.transient(self.winfo_toplevel())
        apply_window_icon(self.window)
        self.window.title("DocFinder · 任务日志")
        self.window.geometry("700x365")
        self.log_text = ScrolledText(self.window, wrap="word", padx=8, pady=6)
        self.log_text.pack(fill="both", expand=True, padx=8, pady=8)
        self.log_text.insert("1.0", "".join(self.lines))
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        self.window.protocol("WM_DELETE_WINDOW", self._close_log)
        refocus(self.window)

    def _close_log(self):
        self.window.destroy()
        self.window = self.log_text = None

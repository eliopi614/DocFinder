"""Shared progress display and bounded, non-modal task log."""

from collections import deque
from datetime import datetime
import tkinter as tk
from tkinter import ttk

from ui import copy_text as copy
from ui.theme import COLORS as C, S
from ui.kit.widgets import DfButton
from ui.kit.dpi import set_window_size
from ui.kit.style import DfScrolledText
from ui.app_icon import apply_window_icon
from ui.dialog_focus import refocus


class TaskFeedback(ttk.Frame):
    def __init__(self, master):
        super().__init__(master)
        self.progress = ttk.Progressbar(self, style="Df.Horizontal.TProgressbar", length=S(125))
        self.progress.pack(side="left", fill="x", expand=True)
        self.text = ttk.Label(self, padding=(S(8), 0))
        self.text.pack(side="left")
        self.log_button = DfButton(self, variant="link", size="sm", text=copy.TASK_VIEW_DETAILS, command=self._open_log)
        self.log_button.pack(side="left")
        self.lines = deque(maxlen=300)
        self.window = None
        self.log_text = None
        self.skipped = 0
        self.progress_state = (0, 0, 0, 0, copy.BATCH_UNIT)
        self.text.configure(text=copy.TASK_PROGRESS_IDLE)

    def begin(self, message):
        self.lines.clear()
        self.skipped = 0
        self.progress_state = (0, 0, 0, 0, copy.BATCH_UNIT)
        if self.log_text is not None:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.configure(state="disabled")
        self.progress.stop()
        self.progress.configure(mode="indeterminate", value=0)
        self.progress.start(15)
        self.text.configure(text=copy.TASK_PREPARING)
        self.write(message)

    def set_grouped(self, skipped):
        self.skipped = skipped
        self.set_progress(*self.progress_state)

    def set_progress(self, done, total, part=0, parts=0, unit=copy.BATCH_UNIT):
        self.progress_state = (done, total, part, parts, unit)
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=max(1, total), value=done)
        percent = done / total * 100 if total else 0
        text = copy.TASK_PROGRESS.format(done=done, total=total, percent=percent)
        if parts:
            text += copy.TASK_BATCH_PROGRESS.format(part=part, parts=parts, unit=unit)
        if self.skipped:
            text += copy.TASK_MERGED_COPIES.format(skipped=self.skipped)
        self.text.configure(text=text)

    def finish(self):
        self.progress.stop()

    def write(self, message):
        self.write_many((message,))

    def write_many(self, messages):
        stamp = datetime.now().strftime("%H:%M:%S")
        lines = [f"[{stamp}] {message.replace(chr(10), ' · ')[:1200]}\n" for message in messages]
        lines = lines[-self.lines.maxlen:]
        if not lines:
            return
        trim = max(0, len(self.lines) + len(lines) - self.lines.maxlen)
        self.lines.extend(lines)
        if self.log_text is not None:
            self.log_text.configure(state="normal")
            if trim:
                self.log_text.delete("1.0", f"{trim + 1}.0")
            self.log_text.insert("end", "".join(lines))
            self.log_text.see("end")
            self.log_text.configure(state="disabled")

    def _open_log(self):
        if refocus(self.window):
            return
        self.window = tk.Toplevel(self)
        self.window.configure(bg=C["bg.page"])
        self.window.transient(self.winfo_toplevel())
        apply_window_icon(self.window)
        self.window.title(copy.TASK_LOG_WINDOW_TITLE)
        set_window_size(self.window, 700, 365)
        self.log_text = DfScrolledText(self.window, wrap="word", padx=S(8), pady=S(6))
        self.log_text.pack(fill="both", expand=True, padx=S(8), pady=S(8))
        self.log_text.insert("1.0", "".join(self.lines))
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        self.window.protocol("WM_DELETE_WINDOW", self._close_log)
        refocus(self.window)

    def _close_log(self):
        self.window.destroy()
        self.window = self.log_text = None

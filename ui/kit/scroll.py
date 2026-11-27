"""Viewport-width scrollable frame."""
import tkinter as tk
from tkinter import ttk

from ui.theme import COLORS as C, S, SPACE


def _wheel(event):
    widget = event.widget
    while widget is not None:
        if isinstance(widget, DfScrollFrame):
            steps = -int(event.delta / 120) or (-1 if event.delta > 0 else 1)
            widget.canvas.yview_scroll(steps, "units")
            return "break"
        widget = widget.master


class DfScrollFrame(tk.Frame):
    def __init__(self, parent, *, autohide=True):
        super().__init__(parent, bg=C["bg.surface"])
        self.autohide = autohide
        self.canvas = tk.Canvas(self, bg=self.cget("bg"), highlightthickness=0,
                                bd=0, yscrollincrement=S(SPACE["l"]))
        self.scrollbar = ttk.Scrollbar(self, style="Df.Vertical.TScrollbar", orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self._scroll_changed)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        if not autohide:
            self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self.content = tk.Frame(self.canvas, bg=self.cget("bg"))
        self.window = self.canvas.create_window(0, 0, window=self.content, anchor="nw")
        self.content.bind("<Configure>", self._update_region)
        self.canvas.bind("<Configure>", self._fit_width)
        top = self.winfo_toplevel()
        if not hasattr(top, "_df_wheel_bound"):
            top.bind("<MouseWheel>", _wheel, add="+")
            top._df_wheel_bound = True

    def _fit_width(self, event):
        self.canvas.itemconfigure(self.window, width=event.width)
        self._update_region()

    def _update_region(self, event=None):
        self.canvas.configure(scrollregion=(0, 0, self.canvas.winfo_width(),
                                            self.content.winfo_reqheight()))

    def _scroll_changed(self, first, last):
        self.scrollbar.set(first, last)
        if self.autohide:
            if float(first) <= 0 and float(last) >= 1:
                self.scrollbar.grid_remove()
            else:
                self.scrollbar.grid(row=0, column=1, sticky="ns")


"""Inline feedback surfaces: banners, toasts, empty states and progress bars."""
import tkinter as tk
from tkinter import ttk

from ui import copy_text as copy
from ui.theme import COLORS as C, S, SPACE, STATUS_PILLS, font_tuple, glyph

from .widgets import DfButton

__all__ = ("DfBanner", "DfToast", "DfEmptyState", "DfProgress")

_BANNER_KINDS = ("info", "success", "warning", "danger", "ai")


def _first_items(items, limit):
    return tuple(items or ())[:limit]


def _as_float(value, default=0.0):
    """Tk 8.6 hands back Tcl_Obj for some numeric options; coerce via text."""
    try:
        text = str(value).strip()
        return float(text) if text else default
    except (TypeError, ValueError):
        return default


def _as_int(value, default=0):
    return int(_as_float(value, float(default)))


class DfBanner(tk.Frame):
    """Tinted notice strip with a colour rail, wrapping text and inline actions.

    ``actions`` is a sequence of ``(text, command)`` pairs; the first two are
    rendered as small link buttons on the trailing edge.
    """

    def __init__(self, parent, text, kind="info", actions=None):
        if kind not in _BANNER_KINDS:
            raise ValueError(f"unsupported banner kind: {kind!r}")
        self.kind = kind
        self.palette = STATUS_PILLS[kind]
        super().__init__(parent, bg=self.palette["bg"], bd=0, highlightthickness=0)
        self.text = text
        self.rail = tk.Frame(self, bg=self.palette["fg"], width=S(SPACE["xs"]))
        self.rail.pack(side="left", fill="y")
        self.action_buttons = []
        self.actions = tk.Frame(self, bg=self.palette["bg"], bd=0)
        for label, command in _first_items(actions, 2):
            button = DfButton(self.actions, label, command, variant="link", size="sm",
                              background=self.palette["bg"])
            button.pack(side="left", padx=(S(SPACE["s"]), 0))
            self.action_buttons.append(button)
        if self.action_buttons:
            self.actions.pack(side="right", padx=(0, S(SPACE["s"])))
        self.label = tk.Label(self, text=text, bg=self.palette["bg"], fg=self.palette["fg"],
                              font=font_tuple("body"), anchor="w", justify="left",
                              padx=S(SPACE["m"]), pady=S(SPACE["s"]))
        self.label.pack(side="left", fill="both", expand=True)
        self.label.bind("<Configure>", self._reflow)

    def _reflow(self, event=None):
        width = event.width if event is not None else self.label.winfo_width()
        available = max(S(80), width - 2 * S(SPACE["m"]) - S(SPACE["xs"]))
        if _as_int(self.label.cget("wraplength")) != available:
            self.label.configure(wraplength=available)

    def set_text(self, text):
        self.text = text
        self.label.configure(text=text)
        self._reflow()


class DfToast:
    """Non-modal corner toast; one live toast per master window.

    ``DfToast.show(master, text, duration_ms=3000, action=None)`` displays the
    toast and returns it. ``action`` is a ``(text, command)`` pair or a plain
    callable. The toast never takes focus and always cancels its ``after``
    timers when the window goes away.
    """

    FADE_FRAMES = 6
    FADE_INTERVAL_MS = 30
    MAX_WIDTH = 300

    _running = {}

    def __init__(self, master, text, duration_ms=3000, action=None):
        self.master = master
        self.text = text
        self.duration_ms = int(duration_ms)
        self.action = action
        self._jobs = set()
        self._closed = False
        self._key = str(master.winfo_toplevel())

        self.window = tk.Toplevel(master)
        self.window.withdraw()
        self.window.overrideredirect(True)
        try:
            self.window.attributes("-alpha", 1.0)
        except tk.TclError:
            pass
        self.card = tk.Frame(self.window, bg=C["bg.surface"], bd=0,
                             highlightthickness=S(1),
                             highlightbackground=C["border.default"],
                             highlightcolor=C["border.default"])
        self.card.pack()
        row = tk.Frame(self.card, bg=C["bg.surface"], bd=0)
        row.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["s"]))
        self.label = tk.Label(row, text=text, bg=C["bg.surface"], fg=C["text.primary"],
                              font=font_tuple("body"), anchor="w", justify="left",
                              wraplength=S(self.MAX_WIDTH))
        self.label.pack(side="left")
        self.action_button = None
        pair = self._action_pair(action)
        if pair is not None:
            self.action_button = DfButton(row, pair[0], self._invoke_action,
                                          variant="link", size="sm")
            self.action_button.pack(side="left", padx=(S(SPACE["s"]), 0))
        for widget in (self.card, self.label):
            widget.bind("<Button-1>", lambda event: self.close())
        self.window.bind("<Destroy>", self._on_destroy)
        self._place()
        if self.duration_ms > 0:
            self._later(self.duration_ms, self._fade)

    # -- public API --------------------------------------------------------

    @classmethod
    def show(cls, master, text, duration_ms=3000, action=None):
        key = str(master.winfo_toplevel())
        previous = cls._running.get(key)
        if previous is not None:
            previous.close()
        toast = cls(master, text, duration_ms, action)
        cls._running[key] = toast
        return toast

    def close(self):
        if self._closed:
            return
        self._closed = True
        self._cancel_jobs()
        if DfToast._running.get(self._key) is self:
            DfToast._running.pop(self._key, None)
        try:
            self.window.destroy()
        except tk.TclError:
            pass

    # -- internals ---------------------------------------------------------

    @staticmethod
    def _action_pair(action):
        if action is None:
            return None
        if callable(action):
            return copy.STATUSBAR_VIEW, action
        label, command = action
        return str(label), command

    def _invoke_action(self):
        pair = self._action_pair(self.action)
        self.close()
        if pair is not None and callable(pair[1]):
            pair[1]()

    def _place(self):
        self.window.update_idletasks()
        width = self.window.winfo_reqwidth()
        height = self.window.winfo_reqheight()
        top = self.master.winfo_toplevel()
        margin = S(SPACE["xl"])
        if top.winfo_ismapped():
            right = top.winfo_rootx() + top.winfo_width()
            bottom = top.winfo_rooty() + top.winfo_height()
        else:
            right = self.window.winfo_screenwidth()
            bottom = self.window.winfo_screenheight()
        x = max(0, min(right - width - margin, self.window.winfo_screenwidth() - width))
        y = max(0, min(bottom - height - margin, self.window.winfo_screenheight() - height))
        self.window.geometry(f"+{x}+{y}")
        self.window.deiconify()
        self.window.lift()

    def _fade(self, frame=0):
        if self._closed:
            return
        if frame >= self.FADE_FRAMES:
            self.close()
            return
        try:
            self.window.attributes("-alpha", max(0.0, 1.0 - (frame + 1) / self.FADE_FRAMES))
        except tk.TclError:
            self.close()
            return
        self._later(self.FADE_INTERVAL_MS, lambda: self._fade(frame + 1))

    def _later(self, delay, callback):
        holder = {}

        def run():
            self._jobs.discard(holder.get("id"))
            if not self._closed:
                callback()

        holder["id"] = self.window.after(delay, run)
        self._jobs.add(holder["id"])
        return holder["id"]

    def _cancel_jobs(self):
        for job in tuple(self._jobs):
            try:
                self.window.after_cancel(job)
            except tk.TclError:
                pass
        self._jobs.clear()

    def _on_destroy(self, event):
        if event.widget is not self.window:
            return
        self._closed = True
        self._cancel_jobs()
        if DfToast._running.get(self._key) is self:
            DfToast._running.pop(self._key, None)


class DfEmptyState(tk.Frame):
    """Centred placeholder for an empty list, filter or unconfigured area."""

    MAX_WIDTH = 380

    def __init__(self, parent, icon_name, title, description, actions=None):
        super().__init__(parent, bg=parent.cget("bg"), bd=0, highlightthickness=0)
        background = self.cget("bg")
        self.column = tk.Frame(self, bg=background, bd=0)
        self.column.pack(expand=True)
        self.icon_label = tk.Label(self.column, text=glyph(icon_name), bg=background,
                                   fg=C["text.tertiary"], font=font_tuple("iconXl"),
                                   bd=0, padx=0, pady=0)
        self.icon_label.pack()
        self.title_label = tk.Label(self.column, text=title, bg=background,
                                    fg=C["text.primary"], font=font_tuple("display"),
                                    bd=0, padx=0, pady=0)
        self.title_label.pack(pady=(S(SPACE["m"]), 0))
        self.description_label = tk.Label(self.column, text=description, bg=background,
                                          fg=C["text.secondary"], font=font_tuple("body"),
                                          justify="center", wraplength=S(self.MAX_WIDTH),
                                          bd=0, padx=0, pady=0)
        self.description_label.pack(pady=(S(SPACE["xs"]), 0))
        self.bind("<Configure>", self._reflow)
        self.action_buttons = []
        if actions:
            row = tk.Frame(self.column, bg=background, bd=0)
            row.pack(pady=(S(SPACE["l"]), 0))
            for index, (label, command) in enumerate(_first_items(actions, 2)):
                button = DfButton(row, label, command,
                                  variant="primary" if index == 0 else "secondary")
                button.pack(side="left", padx=(0 if index == 0 else S(SPACE["s"]), 0))
                self.action_buttons.append(button)

    def _reflow(self, event=None):
        width = event.width if event is not None else self.winfo_width()
        available = min(S(self.MAX_WIDTH), max(S(120), width - 2 * S(SPACE["l"])))
        if _as_int(self.description_label.cget("wraplength")) != available:
            self.description_label.configure(wraplength=available)


class DfProgress(tk.Frame):
    """Determinate/indeterminate progress bar on the shared ttk style."""

    def __init__(self, parent, maximum=100):
        super().__init__(parent, bg=parent.cget("bg"), bd=0, highlightthickness=0)
        self.maximum = _as_float(maximum, 100.0)
        if self.maximum <= 0:
            self.maximum = 100.0
        self.value = 0.0
        self._indeterminate = False
        self.bar = ttk.Progressbar(self, style="Df.Horizontal.TProgressbar",
                                   orient="horizontal", mode="determinate",
                                   maximum=self.maximum, value=0)
        self.bar.pack(fill="x", expand=True)

    def set_value(self, done, total=None):
        if self._indeterminate:
            self.stop()
        if total is not None:
            total = _as_float(total)
            if total > 0:
                self.maximum = total
                self.bar.configure(maximum=total)
        self.value = max(0.0, min(_as_float(done), self.maximum))
        self.bar.configure(value=self.value)
        return self.value

    def start_indeterminate(self):
        self._indeterminate = True
        self.bar.configure(mode="indeterminate")
        self.bar.start(50)

    def stop(self):
        self.bar.stop()
        if self._indeterminate:
            self._indeterminate = False
            self.bar.configure(mode="determinate", value=self.value)

    @property
    def indeterminate(self):
        return self._indeterminate

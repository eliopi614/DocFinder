"""Safe delete confirmation dialog (V3.0 handbook section 4.6).

Rules:
- Two radio cards (library-only selected by default; recycle-bin card has danger border).
- Single primary/danger confirm button whose variant and text follow the selected mode.
- Selecting recycle bin disables confirm button for 1 second with countdown.
- Optional checkbox to include folded same-content duplicates (unchecked by default).
- Never offers permanent deletion.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import tkinter as tk
from tkinter import ttk
from typing import Callable, Iterable, Sequence

from ui import copy_text as copy
from ui.kit.dialogs import DfDialog
from ui.kit.scroll import DfScrollFrame
from ui.kit.widgets import DfButton
from ui.theme import COLORS as C, S, SIZES, SPACE, font_tuple

MAX_DISPLAY_PATHS = 200
RECYCLE_DELAY_MS = 1000


@dataclass(frozen=True)
class DeleteDecision:
    recycle: bool
    paths: tuple[str, ...]
    include_duplicates: bool


class _RadioCard(tk.Frame):
    """Selectable option card with radio indicator and wrapped description."""

    def __init__(self, parent, title: str, description: str, *,
                 danger: bool = False, wrap_width: int = 400, on_select: Callable[[], None]):
        self._danger = danger
        self._selected = False
        self._on_select = on_select
        border = C["danger.border"] if danger else C["border.default"]
        super().__init__(
            parent,
            bg=C["bg.surface"],
            bd=0,
            highlightthickness=S(1),
            highlightbackground=border,
            highlightcolor=border,
            cursor="hand2",
        )
        inner = tk.Frame(self, bg=C["bg.surface"], bd=0)
        inner.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["m"]))

        top = tk.Frame(inner, bg=C["bg.surface"], bd=0)
        top.pack(fill="x")
        self.dot = tk.Label(
            top, text="○", bg=C["bg.surface"], fg=C["text.secondary"],
            font=font_tuple("bodyStrong"), bd=0, padx=0, pady=0, cursor="hand2",
        )
        self.dot.pack(side="left", padx=(0, S(SPACE["s"])))
        self.title_label = tk.Label(
            top, text=title, bg=C["bg.surface"],
            fg=C["danger.solid"] if danger else C["text.primary"],
            font=font_tuple("bodyStrong"), anchor="w", justify="left",
            bd=0, padx=0, pady=0, cursor="hand2",
        )
        self.title_label.pack(side="left", fill="x", expand=True)

        self.desc_label = tk.Label(
            inner, text=description, bg=C["bg.surface"], fg=C["text.secondary"],
            font=font_tuple("caption"), anchor="w", justify="left",
            wraplength=wrap_width, bd=0, padx=0, pady=0, cursor="hand2",
        )
        self.desc_label.pack(fill="x", padx=(S(SPACE["l"]), 0), pady=(S(SPACE["xs"]), 0))

        self._surface_widgets = (self, inner, top, self.dot, self.title_label, self.desc_label)
        for widget in self._surface_widgets:
            widget.bind("<Button-1>", self._clicked)

    def _clicked(self, _event=None):
        self._on_select()

    def set_selected(self, selected: bool) -> None:
        self._selected = bool(selected)
        if self._danger:
            bg = C["danger.soft"] if self._selected else C["bg.surface"]
            border = C["danger.solid"] if self._selected else C["danger.border"]
            dot_fg = C["danger.solid"] if self._selected else C["text.tertiary"]
        else:
            bg = C["primary.soft"] if self._selected else C["bg.surface"]
            border = C["primary"] if self._selected else C["border.default"]
            dot_fg = C["primary"] if self._selected else C["text.tertiary"]
        self.configure(highlightbackground=border, highlightcolor=border)
        for widget in self._surface_widgets:
            widget.configure(bg=bg)
        self.dot.configure(text="●" if self._selected else "○", fg=dot_fg)


class DeleteConfirmDialog(DfDialog):
    """Modal safe-delete confirmation dialog."""

    LIST_HEIGHT = 128

    def __init__(
        self,
        master,
        paths: Sequence[str],
        *,
        duplicate_paths: Iterable[str] = (),
        on_confirm: Callable[[DeleteDecision], None] | None = None,
        delay_ms: int = RECYCLE_DELAY_MS,
        app_dir: str | None = None,
    ):
        self.base_paths = tuple(dict.fromkeys(str(p) for p in paths if p))
        base_set = set(self.base_paths)
        self.duplicate_paths = tuple(
            dict.fromkeys(str(p) for p in duplicate_paths if p and str(p) not in base_set)
        )
        self._on_confirm = on_confirm
        self._delay_ms = max(0, int(delay_ms))
        self.decision: DeleteDecision | None = None
        self.mode_var = tk.StringVar(master=master, value="library")
        self.include_copies_var = tk.BooleanVar(master=master, value=False)
        self._list_open = True
        self._countdown_job = None
        self._countdown_left = 0

        title = copy.DELETE_DIALOG_TITLE_FMT.format(count=len(self.base_paths))
        super().__init__(master, title, width=SIZES["confirm.width"], modal=True, app_dir=app_dir)

    def current_paths(self) -> tuple[str, ...]:
        if self.include_copies_var.get() and self.duplicate_paths:
            return (*self.base_paths, *self.duplicate_paths)
        return self.base_paths

    def build(self):
        wrap = S(SIZES["confirm.width"]) - 2 * S(SPACE["xl"])
        card_wrap = max(S(240), wrap - S(SPACE["xl"]) - S(SPACE["l"]))

        self.heading = tk.Label(
            self.body, text=copy.DELETE_DIALOG_TITLE_FMT.format(count=len(self.base_paths)),
            bg=C["bg.page"], fg=C["text.primary"], font=font_tuple("title"),
            anchor="w", justify="left", bd=0, padx=0, pady=0,
        )
        self.heading.pack(fill="x")

        tk.Label(
            self.body, text=copy.DELETE_DIALOG_PROMPT,
            bg=C["bg.page"], fg=C["text.secondary"], font=font_tuple("body"),
            anchor="w", justify="left", bd=0, padx=0, pady=0,
        ).pack(fill="x", pady=(S(SPACE["s"]), S(SPACE["s"])))

        self.library_card = _RadioCard(
            self.body,
            copy.DELETE_OPTION_LIBRARY_TITLE,
            copy.DELETE_OPTION_LIBRARY_DESC,
            danger=False,
            wrap_width=card_wrap,
            on_select=lambda: self.select_mode("library"),
        )
        self.library_card.pack(fill="x")

        self.recycle_card = _RadioCard(
            self.body,
            copy.DELETE_OPTION_RECYCLE_TITLE,
            copy.DELETE_OPTION_RECYCLE_DESC,
            danger=True,
            wrap_width=card_wrap,
            on_select=lambda: self.select_mode("recycle"),
        )
        self.recycle_card.pack(fill="x", pady=(S(SPACE["m"]), 0))

        self.list_toggle = DfButton(
            self.body,
            text="",
            command=self._toggle_list,
            variant="link",
            size="sm",
        )
        self.list_toggle.pack(anchor="w", pady=(S(SPACE["m"]), S(SPACE["xs"])))

        self.list_frame = DfScrollFrame(self.body)
        self.list_frame.configure(height=S(self.LIST_HEIGHT))
        self.list_frame.pack_propagate(False)
        self.list_frame.pack(fill="x")

        self.copies_check = None
        if self.duplicate_paths:
            self.copies_check = ttk.Checkbutton(
                self.body,
                text=copy.DELETE_INCLUDE_COPIES_FMT.format(count=len(self.duplicate_paths)),
                variable=self.include_copies_var,
                style="Df.Page.TCheckbutton",
                command=self._refresh_paths_and_labels,
            )
            self.copies_check.pack(anchor="w", pady=(S(SPACE["s"]), 0))

        self.cancel_button = DfButton(self.footer, copy.CANCEL, self.cancel, variant="secondary")
        self.cancel_button.pack(side="left")

        self.confirm_button = DfButton(self.footer, "", self.confirm, variant="secondary")
        self.confirm_button.pack(side="right")

        self.countdown_label = tk.Label(
            self.footer, text="", bg=C["bg.page"], fg=C["text.tertiary"],
            font=font_tuple("caption"), bd=0, padx=0, pady=0,
        )
        self.countdown_label.pack(side="right", padx=(0, S(SPACE["s"])))

        self._refresh_paths_and_labels()
        self.select_mode("library", start_delay=False)

    def initial_focus(self):
        self.cancel_button.focus_set()

    def _toggle_list(self):
        self._list_open = not self._list_open
        if self._list_open:
            pack_opts = {"fill": "x"}
            if self.copies_check is not None:
                pack_opts["before"] = self.copies_check
            self.list_frame.pack(**pack_opts)
        else:
            self.list_frame.pack_forget()
        self._update_toggle_text()
        self.refit()

    def _update_toggle_text(self):
        arrow = "▾ " if self._list_open else "▸ "
        count = len(self.current_paths())
        self.list_toggle.set_text(arrow + copy.DELETE_FILES_TOGGLE_FMT.format(count=count))

    def _refresh_paths_and_labels(self):
        paths = self.current_paths()
        count = len(paths)
        title = copy.DELETE_DIALOG_TITLE_FMT.format(count=count)
        self.title(title)
        self.heading.configure(text=title)
        self._update_toggle_text()

        for child in self.list_frame.content.winfo_children():
            child.destroy()
        wrap = S(SIZES["confirm.width"]) - 2 * S(SPACE["xl"]) - S(SPACE["l"])
        shown = paths[:MAX_DISPLAY_PATHS]
        for path in shown:
            tk.Label(
                self.list_frame.content, text=path, bg=C["bg.surface"],
                fg=C["text.secondary"], font=font_tuple("caption"),
                anchor="w", justify="left", wraplength=wrap, bd=0, padx=0, pady=0,
            ).pack(fill="x", padx=S(SPACE["s"]), pady=S(SPACE["xs"]) // 2 or 1)
        remaining = count - len(shown)
        if remaining > 0:
            tk.Label(
                self.list_frame.content, text=copy.DELETE_MORE_FILES_FMT.format(count=remaining),
                bg=C["bg.surface"], fg=C["text.tertiary"], font=font_tuple("captionStrong"),
                anchor="w", justify="left", bd=0, padx=0, pady=0,
            ).pack(fill="x", padx=S(SPACE["s"]), pady=S(SPACE["xs"]))
        self._sync_confirm_button()

    def select_mode(self, mode: str, *, start_delay: bool = True) -> None:
        if mode not in ("library", "recycle"):
            return
        self.mode_var.set(mode)
        is_recycle = mode == "recycle"
        self.library_card.set_selected(not is_recycle)
        self.recycle_card.set_selected(is_recycle)
        self._cancel_countdown()
        self._sync_confirm_button()
        if is_recycle and start_delay and self._delay_ms > 0:
            self.confirm_button.set_enabled(False)
            self._tick_countdown(self._delay_ms)
        else:
            self.countdown_label.configure(text="")
            self.confirm_button.set_enabled(True)

    def _sync_confirm_button(self):
        is_recycle = self.mode_var.get() == "recycle"
        count = len(self.current_paths())
        self.confirm_button.variant = "danger" if is_recycle else "secondary"
        text = (
            copy.DELETE_CONFIRM_RECYCLE_FMT.format(count=count)
            if is_recycle
            else copy.DELETE_CONFIRM_LIBRARY_FMT.format(count=count)
        )
        self.confirm_button.set_text(text)
        self.confirm_button.redraw()

    def _cancel_countdown(self):
        if self._countdown_job is not None:
            try:
                self.after_cancel(self._countdown_job)
            except tk.TclError:
                pass
            self._countdown_job = None
        self._countdown_left = 0

    def _tick_countdown(self, remaining: int):
        if self._closing or self.mode_var.get() != "recycle":
            self._countdown_job = None
            return
        if remaining <= 0:
            self._countdown_left = 0
            self._countdown_job = None
            self.countdown_label.configure(text="")
            self.confirm_button.set_enabled(True)
            return
        self._countdown_left = remaining
        seconds = int(math.ceil(remaining / 1000))
        self.countdown_label.configure(text=copy.CONFIRM_COUNTDOWN.format(seconds=seconds))
        step = min(250, remaining)
        self._countdown_job = self._after(step, lambda: self._tick_countdown(remaining - step))

    def confirm(self):
        if not self.confirm_button.enabled:
            return
        self.decision = DeleteDecision(
            recycle=self.mode_var.get() == "recycle",
            paths=self.current_paths(),
            include_duplicates=bool(self.include_copies_var.get() and self.duplicate_paths),
        )
        cb = self._on_confirm
        decision = self.decision
        self.close()
        if cb is not None:
            cb(decision)

    def cancel(self):
        self.decision = None
        self.close()

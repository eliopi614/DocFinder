"""Small canvas controls and frame-based containers."""
import tkinter as tk
from pathlib import Path
from fractions import Fraction
from tkinter import font, ttk

from ui import copy_text
from ui.theme import COLORS as C, RADIUS, S, SIZES, SPACE, STATUS_PILLS, font_tuple, glyph

SURFACE = C["bg.surface"]
ICONS = Path(__file__).resolve().parents[2] / "assets" / "icons"


def icon_image(widget, name):
    root = widget.winfo_toplevel()._root()
    if not hasattr(root, "_df_images"):
        root._df_images = {}
    if name not in root._df_images:
        source = tk.PhotoImage(master=root, file=ICONS / f"{name}.png")
        ratio = Fraction(S(source.width()), source.width()).limit_denominator(8)
        root._df_images[name] = (
            source if ratio == 1 else source.zoom(ratio.numerator).subsample(ratio.denominator)
        )
    return root._df_images[name]


def rounded(canvas, x, y, right, bottom, radius, fill, outline=None, line=None):
    radius = min(radius, (right - x) / 2, (bottom - y) / 2)
    if radius <= 0:
        return
    r = radius
    k = r * 0.55228475  # Cubic approximation of a quarter circle.
    points = (
        x + r, y,
        x + r, y, right - r, y, right - r, y,
        right - r + k, y, right, y + r - k, right, y + r,
        right, y + r, right, bottom - r, right, bottom - r,
        right, bottom - r + k, right - r + k, bottom, right - r, bottom,
        right - r, bottom, x + r, bottom, x + r, bottom,
        x + r - k, bottom, x, bottom - r + k, x, bottom - r,
        x, bottom - r, x, y + r, x, y + r,
        x, y + r - k, x + r - k, y, x + r, y,
    )
    canvas.create_polygon(points, smooth="raw", fill=fill, outline=outline or "",
                          width=line or S(1))


class _Control(tk.Canvas):
    def __init__(self, parent, width, height, command=None, background=None):
        if background is None:
            if isinstance(parent, ttk.Widget):
                style = parent.cget("style") or parent.winfo_class()
                background = ttk.Style(parent).lookup(style, "background") or SURFACE
            else:
                background = parent.cget("bg")
        super().__init__(parent, width=width, height=height, bd=0,
                         highlightthickness=0, background=background,
                         takefocus=bool(command), cursor="hand2" if command else "")
        self.command = command
        self.hover = self.pressed = False
        self.enabled = True
        self._events_bound = False
        self.bind("<Configure>", self.redraw)
        if command:
            self.bind_command()

    def bind_command(self):
        """Wire pointer/keyboard activation; safe to call again when command changes."""
        if self._events_bound:
            active = bool(self.command and self.enabled)
            self.configure(takefocus=active, cursor="hand2" if active else "")
            return
        self._events_bound = True
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<FocusIn>", self.redraw)
        self.bind("<FocusOut>", self.redraw)
        self.bind("<space>", lambda e: self.invoke())
        self.bind("<Return>", lambda e: self.invoke())

    def _hover(self, value):
        self.hover = value
        self.redraw()

    def _press(self, event):
        if self.enabled:
            self.focus_set()
            self.pressed = True
            self.redraw()

    def _release(self, event):
        pressed = self.pressed
        self.pressed = False
        self.redraw()
        if pressed and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.invoke()

    def invoke(self):
        if self.enabled and self.command:
            return self.command()

    def set_enabled(self, enabled):
        self.enabled = bool(enabled)
        self.configure(takefocus=bool(self.command and enabled),
                       cursor="hand2" if self.command and enabled else "")
        self.redraw()

    def redraw(self, event=None):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width > 1 and height > 1:
            self.draw(width, height)

    def shape(self, w, h, radius, bg, edge=None):
        inset = S(1)
        if self.command and self.focus_get() == self and self.enabled:
            edge = C["border.focus"]
        rounded(self, inset, inset, w - inset, h - inset, radius, bg, edge)


class DfButton(_Control):
    def __init__(self, parent, text="", command=None, *, variant="secondary", size="md",
                 icon=None, dropdown=False, full_width=False, background=None,
                 dropdown_command=None, min_width=None, padding=None):
        self.variant = variant
        self.text = text
        self.size = size
        self.icon = icon or ("star" if variant == "ai" else None)
        self.dropdown = dropdown
        self.dropdown_command = dropdown_command
        self.full_width = full_width
        self.min_width = min_width
        self.padding = padding
        self._font_root = parent
        self._measure(parent)
        super().__init__(parent, self.preferred_width(), S(self._height()),
                         command or dropdown_command, background)

    # -- geometry -----------------------------------------------------------
    def _height(self):
        return SIZES["button.height.small" if self.size == "sm" else "button.height"]

    def _padding(self):
        if self.padding is not None:
            return self.padding
        if self.variant == "link":
            return SPACE["xs"]
        return SPACE["s"] if self.size == "sm" else SPACE["m"]

    def _measure(self, root=None):
        self.parts = []
        if self.icon:
            self.parts.append((glyph(self.icon), "icon"))
        if self.text:
            self.parts.append((self.text, "body" if self.size == "md" else "caption"))
        if self.dropdown:
            self.parts.append(("▾", "caption"))
        root = root or self._font_root
        self.widths = [font.Font(root=root, font=font_tuple(spec)).measure(part)
                       for part, spec in self.parts]
        self.gap = S(SPACE["xs"])
        self.content_width = sum(self.widths) + self.gap * max(0, len(self.parts) - 1)

    def preferred_width(self):
        minimum = S(self.min_width) if self.min_width else 0
        return max(minimum, S(self._height()), self.content_width + 2 * S(self._padding()))

    # -- Tk button interface compatibility -----------------------------------
    def cget(self, key):
        if key == "text":
            return self.text
        if key == "state":
            return "normal" if self.enabled else "disabled"
        if key == "command":
            return self.command
        return super().cget(key)

    __getitem__ = cget

    def configure(self, cnf=None, **kwargs):
        options = dict(cnf or {})
        options.update(kwargs)
        has_command = "command" in options
        state = options.pop("state", None)
        text = options.pop("text", None)
        command = options.pop("command", None)
        if state is not None:
            self.set_enabled(str(state).lower() != "disabled")
        if text is not None:
            self.set_text(text)
        if has_command:
            self.command = command
            self.bind_command()
        if options:
            super().configure(**options)

    config = configure

    def __setitem__(self, key, value):
        self.configure(**{key: value})

    def set_text(self, text):
        if text == self.text:
            return
        self.text = text
        self._measure()
        super().configure(width=self.preferred_width())
        self.redraw()

    def invoke(self):
        return super().invoke()

    def pack(self, **kwargs):
        if self.full_width:
            kwargs.setdefault("fill", "x")
        return super().pack(**kwargs)

    def grid(self, **kwargs):
        if self.full_width:
            kwargs.setdefault("sticky", "ew")
        return super().grid(**kwargs)

    def _release(self, event):
        if (self.dropdown_command and self.pressed
                and self.winfo_width() - S(SPACE["xl"]) <= event.x < self.winfo_width()
                and 0 <= event.y < self.winfo_height()):
            self.pressed = False
            self.redraw()
            self.dropdown_command()
            return
        super()._release(event)

    def draw(self, w, h):
        variant = self.variant
        bg = self.cget("bg")
        fg, edge = C["text.primary"], None
        if variant == "primary":
            key = "primary.pressed" if self.pressed else "primary.hover" if self.hover else "primary"
            bg, fg = C[key], C["text.onPrimary"]
        elif variant == "danger":
            bg = C["danger.hover" if self.hover or self.pressed else "danger.solid"]
            fg = C["text.onPrimary"]
        elif variant == "ai":
            palette = STATUS_PILLS["ai"]
            bg, fg = palette["bg"], palette["fg"]
            if self.hover:
                edge = fg
        elif variant == "ghost":
            # 极简文字按钮：无硬边框，悬停才出现浅灰底。
            if self.hover or self.pressed:
                bg = C["bg.hover"]
        else:
            if variant == "secondary":
                bg, edge = SURFACE, C["border.strong"]
            if self.hover or self.pressed:
                bg = C["bg.focusRow" if self.pressed else "bg.hover"]
            if variant == "link":
                fg = C["text.link"]
        if not self.enabled:
            bg = C["primary.disabled" if variant == "primary" else "bg.subtle"]
            fg = C["text.disabled"]
            edge = None
        self.shape(w, h, S(RADIUS["button"]), bg, edge)
        x = (w - self.content_width) / 2
        for (part, spec), width in zip(self.parts, self.widths):
            self.create_text(x + width / 2, h / 2, text=part, font=font_tuple(spec), fill=fg)
            x += width + self.gap


class DfChip(_Control):
    def __init__(self, parent, text, command=None, *, selected=False, token=None,
                 removable=False, locked=False, height=None):
        self.selected, self.token = selected, token
        self.parts = [(text, "captionStrong" if token else "caption")]
        if removable:
            self.parts.append(("×", "caption"))
        if locked:
            self.parts.append((glyph("lock"), "icon"))
        self.widths = [font.Font(root=parent, font=font_tuple(spec)).measure(part)
                       for part, spec in self.parts]
        self.gap = S(SPACE["xs"])
        self.content_width = sum(self.widths) + (len(self.parts) - 1) * self.gap
        super().__init__(parent, self.content_width + 2 * S(SPACE["s"]),
                         S(height or SIZES["chip.height"]), command)

    def set_selected(self, selected):
        self.selected = selected
        self.redraw()

    def draw(self, w, h):
        if self.token:
            palette = STATUS_PILLS[self.token]
            bg, fg, edge = palette["bg"], palette["fg"], None
        elif self.selected:
            bg, fg, edge = C["primary.soft"], C["primary"], None
        else:
            bg = C["bg.hover"] if self.hover else SURFACE
            fg, edge = C["text.secondary"], C["border.default"]
        self.shape(w, h, h / 2, bg, edge)
        x = (w - self.content_width) / 2
        for (part, spec), width in zip(self.parts, self.widths):
            self.create_text(x + width / 2, h / 2, text=part, fill=fg, font=font_tuple(spec))
            x += width + self.gap


class DfStatusPill(DfChip):
    def __init__(self, parent, text, token):
        super().__init__(parent, text, token=token, height=SIZES["pill.height"])


class DfBadge(tk.Label):
    def __init__(self, parent, kind):
        super().__init__(parent, image=icon_image(parent, f"badge_{kind}"),
                         background=parent.cget("bg"), bd=0, padx=0, pady=0)


class DfToggle(_Control):
    def __init__(self, parent, value=False, command=None):
        self.value, self.on_change = value, command
        super().__init__(parent, S(SIZES["toggle.width"]), S(SIZES["toggle.height"]),
                         self.toggle)

    def toggle(self):
        self.value = not self.value
        self.redraw()
        if self.on_change:
            self.on_change(self.value)

    def draw(self, w, h):
        try:
            image = icon_image(self, "toggle_on" if self.value else "toggle_off")
        except Exception:
            image = None
        if image is not None:
            self.create_image(w / 2, h / 2, image=image)
            if self.command and self.focus_get() == self and self.enabled:
                self.shape(w, h, h / 2, "", C["border.focus"])
            return
        self.shape(w, h, h / 2, C["primary" if self.value else "toggle.off"])
        gap = S(SPACE["xs"])
        diameter = h - 2 * gap
        x = w - gap - diameter if self.value else gap
        self.create_oval(x, gap, x + diameter, gap + diameter, fill=SURFACE, width=0)


class DfSegmented(_Control):
    def __init__(self, parent, command=None):
        self.labels = (copy_text.SEARCH_MODE_LOCAL, copy_text.SEARCH_MODE_AI)
        self.value, self.on_change = 0, command
        self.segment_widths = [font.Font(root=parent, font=font_tuple("bodyStrong")).measure(label)
                               + 2 * S(SPACE["m"]) for label in self.labels]
        super().__init__(parent, sum(self.segment_widths), S(SIZES["search.height"]),
                         lambda: self.select(1 - self.value))
        self.bind("<Left>", lambda e: self.select(0))
        self.bind("<Right>", lambda e: self.select(1))

    def select(self, value):
        if value != self.value:
            self.value = value
            self.redraw()
            if self.on_change:
                self.on_change(value)

    def _release(self, event):
        if self.pressed:
            self.pressed = False
            if 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
                self.select(int(event.x >= self._split(self.winfo_width())))
            self.redraw()

    def _split(self, width):
        return width * self.segment_widths[0] / sum(self.segment_widths)

    def draw(self, w, h):
        radius = S(RADIUS["input"])
        self.shape(w, h, radius, SURFACE, C["border.default"])
        gap = S(SPACE["xs"])
        split = self._split(w)
        left, right = (gap, split) if self.value == 0 else (split, w - gap)
        rounded(self, left, gap, right, h - gap, radius, C["primary.soft"])
        for i, (text, x) in enumerate(zip(self.labels, (split / 2, (split + w) / 2))):
            active = i == self.value
            self.create_text(x, h / 2, text=text, fill=C["primary" if active else "text.secondary"],
                             font=font_tuple("bodyStrong" if active else "body"))


class DfSearchBox(tk.Canvas):
    def __init__(self, parent, placeholder, *, on_change=None, on_submit=None):
        super().__init__(parent, width=S(SIZES["col.nameMin"]), height=S(SIZES["search.height"]),
                         bg=parent.cget("bg"), bd=0, highlightthickness=0)
        self.placeholder = placeholder
        self.value = tk.StringVar(master=self)
        self.on_change = on_change
        self.entry = tk.Entry(self, textvariable=self.value, bd=0, highlightthickness=0,
                              bg=SURFACE, fg=C["text.primary"], font=font_tuple("body"),
                              selectbackground=C["primary.soft"], selectforeground=C["primary"])
        self.hint = tk.Label(self, bg=SURFACE, fg=C["text.tertiary"], font=font_tuple("body"),
                             bd=0, padx=0, pady=0, anchor="w")
        self.hint.bind("<Button-1>", lambda event: self.entry.focus_set())
        self.entry.bind("<FocusIn>", self.redraw)
        self.entry.bind("<FocusOut>", self.redraw)
        if on_submit:
            self.entry.bind("<Return>", lambda e: on_submit())
        self.value.trace_add("write", self._changed)
        self.bind("<Configure>", self.redraw)
        self.bind("<Button-1>", self._click)

    def _changed(self, *_):
        self.redraw()
        if self.on_change:
            self.on_change()

    def _click(self, event):
        if event.x >= self.winfo_width() - S(SPACE["xxl"]):
            self.value.set("")
        self.entry.focus_set()

    def set_placeholder(self, text):
        self.placeholder = text
        self.redraw()

    def redraw(self, event=None):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 1 or height <= 1:
            return
        focused = self.focus_get() == self.entry
        inset = S(1)
        rounded(self, inset, inset, width - inset, height - inset, S(RADIUS["input"]),
                SURFACE, C["border.focus" if focused else "border.default"],
                S(2) if focused else inset)
        margin = S(SPACE["xxl"])
        self.create_text(margin / 2, height / 2, text=glyph("search"),
                         fill=C["text.secondary"], font=font_tuple("icon"))
        self.create_text(width - margin / 2, height / 2, text="×",
                         fill=C["text.secondary" if self.value.get() else "text.tertiary"],
                         font=font_tuple("body"))
        self.entry.place(x=margin, rely=.5, anchor="w", width=max(1, width - 2 * margin))
        if not self.value.get() and not focused:
            self.hint.configure(text=self.placeholder)
            self.hint.place(x=margin, rely=.5, anchor="w", width=max(1, width - 2 * margin))
            self.hint.lift()
        else:
            self.hint.place_forget()


class DfCard(tk.Frame):
    def __init__(self, parent, **kwargs):
        super().__init__(parent, bg=SURFACE, bd=0, highlightthickness=S(1),
                         highlightbackground=C["border.default"],
                         highlightcolor=C["border.default"], **kwargs)


class DfHelpTip(DfChip):
    """Help `?` chip supporting both hover preview and click-to-pin card."""

    def __init__(self, parent, key):
        self.tip = None
        self._pinned = False
        self._hover_job = None
        self._hide_job = None
        self._outside_bind = None
        self.message = copy_text.HELP_TIPS[key]
        super().__init__(parent, "?", self.toggle_tip)
        self.configure(width=S(SIZES["chip.height"]))
        self.bind("<Enter>", self._on_tip_enter, add="+")
        self.bind("<Leave>", self._on_tip_leave, add="+")
        self.bind("<Destroy>", self._on_self_destroy, add="+")

    def _cancel_timers(self):
        for attr in ("_hover_job", "_hide_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attr, None)

    def _on_self_destroy(self, event=None):
        if event is None or event.widget == self:
            self._cancel_timers()
            self.hide_tip()

    def _on_tip_enter(self, _event=None):
        if self._hide_job is not None:
            try:
                self.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None
        if self.tip is None and self._hover_job is None:
            self._hover_job = self.after(220, self._show_hover_tip)

    def _on_tip_leave(self, _event=None):
        if self._hover_job is not None:
            try:
                self.after_cancel(self._hover_job)
            except tk.TclError:
                pass
            self._hover_job = None
        if self.tip is not None and not self._pinned:
            self._schedule_hide()

    def _schedule_hide(self):
        if self._hide_job is not None:
            try:
                self.after_cancel(self._hide_job)
            except tk.TclError:
                pass
        self._hide_job = self.after(160, self._hide_if_unpinned)

    def _hide_if_unpinned(self):
        self._hide_job = None
        if not self._pinned:
            self.hide_tip()

    def _show_hover_tip(self):
        self._hover_job = None
        if self.tip is None:
            self._open_tip(pinned=False)

    def toggle_tip(self):
        self._cancel_timers()
        if self.tip is not None and self._pinned:
            self.hide_tip()
            return
        if self.tip is not None:
            self._pinned = True
            self._bind_outside_click()
            return
        self._open_tip(pinned=True)

    def _open_tip(self, *, pinned: bool):
        self.hide_tip()
        self._pinned = pinned
        tip = self.tip = tk.Toplevel(self)
        tip.withdraw()
        tip.overrideredirect(True)
        try:
            tip.transient(self.winfo_toplevel())
            tip.attributes("-topmost", True)
        except tk.TclError:
            pass
        card = DfCard(tip)
        card.pack()
        lbl = tk.Label(
            card, text=self.message, bg=SURFACE, fg=C["text.secondary"],
            font=font_tuple("body"), justify="left", wraplength=S(SIZES["col.nameMin"]),
            padx=S(SPACE["m"]), pady=S(SPACE["s"]),
        )
        lbl.pack()
        tip.update_idletasks()
        tw = max(tip.winfo_reqwidth(), S(160))
        th = max(tip.winfo_reqheight(), S(36))
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + S(4)
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        if x + tw > sw - S(8):
            x = max(S(8), sw - tw - S(8))
        if y + th > sh - S(8):
            y = max(S(8), self.winfo_rooty() - th - S(4))
        tip.geometry(f"+{x}+{y}")
        tip.deiconify()
        tip.lift()
        for w in (tip, card, lbl):
            w.bind("<Enter>", lambda _e: self._on_card_enter(), add="+")
            w.bind("<Leave>", lambda _e: self._on_card_leave(), add="+")
            w.bind("<Escape>", lambda _e: self.hide_tip(), add="+")
        tip.bind("<Destroy>", self._on_tip_destroyed, add="+")
        if pinned:
            self._bind_outside_click()

    def _on_card_enter(self):
        if self._hide_job is not None:
            try:
                self.after_cancel(self._hide_job)
            except tk.TclError:
                pass
            self._hide_job = None

    def _on_card_leave(self):
        if not self._pinned:
            self._schedule_hide()

    def _bind_outside_click(self):
        if self._outside_bind is not None:
            return
        top = self.winfo_toplevel()
        self._outside_bind = top.bind("<Button-1>", self._on_outside_click, add="+")

    def _unbind_outside_click(self):
        if self._outside_bind is None:
            return
        try:
            top = self.winfo_toplevel()
            top.unbind("<Button-1>", self._outside_bind)
        except tk.TclError:
            pass
        self._outside_bind = None

    def _on_outside_click(self, event):
        if self.tip is None:
            self._unbind_outside_click()
            return
        rx, ry = event.x_root, event.y_root
        for widget in (self, self.tip):
            try:
                wx, wy = widget.winfo_rootx(), widget.winfo_rooty()
                ww, wh = widget.winfo_width(), widget.winfo_height()
                if wx <= rx <= wx + ww and wy <= ry <= wy + wh:
                    return
            except tk.TclError:
                pass
        self.hide_tip()

    def _on_tip_destroyed(self, event=None):
        if event is None or event.widget == self.tip:
            self.tip = None
            self._pinned = False
            self._unbind_outside_click()

    def hide_tip(self):
        self._pinned = False
        self._unbind_outside_click()
        tip = self.tip
        self.tip = None
        if tip is not None:
            try:
                tip.destroy()
            except tk.TclError:
                pass


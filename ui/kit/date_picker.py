"""Pure-Tkinter dual date-range picker widget for DocFinder V3.0.

Zero third-party dependencies, zero hardcoded hex colors, pure canvas controls,
and zero non-BMP characters.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta
import re
import tkinter as tk
from typing import Callable

from ui.kit.widgets import DfButton, DfCard, _Control
from ui.theme import COLORS as C, RADIUS, S, SIZES, SPACE, font_tuple

__all__ = [
    "parse_iso_date",
    "compute_preset_range",
    "normalize_date_range",
    "DfDateRangePicker",
]

_ISO_RE = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")
_WEEKDAYS = ("一", "二", "三", "四", "五", "六", "日")
_PRESETS: tuple[tuple[str, str], ...] = (
    ("last_7_days", "近7天"),
    ("last_30_days", "近30天"),
    ("this_year", "今年"),
    ("last_year", "去年"),
)


def parse_iso_date(text: str) -> date | None:
    """Validate and parse a ``YYYY-MM-DD`` string into a ``datetime.date``."""
    if not isinstance(text, str):
        return None
    m = _ISO_RE.match(text)
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def compute_preset_range(preset: str, today: date | None = None) -> tuple[str, str]:
    """Compute inclusive ``(date_from, date_to)`` strings for a quick preset."""
    ref = today or date.today()
    if preset == "last_7_days":
        start = ref - timedelta(days=6)
        end = ref
    elif preset == "last_30_days":
        start = ref - timedelta(days=29)
        end = ref
    elif preset == "this_year":
        start = date(ref.year, 1, 1)
        end = ref
    elif preset == "last_year":
        start = date(ref.year - 1, 1, 1)
        end = date(ref.year - 1, 12, 31)
    else:
        raise ValueError(f"Unknown preset: {preset}")
    return start.isoformat(), end.isoformat()


def normalize_date_range(date_from: str, date_to: str) -> tuple[str, str]:
    """Normalize optional start/end strings; swap automatically if start > end."""
    d_from = parse_iso_date(date_from or "")
    d_to = parse_iso_date(date_to or "")
    s_from = d_from.isoformat() if d_from else ""
    s_to = d_to.isoformat() if d_to else ""
    if d_from and d_to and d_from > d_to:
        return s_to, s_from
    return s_from, s_to


class _DateTriggerButton(_Control):
    """Compact rounded button displaying a date placeholder or selected ISO date."""

    def __init__(self, parent, placeholder: str, command: Callable[[], None], *, background=None):
        self.placeholder = placeholder
        self.value = ""
        self._active = False
        super().__init__(parent, S(104), S(SIZES["button.height.small"]), command, background=background)

    def set_value(self, value: str) -> None:
        self.value = value or ""
        self.redraw()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self.redraw()

    def draw(self, w, h):
        has_val = bool(self.value)
        if self._active:
            bg = C["primary.soft"]
            edge = C["border.focus"]
            fg = C["primary"]
        elif has_val:
            bg = C["primary.soft"]
            edge = C["primary"] if self.hover else C["border.focus"]
            fg = C["primary"]
        else:
            bg = C["bg.hover"] if self.hover or self.pressed else C["bg.surface"]
            edge = C["border.strong"] if self.hover else C["border.default"]
            fg = C["text.secondary"]
        self.shape(w, h, S(RADIUS["button"]), bg, edge)
        label = self.value if has_val else self.placeholder
        self.create_text(
            S(SPACE["s"]), h / 2, text=label, anchor="w",
            fill=fg, font=font_tuple("captionStrong" if has_val else "caption"),
        )
        self.create_text(
            w - S(SPACE["s"]), h / 2, text="▾", anchor="e",
            fill=fg, font=font_tuple("caption"),
        )


class _CalendarPopup(tk.Toplevel):
    """Lightweight pure-Tkinter calendar popup with presets, month nav, and manual input."""

    def __init__(
        self,
        owner: "DfDateRangePicker",
        which: str,
        anchor_widget: tk.Widget,
        *,
        current_from: str,
        current_to: str,
        on_pick_date: Callable[[str], None],
        on_pick_preset: Callable[[str, str], None],
        on_close: Callable[[], None],
    ):
        super().__init__(owner)
        self.withdraw()
        self.overrideredirect(True)
        try:
            self.transient(owner.winfo_toplevel())
            self.attributes("-topmost", True)
        except tk.TclError:
            pass

        self._owner = owner
        self._which = which
        self._on_pick_date = on_pick_date
        self._on_pick_preset = on_pick_preset
        self._on_close = on_close
        self._closed = False
        self._outside_bind = None

        self._from_date = parse_iso_date(current_from)
        self._to_date = parse_iso_date(current_to)
        initial = (self._from_date if which == "start" else self._to_date) or date.today()
        self._view_year = initial.year
        self._view_month = initial.month

        self._build_ui()
        self._render_days()
        self._place_near(anchor_widget)
        self.deiconify()
        self.lift()
        self._bind_dismiss()

    def _build_ui(self) -> None:
        self.card = DfCard(self)
        self.card.pack(fill="both", expand=True)

        inner = tk.Frame(self.card, bg=C["bg.surface"], bd=0)
        inner.pack(fill="both", expand=True, padx=S(SPACE["s"]), pady=S(SPACE["s"]))

        # Row 1: Quick presets
        preset_row = tk.Frame(inner, bg=C["bg.surface"], bd=0)
        preset_row.pack(fill="x", pady=(0, S(SPACE["s"])))
        for code, text in _PRESETS:
            btn = DfButton(
                preset_row, text, lambda c=code: self._apply_preset(c),
                variant="secondary", size="sm", padding=SPACE["xs"],
                background=C["bg.surface"],
            )
            btn.pack(side="left", padx=(0, S(SPACE["xs"])))

        tk.Frame(inner, bg=C["border.default"], height=S(1)).pack(fill="x", pady=(0, S(SPACE["s"])))

        # Row 2: Year/Month navigation
        nav = tk.Frame(inner, bg=C["bg.surface"], bd=0)
        nav.pack(fill="x", pady=(0, S(SPACE["xs"])))

        DfButton(nav, "«", lambda: self._shift_year(-1), variant="ghost", size="sm",
                 min_width=24, padding=2, background=C["bg.surface"]).pack(side="left")
        DfButton(nav, "‹", lambda: self._shift_month(-1), variant="ghost", size="sm",
                 min_width=24, padding=2, background=C["bg.surface"]).pack(side="left")
        self._month_lbl = tk.Label(
            nav, text="", bg=C["bg.surface"], fg=C["text.primary"],
            font=font_tuple("bodyStrong"), bd=0,
        )
        self._month_lbl.pack(side="left", fill="x", expand=True)
        DfButton(nav, "»", lambda: self._shift_year(1), variant="ghost", size="sm",
                 min_width=24, padding=2, background=C["bg.surface"]).pack(side="right")
        DfButton(nav, "›", lambda: self._shift_month(1), variant="ghost", size="sm",
                 min_width=24, padding=2, background=C["bg.surface"]).pack(side="right")

        # Row 3: Weekday header + 6x7 day grid
        grid_host = tk.Frame(inner, bg=C["bg.surface"], bd=0)
        grid_host.pack(fill="x", pady=(S(2), S(SPACE["s"])))
        for col, wd in enumerate(_WEEKDAYS):
            grid_host.grid_columnconfigure(col, weight=1, minsize=S(32))
            tk.Label(
                grid_host, text=wd, bg=C["bg.surface"], fg=C["text.tertiary"],
                font=font_tuple("caption"), bd=0, pady=S(2),
            ).grid(row=0, column=col, sticky="ew")

        self._day_cells: list[tk.Label] = []
        for r in range(6):
            for c in range(7):
                cell = tk.Label(
                    grid_host, text="", width=3, bg=C["bg.surface"], fg=C["text.primary"],
                    font=font_tuple("caption"), bd=0, pady=S(4), cursor="hand2",
                )
                cell.grid(row=r + 1, column=c, padx=S(1), pady=S(1), sticky="nsew")
                self._day_cells.append(cell)

        tk.Frame(inner, bg=C["border.default"], height=S(1)).pack(fill="x", pady=(0, S(SPACE["s"])))

        # Row 4: Manual YYYY-MM-DD input
        manual_row = tk.Frame(inner, bg=C["bg.surface"], bd=0)
        manual_row.pack(fill="x")
        current_val = (self._from_date if self._which == "start" else self._to_date)
        self._manual_var = tk.StringVar(master=self, value=current_val.isoformat() if current_val else "")
        self._manual_entry = tk.Entry(
            manual_row, textvariable=self._manual_var, width=14,
            bg=C["bg.subtle"], fg=C["text.primary"], insertbackground=C["text.primary"],
            relief="flat", highlightthickness=S(1),
            highlightbackground=C["border.default"], highlightcolor=C["border.focus"],
            font=font_tuple("caption"),
        )
        self._manual_entry.pack(side="left", fill="x", expand=True, ipady=S(3))
        self._manual_entry.bind("<Return>", lambda _e: self._submit_manual())
        self._manual_entry.bind("<Escape>", lambda _e: self.close())

        DfButton(
            manual_row, "确定", self._submit_manual,
            variant="primary", size="sm", padding=SPACE["s"],
            background=C["bg.surface"],
        ).pack(side="left", padx=(S(SPACE["xs"]), 0))

        self._error_lbl = tk.Label(
            inner, text="", bg=C["bg.surface"], fg=C["danger.solid"],
            font=font_tuple("caption"), anchor="w", bd=0,
        )
        self._error_lbl.pack(fill="x", pady=(S(2), 0))

        self.bind("<Escape>", lambda _e: self.close())

    def _shift_year(self, delta: int) -> None:
        self._view_year = max(1970, min(2099, self._view_year + delta))
        self._render_days()

    def _shift_month(self, delta: int) -> None:
        m = self._view_month + delta
        y = self._view_year
        if m < 1:
            m = 12
            y = max(1970, y - 1)
        elif m > 12:
            m = 1
            y = min(2099, y + 1)
        self._view_year, self._view_month = y, m
        self._render_days()

    def _render_days(self) -> None:
        self._month_lbl.configure(text=f"{self._view_year} 年 {self._view_month:02d} 月")
        cal = calendar.Calendar(firstweekday=0)
        weeks = cal.monthdatescalendar(self._view_year, self._view_month)
        while len(weeks) < 6:
            last_day = weeks[-1][-1]
            weeks.append([last_day + timedelta(days=i) for i in range(1, 8)])
        flat_days = [d for week in weeks[:6] for d in week]
        today = date.today()
        active_selected = self._from_date if self._which == "start" else self._to_date

        for cell, day in zip(self._day_cells, flat_days):
            in_month = day.month == self._view_month
            is_selected = (day == active_selected) or (day == self._from_date) or (day == self._to_date)
            in_range = bool(
                self._from_date and self._to_date
                and self._from_date < day < self._to_date
            )
            if is_selected:
                bg, fg = C["primary"], C["text.onPrimary"]
            elif in_range:
                bg, fg = C["primary.soft"], C["primary"]
            elif day == today:
                bg, fg = C["bg.hover"], C["primary"]
            elif in_month:
                bg, fg = C["bg.surface"], C["text.primary"]
            else:
                bg, fg = C["bg.surface"], C["text.disabled"]

            cell.configure(
                text=str(day.day),
                bg=bg,
                fg=fg,
                font=font_tuple("captionStrong" if (is_selected or day == today) else "caption"),
            )
            cell.bind("<Button-1>", lambda _e, d=day: self._pick_day(d))
            cell.bind("<Enter>", lambda _e, w=cell, sel=is_selected: None if sel else w.configure(bg=C["bg.hover"]))
            cell.bind("<Leave>", lambda _e, w=cell, orig_bg=bg: w.configure(bg=orig_bg))

    def _pick_day(self, day: date) -> None:
        iso = day.isoformat()
        self.close()
        self._on_pick_date(iso)

    def _apply_preset(self, preset: str) -> None:
        start_s, end_s = compute_preset_range(preset)
        self.close()
        self._on_pick_preset(start_s, end_s)

    def _submit_manual(self) -> None:
        raw = self._manual_var.get().strip()
        if not raw:
            self.close()
            self._on_pick_date("")
            return
        parsed = parse_iso_date(raw)
        if parsed is None:
            self._error_lbl.configure(text="请输入有效日期，格式：YYYY-MM-DD")
            return
        self.close()
        self._on_pick_date(parsed.isoformat())

    def _place_near(self, anchor_widget: tk.Widget) -> None:
        self.update_idletasks()
        pw = max(self.winfo_reqwidth(), S(256))
        ph = max(self.winfo_reqheight(), S(280))
        x = anchor_widget.winfo_rootx()
        y = anchor_widget.winfo_rooty() + anchor_widget.winfo_height() + S(4)
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        if x + pw > sw - S(8):
            x = max(S(8), sw - pw - S(8))
        if y + ph > sh - S(8):
            y = max(S(8), anchor_widget.winfo_rooty() - ph - S(4))
        self.geometry(f"+{x}+{y}")

    def _bind_dismiss(self) -> None:
        top = self._owner.winfo_toplevel()
        self._outside_bind = top.bind("<Button-1>", self._on_top_click, add="+")
        self.bind("<Destroy>", self._on_destroyed, add="+")

    def _unbind_dismiss(self) -> None:
        if self._outside_bind is None:
            return
        try:
            self._owner.winfo_toplevel().unbind("<Button-1>", self._outside_bind)
        except tk.TclError:
            pass
        self._outside_bind = None

    def _on_top_click(self, event) -> None:
        if self._closed:
            self._unbind_dismiss()
            return
        rx, ry = event.x_root, event.y_root
        for widget in (self, self._owner):
            try:
                wx, wy = widget.winfo_rootx(), widget.winfo_rooty()
                ww, wh = widget.winfo_width(), widget.winfo_height()
                if wx <= rx <= wx + ww and wy <= ry <= wy + wh:
                    return
            except tk.TclError:
                pass
        self.close()

    def _on_destroyed(self, event=None) -> None:
        if event is None or event.widget == self:
            self._closed = True
            self._unbind_dismiss()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._unbind_dismiss()
        try:
            self.destroy()
        except tk.TclError:
            pass
        if callable(self._on_close):
            self._on_close()


class DfDateRangePicker(tk.Frame):
    """Dual date-range filter control: [起始日期 ▾] 至 [终止日期 ▾] [×]."""

    def __init__(
        self,
        parent,
        on_change: Callable[[str, str], None] | None = None,
        *,
        background: str | None = None,
    ):
        bg = background or C["bg.surface"]
        super().__init__(parent, bg=bg, bd=0)
        self._bg = bg
        self._on_change = on_change
        self._date_from = ""
        self._date_to = ""
        self._popup: _CalendarPopup | None = None
        self._popup_which: str | None = None

        self.start_btn = _DateTriggerButton(
            self, "起始日期", lambda: self._toggle_popup("start"), background=bg,
        )
        self.start_btn.pack(side="left")

        self.sep_label = tk.Label(
            self, text="至", bg=bg, fg=C["text.tertiary"],
            font=font_tuple("caption"), bd=0,
        )
        self.sep_label.pack(side="left", padx=S(SPACE["xs"]))

        self.end_btn = _DateTriggerButton(
            self, "终止日期", lambda: self._toggle_popup("end"), background=bg,
        )
        self.end_btn.pack(side="left")

        self.clear_btn = DfButton(
            self, "×", lambda: self.clear(notify=True),
            variant="ghost", size="sm", min_width=24, padding=2, background=bg,
        )
        self._sync_visuals()
        self.bind("<Destroy>", lambda _e: self.close_popup(), add="+")

    def get_range(self) -> tuple[str, str]:
        return self._date_from, self._date_to

    def set_range(self, date_from: str, date_to: str, *, notify: bool = False) -> None:
        norm_from, norm_to = normalize_date_range(date_from or "", date_to or "")
        changed = (norm_from, norm_to) != (self._date_from, self._date_to)
        self._date_from = norm_from
        self._date_to = norm_to
        self._sync_visuals()
        if notify and changed and callable(self._on_change):
            self._on_change(self._date_from, self._date_to)

    def clear(self, *, notify: bool = True) -> None:
        self.close_popup()
        self.set_range("", "", notify=notify)

    def open_popup(self, which: str = "start") -> tk.Toplevel | None:
        if which not in ("start", "end"):
            which = "start"
        self.close_popup()
        anchor = self.start_btn if which == "start" else self.end_btn
        self._popup_which = which
        self.start_btn.set_active(which == "start")
        self.end_btn.set_active(which == "end")
        self._popup = _CalendarPopup(
            self,
            which,
            anchor,
            current_from=self._date_from,
            current_to=self._date_to,
            on_pick_date=lambda iso, side=which: self._on_date_picked(side, iso),
            on_pick_preset=lambda s, e: self.set_range(s, e, notify=True),
            on_close=self._on_popup_closed,
        )
        return self._popup

    def close_popup(self) -> None:
        popup = self._popup
        self._popup = None
        self._popup_which = None
        try:
            self.start_btn.set_active(False)
            self.end_btn.set_active(False)
        except tk.TclError:
            pass
        if popup is not None:
            popup.close()

    def _toggle_popup(self, which: str) -> None:
        if self._popup is not None and self._popup_which == which:
            self.close_popup()
            return
        self.open_popup(which)

    def _on_popup_closed(self) -> None:
        self._popup = None
        self._popup_which = None
        try:
            self.start_btn.set_active(False)
            self.end_btn.set_active(False)
        except tk.TclError:
            pass

    def _on_date_picked(self, side: str, iso: str) -> None:
        if side == "start":
            self.set_range(iso, self._date_to, notify=True)
        else:
            self.set_range(self._date_from, iso, notify=True)

    def _sync_visuals(self) -> None:
        self.start_btn.set_value(self._date_from)
        self.end_btn.set_value(self._date_to)
        has_any = bool(self._date_from or self._date_to)
        if has_any:
            if not self.clear_btn.winfo_manager():
                self.clear_btn.pack(side="left", padx=(S(2), 0))
        elif self.clear_btn.winfo_manager():
            self.clear_btn.pack_forget()

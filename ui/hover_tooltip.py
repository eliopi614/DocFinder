"""Small delayed tooltips for the Tk controls.

实现要点（Bug 3）：不使用 Canvas 圆角，也不使用 ``-transparentcolor``。
``Toplevel(overrideredirect)`` 内只放一层 1px 边框 Frame，Label 是 Frame 的
直接子控件并显式设置 fg/bg，因此文字一定可见，不会被任何画布遮挡。
"""

import tkinter as tk
from ui.theme import COLORS as C, FONTS, S, STATUS_PILLS


BORDER_COLOR = C["border.default"]
BACKGROUND = STATUS_PILLS["warning"]["bg"]
FOREGROUND = C["text.primary"]
FONT = FONTS["caption"]
WRAP_LENGTH = 300
DELAY_MS = 300


class HoverTooltip:
    def __init__(self, widget, text: str, delay: int = DELAY_MS):
        self.widget = widget
        self.text = text
        self.delay = delay
        self._timer = None
        self._tip = None
        widget.bind("<Enter>", self._schedule, add="+")
        for event in ("<Leave>", "<ButtonPress>", "<Unmap>", "<Destroy>"):
            widget.bind(event, self._hide, add="+")

    def _schedule(self, _event=None):
        self._hide()
        try:
            self._timer = self.widget.after(self.delay, self._show)
        except tk.TclError:
            self._timer = None

    def _show(self):
        self._cancel_timer()
        self._destroy_tip()
        widget = self.widget
        try:
            if not widget.winfo_exists():
                return
        except tk.TclError:
            return

        tip = tk.Toplevel(widget)
        tip.configure(bg=C["bg.page"])
        tip.withdraw()
        tip.overrideredirect(True)
        try:
            tip.attributes("-topmost", True)
        except tk.TclError:
            pass

        border = tk.Frame(tip, bg=BORDER_COLOR, padx=S(1), pady=S(1))
        border.pack()
        label = tk.Label(
            border,
            text=self.text,
            bg=BACKGROUND,
            fg=FOREGROUND,
            font=FONT,
            wraplength=S(WRAP_LENGTH),
            justify="left",
            padx=S(8),
            pady=S(5),
        )
        label.pack()
        self._tip = tip

        tip.update_idletasks()
        width = border.winfo_reqwidth()
        height = border.winfo_reqheight()
        if width <= 1:
            width = label.winfo_reqwidth() + 2
        if height <= 1:
            height = label.winfo_reqheight() + 2

        # 常规位置：控件左下方；右/下越界时翻转，避免溢出屏幕
        x = widget.winfo_rootx()
        y = widget.winfo_rooty() + widget.winfo_height() + 6
        screen_w = widget.winfo_screenwidth()
        screen_h = widget.winfo_screenheight()
        if x + width > screen_w - 4:
            x = max(0, screen_w - width - 4)
        if y + height > screen_h - 4:
            y = widget.winfo_rooty() - height - 6
        if y < 0:
            y = max(0, screen_h - height - 4)

        tip.geometry(f"+{max(0, x)}+{max(0, y)}")
        tip.deiconify()
        # 鼠标进入气泡本身时立即隐藏，避免挡住下面控件
        for target in (tip, label):
            target.bind("<Enter>", self._hide, add="+")
            target.bind("<ButtonPress>", self._hide, add="+")

    def _cancel_timer(self):
        if self._timer is not None:
            try:
                self.widget.after_cancel(self._timer)
            except (tk.TclError, ValueError):
                pass
            self._timer = None

    def _destroy_tip(self):
        if self._tip is None:
            return
        tip, self._tip = self._tip, None
        try:
            if tip.winfo_exists():
                tip.destroy()
        except tk.TclError:
            pass

    def _hide(self, _event=None):
        self._cancel_timer()
        self._destroy_tip()


def attach_tooltip(widget, text: str, delay: int = DELAY_MS) -> HoverTooltip:
    """便捷入口：创建并返回一个绑定到 ``widget`` 的 tooltip。"""
    return HoverTooltip(widget, text, delay=delay)

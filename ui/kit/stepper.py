"""Horizontal step indicator for the V3 onboarding flow."""
import tkinter as tk
from tkinter import font

from ui.theme import COLORS as C, S, SPACE, font_tuple, glyph

__all__ = ("DfStepper",)

_CIRCLE = 20


class DfStepper(tk.Canvas):
    """Numbered step rail: done (filled + check), current (bold ring), todo."""

    def __init__(self, parent, steps, current=0):
        self.steps = [str(step) for step in steps]
        if not self.steps:
            raise ValueError("steps must not be empty")
        self.current = None
        self._diameter = S(_CIRCLE)
        self._text_gap = S(SPACE["xs"])
        caption = font.Font(root=parent, font=font_tuple("caption"))
        height = 2 * S(SPACE["xs"]) + self._diameter + self._text_gap \
            + caption.metrics("linespace")
        super().__init__(parent, height=height, bg=parent.cget("bg"), bd=0,
                         highlightthickness=0)
        self.set_step(current)
        self.bind("<Configure>", self.redraw)

    def set_step(self, index):
        index = max(0, min(int(index), len(self.steps) - 1))
        if index != self.current:
            self.current = index
            self.redraw()
        return self.current

    def redraw(self, event=None):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 1 or height <= 1:
            return
        self.draw(width, height)

    def draw(self, width, height):
        count = len(self.steps)
        diameter = self._diameter
        radius = diameter / 2
        top = S(SPACE["xs"])
        center_y = top + radius
        label_y = top + diameter + self._text_gap
        column = width / count
        edge = S(SPACE["xs"])
        for index in range(count - 1):
            start = column * (index + 0.5) + radius + edge
            end = column * (index + 1.5) - radius - edge
            if end > start:
                color = C["primary"] if index < self.current else C["border.default"]
                self.create_line(start, center_y, end, center_y, fill=color, width=S(2))
        for index, name in enumerate(self.steps):
            center_x = column * (index + 0.5)
            box = (center_x - radius, center_y - radius,
                   center_x + radius, center_y + radius)
            if index < self.current:
                self.create_oval(*box, fill=C["primary"], outline=C["primary"])
                self.create_text(center_x, center_y, text=glyph("check"),
                                 fill=C["text.onPrimary"], font=font_tuple("icon"))
            elif index == self.current:
                self.create_oval(*box, fill="", outline=C["primary"], width=S(2))
                self.create_text(center_x, center_y, text=str(index + 1),
                                 fill=C["primary"], font=font_tuple("captionStrong"))
            else:
                self.create_oval(*box, fill="", outline=C["border.strong"])
                self.create_text(center_x, center_y, text=str(index + 1),
                                 fill=C["text.tertiary"], font=font_tuple("caption"))
            self.create_text(center_x, label_y, text=name, anchor="n",
                             fill=C["text.primary" if index == self.current else "text.secondary"],
                             font=font_tuple("bodyStrong" if index == self.current else "caption"),
                             width=max(S(40), int(column - S(SPACE["m"]))))

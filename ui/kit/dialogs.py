"""Shared V3 dialog shell and confirmation sheet."""
import math
import tkinter as tk

from ui import copy_text as copy
from ui.app_icon import apply_window_icon
from ui.dialog_focus import refocus
from ui.theme import COLORS as C, S, SIZES, SPACE, font_tuple

from .feedback import DfBanner
from .scroll import DfScrollFrame
from .widgets import DfButton

__all__ = ("DfDialog", "DfConfirmSheet")


class DfDialog(tk.Toplevel):
    """Base window: page background, icon, centring, Escape-to-close, grab.

    Subclasses fill ``self.body`` (content area) and ``self.footer`` (button
    row). ``build()`` runs before the window is sized and presented.
    """

    def __init__(self, master, title, width=520, height=None, resizable=False,
                 modal=True, app_dir=None):
        super().__init__(master)
        self.withdraw()
        self.modal = bool(modal)
        self._title = title
        self._width = int(width)
        self._height = height
        self._grabbed = False
        self._grab_tries = 0
        self._closing = False
        self._jobs = set()
        self._parent = master
        self._restore_parent = bool(master is not None and master.winfo_ismapped())

        self.title(title)
        self.configure(bg=C["bg.page"])
        self.resizable(bool(resizable), bool(resizable))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self._on_escape)
        self.bind("<Destroy>", self._on_destroy)

        self.footer = tk.Frame(self, bg=C["bg.page"], bd=0)
        self.footer.pack(side="bottom", fill="x", padx=S(SPACE["xl"]), pady=S(SPACE["xl"]))
        self.body = tk.Frame(self, bg=C["bg.page"], bd=0)
        self.body.pack(fill="both", expand=True, padx=S(SPACE["xl"]), pady=(S(SPACE["xl"]), 0))

        self.build()
        apply_window_icon(self, app_dir)
        self._present()

    # -- hooks -------------------------------------------------------------

    def build(self):
        """Populate ``body`` / ``footer``; called before the window is shown."""

    def initial_focus(self):
        self.focus_set()

    # -- public API --------------------------------------------------------

    def close(self):
        if self._closing:
            return
        self._closing = True
        self._cancel_jobs()
        self._release_grab()
        try:
            self.destroy()
        except tk.TclError:
            pass

    def refit(self):
        """Resize the (non-resizable) window to the current content height."""
        self.update_idletasks()
        height = max(self.winfo_reqheight(), S(SPACE["xl"]))
        self._apply_geometry(self._width, height)

    # -- internals ---------------------------------------------------------

    def _preferred_height(self):
        required = self.winfo_reqheight()
        return max(S(self._height), required) if self._height else required

    def _apply_geometry(self, width, height):
        x, y = self._center(width, height)
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _present(self):
        self.update_idletasks()
        width = max(S(self._width), self.winfo_reqwidth())
        height = self._preferred_height()
        self._width = width
        self._apply_geometry(width, height)
        if self.modal:
            parent = self._parent_toplevel()
            if parent is not None:
                try:
                    self.transient(parent)
                except tk.TclError:
                    pass
        self.deiconify()
        self.update_idletasks()
        settled = self._preferred_height()
        if settled != height:
            self._apply_geometry(width, settled)
        if self.modal:
            self._grab()
        self.lift()
        self.initial_focus()

    def _center(self, width, height):
        parent = self._parent_toplevel()
        if parent is not None and parent.winfo_ismapped():
            x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
            y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
        else:
            x = (self.winfo_screenwidth() - width) // 2
            y = (self.winfo_screenheight() - height) // 2
        x = max(0, min(x, self.winfo_screenwidth() - width))
        y = max(0, min(y, self.winfo_screenheight() - height))
        return x, y

    def _parent_toplevel(self):
        if self._parent is None:
            return None
        try:
            return self._parent.winfo_toplevel()
        except tk.TclError:
            return None

    def _grab(self):
        if not self.modal or self._grabbed or self._closing:
            return
        try:
            self.grab_set()
            self._grabbed = True
        except tk.TclError:
            self._grab_tries += 1
            if self._grab_tries <= 20:
                self._after(30, self._grab)

    def _release_grab(self):
        if not self._grabbed:
            return
        self._grabbed = False
        try:
            self.grab_release()
        except tk.TclError:
            pass

    def _on_escape(self, event=None):
        self.close()
        return "break"

    def _on_destroy(self, event):
        if event.widget is not self:
            return
        self._closing = True
        self._cancel_jobs()
        self._release_grab()
        if self._restore_parent:
            parent = self._parent_toplevel()
            if parent is not None:
                try:
                    refocus(parent)
                except tk.TclError:
                    pass

    def _after(self, delay, callback):
        holder = {}

        def run():
            self._jobs.discard(holder.get("id"))
            if not self._closing:
                callback()

        holder["id"] = self.after(delay, run)
        self._jobs.add(holder["id"])
        return holder["id"]

    def _cancel_jobs(self):
        for job in tuple(self._jobs):
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        self._jobs.clear()


class DfConfirmSheet(DfDialog):
    """Confirmation dialog with optional path list, warning and safe delay."""

    LIST_HEIGHT = 120

    def __init__(self, master, title, message, *, items=None, warning=None,
                 confirm_text=copy.CONFIRM, cancel_text=copy.CANCEL, confirm_variant="primary",
                 delay_ms=0, app_dir=None):
        self._heading = title
        self.message = message
        self.items = tuple(items or ())
        self.warning = warning
        self.confirm_text = confirm_text
        self.cancel_text = cancel_text
        self.confirm_variant = confirm_variant
        self.delay_ms = max(0, int(delay_ms))
        self.result = False
        self._list_open = False
        self._countdown_left = self.delay_ms
        super().__init__(master, title, width=SIZES["confirm.width"], modal=True,
                         app_dir=app_dir)

    # -- layout ------------------------------------------------------------

    def build(self):
        self._wrap = S(SIZES["confirm.width"]) - 2 * S(SPACE["xl"])
        self.heading = tk.Label(self.body, text=self._heading, bg=C["bg.page"],
                                fg=C["text.primary"], font=font_tuple("title"),
                                anchor="w", justify="left", bd=0, padx=0, pady=0)
        self.heading.pack(fill="x")
        self.message_label = tk.Label(self.body, text=self.message, bg=C["bg.page"],
                                      fg=C["text.secondary"], font=font_tuple("body"),
                                      anchor="w", justify="left",
                                      wraplength=self._wrap, bd=0, padx=0, pady=0)
        self.message_label.pack(fill="x", pady=(S(SPACE["s"]), 0))
        self.toggle_button = None
        self.item_list = None
        if self.items:
            self.toggle_button = DfButton(self.body, copy.CONFIRM_VIEW_ITEMS.format(items_count=len(self.items)),
                                          self.toggle_items, variant="link", size="sm")
            self.toggle_button.pack(anchor="w", pady=(S(SPACE["s"]), 0))
            self.item_list = DfScrollFrame(self.body)
            self.item_list.configure(height=S(self.LIST_HEIGHT))
            self.item_list.pack_propagate(False)
            for path in self.items:
                tk.Label(self.item_list.content, text=str(path), bg=C["bg.surface"],
                         fg=C["text.secondary"], font=font_tuple("caption"),
                         anchor="w", justify="left",
                         wraplength=self._wrap - S(SPACE["m"])).pack(
                    fill="x", padx=S(SPACE["s"]), pady=S(SPACE["xs"]))
        self.banner = None
        if self.warning:
            self.banner = DfBanner(self.body, self.warning, kind="warning")
            self.banner.pack(fill="x", pady=(S(SPACE["m"]), 0))

        self.cancel_button = DfButton(self.footer, self.cancel_text, self.cancel,
                                      variant="secondary")
        self.cancel_button.pack(side="left")
        self.confirm_button = DfButton(self.footer, self.confirm_text, self.confirm,
                                       variant=self.confirm_variant)
        self.confirm_button.pack(side="right")
        self.countdown_label = tk.Label(self.footer, text="", bg=C["bg.page"],
                                        fg=C["text.tertiary"], font=font_tuple("caption"),
                                        bd=0, padx=0, pady=0)
        self.countdown_label.pack(side="right", padx=(0, S(SPACE["s"])))

    def initial_focus(self):
        self.cancel_button.focus_set()

    # -- behaviour ---------------------------------------------------------

    def toggle_items(self):
        if self.item_list is None:
            return
        self._list_open = not self._list_open
        if self._list_open:
            self.item_list.pack(fill="x", pady=(S(SPACE["s"]), 0))
        else:
            self.item_list.pack_forget()
        self.refit()

    def confirm(self):
        if not self.confirm_button.enabled:
            return
        self.result = True
        self.close()

    def cancel(self):
        self.result = False
        self.close()

    def _present(self):
        if self.delay_ms > 0:
            self.confirm_button.set_enabled(False)
        super()._present()
        if self.delay_ms > 0:
            self._countdown(self.delay_ms)

    def _countdown(self, remaining):
        if self._closing:
            return
        if remaining <= 0:
            self._countdown_left = 0
            self.countdown_label.configure(text="")
            self.confirm_button.set_enabled(True)
            return
        self._countdown_left = remaining
        seconds = int(math.ceil(remaining / 1000))
        self.countdown_label.configure(text=copy.CONFIRM_COUNTDOWN.format(seconds=seconds))
        step = min(1000, remaining)
        self._after(step, lambda: self._countdown(remaining - step))

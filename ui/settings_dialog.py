"""Settings window with three-group navigation (V3.0 handbook 4.4).

Left rail: 常规与系统 / AI 引擎 / 资料库与维护, with a blue indicator bar on
the active item. Right side: a scrollable stack of cards ordered as
"修改后保存" -> "立即生效" -> "危险操作". A bottom bar appears only while there
are unsaved edits, and leaving the window (or switching groups) asks
保存 / 不保存 / 取消 first.

All colours, spacing and fonts come from ``ui.theme``; all user-facing copy
comes from ``ui.copy_text`` (with a tiny local supplement for two labels that
copy_text does not define yet).
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from core.config import get_app_dir, load_config, save_config
from ui import copy_text as copy
from ui.app_icon import apply_window_icon
from ui.dialog_focus import owned_message
from ui.kit.dialogs import DfConfirmSheet, DfDialog
from ui.kit.dpi import set_window_size
from ui.kit.feedback import DfToast
from ui.kit.scroll import DfScrollFrame
from ui.kit.widgets import DfButton, DfHelpTip, DfStatusPill, DfToggle
from ui.theme import COLORS as C, S, SIZES, SPACE, font_tuple

__all__ = ("SettingsDialog",)

# Labels that copy_text.py does not define yet (kept local so this module
# never edits the shared copy dictionary owned by other phases).
_EXTRA_COPY: dict[str, str] = {
    "check_status": "检查状态",
    "quota_title": "AI 次数与风控",
}

def _wrap() -> int:
    """Body text wrap width in current DPI (computed lazily, after scaling)."""
    return S(430)


def _confirm_wrap() -> int:
    return S(SIZES["confirm.width"]) - 2 * S(SPACE["xl"])


# ---------------------------------------------------------------------------
# Left navigation item
# ---------------------------------------------------------------------------


class _NavItem(tk.Canvas):
    """Flat navigation row with a blue indicator bar when active."""

    HEIGHT = 40

    def __init__(self, parent, text, command):
        super().__init__(parent, height=S(self.HEIGHT), bd=0, highlightthickness=0,
                         bg=C["bg.surface"], takefocus=1, cursor="hand2")
        self.text = text
        self.command = command
        self.active = False
        self.hover = False
        self.bind("<Configure>", self.redraw)
        self.bind("<Enter>", lambda event: self._set_hover(True))
        self.bind("<Leave>", lambda event: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        self.bind("<Return>", lambda event: self.command())
        self.bind("<space>", lambda event: self.command())
        self.bind("<FocusIn>", self.redraw)
        self.bind("<FocusOut>", self.redraw)

    def set_active(self, active):
        self.active = bool(active)
        self.redraw()

    def _set_hover(self, value):
        self.hover = bool(value)
        self.redraw()

    def _click(self, event):
        if 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.command()

    def redraw(self, event=None):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width <= 1 or height <= 1:
            return
        if self.active:
            background = C["primary.soft"]
        elif self.hover:
            background = C["bg.hover"]
        else:
            background = C["bg.surface"]
        self.create_rectangle(0, 0, width, height, fill=background, outline="")
        if self.active:
            self.create_rectangle(0, 0, S(3), height, fill=C["primary"], outline="")
        if self.focus_get() == self:
            self.create_rectangle(S(1), S(1), width - S(1), height - S(1),
                                  outline=C["border.focus"], width=S(1))
        self.create_text(
            S(SPACE["l"]), height / 2, text=self.text, anchor="w",
            fill=C["primary"] if self.active else C["text.primary"],
            font=font_tuple("bodyStrong" if self.active else "body"),
        )


# ---------------------------------------------------------------------------
# Small modal sheets
# ---------------------------------------------------------------------------


class _UnsavedSheet(DfDialog):
    """Three-way guard: 保存 / 不保存 / 取消."""

    def __init__(self, master, app_dir=None):
        self.choice = "cancel"
        super().__init__(master, copy.SETTINGS_UNSAVED_TITLE,
                         width=SIZES["confirm.width"], modal=True, app_dir=app_dir)

    def build(self):
        tk.Label(self.body, text=copy.SETTINGS_UNSAVED_MSG, bg=C["bg.page"],
                 fg=C["text.secondary"], font=font_tuple("body"), anchor="w",
                 justify="left", wraplength=_confirm_wrap(), bd=0).pack(fill="x")
        DfButton(self.footer, copy.CANCEL, lambda: self._choose("cancel"),
                 variant="secondary").pack(side="left")
        self.save_button = DfButton(self.footer, copy.SETTINGS_UNSAVED_SAVE,
                                    lambda: self._choose("save"), variant="primary")
        self.save_button.pack(side="right")
        DfButton(self.footer, copy.SETTINGS_UNSAVED_DONT_SAVE,
                 lambda: self._choose("discard"), variant="secondary").pack(
            side="right", padx=(0, S(SPACE["s"])))

    def initial_focus(self):
        self.save_button.focus_set()

    def _choose(self, choice):
        self.choice = choice
        self.close()

    @classmethod
    def ask(cls, master, app_dir=None):
        sheet = cls(master, app_dir=app_dir)
        sheet.wait_window()
        return sheet.choice


class _AIConsentSheet(DfDialog):
    """Privacy table + mandatory acknowledgement before enabling AI."""

    def __init__(self, master, app_dir=None):
        self.granted = False
        self.ack = tk.BooleanVar(master=master, value=False)
        super().__init__(master, copy.SETTINGS_AI_ENABLE_TITLE, width=560,
                         modal=True, app_dir=app_dir)

    def build(self):
        wrap = S(560) - 2 * S(SPACE["xl"])
        tk.Label(self.body, text=copy.PRIVACY_DIALOG_TITLE, bg=C["bg.page"],
                 fg=C["text.primary"], font=font_tuple("section"), anchor="w",
                 justify="left", wraplength=wrap, bd=0).pack(fill="x")

        card = tk.Frame(self.body, bg=C["bg.surface"], bd=0, highlightthickness=S(1),
                        highlightbackground=C["border.default"],
                        highlightcolor=C["border.default"])
        card.pack(fill="x", pady=(S(SPACE["s"]), 0))
        for index, (mode_name, sent_what, when_use) in enumerate(copy.PRIVACY_TABLE):
            if index:
                tk.Frame(card, bg=C["border.default"], height=S(1)).pack(fill="x")
            row = tk.Frame(card, bg=C["bg.surface"], bd=0)
            row.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["s"]))
            tk.Label(row, text=mode_name, bg=C["bg.surface"], fg=C["text.primary"],
                     font=font_tuple("bodyStrong"), width=10, anchor="w").pack(side="left")
            tk.Label(row, text=f"{sent_what}（{when_use}）", bg=C["bg.surface"],
                     fg=C["text.secondary"], font=font_tuple("caption"), anchor="w",
                     justify="left", wraplength=wrap - S(120)).pack(
                side="left", fill="x", expand=True)

        tk.Label(self.body, text=copy.PRIVACY_FOOTER, bg=C["bg.page"],
                 fg=C["text.secondary"], font=font_tuple("caption"), anchor="w",
                 justify="left", wraplength=wrap, bd=0).pack(
            fill="x", pady=(S(SPACE["s"]), 0))

        self.ack_check = ttk.Checkbutton(self.body, text=copy.WIZARD_PRIVACY_ACK,
                                         variable=self.ack,
                                         style="Df.Page.TCheckbutton",
                                         command=self._sync_confirm)
        self.ack_check.pack(anchor="w", pady=(S(SPACE["m"]), 0))

        DfButton(self.footer, copy.CANCEL, self.cancel, variant="secondary").pack(side="left")
        self.confirm_button = DfButton(self.footer, copy.CONFIRM, self.confirm,
                                       variant="primary")
        self.confirm_button.pack(side="right")
        self._sync_confirm()

    def initial_focus(self):
        self.ack_check.focus_set()

    def _sync_confirm(self):
        self.confirm_button.set_enabled(bool(self.ack.get()))

    def confirm(self):
        if not self.ack.get():
            return
        self.granted = True
        self.close()

    def cancel(self):
        self.granted = False
        self.close()

    @classmethod
    def ask(cls, master, app_dir=None):
        sheet = cls(master, app_dir=app_dir)
        sheet.wait_window()
        return sheet.granted


# ---------------------------------------------------------------------------
# Settings window
# ---------------------------------------------------------------------------


class SettingsDialog(tk.Toplevel):
    """Three-group settings window (手册 4.4)."""

    def __init__(
        self,
        master,
        config_path: str,
        on_saved=None,
        *,
        app_dir: str | None = None,
        on_reread_all=None,
        on_rerun_wizard=None,
        on_ai_disabled=None,
        quota=None,
        total_files_count: int = 0,
    ):
        super().__init__(master, bg=C["bg.page"])
        self.withdraw()
        self.config_path = config_path
        self.app_dir = app_dir or get_app_dir()
        self.on_saved = on_saved
        self.on_reread_all = on_reread_all
        self.on_rerun_wizard = on_rerun_wizard
        self.on_ai_disabled = on_ai_disabled
        self.quota = quota
        self.total_files_count = max(0, int(total_files_count or 0))

        self._closing = False
        self._jobs: set[str] = set()
        self._active_nav = ""
        self._nav_items: dict[str, _NavItem] = {}
        self._pages: dict[str, tk.Frame] = {}
        self._toggles: list[tuple[tk.Variable, DfToggle]] = []
        self._ai_busy = False
        self._explain_open = False
        self._quota_tracker = quota
        if self._quota_tracker is None:
            try:
                from core.quota import QuotaTracker

                self._quota_tracker = QuotaTracker()
            except Exception:
                self._quota_tracker = None

        cfg = load_config(config_path)
        self._cfg = cfg
        self.var_name_tags = tk.BooleanVar(master=self, value=bool(cfg["search_only_name_tags"]))
        self.var_skip_confirm = tk.BooleanVar(master=self, value=bool(cfg["ai_skip_confirm_under_50"]))
        self.var_tray = tk.BooleanVar(master=self, value=bool(cfg["close_to_tray"]))
        self.var_autostart = tk.BooleanVar(master=self, value=bool(cfg["autostart_enabled"]))
        self.var_cli = tk.StringVar(master=self, value=str(cfg.get("doubao_exe", "")))
        self._save_vars = {
            "search_only_name_tags": self.var_name_tags,
            "ai_skip_confirm_under_50": self.var_skip_confirm,
            "close_to_tray": self.var_tray,
            "autostart_enabled": self.var_autostart,
            "doubao_exe": self.var_cli,
        }
        self._saved_state = self._current_values()
        for variable in self._save_vars.values():
            variable.trace_add("write", self._on_var_change)

        self.title(copy.SETTINGS_WINDOW_TITLE)
        self.resizable(True, True)
        self.protocol("WM_DELETE_WINDOW", self._request_close)
        self.bind("<Escape>", self._on_escape)
        self.bind("<Destroy>", self._on_destroy)

        self._build_layout()
        set_window_size(self, SIZES["settings.width"], SIZES["settings.height"],
                        minimum=(680, 500), center_on=master)
        apply_window_icon(self, self.app_dir)
        self._show_page("general")
        self.update_idletasks()
        self.deiconify()
        self._bring_to_front()

    # -- layout -------------------------------------------------------------

    def _build_layout(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        main = tk.Frame(self, bg=C["bg.page"], bd=0)
        main.grid(row=0, column=0, sticky="nsew")

        nav = tk.Frame(main, bg=C["bg.surface"], width=S(180), bd=0)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        tk.Label(nav, text=copy.NAV_SETTINGS, bg=C["bg.surface"], fg=C["text.tertiary"],
                 font=font_tuple("captionStrong"), anchor="w", bd=0).pack(
            fill="x", padx=S(SPACE["l"]), pady=(S(SPACE["l"]), S(SPACE["s"])))

        for key, label in (
            ("general", copy.SETTINGS_NAV_GENERAL),
            ("ai", copy.SETTINGS_NAV_AI),
            ("maint", copy.SETTINGS_NAV_MAINT),
        ):
            item = _NavItem(nav, label, lambda name=key: self._select_nav(name))
            item.pack(fill="x", pady=(0, S(2)))
            self._nav_items[key] = item

        tk.Frame(main, bg=C["border.default"], width=S(1), bd=0).pack(side="left", fill="y")

        right = tk.Frame(main, bg=C["bg.surface"], bd=0)
        right.pack(side="left", fill="both", expand=True)
        self.scroll = DfScrollFrame(right)
        self.scroll.pack(fill="both", expand=True)

        self.page_general = tk.Frame(self.scroll.content, bg=C["bg.surface"], bd=0)
        self.page_ai = tk.Frame(self.scroll.content, bg=C["bg.surface"], bd=0)
        self.page_maint = tk.Frame(self.scroll.content, bg=C["bg.surface"], bd=0)
        self._pages = {"general": self.page_general, "ai": self.page_ai,
                       "maint": self.page_maint}

        self._build_general_page(self.page_general)
        self._build_ai_page(self.page_ai)
        self._build_maint_page(self.page_maint)

        self.save_bar = tk.Frame(self, bg=C["bg.subtle"], bd=0)
        self.save_bar.grid(row=1, column=0, sticky="ew")
        tk.Frame(self.save_bar, bg=C["border.default"], height=S(1)).pack(fill="x")
        bar_row = tk.Frame(self.save_bar, bg=C["bg.subtle"], bd=0)
        bar_row.pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["s"]))
        tk.Label(bar_row, text=copy.SETTINGS_UNSAVED_BAR, bg=C["bg.subtle"],
                 fg=C["text.secondary"], font=font_tuple("bodyStrong"), anchor="w",
                 bd=0).pack(side="left")
        DfButton(bar_row, copy.SETTINGS_SAVE_BTN, self._save_clicked, variant="primary",
                 background=C["bg.subtle"]).pack(side="right")
        DfButton(bar_row, copy.SETTINGS_DISCARD, self._discard, variant="secondary",
                 background=C["bg.subtle"]).pack(side="right", padx=(0, S(SPACE["s"])))
        self.save_bar.grid_remove()

    # -- card helpers -------------------------------------------------------

    def _card(self, page, *, first=False, danger=False):
        background = C["danger.soft"] if danger else C["bg.surface"]
        edge = C["danger.border"] if danger else C["border.default"]
        card = tk.Frame(page, bg=background, bd=0, highlightthickness=S(1),
                        highlightbackground=edge, highlightcolor=edge)
        card.pack(fill="x", pady=(0 if first else S(SPACE["m"]), 0))
        inner = tk.Frame(card, bg=background, bd=0)
        inner.pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["l"]))
        return inner, background

    def _card_title(self, inner, background, text, *, badge=False, tip_key=None):
        header = tk.Frame(inner, bg=background, bd=0)
        header.pack(fill="x")
        tk.Label(header, text=text, bg=background, fg=C["text.primary"],
                 font=font_tuple("section"), anchor="w", bd=0).pack(side="left")
        if badge:
            DfStatusPill(header, text=copy.SETTINGS_BADGE_IMMEDIATE, token="info").pack(
                side="left", padx=(S(SPACE["s"]), 0))
        if tip_key:
            DfHelpTip(header, tip_key).pack(side="left", padx=(S(SPACE["s"]), 0))
        return header

    def _row(self, inner, background, *, pady=(0, S(SPACE["s"]))):
        row = tk.Frame(inner, bg=background, bd=0)
        row.pack(fill="x", pady=pady)
        return row

    def _text_stack(self, row, background, title=None, desc=None):
        stack = tk.Frame(row, bg=background, bd=0)
        stack.pack(side="left", fill="x", expand=True, padx=(0, S(SPACE["m"])))
        if title:
            tk.Label(stack, text=title, bg=background, fg=C["text.primary"],
                     font=font_tuple("body"), anchor="w", justify="left",
                     wraplength=_wrap(), bd=0).pack(fill="x")
        if desc:
            tk.Label(stack, text=desc, bg=background, fg=C["text.secondary"],
                     font=font_tuple("caption"), anchor="w", justify="left",
                     wraplength=_wrap(), bd=0).pack(
                fill="x", pady=(S(2) if title else 0, 0))
        return stack

    def _toggle_row(self, inner, background, text, variable, *, hint=None,
                    pady=(0, S(SPACE["s"]))):
        row = self._row(inner, background, pady=pady)
        self._text_stack(row, background, text, hint)
        toggle = DfToggle(row, value=bool(variable.get()),
                          command=lambda value, var=variable: var.set(value))
        toggle.pack(side="right", anchor="n", padx=(S(SPACE["m"]), 0))
        self._toggles.append((variable, toggle))
        return toggle

    # -- page 1: general ----------------------------------------------------

    def _build_general_page(self, page):
        inner, background = self._card(page, first=True)
        self._card_title(inner, background, copy.SETTINGS_CARD_SAVE)
        self._toggle_row(inner, background, copy.SETTINGS_SEARCH_DEFAULT_NAME_TAGS,
                         self.var_name_tags)
        self._toggle_row(inner, background, copy.SETTINGS_SKIP_CONFIRM_50,
                         self.var_skip_confirm)
        self._toggle_row(inner, background, copy.SETTINGS_TRAY_MINIMIZE, self.var_tray,
                         hint=copy.SETTINGS_TRAY_HINT_NOTE)
        self._toggle_row(inner, background, copy.SETTINGS_AUTOSTART, self.var_autostart,
                         pady=(S(SPACE["s"]), 0))

        inner, background = self._card(page)
        self._card_title(inner, background, copy.SETTINGS_CARD_IMMEDIATE, badge=True)

        row = self._row(inner, background, pady=(S(SPACE["s"]), S(SPACE["s"])))
        self._text_stack(row, background, desc=copy.TASKBAR_SETTINGS_HINT)
        DfButton(row, copy.SETTINGS_TASKBAR_PIN, self._open_taskbar_settings, size="sm",
                 background=background).pack(side="right", anchor="n")

        row = self._row(inner, background, pady=(0, S(SPACE["m"])))
        self.shortcut_button = DfButton(row, copy.SETTINGS_DESKTOP_SHORTCUT,
                                        self._create_shortcut, size="sm",
                                        background=background)
        self.shortcut_button.pack(side="left")

        row = self._row(inner, background, pady=(0, S(SPACE["xs"])))
        self._text_stack(row, background, copy.SETTINGS_CONTEXT_MENU_DESC)
        row = self._row(inner, background, pady=(0, 0))
        self.registry_buttons = []
        for install, label in ((True, copy.SETTINGS_CONTEXT_MENU_ADD),
                               (False, copy.SETTINGS_CONTEXT_MENU_REMOVE)):
            button = DfButton(row, label,
                              lambda mode=install: self._run_context_menu(mode),
                              size="sm", background=background)
            button.pack(side="left", padx=(0, S(SPACE["s"])))
            self.registry_buttons.append(button)

    # -- page 2: AI ---------------------------------------------------------

    def _build_ai_page(self, page):
        inner, background = self._card(page, first=True)
        self._card_title(inner, background, copy.SETTINGS_CARD_IMMEDIATE, badge=True)
        row = self._row(inner, background, pady=(S(SPACE["s"]), 0))
        self._text_stack(row, background, copy.SETTINGS_AI_SWITCH_LABEL,
                         copy.SETTINGS_CONSENT_HINT)
        self.ai_toggle = DfToggle(row, value=bool(self._cfg.get("ai_consent_granted", False)),
                                  command=self._on_ai_switch)
        self.ai_toggle.pack(side="right", anchor="n", padx=(S(SPACE["m"]), 0))

        inner, background = self._card(page)
        header = self._card_title(inner, background, copy.SETTINGS_NAV_AI,
                                  tip_key="ai_engine")
        self.check_button = DfButton(header, _EXTRA_COPY["check_status"],
                                     self._check_ai_status, variant="secondary",
                                     size="sm", background=background)
        self.check_button.pack(side="right")

        self.ai_card = None
        self.ai_status_label = None
        holder = tk.Frame(inner, bg=background, bd=0)
        holder.pack(fill="x", pady=(S(SPACE["s"]), 0))
        self._build_ai_connect_card(holder, background)

        self.explain_button = DfButton(inner, copy.WIZARD_WHY_ENGINE_TOGGLE,
                                       self._toggle_explain, variant="link", size="sm",
                                       background=background)
        self.explain_button.pack(anchor="w", pady=(S(SPACE["m"]), 0))
        self.explain_box = tk.Frame(inner, bg=background, bd=0)
        self._build_explanation(self.explain_box, background)

        inner, background = self._card(page)
        self._card_title(inner, background, _EXTRA_COPY["quota_title"])
        tk.Label(inner, text=copy.SETTINGS_AI_QUOTA_LABEL_FMT.format(
            count=self._today_calls()), bg=background, fg=C["text.primary"],
            font=font_tuple("bodyStrong"), anchor="w", justify="left",
            wraplength=_wrap(), bd=0).pack(fill="x", pady=(S(SPACE["s"]), 0))
        tk.Label(inner, text=copy.SETTINGS_AI_CLAIM_DESC, bg=background,
                 fg=C["text.secondary"], font=font_tuple("caption"), anchor="w",
                 justify="left", wraplength=_wrap(), bd=0).pack(
            fill="x", pady=(S(SPACE["s"]), 0))
        tk.Label(inner, text=copy.SETTINGS_AI_RATE_NOTE, bg=background,
                 fg=C["text.tertiary"], font=font_tuple("caption"), anchor="w",
                 justify="left", wraplength=_wrap(), bd=0).pack(
            fill="x", pady=(S(SPACE["xs"]), 0))

    def _build_ai_connect_card(self, holder, background):
        """Embed the shared AI connect card; degrade gracefully if unavailable."""
        try:
            from ui.ai_connect_card import DfAIConnectCard
        except Exception:
            DfAIConnectCard = None

        if DfAIConnectCard is not None:
            try:
                self.ai_card = DfAIConnectCard(
                    holder,
                    self.config_path,
                    app_dir=self.app_dir,
                    show_skip=False,
                    auto_check=False,
                    on_connected=self._on_ai_connected,
                )
            except Exception:
                self.ai_card = None
                for child in holder.winfo_children():
                    child.destroy()
            else:
                self.ai_card.pack(fill="x")
                return

        self.ai_status_label = tk.Label(holder, text=self._ai_status_text(),
                                        bg=background, fg=C["text.primary"],
                                        font=font_tuple("body"), anchor="w",
                                        justify="left", wraplength=_wrap(), bd=0)
        self.ai_status_label.pack(fill="x")

    def _build_explanation(self, box, background):
        tk.Label(box, text=copy.ENGINE_EXPLAIN_LEAD, bg=background,
                 fg=C["text.secondary"], font=font_tuple("caption"), anchor="w",
                 justify="left", wraplength=_wrap(), bd=0).pack(
            fill="x", pady=(S(SPACE["s"]), S(SPACE["xs"])))
        for line in copy.ENGINE_EXPLAIN_BULLETS:
            tk.Label(box, text="· " + line, bg=background, fg=C["text.secondary"],
                     font=font_tuple("caption"), anchor="w", justify="left",
                     wraplength=_wrap(), bd=0).pack(fill="x", pady=S(1))

    def _toggle_explain(self):
        self._explain_open = not self._explain_open
        if self._explain_open:
            self.explain_box.pack(fill="x", pady=(S(SPACE["xs"]), 0))
            self.explain_button.set_text(copy.WIZARD_WHY_ENGINE_OPEN)
        else:
            self.explain_box.pack_forget()
            self.explain_button.set_text(copy.WIZARD_WHY_ENGINE_TOGGLE)

    # -- page 3: maintenance ------------------------------------------------

    def _build_maint_page(self, page):
        inner, background = self._card(page, first=True)
        self._card_title(inner, background, copy.SETTINGS_CARD_SAVE)
        self.advanced_button = DfButton(inner, copy.SETTINGS_ADVANCED_TOGGLE,
                                        self._toggle_advanced, variant="link", size="sm",
                                        background=background)
        self.advanced_button.pack(anchor="w", pady=(S(SPACE["s"]), 0))
        self.advanced_box = tk.Frame(inner, bg=background, bd=0)
        tk.Label(self.advanced_box, text=copy.SETTINGS_ENGINE_PATH_LABEL,
                 bg=background, fg=C["text.primary"], font=font_tuple("body"),
                 anchor="w", justify="left", wraplength=_wrap(), bd=0).pack(fill="x")
        tk.Label(self.advanced_box, text=copy.SETTINGS_ENGINE_PATH_HINT,
                 bg=background, fg=C["text.secondary"], font=font_tuple("caption"),
                 anchor="w", justify="left", wraplength=_wrap(), bd=0).pack(
            fill="x", pady=(S(2), S(SPACE["xs"])))
        self.engine_entry = ttk.Entry(self.advanced_box, style="Df.TEntry",
                                      textvariable=self.var_cli)
        self.engine_entry.pack(fill="x")

        inner, background = self._card(page)
        self._card_title(inner, background, copy.SETTINGS_CARD_IMMEDIATE, badge=True)

        row = self._row(inner, background, pady=(S(SPACE["s"]), S(SPACE["m"])))
        self._text_stack(row, background, copy.SETTINGS_RERUN_WIZARD,
                         copy.SETTINGS_RERUN_WIZARD_DESC)
        self.wizard_button = DfButton(row, copy.SETTINGS_RERUN_WIZARD,
                                      self._rerun_wizard, size="sm",
                                      background=background)
        self.wizard_button.pack(side="right", anchor="n")
        self.wizard_button.set_enabled(callable(self.on_rerun_wizard))

        row = self._row(inner, background, pady=(0, S(SPACE["s"])))
        self._text_stack(row, background, copy.SETTINGS_RESET_TOOL_TITLE,
                         copy.SETTINGS_RESET_TOOL_DESC)
        DfButton(row, copy.SETTINGS_OPEN_TOOL_FOLDER, self._open_tool_folder,
                 variant="secondary", size="sm", background=background).pack(
            side="right", anchor="n")

        inner, background = self._card(page, danger=True)
        self._card_title(inner, background, copy.SETTINGS_CARD_DANGER)
        tk.Label(inner, text=copy.REREAD_ALL_TITLE, bg=background,
                 fg=C["text.primary"], font=font_tuple("bodyStrong"), anchor="w",
                 bd=0).pack(fill="x", pady=(S(SPACE["s"]), 0))
        tk.Label(inner, text=copy.SETTINGS_REREAD_ALL_DESC, bg=background,
                 fg=C["text.secondary"], font=font_tuple("caption"), anchor="w",
                 justify="left", wraplength=_wrap(), bd=0).pack(
            fill="x", pady=(S(2), S(SPACE["s"])))
        self.reread_button = DfButton(inner, copy.REREAD_ALL_TITLE,
                                      self._confirm_reread_all, variant="danger",
                                      background=background)
        self.reread_button.pack(anchor="w")
        self.reread_button.set_enabled(callable(self.on_reread_all))

        inner, background = self._card(page)
        self._card_title(inner, background, copy.SETTINGS_ABOUT)
        tk.Label(inner, text=copy.SETTINGS_VERSION_FMT.format(version=copy.APP_VERSION_V3),
                 bg=background, fg=C["text.primary"], font=font_tuple("bodyStrong"),
                 anchor="w", bd=0).pack(fill="x", pady=(S(SPACE["s"]), 0))
        tk.Label(inner, text=copy.SETTINGS_CREDITS, bg=background,
                 fg=C["text.secondary"], font=font_tuple("caption"), anchor="w",
                 justify="left", bd=0).pack(
            fill="x", pady=(S(SPACE["xs"]), 0))
        DfButton(inner, copy.ABOUT_OPEN_GITHUB, self._open_github, variant="link",
                 size="sm", background=background).pack(anchor="w",
                                                      pady=(S(SPACE["xs"]), 0))

    def _toggle_advanced(self):
        self._explain_advanced = not getattr(self, "_explain_advanced", False)
        if self._explain_advanced:
            self.advanced_box.pack(fill="x", pady=(S(SPACE["s"]), 0))
            self.advanced_button.set_text(copy.SETTINGS_ADVANCED_OPEN)
        else:
            self.advanced_box.pack_forget()
            self.advanced_button.set_text(copy.SETTINGS_ADVANCED_TOGGLE)

    # -- navigation & dirty state -------------------------------------------

    def _select_nav(self, key):
        if key == self._active_nav or self._closing:
            return
        if self._is_dirty():
            choice = _UnsavedSheet.ask(self, app_dir=self.app_dir)
            if choice == "cancel":
                return
            if choice == "save":
                if not self._save():
                    return
            else:
                self._discard()
        self._show_page(key)

    def _show_page(self, key):
        self._active_nav = key
        for name, frame in self._pages.items():
            if name == key:
                frame.pack(fill="x", padx=S(SPACE["xl"]), pady=S(SPACE["xl"]))
            else:
                frame.pack_forget()
        for name, item in self._nav_items.items():
            item.set_active(name == key)
        self.scroll.canvas.yview_moveto(0)
        self.scroll._update_region()

    def _current_values(self):
        return {key: variable.get() for key, variable in self._save_vars.items()}

    def _is_dirty(self):
        return any(variable.get() != self._saved_state[key]
                   for key, variable in self._save_vars.items())

    def _on_var_change(self, *_):
        self._sync_dirty()

    def _sync_dirty(self):
        if self._closing or not hasattr(self, "save_bar"):
            return
        if self._is_dirty():
            if not self.save_bar.winfo_manager():
                self.save_bar.grid()
        elif self.save_bar.winfo_manager():
            self.save_bar.grid_remove()

    def _discard(self):
        for key, variable in self._save_vars.items():
            variable.set(self._saved_state[key])
        for variable, toggle in self._toggles:
            toggle.value = bool(variable.get())
            toggle.redraw()
        self._sync_dirty()

    # -- saving -------------------------------------------------------------

    def _save_clicked(self):
        self._save()

    def _save(self, *, announce=True) -> bool:
        cfg = load_config(self.config_path)
        requested = bool(self.var_autostart.get())
        autostart_error = ""
        try:
            from core.autostart import is_autostart_enabled, set_autostart

            registered = (is_autostart_enabled(self.app_dir) if requested
                          else is_autostart_enabled())
            if requested != registered and not set_autostart(requested, self.app_dir):
                raise OSError(copy.STARTUP_UPDATE_REJECTED)
        except Exception as exc:
            autostart_error = str(exc)

        cfg.update(
            doubao_exe=self.var_cli.get().strip(),
            close_to_tray=bool(self.var_tray.get()),
            search_only_name_tags=bool(self.var_name_tags.get()),
            ai_skip_confirm_under_50=bool(self.var_skip_confirm.get()),
            config_version=2,
        )
        if not autostart_error:
            cfg["autostart_enabled"] = requested
        try:
            save_config(self.config_path, cfg)
        except OSError as exc:
            owned_message(self, messagebox.showerror, copy.SETTINGS_SAVE_ERROR, str(exc))
            return False

        self._saved_state = self._current_values()
        self._cfg.update(doubao_exe=cfg["doubao_exe"],
                         close_to_tray=cfg["close_to_tray"],
                         search_only_name_tags=cfg["search_only_name_tags"],
                         ai_skip_confirm_under_50=cfg["ai_skip_confirm_under_50"])
        if self.ai_status_label is not None:
            self.ai_status_label.configure(text=self._ai_status_text())
        if autostart_error:
            self._saved_state["autostart_enabled"] = bool(cfg.get("autostart_enabled", requested))
            self.var_autostart.set(self._saved_state["autostart_enabled"])
            owned_message(self, messagebox.showwarning, copy.STARTUP_UPDATE_ERROR,
                          autostart_error)
        self._sync_dirty()
        self._notify_saved()
        if announce:
            self._toast(copy.SETTINGS_SAVED_TOAST)
        return True

    def _notify_saved(self):
        if callable(self.on_saved):
            try:
                self.on_saved()
            except Exception:
                pass

    # -- immediate: AI master switch ---------------------------------------

    def _reset_ai_toggle(self):
        self.ai_toggle.value = bool(load_config(self.config_path)["ai_consent_granted"])
        self.ai_toggle.redraw()

    def _write_consent(self, granted) -> bool:
        config = load_config(self.config_path)
        config["ai_consent_granted"] = bool(granted)
        config["config_version"] = 2
        try:
            save_config(self.config_path, config)
        except OSError as exc:
            owned_message(self, messagebox.showerror, copy.SETTINGS_SAVE_ERROR, str(exc))
            return False
        self._cfg["ai_consent_granted"] = bool(granted)
        return True

    def _on_ai_switch(self, value):
        if self._ai_busy:
            self._reset_ai_toggle()
            return
        self._ai_busy = True
        try:
            if value:
                granted = _AIConsentSheet.ask(self, app_dir=self.app_dir)
                if not granted:
                    self._reset_ai_toggle()
                    return
                if self._write_consent(True):
                    self.ai_toggle.value = True
                    self.ai_toggle.redraw()
                    self._notify_saved()
                else:
                    self._reset_ai_toggle()
                return
            sheet = DfConfirmSheet(
                self, copy.SETTINGS_AI_DISABLE_TITLE, copy.SETTINGS_AI_DISABLE_MSG,
                confirm_text=copy.CONFIRM, confirm_variant="danger",
                app_dir=self.app_dir,
            )
            sheet.wait_window()
            if not sheet.result:
                self._reset_ai_toggle()
                return
            if not self._write_consent(False):
                self._reset_ai_toggle()
                return
            self.ai_toggle.value = False
            self.ai_toggle.redraw()
            if callable(self.on_ai_disabled):
                try:
                    self.on_ai_disabled()
                except Exception:
                    pass
            self._notify_saved()
        finally:
            self._ai_busy = False

    def _ai_status_text(self):
        configured = str(self._cfg.get("doubao_exe", "") or "").strip()
        path = os.path.normpath(os.path.expandvars(configured)) if configured else ""
        ready = bool(path) and path.lower().endswith((".exe", ".cmd", ".bat")) and os.path.isfile(path)
        return copy.ENGINE_CONFIGURED if ready else copy.ENGINE_NOT_CONFIGURED

    def _check_ai_status(self):
        card = self.ai_card
        for name in ("check_status", "check", "refresh", "refresh_status",
                     "start_check"):
            method = getattr(card, name, None) if card is not None else None
            if callable(method):
                try:
                    method()
                    return
                except Exception:
                    break
        text = self._ai_status_text()
        if self.ai_status_label is not None:
            self.ai_status_label.configure(text=text)
        self._toast(text)

    def _on_ai_connected(self, *_):
        self._notify_saved()

    # -- immediate: general system integrations ----------------------------

    def _open_taskbar_settings(self):
        try:
            from ui.app_icon import open_windows_tray_settings

            if open_windows_tray_settings() is False:
                raise OSError(copy.TASKBAR_SETTINGS_REJECTED)
        except Exception as exc:
            owned_message(self, messagebox.showwarning, copy.TASKBAR_SETTINGS_ERROR,
                          copy.TASKBAR_SETTINGS_FALLBACK.format(exc=exc))
        else:
            self._toast(copy.TASKBAR_SETTINGS_HINT)

    def _create_shortcut(self):
        self.shortcut_button.set_enabled(False)

        def work():
            from ui.app_icon import create_desktop_shortcut

            return create_desktop_shortcut(self.app_dir)

        def done(path, error):
            self.shortcut_button.set_enabled(True)
            if error:
                owned_message(self, messagebox.showerror, copy.DESKTOP_SHORTCUT_ERROR,
                              str(error))
                return
            owned_message(self, messagebox.showinfo, copy.DESKTOP_SHORTCUT_CREATED,
                          copy.DESKTOP_SHORTCUT_HINT.format(path=path))

        self._run_background(work, done)

    def _run_context_menu(self, install):
        for button in self.registry_buttons:
            button.set_enabled(False)
        script = "install_context_menu.ps1" if install else "uninstall_context_menu.ps1"
        path = os.path.join(self.app_dir, "scripts", script)

        def _decode_ps_output(raw: bytes) -> str:
            if not raw:
                return ""
            for enc in ("utf-8-sig", "utf-8", "mbcs", "gbk"):
                try:
                    return raw.decode(enc)
                except (UnicodeDecodeError, LookupError):
                    continue
            return raw.decode("utf-8", errors="replace")

        def work():
            if not os.path.isfile(path):
                raise FileNotFoundError(copy.SETUP_CONTEXT_MENU_MISSING)
            completed = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", path],
                capture_output=True, timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if completed.returncode:
                stderr_txt = _decode_ps_output(completed.stderr or b"").strip()
                stdout_txt = _decode_ps_output(completed.stdout or b"").strip()
                detail = (stderr_txt or stdout_txt)[-260:]
                raise RuntimeError(
                    detail or copy.SETUP_INSTALLER_EXIT_CODE.format(
                        returncode=completed.returncode))
            return ""

        def done(_value, error):
            for button in self.registry_buttons:
                button.set_enabled(True)
            if error:
                owned_message(self, messagebox.showerror, copy.CONTEXT_MENU_TITLE,
                              str(error))
                return
            self._toast(copy.CONTEXT_MENU_ADDED if install else copy.CONTEXT_MENU_REMOVED)

        self._run_background(work, done)

    # -- maintenance actions ------------------------------------------------

    def _rerun_wizard(self):
        if not callable(self.on_rerun_wizard):
            return
        if not self._guard_close():
            return
        callback = self.on_rerun_wizard
        self.close()
        try:
            callback()
        except Exception:
            pass

    def _open_tool_folder(self):
        try:
            if not hasattr(os, "startfile"):
                raise OSError(copy.DESKTOP_SHORTCUT_WINDOWS_ONLY)
            os.startfile(self.app_dir)
        except Exception as exc:
            owned_message(self, messagebox.showerror, copy.ACTION_ERROR,
                          copy.SETTINGS_OPEN_FOLDER_ERROR.format(exc=exc))

    def _confirm_reread_all(self):
        if not callable(self.on_reread_all):
            return
        count = self.total_files_count
        sheet = DfConfirmSheet(
            self,
            copy.REREAD_ALL_TITLE,
            "\n".join((
                copy.REREAD_ALL_COUNT_FMT.format(count=count),
                copy.SETTINGS_REREAD_ALL_ESTIMATE_FMT.format(count=count),
                copy.SETTINGS_AI_QUOTA_LABEL_FMT.format(count=self._today_calls()),
            )),
            warning="\n".join((copy.REREAD_ALL_NOTE, copy.SETTINGS_AI_RATE_NOTE)),
            confirm_text=copy.SETTINGS_REREAD_ALL_CONFIRM_BTN,
            confirm_variant="danger",
            app_dir=self.app_dir,
        )
        sheet.wait_window()
        if not sheet.result:
            return
        try:
            self.on_reread_all()
        except Exception as exc:
            owned_message(self, messagebox.showerror, copy.ACTION_ERROR, str(exc))

    def _open_github(self):
        if not webbrowser.open("https://github.com/eliopi614/DocFinder"):
            owned_message(self, messagebox.showwarning, copy.BROWSER_ERROR,
                          copy.GITHUB_FALLBACK)

    # -- quota --------------------------------------------------------------

    def _today_calls(self) -> int:
        tracker = self._quota_tracker
        if tracker is None:
            return 0
        try:
            today = tracker.today()
            calls = today.get("calls", 0) if isinstance(today, dict) else 0
            return max(0, int(calls))
        except Exception:
            return 0

    # -- async helpers ------------------------------------------------------

    def _schedule(self, delay, callback):
        holder = {}

        def run():
            self._jobs.discard(holder.get("id"))
            if not self._closing:
                callback()

        holder["id"] = self.after(delay, run)
        self._jobs.add(holder["id"])
        return holder["id"]

    def _run_background(self, work, done):
        """Run ``work`` off-thread, then call ``done(value, error)`` on the UI thread."""
        if self._closing:
            return
        box = queue.SimpleQueue()

        def runner():
            try:
                box.put((True, work()))
            except Exception as exc:
                box.put((False, exc))

        threading.Thread(target=runner, daemon=True).start()

        def poll():
            if self._closing:
                return
            try:
                ok, value = box.get_nowait()
            except queue.Empty:
                self._schedule(75, poll)
                return
            if ok:
                done(value, None)
            else:
                done(None, value)

        self._schedule(75, poll)

    def _toast(self, text):
        if self._closing:
            return
        try:
            DfToast.show(self, text)
        except tk.TclError:
            pass

    # -- window lifecycle ---------------------------------------------------

    def _bring_to_front(self):
        try:
            self.attributes("-topmost", True)
        except tk.TclError:
            return
        self.lift()
        self.focus_set()

        def lower():
            try:
                self.attributes("-topmost", False)
            except tk.TclError:
                pass

        self._schedule(200, lower)

    def _on_escape(self, event=None):
        self._request_close()
        return "break"

    def _guard_close(self) -> bool:
        """Resolve unsaved edits before closing; False means stay open."""
        if self._closing:
            return False
        if not self._is_dirty():
            return True
        choice = _UnsavedSheet.ask(self, app_dir=self.app_dir)
        if choice == "cancel":
            return False
        if choice == "save":
            return self._save(announce=False)
        self._discard()
        return True

    def _request_close(self):
        if self._closing:
            return
        if not self._guard_close():
            return
        self.close()

    def close(self):
        if self._closing:
            return
        self._closing = True
        for job in tuple(self._jobs):
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        self._jobs.clear()
        try:
            self.destroy()
        except tk.TclError:
            pass

    def _on_destroy(self, event):
        if event.widget is not self:
            return
        self._closing = True
        if self.ai_card is not None:
            try:
                self.ai_card.cancel_active()
            except Exception:
                pass
        for job in tuple(self._jobs):
            try:
                self.after_cancel(job)
            except tk.TclError:
                pass
        self._jobs.clear()

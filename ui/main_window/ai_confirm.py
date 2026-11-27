"""Auxiliary dialogs for V3.0 main window:
- AIConfirmDialog (4.1.6): strictly consumes ``AIPlan`` and ``apply_threshold_choice``.
- CheckedListDialog (4.1.4): view/uncheck items when selection exceeds 300 visible rows.
- AIPrivacyDialog (2.2 / 2.3): standard AI engine & privacy table sheet.
"""

from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk
from typing import Callable, Iterable, Mapping

from ui import copy_text as copy
from ui.kit.dialogs import DfDialog
from ui.kit.feedback import DfBanner
from ui.kit.scroll import DfScrollFrame
from ui.kit.widgets import DfButton, DfCard
from ui.theme import COLORS as C, S, SIZES, SPACE, font_tuple
from ui.viewmodels.ai_planner import AIPlan, apply_threshold_choice


class AIConfirmDialog(DfDialog):
    """Confirmation dialog for AI organization plans (handbook section 4.1.6)."""

    def __init__(
        self,
        master,
        plan: AIPlan,
        *,
        today_calls: int = 0,
        on_open_credits: Callable[[], None] | None = None,
        app_dir: str | None = None,
    ):
        self.plan = plan
        self.today_calls = max(0, int(today_calls))
        self.on_open_credits = on_open_credits
        self.confirmed_plan: AIPlan | None = None
        self.remember_skip_var = tk.BooleanVar(master=master, value=False)
        self.threshold_var = tk.StringVar(master=master, value="top_500")
        self._list_open = False

        total_input = (
            plan.total_to_send
            + len(plan.skipped_empty)
            + len(plan.skipped_already_fine)
            + len(plan.skipped_reading)
            + len(plan.pending_deep_read)
        )
        title = copy.AI_CONFIRM_TITLE_FMT.format(count=max(total_input, plan.total_to_send))
        super().__init__(master, title, width=540, modal=True, app_dir=app_dir)

    def _effective_plan(self) -> AIPlan:
        if self.plan.exceeds_fine_threshold:
            return apply_threshold_choice(self.plan, self.threshold_var.get())
        return self.plan

    def _all_send_paths(self, plan: AIPlan) -> tuple[str, ...]:
        return (
            *plan.coarse_items,
            *plan.retry_coarse_items,
            *plan.fine_items,
            *plan.retry_fine_items,
            *plan.direct_items,
        )

    def build(self):
        wrap = S(540) - 2 * S(SPACE["xl"])

        tk.Label(
            self.body, text=copy.AI_CONFIRM_LEAD, bg=C["bg.page"], fg=C["text.primary"],
            font=font_tuple("bodyStrong"), anchor="w", justify="left", bd=0,
        ).pack(fill="x")

        self.summary_box = DfCard(self.body)
        self.summary_box.pack(fill="x", pady=(S(SPACE["s"]), 0))
        self.summary_inner = tk.Frame(self.summary_box, bg=C["bg.surface"], bd=0)
        self.summary_inner.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["s"]))

        self.threshold_frame = None
        if self.plan.exceeds_fine_threshold:
            self.threshold_frame = DfCard(self.body)
            self.threshold_frame.pack(fill="x", pady=(S(SPACE["s"]), 0))
            t_inner = tk.Frame(self.threshold_frame, bg=C["bg.surface"], bd=0)
            t_inner.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["s"]))
            tk.Label(
                t_inner, text=copy.AI_CONFIRM_OVER_500_TITLE, bg=C["bg.surface"],
                fg=C["text.primary"], font=font_tuple("bodyStrong"), anchor="w",
            ).pack(fill="x", pady=(0, S(SPACE["xs"])))
            for val, text in (
                ("top_500", copy.AI_CONFIRM_OVER_500_TOP),
                ("all_coarse", copy.AI_CONFIRM_OVER_500_COARSE),
            ):
                ttk.Radiobutton(
                    t_inner, text=text, value=val, variable=self.threshold_var,
                    style="Df.TRadiobutton", command=self._refresh_plan_summary,
                ).pack(anchor="w", pady=S(2))

        warning_text = copy.AI_CONFIRM_CLOUD_WARNING.format(calls=self.today_calls)
        if self.plan.requested_mode == "direct":
            warning_text = copy.AI_CONFIRM_DEEP_EXTRA + "\n" + warning_text
        if self.plan.duplicate_group_count:
            warning_text += "\n" + copy.AI_CONFIRM_SAME_COPY_NOTE.format(
                count=self.plan.duplicate_group_count
            )
        actions = [(copy.CLAIM_DAILY_AI, self._open_credits)] if self.on_open_credits else None
        self.banner = DfBanner(self.body, warning_text, kind="warning", actions=actions)
        self.banner.pack(fill="x", pady=(S(SPACE["m"]), 0))

        self.list_toggle = DfButton(
            self.body, "", self._toggle_list, variant="link", size="sm",
        )
        self.list_toggle.pack(anchor="w", pady=(S(SPACE["s"]), 0))
        self.list_frame = DfScrollFrame(self.body)
        self.list_frame.configure(height=S(120))
        self.list_frame.pack_propagate(False)

        self.remember_check = None
        if self.plan.allow_remember_skip_confirm:
            self.remember_check = ttk.Checkbutton(
                self.body, text=copy.AI_CONFIRM_SKIP_REMEMBER,
                variable=self.remember_skip_var, style="Df.Page.TCheckbutton",
            )
            self.remember_check.pack(anchor="w", pady=(S(SPACE["s"]), 0))

        self.cancel_button = DfButton(self.footer, copy.CANCEL, self.cancel, variant="secondary")
        self.cancel_button.pack(side="left")
        self.confirm_button = DfButton(self.footer, "", self.confirm, variant="primary")
        self.confirm_button.pack(side="right")

        self._wrap = wrap
        self._refresh_plan_summary()

    def initial_focus(self):
        self.cancel_button.focus_set()

    def _open_credits(self):
        if self.on_open_credits:
            self.on_open_credits()

    def _refresh_plan_summary(self):
        plan = self._effective_plan()
        for child in self.summary_inner.winfo_children():
            child.destroy()

        lines: list[str] = []
        coarse_n = len(plan.coarse_items) + len(plan.retry_coarse_items)
        fine_n = len(plan.fine_items) + len(plan.retry_fine_items)
        direct_n = len(plan.direct_items)
        if coarse_n:
            lines.append(copy.AI_CONFIRM_BUCKET_COARSE_FMT.format(count=coarse_n))
        if fine_n:
            lines.append(copy.AI_CONFIRM_BUCKET_FINE_FMT.format(count=fine_n))
        if direct_n:
            lines.append(copy.AI_CONFIRM_BUCKET_DIRECT_FMT.format(count=direct_n))

        skip_parts = []
        if plan.skipped_empty:
            skip_parts.append(copy.AI_CONFIRM_SKIP_EMPTY_FMT.format(count=len(plan.skipped_empty)))
        if plan.skipped_already_fine:
            skip_parts.append(copy.AI_CONFIRM_SKIP_FINE_FMT.format(count=len(plan.skipped_already_fine)))
        if plan.skipped_reading:
            skip_parts.append(copy.AI_CONFIRM_SKIP_READING_FMT.format(count=len(plan.skipped_reading)))
        skip_total = len(plan.skipped_empty) + len(plan.skipped_already_fine) + len(plan.skipped_reading)
        if skip_total:
            lines.append(copy.AI_CONFIRM_BUCKET_SKIP_FMT.format(count=skip_total, detail="，".join(skip_parts)))
        if plan.pending_deep_read:
            lines.append(copy.AI_CONFIRM_BUCKET_PENDING_DEEP_FMT.format(count=len(plan.pending_deep_read)))
        if not lines:
            lines.append(copy.AI_CONFIRM_NOTHING_TO_SEND)

        for line in lines:
            tk.Label(
                self.summary_inner, text=line, bg=C["bg.surface"], fg=C["text.primary"],
                font=font_tuple("body"), anchor="w", justify="left",
                wraplength=self._wrap - S(SPACE["xl"]), bd=0,
            ).pack(fill="x", pady=S(2))

        send_paths = self._all_send_paths(plan)
        arrow = "▾ " if self._list_open else "▸ "
        self.list_toggle.set_text(arrow + copy.CONFIRM_VIEW_ITEMS.format(items_count=len(send_paths)))
        for child in self.list_frame.content.winfo_children():
            child.destroy()
        for path in send_paths[:200]:
            tk.Label(
                self.list_frame.content, text=path, bg=C["bg.surface"], fg=C["text.secondary"],
                font=font_tuple("caption"), anchor="w", justify="left",
                wraplength=self._wrap - S(SPACE["xl"]), bd=0,
            ).pack(fill="x", padx=S(SPACE["s"]), pady=1)
        if len(send_paths) > 200:
            tk.Label(
                self.list_frame.content,
                text=copy.DELETE_MORE_FILES_FMT.format(count=len(send_paths) - 200),
                bg=C["bg.surface"], fg=C["text.tertiary"], font=font_tuple("captionStrong"), anchor="w",
            ).pack(fill="x", padx=S(SPACE["s"]), pady=S(SPACE["xs"]))

        self.confirm_button.set_text(copy.AI_CONFIRM_START_FMT.format(count=plan.total_to_send))
        self.confirm_button.set_enabled(plan.total_to_send > 0)

    def _toggle_list(self):
        self._list_open = not self._list_open
        if self._list_open:
            pack_opts = {"fill": "x", "pady": (S(SPACE["xs"]), 0)}
            if self.remember_check is not None:
                pack_opts["before"] = self.remember_check
            self.list_frame.pack(**pack_opts)
        else:
            self.list_frame.pack_forget()
        self._refresh_plan_summary()
        self.refit()

    def confirm(self):
        if not self.confirm_button.enabled:
            return
        self.confirmed_plan = self._effective_plan()
        self.close()

    def cancel(self):
        self.confirmed_plan = None
        self.close()


class CheckedListDialog(DfDialog):
    """Read-only modal list for reviewing & selectively unchecking >300 checked items."""

    def __init__(
        self,
        master,
        items: Iterable[tuple[str, str]],
        *,
        on_uncheck: Callable[[str], None] | None = None,
        app_dir: str | None = None,
    ):
        self._items = list(items)
        self._on_uncheck = on_uncheck
        title = copy.CHECKED_LIST_TITLE_FMT.format(count=len(self._items))
        super().__init__(master, title, width=620, height=440, resizable=True, modal=True, app_dir=app_dir)

    def build(self):
        self.hint_label = tk.Label(
            self.body, text=copy.CHECKED_LIST_HINT, bg=C["bg.page"], fg=C["text.secondary"],
            font=font_tuple("caption"), anchor="w",
        )
        self.hint_label.pack(fill="x", pady=(0, S(SPACE["s"])))

        card = DfCard(self.body)
        card.pack(fill="both", expand=True)
        self.listbox = tk.Listbox(
            card, selectmode="extended", bg=C["bg.surface"], fg=C["text.primary"],
            selectbackground=C["primary.soft"], selectforeground=C["primary"],
            font=font_tuple("caption"), bd=0, highlightthickness=0, activestyle="none",
        )
        vsb = ttk.Scrollbar(card, style="Df.Vertical.TScrollbar", orient="vertical", command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.listbox.pack(side="left", fill="both", expand=True, padx=S(SPACE["xs"]), pady=S(SPACE["xs"]))

        for _key, path in self._items:
            self.listbox.insert("end", f"{os.path.basename(path)}   ({path})")

        self.remove_btn = DfButton(
            self.footer, copy.CHECKED_LIST_REMOVE_BTN, self._uncheck_selected, variant="secondary",
        )
        self.remove_btn.pack(side="left")
        DfButton(self.footer, copy.CLOSE, self.close, variant="primary").pack(side="right")

    def _uncheck_selected(self):
        indices = sorted(self.listbox.curselection(), reverse=True)
        for idx in indices:
            key, _path = self._items.pop(idx)
            self.listbox.delete(idx)
            if self._on_uncheck:
                self._on_uncheck(key)
        self.title(copy.CHECKED_LIST_TITLE_FMT.format(count=len(self._items)))


class AIPrivacyDialog(DfDialog):
    """Standard AI privacy table & engine explanation sheet (handbook 2.2 & 2.3)."""

    def __init__(self, master, *, app_dir: str | None = None):
        super().__init__(master, copy.PRIVACY_DIALOG_TITLE, width=560, modal=True, app_dir=app_dir)

    def build(self):
        wrap = S(560) - 2 * S(SPACE["xl"])
        tk.Label(
            self.body, text=copy.ENGINE_EXPLAIN_TITLE, bg=C["bg.page"], fg=C["text.primary"],
            font=font_tuple("section"), anchor="w", justify="left", wraplength=wrap,
        ).pack(fill="x")
        tk.Label(
            self.body, text=copy.ENGINE_EXPLAIN_LEAD, bg=C["bg.page"], fg=C["text.secondary"],
            font=font_tuple("body"), anchor="w", justify="left", wraplength=wrap,
        ).pack(fill="x", pady=(S(SPACE["xs"]), S(SPACE["m"])))

        card = DfCard(self.body)
        card.pack(fill="x")
        for idx, (mode_name, sent_what, when_use) in enumerate(copy.PRIVACY_TABLE):
            if idx:
                tk.Frame(card, bg=C["border.default"], height=S(1)).pack(fill="x")
            row = tk.Frame(card, bg=C["bg.surface"], bd=0)
            row.pack(fill="x", padx=S(SPACE["m"]), pady=S(SPACE["s"]))
            tk.Label(
                row, text=mode_name, bg=C["bg.surface"], fg=C["text.primary"],
                font=font_tuple("bodyStrong"), width=10, anchor="w",
            ).pack(side="left")
            tk.Label(
                row, text=f"{sent_what}（{when_use}）", bg=C["bg.surface"], fg=C["text.secondary"],
                font=font_tuple("caption"), anchor="w", justify="left",
                wraplength=wrap - S(120),
            ).pack(side="left", fill="x", expand=True)

        DfBanner(self.body, copy.PRIVACY_FOOTER, kind="warning").pack(fill="x", pady=(S(SPACE["m"]), 0))
        DfButton(self.footer, copy.CLOSE, self.close, variant="primary").pack(side="right")

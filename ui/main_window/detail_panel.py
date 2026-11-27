"""Right-hand document detail panel (V3.0 handbook section 4.1.8).

Strictly consumes ``StatusView`` and ``resolve_doc_type_family`` from
``ui.viewmodels.status_map`` without duplicating status judgment logic.
"""

from __future__ import annotations

from datetime import datetime
import os
import tkinter as tk
from typing import Callable, Iterable, Mapping

from ui import copy_text as copy
from ui.kit.scroll import DfScrollFrame
from ui.kit.table import flat_menu
from ui.kit.widgets import DfBadge, DfButton, DfCard, DfChip, DfStatusPill
from ui.theme import COLORS as C, S, SIZES, SPACE, STATUS_PILLS, font_tuple
from ui.viewmodels.status_map import StatusView, resolve_doc_type_family

SUMMARY_COLLAPSE_CHARS = 220
SUMMARY_COLLAPSE_LINES = 8


def _format_size(size_bytes: int) -> str:
    size = max(0, int(size_bytes or 0))
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{max(1, round(size / 1024)):,} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _format_mtime(mtime: float) -> str:
    if not mtime:
        return "—"
    try:
        return datetime.fromtimestamp(float(mtime)).strftime("%Y-%m-%d %H:%M")
    except (OSError, ValueError, OverflowError):
        return "—"


class DetailPanel(DfCard):
    """Scrollable document details pane with responsive wrapping and status action card."""

    def __init__(
        self,
        parent,
        *,
        on_collapse: Callable[[], None],
        on_open: Callable[[str], None],
        on_open_folder: Callable[[str], None],
        on_copy_path: Callable[[str], None],
        on_edit_tags: Callable[[str], None],
        on_ai_action: Callable[[str, str], None],
        on_open_tasks: Callable[[], None],
        on_open_credits: Callable[[], None],
        on_ai_disabled_click: Callable[[], None],
    ):
        super().__init__(parent, width=S(SIZES["detail.width"]))
        self.pack_propagate(False)

        self.on_collapse = on_collapse
        self.on_open = on_open
        self.on_open_folder = on_open_folder
        self.on_copy_path = on_copy_path
        self.on_edit_tags = on_edit_tags
        self.on_ai_action = on_ai_action
        self.on_open_tasks = on_open_tasks
        self.on_open_credits = on_open_credits
        self.on_ai_disabled_click = on_ai_disabled_click

        self._current_item: Mapping[str, object] | None = None
        self._current_status: StatusView | None = None
        self._current_copies: tuple[str, ...] = ()
        self._ai_enabled = False
        self._summary_expanded = False
        self._wrap_labels: list[tuple[tk.Label, int]] = []

        self.scroll = DfScrollFrame(self)
        self.scroll.pack(fill="both", expand=True)
        self.scroll.canvas.bind("<Configure>", self._on_width_changed, add="+")

        self.show(None)

    def _content_wrap(self, deduct: int = 0) -> int:
        width = self.scroll.canvas.winfo_width()
        if width <= 1:
            width = S(SIZES["detail.width"])
        return max(S(140), width - 2 * S(SPACE["l"]) - deduct)

    def _on_width_changed(self, _event=None) -> None:
        base = self._content_wrap()
        alive = []
        for lbl, deduct in self._wrap_labels:
            if lbl.winfo_exists():
                lbl.configure(wraplength=max(S(120), base - deduct))
                alive.append((lbl, deduct))
        self._wrap_labels = alive

    def _wrap_label(self, parent, text: str, face: str = "body", color: str = "text.primary",
                    deduct: int = 0) -> tk.Label:
        lbl = tk.Label(
            parent, text=text, bg=parent.cget("bg"), fg=C.get(color, color),
            font=font_tuple(face), anchor="w", justify="left",
            wraplength=max(S(120), self._content_wrap(deduct)),
            bd=0, padx=0, pady=0,
        )
        self._wrap_labels.append((lbl, deduct))
        return lbl

    def _section(self, parent, title: str) -> tk.Frame:
        group = tk.Frame(parent, bg=C["bg.surface"], bd=0)
        group.pack(fill="x", pady=(S(SPACE["s"]), 0))
        tk.Frame(group, bg=C["border.default"], height=S(1)).pack(fill="x")
        tk.Label(
            group, text=title, bg=C["bg.surface"], fg=C["text.primary"],
            font=font_tuple("bodyStrong"), anchor="w", bd=0, padx=0, pady=0,
        ).pack(fill="x", pady=(S(SPACE["s"]), S(SPACE["xs"])))
        return group

    def _popup_menu(self, anchor_widget, entries):
        menu = flat_menu(anchor_widget)
        for label_text, cmd in entries:
            if label_text == "---":
                menu.add_separator()
            else:
                menu.add_command(label=label_text, command=cmd)
        try:
            menu.tk_popup(anchor_widget.winfo_rootx(), anchor_widget.winfo_rooty() + anchor_widget.winfo_height())
        finally:
            menu.grab_release()
        menu.bind("<Unmap>", lambda _e: menu.after_idle(menu.destroy))

    def show(
        self,
        item: Mapping[str, object] | None,
        status: StatusView | None = None,
        copies: Iterable[str] = (),
        *,
        ai_enabled: bool = False,
        failure_reason: str = "",
    ) -> None:
        same_path = (
            self._current_item is not None
            and item is not None
            and self._current_item.get("path") == item.get("path")
        )
        if not same_path:
            self._summary_expanded = False
        self._current_item = item
        self._current_status = status
        self._current_copies = tuple(copies or ())
        self._ai_enabled = bool(ai_enabled)
        self._failure_reason = str(failure_reason or "")
        self._render()

    def _render(self) -> None:
        host = self.scroll.content
        for child in host.winfo_children():
            child.destroy()
        self._wrap_labels.clear()

        item = self._current_item
        status = self._current_status
        if item is None or status is None:
            box = tk.Frame(host, bg=C["bg.surface"], bd=0)
            box.pack(fill="x", padx=S(SPACE["l"]), pady=S(SPACE["l"]))
            top = tk.Frame(box, bg=C["bg.surface"], bd=0)
            top.pack(fill="x")
            DfButton(
                top, copy.DETAIL_COLLAPSE_BTN, self.on_collapse, variant="secondary", size="sm",
                background=C["bg.surface"],
            ).pack(side="right")
            self._wrap_label(box, copy.DETAIL_PLACEHOLDER, "bodyStrong").pack(fill="x", pady=(S(SPACE["m"]), 0))
            self._wrap_label(box, copy.DETAIL_PLACEHOLDER_HINT, "caption", "text.tertiary").pack(
                fill="x", pady=(S(SPACE["xs"]), 0)
            )
            return

        path = str(item.get("path") or "")
        name = str(item.get("name") or os.path.basename(path))
        kind = resolve_doc_type_family(path or name, str(item.get("category") or ""))
        manual_tags = tuple(item.get("manual_tags") or ())
        ai_tags = tuple(item.get("ai_tags") or ())
        summary_text = str(item.get("summary") or "").strip()

        box = tk.Frame(host, bg=C["bg.surface"], bd=0)
        box.pack(fill="x", padx=S(SPACE["l"]), pady=(S(SPACE["m"]), S(SPACE["l"])))

        # 1. Title header
        heading = tk.Frame(box, bg=C["bg.surface"], bd=0)
        heading.pack(fill="x")
        DfBadge(heading, kind).pack(side="left", padx=(0, S(SPACE["s"])), anchor="n")
        DfButton(
            heading, copy.DETAIL_COLLAPSE_BTN, self.on_collapse, variant="secondary", size="sm",
            background=C["bg.surface"],
        ).pack(side="right", anchor="n")
        self.name_label = self._wrap_label(heading, name, "title", deduct=S(SPACE["xxl"]) * 2)
        self.name_label.pack(side="left", fill="x", expand=True)

        # Status pill + manual tag mark
        state_row = tk.Frame(box, bg=C["bg.surface"], bd=0)
        state_row.pack(fill="x", pady=(S(SPACE["xs"]), S(SPACE["s"])))
        self.status_pill = DfStatusPill(state_row, status.list_text, status.pill_token)
        self.status_pill.pack(side="left")
        if status.has_manual_tag_mark:
            tk.Label(
                state_row, text=copy.DETAIL_MANUAL_TAG_MARK, bg=C["bg.surface"],
                fg=STATUS_PILLS["teal"]["fg"], font=font_tuple("caption"), bd=0,
            ).pack(side="left", padx=(S(SPACE["s"]), 0))

        # 2. Primary actions (no truncation)
        act_row = tk.Frame(box, bg=C["bg.surface"], bd=0)
        act_row.pack(fill="x")
        self.open_btn = DfButton(
            act_row, copy.DETAIL_OPEN, lambda p=path: self.on_open(p),
            icon="openInNew", variant="secondary", size="sm",
        )
        self.open_btn.pack(side="left", padx=(0, S(SPACE["s"])))
        self.folder_btn = DfButton(
            act_row, copy.DETAIL_OPEN_FOLDER, lambda p=path: self.on_open_folder(p),
            icon="folderOpen", variant="secondary", size="sm",
        )
        self.folder_btn.pack(side="left", padx=(0, S(SPACE["s"])))
        more_btn = DfButton(
            act_row, copy.DETAIL_MORE_BTN, variant="secondary", size="sm",
            background=C["bg.surface"],
        )
        more_entries = [
            (copy.DETAIL_COPY_PATH, lambda p=path: self.on_copy_path(p)),
            ("---", None),
            (copy.AI_MENU_SMART, lambda p=path: self._trigger_ai("smart", p)),
            (copy.AI_MENU_FAST, lambda p=path: self._trigger_ai("coarse", p)),
            (copy.AI_MENU_FINE, lambda p=path: self._trigger_ai("fine", p)),
            (copy.AI_MENU_DEEP, lambda p=path: self._trigger_ai("direct", p)),
        ]
        more_btn.configure(command=lambda b=more_btn, e=more_entries: self._popup_menu(b, e))
        more_btn.pack(side="left")

        self.edit_btn = DfButton(
            box, copy.DETAIL_EDIT, lambda p=path: self.on_edit_tags(p),
            icon="edit", variant="primary", full_width=True,
        )
        if not status.allow_edit_summary:
            self.edit_btn.set_enabled(False)
        self.edit_btn.pack(pady=(S(SPACE["s"]), 0))

        # 3. Special status action card
        if status.code in ("read_failed", "ai_failed", "rate_limited", "empty", "reading"):
            self._render_status_card(box, path, status)

        # 4. Summary section
        summary_title = (
            copy.DETAIL_SUMMARY_MANUAL
            if status.code == "manual" or (summary_text and item.get("ai_level") == "none")
            else copy.DETAIL_SUMMARY_AI
        )
        summary_sec = self._section(box, summary_title)
        if summary_text:
            needs_collapse = (
                len(summary_text) > SUMMARY_COLLAPSE_CHARS
                or summary_text.count("\n") >= SUMMARY_COLLAPSE_LINES
            )
            display_text = summary_text
            if needs_collapse and not self._summary_expanded:
                lines = summary_text.splitlines()
                if len(lines) > SUMMARY_COLLAPSE_LINES:
                    display_text = "\n".join(lines[:SUMMARY_COLLAPSE_LINES]) + "…"
                else:
                    display_text = summary_text[:SUMMARY_COLLAPSE_CHARS].rstrip() + "…"
            self.summary_label = self._wrap_label(summary_sec, display_text, "body", "text.secondary")
            self.summary_label.pack(fill="x")
            if needs_collapse:
                toggle_text = copy.DETAIL_COLLAPSE if self._summary_expanded else copy.DETAIL_EXPAND
                DfButton(
                    summary_sec, toggle_text, self._toggle_summary_expand,
                    variant="link", size="sm", background=C["bg.surface"],
                ).pack(anchor="e", pady=(S(SPACE["xs"]), 0))
        else:
            self.summary_label = self._wrap_label(summary_sec, copy.DETAIL_SUMMARY_EMPTY, "body", "text.tertiary")
            self.summary_label.pack(fill="x")
            if status.code not in ("empty", "reading", "read_failed"):
                if self._ai_enabled:
                    DfButton(
                        summary_sec, copy.BATCH_AI_ACTION, lambda p=path: self._trigger_ai("smart", p),
                        variant="ai", size="sm",
                    ).pack(anchor="w", pady=(S(SPACE["xs"]), 0))
                else:
                    DfButton(
                        summary_sec, copy.DETAIL_EDIT, lambda p=path: self.on_edit_tags(p),
                        variant="secondary", size="sm",
                    ).pack(anchor="w", pady=(S(SPACE["xs"]), 0))

        # 5. Tags section
        tags_sec = self._section(box, copy.DETAIL_TAGS_TITLE)
        if not manual_tags and not ai_tags:
            self._wrap_label(tags_sec, copy.DETAIL_NO_TAGS, "caption", "text.tertiary").pack(fill="x")
        else:
            for label_text, tag_values, token, locked in (
                (copy.DETAIL_MY_TAGS, manual_tags, "teal", False),
                (copy.DETAIL_AI_TAGS, ai_tags, "ai", True),
            ):
                if not tag_values:
                    continue
                row = tk.Frame(tags_sec, bg=C["bg.surface"], bd=0)
                row.pack(fill="x", pady=(0, S(SPACE["xs"])))
                tk.Label(
                    row, text=label_text, bg=C["bg.surface"], fg=C["text.secondary"],
                    font=font_tuple("caption"), bd=0,
                ).pack(side="left", padx=(0, S(SPACE["xs"])))
                chips_wrap = tk.Frame(row, bg=C["bg.surface"], bd=0)
                chips_wrap.pack(side="left", fill="x", expand=True)
                for tag in tag_values[:8]:
                    DfChip(chips_wrap, str(tag), token=token, locked=locked).pack(
                        side="left", padx=(0, S(SPACE["xs"])), pady=(0, S(2))
                    )

        # 6. File info section
        info_sec = self._section(box, copy.DETAIL_INFO_TITLE)
        loc_row = tk.Frame(info_sec, bg=C["bg.surface"], bd=0)
        loc_row.pack(fill="x")
        folder = os.path.dirname(path) or path
        self.path_label = self._wrap_label(
            loc_row, f"{copy.DETAIL_LOCATION}{folder}", "caption", "text.secondary", deduct=S(72)
        )
        self.path_label.pack(side="left", fill="x", expand=True)
        DfButton(
            loc_row, copy.DETAIL_COPY_PATH, lambda p=path: self.on_copy_path(p),
            icon="copy", variant="link", size="sm", background=C["bg.surface"],
        ).pack(side="right", anchor="n")

        meta_line = copy.DETAIL_SIZE_MTIME_FMT.format(
            size=_format_size(int(item.get("size") or 0)),
            mtime=_format_mtime(float(item.get("mtime") or 0.0)),
        )
        self._wrap_label(info_sec, meta_line, "caption", "text.tertiary").pack(
            fill="x", pady=(S(SPACE["xs"]), 0)
        )

        # 7. Same-content duplicates section
        if self._current_copies:
            dup_sec = self._section(box, copy.DETAIL_COPIES_TITLE_FMT.format(count=len(self._current_copies)))
            for dup_path in self._current_copies:
                row = tk.Frame(dup_sec, bg=C["bg.subtle"], bd=0)
                row.pack(fill="x", pady=(0, S(SPACE["xs"])))
                DfButton(
                    row, copy.DETAIL_COPY_LOCATE, lambda p=dup_path: self.on_open_folder(p),
                    variant="link", size="sm", background=C["bg.subtle"],
                ).pack(side="right", padx=(0, S(SPACE["xs"])))
                DfButton(
                    row, copy.DETAIL_COPY_OPEN, lambda p=dup_path: self.on_open(p),
                    variant="link", size="sm", background=C["bg.subtle"],
                ).pack(side="right")
                self._wrap_label(row, dup_path, "caption", "text.secondary", deduct=S(96)).pack(
                    side="left", fill="x", expand=True, padx=S(SPACE["s"]), pady=S(SPACE["xs"])
                )

    def _render_status_card(self, box: tk.Frame, path: str, status: StatusView) -> None:
        palette = STATUS_PILLS[status.pill_token]
        card = tk.Frame(box, bg=palette["bg"], bd=0)
        card.pack(fill="x", pady=(S(SPACE["s"]), 0))
        rail = tk.Frame(card, bg=palette["fg"], width=S(SPACE["xs"]))
        rail.pack(side="left", fill="y")
        body = tk.Frame(card, bg=palette["bg"], bd=0)
        body.pack(side="left", fill="both", expand=True, padx=S(SPACE["s"]), pady=S(SPACE["s"]))

        if status.code == "read_failed":
            msg = copy.DETAIL_CARD_READ_FAILED
        elif status.code == "ai_failed":
            msg = copy.DETAIL_CARD_AI_FAILED_FMT.format(reason=self._failure_reason or status.pill_text)
        elif status.code == "rate_limited":
            msg = copy.DETAIL_CARD_RATE_LIMITED
        elif status.code == "empty":
            msg = copy.DETAIL_CARD_EMPTY
        else:
            msg = copy.DETAIL_CARD_READING

        self._wrap_label(body, msg, "caption", palette["fg"], deduct=S(SPACE["xl"])).pack(fill="x")
        actions = tk.Frame(body, bg=palette["bg"], bd=0)
        actions.pack(fill="x", pady=(S(SPACE["xs"]), 0))

        if status.code == "read_failed":
            DfButton(
                actions, status.primary_action, lambda p=path: self._trigger_ai("direct", p),
                variant="ai", size="sm", background=palette["bg"],
            ).pack(side="left", padx=(0, S(SPACE["xs"])))
            DfButton(
                actions, status.secondary_action, lambda p=path: self.on_edit_tags(p),
                variant="secondary", size="sm", background=palette["bg"],
            ).pack(side="left")
        elif status.code == "ai_failed":
            DfButton(
                actions, status.primary_action, lambda p=path: self._trigger_ai("smart", p),
                variant="secondary", size="sm", background=palette["bg"],
            ).pack(side="left", padx=(0, S(SPACE["xs"])))
            DfButton(
                actions, status.secondary_action, self.on_open_tasks,
                variant="link", size="sm", background=palette["bg"],
            ).pack(side="left")
        elif status.code == "rate_limited":
            DfButton(
                actions, status.primary_action, lambda p=path: self._trigger_ai("smart", p),
                variant="secondary", size="sm", background=palette["bg"],
            ).pack(side="left", padx=(0, S(SPACE["xs"])))
            DfButton(
                actions, status.secondary_action, self.on_open_credits,
                variant="link", size="sm", background=palette["bg"],
            ).pack(side="left")
        elif status.code == "empty":
            DfButton(
                actions, copy.DETAIL_OPEN_SEE, lambda p=path: self.on_open(p),
                variant="secondary", size="sm", background=palette["bg"],
            ).pack(side="left")
        elif status.code == "reading":
            DfButton(
                actions, status.primary_action, self.on_open_tasks,
                variant="link", size="sm", background=palette["bg"],
            ).pack(side="left")

    def _trigger_ai(self, mode: str, path: str) -> None:
        if not self._ai_enabled:
            self.on_ai_disabled_click()
            return
        self.on_ai_action(mode, path)

    def _toggle_summary_expand(self) -> None:
        self._summary_expanded = not self._summary_expanded
        self._render()

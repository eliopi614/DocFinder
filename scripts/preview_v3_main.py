"""Standalone DocFinder V3 window with simulated office documents."""
import argparse
from dataclasses import dataclass
from pathlib import Path
import re
import sys
import tkinter as tk
from tkinter import font, messagebox, ttk

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ui import copy_text as c
from ui.app_icon import apply_window_icon
from ui.kit import (DfBadge, DfButton, DfCard, DfChip, DfHelpTip, DfScrollFrame,
                    DfSearchBox, DfSegmented, DfStatusPill, DfTable, TableRow,
                    apply_v3_style, init_dpi_awareness, sync_scale)
from ui.kit.table import flat_menu
from ui.theme import COLORS, S, SIZES, SPACE, STATUS_PILLS, font_tuple


@dataclass(frozen=True)
class Document:
    kind: str
    name: str
    status: str
    modified: str
    folder: str
    size: int
    mine: tuple = ()
    ai: tuple = ()
    summary: str = ""
    copies: tuple = ()

    @property
    def path(self):
        return f"{self.folder}\\{self.name}"

    def row(self, key):
        tags = self.mine + self.ai
        name = self.name + (f"{MARK_GAP}✎" if self.mine else "")
        if self.copies:
            name += f"{MARK_GAP}⧉+{len(self.copies)}"
        return TableRow(key, self.kind, name, c.STATUS_META[self.status]["list"],
                        "，".join(tags[:3]) + ("…" if len(tags) > 3 else ""), self.modified[5:10],
                        self.status)


DOCUMENTS = {str(i): doc for i, doc in enumerate((
    Document("word", "采购合同-华东.docx", "fine", "2026-11-26 14:26",
             r"D:\采购\供应商合同", 128, ("合同", "采购"), ("华东",),
             "华东地区办公用品采购框架合同，列明供应商交付周期、验收流程及季度结算条款。"),
    Document("excel", "2026年Q3费用报表.xlsx", "fine", "2026-11-25 10:12",
             r"D:\财务\2026\报表", 86, ("报销", "Q3"), ("财务", "费用", "季度"),
             "本表汇总 2026 年第三季度各部门的差旅、招待与办公费用，合计 48.6 万元。含部门费用明细、预算对比及月度汇总，可用于季度报销核对。",
             (r"D:\备份\Q3费用报表.xlsx", r"桌面\Q3费用报表(1).xlsx")),
    Document("ppt", "年终述职.pptx", "none", "2026-11-24 16:08", r"D:\人事\年度考核", 2840,
             copies=(r"D:\备份\年终述职.pptx",)),
    Document("pdf", "营业执照扫描件.pdf", "read_failed", "2026-11-20 09:14", r"D:\行政\资质证照", 1460, ("证照",)),
    Document("text", "项目周会会议纪要.txt", "coarse", "2026-11-19 17:20", r"D:\项目\周会", 12,
             (), ("会议", "进度"), "记录本周交付进展和下周待办。"),
    Document("word", "员工入职清单.docx", "manual", "2026-11-18 11:06", r"D:\人事\入职资料", 52,
             ("人事", "入职"), (), "新员工报到前后的资料准备清单。"),
    Document("excel", "固定资产盘点表.xlsx", "reading", "2026-11-17 08:40", r"D:\行政\资产管理", 154, ("资产", "盘点")),
    Document("pdf", "售后服务条款.pdf", "ai_failed", "2026-11-13 15:48", r"D:\客服\服务标准", 315, ("售后",)),
    Document("text", "年度培训记录.txt", "empty", "2026-11-12 13:02", r"D:\人事\培训", 0),
    Document("ppt", "新员工培训课件.pptx", "coarse", "2026-11-10 09:30", r"D:\人事\培训", 4320,
             (), ("培训", "入职")),
    Document("other", "审计资料归档.zip", "none", "2026-11-09 16:17", r"D:\财务\审计", 6122, ("归档",)),
    Document("pdf", "供应商报价汇总.pdf", "fine", "2026-11-06 14:10", r"D:\采购\报价", 468,
             (), ("报价", "供应商")),
))}
AI_ACTIONS = (c.AI_MENU_SMART, c.AI_MENU_FAST, c.AI_MENU_FINE, c.AI_MENU_DEEP)
# 文件名后标记（✎ 我的标签 / ⧉+N 副本）与文件名之间的透气间距：两个半角空格。
MARK_GAP = "  "


def gap(token):
    return S(SPACE[token])


def frame(parent, color="bg.surface", **kwargs):
    return tk.Frame(parent, bg=COLORS[color], bd=0, **kwargs)


def label(parent, text, face="body", color="text.primary", **kwargs):
    return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=COLORS.get(color, color),
                    font=font_tuple(face), anchor=kwargs.pop("anchor", "w"), justify="left",
                    bd=0, padx=0, pady=0, **kwargs)


def rule(parent, vertical=False):
    if vertical:
        frame(parent, "border.default", width=S(1)).pack(side="left", fill="y", pady=gap("s"))
    else:
        frame(parent, "border.default", height=S(1)).pack(fill="x")


def popup(button, entries):
    menu = flat_menu(button)
    fill_menu(menu, entries)
    try:
        menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
    finally:
        menu.grab_release()
    menu.bind("<Unmap>", lambda e: menu.after_idle(menu.destroy))


def fill_menu(menu, entries):
    for text, command in entries:
        if text == "---":
            menu.add_separator()
        else:
            menu.add_command(label=text, command=command)


class MainPreview:
    def __init__(self, root):
        self.root = root
        self.mode = 0
        self.kind = "all"
        self.query = ""
        self.search_job = self.toast_job = None
        self.narrow = None
        self.expanded = True
        self.pane_width = S(SIZES["detail.width"])
        root.title(c.APP_TITLE_V3)
        apply_window_icon(root)  # DocFinder 专属应用图标，替换 Tk 默认图标
        root.configure(bg=COLORS["bg.page"])
        root.minsize(S(SIZES["window.minWidth"]), S(SIZES["window.minHeight"]))
        self.only_name = tk.BooleanVar(master=root, value=True)
        self.build_top()
        self.build_filters()
        self.build_status()
        self.build_body()
        self.table.replace_rows(doc.row(key) for key, doc in DOCUMENTS.items())
        self.table.view("1")
        self.table.set_checked(("2", "3"))
        root.bind("<Configure>", self.resize)
        root.bind("<Control-f>", lambda e: self.search.entry.focus_set())
        root.bind("<Control-q>", lambda e: root.destroy())
        root.bind("<Escape>", self.escape)
        root.bind("<F5>", lambda e: self.refresh())
        self.table.tree.bind("<Delete>", lambda e: self.delete())
        root.bind("<Control-t>", lambda e: self.action(c.DETAIL_EDIT, self.table.viewed))

    def build_top(self):
        deck = frame(self.root)
        deck.pack(fill="x")
        row = frame(deck)
        row.pack(fill="x", padx=gap("l"), pady=(gap("m"), 0))
        DfSegmented(row, self.switch_mode).pack(side="left", padx=(0, gap("s")))
        nav = frame(row)
        nav.pack(side="right", padx=(gap("m"), 0))
        # 顶栏右侧一律 ghost：去掉传统工具栏的硬边框，悬停才出浅灰底。
        for text, icon in ((f"{c.NAV_TASKS} ↻2", None), (c.NAV_LIBRARY, "folder"),
                           (c.NAV_SETTINGS, "settings")):
            DfButton(nav, text, lambda name=text: self.action(name), size="sm", icon=icon,
                     variant="ghost").pack(side="left", padx=(gap("xs"), 0))
        more = self.more_button(nav)
        more.command = lambda b=more: popup(b, [
            (name, self.root.destroy if key == "quit" else lambda n=name: self.action(n))
            for key, name in c.MORE_MENU_ITEMS])
        more.bind_command()
        more.pack(side="left", padx=(gap("s"), 0))
        self.search = DfSearchBox(row, c.SEARCH_PLACEHOLDER_LOCAL, on_change=self.schedule_search,
                                  on_submit=self.submit)
        self.search.pack(side="left", fill="x", expand=True)
        self.options = options = frame(deck)
        options.pack(fill="x", padx=gap("l"), pady=(S(5), gap("s")))
        # 复选框与文字分离 4px，避免勾选框贴着字。
        self.only_check = ttk.Checkbutton(options, variable=self.only_name, text="",
                                          style="Df.TCheckbutton", command=self.submit)
        self.only_check.pack(side="left")
        self.only_label = label(options, c.SEARCH_ONLY_NAME_TAGS, "body", cursor="hand2")
        self.only_label.pack(side="left", padx=(S(4), 0))
        self.only_label.bind("<Button-1>", lambda e: self.only_check.invoke())
        self.only_tip = DfHelpTip(options, "only_name_tags")
        self.only_tip.pack(side="left", padx=gap("s"))
        rule(deck)

    def build_filters(self):
        deck = frame(self.root)
        deck.pack(fill="x")
        row = frame(deck)
        row.pack(fill="x", padx=gap("l"), pady=gap("s"))
        self.chips = {}
        for kind, text in c.TYPE_CHIPS:
            chip = DfChip(row, text, lambda k=kind: self.pick_type(k), selected=kind == "all")
            chip.pack(side="left", padx=(0, gap("xs")))
            self.chips[kind] = chip
        self.status_filter = self.combo(row, c.FILTER_STATUS_LABEL, c.FILTER_STATUS_OPTIONS)
        self.sort_filter = self.combo(row, c.SORT_LABEL, c.SORT_OPTIONS)
        self.count = label(row, c.RESULT_COUNT_FMT.format(total=1284, shown=300), "caption",
                           "text.secondary")
        self.count.pack(side="right", padx=(gap("s"), 0))
        rule(deck)

    def combo(self, parent, title, options):
        label(parent, title, "caption", "text.secondary").pack(
            side="left", padx=(gap("m"), gap("xs")))
        combo = ttk.Combobox(parent, state="readonly", style="Df.TCombobox",
                             values=[text for _, text in options],
                             width=max(len(text) for _, text in options) + 4)
        combo.current(0)
        combo.pack(side="left")
        combo.bind("<<ComboboxSelected>>", lambda e: self.refresh())
        return combo

    def build_status(self):
        bar = frame(self.root, height=S(SIZES["statusbar.height"]))
        bar.pack(side="bottom", fill="x")
        bar.pack_propagate(False)
        frame(self.root, "border.default", height=S(1)).pack(side="bottom", fill="x")
        for text, color in ((c.STATUSBAR_LIBRARY_FMT.format(total=12345), "text.secondary"),
                            (c.STATUSBAR_AI_CONNECTED, STATUS_PILLS["success"]["fg"]),
                            (c.STATUSBAR_QUOTA_FMT.format(count=37), "text.secondary")):
            item = label(bar, text, "caption", color)
            item.pack(side="left", padx=gap("l"))
            if text == c.STATUSBAR_AI_CONNECTED:
                item.configure(cursor="hand2")
                item.bind("<Button-1>", lambda e: self.action(c.NAV_SETTINGS))
            if text != c.STATUSBAR_QUOTA_FMT.format(count=37):
                rule(bar, True)
        task = frame(bar)
        task.pack(side="right", padx=(0, gap("l")))
        rule(task, True)
        label(task, c.STATUSBAR_TASK_RUNNING_FMT.format(done=32, total=120), "caption").pack(
            side="left", padx=gap("s"))
        DfButton(task, c.STATUSBAR_VIEW, lambda: self.action(c.STATUSBAR_TASK_IDLE),
                 variant="link", size="sm").pack(side="left")

    def build_body(self):
        area = frame(self.root, "bg.page")
        area.pack(fill="both", expand=True, padx=gap("l"), pady=gap("m"))
        self.panes = ttk.Panedwindow(area, orient="horizontal", style="Df.TPanedwindow")
        self.panes.pack(fill="both", expand=True)
        self.panes.bind("<Configure>", lambda e: self.position_sash())
        left = frame(self.panes, "bg.page")
        self.panes.add(left, weight=1)
        self.batch = DfCard(left, height=S(SIZES["batchbar.height"]))
        self.batch.pack_propagate(False)
        self.table = DfTable(left, on_view=self.show_document, on_check=self.update_batch,
                             on_open=lambda key: self.action(c.DETAIL_OPEN, key),
                             on_context=self.context)
        self.table.pack(fill="both", expand=True)
        self.detail = DfCard(self.panes, width=self.pane_width)
        self.detail.pack_propagate(False)
        self.rail = DfCard(self.panes, width=S(SIZES["detail.collapsedRail"]))
        self.rail.pack_propagate(False)
        # 小屏收起态竖条：整条（外框 + 箭头 + 竖排文字）都可点击展开详情。
        rail_arrow = label(self.rail, "‹", "display", color="primary", anchor="center",
                           cursor="hand2", takefocus=True)
        rail_arrow.pack(fill="x", pady=(gap("s"), 0))
        rail_text = "\n".join(c.DETAIL_PLACEHOLDER[-2:])
        rail_label = label(self.rail, rail_text, "caption", color="primary", anchor="n",
                           cursor="hand2", takefocus=True)
        rail_label.pack(fill="both", expand=True, pady=(gap("xs"), 0))
        self.rail_arrow, self.rail_label = rail_arrow, rail_label
        for widget in (self.rail, rail_arrow, rail_label):
            widget.configure(cursor="hand2")
            for event in ("<Button-1>", "<Return>", "<space>"):
                widget.bind(event, self.expand_detail)
        self.panes.bind("<ButtonRelease-1>", self.save_sash)

    def resize(self, event):
        if event.widget == self.root:
            narrow = event.width < S(SIZES["detail.collapseWidth"])
            if narrow != self.narrow:
                self.narrow, self.expanded = narrow, not narrow
                self.layout_detail()

    def position_sash(self):
        if len(self.panes.panes()) == 2:
            show_pane = self.expanded and not self.narrow
            width = self.pane_width if show_pane else S(SIZES["detail.collapsedRail"])
            maximum = self.panes.winfo_width() - gap("xs")
            if show_pane:
                table_width = S(sum(SIZES[f"col.{key}"] for key in
                                    ("checkType", "nameMin", "status", "tags", "mtime")))
                width = min(width, max(S(SIZES["detail.minWidth"]),
                                       maximum - table_width - gap("m")))
            self.panes.sashpos(0, maximum - width)

    def save_sash(self, event):
        if self.expanded and not self.narrow:
            width = self.panes.winfo_width() - self.panes.sashpos(0) - gap("xs")
            self.pane_width = min(S(SIZES["detail.maxWidth"]), max(S(SIZES["detail.minWidth"]), width))
        self.position_sash()

    def layout_detail(self):
        pane = self.detail if self.expanded and not self.narrow else self.rail
        panes = tuple(map(str, self.panes.panes()))
        if str(pane) not in panes:
            if len(panes) == 2:
                self.panes.forget(panes[-1])
            if pane is self.detail:
                self.detail.place_forget()
            self.panes.add(pane, weight=0)
        if self.expanded and self.narrow:
            self.detail.place(relx=1, relheight=1, width=self.pane_width, anchor="ne")
            self.detail.lift()
        else:
            self.detail.place_forget()
        self.root.after_idle(self.position_sash)

    def more_button(self, parent, command=None):
        """统一 32px 见方的「⋯」幽灵按钮：居中显示、悬停浅灰底，不再像裸露标点。"""
        return DfButton(parent, c.NAV_MORE, command, variant="ghost", size="md",
                        min_width=32, padding=SPACE["xs"])

    def toggle_detail(self):
        self.expanded = not self.expanded
        self.layout_detail()

    def expand_detail(self, event=None):
        if not self.expanded:
            self.expanded = True
            self.layout_detail()
        return "break"

    def update_batch(self, selected):
        if self.toast_job is not None:
            self.root.after_cancel(self.toast_job)
            self.toast_job = None
        for child in self.batch.winfo_children():
            child.destroy()
        if not selected:
            self.batch.pack_forget()
            return
        self.pack_batch()
        row = frame(self.batch)
        row.pack(fill="both", expand=True, padx=gap("s"))
        label(row, c.BATCH_SELECTED_FMT.format(count=len(selected)), "bodyStrong").pack(
            side="left", padx=(gap("xs"), gap("m")))
        self.ai_button(row, selected).pack(side="left", padx=(0, gap("xs")))
        for text, variant, command in (
                (c.BATCH_TAG_ACTION, "secondary", lambda: self.action(c.BATCH_TAG_ACTION, selected)),
                (c.BATCH_DELETE_ACTION, "secondary", self.delete),
                (c.BATCH_CLEAR_ACTION, "link", lambda: self.table.set_checked(()))):
            DfButton(row, text, command, size="sm", variant=variant).pack(side="left", padx=(0, gap("xs")))
        self.more_button(row, lambda: self.action(c.BATCH_VIEW_LIST, selected)).pack(
            side="left", padx=(0, gap("xs")))
        duplicates = sum(bool(DOCUMENTS[key].copies) for key in selected)
        if duplicates:
            hint = self.wrap(row, c.BATCH_DUPLICATE_HINT_FMT.format(count=duplicates),
                             "caption", "text.secondary", initial=S(SIZES["col.nameMin"]))
            hint.pack(side="left", fill="x", expand=True, padx=gap("xs"))

    def pack_batch(self):
        self.batch.pack(side="bottom", before=self.table, fill="x", pady=(gap("xs"), 0))

    def ai_button(self, parent, keys):
        button = DfButton(parent, c.BATCH_AI_ACTION, lambda: self.action(AI_ACTIONS[0], keys),
                          size="sm", variant="ai", dropdown=True)
        button.dropdown_command = lambda: popup(button, self.ai_choices(keys))
        return button

    def ai_choices(self, keys):
        return [(name, lambda n=name: self.action(n, keys)) for name in AI_ACTIONS]

    def show_document(self, key):
        for child in self.detail.winfo_children():
            child.destroy()
        if key is None:
            self.wrap(self.detail, c.DETAIL_PLACEHOLDER, "bodyStrong").pack(fill="x", padx=gap("l"), pady=gap("l"))
            self.wrap(self.detail, c.DETAIL_PLACEHOLDER_HINT, "caption").pack(fill="x", padx=gap("l"))
            return
        doc = DOCUMENTS[key]
        scroll = DfScrollFrame(self.detail)
        scroll.pack(fill="both", expand=True)
        box = frame(scroll.content)
        box.pack(fill="x", padx=gap("l"), pady=(gap("s"), gap("xs")))
        heading = frame(box)
        heading.pack(fill="x")
        DfBadge(heading, doc.kind).pack(side="left", padx=(0, gap("s")))
        DfButton(heading, "›", self.toggle_detail, variant="ghost", size="md",
                 min_width=32, padding=SPACE["xs"]).pack(side="right")
        self.wrap(heading, doc.name, "title", initial=self.pane_width - 2 * gap("xxl")).pack(
            side="left", fill="x", expand=True)
        meta = c.STATUS_META[doc.status]
        state = frame(box)
        state.pack(fill="x", pady=(gap("xs"), gap("s")))
        DfStatusPill(state, meta["list"], meta["token"]).pack(side="left")
        if doc.mine:
            label(state, c.DETAIL_MANUAL_TAG_MARK, "caption", STATUS_PILLS["teal"]["fg"]).pack(
                side="left", padx=gap("s"))
        row = frame(box)
        row.pack(fill="x")
        for text, icon in ((c.DETAIL_OPEN, "openInNew"), (c.DETAIL_OPEN_FOLDER, "folderOpen")):
            DfButton(row, text, lambda n=text: self.action(n, key), icon=icon,
                     variant="secondary").pack(side="left", padx=(0, gap("s")))
        more = self.more_button(row)
        more.command = lambda b=more: popup(b, [
            (c.DETAIL_COPY_PATH, lambda: self.copy_path(doc.path)), ("---", None),
            *self.ai_choices(key)])
        more.bind_command()
        more.pack(side="left", padx=(0, gap("s")))
        DfButton(box, c.DETAIL_EDIT, lambda: self.action(c.DETAIL_EDIT, key), icon="edit",
                 variant="primary", full_width=True).pack(pady=(gap("xs"), 0))
        special = doc.status in {"read_failed", "empty", "ai_failed", "reading"}
        if special:
            palette = STATUS_PILLS[meta["token"]]
            notice = tk.Frame(box, bg=palette["bg"], bd=0)
            notice.pack(fill="x", pady=(gap("s"), 0))
            self.wrap(notice, meta["disabled"] or meta["list"], "caption", palette["fg"]).pack(
                fill="x", padx=gap("s"), pady=(gap("xs"), 0))
            actions = frame(notice)
            actions.configure(bg=palette["bg"])
            actions.pack(fill="x", padx=gap("xs"))
            for text in (meta["primary"], meta["secondary"]):
                if text:
                    DfButton(actions, text, lambda name=text: self.action(name, key),
                             size="sm", variant="link").pack(side="left")
        summary = self.section(box, c.DETAIL_SUMMARY_MANUAL if doc.status == "manual" else c.DETAIL_SUMMARY_AI)
        self.wrap(summary, doc.summary or c.DETAIL_SUMMARY_EMPTY, color="text.secondary").pack(fill="x")
        if not doc.summary and not special:
            self.ai_button(summary, key).pack(anchor="w", pady=(gap("xs"), 0))
        tags = self.section(box, c.DETAIL_TAGS_TITLE)
        for text, values, token in ((c.DETAIL_MY_TAGS, doc.mine, "teal"), (c.DETAIL_AI_TAGS, doc.ai, "ai")):
            if values:
                row = frame(tags)
                row.pack(fill="x", pady=(0, gap("xs")))
                label(row, text, "caption", "text.secondary").pack(side="left", padx=(0, gap("xs")))
                for value in values:
                    DfChip(row, value, token=token, locked=token == "ai").pack(side="left", padx=(0, gap("xs")))
        info = self.section(box, c.DETAIL_INFO_TITLE)
        row = frame(info)
        row.pack(fill="x")
        DfButton(row, c.DETAIL_COPY_PATH, lambda: self.copy_path(doc.path), icon="copy",
                 variant="link", size="sm").pack(side="right")
        self.wrap(row, f"{c.DETAIL_LOCATION}{doc.folder}", "caption", "text.secondary").pack(
            side="left", fill="x", expand=True)
        label(info, f"{c.TABLE_COL_SIZE} {doc.size:,} KB  ·  {c.TABLE_COL_MTIME} {doc.modified}",
              "caption", "text.secondary").pack(anchor="w")
        if doc.copies:
            self.show_copies(box, doc.copies)

    def show_copies(self, parent, paths):
        group = self.section(parent, c.DETAIL_COPIES_TITLE_FMT.format(count=len(paths)))
        for path in paths:
            row = frame(group, "bg.subtle")
            row.pack(fill="x", pady=(0, gap("xs")))
            for text in (c.DETAIL_COPY_LOCATE, c.DETAIL_COPY_OPEN):
                DfButton(row, text, lambda n=text, p=path: self.action(n, path=p),
                         variant="link", size="sm").pack(side="right", padx=(0, gap("xs")))
            self.wrap(row, path, "caption", "text.secondary", initial=S(SIZES["col.nameMin"])).pack(
                side="left", fill="x", expand=True, padx=gap("s"))

    def wrap(self, parent, text, face="body", color="text.primary", *, initial=None):
        item = label(parent, text, face, color)
        measure = font.Font(root=parent, font=font_tuple(face)).measure

        def reflow(width):
            lines = []
            for paragraph in text.split("\n"):
                line = ""
                for word in re.findall(r"[\x21-\x7e]+|.", paragraph):
                    if line and measure(line + word) > width:
                        lines.append(line.rstrip())
                        line = ""
                    if line or not word.isspace():
                        line += word
                lines.append(line.rstrip())
            fitted = "\n".join(lines)
            if item.cget("text") != fitted:
                item.configure(text=fitted)

        reflow(initial or self.pane_width - 2 * gap("l"))
        item.bind("<Configure>", lambda event: reflow(event.width))
        return item

    def section(self, parent, title):
        group = frame(parent)
        group.pack(fill="x", pady=(gap("xs"), 0))
        rule(group)
        label(group, title, "bodyStrong").pack(fill="x", pady=(gap("s"), gap("xs")))
        return group

    def context(self, menu, keys):
        title = c.BATCH_SELECTED_FMT.format(count=len(keys)) if len(keys) > 1 else DOCUMENTS[keys[0]].name
        menu.add_command(label=title, state="disabled")
        menu.add_command(label=c.DETAIL_OPEN, command=lambda: self.action(c.DETAIL_OPEN, keys))
        if len(keys) == 1:
            menu.add_command(label=c.DETAIL_OPEN_FOLDER, command=lambda: self.action(c.DETAIL_OPEN_FOLDER, keys))
            menu.add_command(label=c.DETAIL_COPY_PATH, command=lambda: self.copy_path(DOCUMENTS[keys[0]].path))
        menu.add_separator()
        menu.add_command(label=c.DETAIL_EDIT, command=lambda: self.action(c.DETAIL_EDIT, keys))
        submenu = flat_menu(menu)
        fill_menu(submenu, self.ai_choices(keys))
        menu.add_cascade(label=c.BATCH_AI_ACTION, menu=submenu)
        menu.add_separator()
        menu.add_command(label=c.BATCH_DELETE_ACTION, command=lambda: self.action(c.BATCH_DELETE_ACTION, keys))

    def action(self, title, keys=None, *, path=None):
        if isinstance(keys, str):
            keys = (keys,)
        names = "\n".join(doc.name for key, doc in DOCUMENTS.items() if keys and key in keys)
        messagebox.showinfo(title, path or names or title, parent=self.root)

    def delete(self):
        self.action(c.BATCH_DELETE_ACTION, self.table.checked or self.table.viewed)

    def copy_path(self, path):
        self.root.clipboard_clear()
        self.root.clipboard_append(path)

    def cancel_search(self):
        if self.search_job is not None:
            self.root.after_cancel(self.search_job)
            self.search_job = None

    def switch_mode(self, mode):
        self.mode = mode
        self.cancel_search()
        self.search.set_placeholder(c.SEARCH_PLACEHOLDER_AI if mode else c.SEARCH_PLACEHOLDER_LOCAL)
        widgets = (self.only_check, self.only_label, self.only_tip)
        if mode:
            for widget in widgets:
                widget.pack_forget()
        else:
            self.only_check.pack(side="left")
            self.only_label.pack(side="left", padx=(S(4), 0))
            self.only_tip.pack(side="left", padx=gap("s"))
            self.submit()

    def schedule_search(self):
        self.cancel_search()
        if not self.mode:
            self.search_job = self.root.after(250, self.submit)

    def submit(self):
        self.cancel_search()
        self.query = self.search.value.get().strip().casefold()
        self.refresh()

    def pick_type(self, kind):
        if kind != self.kind:
            self.chips[self.kind].set_selected(False)
            self.kind = kind
            self.chips[kind].set_selected(True)
            self.refresh()

    def refresh(self):
        status = c.FILTER_STATUS_OPTIONS[self.status_filter.current()][0]
        sort = c.SORT_OPTIONS[self.sort_filter.current()][0]
        rows = []
        for key, doc in DOCUMENTS.items():
            summary = doc.summary if self.mode or not self.only_name.get() else ""
            words = " ".join((doc.name, *doc.mine, *doc.ai, summary)).casefold()
            if ((self.kind == "all" or doc.kind == self.kind) and (status == "all" or doc.status == status)
                    and self.query in words):
                rows.append((key, doc))
        sort_key, reverse = {"mtime_desc": (lambda item: item[1].modified, True),
                             "name_asc": (lambda item: item[1].name.casefold(), False),
                             "size_desc": (lambda item: item[1].size, True)}[sort]
        rows.sort(key=sort_key, reverse=reverse)
        had_checked = bool(self.table.checked)
        self.table.set_checked(())
        self.table.replace_rows(doc.row(key) for key, doc in rows)
        if self.table.viewed is None:
            if rows:
                self.table.view(rows[0][0])
            else:
                self.show_document(None)
        count = (c.RESULT_COUNT_FMT.format(total=1284, shown=300)
                 if self.kind == status == "all" and not self.query
                 else c.RESULT_COUNT_EXACT_FMT.format(total=len(rows)))
        self.count.configure(text=count)
        if had_checked:
            self.pack_batch()
            label(self.batch, c.BATCH_CLEARED_TOAST, "caption", "text.secondary").pack(side="left", padx=gap("m"))
            self.toast_job = self.root.after(3000, self.hide_toast)

    def hide_toast(self):
        self.toast_job = None
        self.update_batch(())

    def escape(self, event):
        if self.table.checked:
            self.table.set_checked(())
        else:
            self.search.value.set("")
            self.submit()
        return "break"


def window_capture(root, path, width, height):
    """Render the native window, crop invisible resize margins, and encode RGB PNG."""
    import ctypes as ct
    from ctypes import wintypes as wt
    import struct
    import zlib

    user, gdi, dwm = ct.windll.user32, ct.windll.gdi32, ct.windll.dwmapi

    def api(dll, name, result, *arguments):
        function = getattr(dll, name)
        function.restype = result
        function.argtypes = arguments
        return function

    rect_ptr = ct.POINTER(wt.RECT)
    get_window = api(user, "GetAncestor", wt.HWND, wt.HWND, wt.UINT)
    get_rect = api(user, "GetWindowRect", wt.BOOL, wt.HWND, rect_ptr)
    get_frame = api(dwm, "DwmGetWindowAttribute", ct.c_long,
                    wt.HWND, wt.DWORD, ct.c_void_p, wt.DWORD)
    print_window = api(user, "PrintWindow", wt.BOOL, wt.HWND, wt.HDC, wt.UINT)
    acquire_dc = api(user, "GetDC", wt.HDC, wt.HWND)
    release_dc = api(user, "ReleaseDC", ct.c_int, wt.HWND, wt.HDC)
    memory_dc = api(gdi, "CreateCompatibleDC", wt.HDC, wt.HDC)
    bitmap_for = api(gdi, "CreateCompatibleBitmap", wt.HBITMAP, wt.HDC, ct.c_int, ct.c_int)
    select = api(gdi, "SelectObject", wt.HANDLE, wt.HDC, wt.HANDLE)
    delete_bitmap = api(gdi, "DeleteObject", wt.BOOL, wt.HANDLE)
    delete_dc = api(gdi, "DeleteDC", wt.BOOL, wt.HDC)
    get_pixels = api(gdi, "GetDIBits", ct.c_int, wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT,
                     ct.c_void_p, ct.c_void_p, wt.UINT)
    hwnd = get_window(root.winfo_id(), 2)  # GA_ROOT includes the native title bar.

    def bounds():
        outer, visible = wt.RECT(), wt.RECT()
        if not get_rect(hwnd, ct.byref(outer)):
            raise OSError("GetWindowRect failed")
        if get_frame(hwnd, 9, ct.byref(visible), ct.sizeof(visible)):
            visible = outer
        return outer, visible

    for _ in range(3):
        _, visible = bounds()
        new_w = root.winfo_width() + width - (visible.right - visible.left)
        new_h = root.winfo_height() + height - (visible.bottom - visible.top)
        if (new_w, new_h) == (root.winfo_width(), root.winfo_height()):
            break
        root.geometry(f"{new_w}x{new_h}+0+0")
        root.update()
        dwm.DwmFlush()
    outer, visible = bounds()
    if (visible.right - visible.left, visible.bottom - visible.top) != (width, height):
        raise RuntimeError("Windows could not fit the requested capture dimensions")
    full_w, full_h = outer.right - outer.left, outer.bottom - outer.top
    offset_x, offset_y = visible.left - outer.left, visible.top - outer.top
    source = acquire_dc(hwnd)
    if not source:
        raise OSError("GetDC failed")
    target = bitmap = previous = None
    try:
        target = memory_dc(source)
        bitmap = bitmap_for(source, full_w, full_h)
        if not target or not bitmap:
            raise OSError("Compatible DC or bitmap allocation failed")
        previous = select(target, bitmap)
        if not previous or not print_window(hwnd, target, 2):  # PW_RENDERFULLCONTENT
            raise OSError("PrintWindow failed")
        select(target, previous)
        previous = None
        header = ct.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, full_w, -full_h,
                                                     1, 32, 0, 0, 0, 0, 0, 0))
        pixels = ct.create_string_buffer(full_w * full_h * 4)
        if get_pixels(target, bitmap, 0, full_h, pixels, header, 0) != full_h:
            raise OSError("GetDIBits returned an incomplete image")
    finally:
        if previous:
            select(target, previous)
        if bitmap:
            delete_bitmap(bitmap)
        if target:
            delete_dc(target)
        release_dc(hwnd, source)

    raw = pixels.raw
    scanlines = []
    for y in range(offset_y, offset_y + height):
        start = (y * full_w + offset_x) * 4
        bgra = raw[start:start + width * 4]
        rgb = bytearray(width * 3)
        rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
        scanlines.append(b"\0" + rgb)

    def chunk(kind, content):
        return (struct.pack(">I", len(content)) + kind + content
                + struct.pack(">I", zlib.crc32(kind + content)))

    path.write_bytes(b"\x89PNG\r\n\x1a\n"
                     + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(b"".join(scanlines)))
                     + chunk(b"IEND", b""))
    print(f"{path} | {width}x{height} | {path.stat().st_size:,} bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-dir", type=Path, metavar="DIRECTORY")
    args = parser.parse_args()
    if args.capture_dir and sys.platform != "win32":
        parser.error("--capture-dir requires Windows")

    init_dpi_awareness()
    root = tk.Tk()
    sync_scale(root)
    apply_v3_style(root)
    preview = MainPreview(root)
    try:
        width, height = SIZES["window.width"], SIZES["window.height"]
        if args.capture_dir:
            args.capture_dir.mkdir(parents=True, exist_ok=True)
            for size in ((width, height), (1080, 610)):
                # Capture sizes include the title bar; Tk's minimum is client-area based.
                root.minsize(1, 1)
                root.geometry(f"{size[0]}x{size[1]}+0+0")
                root.update()
                root.after_idle(preview.position_sash)
                root.update()
                path = args.capture_dir / f"v3_main_{size[0]}x{size[1]}.png"
                window_capture(root, path, *size)
        else:
            width = min(S(width), int(root.winfo_screenwidth() * .92))
            height = min(S(height), int(root.winfo_screenheight() * .92))
            root.geometry(f"{width}x{height}")
            root.mainloop()
    finally:
        if args.capture_dir:
            root.destroy()


if __name__ == "__main__":
    main()


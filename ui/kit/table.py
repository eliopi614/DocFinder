"""Treeview with independent checked and viewed rows."""
from dataclasses import dataclass
import tkinter as tk
from tkinter import ttk

from ui import copy_text as copy
from ui.theme import COLORS as C, S, SIZES, SPACE, font_tuple
from .widgets import DfCard, icon_image


@dataclass(frozen=True)
class TableRow:
    key: str
    kind: str
    name: str
    status: str
    tags: str
    modified: str
    status_key: str = ""
    size: str = ""
    folder: str = ""


# 异常状态行 → tag 名；底色优先级低于 viewed / checked
MOOD_ROWS = {"read_failed": "warning", "ai_failed": "danger", "rate_limited": "danger"}
BASE_COLUMNS = ("name", "status", "tags", "mtime")
OPTIONAL_COLUMNS = ("size", "folder")
ALL_COLUMNS = (*BASE_COLUMNS, *OPTIONAL_COLUMNS)


def flat_menu(parent):
    return tk.Menu(parent, tearoff=False, bg=C["bg.surface"], fg=C["text.primary"],
                   activebackground=C["primary.soft"], activeforeground=C["primary"],
                   disabledforeground=C["text.tertiary"], font=font_tuple("body"),
                   relief="flat", bd=S(1), activeborderwidth=0)


class DfTable(DfCard):
    def __init__(self, parent, *, on_view=None, on_check=None, on_open=None,
                 on_context=None, on_hover=None, on_check_menu=None,
                 on_columns_change=None, extra_columns=()):
        super().__init__(parent)
        self.on_view, self.on_check = on_view, on_check
        self.on_open, self.on_context = on_open, on_context
        self.on_hover = on_hover
        self.on_check_menu = on_check_menu
        self.on_columns_change = on_columns_change
        self.rows = {}
        self.checked = set()
        self.viewed = self.anchor = self.hovered = None
        self.row_images = {}
        self._total_matched = 0
        self._total_checked = 0
        self._extra_columns = [col for col in extra_columns if col in OPTIONAL_COLUMNS]
        self.tree = tree = ttk.Treeview(self, columns=ALL_COLUMNS, show="tree headings",
                                        style="Df.Treeview", selectmode="none")
        col_specs = (
            ("#0", SIZES["col.checkType"], "", False),
            ("name", SIZES["col.nameMin"], copy.TABLE_COL_NAME, True),
            ("status", SIZES["col.status"], copy.TABLE_COL_STATUS, False),
            ("tags", SIZES["col.tags"], copy.TABLE_COL_TAGS, False),
            ("mtime", SIZES["col.mtime"], copy.TABLE_COL_MTIME, False),
            ("size", 84, copy.TABLE_COL_SIZE, False),
            ("folder", 200, copy.TABLE_COL_FOLDER, False),
        )
        for column, base_w, text, stretch in col_specs:
            width = S(base_w)
            tree.column(column, width=width, minwidth=width, stretch=stretch)
            tree.heading(column, text=text, anchor="w")
        tree.column("#0", anchor="w")
        tree.heading("#0", text="▾", command=self._check_menu)
        self._apply_display_columns()
        for tag, color in (("viewed", "bg.focusRow"), ("checked", "bg.checkedRow"),
                           ("hovered", "bg.hover"), ("warning", "bg.warningRow"),
                           ("danger", "bg.dangerRow"), ("plain", "bg.surface")):
            tree.tag_configure(tag, background=C[color])
        self.scrollbar = ttk.Scrollbar(self, style="Df.Vertical.TScrollbar", orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=self._scroll_changed)
        tree.pack(fill="both", expand=True)
        tree.bind("<Button-1>", self._click)
        tree.bind("<Double-1>", self._double_click)
        tree.bind("<Button-3>", self._context)
        tree.bind("<Motion>", self._motion)
        tree.bind("<Leave>", lambda e: self._hover(None))
        tree.bind("<space>", lambda e: self._keyboard_check())
        tree.bind("<Control-a>", lambda e: self._keyboard_all())
        tree.bind("<Return>", lambda e: self.open_viewed())
        tree.bind("<Up>", lambda e: self._step(-1))
        tree.bind("<Down>", lambda e: self._step(1))
        self._header()

    def _apply_display_columns(self):
        visible = (*BASE_COLUMNS, *(col for col in OPTIONAL_COLUMNS if col in self._extra_columns))
        self.tree.configure(displaycolumns=visible)

    def set_extra_columns(self, cols):
        normalized = [col for col in OPTIONAL_COLUMNS if col in set(cols)]
        if normalized != self._extra_columns:
            self._extra_columns = normalized
            self._apply_display_columns()
            if self.on_columns_change:
                self.on_columns_change(tuple(self._extra_columns))

    def extra_columns(self):
        return tuple(self._extra_columns)

    def set_header_counts(self, total_checked, total_matched):
        self._total_checked = max(0, int(total_checked))
        self._total_matched = max(0, int(total_matched))
        self._header()

    @staticmethod
    def _values(row):
        return (row.name, row.status, row.tags, row.modified, row.size, row.folder)

    def replace_rows(self, rows):
        """Incremental diff update of visible rows to prevent full-table flicker."""
        incoming = list(rows)
        new_map = {row.key: row for row in incoming}
        new_keys = [row.key for row in incoming]
        old_keys = list(self.tree.get_children())
        old_set = set(old_keys)
        new_set = set(new_keys)

        removed = old_set - new_set
        if removed:
            self.tree.delete(*removed)

        old_rows = self.rows
        self.rows = new_map
        self.checked.intersection_update(self.rows)
        if self.anchor not in self.rows:
            self.anchor = None
        if self.hovered not in self.rows:
            self.hovered = None
        if self.viewed not in self.rows:
            self.viewed = None

        for index, row in enumerate(incoming):
            key = row.key
            vals = self._values(row)
            if key not in old_set:
                self.tree.insert("", index, iid=key, values=vals)
                self._paint(key)
            else:
                if self.tree.index(key) != index:
                    self.tree.move(key, "", index)
                prev = old_rows.get(key)
                if prev != row:
                    self.tree.item(key, values=vals)
                    self._paint(key)
        self._total_matched = max(self._total_matched, len(self.rows))
        self._total_checked = len(self.checked)
        self._header()

    def update_row(self, row):
        """Update a single existing row in place without disturbing scroll or selection."""
        if row.key not in self.rows:
            return
        self.rows[row.key] = row
        self.tree.item(row.key, values=self._values(row))
        self._paint(row.key)

    def _paint(self, key):
        if key in self.rows:
            checked = key in self.checked
            if key == self.viewed:
                tag = "viewed"
            elif checked:
                tag = "checked"
            elif key == self.hovered:
                tag = "hovered"
            else:
                # 异常行底色最柔和，优先级严格低于查看行与勾选行。
                tag = MOOD_ROWS.get(self.rows[key].status_key, "plain")
            image = self._row_image(self.rows[key].kind, checked, key == self.viewed)
            self.tree.item(key, image=image, tags=(tag,))

    def _row_image(self, kind, checked, viewed):
        key = kind, checked, viewed
        if key not in self.row_images:
            source = icon_image(self, f"row_{'checked' if checked else 'unchecked'}_{kind}")
            height = S(SIZES["row.height"])
            inset = S(SPACE["s"])
            result = tk.PhotoImage(master=self, width=S(SIZES["col.checkType"]), height=height)
            result.tk.call(str(result), "copy", str(source), "-to",
                           inset, (height - source.height()) // 2)
            if viewed:
                result.put(C["primary"], to=(0, 0, S(SPACE["xs"] - 1), height))
            self.row_images[key] = result
        return self.row_images[key]

    def _scroll_changed(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.pack_forget()
        elif not self.scrollbar.winfo_manager():
            self.scrollbar.pack(side="right", fill="y", before=self.tree)

    def _header(self):
        total = max(self._total_matched, len(self.rows))
        checked = max(self._total_checked, len(self.checked))
        state = "unchecked"
        if checked:
            state = "checked" if total > 0 and checked >= total else "mixed"
        self.tree.heading("#0", image=icon_image(self, f"header_{state}"))

    def set_checked(self, keys, *, notify=True):
        before = self.checked
        self.checked = set(keys).intersection(self.rows)
        self._total_checked = len(self.checked)
        if not self.checked:
            self.anchor = None
        for key in before ^ self.checked:
            self._paint(key)
        self._header()
        if notify and before != self.checked and self.on_check:
            self.on_check(frozenset(self.checked))

    def view(self, key, *, notify=True):
        if key != self.viewed:
            before, self.viewed = self.viewed, key
            self._paint(before)
            self._paint(key)
            if notify and self.on_view:
                self.on_view(key)

    def _toggle(self, key):
        self.set_checked(self.checked ^ {key})
        self.anchor = key if self.checked else None

    def _checkbox_hit(self, event):
        start = S(SPACE["s"])
        return (self.tree.identify_column(event.x) == "#0"
                and start <= event.x < start + icon_image(self, "header_unchecked").width())

    def _click(self, event):
        key = self.tree.identify_row(event.y)
        if not key or self.tree.identify_region(event.x, event.y) == "heading":
            return None
        self.tree.focus_set()
        if event.state & 1 and self.anchor in self.rows:
            keys = tuple(self.rows)
            first, last = sorted((keys.index(self.anchor), keys.index(key)))
            self.set_checked(self.checked.union(keys[first:last + 1]))
        elif event.state & 4:
            self.view(key)
            self._toggle(key)
        elif self._checkbox_hit(event):
            self._toggle(key)
        else:
            self.view(key)
        return "break"

    def _motion(self, event):
        self._hover(self.tree.identify_row(event.y))
        self.tree.configure(cursor="hand2" if self.hovered and self._checkbox_hit(event) else "")

    def _hover(self, key):
        if key != self.hovered:
            before, self.hovered = self.hovered, key
            self._paint(before)
            self._paint(key)
            if self.on_hover:
                self.on_hover(key)

    def _step(self, offset):
        keys = tuple(self.rows)
        if keys:
            index = keys.index(self.viewed) + offset if self.viewed in self.rows else 0
            key = keys[max(0, min(index, len(keys) - 1))]
            self.view(key)
            self.tree.see(key)
        return "break"

    def _keyboard_check(self):
        if self.viewed is not None:
            self._toggle(self.viewed)
        return "break"

    def _keyboard_all(self):
        if self.on_check_menu:
            self.on_check_menu("visible")
        else:
            self.set_checked(self.rows)
        return "break"

    def open_viewed(self):
        if self.viewed is not None and self.on_open:
            self.on_open(self.viewed)
        return "break"

    def _double_click(self, event):
        key = self.tree.identify_row(event.y)
        if key:
            if not self._checkbox_hit(event):
                self.view(key)
                return self.open_viewed()
            return "break"
        return None

    def _context(self, event):
        region = self.tree.identify_region(event.x, event.y)
        if region == "heading":
            self._header_columns_menu(event)
            return
        key = self.tree.identify_row(event.y)
        if key and self.on_context:
            menu = flat_menu(self)
            targets = tuple(k for k in self.rows if k in self.checked) if (
                key in self.checked and len(self.checked) >= 2) else (key,)
            self.on_context(menu, targets, key)
            menu.post(event.x_root, event.y_root)
            menu.bind("<Unmap>", lambda e: menu.after_idle(menu.destroy))

    def _header_columns_menu(self, event):
        menu = flat_menu(self)
        for col, label_text in (("size", copy.DETAIL_MORE_SHOW_COL_SIZE),
                                ("folder", copy.DETAIL_MORE_SHOW_COL_FOLDER)):
            shown = col in self._extra_columns
            prefix = "✓ " if shown else "   "

            def toggle(column=col, currently=shown):
                cols = list(self._extra_columns)
                if currently and column in cols:
                    cols.remove(column)
                elif not currently and column not in cols:
                    cols.append(column)
                self.set_extra_columns(cols)

            menu.add_command(label=prefix + label_text, command=toggle)
        menu.post(event.x_root, event.y_root)
        menu.bind("<Unmap>", lambda e: menu.after_idle(menu.destroy))

    def _check_menu(self):
        menu = flat_menu(self)
        total = max(self._total_matched, len(self.rows))
        if self.on_check_menu:
            items = (
                (copy.CHECK_MENU_VISIBLE, "visible"),
                (copy.CHECK_MENU_TOP_100, "top_100"),
                (copy.CHECK_MENU_TOP_200, "top_200"),
                (copy.CHECK_MENU_TOP_500, "top_500"),
                (copy.CHECK_MENU_ALL_MATCHED.format(total=total), "all_matched"),
            )
            for label_text, action in items:
                menu.add_command(label=label_text, command=lambda a=action: self.on_check_menu(a))
            menu.add_separator()
            menu.add_command(label=copy.CHECK_MENU_CLEAR, command=lambda: self.on_check_menu("clear"))
        else:
            keys = tuple(self.rows)
            for label_text, count in ((copy.CHECK_MENU_VISIBLE, len(keys)),
                                      (copy.CHECK_MENU_TOP_100, 100),
                                      (copy.CHECK_MENU_TOP_200, 200),
                                      (copy.CHECK_MENU_TOP_500, 500),
                                      (copy.CHECK_MENU_ALL_MATCHED.format(total=len(keys)), len(keys))):
                menu.add_command(label=label_text, command=lambda n=count: self.set_checked(keys[:n]))
            menu.add_separator()
            menu.add_command(label=copy.CHECK_MENU_CLEAR, command=lambda: self.set_checked(()))
        menu.post(self.tree.winfo_rootx(), self.tree.winfo_rooty() + S(SIZES["row.height"]))
        menu.bind("<Unmap>", lambda e: menu.after_idle(menu.destroy))


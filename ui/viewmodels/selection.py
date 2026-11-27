"""统一选择模型：查看与勾选分离、范围勾选、副本与右键作用对象判定。

纯逻辑模块：不导入 tkinter，不做磁盘 IO。界面层只负责把事件转成这里的调用，
并把返回的文案/计数渲染到列表、吸底批量条与右键菜单。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable, Mapping

from ui import copy_text as copy

VISIBLE_LIMIT = 300


@dataclass(frozen=True)
class ContextMenuTarget:
    """右键菜单本次作用的对象。"""

    is_batch: bool
    target_ids: tuple[str, ...]
    header_text: str


@dataclass(frozen=True)
class SelectionSummary:
    """吸底批量操作条需要的全部计数与文案。"""

    total_checked: int
    visible_checked: int
    hidden_checked: int
    folded_duplicate_rows: int
    total_duplicate_copies: int
    banner_text: str
    duplicate_hint: str


@dataclass(frozen=True)
class DeleteScope:
    """删除动作的作用范围。"""

    target_ids: tuple[str, ...]
    is_batch: bool
    uses_focus: bool


class SelectionViewModel:
    """搜索结果列表的选择状态。

    只保存 ID / 规范化 path key，不保存整行对象；勾选数量可以超过
    ``visible_limit``（默认 300），超出的部分由 ``summary()`` 计入隐藏计数。
    """

    def __init__(self, *, visible_limit: int = VISIBLE_LIMIT) -> None:
        self.visible_limit = max(0, int(visible_limit))
        self.matched_ids: list[str] = []
        self.checked_ids: set[str] = set()
        self.focused_id: str | None = None
        self.last_checked_id: str | None = None
        self.filter_signature: object = None
        self.duplicate_counts: dict[str, int] = {}
        self.duplicate_paths_map: dict[str, list[str]] = {}

    # ------------------------------------------------------------------
    # 结果与筛选
    # ------------------------------------------------------------------
    def set_results(
        self,
        matched_ids: Iterable[str],
        *,
        filter_signature: object,
        visible_limit: int = VISIBLE_LIMIT,
        duplicate_counts: Mapping[str, int] | None = None,
        duplicate_paths_map: Mapping[str, Iterable[str]] | None = None,
    ) -> bool:
        """载入新的筛选结果，返回是否因筛选条件变化而自动清空勾选。"""
        previous = self.filter_signature
        cleared = False
        if previous is not None and filter_signature != previous and self.checked_ids:
            self.checked_ids.clear()
            cleared = True

        self.matched_ids = list(dict.fromkeys(matched_ids))
        self.filter_signature = filter_signature
        self.visible_limit = max(0, int(visible_limit))
        self.duplicate_counts = dict(duplicate_counts or {})
        self.duplicate_paths_map = {
            key: list(paths) for key, paths in (duplicate_paths_map or {}).items()
        }

        present = set(self.matched_ids)
        self.checked_ids &= present
        if self.focused_id not in present:
            self.focused_id = None
        if self.last_checked_id not in present:
            self.last_checked_id = None
        return cleared

    # ------------------------------------------------------------------
    # 查看与勾选
    # ------------------------------------------------------------------
    def focus_row(self, item_id: str) -> bool:
        """单击行：只改查看行，不碰勾选。"""
        if item_id not in self.matched_ids:
            return False
        self.focused_id = item_id
        return True

    def toggle_check(self, item_id: str, *, also_focus: bool = False) -> bool:
        """切换单行勾选，返回切换后的状态。Ctrl+单击传 ``also_focus=True``。"""
        if item_id in self.checked_ids:
            self.checked_ids.discard(item_id)
            checked = False
        else:
            self.checked_ids.add(item_id)
            self.last_checked_id = item_id
            checked = True
        if also_focus:
            self.focus_row(item_id)
        return checked

    def range_select(self, target_id: str) -> list[str]:
        """Shift+单击：从上次勾选行到目标行，在 matched 顺序上整段勾选。"""
        if target_id not in self.matched_ids:
            return []
        anchor = self.last_checked_id
        if anchor is None or anchor not in self.matched_ids:
            self.checked_ids.add(target_id)
            self.last_checked_id = target_id
            return [target_id]

        start = self.matched_ids.index(anchor)
        end = self.matched_ids.index(target_id)
        if start > end:
            start, end = end, start
        newly_checked = [
            item_id
            for item_id in self.matched_ids[start:end + 1]
            if item_id not in self.checked_ids
        ]
        self.checked_ids.update(newly_checked)
        return newly_checked

    def select_visible(self) -> int:
        """勾选当前显示的前 ``visible_limit`` 条。"""
        return self.select_top_n(self.visible_limit)

    def select_top_n(self, n: int) -> int:
        """按当前排序勾选前 N 条（100/200/500 等，超出总数则取全部）。"""
        count = len(self.matched_ids) if n >= len(self.matched_ids) else max(0, int(n))
        self.checked_ids.update(self.matched_ids[:count])
        if count:
            self.last_checked_id = self.matched_ids[count - 1]
        return count

    def select_all_matched(self) -> int:
        """勾选全部筛选结果；即使超过 300 条也只保存 ID。"""
        self.checked_ids.update(self.matched_ids)
        if self.matched_ids:
            self.last_checked_id = self.matched_ids[-1]
        return len(self.matched_ids)

    def uncheck(self, item_id: str) -> bool:
        if item_id not in self.checked_ids:
            return False
        self.checked_ids.discard(item_id)
        return True

    def clear_selection(self) -> None:
        self.checked_ids.clear()
        self.last_checked_id = None

    def handle_escape(self) -> str:
        """Esc 两段式：先清空勾选，再清空搜索。"""
        if self.checked_ids:
            self.clear_selection()
            return "cleared_selection"
        return "clear_search"

    # ------------------------------------------------------------------
    # 删除 / 菜单作用对象
    # ------------------------------------------------------------------
    def delete_target_ids(self) -> list[str]:
        """优先勾选，其次查看行。"""
        if self.checked_ids:
            return self._checked_in_order()
        if self.focused_id is not None:
            return [self.focused_id]
        return []

    def delete_scope(self) -> DeleteScope:
        targets = self.delete_target_ids()
        return DeleteScope(
            target_ids=tuple(targets),
            is_batch=bool(self.checked_ids) and len(targets) >= 2,
            uses_focus=not self.checked_ids and bool(targets),
        )

    def resolve_context_target(
        self,
        clicked_id: str,
        name_lookup: Callable[[str], str] | Mapping[str, str] | None = None,
    ) -> ContextMenuTarget:
        """判断右键菜单是批量对象还是单个文件，且不改变勾选状态。"""
        if clicked_id in self.checked_ids and len(self.checked_ids) >= 2:
            return ContextMenuTarget(
                is_batch=True,
                target_ids=tuple(self._checked_in_order()),
                header_text=f"对已勾选的 {len(self.checked_ids)} 个文件",
            )
        return ContextMenuTarget(
            is_batch=False,
            target_ids=(clicked_id,),
            header_text=f"对『{self._lookup_name(clicked_id, name_lookup)}』",
        )

    def _lookup_name(
        self,
        item_id: str,
        name_lookup: Callable[[str], str] | Mapping[str, str] | None,
    ) -> str:
        if name_lookup is None:
            return item_id
        if callable(name_lookup):
            return str(name_lookup(item_id))
        return str(name_lookup.get(item_id, item_id))

    def _checked_in_order(self) -> list[str]:
        ordered = [item_id for item_id in self.matched_ids if item_id in self.checked_ids]
        extras = sorted(self.checked_ids.difference(ordered))
        return ordered + extras

    # ------------------------------------------------------------------
    # 汇总与作用路径
    # ------------------------------------------------------------------
    def _visible_ids(self) -> list[str]:
        return self.matched_ids[:self.visible_limit]

    def summary(self) -> SelectionSummary:
        total = len(self.checked_ids)
        visible = sum(1 for item_id in self._visible_ids() if item_id in self.checked_ids)
        hidden = total - visible

        duplicate_rows = 0
        duplicate_copies = 0
        for item_id in self.checked_ids:
            copies = self.duplicate_counts.get(item_id, 0)
            if copies > 0:
                duplicate_rows += 1
                duplicate_copies += copies

        if hidden > 0:
            banner = copy.BATCH_OVERFLOW_FMT.format(count=total, hidden=hidden)
        else:
            banner = copy.BATCH_SELECTED_FMT.format(count=total)
        hint = (
            copy.BATCH_DUPLICATE_HINT_FMT.format(count=duplicate_rows)
            if duplicate_rows
            else ""
        )
        return SelectionSummary(
            total_checked=total,
            visible_checked=visible,
            hidden_checked=hidden,
            folded_duplicate_rows=duplicate_rows,
            total_duplicate_copies=duplicate_copies,
            banner_text=banner,
            duplicate_hint=hint,
        )

    def resolve_action_targets(
        self,
        item_ids: Iterable[str],
        *,
        include_duplicates: bool = False,
    ) -> list[str]:
        """把代表行展开成实际作用路径；副本只有显式要求时才展开。"""
        targets = list(dict.fromkeys(item_ids))
        if not include_duplicates:
            return targets
        for item_id in tuple(targets):
            targets.extend(self.duplicate_paths_map.get(item_id, ()))
        return list(dict.fromkeys(targets))

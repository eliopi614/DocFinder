"""Phase 2 纯逻辑 ViewModel 单元测试（selection / library_vm）。"""

from __future__ import annotations

import os
import unittest

from ui import copy_text as copy
from ui.viewmodels.library_vm import (
    AI_IGNORED,
    AI_RECOMMENDED,
    AI_REVIEW,
    MODE_AI,
    MODE_ALL,
    MODE_MANUAL,
    PAGE_SIZE,
    LibraryViewModel,
)
from ui.viewmodels.selection import SelectionViewModel

HERE = os.path.dirname(os.path.abspath(__file__))
VIEWMODEL_DIR = os.path.join(os.path.dirname(HERE), "ui", "viewmodels")


def ids(count: int, prefix: str = "id") -> list[str]:
    return [f"{prefix}{index}" for index in range(count)]


def candidate(index: int, *, category: str = "word", suggestion: str = "") -> dict:
    return {
        "path": f"F:/docs/file{index}.docx",
        "name": f"file{index}.docx",
        "category": category,
        "size": 1024 + index,
        "mtime": 1_700_000_000 + index,
        "ai_suggestion": suggestion,
    }


class SelectionViewModelTests(unittest.TestCase):
    def make(self, count: int = 5, **kwargs) -> SelectionViewModel:
        vm = SelectionViewModel()
        vm.set_results(ids(count), filter_signature="sig", **kwargs)
        return vm

    def test_focus_row_does_not_touch_checked(self):
        vm = self.make()
        vm.toggle_check("id1")
        vm.focus_row("id3")
        self.assertEqual(vm.focused_id, "id3")
        self.assertEqual(vm.checked_ids, {"id1"})

    def test_ctrl_click_toggles_and_focuses(self):
        vm = self.make()
        self.assertTrue(vm.toggle_check("id2", also_focus=True))
        self.assertEqual(vm.focused_id, "id2")
        self.assertIn("id2", vm.checked_ids)
        self.assertFalse(vm.toggle_check("id2", also_focus=True))
        self.assertNotIn("id2", vm.checked_ids)

    def test_shift_click_range_selects_in_matched_order(self):
        vm = self.make()
        vm.toggle_check("id1")
        added = vm.range_select("id3")
        self.assertEqual(added, ["id2", "id3"])
        self.assertEqual(vm.checked_ids, {"id1", "id2", "id3"})
        # 反向范围同样有效
        vm.last_checked_id = "id4"
        vm.range_select("id2")
        self.assertEqual(vm.checked_ids, {"id1", "id2", "id3", "id4"})

    def test_500_checked_reports_hidden_and_overflow_banner(self):
        vm = self.make(500)
        vm.select_all_matched()
        summary = vm.summary()
        self.assertEqual(summary.total_checked, 500)
        self.assertEqual(summary.visible_checked, 300)
        self.assertEqual(summary.hidden_checked, 200)
        self.assertEqual(summary.banner_text, copy.BATCH_OVERFLOW_FMT.format(count=500, hidden=200))
        self.assertEqual(len(vm.checked_ids), 500)

    def test_filter_change_clears_checked_and_reports_toast_flag(self):
        vm = self.make()
        vm.select_all_matched()
        cleared = vm.set_results(ids(3, "new"), filter_signature="sig2")
        self.assertTrue(cleared)
        self.assertEqual(vm.checked_ids, set())
        self.assertEqual(vm.matched_ids, ids(3, "new"))
        self.assertTrue(copy.BATCH_CLEARED_TOAST)
        # 同一个筛选条件再载入不会误清空
        vm.select_all_matched()
        self.assertFalse(vm.set_results(ids(3, "new"), filter_signature="sig2"))
        self.assertEqual(len(vm.checked_ids), 3)

    def test_set_results_keeps_only_present_ids(self):
        vm = self.make()
        vm.select_all_matched()
        vm.set_results(["id0", "id1"], filter_signature="sig")
        self.assertEqual(vm.checked_ids, {"id0", "id1"})
        self.assertIsNone(vm.focused_id)

    def test_escape_clears_selection_then_search(self):
        vm = self.make()
        self.assertEqual(vm.handle_escape(), "clear_search")
        vm.toggle_check("id0")
        self.assertEqual(vm.handle_escape(), "cleared_selection")
        self.assertEqual(vm.checked_ids, set())
        self.assertEqual(vm.handle_escape(), "clear_search")

    def test_delete_targets_prefer_checked_then_focused(self):
        vm = self.make()
        self.assertEqual(vm.delete_target_ids(), [])
        vm.focus_row("id2")
        self.assertEqual(vm.delete_target_ids(), ["id2"])
        vm.toggle_check("id4")
        vm.toggle_check("id1")
        self.assertEqual(vm.delete_target_ids(), ["id1", "id4"])
        scope = vm.delete_scope()
        self.assertTrue(scope.is_batch)
        self.assertFalse(scope.uses_focus)

    def test_action_targets_do_not_expand_duplicates_by_default(self):
        vm = self.make(
            3,
            duplicate_counts={"id0": 2},
            duplicate_paths_map={"id0": ["F:/docs/copyA.docx", "F:/docs/copyB.docx"]},
        )
        self.assertEqual(vm.resolve_action_targets(["id0"]), ["id0"])
        expanded = vm.resolve_action_targets(["id0"], include_duplicates=True)
        self.assertEqual(
            expanded,
            ["id0", "F:/docs/copyA.docx", "F:/docs/copyB.docx"],
        )
        # 去重后不会重复追加
        self.assertEqual(
            vm.resolve_action_targets(["id0", "F:/docs/copyA.docx"], include_duplicates=True),
            expanded,
        )

    def test_summary_counts_folded_duplicates(self):
        vm = self.make(
            350,
            duplicate_counts={"id0": 2, "id1": 3},
        )
        vm.select_all_matched()
        summary = vm.summary()
        self.assertEqual(summary.folded_duplicate_rows, 2)
        self.assertEqual(summary.total_duplicate_copies, 5)
        self.assertEqual(summary.duplicate_hint, copy.BATCH_DUPLICATE_HINT_FMT.format(count=2))
        self.assertEqual(summary.banner_text, copy.BATCH_OVERFLOW_FMT.format(count=350, hidden=50))

    def test_no_duplicates_has_empty_hint(self):
        vm = self.make()
        vm.select_all_matched()
        summary = vm.summary()
        self.assertEqual(summary.duplicate_hint, "")
        self.assertEqual(summary.banner_text, copy.BATCH_SELECTED_FMT.format(count=5))

    def test_context_menu_batch_when_clicked_inside_selection(self):
        vm = self.make(5)
        for item_id in ("id3", "id0", "id2"):
            vm.toggle_check(item_id)
        target = vm.resolve_context_target("id0", {"id0": "report.docx"})
        self.assertTrue(target.is_batch)
        self.assertEqual(target.target_ids, ("id0", "id2", "id3"))
        self.assertEqual(target.header_text, "对已勾选的 3 个文件")
        # 右键判定不改变勾选
        self.assertEqual(vm.checked_ids, {"id0", "id2", "id3"})

    def test_context_menu_single_when_clicked_outside_selection(self):
        vm = self.make(5)
        vm.toggle_check("id0")
        vm.toggle_check("id1")
        target = vm.resolve_context_target("id4", {"id4": "合同.pdf"})
        self.assertFalse(target.is_batch)
        self.assertEqual(target.target_ids, ("id4",))
        self.assertEqual(target.header_text, "对『合同.pdf』")
        self.assertEqual(vm.checked_ids, {"id0", "id1"})

    def test_context_menu_single_with_one_checked(self):
        vm = self.make(3)
        vm.toggle_check("id1")
        target = vm.resolve_context_target("id1")
        self.assertFalse(target.is_batch)
        self.assertEqual(target.target_ids, ("id1",))
        self.assertEqual(target.header_text, "对『id1』")

    def test_select_visible_top_n_and_uncheck(self):
        vm = self.make(650)
        self.assertEqual(vm.select_visible(), 300)
        self.assertEqual(len(vm.checked_ids), 300)
        vm.clear_selection()
        self.assertEqual(vm.select_top_n(100), 100)
        self.assertEqual(len(vm.checked_ids), 100)
        self.assertEqual(vm.select_top_n(2000), 650)
        self.assertTrue(vm.uncheck("id0"))
        self.assertEqual(len(vm.checked_ids), 649)
        self.assertFalse(vm.uncheck("missing"))


class LibraryViewModelTests(unittest.TestCase):
    def test_folder_deduplicates_and_toggles_watch(self):
        vm = LibraryViewModel()
        self.assertTrue(vm.add_folder("F:/docs/work"))
        self.assertFalse(vm.add_folder("f:/DOCS/work"))
        self.assertTrue(vm.add_folder("F:/docs/other"))
        self.assertEqual(len(vm.scan_dirs()), 2)
        self.assertEqual(vm.watch_dirs(), [])

        self.assertTrue(vm.toggle_watch("F:/docs/work"))
        self.assertEqual(
            vm.watch_dirs(),
            [os.path.normpath(os.path.abspath("F:/docs/work"))],
        )
        self.assertFalse(vm.toggle_watch("f:/docs/work"))
        self.assertEqual(vm.watch_dirs(), [])

        self.assertTrue(vm.remove_folder("F:/docs/other"))
        self.assertFalse(vm.remove_folder("F:/docs/missing"))
        self.assertEqual(len(vm.scan_dirs()), 1)

    def test_ai_mode_disabled_when_ai_off(self):
        vm = LibraryViewModel()
        enabled, reason = vm.is_mode_enabled(MODE_AI, ai_enabled=False)
        self.assertFalse(enabled)
        self.assertEqual(reason, "需启用 AI")
        ok, reason = vm.set_mode(MODE_AI, ai_enabled=False)
        self.assertFalse(ok)
        self.assertEqual(reason, "需启用 AI")
        self.assertEqual(vm.mode, MODE_ALL)
        self.assertTrue(vm.set_mode(MODE_AI, ai_enabled=True)[0])
        self.assertEqual(vm.mode, MODE_AI)

    def test_default_extensions_cover_seven_office_types(self):
        vm = LibraryViewModel()
        self.assertEqual(
            vm.enabled_extensions,
            frozenset({".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".pdf"}),
        )
        self.assertFalse(vm.toggle_category("pdf"))
        self.assertNotIn(".pdf", vm.enabled_extensions)
        self.assertTrue(vm.toggle_category("pdf"))
        self.assertEqual(vm.add_custom_extension("TXT"), ".txt")
        self.assertEqual(vm.add_custom_extension(".txt"), ".txt")
        self.assertIn(".txt", vm.enabled_extensions)
        self.assertEqual(len(vm.custom_extensions), 1)

    def test_mode_all_checks_every_candidate(self):
        vm = LibraryViewModel()
        count = vm.load_candidates([candidate(i) for i in range(4)], skipped_existing=2)
        self.assertEqual(count, 4)
        self.assertEqual(len(vm.checked_paths), 4)
        self.assertEqual(vm.skipped_existing, 2)
        self.assertEqual(vm.category_counts(), {"word": 4})

    def test_mode_ai_checks_only_recommended(self):
        vm = LibraryViewModel(mode=MODE_AI)
        vm.load_candidates([
            candidate(0, suggestion=AI_RECOMMENDED),
            candidate(1, suggestion=AI_REVIEW),
            candidate(2, suggestion=AI_IGNORED),
            candidate(3, suggestion=""),
        ])
        self.assertEqual([c.path for c in vm.checked_candidates()], ["F:/docs/file0.docx"])

    def test_mode_manual_checks_nothing(self):
        vm = LibraryViewModel(mode=MODE_MANUAL)
        vm.load_candidates([candidate(i, suggestion=AI_RECOMMENDED) for i in range(3)])
        self.assertEqual(vm.checked_paths, set())
        self.assertEqual(len(vm.get_page().entries), 3)

    def test_650_candidates_paginate_and_keep_cross_page_checks(self):
        vm = LibraryViewModel()
        vm.load_candidates([candidate(i) for i in range(650)])
        vm.clear_checked()
        page = vm.get_page()
        self.assertEqual(page.page_index, 1)
        self.assertEqual(page.total_pages, 3)
        self.assertEqual(len(page.entries), PAGE_SIZE)
        self.assertEqual(page.total_count, 650)

        vm.toggle_check(page.entries[0].path)
        vm.toggle_check(page.entries[-1].path)
        last = vm.go_to_page(3)
        self.assertEqual(last.page_index, 3)
        self.assertEqual(len(last.entries), 50)
        self.assertEqual(last.checked_count, 2)
        # 翻页不会丢掉勾选
        back = vm.previous_page()
        self.assertEqual(back.page_index, 2)
        self.assertEqual(vm.get_page(1).checked_count, 2)
        self.assertEqual(len(vm.checked_paths), 2)

    def test_header_actions_current_page_all_ai_and_clear(self):
        vm = LibraryViewModel(mode=MODE_MANUAL)
        vm.load_candidates([
            candidate(i, suggestion=AI_RECOMMENDED if i % 10 == 0 else "")
            for i in range(650)
        ])
        self.assertEqual(vm.check_current_page(), 300)
        self.assertEqual(len(vm.checked_paths), 300)
        self.assertEqual(vm.check_all(), 650)
        self.assertEqual(len(vm.checked_paths), 650)
        vm.clear_checked()
        self.assertEqual(vm.check_ai_recommended(), 65)
        self.assertEqual(len(vm.checked_paths), 65)

    def test_apply_ai_batch_updates_suggestions_and_checks_confirmed(self):
        vm = LibraryViewModel(mode=MODE_MANUAL)
        vm.load_candidates([candidate(i) for i in range(3)])
        counts = vm.apply_ai_batch({
            "work_confirmed": [{"path": "F:/docs/file0.docx"}],
            "need_review": [{"path": "F:/docs/file1.docx"}],
            "ignored": [{"path": "F:/docs/file2.docx"}],
        })
        self.assertEqual(counts, {"recommended": 1, "review": 1, "ignored": 1})
        suggestions = {c.path: c.ai_suggestion for c in vm.get_page().entries}
        self.assertEqual(suggestions["F:/docs/file0.docx"], AI_RECOMMENDED)
        self.assertEqual(suggestions["F:/docs/file1.docx"], AI_REVIEW)
        self.assertEqual(suggestions["F:/docs/file2.docx"], AI_IGNORED)
        self.assertEqual(len(vm.checked_paths), 1)

    def test_mode_switch_clears_old_scan_results(self):
        vm = LibraryViewModel()
        vm.load_candidates([candidate(i) for i in range(5)])
        self.assertTrue(vm.set_mode(MODE_MANUAL)[0])
        self.assertEqual(vm.get_page().total_count, 0)
        self.assertEqual(vm.checked_paths, set())
        self.assertFalse(vm.scanned)
        self.assertEqual(vm.can_import()[0], False)

    def test_can_import_and_close_confirmation(self):
        vm = LibraryViewModel(mode=MODE_MANUAL)
        vm.load_candidates([candidate(i) for i in range(3)])
        self.assertEqual(vm.can_import(), (False, "先勾选要收录的文件"))
        self.assertEqual(vm.should_confirm_close(), (False, ""))
        vm.check_all()
        self.assertEqual(vm.can_import(), (True, "收录 3 个文件"))
        self.assertEqual(vm.should_confirm_close(), (True, "有 3 个勾选的文件还没收录，确定关闭？"))

    def test_build_import_summary(self):
        vm = LibraryViewModel()
        summary = vm.build_import_summary(
            {"added": 5, "skipped": 2, "failed": ["F:/a.docx", "F:/b.docx"]},
            empty_count=1,
            read_failed_count=3,
        )
        self.assertEqual(summary.added, 5)
        self.assertEqual(summary.skipped, 2)
        self.assertEqual(summary.empty, 1)
        self.assertEqual(summary.read_failed, 3)
        self.assertEqual(summary.failed, 2)
        self.assertEqual(summary.total, 13)
        self.assertEqual(
            summary.report_text,
            copy.LIBRARY_IMPORT_REPORT.format(added=5, skipped=2, failed_count=2),
        )

    def test_viewmodels_have_no_tkinter_imports(self):
        for filename in ("selection.py", "library_vm.py"):
            path = os.path.join(VIEWMODEL_DIR, filename)
            with open(path, encoding="utf-8") as handle:
                source = handle.read()
            self.assertNotIn("import tkinter", source)
            self.assertNotIn("from tkinter", source)
            self.assertNotIn("ttk", source)


if __name__ == "__main__":
    unittest.main()

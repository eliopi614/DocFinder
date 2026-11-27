"""Phase 3 acceptance & regression tests:
- New config preference keys & strict validation
- Main window unified selection (>300 overflow, filter change auto-clear, view vs check)
- Safe delete dialog (radio cards, 1s recycle delay, duplicate checkbox default off, no permanent delete)
- Task Center drawer (progress, stop/partial/resume, grouped failures with no deep-read for AI failures, 500-line log cap)
- Static design-system guardrails on Phase 3 files
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from core.config import default_config, load_config, save_config
from core.models import ItemMeta
from ui import copy_text as copy
from ui.delete_dialog import DeleteConfirmDialog
from ui.tray_app import DocFinderApp
from ui.viewmodels.failure_vm import classify_failure

ROOT = Path(__file__).resolve().parents[1]
PHASE3_FILES = (
    "ui/tray_app.py",
    "ui/delete_dialog.py",
    "ui/task_center.py",
    "ui/main_window/__init__.py",
    "ui/main_window/detail_panel.py",
    "ui/main_window/ai_confirm.py",
)


class Phase3ConfigTests(unittest.TestCase):
    def test_new_preference_defaults_and_validation(self):
        cfg = default_config()
        self.assertTrue(cfg["search_only_name_tags"])
        self.assertFalse(cfg["ai_search_hint_dismissed"])
        self.assertFalse(cfg["ai_skip_confirm_under_50"])
        self.assertFalse(cfg["first_tray_hint_shown"])
        self.assertEqual(cfg["detail_panel_width"], 360)
        self.assertEqual(cfg["extra_columns"], [])

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            path.write_text(json.dumps({
                "search_only_name_tags": "yes",
                "detail_panel_width": 999,
                "extra_columns": ["size", "bogus"],
                "ai_skip_confirm_under_50": True,
            }), encoding="utf-8")
            loaded = load_config(str(path))
            self.assertTrue(loaded["search_only_name_tags"])
            self.assertEqual(loaded["detail_panel_width"], 360)
            self.assertEqual(loaded["extra_columns"], [])
            self.assertTrue(loaded["ai_skip_confirm_under_50"])

            path.write_text(json.dumps({
                "detail_panel_width": 420,
                "extra_columns": ["size", "folder"],
            }), encoding="utf-8")
            loaded2 = load_config(str(path))
            self.assertEqual(loaded2["detail_panel_width"], 420)
            self.assertEqual(loaded2["extra_columns"], ["size", "folder"])


class Phase3MainWindowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.config = self.base / "config.json"
        save_config(self.config, {"onboarding_done": True, "watch_dirs": [str(self.base)]})
        with patch.object(DocFinderApp, "_config_path", return_value=str(self.config)), \
             patch.object(DocFinderApp, "_app_dir", return_value=str(self.base)), \
             patch.object(DocFinderApp, "_setup_tray"):
            self.app = DocFinderApp(str(self.base / "index.db"))
        override = patch.object(self.app, "_config_path", return_value=str(self.config))
        override.start()
        self.addCleanup(override.stop)
        self.addCleanup(self.app.db.close)
        self.addCleanup(self._close)
        self.app.root.update_idletasks()

    def _close(self):
        if not self.app._closed:
            self.app._quit(force_confirmed=True)

    def test_select_500_shows_overflow_banner_and_filter_change_clears_checks(self):
        for i in range(520):
            self.app.db.upsert_item(self.base / f"doc_{i:04d}.pdf", ItemMeta())
        self.app.apply_startup_args()
        self.assertEqual(len(self.app.tree.get_children()), 300)

        self.app._on_check_menu_action("top_500")
        summary = self.app.selection_vm.summary()
        self.assertEqual(summary.total_checked, 500)
        self.assertEqual(summary.visible_checked, 300)
        self.assertEqual(summary.hidden_checked, 200)
        self.assertIn("500", summary.banner_text)
        self.assertIn("200", summary.banner_text)

        # Changing filter auto-clears selection
        self.app._pick_type("word")
        self.assertEqual(len(self.app.selection_vm.checked_ids), 0)
        self.assertEqual(len(self.app._checked), 0)

    def test_view_and_check_are_independent(self):
        a = self.base / "a.docx"
        b = self.base / "b.docx"
        self.app.db.upsert_item(a, ItemMeta(summary="summary A"), ai_level="fine")
        self.app.db.upsert_item(b, ItemMeta(summary="summary B"), ai_level="coarse")
        self.app.apply_startup_args()
        keys = list(self.app.tree.get_children())
        self.app.table.set_checked({keys[0]})
        self.app.table.view(keys[1])
        self.assertEqual(self.app.selection_vm.focused_id, keys[1])
        self.assertEqual(self.app.selection_vm.checked_ids, {keys[0]})

    def test_delete_dialog_radio_cards_recycle_delay_and_duplicates_default_off(self):
        p1 = str(self.base / "main.pdf")
        dup = str(self.base / "copy.pdf")
        dialog = DeleteConfirmDialog(
            self.app.root, [p1], duplicate_paths=[dup], delay_ms=1000,
        )
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.mode_var.get(), "library")
        self.assertEqual(dialog.confirm_button.variant, "secondary")
        self.assertTrue(dialog.confirm_button.enabled)
        self.assertEqual(dialog.current_paths(), (p1,))

        # Including duplicates expands paths
        dialog.include_copies_var.set(True)
        dialog._refresh_paths_and_labels()
        self.assertEqual(dialog.current_paths(), (p1, dup))

        # Switching to recycle disables confirm button for 1s and switches to danger variant
        dialog.select_mode("recycle")
        self.assertEqual(dialog.confirm_button.variant, "danger")
        self.assertFalse(dialog.confirm_button.enabled)
        self.assertIn("1 秒", dialog.countdown_label.cget("text"))

        # Switching back to library re-enables immediately
        dialog.select_mode("library")
        self.assertEqual(dialog.confirm_button.variant, "secondary")
        self.assertTrue(dialog.confirm_button.enabled)

    def test_task_center_drawer_tabs_stop_resume_and_failure_groups(self):
        vm = self.app.task_vm
        rec = vm.submit_task("fine", "细致整理 10 个文件", [f"f{i}.pdf" for i in range(10)])
        vm.start_task(rec.task_id)
        vm.update_progress(rec.task_id, 4, 10, "f3.pdf", succeeded=4)
        vm.request_stop(rec.task_id)
        done_rec = vm.complete_task(
            rec.task_id,
            {"done": 4, "succeeded": 4, "stopped": True, "remaining": [f"f{i}.pdf" for i in range(4, 10)]},
        )
        self.assertTrue(done_rec.can_resume)
        self.assertEqual(len(done_rec.remaining_paths), 6)

        # Add mixed failures: read_failed + ai_failed + recycle_failed
        self.app.task_drawer.add_failures([
            classify_failure(str(self.base / "scan.pdf"), "本地未提取到正文", source="ai", is_read_failed=True),
            classify_failure(str(self.base / "net.docx"), "AI 未返回有效 JSON", source="ai", last_ai_mode="fine"),
            classify_failure(str(self.base / "locked.xlsx"), "移入回收站失败", source="recycle"),
        ])
        self.app._open_task_drawer("attention")
        self.app.root.update_idletasks()
        self.assertTrue(self.app._drawer_open)
        self.assertEqual(self.app.task_drawer.failure_count(), 3)

        # Verify logs capped at 500
        for i in range(560):
            vm.append_log(f"line {i}")
        self.app.task_drawer.select_tab("logs")
        self.assertEqual(len(vm.logs), 500)

    def test_smart_ai_plan_does_not_send_read_failed_or_empty(self):
        save_config(self.config, {"onboarding_done": True, "ai_consent_granted": True, "watch_dirs": [str(self.base)]})
        self.app._refresh_ai_status()
        p_empty = self.base / "empty.docx"
        p_scan = self.base / "scan.pdf"
        self.app.db.upsert_item(p_empty, ItemMeta(), ai_level="empty")
        self.app.db.upsert_item(p_scan, ItemMeta(), ai_level="read_failed")
        self.app.apply_startup_args()
        with patch.object(self.app, "_enqueue_plan") as enqueue:
            self.app._start_ai_flow("smart", paths=(str(p_empty), str(p_scan)), skip_confirm=True)
        enqueue.assert_not_called()
        self.assertTrue(self.app._drawer_open)
        self.assertEqual(self.app.task_drawer.active_tab, "attention")


class Phase3StaticGuardTests(unittest.TestCase):
    def test_no_non_bmp_no_hardcoded_hex_no_ttk_button(self):
        hex_pattern = re.compile(r"#[0-9A-Fa-f]{6}\b")
        for rel in PHASE3_FILES:
            text = (ROOT / rel).read_text(encoding="utf-8")
            non_bmp = [ch for ch in text if ord(ch) > 0xFFFF]
            self.assertEqual(non_bmp, [], f"Non-BMP characters found in {rel}")
            self.assertEqual(hex_pattern.findall(text), [], f"Hardcoded hex found in {rel}")
            self.assertNotIn("ttk.Button", text, f"Raw ttk.Button found in {rel}")

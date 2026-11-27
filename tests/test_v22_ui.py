import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from core import ai_client
from core.config import save_config
from core.models import ItemMeta
from ui import copy_text as copy
from ui.tray_app import DocFinderApp, _CREDITS_NOTICE


class V22UiTests(unittest.TestCase):
    def setUp(self):
        startup = patch("core.autostart.is_autostart_enabled", return_value=True)
        startup.start()
        self.addCleanup(startup.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.config = self.base / "config.json"
        save_config(self.config, dict(onboarding_done=True, watch_dirs=[str(self.base)]))
        with patch.object(DocFinderApp, "_config_path", return_value=str(self.config)), \
             patch.object(DocFinderApp, "_app_dir", return_value=str(self.base)), \
             patch.object(DocFinderApp, "_setup_tray"):
            self.app = DocFinderApp(str(self.base / "index.db"))
        self.path_override = patch.object(self.app, "_config_path", return_value=str(self.config))
        self.path_override.start()
        self.addCleanup(self.path_override.stop)
        self.addCleanup(self.app.db.close)
        self.addCleanup(self._close_app)
        self.app.root.update_idletasks()

    def _close_app(self):
        self.app.root.update_idletasks()
        self.app._quit(force_confirmed=True)

    def test_disclaimer_and_ai_buttons_and_open_library_follow_atomic_setting(self):
        self.assertIn("敏感文件", copy.AI_CONFIRM_CLOUD_WARNING)
        self.assertIn("DeepSeek V4.1 Flash", copy.AI_CONFIRM_CLOUD_WARNING)
        library = self.app._open_library(mode="B")
        self.assertFalse(self.app._ai_enabled)
        self.assertEqual(str(library.mode_buttons[1].cget("state")), "disabled")
        with patch("core.ai_client.parse_nl_query") as parse:
            self.app.search_var.set("sensitive")
            self.app._ai_search()
        parse.assert_not_called()
        self.assertIn("设置", self.app.status_var.get())
        self.app._open_settings()
        self.app._settings_win._write_consent(True)
        self.app._settings_win._notify_saved()
        self.assertTrue(self.app._ai_enabled)
        self.assertEqual(str(library.mode_buttons[1].cget("state")), "normal")
        self.app._open_settings()
        self.app._settings_win._write_consent(False)
        self.app._settings_win._notify_saved()
        self.assertFalse(self.app._ai_enabled)
        self.assertEqual(str(library.mode_buttons[1].cget("state")), "disabled")

    def test_preview_full_text_and_selection_use_existing_database_without_changing_metadata(self):
        first = self.base / "完整名称" / "需要显示完整名称的合同.docx"
        other = self.base / "其他.pdf"
        summary = "一段较长的摘要，用于测试自动换行。" * 5 + "摘要结束。"
        self.app.db.upsert_item(first, ItemMeta(manual_tags=["人工"], ai_tags=["模型"], summary=summary),
                                ai_level="fine")
        self.app.db.upsert_item(other, ItemMeta(ai_tags=["粗读"]), ai_level="coarse")
        self.app.apply_startup_args()
        key, other_key = self.app.tree.get_children()
        focus = next(iid for iid in (key, other_key) if self.app._rows[iid]["path"] == str(first))
        self.app.table.view(focus)
        self.app.root.update()
        pane = self.app.details
        self.assertEqual(pane.name_label.cget("text"), first.name)
        self.assertIn("细致整理", pane.status_pill.parts[0][0])
        self.assertEqual(pane.summary_label.cget("text"), summary)
        self.assertIn(str(first.parent), pane.path_label.cget("text"))
        with patch("ui.tray_app.os.startfile") as opened:
            pane.open_btn.invoke()
            opened.assert_called_once_with(str(first))
        self.assertEqual(self.app.db.get_item(first)["ai_level"], "fine")
        self.assertEqual(self.app.db.get_item(other)["ai_level"], "coarse")
        self.assertGreater(self.app.pane.sashpos(0), 0)

    def test_credits_button_explains_manual_redemption(self):
        with patch("ui.tray_app.owned_message") as message:
            self.app.quota_button.invoke()
        self.assertEqual(message.call_args.args[-1], _CREDITS_NOTICE)

    def test_wizard_offline_choice_disables_first_import_mode_b(self):
        self.app._open_onboarding()
        wizard = self.app._onboarding_win
        self.assertFalse(wizard._use_ai.get())
        self.assertEqual(str(wizard.next.cget("state")), "normal")
        wizard._next()
        self.assertEqual(wizard.step, 2)
        self.assertIsNotNone(wizard.panel)
        self.assertEqual(str(wizard.panel.mode_buttons[1].cget("state")), "disabled")
        self.assertFalse(self.app._ai_enabled)

    def test_all_gui_ai_tasks_share_local_quota_tracker(self):
        cli = self.base / "doubao.exe"
        cli.touch()
        doc = self.base / "sample.docx"
        doc.write_bytes(b"nonempty test document")
        save_config(self.config, dict(onboarding_done=True, ai_consent_granted=True,
                                      doubao_exe=str(cli), watch_dirs=[str(self.base)]))
        self.app._refresh_ai_status()

        def wait_until(done):
            deadline = time.monotonic() + 4
            while not done() and time.monotonic() < deadline:
                self.app.root.update()
                time.sleep(.01)
            self.assertTrue(done())

        def run(_command, *, input, **_options):
            prompt = input.decode("utf-8")
            if "work_confirmed" in prompt:
                result = {"work_confirmed": [{"index": 0, "suggested_tags": ["test-tag"], "summary": "sample summary"}]}
            elif "date_from" in prompt:
                result = {"keywords": ["sample"], "category": "all"}
            else:
                result = {"summary": "detailed summary", "ai_tags": ["test-tag"], "doc_type": "document"}
            raw = json.dumps({"type": "result", "result": result}).encode()
            return subprocess.CompletedProcess([], 0, raw, b"")

        with patch.object(ai_client, "WORK_DIR", str(self.base)), \
             patch.object(ai_client.subprocess, "run", side_effect=run), \
             patch("core.library.extract_text", return_value="sample body"), \
             patch("ui.library_dialog.owned_message"):
            library = self.app._open_library(mode="B")
            library._scan()
            wait_until(lambda: library.stop is None)
            self.assertEqual(self.app.quota.today()["last"]["kind"], "inventory")
            library._import()
            wait_until(lambda: library.stop is None)
            library.destroy()
            self.app._refresh_results()
            self.app._on_check_menu_action("all_matched")
            for level in ("coarse", "fine"):
                self.app._start_ai_tag(level)
                wait_until(lambda: self.app._tag_stop is None)
                self.assertEqual(self.app.quota.today()["last"]["kind"], level)
            self.app.search_var.set("find sample")
            self.app._ai_search()
            wait_until(lambda: not self.app._ai_busy)
        stats = self.app.quota.today()
        self.assertEqual(stats["last"]["kind"], "search")
        self.assertEqual((stats["calls"], stats["files"]), (4, 3))
        self.assertGreater(stats["input_chars"], 0)
        self.assertIn("今天已用 AI 次数 4（本机统计）", self.app.quota_button.cget("text"))

    def test_header_is_distinct_from_batch_selection_and_autostart_uses_interface(self):
        for number in range(320):
            self.app.db.upsert_item(self.base / f"{number}.pdf", ItemMeta())
        self.app.apply_startup_args()
        self.app._on_check_menu_action("top_100")
        self.assertEqual(len(self.app._checked), 100)
        self.app._on_check_menu_action("all_matched")
        self.assertEqual(len(self.app._checked), 320)
        self.app._on_check_menu_action("clear")
        self.assertEqual(len(self.app._checked), 0)
        self.app._open_settings()
        settings = self.app._settings_win
        settings.var_autostart.set(False)
        with patch("core.autostart.set_autostart", return_value=True) as startup:
            settings._save()
        startup.assert_called_once_with(False, settings.app_dir)
        self.assertFalse(json.loads(self.config.read_text(encoding="utf-8"))["autostart_enabled"])

    def test_fixed_dialogs_and_footer_remain_visible_at_minimum_size(self):
        self.app.root.geometry("960x620")
        self.app._open_settings()
        settings = self.app._settings_win
        self.app._open_onboarding()
        wizard = self.app._onboarding_win
        self.app.root.update()
        self.assertEqual(tuple(map(int, wizard.resizable())), (0, 0))
        for dialog in (settings, wizard):
            self.assertTrue(Path(dialog._docfinder_icon_path).is_file())
        self.assertTrue(settings.page_general.winfo_ismapped())
        self.assertTrue(self.app.status_bar.winfo_ismapped())
        self.assertLess(self.app.pane.winfo_rooty() + self.app.pane.winfo_height(),
                        self.app.status_bar.winfo_rooty())

    def test_removal_dialog_cancel_then_index_only_refreshes_main_window(self):
        target = self.base / "keep.pdf"
        target.write_bytes(b"test content")
        self.app.db.upsert_item(target, ItemMeta(manual_tags=["test"]))
        self.app.apply_startup_args()

        with patch("ui.tray_app.owned_message") as message:
            self.app._confirm_removal()
        self.assertIsNotNone(message.call_args)

        key, = self.app.tree.get_children()
        self.app.table.view(key)
        self.app._confirm_removal()
        dialog = self.app._remove_dialog
        dialog.cancel_button.invoke()
        self.assertTrue(target.is_file())
        self.assertIsNotNone(self.app.db.get_item(target))

        self.app.table.set_checked({key})
        self.app._confirm_removal()
        dialog = self.app._remove_dialog
        dialog.confirm_button.invoke()
        deadline = time.monotonic() + 3
        while self.app._removing and time.monotonic() < deadline:
            self.app.root.update()
            time.sleep(0.01)
        self.assertFalse(self.app._removing)
        self.assertEqual(target.read_bytes(), b"test content")
        self.assertIsNone(self.app.db.get_item(target))
        self.assertFalse(self.app._checked)
        self.assertFalse(self.app.tree.get_children())
        self.assertIn("0", self.app.index_status.cget("text"))
        self.assertTrue(self.app.status_var.get().startswith("✓"))

    def test_v25_default_scope_duplicate_panel_and_confirmed_reread(self):
        import os

        first = self.base / "older.pdf"
        newest = self.base / "newest.pdf"
        for path, mtime in ((first, 10), (newest, 20)):
            path.write_bytes(b"same")
            os.utime(path, (mtime, mtime))
            self.app.db.upsert_item(path, ItemMeta(summary="plaintextneedle"))
        self.app.search_var.set("plaintextneedle")
        self.app._refresh_results()
        self.assertTrue(self.app.tags_and_name_only.get())
        self.assertFalse(self.app.tree.get_children())
        self.app.tags_and_name_only.set(False)
        self.app._refresh_results()
        key, = self.app.tree.get_children()
        self.assertEqual(self.app._rows[key]["path"], str(newest))
        self.assertIn("+1", self.app.tree.set(key, "name"))
        self.app.table.view(key)
        self.app.root.update()
        self.assertEqual(self.app.details._current_copies, (str(first),))
        with patch("ui.tray_app.os.startfile") as launch:
            self.app._open_path(str(first))
        launch.assert_called_once_with(str(first))
        with patch.object(self.app, "_require_ai", return_value=True), \
             patch("ui.tray_app.owned_message", return_value=True), \
             patch.object(self.app, "_start_ai_tag") as run:
            self.app._confirm_reread_all()
        self.assertEqual(run.call_args.args, ("fine",))
        self.assertCountEqual(run.call_args.kwargs["paths"], [str(first), str(newest)])

    def test_empty_filter_shows_only_empty_documents(self):
        self.app.db.upsert_item(self.base / "empty.docx", ItemMeta(), ai_level="empty")
        self.app.db.upsert_item(self.base / "damaged.docx", ItemMeta(), ai_level="read_failed")
        self.app.state_filter.set("empty")
        self.app._refresh_results()
        key, = self.app.tree.get_children()
        self.assertIn("空白文件", self.app.tree.set(key, "status"))
        self.assertEqual(self.app._rows[key]["name"], "empty.docx")

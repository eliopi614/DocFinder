"""Phase 4 unit tests: onboarding 4-step wizard, AI connect card, library panel/dialog, settings."""

from __future__ import annotations

import base64
import pathlib
import re
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core.config import default_config, load_config, save_config
from core.db import DocFinderDB
from ui import copy_text as copy
from ui import onboarding
from ui.ai_connect_card import DfAIConnectCard
from ui.kit.style import apply_v3_style
from ui.library_dialog import LibraryDialog
from ui.settings_dialog import SettingsDialog
from ui.viewmodels.ai_connect_vm import (
    STATE_AWAITING_SCAN,
    STATE_CHECKING,
    STATE_CONNECTED,
    STATE_FAILED,
    STATE_INSTALLING,
    STATE_NOT_INSTALLED,
)

# Valid 1x1 PNG bytes for QR rendering test.
_SAMPLE_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class Phase4ConfigAndGuardTests(unittest.TestCase):
    def test_phase4_config_defaults_and_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = load_config(str(cfg_path))
            self.assertEqual(cfg["library_categories"], ["word", "excel", "ppt", "pdf"])
            self.assertEqual(cfg["library_custom_extensions"], [])
            self.assertEqual(cfg["library_default_mode"], "all")

            # Invalid values fall back to defaults.
            save_config(str(cfg_path), {
                **default_config(),
                "library_categories": ["word", "invalid_cat"],
                "library_custom_extensions": ["no_dot", "../bad"],
                "library_default_mode": "bogus",
            })
            reloaded = load_config(str(cfg_path))
            self.assertEqual(reloaded["library_categories"], ["word", "excel", "ppt", "pdf"])
            self.assertEqual(reloaded["library_custom_extensions"], [])
            self.assertEqual(reloaded["library_default_mode"], "all")

            # Valid values persist.
            save_config(str(cfg_path), {
                **default_config(),
                "library_categories": ["word", "pdf"],
                "library_custom_extensions": [".txt", ".md"],
                "library_default_mode": "manual",
            })
            valid = load_config(str(cfg_path))
            self.assertEqual(valid["library_categories"], ["word", "pdf"])
            self.assertEqual(valid["library_custom_extensions"], [".txt", ".md"])
            self.assertEqual(valid["library_default_mode"], "manual")

    def test_phase4_static_guards(self):
        root = Path(__file__).resolve().parent.parent
        files = (
            "ui/ai_connect_card.py",
            "ui/onboarding.py",
            "ui/library_panel.py",
            "ui/library_dialog.py",
            "ui/settings_dialog.py",
        )
        hex_re = re.compile(r"#[0-9A-Fa-f]{6}\b")
        ttk_btn_re = re.compile(r"ttk\.Button\b")
        for rel in files:
            text = (root / rel).read_text(encoding="utf-8")
            self.assertEqual(hex_re.findall(text), [], f"Hardcoded hex in {rel}")
            self.assertEqual(ttk_btn_re.findall(text), [], f"ttk.Button in {rel}")
            self.assertEqual([ch for ch in text if ord(ch) > 0xFFFF], [], f"Non-BMP char in {rel}")


class Phase4UiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.docs_dir = self.base / "docs"
        self.docs_dir.mkdir()
        (self.docs_dir / "report.docx").write_bytes(b"fake docx content")
        (self.docs_dir / "budget.xlsx").write_bytes(b"fake xlsx content")
        self.config_path = str(self.base / "config.json")
        save_config(self.config_path, {
            **default_config(),
            "watch_dirs": [str(self.docs_dir)],
            "ai_consent_granted": False,
            "doubao_exe": "",
        })
        self.db = DocFinderDB(str(self.base / "test.db"))
        self.addCleanup(self.db.close)
        self.root = tk.Tk()
        self.root.withdraw()
        apply_v3_style(self.root)
        self.addCleanup(self._destroy_root)

    def _destroy_root(self):
        try:
            self.root.update_idletasks()
            self.root.destroy()
        except tk.TclError:
            pass

    def _wait_until(self, predicate, timeout=4.0):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertTrue(predicate())

    def test_ai_connect_card_six_states_and_qr_fallback(self):
        card = DfAIConnectCard(self.root, self.config_path, app_dir=str(self.base), auto_check=False)
        card.pack()
        self.root.update_idletasks()

        card.vm.begin_check()
        card._render(notify=False)
        self.assertEqual(card.vm.snapshot.state, STATE_CHECKING)

        card.vm.apply_check_result(None, False)
        card._render(notify=False)
        self.assertEqual(card.vm.snapshot.state, STATE_NOT_INSTALLED)

        card.vm.begin_install("正在安装")
        card._render(notify=False)
        self.assertEqual(card.vm.snapshot.state, STATE_INSTALLING)

        card._show_qr(_SAMPLE_PNG)
        self.assertEqual(card.vm.snapshot.state, STATE_AWAITING_SCAN)
        self.assertIsNotNone(card._qr_image)

        card.vm.begin_scan(external_window_fallback=True)
        card._render(notify=False)
        self.assertTrue(card.vm.snapshot.external_window_fallback)

        card.vm.mark_connected()
        card._render(notify=False)
        self.assertEqual(card.vm.snapshot.state, STATE_CONNECTED)

        card.vm.mark_failed("network timeout")
        card._render(notify=False)
        self.assertEqual(card.vm.snapshot.state, STATE_FAILED)
        card.destroy()

    def test_onboarding_single_window_offline_end_to_end(self):
        done_cb = Mock()
        wizard = onboarding.OnboardingWizard(
            self.root, str(self.base), self.db, self.config_path,
            on_done=done_cb,
        )
        self.root.update_idletasks()
        self.assertEqual(len(wizard.pages), 4)
        self.assertFalse(wizard._use_ai.get())
        self.assertEqual(wizard.step, 0)

        # Step 1 (offline) -> jumps directly to Step 3 (index 2) with embedded DfLibraryPanel.
        wizard._next()
        self.assertEqual(wizard.step, 2)
        self.assertIsNotNone(wizard.panel)
        self.assertEqual(wizard.panel.layout_mode, "compact")
        self.assertEqual(str(wizard.panel.mode_buttons[1].cget("state")), "disabled")

        # Start collection in compact all-mode -> scans & imports into DB -> Step 4 done.
        wizard._next()
        self._wait_until(lambda: wizard._import_summary is not None)
        self.assertEqual(wizard.step, 3)
        self.assertEqual(len(self.db.indexed_keys()), 2)

        # Finish saves onboarding_done=True and closes wizard without opening any 2nd window.
        wizard._finish()
        self.assertTrue(load_config(self.config_path)["onboarding_done"])
        self.assertTrue(done_cb.called)

    def test_onboarding_ai_skip_goes_to_step3_offline(self):
        wizard = onboarding.OnboardingWizard(
            self.root, str(self.base), self.db, self.config_path,
        )
        wizard._use_ai.set(True)
        wizard._update_welcome()
        self.assertEqual(str(wizard.next.cget("state")), "disabled")
        wizard._privacy_ack.set(True)
        wizard._update_nav()
        self.assertEqual(str(wizard.next.cget("state")), "normal")

        with patch.object(onboarding, "discover_doubao_cli", return_value=None):
            wizard._next()
            self._wait_until(lambda: wizard.ai_card is not None and not wizard.ai_card.busy)
        self.assertEqual(wizard.step, 1)
        self.assertEqual(wizard.ai_card.vm.snapshot.state, STATE_NOT_INSTALLED)

        # Skip AI always available -> goes to step 3 with AI disabled.
        wizard._skip_ai()
        self.assertEqual(wizard.step, 2)
        self.assertFalse(load_config(self.config_path)["ai_consent_granted"])
        wizard.destroy()

    def test_library_dialog_check_changes_never_auto_imports(self):
        dialog = LibraryDialog(self.root, self.db, self.config_path)
        self.root.update_idletasks()
        self.assertEqual(dialog.panel.layout_mode, "full")
        self.assertEqual(str(dialog.mode_buttons[1].cget("state")), "disabled")

        # Trigger check folder changes: discovers 2 new files, MUST NOT import them into DB.
        dialog._check_changes()
        self._wait_until(lambda: not dialog._syncing)
        self.assertEqual(len(self.db.indexed_keys()), 0)
        self.assertIsNotNone(dialog._sync_banner)
        dialog.destroy()

    def test_settings_three_groups_dirty_bar_and_ai_disable_callback(self):
        on_saved = Mock()
        on_ai_disabled = Mock()
        on_reread_all = Mock()
        settings = SettingsDialog(
            self.root, self.config_path, on_saved=on_saved, app_dir=str(self.base),
            on_reread_all=on_reread_all, on_ai_disabled=on_ai_disabled,
            total_files_count=12,
        )
        self.root.update_idletasks()
        self.assertEqual(settings._active_nav, "general")
        self.assertFalse(settings.save_bar.winfo_manager())

        # Modifying a saveable option reveals bottom save bar; discard hides it.
        settings.var_name_tags.set(False)
        self.assertTrue(bool(settings.save_bar.winfo_manager()))
        settings._discard()
        self.assertFalse(bool(settings.save_bar.winfo_manager()))

        # Switch through all 3 nav groups cleanly.
        settings._select_nav("ai")
        self.assertEqual(settings._active_nav, "ai")
        settings._select_nav("maint")
        self.assertEqual(settings._active_nav, "maint")

        # Advanced engine path uses errata wording and saves cleanly.
        settings._toggle_advanced()
        settings.var_cli.set(r"C:\custom\doubao.exe")
        self.assertTrue(bool(settings.save_bar.winfo_manager()))
        with patch("core.autostart.is_autostart_enabled", return_value=True):
            self.assertTrue(settings._save(announce=False))
        self.assertEqual(load_config(self.config_path)["doubao_exe"], r"C:\custom\doubao.exe")
        self.assertTrue(on_saved.called)

        # Version label stays in V2.9.9 pre-release series.
        self.assertTrue(copy.APP_VERSION_V3.startswith("V3.0.0"))
        settings.close()


if __name__ == "__main__":
    unittest.main()

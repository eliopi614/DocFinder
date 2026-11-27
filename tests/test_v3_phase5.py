"""Phase 5 regression tests: V3 tag dialog, --tag fast startup, data/Doubao isolation, --cleanup, installer."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class TestPhase5DataAndDoubaoIsolation(unittest.TestCase):
    def test_data_dir_precedence_env_and_pointer(self):
        from core import config

        with tempfile.TemporaryDirectory() as tmp:
            app_dir = os.path.join(tmp, "install", "app")
            install_dir = os.path.join(tmp, "install")
            pointed_dir = os.path.join(tmp, "custom_data")
            env_dir = os.path.join(tmp, "env_data")
            os.makedirs(app_dir, exist_ok=True)
            with open(os.path.join(install_dir, "DocFinder.exe"), "wb") as fh:
                fh.write(b"MZ")
            with open(os.path.join(install_dir, config.DATA_DIR_POINTER_FILE), "w", encoding="utf-8") as fh:
                fh.write(pointed_dir + "\n")

            with mock.patch.dict(os.environ, {config.ENV_DATA_DIR: ""}, clear=False):
                self.assertEqual(config.get_data_dir(app_dir), os.path.normpath(os.path.abspath(pointed_dir)))

            with mock.patch.dict(os.environ, {config.ENV_DATA_DIR: env_dir}, clear=False):
                self.assertEqual(config.get_data_dir(app_dir), os.path.normpath(os.path.abspath(env_dir)))

    def test_doubao_subprocess_env_redirects_home_and_userprofile(self):
        from core import config

        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {config.ENV_DATA_DIR: tmp}, clear=False):
                env = config.doubao_subprocess_env()
                expected = os.path.normpath(os.path.join(tmp, "doubao_home"))
                self.assertEqual(env["HOME"], expected)
                self.assertEqual(env["USERPROFILE"], expected)
                self.assertTrue(os.path.isdir(expected))
                if os.name == "nt":
                    drive, tail = os.path.splitdrive(expected)
                    self.assertEqual(env["HOMEDRIVE"], drive)
                    self.assertEqual(env["HOMEPATH"], tail or "\\")
                    self.assertEqual(env["APPDATA"], os.path.join(expected, "AppData", "Roaming"))
                    self.assertEqual(env["LOCALAPPDATA"], os.path.join(expected, "AppData", "Local"))
                    self.assertTrue(os.path.isdir(env["APPDATA"]))
                    self.assertTrue(os.path.isdir(env["LOCALAPPDATA"]))

    def test_ai_client_passes_isolated_env(self):
        from core import ai_client, config

        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = os.path.join(tmp, "doubao.exe")
            with open(fake_exe, "wb") as fh:
                fh.write(b"MZ")
            captured_env = {}

            def fake_run(cmd, **kwargs):
                captured_env.update(kwargs.get("env") or {})
                return subprocess.CompletedProcess(
                    cmd, 0,
                    stdout=b'{"type":"result","is_error":false,"result":"{\\"summary\\":\\"ok\\"}"}',
                    stderr=b"",
                )

            with mock.patch.dict(os.environ, {config.ENV_DATA_DIR: tmp}, clear=False):
                with mock.patch("core.ai_client.subprocess.run", side_effect=fake_run):
                    ai_client._run_doubao("hello", doubao_exe=fake_exe)

            expected = os.path.normpath(os.path.join(tmp, "doubao_home"))
            self.assertEqual(captured_env.get("HOME"), expected)
            self.assertEqual(captured_env.get("USERPROFILE"), expected)

    def test_onboarding_auth_status_uses_isolated_env(self):
        from core import config
        from ui import onboarding

        with tempfile.TemporaryDirectory() as tmp:
            captured_env = {}

            def fake_run(cmd, **kwargs):
                captured_env.update(kwargs.get("env") or {})
                return subprocess.CompletedProcess(cmd, 0, stdout="已登录", stderr="")

            with mock.patch.dict(os.environ, {config.ENV_DATA_DIR: tmp}, clear=False):
                with mock.patch("ui.onboarding.subprocess.run", side_effect=fake_run):
                    ok, _hint = onboarding._auth_status("doubao.exe")

            self.assertTrue(ok)
            expected = os.path.normpath(os.path.join(tmp, "doubao_home"))
            self.assertEqual(captured_env.get("HOME"), expected)
            self.assertEqual(captured_env.get("USERPROFILE"), expected)


class TestPhase5TagStagingAndGuards(unittest.TestCase):
    def test_single_file_staging_model(self):
        from ui.tag_dialog import TagStagingState

        state = TagStagingState(
            total_files=1,
            manual_counts={"报销": 1, "q3": 1},
            manual_spelling={"报销": "报销", "q3": "Q3"},
            original_summary="旧摘要",
            summary_editable=True,
        )
        self.assertFalse(state.has_changes())
        state.stage_add(["差旅", "报销"])
        self.assertIn("差旅", state.pending_add)
        self.assertNotIn("报销", state.pending_add)
        self.assertTrue(state.toggle_remove("Q3"))
        state.set_summary("新摘要")
        self.assertTrue(state.has_changes())
        add_tags, remove_tags, summary_dirty, new_summary = state.commit_plan()
        self.assertEqual(add_tags, ["差旅"])
        self.assertEqual(remove_tags, ["Q3"])
        self.assertTrue(summary_dirty)
        self.assertEqual(new_summary, "新摘要")
        self.assertIn("已修改：", state.preview_text())

    def test_batch_staging_fill_and_remove_and_copies(self):
        from ui.tag_dialog import TagStagingState

        state = TagStagingState(
            total_files=5,
            manual_counts={"报销": 5, "q3": 3},
            manual_spelling={"报销": "报销", "q3": "Q3"},
            summary_editable=False,
        )
        state.copy_count = 2
        self.assertFalse(state.toggle_fill_all("报销"))  # already 5/5
        self.assertTrue(state.toggle_fill_all("Q3"))     # 3/5 -> fill to 5/5
        state.stage_add(["差旅"])
        state.toggle_remove("报销")
        state.include_copies = True
        add_tags, remove_tags, summary_dirty, _ = state.commit_plan()
        self.assertEqual(sorted(add_tags), sorted(["差旅", "Q3"]))
        self.assertEqual(remove_tags, ["报销"])
        self.assertFalse(summary_dirty)
        preview = state.preview_text()
        self.assertIn("将要：", preview)
        self.assertIn("补齐", preview)
        self.assertIn("同内容副本", preview)

    def test_tag_dialog_static_guards(self):
        src = (PROJECT_ROOT / "ui" / "tag_dialog.py").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"#[0-9a-fA-F]{6}\b", src), [])
        self.assertNotIn("ttk.Button", src)
        non_bmp = [ch for ch in src if ord(ch) > 0xFFFF]
        self.assertEqual(non_bmp, [])

    def test_tag_fast_import_chain_avoids_heavy_modules(self):
        code = (
            "import sys, main; "
            "import ui.tag_dialog; "
            "heavy = [m for m in ('ui.tray_app','ui.win_tray','core.ai_client','ui.onboarding','tkinter') if m in sys.modules]; "
            "print(','.join(heavy))"
        )
        res = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", code],
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        self.assertEqual(res.stdout.strip(), "")


class TestPhase5CleanupAndPackagingAssets(unittest.TestCase):
    def test_main_cleanup_cli_invokes_system_cleanup(self):
        import main

        with mock.patch("core.system_cleanup.cleanup_system_integration", return_value={}) as mocked:
            rc = main.main(["--cleanup"])
        self.assertEqual(rc, 0)
        mocked.assert_called_once()

    def test_system_cleanup_removes_shortcuts_safely(self):
        from core import system_cleanup

        with tempfile.TemporaryDirectory() as tmp:
            fake_desktop = os.path.join(tmp, "Desktop")
            fake_appdata = os.path.join(tmp, "AppData")
            sm_dir = os.path.join(fake_appdata, "Microsoft", "Windows", "Start Menu", "Programs", "DocFinder")
            os.makedirs(fake_desktop, exist_ok=True)
            os.makedirs(sm_dir, exist_ok=True)
            desk_lnk = os.path.join(fake_desktop, "DocFinder.lnk")
            with open(desk_lnk, "wb") as fh:
                fh.write(b"lnk")

            with mock.patch("core.system_cleanup.winreg", None), \
                 mock.patch("core.system_cleanup.desktop_dir", return_value=fake_desktop), \
                 mock.patch.dict(os.environ, {"APPDATA": fake_appdata}, clear=False):
                report = system_cleanup.cleanup_system_integration(tmp)

            self.assertFalse(os.path.exists(desk_lnk))
            self.assertFalse(os.path.exists(sm_dir))
            self.assertEqual(len(report["shortcuts_removed"]), 2)

    def test_wipe_old_env_bat_encoding_and_safety(self):
        bat_bytes = (PROJECT_ROOT / "scripts" / "wipe_old_env.bat").read_bytes()
        self.assertIn(b"\r\n", bat_bytes)
        self.assertNotIn(b"\n", bat_bytes.replace(b"\r\n", b""))
        decoded = bat_bytes.decode("gbk")
        self.assertIn("wipe_old_env.ps1", decoded)

        ps1_text = (PROJECT_ROOT / "scripts" / "wipe_old_env.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("YES", ps1_text)
        self.assertIn(".doubao", ps1_text)

    def test_inno_setup_script_components_and_cleanup(self):
        iss = (PROJECT_ROOT / "installer" / "DocFinder.iss").read_text(encoding="utf-8")
        self.assertIn("3.0.0", iss)
        self.assertIn("UsePreviousAppDir=yes", iss)
        self.assertIn("PrepareToInstall", iss)
        self.assertIn("Flags: fixed", iss)
        self.assertIn('Name: "python_runtime"', iss)
        self.assertIn('Name: "doubao_engine"', iss)
        self.assertIn("--cleanup", iss)
        self.assertIn("data_dir.txt", iss)
        self.assertIn("[UninstallDelete]", iss)
        self.assertIn("InitializeUninstall", iss)

    def test_detail_panel_toggle_preserves_left_pane(self):
        from ui import tray_app

        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "docfinder.db")
            with mock.patch.dict(os.environ, {"DOCFINDER_HOST_TRAY": "1"}, clear=False):
                app = tray_app.DocFinderApp(db_path)
            try:
                app.root.update_idletasks()
                initial_panes = tuple(map(str, app.pane.panes()))
                self.assertEqual(len(initial_panes), 2)
                self.assertEqual(initial_panes[0], str(app.left_pane))
                self.assertEqual(initial_panes[1], str(app.right_host))
                # Collapse -> Expand -> Collapse -> Expand must never drop left_pane
                for _ in range(3):
                    app._toggle_detail()
                    app.root.update_idletasks()
                    self.assertEqual(tuple(map(str, app.pane.panes())), initial_panes)
                    app._expand_detail()
                    app.root.update_idletasks()
                    self.assertEqual(tuple(map(str, app.pane.panes())), initial_panes)
            finally:
                app._quit()
                if app.db is not None:
                    app.db.close()


if __name__ == "__main__":
    unittest.main()

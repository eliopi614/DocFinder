import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main
from core import ai_client, autostart
from core.config import get_app_dir, save_config
from core.quota import QuotaTracker
from ui import app_icon, tag_dialog, tray_app


class FrozenModeTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="DocFinder onedir ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.executable = self.root / "DocFinder.exe"
        self.executable.touch()

    def test_source_and_frozen_root_resolution(self):
        from core.config import DATA_DIR_POINTER_FILE, default_data_dir

        source = Path(__file__).resolve().parents[1]
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(Path(get_app_dir()), source)
        with patch.object(sys, "frozen", True, create=True), \
             patch.object(sys, "executable", str(self.executable)), \
             patch.object(sys, "_MEIPASS", str(self.root / "_internal"), create=True):
            self.assertEqual(Path(get_app_dir()), self.root)
            # Without pointer or legacy data, defaults to standard %APPDATA%\DocFinder
            expected_default = Path(default_data_dir())
            for default in (main._db_path, tray_app._default_db_path, tag_dialog._default_db_path):
                self.assertEqual(Path(default()), expected_default / "docfinder.db")
            self.assertEqual(QuotaTracker().path, expected_default / "ai_stats.json")

            # With installer pointer file data_dir.txt, resolves to pointed directory
            pointed = self.root / "custom_data"
            (self.root / DATA_DIR_POINTER_FILE).write_text(str(pointed) + "\n", encoding="utf-8")
            for default in (main._db_path, tray_app._default_db_path, tag_dialog._default_db_path):
                self.assertEqual(Path(default()), pointed / "docfinder.db")
            self.assertEqual(QuotaTracker().path, pointed / "ai_stats.json")
            with patch.object(tag_dialog, "_show_tag_dialog") as show:
                tag_dialog.show_tag_dialog([str(self.executable)])
                self.assertEqual(Path(show.call_args.args[1]), pointed / "docfinder.db")
            with patch.object(tag_dialog, "launch_batch_tag_dialog", return_value=[]) as launch:
                self.assertEqual(main.cmd_tag([str(self.executable)]), 0)
                self.assertEqual(Path(launch.call_args.args[1]), pointed / "docfinder.db")

    def test_frozen_gui_logs_work_directory_and_icon_stay_beside_exe(self):
        data = self.root / "data"
        save_config(data / "config.json", {"onboarding_done": True})
        with patch.object(sys, "frozen", True, create=True), \
             patch.object(sys, "executable", str(self.executable)), \
             patch.object(tray_app.DocFinderApp, "_setup_tray"):
            app = tray_app.DocFinderApp()
            try:
                self.assertEqual(Path(app.db_path), data / "docfinder.db")
                self.assertEqual(Path(app._config_path()), data / "config.json")
                self.assertEqual(Path(app.icon_path), data / "docfinder.ico")
                self.assertEqual(app.quota.path, data / "ai_stats.json")
                self.assertEqual(Path(ai_client.save_raw_output("sample")).parent, data / "logs")
                reply = subprocess.CompletedProcess([], 0, b'{"type":"result","result":"ok"}', b"")
                with patch.object(ai_client.subprocess, "run", return_value=reply) as run:
                    ai_client._run_doubao("sample", str(self.executable))
                argv = run.call_args.args[0]
                self.assertEqual(Path(argv[argv.index("-C") + 1]), data / "ai_work")
                self.assertTrue((data / "ai_work").is_dir())
            finally:
                app.root.update_idletasks()
                app._quit()
                app.db.close()

    def test_autostart_selects_frozen_sidecar_or_source_command(self):
        source = self.root / "source with spaces"
        source.mkdir()
        pythonw = source / "pythonw.exe"
        pythonw.touch()
        with patch.object(sys, "frozen", False, create=True), patch.object(sys, "executable", str(source / "python.exe")):
            self.assertEqual(autostart._startup_command(str(source)), f'"{pythonw}" "{source / "main.py"}"')
            self.assertEqual(autostart._startup_command(str(self.root)), f'"{self.executable}"')
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(autostart._startup_command(str(source)), f'"{source / "DocFinder.exe"}"')

    def test_shortcut_upgrades_source_link_to_frozen_without_arguments(self):
        desktop = self.root / "temporary desktop"
        desktop.mkdir()
        source = self.root / "source"
        source.mkdir()
        pythonw = source / "pythonw.exe"
        pythonw.touch()
        (self.root / "main.py").touch()
        packaged = self.root / "DocFinder.exe"
        packaged.rename(self.root / "hold.exe")
        with patch("core.config.desktop_dir", return_value=str(desktop)):
            with patch.object(sys, "frozen", False, create=True), patch.object(sys, "executable", str(pythonw)):
                link = app_icon.create_desktop_shortcut(str(self.root))
            (self.root / "hold.exe").rename(packaged)
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(packaged)):
                self.assertEqual(app_icon.create_desktop_shortcut(str(self.root)), link)
                self.assertEqual(app_icon.create_desktop_shortcut(str(self.root)), link)
        script = ("$s = New-Object -ComObject WScript.Shell; "
                  "$l = $s.CreateShortcut($env:DOCFINDER_TEST_LINK); "
                  "$l | Select-Object TargetPath,Arguments,WorkingDirectory,IconLocation | ConvertTo-Json -Compress")
        inspected = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            env=dict(os.environ, DOCFINDER_TEST_LINK=link), capture_output=True, text=True,
            encoding="utf-8", check=True, timeout=20,
        )
        shortcut = json.loads(inspected.stdout)
        self.assertEqual(Path(shortcut["TargetPath"]), packaged)
        self.assertEqual(shortcut["Arguments"], "")
        self.assertEqual(Path(shortcut["WorkingDirectory"]), self.root)
        self.assertEqual(shortcut["IconLocation"], str(self.root / "data" / "docfinder.ico") + ",0")

    def test_powershell_context_menu_prints_both_commands_without_registry_writes(self):
        scripts = self.root / "scripts"
        scripts.mkdir()
        source = Path(__file__).resolve().parents[1] / "scripts" / "install_context_menu.ps1"
        script = shutil.copyfile(source, scripts / source.name)
        bat = self.root / "Tag-Files.bat"
        bat.touch()

        def preview():
            run = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(script), "-PrintCommand"],
                capture_output=True, text=True, encoding="utf-8-sig", check=True, timeout=20,
            )
            return run.stdout.strip()

        self.assertEqual(preview(), f'"{self.executable}" --tag "%1"')
        self.executable.rename(self.root / "hold.exe")
        self.assertEqual(preview(), f'"{bat}" "%1"')

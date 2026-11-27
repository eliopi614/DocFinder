import os
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core.config import load_config, save_config
from ui import onboarding


class WizardV27Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.config = self.base / "config.json"
        save_config(self.config, {"watch_dirs": [str(self.base)]})
        self.root = tk.Tk()
        self.addCleanup(self._cleanup)
        self.library = Mock()
        self.open_library = Mock(return_value=self.library)
        self.wizard = onboarding.OnboardingWizard(
            self.root, str(self.base), object(), str(self.config), open_library=self.open_library
        )
        self.root.update_idletasks()

    def _cleanup(self):
        self.root.update_idletasks()
        self.root.destroy()

    def wait(self):
        deadline = time.monotonic() + 4
        while self.wizard.busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.01)
        self.assertFalse(self.wizard.busy)

    def test_two_fixed_steps_and_no_path_entry_on_environment_page(self):
        self.assertEqual(len(self.wizard.pages), 2)
        self.assertEqual(tuple(map(int, self.wizard.resizable())), (0, 0))
        self.assertTrue(self.wizard.heading.get().startswith("1 / 2"))

        def classes(widget):
            return [widget.winfo_class()] + [value for child in widget.winfo_children() for value in classes(child)]

        self.assertFalse({"Entry", "TEntry"} & set(classes(self.wizard.pages[0])))

    def test_ai_requires_detected_cli_and_auth_then_can_open_library(self):
        wizard = self.wizard
        wizard.consent.set(True)
        wizard._controls()
        self.assertEqual(str(wizard.next["state"]), "disabled")
        self.assertEqual(str(wizard.login_button["state"]), "disabled")
        with patch.object(onboarding, "_configure_local_environment", return_value=(True, [])), \
             patch.object(onboarding, "_find_or_install_cli", return_value="doubao.exe"), \
             patch.object(onboarding, "_auth_status", return_value=(False, "not signed in")):
            wizard._configure_ai()
            self.wait()
        self.assertEqual(str(wizard.next["state"]), "disabled")
        self.assertEqual(str(wizard.login_button["state"]), "normal")
        wizard._next()
        self.assertEqual(wizard.step, 0)
        with patch.object(onboarding, "_run_png_login", return_value=(0, "")), \
             patch.object(onboarding, "_auth_status", return_value=(True, "signed in")):
            wizard._login()
            self.wait()
        self.assertEqual(str(wizard.next["state"]), "normal")
        wizard._next()
        self.assertEqual(wizard.step, 1)
        self.assertTrue(load_config(self.config)["ai_consent_granted"])
        self.assertEqual(str(wizard.ai_mode["state"]), "normal")
        wizard.mode.set("B")
        wizard._next()
        self.assertTrue(self.open_library.call_args.kwargs["autostart"])
        self.assertTrue(self.open_library.call_args.kwargs["from_onboarding"])
        self.assertEqual(self.open_library.call_args.kwargs["mode"], "B")
        self.open_library.call_args.kwargs["on_complete"](self.library)
        self.assertTrue(load_config(self.config)["onboarding_done"])

    def test_offline_next_configures_local_only_and_requires_workspace(self):
        wizard = self.wizard
        self.assertEqual(str(wizard.next["state"]), "normal")
        with patch.object(onboarding, "_configure_local_environment", return_value=(True, [])) as local, \
             patch.object(onboarding, "_find_or_install_cli") as ai:
            wizard._next()
            self.wait()
        local.assert_called_once()
        ai.assert_not_called()
        self.assertEqual(wizard.step, 1)
        self.assertEqual(str(wizard.ai_mode["state"]), "disabled")
        saved = load_config(self.config)
        self.assertFalse(saved["ai_consent_granted"])
        self.assertTrue(saved["close_to_tray"])
        self.assertTrue(saved["autostart_enabled"])
        wizard.workspace.listbox.delete(0, "end")
        wizard._estimate()
        self.assertEqual(str(wizard.next["state"]), "disabled")
        wizard._next()
        self.open_library.assert_not_called()


class EnvironmentSetupTests(unittest.TestCase):
    def test_missing_npm_and_winget_provide_manual_instructions(self):
        with patch.object(onboarding, "discover_doubao_cli", return_value=None), \
             patch.object(onboarding, "_find_npm", return_value=None), \
             patch.object(onboarding.shutil, "which", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "Node.js LTS"):
                onboarding._find_or_install_cli("", Mock())

    def test_winget_then_npm_and_cli_discovery(self):
        npm = os.path.join("C:\\Program Files", "nodejs", "npm.cmd")
        with patch.object(onboarding, "discover_doubao_cli", side_effect=[None, "doubao.cmd"]), \
             patch.object(onboarding, "_find_npm", side_effect=[None, npm]), \
             patch.object(onboarding.shutil, "which", return_value="winget.exe"), \
             patch.object(onboarding, "_refresh_node_path") as refresh, \
             patch.object(onboarding, "_run_setup_command") as run:
            self.assertEqual(onboarding._find_or_install_cli("", Mock()), "doubao.cmd")
        refresh.assert_called_once_with(npm)
        self.assertEqual(run.call_args_list[0].args, (
            "winget.exe", "install", "-e", "--id", "OpenJS.NodeJS.LTS",
            "--accept-source-agreements", "--accept-package-agreements",
        ))
        self.assertEqual(run.call_args_list[1].args, (
            npm, "install", "-g", "@bytedance/doubao-cli", "--registry=https://registry.npmjs.org/",
        ))

    def test_local_configuration_attempts_remaining_actions_after_failure(self):
        with patch("core.autostart.is_autostart_enabled", return_value=False), \
             patch("core.autostart.set_autostart", return_value=False), \
             patch.object(onboarding, "_configure_context_menu") as menu, \
             patch("ui.app_icon.create_desktop_shortcut") as shortcut:
            startup, errors = onboarding._configure_local_environment("example", Mock())
        self.assertFalse(startup)
        self.assertEqual(len(errors), 1)
        menu.assert_called_once_with("example", True)
        shortcut.assert_called_once_with("example")

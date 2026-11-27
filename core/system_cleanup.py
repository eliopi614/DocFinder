"""Silent cleanup of DocFinder Windows system integration artifacts.

Used by ``DocFinder.exe --cleanup`` and the Inno Setup uninstaller.
Strictly removes only DocFinder-owned registry keys and shortcuts; never
touches global ``%USERPROFILE%\\.doubao``, global npm packages, or user data.
"""

from __future__ import annotations

import os
import shutil
from typing import Any

from .autostart import RUN_KEY, VALUE_NAME
from .config import desktop_dir, get_install_dir

try:
    import winreg
except ImportError:  # Non-Windows fallback
    winreg = None

CONTEXT_MENU_KEYS: tuple[str, ...] = (
    r"Software\Classes\*\shell\DocFinderTag",
    r"Software\Classes\Directory\shell\DocFinderTag",
)
NOTIFY_ICON_KEY = r"Control Panel\NotifyIconSettings"
APP_REG_KEY = r"Software\DocFinder"


def _delete_reg_value(root, subkey: str, value_name: str) -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, value_name)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def _delete_reg_tree(root, subkey: str) -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(root, subkey, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            sub_count = winreg.QueryInfoKey(key)[0]
            sub_names = [winreg.EnumKey(key, i) for i in range(sub_count)]
        for child in sub_names:
            _delete_reg_tree(root, f"{subkey}\\{child}")
        winreg.DeleteKey(root, subkey)
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def _cleanup_notify_icons(app_dir: str | None = None) -> list[str]:
    removed: list[str] = []
    if winreg is None:
        return removed
    exe_hint = (
        os.path.normcase(os.path.realpath(os.path.join(app_dir, "DocFinder.exe")))
        if app_dir
        else ""
    )
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, NOTIFY_ICON_KEY, 0, winreg.KEY_READ) as root:
            count = winreg.QueryInfoKey(root)[0]
            sub_names = [winreg.EnumKey(root, i) for i in range(count)]
    except OSError:
        return removed

    for sub_name in sub_names:
        sub_path = f"{NOTIFY_ICON_KEY}\\{sub_name}"
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, sub_path, 0, winreg.KEY_READ) as sub:
                exe_val, _ = winreg.QueryValueEx(sub, "ExecutablePath")
        except OSError:
            continue
        raw_exe = os.path.expandvars(str(exe_val or "")).strip()
        if not raw_exe:
            continue
        norm_val = os.path.normcase(os.path.realpath(raw_exe))
        is_docfinder = (
            os.path.basename(norm_val) == "docfinder.exe"
            or (exe_hint and norm_val == exe_hint)
        )
        if is_docfinder and _delete_reg_tree(winreg.HKEY_CURRENT_USER, sub_path):
            removed.append(sub_path)
    return removed


def _start_menu_targets() -> list[str]:
    appdata = os.environ.get("APPDATA", "")
    if not appdata:
        return []
    programs = os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs")
    return [
        os.path.join(programs, "DocFinder"),
        os.path.join(programs, "DocFinder.lnk"),
    ]


def cleanup_system_integration(app_dir: str | None = None) -> dict[str, Any]:
    """Silently remove DocFinder autostart, context menu, shortcuts, and tray remnants."""
    resolved_dir = os.path.abspath(app_dir) if app_dir else get_install_dir()
    report: dict[str, Any] = {
        "autostart_removed": False,
        "context_menus_removed": [],
        "shortcuts_removed": [],
        "notify_icons_removed": [],
        "app_reg_removed": False,
    }

    if winreg is not None:
        report["autostart_removed"] = _delete_reg_value(
            winreg.HKEY_CURRENT_USER, RUN_KEY, VALUE_NAME
        )
        for key_path in CONTEXT_MENU_KEYS:
            if _delete_reg_tree(winreg.HKEY_CURRENT_USER, key_path):
                report["context_menus_removed"].append(key_path)
        report["notify_icons_removed"] = _cleanup_notify_icons(resolved_dir)
        report["app_reg_removed"] = _delete_reg_tree(winreg.HKEY_CURRENT_USER, APP_REG_KEY)

    desktop_lnk = os.path.join(desktop_dir(), "DocFinder.lnk")
    if os.path.isfile(desktop_lnk):
        try:
            os.unlink(desktop_lnk)
            report["shortcuts_removed"].append(desktop_lnk)
        except OSError:
            pass

    for target in _start_menu_targets():
        if os.path.isdir(target):
            try:
                shutil.rmtree(target)
                report["shortcuts_removed"].append(target)
            except OSError:
                pass
        elif os.path.isfile(target):
            try:
                os.unlink(target)
                report["shortcuts_removed"].append(target)
            except OSError:
                pass

    return report

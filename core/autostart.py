"""开机自启（免管理员权限，不生成 .bat）。

只写当前用户的 ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``，
因此不需要管理员权限。启动命令使用打包后的 EXE 或源码模式的 pythonw.exe。
"""

from __future__ import annotations

import os
import sys

try:
    import winreg
except ImportError:  # 非 Windows 环境（或被裁剪的解释器）
    winreg = None

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "DocFinder"


def _pythonw_executable() -> str:
    """优先使用与当前解释器同目录的 pythonw.exe，找不到回退 sys.executable。"""
    exe = sys.executable or ""
    candidate = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.isfile(candidate):
        return candidate
    return exe


def startup_target(app_dir: str) -> tuple[str, str]:
    """Return the executable and its quoted Windows arguments."""
    from .config import get_install_dir

    root = os.path.abspath(app_dir)
    install_root = get_install_dir(root)
    for base in (install_root, root):
        packaged = os.path.join(base, "DocFinder.exe")
        if getattr(sys, "frozen", False) or os.path.isfile(packaged):
            return packaged, ""
    bundled_pyw = os.path.join(install_root, "runtime", "python", "pythonw.exe")
    pyw = bundled_pyw if os.path.isfile(bundled_pyw) else _pythonw_executable()
    return pyw, f'"{os.path.join(root, "main.py")}"'


def _startup_command(app_dir: str) -> str:
    target, arguments = startup_target(app_dir)
    return f'"{target}" {arguments}' if arguments else f'"{target}"'


def is_autostart_enabled(app_dir: str | None = None) -> bool:
    """注册表 Run 项里是否存在有效的 DocFinder 启动命令。"""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _value_type = winreg.QueryValueEx(key, VALUE_NAME)
        command = str(value).strip()
        return (command.casefold() == _startup_command(app_dir).casefold()
                if app_dir is not None else bool(command))
    except Exception:
        return False


def set_autostart(enabled: bool, app_dir: str) -> bool:
    """开启 / 关闭开机自启，返回是否操作成功；任何异常都安全兜底为 False。"""
    if winreg is None:
        return False
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                winreg.SetValueEx(
                    key, VALUE_NAME, 0, winreg.REG_SZ, _startup_command(app_dir)
                )
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    # 本来就没开启，视为已达到关闭状态
                    pass
        return True
    except Exception:
        return False

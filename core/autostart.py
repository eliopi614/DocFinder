"""开机自启（免管理员权限，不生成 .bat）。

只写当前用户的 ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``，
因此不需要管理员权限；启动命令直接调用 pythonw.exe，开机时没有黑框，
也不会像 .bat 那样触发安全提示。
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


def _startup_command(app_dir: str) -> str:
    """生成写入注册表的启动命令：\"pythonw.exe\" \"...\\main.py\"。"""
    py_exe = _pythonw_executable()
    main_py = os.path.join(os.path.abspath(app_dir), "main.py")
    return f'"{py_exe}" "{main_py}"'


def is_autostart_enabled() -> bool:
    """注册表 Run 项里是否存在有效的 DocFinder 启动命令。"""
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as key:
            value, _value_type = winreg.QueryValueEx(key, VALUE_NAME)
        return bool(str(value).strip())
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

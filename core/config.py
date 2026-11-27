"""Configuration and path management for DocFinder (separated app & data dirs)."""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
from typing import Any

DEFAULT_DOUBAO_EXE = os.path.expandvars(r"%LOCALAPPDATA%\doubao_cli\app\current\doubao.exe")
DATA_DIR_POINTER_FILE = "data_dir.txt"
ENV_DATA_DIR = "DOCFINDER_DATA_DIR"

DEFAULT_SUMMARY_PROMPT = (
    "你是企业文档归档助手。请阅读以下文件信息，仅输出一个合法 JSON 对象（不要输出其他解释）：\n"
    '{"summary":"一句话中文摘要(<=40字)","doc_date":"YYYY-MM-DD或空串","doc_type":"如合同/报价/方案/会议纪要/通知/资料",'
    '"entities":["涉及的供应商/客户/产品/人名"],"ai_tags":["3到6个简短中文关键词"]}'
)

DEFAULT_NL_QUERY_PROMPT = (
    "请把用户的本地文件搜索意图转换为一个合法 JSON 对象（不要输出其他解释）：\n"
    '{"keywords":["用于本地检索的2-5个核心词"],"date_from":"YYYY-MM-DD或空串","date_to":"YYYY-MM-DD或空串",'
    '"category":"all|word|excel|ppt|pdf"}'
)

DEFAULT_FULL_SCAN_PROMPT = (
    "你是办公文件整理助手。请根据路径和文件名，将以下文件分为三类，仅输出一个合法 JSON 对象：\n"
    '{"work_confirmed":[{"index":0,"suggested_tags":["标签"],"summary":"不超过20字"}],'
    '"need_review":[{"index":1,"reason":"不确定的原因"}],'
    '"ignored":[2]}'
)


def get_app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_install_dir(app_dir: str | None = None) -> str:
    """Return installation root (parent dir when sources live under ``{install}\\app``)."""
    base = os.path.abspath(app_dir or get_app_dir())
    parent = os.path.dirname(base)
    if (
        os.path.basename(base).casefold() == "app"
        and parent
        and parent != base
        and (
            os.path.isfile(os.path.join(parent, "DocFinder.exe"))
            or os.path.isfile(os.path.join(parent, DATA_DIR_POINTER_FILE))
            or os.path.isdir(os.path.join(parent, "runtime"))
            or os.path.isdir(os.path.join(parent, "bundled"))
        )
    ):
        return parent
    return base


def _read_data_dir_pointer(directory: str) -> str | None:
    pointer = os.path.join(directory, DATA_DIR_POINTER_FILE)
    if not os.path.isfile(pointer):
        return None
    try:
        with open(pointer, "r", encoding="utf-8-sig") as fh:
            for line in fh:
                cleaned = line.strip().strip('"').strip("'")
                if cleaned:
                    return os.path.normpath(os.path.abspath(os.path.expandvars(cleaned)))
    except OSError:
        return None
    return None


def default_data_dir() -> str:
    """Standard user data directory: ``%APPDATA%\\DocFinder`` on Windows."""
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return os.path.normpath(os.path.abspath(os.path.join(appdata, "DocFinder")))
    return os.path.normpath(os.path.abspath(os.path.join(os.path.expanduser("~"), ".docfinder")))


def get_data_dir(app_dir: str | None = None) -> str:
    """Resolve active DocFinder user data directory.

    Precedence:
    1. ``DOCFINDER_DATA_DIR`` environment variable (unit-test & custom isolation);
    2. ``data_dir.txt`` pointer file written by the installer (in app or install dir);
    3. Legacy portable ``<app_dir>/data`` if it already contains ``docfinder.db`` or ``config.json``;
    4. Standard ``%APPDATA%\\DocFinder``.
    """
    env_override = os.environ.get(ENV_DATA_DIR, "").strip()
    if env_override:
        return os.path.normpath(os.path.abspath(os.path.expandvars(env_override)))

    base = os.path.abspath(app_dir or get_app_dir())
    install_root = get_install_dir(base)
    for probe in (base, install_root):
        pointed = _read_data_dir_pointer(probe)
        if pointed:
            return pointed

    legacy_data = os.path.join(base, "data")
    if os.path.isfile(os.path.join(legacy_data, "docfinder.db")) or os.path.isfile(
        os.path.join(legacy_data, "config.json")
    ):
        return os.path.normpath(os.path.abspath(legacy_data))

    return default_data_dir()


def get_doubao_home(data_dir: str | None = None) -> str:
    """Return isolated HOME/USERPROFILE directory for DocFinder's Doubao CLI sessions."""
    root = os.path.abspath(data_dir) if data_dir else get_data_dir()
    return os.path.normpath(os.path.join(root, "doubao_home"))


def get_bundled_doubao_cli(app_dir: str | None = None) -> str | None:
    """Locate optional bundled Doubao CLI inside the installation directory."""
    base = os.path.abspath(app_dir or get_app_dir())
    install_root = get_install_dir(base)
    candidates: list[str] = []
    for root in (install_root, base):
        for name in ("doubao.exe", "doubao.cmd"):
            candidates.append(os.path.join(root, "bundled", "doubao_cli", name))
    seen: set[str] = set()
    for path in candidates:
        norm = os.path.normpath(path)
        key = norm.casefold()
        if key in seen:
            continue
        seen.add(key)
        if os.path.isfile(norm):
            return norm
    return None


def doubao_subprocess_env(
    base_env: dict[str, str] | None = None,
    *,
    data_dir: str | None = None,
    app_dir: str | None = None,
) -> dict[str, str]:
    """Build isolated subprocess environment for Doubao CLI.

    Redirects ``HOME`` and ``USERPROFILE`` to ``<data_dir>\\doubao_home`` so
    DocFinder's Doubao login and cache never collide with global CLI sessions.
    """
    env = dict(os.environ if base_env is None else base_env)
    doubao_home = get_doubao_home(data_dir)
    try:
        os.makedirs(doubao_home, exist_ok=True)
    except OSError:
        pass
    env["HOME"] = doubao_home
    env["USERPROFILE"] = doubao_home
    if os.name == "nt":
        drive, tail = os.path.splitdrive(doubao_home)
        if drive:
            env["HOMEDRIVE"] = drive
            env["HOMEPATH"] = tail or "\\"
        roaming_dir = os.path.join(doubao_home, "AppData", "Roaming")
        local_dir = os.path.join(doubao_home, "AppData", "Local")
        for sub in (roaming_dir, local_dir):
            try:
                os.makedirs(sub, exist_ok=True)
            except OSError:
                pass
        env["APPDATA"] = roaming_dir
        env["LOCALAPPDATA"] = local_dir

    # Prepend bundled node/doubao_cli directories to PATH when present.
    base = os.path.abspath(app_dir or get_app_dir())
    install_root = get_install_dir(base)
    extra_dirs: list[str] = []
    for root in (install_root, base):
        for rel in (
            os.path.join("bundled", "node"),
            os.path.join("bundled", "doubao_cli"),
            os.path.join("runtime", "node"),
        ):
            candidate = os.path.join(root, rel)
            if os.path.isdir(candidate):
                extra_dirs.append(candidate)
    if extra_dirs:
        existing_path = env.get("PATH", "")
        existing_keys = {os.path.normcase(os.path.normpath(p)) for p in existing_path.split(os.pathsep) if p}
        prefix = [d for d in extra_dirs if os.path.normcase(os.path.normpath(d)) not in existing_keys]
        if prefix:
            env["PATH"] = os.pathsep.join(prefix) + (os.pathsep + existing_path if existing_path else "")
    return env


def desktop_dir() -> str:
    if os.name == "nt":
        try:
            buffer = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buffer) == 0 and buffer.value:
                return buffer.value
        except OSError:
            pass
    return os.path.join(os.path.expanduser("~"), "Desktop")


def default_watch_dirs() -> list[str]:
    return [desktop_dir()]


def default_config() -> dict[str, Any]:
    return {
        "onboarding_done": False,
        "ai_consent_granted": False,
        "close_to_tray": True,
        "autostart_enabled": True,
        "config_version": 2,
        "doubao_exe": DEFAULT_DOUBAO_EXE,
        "watch_dirs": default_watch_dirs(),
        "session_mode": "isolated_per_batch",
        "search_only_name_tags": True,
        "ai_search_hint_dismissed": False,
        "ai_skip_confirm_under_50": False,
        "first_tray_hint_shown": False,
        "detail_panel_width": 360,
        "extra_columns": [],
        "library_categories": ["word", "excel", "ppt", "pdf"],
        "library_custom_extensions": [],
        "library_default_mode": "all",
        "prompts": {
            "summary": DEFAULT_SUMMARY_PROMPT,
            "nl_query": DEFAULT_NL_QUERY_PROMPT,
            "full_scan": DEFAULT_FULL_SCAN_PROMPT,
        },
    }


def _valid_config_value(key: str, value: Any, default: Any) -> bool:
    if type(value) is not type(default):
        return False
    if key == "watch_dirs":
        return all(isinstance(path, str) and path and "\0" not in path for path in value)
    if key == "detail_panel_width":
        return 320 <= value <= 520
    if key == "extra_columns":
        return all(isinstance(col, str) and col in ("size", "folder") for col in value)
    if key == "library_categories":
        return all(isinstance(cat, str) and cat in ("word", "excel", "ppt", "pdf") for cat in value)
    if key == "library_custom_extensions":
        return all(
            isinstance(ext, str) and len(ext) > 1 and ext.startswith(".")
            and not any(ch in ext for ch in ("/", "\\", " ", "\0"))
            for ext in value
        )
    if key == "library_default_mode":
        return value in ("all", "ai", "manual")
    return True


def load_config(config_path: str) -> dict[str, Any]:
    cfg = default_config()
    if os.path.isfile(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                for key, default in cfg.items():
                    value = loaded.get(key)
                    if _valid_config_value(key, value, default):
                        cfg[key] = value
                # The original completed-wizard marker predates the explicit consent field.
                legacy = (loaded.get("onboarding_done") is True and "config_version" not in loaded
                          and set(loaded) <= {"onboarding_done", "watch_dirs", "doubao_exe"}
                          and all(key not in loaded or cfg[key] == loaded[key]
                                  for key in ("watch_dirs", "doubao_exe")))
                cfg["ai_consent_granted"] = loaded.get("ai_consent_granted", legacy) is True
                if isinstance(loaded.get("prompts"), dict):
                    merged_prompts = dict(default_config()["prompts"])
                    merged_prompts.update({key: value for key, value in loaded["prompts"].items()
                                           if key in merged_prompts and isinstance(value, str)})
                    cfg["prompts"] = merged_prompts
        except Exception:
            pass
    return cfg


def ai_allowed(config_path: str) -> bool:
    return load_config(config_path)["ai_consent_granted"]


def save_config(config_path: str, cfg: dict[str, Any]) -> None:
    directory = os.path.dirname(os.path.abspath(config_path))
    os.makedirs(directory, exist_ok=True)
    pending = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                         prefix=".config-", delete=False) as output:
            pending = output.name
            json.dump({"ai_consent_granted": False, **cfg}, output, ensure_ascii=False, indent=2)
        os.replace(pending, config_path)
        pending = None
    finally:
        if pending is not None:
            try:
                os.unlink(pending)
            except OSError:
                pass

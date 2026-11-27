"""Configuration management for DocFinder (portable data/config.json)."""

from __future__ import annotations

import ctypes
import json
import os
import sys
import tempfile
from typing import Any

DEFAULT_DOUBAO_EXE = os.path.expandvars(r"%LOCALAPPDATA%\doubao_cli\app\current\doubao.exe")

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
        "prompts": {
            "summary": DEFAULT_SUMMARY_PROMPT,
            "nl_query": DEFAULT_NL_QUERY_PROMPT,
            "full_scan": DEFAULT_FULL_SCAN_PROMPT,
        },
    }


def load_config(config_path: str) -> dict[str, Any]:
    cfg = default_config()
    if os.path.isfile(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                cfg.update(loaded)
                cfg["ai_consent_granted"] = loaded.get("ai_consent_granted", True) is True
                if isinstance(loaded.get("prompts"), dict):
                    merged_prompts = dict(default_config()["prompts"])
                    merged_prompts.update(loaded["prompts"])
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

"""纯逻辑状态映射层：文件状态 -> 列表文案 / 胶囊 / 可用操作。

本模块不导入任何图形界面模块，也不做磁盘 IO，只负责把 `core/db.py`
中的条目状态解析成界面可直接使用的不可变视图对象（对齐手册 2.4 / 3.2 / 5.2）。

所有面向用户的固定文案都来自 `ui.copy_text`；仅"为什么不推荐深度识别"
这类本模块独有的说明文字在此集中定义。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable, Mapping

from ui.copy_text import STATUS_META, STATUS_PRIORITY

# ---------------------------------------------------------------------------
# 状态码与操作标识
# ---------------------------------------------------------------------------

CODE_READING = "reading"
CODE_READ_FAILED = "read_failed"
CODE_AI_FAILED = "ai_failed"
CODE_RATE_LIMITED = "rate_limited"
CODE_EMPTY = "empty"
CODE_FINE = "fine"
CODE_COARSE = "coarse"
CODE_MANUAL = "manual"
CODE_NONE = "none"

STATUS_CODES: tuple[str, ...] = (
    CODE_READING,
    CODE_READ_FAILED,
    CODE_AI_FAILED,
    CODE_RATE_LIMITED,
    CODE_EMPTY,
    CODE_FINE,
    CODE_COARSE,
    CODE_MANUAL,
    CODE_NONE,
)

ACTION_AI_SMART = "ai_smart"
ACTION_AI_COARSE = "ai_coarse"
ACTION_AI_FINE = "ai_fine"
ACTION_AI_DIRECT = "ai_direct"
ACTION_AI_DIRECT_RECOMMENDED = "ai_direct_recommended"
ACTION_EDIT_SUMMARY = "edit_summary"

# 本模块独有的补充说明（copy_text 未定义的仅限这两处"不推荐"理由）。
AI_UNSTABLE_NO_DEEP_READ = "AI 现在不稳定，稍后重试就好，暂不建议深度识别。"
RATE_LIMITED_NO_DEEP_READ = "AI 次数已用满或被限流，稍后重试就好，暂不建议深度识别。"

# 各类状态禁用的操作集合（手册 5.2）。
_DISABLED_ACTIONS: dict[str, tuple[str, ...]] = {
    CODE_EMPTY: (ACTION_AI_SMART, ACTION_AI_COARSE, ACTION_AI_FINE, ACTION_AI_DIRECT),
    CODE_READ_FAILED: (ACTION_AI_COARSE, ACTION_AI_FINE),
    CODE_READING: (ACTION_EDIT_SUMMARY,),
    CODE_AI_FAILED: (ACTION_AI_DIRECT_RECOMMENDED,),
    CODE_RATE_LIMITED: (ACTION_AI_DIRECT_RECOMMENDED,),
}

_DISABLED_REASONS: dict[str, str] = {
    CODE_AI_FAILED: AI_UNSTABLE_NO_DEEP_READ,
    CODE_RATE_LIMITED: RATE_LIMITED_NO_DEEP_READ,
}

# ---------------------------------------------------------------------------
# 文档类型族（手册 3.2 的徽标分组）
# ---------------------------------------------------------------------------

FAMILY_WORD = "word"
FAMILY_EXCEL = "excel"
FAMILY_PPT = "ppt"
FAMILY_PDF = "pdf"
FAMILY_TEXT = "text"
FAMILY_OTHER = "other"

DOC_TYPE_FAMILIES: tuple[str, ...] = (
    FAMILY_WORD,
    FAMILY_EXCEL,
    FAMILY_PPT,
    FAMILY_PDF,
    FAMILY_TEXT,
    FAMILY_OTHER,
)

_FAMILY_BY_EXT: dict[str, str] = {
    ".doc": FAMILY_WORD, ".docx": FAMILY_WORD, ".wps": FAMILY_WORD,
    ".xls": FAMILY_EXCEL, ".xlsx": FAMILY_EXCEL, ".et": FAMILY_EXCEL,
    ".csv": FAMILY_EXCEL,
    ".ppt": FAMILY_PPT, ".pptx": FAMILY_PPT, ".dps": FAMILY_PPT,
    ".pdf": FAMILY_PDF,
    ".txt": FAMILY_TEXT, ".md": FAMILY_TEXT, ".markdown": FAMILY_TEXT,
    ".log": FAMILY_TEXT, ".json": FAMILY_TEXT, ".xml": FAMILY_TEXT,
    ".yaml": FAMILY_TEXT, ".yml": FAMILY_TEXT, ".ini": FAMILY_TEXT,
}

_FAMILY_BY_CATEGORY: dict[str, str] = {
    "word": FAMILY_WORD,
    "excel": FAMILY_EXCEL,
    "ppt": FAMILY_PPT,
    "pdf": FAMILY_PDF,
    "text": FAMILY_TEXT,
    "other": FAMILY_OTHER,
    "folder": FAMILY_OTHER,
    "all": FAMILY_OTHER,
}

MANUAL_TAG_MARK = "✎"
DUPLICATE_MARK_FMT = "⧉+{count}"


# ---------------------------------------------------------------------------
# StatusView
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class StatusView:
    """单个文件在列表与详情区中需要展示的全部状态信息。"""

    code: str
    list_text: str
    pill_text: str
    pill_token: str
    primary_action: str
    secondary_action: str
    disabled_actions: tuple[str, ...] = ()
    disabled_reason: str = ""
    has_manual_tag_mark: bool = False
    allow_ai_direct_in_primary: bool = False
    allow_edit_summary: bool = True


# ---------------------------------------------------------------------------
# 状态解析
# ---------------------------------------------------------------------------


def _pick(meta: Mapping[str, str], key: str) -> str:
    return str(meta.get(key, "") or "")


def _flags_from_item(item: Mapping[str, object] | None) -> dict[str, object]:
    """从 `core/db.py` 条目里取出与状态相关的字段（缺字段时给安全默认值）。"""

    if not item:
        return {}
    ai_level = str(item.get("ai_level", "none") or "none")
    manual_tags = tuple(item.get("manual_tags", ()) or ())
    is_empty = bool(item.get("is_empty", False)) or ai_level == "empty"
    return {
        "ai_level": ai_level,
        "manual_tags": manual_tags,
        "is_empty": is_empty,
        "is_reading": bool(item.get("is_reading", False)),
        "is_ai_failed": bool(item.get("is_ai_failed", False)),
        "is_rate_limited": bool(item.get("is_rate_limited", False)),
    }


def resolve_status_code(
    item: dict | None = None,
    *,
    ai_level: str = "none",
    manual_tags: Iterable[str] = (),
    is_empty: bool = False,
    is_reading: bool = False,
    is_ai_failed: bool = False,
    is_rate_limited: bool = False,
) -> str:
    """按单胶囊优先级解析规范状态码。

    优先级顺序取自 `ui.copy_text.STATUS_PRIORITY`：
    reading > read_failed > ai_failed > rate_limited > empty > fine > coarse > manual > none。

    唯一的细化规则：限流比泛化的"AI 没回应"更具体，因此当
    `is_rate_limited` 与 `is_ai_failed` 同时为真时识别为 `rate_limited`，
    避免"AI 太忙了"被"AI 没回应"掩盖。
    """

    from_item = _flags_from_item(item)
    if from_item:
        ai_level = str(from_item["ai_level"])
        manual_tags = from_item["manual_tags"]  # type: ignore[assignment]
        is_empty = is_empty or bool(from_item["is_empty"])
        is_reading = is_reading or bool(from_item["is_reading"])
        is_ai_failed = is_ai_failed or bool(from_item["is_ai_failed"])
        is_rate_limited = is_rate_limited or bool(from_item["is_rate_limited"])

    level = str(ai_level or "none")
    tags = tuple(manual_tags or ())

    if is_reading:
        return CODE_READING
    if level == "read_failed":
        return CODE_READ_FAILED
    # 限流优先于 AI 没回应：更具体的失败不能被泛化掩盖。
    if is_rate_limited:
        return CODE_RATE_LIMITED
    if is_ai_failed:
        return CODE_AI_FAILED
    if is_empty or level == "empty":
        return CODE_EMPTY
    if level == "fine":
        return CODE_FINE
    if level == "coarse":
        return CODE_COARSE
    if tags:
        return CODE_MANUAL
    return CODE_NONE


def map_file_status(
    item: dict | None = None,
    *,
    is_reading: bool = False,
    is_ai_failed: bool = False,
    is_rate_limited: bool = False,
) -> StatusView:
    """把状态码 + 文案表组合成界面可直接渲染的 `StatusView`。"""

    flags = _flags_from_item(item)
    code = resolve_status_code(
        item,
        is_reading=is_reading,
        is_ai_failed=is_ai_failed,
        is_rate_limited=is_rate_limited,
    )
    meta = STATUS_META[code]
    has_manual = bool(flags.get("manual_tags", ()) or False)

    disabled_actions = _DISABLED_ACTIONS.get(code, ())
    disabled_reason = _DISABLED_REASONS.get(code, _pick(meta, "disabled"))

    return StatusView(
        code=code,
        list_text=_pick(meta, "list"),
        pill_text=_pick(meta, "pill"),
        pill_token=_pick(meta, "token"),
        primary_action=_pick(meta, "primary"),
        secondary_action=_pick(meta, "secondary"),
        disabled_actions=disabled_actions,
        disabled_reason=disabled_reason,
        has_manual_tag_mark=has_manual,
        allow_ai_direct_in_primary=(code == CODE_READ_FAILED),
        allow_edit_summary=(code != CODE_READING),
    )


# ---------------------------------------------------------------------------
# 文档类型族与展示名
# ---------------------------------------------------------------------------


def _extension(path_or_name: str) -> str:
    text = str(path_or_name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not text:
        return ""
    dot = text.rfind(".")
    if dot <= 0 or dot == len(text) - 1:
        return ""
    return text[dot:].lower()


def resolve_doc_type_family(path_or_name: str, category: str = "") -> str:
    """按扩展名（优先）与分类字段（兜底）返回文档类型族。"""

    ext = _extension(path_or_name)
    if ext in _FAMILY_BY_EXT:
        return _FAMILY_BY_EXT[ext]
    family = _FAMILY_BY_CATEGORY.get(str(category or "").strip().lower())
    if family is not None:
        return family
    return FAMILY_OTHER


def format_display_name(
    name: str,
    *,
    has_manual_tags: bool = False,
    duplicate_count: int = 0,
) -> str:
    """按手册 4.1.7 拼接列表名称：`名称 ✎ ⧉+N`。"""

    parts = [str(name or "")]
    if has_manual_tags:
        parts.append(MANUAL_TAG_MARK)
    if duplicate_count and int(duplicate_count) > 0:
        parts.append(DUPLICATE_MARK_FMT.format(count=int(duplicate_count)))
    return " ".join(part for part in parts if part)


def status_priority_order() -> tuple[str, ...]:
    """返回 `ui.copy_text` 中声明的单胶囊优先级顺序（供分组与测试核对）。"""

    return tuple(STATUS_PRIORITY)


def with_manual_tag_mark(view: StatusView, has_manual_tags: bool) -> StatusView:
    """在保留主状态胶囊的前提下，单独切换"我的标签"角标。"""

    return replace(view, has_manual_tag_mark=bool(has_manual_tags))


__all__ = [
    "DOC_TYPE_FAMILIES",
    "MANUAL_TAG_MARK",
    "StatusView",
    "STATUS_CODES",
    "format_display_name",
    "map_file_status",
    "resolve_doc_type_family",
    "resolve_status_code",
    "status_priority_order",
    "with_manual_tag_mark",
]

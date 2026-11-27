"""纯逻辑失败归类层：失败原因 -> 分组 / 补救动作。

把 `core/ai_client.py`、`core/library.py`、`core/file_removal.py` 抛出的真实
错误文本归到用户看得懂的失败类别，并给出固定补救动作（对齐手册 4.7 / 5.2）。

红线：绝不提供"全部失败一键深度识别"；除"读不出文字"外，任何分组都不得
把深度识别作为补救动作。
"""

from __future__ import annotations

from dataclasses import dataclass

from ui.copy_text import AI_RATE_LIMIT

# ---------------------------------------------------------------------------
# 失败类别
# ---------------------------------------------------------------------------

CAT_READ_FAILED = "read_failed"
CAT_RATE_LIMITED = "rate_limited"
CAT_AI_FAILED = "ai_failed"
CAT_EMPTY = "empty"
CAT_RECYCLE_FAILED = "recycle_failed"
CAT_FILE_LOCKED = "file_locked"
CAT_FILE_MISSING = "file_missing"
CAT_OTHER = "other"

GROUP_ORDER: tuple[str, ...] = (
    CAT_READ_FAILED,
    CAT_RATE_LIMITED,
    CAT_AI_FAILED,
    CAT_EMPTY,
    CAT_RECYCLE_FAILED,
    CAT_FILE_LOCKED,
    CAT_FILE_MISSING,
    CAT_OTHER,
)

# 每个分组的固定标题、说明与胶囊令牌。
_GROUP_META: dict[str, dict[str, str]] = {
    CAT_READ_FAILED: {
        "title": "读不出文字",
        "description": "这些文件没能提取到正文，可以深度识别，或先手动打标签。",
        "token": "warning",
    },
    CAT_RATE_LIMITED: {
        "title": "AI 太忙了",
        "description": "AI 次数用满或被限流，稍后用原来的方式重试即可。",
        "token": "danger",
    },
    CAT_AI_FAILED: {
        "title": "AI 没回应",
        "description": "AI 这次没有给出结果，稍后用原来的方式重试即可。",
        "token": "danger",
    },
    CAT_EMPTY: {
        "title": "空白文件",
        "description": "文件里没有文字内容，不需要 AI 整理。",
        "token": "neutral",
    },
    CAT_RECYCLE_FAILED: {
        "title": "没能移到回收站",
        "description": "原文件还在原来的位置，可以重试或自己打开文件夹处理。",
        "token": "danger",
    },
    CAT_FILE_LOCKED: {
        "title": "文件被占用",
        "description": "文件正被其他程序打开，关掉那个程序后重试。",
        "token": "warning",
    },
    CAT_FILE_MISSING: {
        "title": "文件不存在",
        "description": "文件已不在原来的位置，可以从资料库移除。",
        "token": "warning",
    },
    CAT_OTHER: {
        "title": "其他问题",
        "description": "暂时没能归类，可以查看详细记录。",
        "token": "neutral",
    },
}

# 本模块独有的人话解释（copy_text 未定义的失败说明集中放这里）。
PLAIN_REASONS: dict[str, str] = {
    CAT_READ_FAILED: "这个文件读不出文字，可以先手动打标签。",
    CAT_RATE_LIMITED: AI_RATE_LIMIT,
    CAT_AI_FAILED: "AI 这次没有回应，可以稍后用原来的方式重试。",
    CAT_EMPTY: "文件是空的，没有文字可以整理。",
    CAT_RECYCLE_FAILED: "没能移到回收站，原文件还留在原来的位置。",
    CAT_FILE_LOCKED: "文件正被其他程序占用，关掉那个程序后可重试。",
    CAT_FILE_MISSING: "这个文件已经不在原来的位置了。",
    CAT_OTHER: "其它问题，可以查看详细记录。",
}

# 命中关键词（全部小写比较）。
_RATE_LIMIT_MARKS = (
    "限流", "额度不足", "429", "capacity", "rate_limit", "rate-limit",
    "rate limit", "captcha", "验证码", "人机验证", "ai 太忙", "ai太忙",
    "请求过于频繁", "too many requests", "insufficient_quota",
    "resource_exhausted",
)
_READ_FAILED_MARKS = (
    "未提取到正文", "未能读取文件正文", "read_failed", "读不出文字",
    "读不出正文",
)
_EMPTY_MARKS = ("空文档", "空白文件", "文件是空的")
_RECYCLE_MARKS = ("回收站", "shfileoperation")
_LOCKED_MARKS = (
    "占用", "being used", "permissionerror", "winerror 32", "winerror 33",
    "拒绝访问", "permission denied",
)
_MISSING_MARKS = (
    "找不到", "不存在", "filenotfounderror", "no such file", "已被移动或删除",
)
_AI_MARKS = (
    "ai", "豆包", "未返回", "解析", "timeout", "超时", "doubao",
    "session", "登录",
)


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FailureItem:
    """一条失败记录（一个文件一次失败）。"""

    path: str
    name: str
    category: str
    raw_error: str
    plain_reason: str
    last_ai_mode: str = ""


@dataclass(frozen=True)
class FailureGroup:
    """同类失败的聚合，附带固定补救动作。"""

    category: str
    title: str
    description: str
    items: tuple[FailureItem, ...]
    primary_remedy: str
    secondary_remedies: tuple[str, ...]
    allow_deep_read: bool
    pill_token: str


# ---------------------------------------------------------------------------
# 归类
# ---------------------------------------------------------------------------


def _basename(path: str) -> str:
    text = str(path or "").replace("\\", "/")
    return text.rsplit("/", 1)[-1] if text else ""


def _contains(haystack: str, marks: tuple[str, ...]) -> bool:
    return any(mark in haystack for mark in marks)


def classify_failure(
    path: str,
    error_text: str,
    *,
    source: str = "ai",
    last_ai_mode: str = "",
    is_rate_limited: bool = False,
    is_read_failed: bool = False,
) -> FailureItem:
    """把一条真实错误归到固定类别，绝不猜测未出现的原因。"""

    raw = str(error_text or "")
    haystack = raw.casefold()
    src = str(source or "").strip().lower()

    if is_rate_limited or _contains(haystack, _RATE_LIMIT_MARKS):
        category = CAT_RATE_LIMITED
    elif is_read_failed or _contains(haystack, _READ_FAILED_MARKS):
        category = CAT_READ_FAILED
    elif _contains(haystack, _EMPTY_MARKS):
        category = CAT_EMPTY
    elif src == "recycle" or _contains(haystack, _RECYCLE_MARKS):
        category = CAT_RECYCLE_FAILED
    elif _contains(haystack, _LOCKED_MARKS):
        category = CAT_FILE_LOCKED
    elif _contains(haystack, _MISSING_MARKS):
        category = CAT_FILE_MISSING
    elif src == "ai" and (not raw or _contains(haystack, _AI_MARKS)):
        category = CAT_AI_FAILED
    elif src == "ai":
        # AI 来源但没命中任何已知线索：仍归为 AI 失败，不臆造具体原因。
        category = CAT_AI_FAILED
    else:
        category = CAT_OTHER

    return FailureItem(
        path=str(path or ""),
        name=_basename(path),
        category=category,
        raw_error=raw,
        plain_reason=PLAIN_REASONS[category],
        last_ai_mode=str(last_ai_mode or ""),
    )


# ---------------------------------------------------------------------------
# 分组与补救动作
# ---------------------------------------------------------------------------


def _remedies(category: str, count: int) -> tuple[str, tuple[str, ...], bool]:
    if category == CAT_READ_FAILED:
        return (f"深度识别这 {count} 个…", ("只手动打标签", "导出清单"), True)
    if category == CAT_AI_FAILED:
        return (f"稍后重试这 {count} 个（用原来的方式）", ("查看原因",), False)
    if category == CAT_RATE_LIMITED:
        return (f"稍后重试这 {count} 个（用原来的方式）", ("领取今日 AI 次数",), False)
    if category == CAT_EMPTY:
        return ("在列表中查看", (), False)
    if category in (CAT_RECYCLE_FAILED, CAT_FILE_LOCKED):
        return ("重试", ("打开所在文件夹",), False)
    if category == CAT_FILE_MISSING:
        return ("从资料库移除", (), False)
    return ("查看详细记录", ("打开所在文件夹",), False)


def group_failures(items: list[FailureItem]) -> list[FailureGroup]:
    """按固定顺序聚合失败（只输出非空分组）。"""

    buckets: dict[str, list[FailureItem]] = {category: [] for category in GROUP_ORDER}
    for item in items or ():
        category = item.category if item.category in buckets else CAT_OTHER
        buckets[category].append(item)

    groups: list[FailureGroup] = []
    for category in GROUP_ORDER:
        bucket = buckets[category]
        if not bucket:
            continue
        meta = _GROUP_META[category]
        primary, secondary, allow_deep = _remedies(category, len(bucket))
        groups.append(
            FailureGroup(
                category=category,
                title=meta["title"],
                description=meta["description"],
                items=tuple(bucket),
                primary_remedy=primary,
                secondary_remedies=secondary,
                allow_deep_read=allow_deep,
                pill_token=meta["token"],
            )
        )
    return groups


__all__ = [
    "CAT_AI_FAILED",
    "CAT_EMPTY",
    "CAT_FILE_LOCKED",
    "CAT_FILE_MISSING",
    "CAT_OTHER",
    "CAT_RATE_LIMITED",
    "CAT_READ_FAILED",
    "CAT_RECYCLE_FAILED",
    "FailureGroup",
    "FailureItem",
    "GROUP_ORDER",
    "classify_failure",
    "group_failures",
]

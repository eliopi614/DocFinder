"""DocFinder V3.0 设计令牌（严格对齐 V3.0 执行手册第 3 章）。

本模块是 V3.0 界面唯一的视觉数值来源：颜色、字体、间距、圆角、尺寸、
图标码点与缩放换算全部定义在这里。其他界面模块严禁硬编码 Hex 或字号。
"""

from __future__ import annotations

from ui.copy_text import GLYPH_FALLBACK

__all__ = [
    "FONT_UI",
    "FONT_ICON",
    "FONT_MONO",
    "FONT_ICON_FALLBACK",
    "COLORS",
    "STATUS_PILLS",
    "DOC_BADGES",
    "FONTS",
    "SPACE",
    "RADIUS",
    "SIZES",
    "GLYPHS",
    "GLYPH_FALLBACK",
    "set_scale",
    "get_scale",
    "S",
    "has_icon_font",
    "font_tuple",
    "glyph",
]

# ---------------------------------------------------------------------------
# 字体族（手册 1.3 / 3.3）
# ---------------------------------------------------------------------------

FONT_UI = "Microsoft YaHei UI"
FONT_ICON = "Segoe MDL2 Assets"
FONT_MONO = "Consolas"
FONT_ICON_FALLBACK = "Microsoft YaHei UI"

# ---------------------------------------------------------------------------
# 色板（手册 3.1）
# ---------------------------------------------------------------------------

COLORS: dict[str, str] = {
    # 基础层
    "bg.page": "#F5F6F8",
    "bg.surface": "#FFFFFF",
    "bg.subtle": "#F9FAFB",
    "bg.hover": "#F2F5FA",
    "bg.focusRow": "#E8F0FE",
    "bg.checkedRow": "#F4F8FF",
    # 异常行底色（优先级低于 bg.focusRow / bg.checkedRow）
    "bg.warningRow": "#FFFBF0",
    "bg.dangerRow": "#FFF5F5",
    "border.default": "#E3E6EB",
    "border.strong": "#C9D0D9",
    "border.focus": "#2563EB",
    # 主色
    "primary": "#2563EB",
    "primary.hover": "#1D4ED8",
    "primary.pressed": "#1E40AF",
    "primary.soft": "#EAF1FE",
    "primary.disabled": "#A9C1F5",
    # 文字
    "text.primary": "#1F2329",
    "text.secondary": "#4E5969",
    "text.tertiary": "#86909C",
    "text.disabled": "#C0C6CE",
    "text.onPrimary": "#FFFFFF",
    "text.link": "#2563EB",
    # 危险操作
    "danger.solid": "#DC2626",
    "danger.hover": "#B91C1C",
    "danger.border": "#F5B5B5",
    "danger.soft": "#FEF2F2",
    # 开关关态
    "toggle.off": "#C9D0D9",
}

# 状态胶囊（前景 / 背景，手册 3.1）
STATUS_PILLS: dict[str, dict[str, str]] = {
    "neutral": {"fg": "#5C6670", "bg": "#EEF0F3"},
    "info": {"fg": "#1D5FD1", "bg": "#E6EFFD"},
    "success": {"fg": "#15803D", "bg": "#E6F6EC"},
    "teal": {"fg": "#0F766E", "bg": "#E0F4F1"},
    "warning": {"fg": "#B45309", "bg": "#FFF3E0"},
    "danger": {"fg": "#C62828", "bg": "#FDECEC"},
    "ai": {"fg": "#6D28D9", "bg": "#F1EBFE"},
}

# 文档类型徽标（手册 3.2）
DOC_BADGES: dict[str, dict[str, str]] = {
    "word": {"label": "W", "bg": "#2B579A", "fg": "#FFFFFF"},
    "excel": {"label": "X", "bg": "#217346", "fg": "#FFFFFF"},
    "ppt": {"label": "P", "bg": "#C43E1C", "fg": "#FFFFFF"},
    "pdf": {"label": "PDF", "bg": "#D93025", "fg": "#FFFFFF"},
    "text": {"label": "T", "bg": "#6B7280", "fg": "#FFFFFF"},
    "other": {"label": "?", "bg": "#94A3B8", "fg": "#FFFFFF"},
}

# ---------------------------------------------------------------------------
# 字体层级（手册 3.3，单位 pt，Tk scaling 自动跟随 DPI）
# ---------------------------------------------------------------------------

FONTS: dict[str, tuple] = {
    "display": (FONT_UI, 16, "bold"),
    "title": (FONT_UI, 13, "bold"),
    "section": (FONT_UI, 11, "bold"),
    "body": (FONT_UI, 10, "normal"),
    "bodyStrong": (FONT_UI, 10, "bold"),
    "caption": (FONT_UI, 9, "normal"),
    "captionStrong": (FONT_UI, 9, "bold"),
    "icon": (FONT_ICON, 10),
    "iconLg": (FONT_ICON, 12),
    "iconXl": (FONT_ICON, 32),
    "mono": (FONT_MONO, 9, "normal"),
}

# ---------------------------------------------------------------------------
# 间距、圆角、尺寸（手册 3.4 & 3.9，逻辑 px，经 S() 换算）
# ---------------------------------------------------------------------------

SPACE: dict[str, int] = {
    "xs": 4,
    "s": 8,
    "m": 12,
    "l": 16,
    "xl": 24,
    "xxl": 32,
}

RADIUS: dict[str, int] = {
    "button": 6,
    "input": 6,
    "chip": 11,
    "badge": 4,
    "card": 0,
}

SIZES: dict[str, int] = {
    # 控件尺寸
    "button.height": 32,
    "button.height.small": 26,
    "input.height": 32,
    "search.height": 38,
    "chip.height": 22,
    "pill.height": 22,
    "row.height": 32,
    "statusbar.height": 28,
    "batchbar.height": 48,
    "toggle.width": 36,
    "toggle.height": 20,
    "badge.size": 20,
    # 详情面板
    "detail.width": 360,
    "detail.minWidth": 320,
    "detail.maxWidth": 520,
    "detail.collapseWidth": 1100,
    "detail.collapsedRail": 24,
    # 列表列宽
    "col.checkType": 56,
    "col.nameMin": 220,
    "col.status": 112,
    "col.tags": 160,
    "col.mtime": 96,
    # 窗口规格（手册 3.9）
    "window.width": 1180,
    "window.height": 720,
    "window.minWidth": 900,
    "window.minHeight": 580,
    "onboarding.width": 760,
    "onboarding.height": 560,
    "library.width": 1000,
    "library.height": 680,
    "settings.width": 780,
    "settings.height": 560,
    "tag.width": 520,
    "tag.height": 620,
    "confirm.width": 480,
}

# ---------------------------------------------------------------------------
# Segoe MDL2 Assets 图标码点（均为 BMP 字符）
# ---------------------------------------------------------------------------

GLYPHS: dict[str, str] = {
    "search": "\uE721",
    "close": "\uE711",
    "settings": "\uE713",
    "folder": "\uE8B7",
    "folderOpen": "\uE838",
    "document": "\uE8A5",
    "lock": "\uE72E",
    "star": "\uE734",
    "more": "\uE712",
    "sync": "\uE895",
    "task": "\uE762",
    "tag": "\uE8EC",
    "delete": "\uE74D",
    "chevronDown": "\uE70D",
    "chevronRight": "\uE76C",
    "chevronLeft": "\uE76B",
    "check": "\uE73E",
    "refresh": "\uE72C",
    "filter": "\uE71C",
    "info": "\uE946",
    "warning": "\uE7BA",
    "error": "\uE783",
    "edit": "\uE70F",
    "copy": "\uE8C8",
    "help": "\uE897",
    "openInNew": "\uE8A7",
}

# ---------------------------------------------------------------------------
# 缩放状态与字体工具
# ---------------------------------------------------------------------------

_SCALE: float = 1.0
_ICON_FONT_AVAILABLE: bool | None = None


def set_scale(scale: float) -> None:
    """设置界面缩放倍数（1.0 为 96 DPI / 100%）。"""
    global _SCALE
    value = float(scale)
    if not (value > 0) or value != value or value == float("inf"):
        raise ValueError(f"scale must be a positive finite number, got {scale!r}")
    _SCALE = value


def get_scale() -> float:
    return _SCALE


def S(px: int | float) -> int:
    """将 96 DPI 逻辑像素换算为当前缩放像素。0 返回 0，正数至少返回 1。"""
    if px == 0:
        return 0
    if px < 0:
        return -max(1, int(round(abs(float(px)) * _SCALE)))
    return max(1, int(round(float(px) * _SCALE)))


def has_icon_font(refresh: bool = False) -> bool:
    """检测当前 Tk 环境是否可用 Segoe MDL2 Assets。"""
    global _ICON_FONT_AVAILABLE
    if _ICON_FONT_AVAILABLE is not None and not refresh:
        return _ICON_FONT_AVAILABLE
    try:
        import tkinter
        import tkinter.font as tkfont

        root = getattr(tkinter, "_default_root", None)
        if root is None:
            return False
        _ICON_FONT_AVAILABLE = FONT_ICON in set(tkfont.families(root))
    except Exception:
        _ICON_FONT_AVAILABLE = False
    return bool(_ICON_FONT_AVAILABLE)


def font_tuple(name: str) -> tuple:
    """按令牌名返回 Tk 字体元组；缺少图标字体时安全回退。"""
    spec = FONTS[name]
    if spec[0] == FONT_ICON and not has_icon_font():
        return (FONT_ICON_FALLBACK, *spec[1:])
    return spec


def glyph(name: str) -> str:
    """返回图标字符；缺少 MDL2 字体时自动返回 BMP 文字回退。"""
    if has_icon_font():
        return GLYPHS.get(name, GLYPH_FALLBACK.get(name, ""))
    return GLYPH_FALLBACK.get(name, "")

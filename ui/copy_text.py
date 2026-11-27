"""DocFinder V3.0 「去程序员黑话」文案词典（严格对齐手册第 2 章与 5 项勘误）。

所有面向用户的固定中文文案集中定义在本模块，界面代码禁止硬编码中文文案。
全文件严禁使用非 BMP 字符（Emoji），仅允许 BMP 符号：○ ◐ ● ✎ – ! × ↻ ⧉ ▾ ▸ ˅ › ✓ ◼。
"""

from __future__ import annotations

# ---------------------------------------------------------------------------
# 版本与标题
# ---------------------------------------------------------------------------

APP_VERSION_V3 = "V3.0.0"
APP_TITLE_V3 = f"DocFinder {APP_VERSION_V3}"
STARTUP_ERROR_TITLE = "DocFinder 无法启动"
STARTUP_CONNECT_ERROR = "无法建立本地单实例连接：{error}"
MAIN_WINDOW_TITLE = f"{APP_TITLE_V3} · AI 文档搜索"
ONBOARDING_WINDOW_TITLE = f"{APP_TITLE_V3} · 新手向导"
SETTINGS_WINDOW_TITLE = f"{APP_TITLE_V3} · 设置"

# ---------------------------------------------------------------------------
# 顶栏 A：搜索区与主导航（手册 4.1）
# ---------------------------------------------------------------------------

SEARCH_MODE_LOCAL = "本地搜"
SEARCH_MODE_AI = "AI 帮我找"
SEARCH_PLACEHOLDER_LOCAL = "输入文件名、标签，按回车搜索…"
SEARCH_PLACEHOLDER_AI = "用一句话描述，例如：上个月的报销 PDF"
SEARCH_ONLY_NAME_TAGS = "只搜名称和标签"
SEARCH_ONLY_NAME_TAGS_HELP = "关掉后连摘要一起搜，结果更多但不那么准"

NAV_TASKS = "任务"
NAV_LIBRARY = "资料库"
NAV_SETTINGS = "设置"
NAV_MORE = "⋯"

MORE_MENU_ITEMS: tuple[tuple[str, str], ...] = (
    ("sync", "检查文件夹变化"),
    ("unreadable", "读不出文字的文件…"),
    ("credits", "领取今日 AI 次数…"),
    ("sep1", "---"),
    ("onboarding", "重新运行新手引导"),
    ("help", "使用帮助"),
    ("about", "关于 DocFinder"),
    ("sep2", "---"),
    ("quit", "退出 DocFinder\tCtrl+Q"),
)

# ---------------------------------------------------------------------------
# 顶栏 B：筛选行（手册 4.1.2）
# ---------------------------------------------------------------------------

TYPE_CHIPS: tuple[tuple[str, str], ...] = (
    ("all", "全部"),
    ("word", "Word"),
    ("excel", "Excel"),
    ("ppt", "PPT"),
    ("pdf", "PDF"),
    ("text", "文本"),
    ("other", "其他"),
)

FILTER_STATUS_LABEL = "整理状态"
FILTER_STATUS_OPTIONS: tuple[tuple[str, str], ...] = (
    ("all", "全部"),
    ("none", "未整理"),
    ("coarse", "已快速整理"),
    ("fine", "已细致整理"),
    ("manual", "已手动标注"),
    ("reading", "正在整理"),
    ("read_failed", "读不出文字"),
    ("ai_failed", "AI 没回应"),
    ("empty", "空白文件"),
)

SORT_LABEL = "排序"
SORT_OPTIONS: tuple[tuple[str, str], ...] = (
    ("mtime_desc", "最近修改"),
    ("relevance", "相关度优先"),
    ("name_asc", "名称 A-Z"),
    ("size_desc", "文件大小"),
)

FILTER_REFRESH_BTN = "↻ 刷新"
FILTER_REFRESHING_BTN = "↻ 同步中…"
FILTER_REFRESH_TIP = "同步本地文件最新位置与删除状态，并检查新文档"
SEARCH_FALLBACK_OR_HINT = "未找到同时包含全部关键词的文件，已自动放宽为包含任一关键词的结果。"
AI_SEARCH_PREFERRED_TYPE_FMT = "优先展示 {label}"

RESULT_COUNT_FMT = "找到 {total:,} 个，显示前 {shown:,} 个"
RESULT_COUNT_EXACT_FMT = "找到 {total:,} 个"

# ---------------------------------------------------------------------------
# 列表表头、勾选菜单与吸底批量操作条（手册 4.1.4 / 4.1.7）
# ---------------------------------------------------------------------------

TABLE_COL_NAME = "名称"
TABLE_COL_STATUS = "整理状态"
TABLE_COL_TAGS = "标签"
TABLE_COL_MTIME = "修改日期"
TABLE_COL_SIZE = "大小"
TABLE_COL_FOLDER = "所在文件夹"

CHECK_MENU_VISIBLE = "勾选当前显示的全部（≤ 300）"
CHECK_MENU_TOP_100 = "按当前排序勾选前 100 个"
CHECK_MENU_TOP_200 = "按当前排序勾选前 200 个"
CHECK_MENU_TOP_500 = "按当前排序勾选前 500 个"
CHECK_MENU_ALL_MATCHED = "勾选全部筛选结果（共 {total:,} 个）"
CHECK_MENU_CLEAR = "取消全部勾选"

BATCH_SELECTED_FMT = "已勾选 {count:,} 个"
BATCH_OVERFLOW_FMT = "已勾选 {count:,} 个（其中 {hidden:,} 个在列表下方未显示）"
BATCH_VIEW_LIST = "查看清单"
BATCH_DUPLICATE_HINT_FMT = "含 {count} 个有同内容副本的文件，副本默认不处理"
BATCH_AI_ACTION = "AI 整理"
BATCH_TAG_ACTION = "打标签"
BATCH_DELETE_ACTION = "删除…"
BATCH_CLEAR_ACTION = "取消勾选"
BATCH_CLEARED_TOAST = "筛选条件变了，已取消之前的勾选"

# ---------------------------------------------------------------------------
# AI 整理模式与文案（严格应用勘误 4）
# ---------------------------------------------------------------------------

AI_MENU_SMART = "智能整理（推荐）"
AI_MENU_FAST = "快速整理（只看文件名）"
AI_MENU_FINE = "细致整理（读正文片段）"
AI_MENU_DEEP = "深度识别（扫描件与旧格式专用）…"

AI_FAST_NAME = "快速整理"
AI_FINE_NAME = "细致整理"
AI_DEEP_NAME = "深度识别"
AI_SMART_NAME = "智能整理"

# ---------------------------------------------------------------------------
# 详情面板（手册 4.1.8）
# ---------------------------------------------------------------------------

DETAIL_OPEN = "打开"
DETAIL_OPEN_FOLDER = "打开所在文件夹"
DETAIL_MORE_BTN = "更多 ▾"
DETAIL_COLLAPSE_BTN = "收起 ›"
DETAIL_EDIT = "编辑标签和摘要"
DETAIL_COPY_PATH = "复制路径"
DETAIL_EXPAND = "展开全部"
DETAIL_COLLAPSE = "收起"
DETAIL_SUMMARY_AI = "摘要（AI 写的）"
DETAIL_SUMMARY_MANUAL = "摘要（我改过）"
DETAIL_SUMMARY_EMPTY = "还没有摘要"
DETAIL_TAGS_TITLE = "标签"
DETAIL_MY_TAGS = "我的标签："
DETAIL_AI_TAGS = "AI 标签："
DETAIL_INFO_TITLE = "文件信息"
DETAIL_LOCATION = "位置："
DETAIL_COPIES_TITLE_FMT = "同内容副本（{count}）"
DETAIL_COPY_OPEN = "打开"
DETAIL_COPY_LOCATE = "定位"
DETAIL_PLACEHOLDER = "单击左侧文件查看详情"
DETAIL_PLACEHOLDER_HINT = "空格切换勾选 · 双击打开文件 · Esc 清空勾选"
DETAIL_MANUAL_TAG_MARK = "● 有我的标签"

# ---------------------------------------------------------------------------
# 状态栏（手册 4.1.10）
# ---------------------------------------------------------------------------

STATUSBAR_LIBRARY_FMT = "本地 · 资料库共 {total:,} 个文件"
STATUSBAR_AI_CONNECTED = "豆包 AI：已连接 ●"
STATUSBAR_AI_DISABLED = "豆包 AI：未启用 ○"
STATUSBAR_AI_NEED_LOGIN = "豆包 AI：需要重新连接 !"
STATUSBAR_QUOTA_FMT = "今天已用 AI 次数 {count}（本机统计）"
STATUSBAR_TASK_RUNNING_FMT = "正在整理 {done}/{total}"
STATUSBAR_TASK_IDLE = "任务中心"
STATUSBAR_VIEW = "查看"

# ---------------------------------------------------------------------------
# 文件状态 → 列表 / 胶囊 / 操作映射（手册 2.4）
# ---------------------------------------------------------------------------

STATUS_PRIORITY: tuple[str, ...] = (
    "reading",
    "read_failed",
    "ai_failed",
    "rate_limited",
    "empty",
    "fine",
    "coarse",
    "manual",
    "none",
)

STATUS_META: dict[str, dict[str, str]] = {
    "none": {
        "list": "○ 未整理",
        "pill": "未整理",
        "token": "neutral",
        "primary": "AI 整理",
        "secondary": "编辑标签和摘要",
        "disabled": "",
    },
    "coarse": {
        "list": "◐ 已快速整理",
        "pill": "已快速整理",
        "token": "info",
        "primary": "细致整理（更准）",
        "secondary": "编辑标签和摘要",
        "disabled": "",
    },
    "fine": {
        "list": "● 已细致整理",
        "pill": "已细致整理",
        "token": "success",
        "primary": "编辑标签和摘要",
        "secondary": "重新整理",
        "disabled": "",
    },
    "manual": {
        "list": "● 已手动标注",
        "pill": "已手动标注",
        "token": "teal",
        "primary": "编辑标签和摘要",
        "secondary": "AI 整理",
        "disabled": "",
    },
    "empty": {
        "list": "– 空白文件",
        "pill": "空白文件",
        "token": "neutral",
        "primary": "打开文件",
        "secondary": "编辑标签",
        "disabled": "空白文件不需要 AI 整理",
    },
    "read_failed": {
        "list": "! 读不出文字",
        "pill": "读不出文字",
        "token": "warning",
        "primary": "深度识别…",
        "secondary": "手动加标签",
        "disabled": "这个文件读不出文字，无法快速整理或细致整理",
    },
    "ai_failed": {
        "list": "× AI 没回应",
        "pill": "AI 没回应",
        "token": "danger",
        "primary": "稍后重试",
        "secondary": "查看原因",
        "disabled": "",
    },
    "rate_limited": {
        "list": "× AI 太忙了",
        "pill": "AI 太忙了",
        "token": "danger",
        "primary": "稍后重试",
        "secondary": "领取今日 AI 次数",
        "disabled": "",
    },
    "reading": {
        "list": "↻ 正在整理",
        "pill": "正在整理",
        "token": "ai",
        "primary": "在任务中心查看",
        "secondary": "",
        "disabled": "整理完成后可编辑",
    },
}

# ---------------------------------------------------------------------------
# 隐私说明与豆包 AI 引擎标准说明（手册 2.2 / 2.3 + 勘误 4）
# ---------------------------------------------------------------------------

ENGINE_EXPLAIN_TITLE = "为什么电脑上装了豆包，还要启用「豆包 AI 引擎」？"
ENGINE_EXPLAIN_LEAD = (
    "你电脑上的豆包客户端是给人用的聊天窗口，DocFinder 没办法直接操控它。"
    "「豆包 AI 引擎」是 DocFinder 自带的一个小组件，用你的豆包账号登录后，"
    "代替 DocFinder 把文件信息发给豆包，请它写摘要、打标签。"
)
ENGINE_EXPLAIN_BULLETS: tuple[str, ...] = (
    "它不会改动、替代或影响你电脑上已经装好的豆包客户端，两者各用各的。",
    "不用购买任何 API Key，用的是你自己的豆包账号。",
    "AI 整理需要联网，内容会发送到豆包云端处理，不是在你电脑上离线完成的。",
    "不启用也没关系：本地搜和手动打标签完全可用，而且不联网。",
)

ENGINE_EXPLANATION = "\n".join((ENGINE_EXPLAIN_TITLE, ENGINE_EXPLAIN_LEAD, *ENGINE_EXPLAIN_BULLETS))

PRIVACY_TABLE: tuple[tuple[str, str, str], ...] = (
    ("快速整理", "只有文件名", "大批量、普通文件"),
    ("细致整理", "文件名 + 正文关键片段（头中尾节选）", "想要准确摘要的文件"),
    ("深度识别", "文件的临时只读副本（整份文件）", "扫描件与旧格式专用"),
    ("AI 帮我找", "只有你输入的那一句话", "想用大白话找文件时"),
)
PRIVACY_FOOTER = (
    "涉及敏感信息（如工资表、身份证件、合同金额）的文件，建议不要用 AI 整理。"
    "关闭 AI 后不会再发送新请求，但已经发出的内容无法撤回。"
)

# ---------------------------------------------------------------------------
# 设置、勘误 2/3/5 相关文案（供后续 Phase 复用）
# ---------------------------------------------------------------------------

SETTINGS_ENGINE_PATH_LABEL = "豆包 AI 引擎路径（高级）"
SETTINGS_TRAY_MINIMIZE = "点关闭按钮后隐藏到右下角小图标"
SETTINGS_AUTOSTART = "开机自动启动 DocFinder"
SETTINGS_TASKBAR_PIN = "一键设置任务栏常驻显示"
SETTINGS_DESKTOP_SHORTCUT = "一键创建桌面快捷方式"
SETTINGS_CONTEXT_MENU_ADD = "添加到右键菜单"
SETTINGS_CONTEXT_MENU_REMOVE = "从右键菜单移除"

REREAD_ALL_TITLE = "全部重新整理"
REREAD_ALL_COUNT_FMT = "待处理文件数：{count:,} 个"
REREAD_ALL_NOTE = "按批处理发送，自动跳过空白文件与同内容副本。会保留我的标签，消耗 AI 次数。"

# ---------------------------------------------------------------------------
# 概念大白话帮助字典（供 DfHelpTip 点击小卡片使用，手册 2.1）
# ---------------------------------------------------------------------------

HELP_TIPS: dict[str, str] = {
    "only_name_tags": SEARCH_ONLY_NAME_TAGS_HELP,
    "ai_engine": "DocFinder 自带的小组件，用你的豆包账号替 DocFinder 请豆包整理文件。",
    "quota": "DocFinder 在这台电脑上记录的本地调用次数，不是豆包官方剩余额度。",
    "duplicates": "内容一模一样的文件只显示最新的一个，其余收在「⧉+N」同内容副本里。",
    "sync": "看看常用文件夹里有没有新文件或被修改的文件，只提醒，不自动加入。",
}


# Phase 1 shared actions and copy for the existing windows.
TASK_VIEW_DETAILS = '查看详细记录'
CANCEL = '取消'
CLOSE = '关闭'
CONFIRM = '确认'
SUCCESS_PREFIX = '✓ '
ERROR_PREFIX = '× '
CHECKED_MARK = "☑"
UNCHECKED_MARK = "☐"
AI_RATE_LIMIT = "AI 太忙了，已保存当前进度。请稍后重试，或到豆包电脑版领取今日 AI 次数。"
CLAIM_DAILY_AI = '领取今日 AI 次数'
CHECK_FOLDER_CHANGES = '检查文件夹变化'
LIBRARY_MANAGE = '资料库管理'
ONBOARDING = '新手向导'
ALL_TYPES = '全部'
OTHER_TYPE = '其他'
MY_TAGS = '我的标签'
MODE_ALL = 'A 收录全部文件'
MODE_AI = 'B 快速整理后收录'
MODE_MANUAL = 'C 自己选择文件'
FOLDER_TYPE = '文件夹'
ADD_FOLDER = '添加目录'
REMOVE_SELECTED = '移除所选'
CHOOSE_FOLDERS = '选择常用文件夹'
LIBRARY_WINDOW_TITLE = 'DocFinder · 资料库管理'
LIBRARY_SCAN_START_HINT = '请选择常用文件夹，再扫描新文档。'
WATCH_FOLDERS = '常用文件夹'
REMEMBER_WATCH_FOLDERS = '保存为默认常用文件夹'
SCAN_NEW_FILES = '扫描新文档'
LIBRARY_AI_DISABLED_HINT = '快速整理已关闭，可在主界面「设置」重新开启。'
SELECT_ALL = '全选'
DESELECT_ALL = '取消全选'
LIBRARY_ONLY_WORK = '仅看 AI 判定工作文档'
ADD_OTHER_FILES = '添加其他文件…'
NEXT_PAGE = '下一页'
PREVIOUS_PAGE = '上一页'
FILE_NAME = '文件名'
FILE_TYPE = '类型'
AI_SUGGESTION = 'AI 建议'
FILE_PATH = '路径'
LIBRARY_IMPORT_SELECTED = '确认收录所选'
LIBRARY_RESCAN_HINT = '常用文件夹或收录方式已更改，请扫描新文档。'
WATCH_FOLDERS_UNAVAILABLE = '常用文件夹不可用'
WATCH_FOLDERS_REQUIRED = '请添加至少一个可访问的目录。'
AI_DISABLED = 'AI 已关闭'
LIBRARY_AI_ENABLE_HINT = '请在「设置」重新允许使用 AI。'
LIBRARY_SCANNING = '正在扫描常用文件夹…'
LIBRARY_SAVE_ROOTS_ERROR = '无法保存常用文件夹'
LIBRARY_DISCOVERED = '发现 {discovered} 个尚未收录的文档，已跳过 {skipped} 个已收录的文档'
LIBRARY_CLASSIFICATION_PARTIAL_ERROR = '部分 AI 分类失败'
LIBRARY_AI_IGNORE = 'AI 建议忽略'
CHOOSE_FILES_TO_IMPORT = '手动选择要收录的文件'
ALL_FILES = '所有文件'
LIBRARY_MANUAL_ADD_REPORT = '手动选择已处理，跳过 {ignored} 个已收录的文件。'
LIBRARY_IMPORTING = '正在收录…'
LIBRARY_IMPORT_REPORT = '新增 {added} 项，跳过已收录的 {skipped} 项，失败 {failed_count} 项。'
LIBRARY_IMPORT_STOPPED = (
    '已停止，已保存的结果会保留。\n'
)
LIBRARY_MORE_ERRORS = (
    '\n'
    '另有 {count} 项失败。'
)
LIBRARY_IMPORT_RESULT = '收录结果'
LIBRARY_CLASSIFYING = '正在让豆包分类，停止将在当前批次完成后生效。'
LIBRARY_ACTION_ERROR_HINT = '操作失败，请查看错误详情。'
LIBRARY_AI_SCAN_ERROR = '快速整理失败'
ACTION_ERROR = '操作失败'
LIBRARY_SCAN_STOPPED = '已停止扫描，已返回的批次仍可确认收录。'
LIBRARY_STOPPING = '正在停止，等待当前文件或批次结束…'
LIBRARY_PAGE_REPORT = '{count} / {pages} 页 · 已勾选 {checked_count} 项'
LOGIN_RESUME_ERROR = '无法恢复登录进程 (NTSTATUS 0x{count:08X})'
LOGIN_CANCELLED = '扫码登录已取消。'
LOGIN_QR_TIMEOUT = '二维码登录超时，请重新点击扫码登录。'
ENGINE_EXIT_CODE = '豆包 AI 引擎退出码：{code}'
LOGIN_NOT_CONNECTED_HINT = '账号未登录，请点击「扫码连接豆包账号」。'
LOGIN_CONNECTED_HINT = '豆包账号已登录，可以进入下一步。'
LOGIN_UNCONFIRMED_HINT = '未能确认登录状态（退出码 {returncode}），请扫码登录后重试。'
TASKBAR_SETTINGS_REJECTED = 'Windows 未能打开任务栏设置。'
TASKBAR_SETTINGS_ERROR = '无法打开任务栏设置'
TASKBAR_SETTINGS_FALLBACK = (
    '可手动打开 Windows 设置 → 个性化 → 任务栏。\n'
    '{exc}'
)
TASKBAR_SETTINGS_HINT = '在系统设置中将 DocFinder 开关打开，即可常驻任务栏小图标。'
DESKTOP_SHORTCUT_WINDOWS_ONLY = "仅 Windows 支持创建 DocFinder 桌面快捷方式。"
DESKTOP_SHORTCUT_SCRIPT_MISSING = "找不到启动脚本：{path}"
DESKTOP_SHORTCUT_PYTHON_MISSING = "找不到图形版 Python：pythonw.exe"
DESKTOP_SHORTCUT_TARGET_MISSING = "找不到启动程序：{path}"
DESKTOP_SHORTCUT_ICON_ERROR = "无法生成 DocFinder 图标：{path}"
DESKTOP_SHORTCUT_FAILED = "Windows 未能创建桌面快捷方式。"
DESKTOP_SHORTCUT_ERROR = '无法创建桌面快捷方式'
DESKTOP_SHORTCUT_CREATED = '已创建桌面快捷方式'
DESKTOP_SHORTCUT_HINT = (
    '{path}\n'
    '双击 DocFinder 图标即可启动。'
)
SETUP_OPERATION_TIMEOUT = '操作超时，请检查网络或安装窗口后重试。'
SETUP_INSTALLER_EXIT_CODE = '安装程序退出码 {returncode}'
SETUP_NODE_REQUIRED = '电脑没有 npm 或 winget。请先安装 Node.js LTS，再点击「一键准备 AI 引擎」。'
SETUP_NODE_INSTALLING = '正在用 winget 安装 Node.js LTS，请留意 Windows 安装提示…'
SETUP_NODE_INSTALL_ERROR = (
    'Node.js 自动安装失败。请手动安装 Node.js LTS 后重试。\n'
    '{exc}'
)
SETUP_NPM_NOT_FOUND = 'Node.js 安装后仍未找到 npm。请重开 DocFinder，或确认 Node.js 已安装并重试。'
SETUP_ENGINE_INSTALLING = '正在通过 npm 安装豆包 AI 引擎…'
SETUP_ENGINE_INSTALL_ERROR = (
    '豆包 AI 引擎安装失败。请检查网络后重试，或在设置中指定已安装的引擎路径。\n'
    '{exc}'
)
SETUP_ENGINE_NOT_FOUND = '安装已完成，但未找到豆包 AI 引擎。可重开 DocFinder 后再试，或在设置中指定引擎路径。'
SETUP_CONTEXT_MENU_MISSING = '程序目录缺少右键菜单脚本，请核对安装包中的 scripts 文件夹。'
STARTUP_SETTINGS_REJECTED = 'Windows 拒绝修改开机启动设置。'
STARTUP_FEATURE = '开机自启'
CONTEXT_MENU_FEATURE = '资源管理器右键菜单'
DESKTOP_SHORTCUT_FEATURE = '桌面快捷方式'
SETUP_FEATURE_PROGRESS = '正在配置{label}…'
WIZARD_ENGINE_STEP = '准备 AI 引擎与授权'
WIZARD_LIBRARY_STEP = '选择常用文件夹与首次收录'
WIZARD_BACK = '上一步'
WIZARD_PRIVACY = (
    '资料库和标签保存在本地。\n'
    '使用 AI 时，文件名、正文片段、搜索语句或文件副本可能发给豆包。\n'
    '敏感文件请勿使用 AI。'
)
WIZARD_CONSENT_ON = '允许使用 AI（开启 AI 标签和摘要）'
WIZARD_CONSENT_OFF = '暂不允许（仅使用本地离线检索与手动打标签）'
WIZARD_SETUP_ENGINE = '1. 一键准备 AI 引擎'
WIZARD_CONNECT_ENGINE = '2. 扫码连接豆包账号'
WIZARD_SETUP_LOCAL = '一键开启本地快捷方式与右键菜单'
WIZARD_SUPPORTED_TYPES = '自动扫描仅包含 Word、PPT、PDF 和 Excel 文档。'
WIZARD_IMPORT_MODE = '首次收录方式'
WIZARD_CONNECTED = '✓ 已登录'
WIZARD_NOT_CONNECTED = '尚未连接豆包账号'
WIZARD_ENGINE_MISSING = '尚未找到豆包 AI 引擎'
WIZARD_NEXT = '下一步'
WIZARD_START_IMPORT = '开始收录文件'
WIZARD_CONNECTION_REQUIRED = '请先完成一键配置并扫码连接豆包账号。'
DATABASE_UNAVAILABLE = '数据库不可用'
DATABASE_RECOVERY_HINT = '请先恢复数据库连接。'
WIZARD_OFFLINE_MODES = 'AI 已关闭，请选择 A 或 C 收录。'
WIZARD_CHECKING_CONNECTION = '已找到豆包 AI 引擎，正在检查登录状态…'
WIZARD_LOCAL_READY = '本地环境配置完成。'
WIZARD_LOCAL_PARTIAL = '部分本地功能未启用，可稍后在设置中重试。'
WIZARD_CONFIG_NOT_SAVED = '配置未保存，请检查程序目录权限后重试。'
WIZARD_CONFIGURING = '正在配置 DocFinder…'
WIZARD_GENERATING_QR = '正在生成二维码…'
SAVE_CONFIG_ERROR = '无法保存配置'
LOGIN_STOPPING = '正在停止扫码登录…'
WIZARD_ESTIMATING = '正在统计预估文档数…'
WIZARD_FOLDERS_REQUIRED = '请添加至少一个常用文件夹。'
WIZARD_ESTIMATE = '预计可扫描 {count:,} 个文档。'
LOGIN_QR_WINDOW_TITLE = '扫码连接豆包账号'
LOGIN_QR_READY = '二维码已打开，请使用豆包 App 扫码。'
LOGIN_QR_OPEN_ERROR = '无法打开二维码：{exc}'
WIZARD_ACTION_ERROR = '操作失败：{error}'
SETTINGS_CONSENT = '允许使用 AI（开启 AI 功能）'
SETTINGS_CONSENT_HINT = '关闭后，后续 AI 请求将停止。已发送的请求无法撤回。'
SETTINGS_ABOUT = '关于'
SETTINGS_CREDITS = 'CXB（Gemini/CodeX共同完成，许愿式编程，使用反馈和软件更新请到GITHUB）'
SETTINGS_SAVE = '保存设置'
CONTEXT_MENU_ADDED = '右键菜单已注册。'
CONTEXT_MENU_REMOVED = '右键菜单已卸载。'
CONTEXT_MENU_TITLE = '右键菜单'
BROWSER_ERROR = '无法打开浏览器'
GITHUB_FALLBACK = '请手动打开 https://github.com/eliopi614/DocFinder。'
STARTUP_UPDATE_REJECTED = 'Windows 未能更新当前用户的开机启动设置。'
SETTINGS_SAVE_ERROR = '无法保存设置'
STARTUP_UPDATE_ERROR = '开机启动设置未更新'
TAG_WINDOW_TITLE = 'DocFinder · 查看/修改文件信息'
TAG_SELECTED_COUNT = '已选中 {head_count} 个项目'
TAG_MORE_ITEMS = '… 等 {count} 项'
TAG_NO_PATHS = '（未接收到路径）'
TAG_LOCATION = '位置：{base}'
TAG_EXISTING = '当前已有标签'
TAG_EDIT_SUMMARY = '文件摘要（可手动修改）'
TAG_INPUT_LABEL = '输入标签（空格或逗号分隔多个）'
TAG_COMMON = '常用标签'
TAG_SUMMARY_KEYS = '回车 = 保存标签与摘要 · 标签上的 × 可移除 · Esc 关闭'
TAG_KEYS = '回车 = 保存标签 · 标签上的 × 可移除 · Esc 关闭'
TAG_NO_FILES_UPDATED = '没有文件被更新（文件可能已被移动或删除）'
TAG_SAVED_WITH_DB_FALLBACK = '已保存 {updated} 项（其中 {ads_failed_count} 项不支持隐形标签，已保存在数据库）'
TAG_SAVED = '已保存 {updated} 项'
TAG_LOAD_ERROR = '读取已有标签失败：{exc}'
TAG_REMOVE_ERROR = '移除失败：{exc}'
TAG_REMOVED = '已移除标签「{tag}」，影响 {updated} 项'
TAG_DB_FALLBACK = '（其中 {ads_failed_count} 项不支持隐形标签，已保存在数据库）'
TAG_FILE_HAS_NO_TAGS = '该文件暂无标签，可在下方输入框添加。'
TAG_SELECTION_HAS_NO_TAGS = '所选文件暂无标签。'
TAG_BATCH_LEGEND = '蓝色 = 我的标签（点击 × 移除，n/总数 表示带有该标签的文件数）；灰色 = AI 标签（只读）'
TAG_LEGEND = '灰色为 AI 标签，只读；蓝色我的标签可点击 × 移除。'
TAG_SUMMARY_SAVE_ERROR = '摘要保存失败：{exc}'
TAG_SUMMARY_FILE_MISSING = '摘要保存失败：文件可能已被移动或删除'
TAG_OR_SUMMARY_REQUIRED = '请输入标签，或修改摘要后点击保存'
TAG_REQUIRED = '请先输入标签'
TAG_SAVE_ERROR = '保存失败：{exc}'
TAG_FIRST_ERROR = '{failed_count} 项打标失败，首项 {count}：{error}'
SUMMARY_SAVED_LOCALLY = '摘要已保存在资料库'
SUMMARY_UPDATED = '摘要已更新'
SUMMARY_NOT_SAVED = '摘要未保存'
TAG_NO_CHANGES = '没有需要保存的修改'
TAG_APPEND = '追加标签'
TAG_REMOVE = '移除标签'
BATCH_UNIT = '批'
TASK_PROGRESS_IDLE = '进度：—'
TASK_PREPARING = '正在准备…'
TASK_PROGRESS = '进度：{done} / {total} ({percent:.1f}%)'
TASK_BATCH_PROGRESS = ' · 第 {part}/{parts} {unit}'
TASK_MERGED_COPIES = ' · 合并 {skipped} 个副本'
TASK_LOG_WINDOW_TITLE = 'DocFinder · 任务详细记录'
CREDITS_NOTICE = (
    '请在豆包电脑版手动领取。DocFinder 的豆包 AI 引擎与豆包电脑版共用 AI 次数。'
    '平时使用 DocFinder 无需打开豆包电脑版。'
)
MAIN_DISCLAIMER = (
    '① 资料库和标签保存在本机。使用 AI 时，文件名、正文片段、搜索语句或文件副本会交给豆包 AI 引擎'
    '（DeepSeek V4.1 Flash）。敏感文件请勿使用 AI。\n'
    '② 检查常用文件夹变化时，已收录文件移动后可保留标签和摘要。修改文件内容后可右键手动更新。\n'
    '③ 连续整理可能触发豆包风控。建议每次细致整理不超过 500 个文件，两次任务之间留出间隔。'
)
ALL_STATUSES = '全部状态'
HAS_MY_TAGS = '有我的标签'
AI_SUMMARY = 'AI 摘要'
FILE_PATH_TITLE = '文件路径'
DUPLICATE_FILES = '同内容副本'
CHOOSE_DETAIL_FILE = '选择文件查看详情'
AI_TAGS = 'AI 标签'
NO_AI_SUMMARY = '暂无 AI 摘要'
LIBRARY_ALREADY_OPEN = '资料库已打开'
LIBRARY_ALREADY_OPEN_HINT = '请处理完当前资料库窗口，再回到向导开始首次收录。'
LIBRARY_DATABASE_ERROR = '数据库未就绪，无法打开资料库'
ENGINE_CONFIGURED = '● 豆包 AI 引擎：已配置'
ENGINE_NOT_CONFIGURED = '○ 豆包 AI 引擎：未配置'
ENGINE_DISABLED_SETTINGS = 'AI 已关闭 · 设置'
QUOTA_WITH_LAST = '今天已用 AI 次数 {calls} 次（本机统计，上次任务 {last_calls} 次）'
QUOTA_DECREASED = '减少'
QUOTA_INCREASED = '增加'
QUOTA_CHANGE = ' · 上次记录的 AI 次数{direction} {amount:g}'
QUOTA_REPORTED_USAGE = ' · 上次报告用量 {usage:g}'
QUOTA_CURRENT_RUN = ' · 仅本次运行'
AI_DISABLED_SETTINGS_HINT = 'AI 功能已关闭，可在「设置」重新开启。'
LIBRARY_COUNT_ERROR = '读取收录状态失败：{exc}'
LIBRARY_OVERVIEW = '已收录：{total:,} 项（已用 AI 整理 {summarized:,} · 我的标签 {tagged:,}）'
SYNC_LAST_CHECK = '最近检查：{time_text} '
SYNC_SUCCEEDED = '✓ 成功'
SYNC_FAILED = '× 失败'
LIBRARY_UPDATE_ERROR = '无法检查资料库更新：{exc}'
UPDATE_UI_ERROR = '无法更新界面：{exc}'
REFRESH_UI_ERROR = '无法刷新界面：{exc}'
MAIN_READY = '就绪'
IMPORTANT_NOTICE = '【重要提醒】'
FAST_ACTION_HINT = '只看文件名，最省 AI 次数。优先处理勾选项，未勾选时处理当前筛选中未整理的文件。'
FINE_ACTION_HINT = '分批阅读勾选文件的正文节选，比快速整理更耗 AI 次数。相似文件只读一份，再点一次可以停止。'
DEEP_ACTION_HINT = '把勾选文件的副本交给豆包逐份读取，可能更耗 AI 次数。推荐用于读不出文字的扫描 PDF 或旧 DOC。'
LIBRARY_ACTION_HINT = '从指定目录查找新文档，选择全部收录、交给 AI 筛选或自己勾选。'
SYNC_ACTION_HINT = '检查默认常用文件夹中已收录的文件的移动和删除，并统计发现的新文档。'
WIZARD_ACTION_HINT = '两步完成环境配置、授权、常用文件夹选择和首次收录。'
QUOTA_ACTION_HINT = '查看如何在豆包电脑版手动领取免费 AI 次数。'
SETTINGS_ACTION_HINT = '更换豆包 AI 引擎路径，或设置点 X 时是隐藏到小图标还是退出。'
REMOVE_SELECTED_FILES = '删除所选'
REMOVE_SELECTED_HINT = '优先处理勾选的文件，未勾选时处理高亮行。确认后可仅从资料库移除，或将原文件移至回收站。'
AI_SEARCH_HINT = '用一句话搜索，例如「两个月前签的合同」。会调用一次豆包 AI 解析日期和关键词。'
SEARCH_SCOPE_HINT = '取消勾选后将扩大范围，检索已保存的完整 AI 摘要。'
LIBRARY_OVERVIEW_UNKNOWN = '已收录：—'
SYNC_NOT_YET_RUN = '最近检查：暂无记录'
QUOTA_STATUS_HINT = '只统计 DocFinder 的 AI 调用。点击可查看领取免费 AI 次数的方法。'
SHOW_ALL_TYPES = '显示所有类型的搜索结果。'
SHOW_ONE_TYPE = '只显示「{label}」类搜索结果。'
CHECKED_NONE = '已勾选 0 项'
CHECK_TOP_COUNT = '选{count}'
CHECK_TOP_HINT = '勾选当前筛选结果的前 {count} 个文件。'
OPEN_FILE = '打开文件'
REVEAL_FOLDER = '定位文件夹'
EDIT_FILE_INFO = '查看/修改文件信息'
STATE_COLUMN = '状态'
SUMMARY_COLUMN = '摘要'
REVEAL_IN_FOLDER = '定位到文件夹'
DELETE = '删除'
DATABASE_MODULE_UNAVAILABLE = '资料库连接不可用'
DATABASE_NOT_READY = '数据库未就绪：{count}'
SEARCH_ERROR = '搜索失败：{exc}'
MATCHING_FILES_ERROR = '读取当前筛选结果失败：{exc}'
SEARCH_KEYWORD = '，关键词「{query}」'
SEARCH_NO_RESULTS = '{scope}{keyword}：没有匹配结果'
SEARCH_RESULTS = '{scope}{keyword}：命中 {rows_count} 项（双击打开，右键更多操作）'
DUPLICATE_FILE_NAME = '{name} (+{copies}个同内容副本)'
CHECKED_COUNT = '已勾选 {checked_count} 项'
FILE_MISSING = '文件不存在：{path}'
OPEN_ERROR = '打开失败：{exc}'
REVEAL_ERROR = '定位失败：{exc}'
TAG_WINDOW_ERROR = '标签弹窗不可用：{exc}'
TAG_FILES_ERROR = '打标失败：{exc}'
REMOVE_SELECTION_REQUIRED = '请先勾选要删除的文件'
REMOVE_WINDOW_TITLE = '确认删除所选文件'
REMOVE_CONFIRM_COUNT = '确认处理所选的 {paths_count} 个文件？'
REMOVE_LIBRARY_ONLY = '仅从资料库移除'
REMOVE_TO_RECYCLE = '连同原文件移至回收站'
REMOVE_CONSEQUENCES = '仅移除：文件留在原位置。移至回收站：原路径将失去该文件。如果 Windows 提示要永久删除，请取消该提示。'
REMOVE_IN_PROGRESS = '正在处理所选文件…'
REMOVE_TASK = '批量操作'
REMOVE_RECYCLED = '已移至回收站并移除 {removed_count} 项'
REMOVE_FROM_LIBRARY = '已从资料库移除 {removed_count} 项'
REMOVE_FAILED_COUNT = '{failed_count} 项处理失败'
AI_QUERY_REQUIRED = '请先输入一句话描述，例如「上个月和华为签的合同」'
AI_QUERY_PARSING = '解析中…'
AI_QUERY_STARTING = '正在调用豆包 AI 理解搜索语句…'
AI_QUERY_FALLBACK = 'AI 解析失败（已退回普通搜索）：{error}'
AI_QUERY_PARSED = 'AI 解析：{count}'
AI_QUERY_DATE_RANGE = '（时间范围 {date_hint}）'
AI_QUERY_RESULTS = '{note}，命中 {rows_count} 项'
TASK_STOPPING = '正在停止…'
AI_STOP_HINT = '等待当前批次或文档组完成后停止。'
REREAD_NO_FILES = '资料库暂无可细致整理文件。'
REREAD_CONFIRM_COUNT = '将处理资料库中全部 {paths_count} 个文件，更新 AI 摘要和 AI 标签，保留我的标签。此操作会消耗 AI 次数，是否继续？'
AI_SELECT_FILES = '请选择文档'
AI_SELECTION_REQUIRED = '请先勾选要{count}的文件，或点击列表第一列的表头。'
FAST_NO_PENDING_FILES = '当前筛选没有可以快速整理的未整理文件。'
STOP_AI_ACTION = '停止{name}'
PREPARE_AI_COUNT = '准备{name}，选中 {paths_count} 个文件。'
PREPARE_AI = '正在准备{name}…'
AI_READING_FILE = '正在整理 {count}'
AI_STOPPED = '已停止'
AI_FINISHED = '结束'
AI_TASK_SUMMARY = '{name}{count} · 完成 {done} 项，失败 {failure_count} 项'
AI_ERRORS_TITLE = 'AI 整理失败详情'
AI_MORE_ERRORS = '另有 {count} 项失败。'
SYNC_DATABASE_ERROR = '数据库未就绪，无法检查文件夹'
SYNC_CONFIGURE_FOLDERS = '请先在资料库管理中设置默认常用文件夹。'
SYNC_BUTTON_RUNNING = '正在检查文件夹…'
SYNC_STARTING = '正在检查常用文件夹变化…'
SYNC_NO_ACCESSIBLE_FOLDERS = '默认常用文件夹的目录均不可访问。'
SYNC_RECORD_ERROR = '{error} 无法记录检查结果：{exc}'
SYNC_ERROR = '检查文件夹失败：{error}'
SYNC_RESULT = (
    '检查完成，更新位置 {updated} 项，从资料库移除 {removed} 项。另发现 {new_documents} 个尚未收录的新'
    '文档，可在资料库管理收录'
)
TRAY_TOOLTIP = 'DocFinder · 左键搜索 / 右键菜单'
TRAY_HIDDEN = '已最小化到右下角小图标：左键直接搜索，右键可退出'
TASKBAR_MINIMIZED = '已最小化到任务栏（Ctrl+Q 退出）'
EXIT_WAIT_TASKS = '等待当前后台操作结束后退出…'
TRAY_OPEN = '打开主界面'
TRAY_QUIT = '退出'
CONFIRM_VIEW_ITEMS = '查看清单（{items_count}）'
CONFIRM_COUNTDOWN = '{seconds} 秒后可确认'

# ---------------------------------------------------------------------------
# Phase 3：主窗口重构、AI 帮我找、空状态、安全删除窗、任务中心
# ---------------------------------------------------------------------------

# AI 帮我找解析条与隐私提示（手册 4.1.3）
AI_SEARCH_PRIVACY_HINT = "这句话会发送给豆包理解，不会发送你的文件。"
AI_SEARCH_HINT_DISMISS = "知道了"
AI_SEARCH_PARSING_BANNER = "正在联网理解你的话…（只发送这句话）"
AI_SEARCH_PARSED_FMT = "已理解为：{summary}"
AI_SEARCH_EDIT_CONDITIONS = "修改条件"
AI_SEARCH_SWITCH_LOCAL = "改用本地搜"
AI_SEARCH_FAIL_BANNER = "AI 没能理解这句话（可能是网络不通或 AI 太忙）"
AI_SEARCH_FALLBACK_LOCAL = "用这句话本地搜"
AI_SEARCH_RETRY = "重试"
AI_SEARCH_KEYWORD_PART_FMT = "关键词「{keywords}」"
AI_SEARCH_DATE_PART_FMT = "日期 {date_range}"
AI_SEARCH_TYPE_PART_FMT = "类型 {label}"

# 四类空状态（手册 4.1.9）
EMPTY_LIB_TITLE = "还没有收录任何文件"
EMPTY_LIB_DESC = "选几个常放文档的文件夹，DocFinder 会把里面的文件收录进来，以后秒搜。"
EMPTY_LIB_PRIMARY = "选择文件夹开始收录"
EMPTY_LIB_SECONDARY = "重新运行新手引导"

EMPTY_SEARCH_TITLE_FMT = "没找到「{query}」"
EMPTY_SEARCH_DESC = "试试换个词；或取消「只搜名称和标签」，连摘要一起搜。"
EMPTY_SEARCH_INCLUDE_SUMMARY = "连摘要一起搜"
EMPTY_SEARCH_TRY_AI = "让 AI 帮我找"

EMPTY_FILTER_TITLE = "当前筛选下没有文件"
EMPTY_FILTER_DESC_FMT = "已选：{scope}"
EMPTY_FILTER_CLEAR = "清除筛选"

EMPTY_AI_TITLE = "还没有启用豆包 AI"
EMPTY_AI_DESC = (
    "你电脑上的豆包客户端是给人用的聊天窗口，DocFinder 没办法直接操控它。"
    "「豆包 AI 引擎」是 DocFinder 自带的一个小组件，不启用也能本地搜和手动打标签。"
)
EMPTY_AI_PRIMARY = "启用豆包 AI"
EMPTY_AI_SECONDARY = "AI 会发送什么？"

# 详情面板状态行动卡与补充文案（手册 4.1.8）
DETAIL_CARD_READ_FAILED = "这个文件读不出文字，可能是扫描件、图片版 PDF 或很老的格式。"
DETAIL_CARD_AI_FAILED_FMT = "上次 AI 没给出结果（{reason}）。"
DETAIL_CARD_RATE_LIMITED = "上次 AI 太忙了或次数已用满，请稍后重试。"
DETAIL_CARD_EMPTY = "文件里没有内容，不需要 AI 整理。"
DETAIL_CARD_READING = "AI 正在整理这个文件…"
DETAIL_OPEN_SEE = "打开看看"
DETAIL_PATH_COPIED = "已复制文件路径"
DETAIL_COLLAPSE_RAIL_TEXT = "详\n情"
DETAIL_NO_TAGS = "暂无标签"
DETAIL_SIZE_MTIME_FMT = "大小 {size} · 修改 {mtime}"
DETAIL_MORE_SHOW_COL_SIZE = "显示「大小」列"
DETAIL_MORE_SHOW_COL_FOLDER = "显示「所在文件夹」列"
STATUSBAR_HOVER_FOLDER_FMT = "位置：{folder}"

# AI 整理确认窗（手册 4.1.6）
AI_NOT_ENABLED_SHORT = "未启用 AI"
AI_CONFIRM_TITLE_FMT = "AI 整理 {count:,} 个文件"
AI_CONFIRM_LEAD = "DocFinder 已经按文件情况安排好了："
AI_CONFIRM_BUCKET_COARSE_FMT = "快速整理  {count:,} 个   会发送：只有文件名"
AI_CONFIRM_BUCKET_FINE_FMT = "细致整理  {count:,} 个   会发送：文件名 + 正文头中尾关键片段（自动跳过目录）"
AI_CONFIRM_BUCKET_DIRECT_FMT = "深度识别  {count:,} 个   会发送：整份文件的临时只读副本"
AI_CONFIRM_BUCKET_SKIP_FMT = "跳过      {count:,} 个   {detail}"
AI_CONFIRM_BUCKET_PENDING_DEEP_FMT = "待你决定  {count:,} 个   读不出文字 → 可稍后用「深度识别」"
AI_CONFIRM_SKIP_EMPTY_FMT = "空白文件 {count:,} 个"
AI_CONFIRM_SKIP_FINE_FMT = "已细致整理 {count:,} 个"
AI_CONFIRM_SKIP_READING_FMT = "正在整理 {count:,} 个"
AI_CONFIRM_CLOUD_WARNING = (
    "内容会发送到豆包云端处理（DeepSeek V4.1 Flash，需联网）。敏感文件建议不要用 AI。\n"
    "今天已用 AI 次数 {calls}（本机统计，不是官方剩余额度）\n"
    "单次细致整理建议不超过 500 个。"
)
AI_CONFIRM_DEEP_EXTRA = "深度识别会发送整份文件的临时只读副本，最耗 AI 次数，不会跳过确认。"
AI_CONFIRM_SAME_COPY_NOTE = "含 {count:,} 组同内容副本，每组只发送代表文件一次。"
AI_CONFIRM_SKIP_REMEMBER = "以后 50 个以内的快速整理 / 细致整理不再确认"
AI_CONFIRM_START_FMT = "开始整理 {count:,} 个"
AI_CONFIRM_OVER_500_TITLE = "待细致整理超过 500 个文件，请选择处理方式："
AI_CONFIRM_OVER_500_TOP = "只细致整理前 500 个"
AI_CONFIRM_OVER_500_COARSE = "全部改为快速整理"
AI_CONFIRM_NOTHING_TO_SEND = "没有需要发送给 AI 的文件。"

# 隐私说明窗 & 勾选清单窗 & 帮助/关于
PRIVACY_DIALOG_TITLE = "AI 会发送什么？"
CHECKED_LIST_TITLE_FMT = "已勾选的文件（共 {count:,} 个）"
CHECKED_LIST_REMOVE_BTN = "取消勾选选中项"
CHECKED_LIST_HINT = "这里展示所有已勾选文件（含列表下方未显示的项）。"
ABOUT_TITLE = "关于 DocFinder"
ABOUT_OPEN_GITHUB = "打开 GitHub 主页"
HELP_TITLE = "使用帮助"
HELP_BODY = (
    "常用快捷键：\n"
    "  Ctrl+F  聚焦搜索框\n"
    "  Space   切换当前行勾选\n"
    "  Ctrl+A  勾选当前显示的全部行\n"
    "  Esc     有勾选先清空勾选，无勾选清空搜索框\n"
    "  Enter   打开当前查看的文件\n"
    "  Ctrl+T  编辑标签和摘要\n"
    "  Delete  删除已勾选或当前查看的文件\n"
    "  F5      刷新列表\n"
    "  Ctrl+Q  退出 DocFinder\n\n"
    "小提示：\n"
    "  · 单击行只查看详情，不改变勾选；批量操作只认勾选。\n"
    "  · 同内容副本只显示最新一份，可在右侧详情面板查看或单独打开副本。"
)

# 安全删除确认窗（手册 4.6）
DELETE_DIALOG_TITLE_FMT = "删除 {count:,} 个文件？"
DELETE_DIALOG_PROMPT = "请选择怎么处理："
DELETE_OPTION_LIBRARY_TITLE = "只从 DocFinder 资料库移除"
DELETE_OPTION_LIBRARY_DESC = (
    "文件本身原样留在电脑里，不会被删除。"
    "下次检查文件夹变化时，仍在常用文件夹里的文件会被再次发现为新文档（不自动收录）。"
)
DELETE_OPTION_RECYCLE_TITLE = "移到 Windows 回收站"
DELETE_OPTION_RECYCLE_DESC = (
    "文件会从原文件夹消失，可以在回收站里还原。"
    "如果 Windows 提示要永久删除，请取消该提示。"
)
DELETE_FILES_TOGGLE_FMT = "涉及的文件（{count:,}）"
DELETE_MORE_FILES_FMT = "还有 {count:,} 个"
DELETE_INCLUDE_COPIES_FMT = "同时处理 {count:,} 个同内容副本（勾选后上方清单会列出副本路径）"
DELETE_CONFIRM_LIBRARY_FMT = "从资料库移除 {count:,} 个"
DELETE_CONFIRM_RECYCLE_FMT = "移到回收站（{count:,} 个）"
DELETE_TOAST_RECYCLE_OK_FMT = "已移到回收站 {removed:,} 个"
DELETE_TOAST_RECYCLE_PARTIAL_FMT = "已移到回收站 {removed:,} 个；{failed:,} 个没能移动"
DELETE_TOAST_LIBRARY_OK_FMT = "已从资料库移除 {removed:,} 个"
DELETE_TOAST_LIBRARY_PARTIAL_FMT = "已从资料库移除 {removed:,} 个；{failed:,} 个没能处理"

# 任务中心抽屉（手册 4.7）
TASK_CENTER_TITLE = "任务中心"
TASK_TAB_PROGRESS = "进度"
TASK_TAB_NEEDS_ATTENTION = "需要处理"
TASK_TAB_NEEDS_ATTENTION_FMT = "需要处理 ({count})"
TASK_TAB_LOGS = "详细记录"
TASK_DRAWER_COLLAPSE = "˅ 收起"
TASK_STOP_BTN = "停止"
TASK_STOPPING_BTN = "正在停止…（等当前文件处理完）"
TASK_STOP_NOTE = "已经发给 AI 的请求无法撤回"
TASK_RESUME_FMT = "继续处理剩下的 {count:,} 个"
TASK_VIEW_RESULT = "查看结果"
TASK_QUEUED_LABEL = "排队中"
TASK_NO_ACTIVE = "当前没有运行中的任务"
TASK_NO_NEEDS_ATTENTION = "目前没有需要处理的文件"
TASK_COPY_ALL_LOGS = "复制全部"
TASK_OPEN_LOG_FOLDER = "打开记录文件所在文件夹"
TASK_EXPORT_LIST = "导出清单"
TASK_EXPORT_TITLE = "导出文件清单"
TASK_EXPORT_DONE_FMT = "已导出 {count:,} 条到 {path}"
TASK_COPIED_TOAST = "已复制到剪贴板"
TASK_DONE_TOAST_FMT = "整理完成：成功 {succeeded}，需要处理 {failed}"
TASK_ACTIVE_META_FMT = "当前：{item} · 成功 {succeeded} · 跳过 {skipped} · 失败 {failed}"
TASK_PARTIAL_FMT = "◼ {title} · 已停止，完成了一部分（{done}/{total}）"
TASK_COMPLETED_FMT = "✓ {title} · 完成 {succeeded} 项"
TASK_FAILED_FMT = "× {title} · 成功 {succeeded}，失败 {failed}"
TASK_QUEUED_TOAST = "当前有任务在运行，新任务已加入队列"
TASK_NAV_BADGE_FMT = "{label} ↻{count}"
TASK_LOG_EMPTY = "暂无任务记录。"

# 窗口生命周期与首次托盘提示（手册 4.1.11）
FIRST_TRAY_TOAST = "DocFinder 还在右下角运行，右键小图标可以退出。"
QUIT_CONFIRM_TITLE = "退出 DocFinder？"
QUIT_CONFIRM_MSG_FMT = "正在整理 {done}/{total}。退出会停止任务，已完成的会保留。"
QUIT_CONFIRM_GENERIC_MSG = "当前有后台任务正在运行。退出会停止任务，已完成的会保留。"
QUIT_CONFIRM_STOP = "停止并退出"

# ---------------------------------------------------------------------------
# Phase 4：新手引导 4 步单窗口、AI 引擎连接卡、资料库管理、设置三分组
# ---------------------------------------------------------------------------

# 新手引导 4 步（手册 4.2）
WIZARD_STEP_1 = "欢迎"
WIZARD_STEP_2 = "连接 AI"
WIZARD_STEP_3 = "选择文件夹"
WIZARD_STEP_4 = "完成"
WIZARD_STEPS: tuple[str, ...] = (WIZARD_STEP_1, WIZARD_STEP_2, WIZARD_STEP_3, WIZARD_STEP_4)

WIZARD_WELCOME_TITLE = "欢迎使用 DocFinder：在电脑里秒找文档"
WIZARD_WELCOME_SUBTITLE = "先选一种用法，以后随时可以在「设置」里改。"
WIZARD_CARD_LOCAL_TITLE = "只用本地搜"
WIZARD_CARD_LOCAL_DESC = "完全不联网，秒搜文件名和标签\n可以手动给文件打标签"
WIZARD_CARD_AI_TITLE = "启用豆包 AI 自动整理"
WIZARD_CARD_AI_DESC = "自动写摘要、打标签\n需要联网和豆包账号，免费"
WIZARD_AI_WHAT_SENT = "AI 会发送什么？"
WIZARD_WHY_ENGINE_TOGGLE = "▸ 为什么装了豆包还要「豆包 AI 引擎」？"
WIZARD_WHY_ENGINE_OPEN = "▾ 为什么装了豆包还要「豆包 AI 引擎」？"
WIZARD_PRIVACY_ACK = "我已了解会把相关内容发送到豆包云端处理"
WIZARD_PRIVACY_REQUIRED = "请先勾选上方同意项，才能进入下一步。"

AI_CONNECT_CHECKING_TITLE = "正在检查豆包 AI 引擎…"
AI_CONNECT_CHECKING_DESC = "正在检查引擎是否已安装并登录，请稍候。"
AI_CONNECT_NOT_INSTALLED_TITLE = "需要先准备豆包 AI 引擎"
AI_CONNECT_NOT_INSTALLED_DESC = "一次性准备，之后不用再管。不会影响你电脑上的豆包客户端。"
AI_CONNECT_INSTALL_BTN = "一键准备 AI 引擎"
AI_CONNECT_INSTALLING_TITLE = "正在准备 AI 引擎…"
AI_CONNECT_INSTALLING_STEP_FMT = "当前：{step}"
AI_CONNECT_SCAN_TITLE = "用手机豆包 App 扫一扫"
AI_CONNECT_SCAN_DESC = "打开豆包 App → 扫一扫 → 确认登录。二维码过期后点刷新。"
AI_CONNECT_PHONE_SCAN_NOTE = "提示：请使用手机豆包 App 扫码登录。"
AI_CONNECT_REFRESH_QR = "刷新二维码"
AI_CONNECT_FALLBACK_DESC = "已打开登录窗口，请在弹出的窗口里用豆包 App 扫码。"
AI_CONNECT_FALLBACK_BTN = "没看到窗口？重新打开"
AI_CONNECT_CONNECTED_TITLE = "已连接豆包账号"
AI_CONNECT_CONNECTED_DESC = "可以开始用 AI 整理文件了。"
AI_CONNECT_RECONNECT_BTN = "重新连接"
AI_CONNECT_FAILED_TITLE = "没能连接成功"
AI_CONNECT_RETRY_BTN = "重试"
AI_CONNECT_VIEW_LOG = "查看详细记录"
AI_CONNECT_DETAIL_TITLE = "连接详细记录"

WIZARD_SKIP_AI = "先跳过，只用本地搜"
WIZARD_NEXT_ARROW = "下一步 ›"
WIZARD_BACK_ARROW = "‹ 上一步"
WIZARD_START_IMPORT_ARROW = "开始收录 ›"
WIZARD_STEP3_TITLE = "要在哪些文件夹里找文档？"
WIZARD_AUTO_FAST_AI = "收录完成后，让 AI 快速整理这些文件（只发送文件名）"
WIZARD_IMPORTING_TITLE_FMT = "已找到 {total:,} 个，正在收录…"
WIZARD_IMPORT_STOPPED_TITLE = "已停止，完成了一部分"
WIZARD_IMPORT_DONE_TITLE_FMT = "已收录 {count:,} 个文件"
WIZARD_IMPORT_DETAIL_FMT = "跳过空白文件 {empty:,} 个 · 读不出文字 {unreadable:,} 个"
WIZARD_HANDLE_LATER = "稍后处理"
WIZARD_OPEN_MAIN = "打开 DocFinder"
WIZARD_CLOSE_CONFIRM_TITLE = "以后再说？"
WIZARD_CLOSE_CONFIRM_MSG = "下次可以在 ⋯ › 重新运行新手引导 里继续。"

# 资料库管理左右两栏（手册 4.3）
LIB_FOLDERS_TITLE = "文件夹"
LIB_ADD_FOLDER_BTN = "+ 添加文件夹"
LIB_REMOVE_FOLDER_BTN = "移除"
LIB_WATCH_STAR_ON = "★"
LIB_WATCH_STAR_OFF = "☆"
LIB_WATCH_STAR_HINT = "★ 常用文件夹：以后检查变化时也会看这里"
LIB_WATCH_ON_TOAST = "已设为常用文件夹"
LIB_WATCH_OFF_TOAST = "已取消常用文件夹标记"
LIB_FILE_TYPES_TITLE = "文件类型"
LIB_ADD_EXT_BTN = "+ 其他格式"
LIB_ADD_EXT_TITLE = "添加其他文件格式"
LIB_ADD_EXT_PROMPT = "请输入扩展名（例如 .txt 或 md）："
LIB_ADD_EXT_INVALID = "请输入有效的扩展名（例如 .txt）。"
LIB_SCAN_FOLDERS_BTN = "扫描这些文件夹"
LIB_MODE_LABEL = "收录方式"
LIB_MODE_ALL = "全部收录"
LIB_MODE_AI = "AI 帮我挑"
LIB_MODE_MANUAL = "我自己挑"
LIB_MODE_AI_DISABLED_HINT = "AI 帮我挑（需启用 AI）"
LIB_MODE_AI_CONFIRM_TITLE = "使用「AI 帮我挑」？"
LIB_MODE_AI_CONFIRM_MSG = (
    "会将扫描到的文件名和路径发送给豆包 AI（仅限路径与文件名，不发送正文），"
    "帮你区分工作文档与可忽略文件。是否继续？"
)
LIB_COL_FOLDER = "所在文件夹"
LIB_COL_AI_ADVICE = "AI 建议"
LIB_AI_TAG_RECOMMENDED = "推荐"
LIB_AI_TAG_REVIEW = "待确认"
LIB_AI_TAG_IGNORED = "忽略"
LIB_CHECK_MENU_PAGE = "勾选本页 300"
LIB_CHECK_MENU_ALL_FMT = "勾选全部 {total:,} 个"
LIB_CHECK_MENU_AI = "只勾选 AI 推荐"
LIB_CHECK_MENU_CLEAR = "取消全部"
LIB_CHECKED_SUMMARY_FMT = "已勾选 {checked:,} / {total:,}（翻页时保留勾选）"
LIB_PAGE_INFO_FMT = "第 {page} / {pages} 页（每页 300）"
LIB_PREV_PAGE = "‹ 上一页"
LIB_NEXT_PAGE = "下一页 ›"
LIB_IMPORT_BTN_ZERO = "先勾选要收录的文件"
LIB_IMPORT_BTN_FMT = "收录 {count:,} 个文件"
LIB_IMPORT_ALL_BTN_FMT = "收录全部 {count:,} 个"
LIB_ALL_STATS_TITLE_FMT = "已找到 {total:,} 个新文档"
LIB_ALL_STATS_SKIPPED_FMT = "已在资料库里 {skipped:,} 个（自动跳过，不会重复收录）"
LIB_RESULT_BANNER_FMT = "新收录 {added:,} 个"
LIB_RESULT_DETAIL_FMT = "已经在资料库里 {skipped:,} 个（未重复收录）· 空白文件 {empty:,} · 读不出文字 {unreadable:,}"
LIB_RESULT_VIEW_TASKS = "在任务中心查看"
LIB_RESULT_AI_ORGANIZE = "让 AI 整理这些新文件"
LIB_RESULT_DONE = "完成"
LIB_SYNC_FOOTER_FMT = "上次检查：{time_text} · 发现 {new_count} 个新文件"
LIB_SYNC_FOOTER_IDLE = "检查常用文件夹变化：只提醒，不自动收录"
LIB_SYNC_FOOTER_VIEW = "查看"
LIB_SYNC_PROMPT_FMT = "发现 {new_count} 个新文件（已更新位置 {updated} 个、移除失效 {removed} 个），不会自动收录。"
LIB_SYNC_SELECT_IMPORT = "查看并选择收录"
LIB_SYNC_IGNORE = "暂不处理"
LIB_CLOSE_CONFIRM_TITLE = "确定关闭？"
LIB_CLOSE_CONFIRM_FMT = "有 {count:,} 个勾选的文件还没收录，确定关闭？"
LIB_EMPTY_CANDIDATES = "点击左侧「扫描这些文件夹」查找新文档"
LIB_EMPTY_NO_NEW = "所选文件夹里没有尚未收录的新文档"

# 设置页三分组导航（手册 4.4）
SETTINGS_NAV_GENERAL = "常规与系统"
SETTINGS_NAV_AI = "AI 引擎"
SETTINGS_NAV_MAINT = "资料库与维护"
SETTINGS_CARD_SAVE = "修改后点「保存」生效"
SETTINGS_CARD_IMMEDIATE = "立即生效"
SETTINGS_CARD_DANGER = "危险操作"
SETTINGS_BADGE_IMMEDIATE = "立即生效"
SETTINGS_UNSAVED_BAR = "有未保存的修改"
SETTINGS_DISCARD = "放弃"
SETTINGS_SAVE_BTN = "保存"
SETTINGS_UNSAVED_TITLE = "有未保存的修改"
SETTINGS_UNSAVED_MSG = "是否先保存刚才的修改？"
SETTINGS_UNSAVED_SAVE = "保存"
SETTINGS_UNSAVED_DONT_SAVE = "不保存"
SETTINGS_SAVED_TOAST = "设置已保存"
SETTINGS_SEARCH_DEFAULT_NAME_TAGS = "默认只搜名称和标签"
SETTINGS_SKIP_CONFIRM_50 = "50 个以内的快速整理 / 细致整理不再弹出确认"
SETTINGS_CONTEXT_MENU_DESC = "右键菜单里的「用 DocFinder 打标签」"
SETTINGS_TRAY_HINT_NOTE = "点关闭按钮缩到右下角小图标后，右键小图标或按 Ctrl+Q 可完全退出。"
SETTINGS_AI_SWITCH_LABEL = "允许使用 AI（总开关）"
SETTINGS_AI_ENABLE_TITLE = "开启豆包 AI？"
SETTINGS_AI_DISABLE_TITLE = "关闭豆包 AI？"
SETTINGS_AI_DISABLE_MSG = "关闭后不会再发送新请求，已经发出的内容无法撤回。正在运行的 AI 任务会收到停止请求。"
SETTINGS_AI_QUOTA_LABEL_FMT = "今天已用 AI 次数：{count}（本机统计，不是官方剩余额度）"
SETTINGS_AI_CLAIM_DESC = "请打开豆包电脑版，在里面手动领取今日免费 AI 次数。"
SETTINGS_AI_RATE_NOTE = "风控提醒：单次细致整理建议不超过 500 个，两次任务之间留出间隔。"
SETTINGS_RERUN_WIZARD = "重新运行新手引导"
SETTINGS_RERUN_WIZARD_DESC = "不会清空已有资料库和标签，可重新配置 AI 引擎或常用文件夹。"
SETTINGS_ADVANCED_TOGGLE = "▸ 高级选项"
SETTINGS_ADVANCED_OPEN = "▾ 高级选项"
SETTINGS_ENGINE_PATH_HINT = "仅在需要指定自定义引擎可执行文件时修改，保存后下次 AI 任务生效。"
SETTINGS_RESET_TOOL_TITLE = "资料库重置工具（维护用）"
SETTINGS_RESET_TOOL_DESC = "这是独立工具 Reset-Database.bat，会清空收录记录，平时不要用。"
SETTINGS_OPEN_TOOL_FOLDER = "打开工具所在文件夹"
SETTINGS_REREAD_ALL_DESC = "对资料库中全部文件重新细致整理，更新 AI 摘要和标签，保留我的标签。"
SETTINGS_REREAD_ALL_ESTIMATE_FMT = "预计消耗 AI 次数：约 {count:,} 次（估算，按批合并后会更少）"
SETTINGS_REREAD_ALL_CONFIRM_BTN = "开始全部重新整理"
SETTINGS_VERSION_FMT = "DocFinder {version}"
SETTINGS_OPEN_FOLDER_ERROR = "无法打开文件夹：{exc}"


# Labels and symbols when the Windows icon font is unavailable.
GLYPH_FALLBACK: dict[str, str] = {
    "search": "搜",
    "close": "×",
    "settings": "设置",
    "folder": "目录",
    "folderOpen": "打开",
    "document": "文件",
    "lock": "锁",
    "star": "★",
    "more": "⋯",
    "sync": "同步",
    "task": "任务",
    "tag": "标签",
    "delete": "删",
    "chevronDown": "▾",
    "chevronRight": "›",
    "chevronLeft": "‹",
    "check": "✓",
    "refresh": "↻",
    "filter": "筛",
    "info": "i",
    "warning": "!",
    "error": "×",
    "edit": "✎",
    "copy": "复制",
    "help": "?",
    "openInNew": "↗",
}

# ---------------------------------------------------------------------------
# Phase 5：打标窗重构（暂存 → 保存模型，手册 4.5）
# ---------------------------------------------------------------------------

TAG_SINGLE_TITLE = f"{APP_TITLE_V3} · 编辑标签和摘要"
TAG_BATCH_TITLE_FMT = f"{APP_TITLE_V3} · 给 {{count}} 个文件打标签"
TAG_BATCH_FILES_TOGGLE_FMT = "▸ {count} 个文件（点击展开清单）"
TAG_BATCH_FILES_OPEN_FMT = "▾ {count} 个文件（点击收起清单）"
TAG_SECTION_MINE = "我的标签"
TAG_SECTION_MINE_BATCH = "我的标签（数字 = 有这个标签的文件数 / 总数）"
TAG_SECTION_AI = "AI 标签（只读）"
TAG_SECTION_AI_BATCH = "AI 标签（只读，合计）"
TAG_SECTION_SUMMARY = "摘要"
TAG_INPUT_PLACEHOLDER_SINGLE = "输入标签，回车添加…"
TAG_INPUT_PLACEHOLDER_BATCH_FMT = "输入标签，回车添加到全部 {count} 个…"
TAG_ADD_BTN = "添加"
TAG_COMMON_PREFIX = "常用："
TAG_COMMON_HINT = "点常用标签会填进输入框，回车或点「添加」才会加上。"
TAG_FILL_ALL_BTN = "补齐"
TAG_FILL_ALL_UNDO_BTN = "撤销补齐"
TAG_BATCH_NO_SUMMARY = "批量模式下不能改摘要，请单独打开文件修改。"
TAG_SUMMARY_READING_LOCKED = "AI 正在整理，完成后可编辑。"
TAG_INCLUDE_COPIES_FMT = "同时给 {count} 个同内容副本加上相同的我的标签"
TAG_SAVE_BTN = "保存"
TAG_NO_PENDING_HINT_SINGLE = "修改标签或摘要后点「保存」生效 · Esc 关闭"
TAG_NO_PENDING_HINT_BATCH = "添加、补齐或移除标签后点「保存」生效 · Esc 关闭"
TAG_SINGLE_MODIFIED_PREFIX = "已修改："
TAG_BATCH_WILL_PREFIX = "将要："
TAG_MOD_ADD_FMT = "标签 +{count}"
TAG_MOD_REMOVE_FMT = "移除 {count}"
TAG_MOD_SUMMARY = "摘要已改动"
TAG_BATCH_WILL_ADD_FMT = "给 {count} 个文件加「{tags}」"
TAG_BATCH_WILL_FILL_FMT = "补齐「{tags}」"
TAG_BATCH_WILL_REMOVE_FMT = "从对应文件移除「{tags}」"
TAG_BATCH_WILL_COPIES_FMT = "（含 {count} 个同内容副本）"
TAG_DISCARD_TITLE = "放弃未保存的修改？"
TAG_DISCARD_MSG = "你还有尚未保存的标签或摘要修改，确定要放弃并关闭窗口吗？"
TAG_DISCARD_CONFIRM = "放弃并关闭"
TAG_KEEP_EDITING = "继续编辑"
TAG_AI_LOCK_SUFFIX = " 锁"
TAG_NONE_AI = "暂无 AI 标签"


"""Pure state and copy for the Doubao engine connection flow."""

from dataclasses import dataclass, replace

from ui import copy_text as copy

STATE_CHECKING = "checking"
STATE_NOT_INSTALLED = "not_installed"
STATE_INSTALLING = "installing"
STATE_AWAITING_SCAN = "awaiting_scan"
STATE_CONNECTED = "connected"
STATE_FAILED = "failed"


@dataclass(frozen=True)
class AIConnectSnapshot:
    state: str
    title: str
    description: str
    primary_action: str = ""
    secondary_action: str = "先跳过"
    can_proceed: bool = False
    can_skip: bool = True
    progress_ratio: float | None = None
    step_text: str = ""
    qr_png_bytes: bytes | None = None
    external_window_fallback: bool = False
    failure_category: str = ""
    failure_detail: str = ""


def classify_connect_error(error_text: str) -> tuple[str, str]:
    message = error_text.casefold()
    if any(word in message for word in ("取消", "cancelled", "canceled")):
        return "cancelled", "已取消连接，可以随时重试或先跳过"
    if any(word in message for word in ("拒绝访问", "access denied", "access is denied",
                                       "permission", "杀毒", "拦截", "winerror 5")):
        return "security_block", "可能被安全软件拦截了，请允许后重试"
    qr_context = any(word in message for word in ("二维码", "扫码", "qr"))
    timeout = any(word in message for word in ("timeout", "timed out", "超时"))
    if any(word in message for word in ("过期", "expired")) or (qr_context and timeout):
        return "qr_expired", "二维码过期了，点重试获取新的"
    if any(word in message for word in ("连接失败", "dns", "refused", "unreachable", "网络",
                                       "timeout", "timed out")):
        return "network", "请检查网络后重试"
    if timeout:
        return "qr_expired", "二维码过期了，点重试获取新的"
    return "unknown", "出了点问题，可以先跳过，以后在设置里再连接"


class AIConnectViewModel:
    def __init__(self):
        self.skipped = False
        self.begin_check()

    @property
    def ai_enabled(self) -> bool:
        return self.snapshot.state == STATE_CONNECTED and not self.skipped

    def begin_check(self) -> AIConnectSnapshot:
        self.skipped = False
        self.snapshot = AIConnectSnapshot(
            STATE_CHECKING, "正在检查豆包 AI 引擎", "正在检查引擎是否已安装并登录…",
        )
        return self.snapshot

    def apply_check_result(self, cli_path, is_logged_in, detail="") -> AIConnectSnapshot:
        if self.skipped:
            return self.snapshot
        if cli_path and is_logged_in:
            return self.mark_connected()
        if detail and (not cli_path or is_logged_in is None):
            return self.mark_failed(detail)
        if cli_path:
            return self.begin_scan()
        self.snapshot = AIConnectSnapshot(
            STATE_NOT_INSTALLED, copy.WIZARD_ENGINE_MISSING,
            "安装豆包 AI 引擎后即可扫码连接。", "一键准备 AI 引擎",
        )
        return self.snapshot

    def begin_install(self, step_text="") -> AIConnectSnapshot:
        self.skipped = False
        self.snapshot = AIConnectSnapshot(
            STATE_INSTALLING, "正在准备豆包 AI 引擎", "安装完成后可以扫码连接。",
            step_text=step_text,
        )
        return self.snapshot

    def update_install_progress(self, step_text, ratio=None) -> AIConnectSnapshot:
        if self.skipped:
            return self.snapshot
        if self.snapshot.state != STATE_INSTALLING:
            self.begin_install()
        self.snapshot = replace(self.snapshot, step_text=step_text, progress_ratio=ratio)
        return self.snapshot

    def begin_scan(self, qr_png_bytes=None, external_window_fallback=False) -> AIConnectSnapshot:
        self.skipped = False
        if external_window_fallback:
            description = "请在弹出的窗口中使用豆包 App 扫码。"
        elif qr_png_bytes:
            description = copy.LOGIN_QR_READY
        else:
            description = copy.LOGIN_NOT_CONNECTED_HINT
        self.snapshot = AIConnectSnapshot(
            STATE_AWAITING_SCAN, copy.LOGIN_QR_WINDOW_TITLE, description,
            "重新获取二维码" if qr_png_bytes or external_window_fallback else copy.LOGIN_QR_WINDOW_TITLE,
            qr_png_bytes=qr_png_bytes, external_window_fallback=external_window_fallback,
        )
        return self.snapshot

    def update_qr(self, qr_png_bytes) -> AIConnectSnapshot:
        if self.skipped:
            return self.snapshot
        return self.begin_scan(qr_png_bytes)

    def mark_connected(self) -> AIConnectSnapshot:
        if self.skipped:
            return self.snapshot
        self.snapshot = AIConnectSnapshot(
            STATE_CONNECTED, copy.STATUSBAR_AI_CONNECTED, copy.LOGIN_CONNECTED_HINT,
            copy.WIZARD_NEXT, can_proceed=True,
        )
        return self.snapshot

    def mark_failed(self, error_text) -> AIConnectSnapshot:
        if self.skipped:
            return self.snapshot
        category, description = classify_connect_error(error_text)
        self.snapshot = AIConnectSnapshot(
            STATE_FAILED, "连接豆包 AI 引擎失败", description, "重试",
            failure_category=category, failure_detail=error_text,
        )
        return self.snapshot

    def skip(self) -> AIConnectSnapshot:
        self.skipped = True
        self.snapshot = replace(self.snapshot, description=copy.AI_DISABLED_SETTINGS_HINT,
                                primary_action=copy.WIZARD_NEXT, can_proceed=True,
                                qr_png_bytes=None, external_window_fallback=False)
        return self.snapshot


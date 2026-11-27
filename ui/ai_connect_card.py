"""Reusable Doubao engine connection card."""

from __future__ import annotations

import base64
import math
import os
import queue
import tempfile
import threading
import time
import tkinter as tk

from core.config import get_app_dir, load_config, save_config
from ui import copy_text as copy
from ui.kit.dialogs import DfDialog
from ui.kit.feedback import DfProgress
from ui.kit.style import DfScrolledText
from ui.kit.widgets import DfButton
from ui.theme import COLORS as C, S, STATUS_PILLS, font_tuple
from ui.viewmodels.ai_connect_vm import (
    AIConnectViewModel,
    STATE_AWAITING_SCAN,
    STATE_CHECKING,
    STATE_CONNECTED,
    STATE_FAILED,
    STATE_INSTALLING,
    STATE_NOT_INSTALLED,
)


class DfAIConnectCard(tk.Frame):
    def __init__(
        self,
        master,
        config_path: str,
        *,
        app_dir: str | None = None,
        show_skip: bool = True,
        auto_check: bool = True,
        on_state_changed=None,
        on_connected=None,
        on_skipped=None,
    ):
        super().__init__(master, bg=C["bg.surface"], highlightthickness=S(1),
                         highlightbackground=C["border.default"])
        self.vm = AIConnectViewModel()
        self.cli_path: str | None = None
        self.busy = False
        self.login_stop = None
        self.config_path = config_path
        self.app_dir = app_dir or get_app_dir()
        self.show_skip = show_skip
        self.on_state_changed = on_state_changed
        self.on_connected = on_connected
        self.on_skipped = on_skipped
        self._events = queue.SimpleQueue()
        self._after_id = None
        self._worker = None
        self._stop = None
        self._pending = None
        self._qr_deadline = None
        self._qr_image = None
        self._progress = None
        self._retry = self.start_check
        self._content = tk.Frame(self, bg=C["bg.surface"])
        self._content.pack(fill="both", expand=True, padx=S(16), pady=S(12))
        self.bind("<Destroy>", self._on_destroy)
        if auto_check:
            self._after_id = self.after(0, self.start_check)
        else:
            self._render(notify=False)

    def start_check(self):
        from ui import onboarding

        self.cli_path = None
        self._retry = self.start_check

        def check(stop, emit):
            configured = load_config(self.config_path).get("doubao_exe")
            path = os.path.abspath(os.path.expandvars(configured)) if configured else None
            bundled = os.path.join(self.app_dir, "bundled", "doubao_cli", "doubao.exe")
            if not path or not os.path.isfile(path) or "\\doubao\\application\\doubao.exe" in path.casefold():
                path = bundled if os.path.isfile(bundled) else onboarding.discover_doubao_cli()
            return path, bool(path and not stop.is_set() and onboarding._auth_status(path)[0])

        self._start("check", check, self.vm.begin_check)

    def start_install(self):
        from ui import onboarding

        self._retry = self.start_install

        def install(stop, emit):
            def progress(note):
                if stop.is_set():
                    raise InterruptedError(copy.LOGIN_CANCELLED)
                emit("progress", note)

            configured = load_config(self.config_path).get("doubao_exe")
            path = onboarding._find_or_install_cli(configured, progress)
            return path, bool(not stop.is_set() and onboarding._auth_status(path)[0])

        self._start("install", install, lambda: self.vm.begin_install(copy.WIZARD_CONFIGURING))

    def start_login(self):
        from ui import onboarding

        path = self.cli_path
        if not path:
            self.start_check()
            return
        self._retry = self.start_login

        def login(stop, emit):
            with tempfile.TemporaryDirectory(prefix="docfinder-login-") as qr_dir:
                code, detail = onboarding._run_png_login(
                    path, qr_dir, lambda png: emit("qr", png), cancelled=stop,
                )
            if stop.is_set():
                return path, False
            if code:
                raise RuntimeError(detail or copy.ENGINE_EXIT_CODE.format(code=code))
            confirmed, note = onboarding._auth_status(path)
            if not confirmed:
                raise RuntimeError("\n".join(filter(None, (note, detail))))
            return path, True

        self._start("login", login, self.vm.begin_scan)

    def skip(self):
        self._cancel()
        self.busy = False
        self.vm.skip()
        self._render()
        if self.on_skipped:
            self.on_skipped()

    def cancel_active(self):
        self._cancel()
        if self.busy:
            self.busy = False
            self.vm.mark_failed(copy.LOGIN_CANCELLED)
            self._render()

    def _cancel(self):
        if self._stop is not None:
            self._stop.set()
        self.login_stop = None
        self._pending = None
        self._qr_deadline = None
        self._qr_image = None
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None

    def _on_destroy(self, event):
        if event.widget is self:
            if self._progress is not None:
                try:
                    self._progress.stop()
                except tk.TclError:
                    pass
                self._progress = None
            self._cancel()
            self.busy = False

    def _start(self, kind, work, begin):
        self._cancel()
        self.busy = True
        self._pending = kind, work
        begin()
        self._launch_pending()
        self._after_id = self.after(80, self._poll)
        self._render()

    def _launch_pending(self):
        if not self._pending or (self._worker is not None and self._worker.is_alive()):
            return
        kind, work = self._pending
        self._pending = None
        stop = self._stop = threading.Event()
        if kind == "login":
            self.login_stop = stop
            self._qr_deadline = time.monotonic() + 5

        def emit(event, value):
            self._events.put((stop, event, value))

        def worker():
            try:
                emit("done", work(stop, emit))
            except Exception as exc:
                emit("error", str(exc) or type(exc).__name__)

        self._worker = threading.Thread(target=worker, daemon=True)
        self._worker.start()

    def _poll(self):
        self._after_id = None
        self._launch_pending()
        for _ in range(80):
            try:
                stop, event, value = self._events.get_nowait()
            except queue.Empty:
                break
            if stop is not self._stop or stop.is_set():
                continue
            if event == "progress":
                self.vm.update_install_progress(value)
                self._render()
            elif event == "qr":
                self._show_qr(value)
            else:
                self.busy = False
                login_stop = self.login_stop
                self.login_stop = None
                self._qr_deadline = None
                self._qr_image = None
                if event == "error":
                    self.vm.mark_failed(value)
                    self._render()
                else:
                    self._apply_result(*value, persist=stop is login_stop)
                return
            if stop.is_set():
                return
        if self._qr_deadline is not None and time.monotonic() >= self._qr_deadline:
            self._qr_deadline = None
            self.vm.begin_scan(external_window_fallback=True)
            self._render()
        if self.busy and self._after_id is None:
            self._after_id = self.after(80, self._poll)

    def _apply_result(self, path, confirmed, *, persist):
        self.cli_path = path
        if confirmed:
            try:
                cfg = load_config(self.config_path)
                if persist or cfg.get("doubao_exe") != path:
                    cfg["doubao_exe"] = path
                    save_config(self.config_path, cfg)
            except OSError as exc:
                self.vm.mark_failed(f"{copy.WIZARD_CONFIG_NOT_SAVED}\n{exc}")
                self._render()
                return
        self.vm.apply_check_result(path, confirmed)
        self._render()
        if confirmed and self.on_connected:
            self.on_connected(path)

    def _show_qr(self, png):
        self._qr_deadline = None
        try:
            image = tk.PhotoImage(master=self, data=base64.b64encode(png).decode("ascii"))
            factor = max(1, math.ceil(max(image.width(), image.height()) / S(200)))
            self._qr_image = image.subsample(factor, factor) if factor > 1 else image
        except tk.TclError:
            self.vm.begin_scan(external_window_fallback=True)
        else:
            self.vm.update_qr(png)
        self._render()
        try:
            top = self.winfo_toplevel()
            top.deiconify()
            top.lift()
        except tk.TclError:
            pass

    def _render(self, *, notify=True):
        if self._progress is not None:
            self._progress.stop()
            self._progress = None
        for widget in self._content.winfo_children():
            widget.destroy()
        snapshot = self.vm.snapshot
        title, description, action, command = {
            STATE_CHECKING: (copy.AI_CONNECT_CHECKING_TITLE, copy.AI_CONNECT_CHECKING_DESC, "", None),
            STATE_NOT_INSTALLED: (copy.AI_CONNECT_NOT_INSTALLED_TITLE, copy.AI_CONNECT_NOT_INSTALLED_DESC,
                                  copy.AI_CONNECT_INSTALL_BTN, self.start_install),
            STATE_INSTALLING: (copy.AI_CONNECT_INSTALLING_TITLE, snapshot.description,
                               copy.CANCEL, self.cancel_active),
            STATE_AWAITING_SCAN: (
                copy.AI_CONNECT_SCAN_TITLE,
                copy.AI_CONNECT_FALLBACK_DESC if snapshot.external_window_fallback else
                copy.WIZARD_GENERATING_QR if self.busy and not self._qr_image else copy.AI_CONNECT_SCAN_DESC,
                copy.AI_CONNECT_FALLBACK_BTN if snapshot.external_window_fallback else
                copy.AI_CONNECT_REFRESH_QR if self.busy else copy.LOGIN_QR_WINDOW_TITLE,
                self.start_login,
            ),
            STATE_CONNECTED: (copy.AI_CONNECT_CONNECTED_TITLE, copy.AI_CONNECT_CONNECTED_DESC,
                              copy.AI_CONNECT_RECONNECT_BTN, self.start_login),
            STATE_FAILED: (copy.AI_CONNECT_FAILED_TITLE, snapshot.description,
                           copy.AI_CONNECT_RETRY_BTN, self._retry),
        }[snapshot.state]
        color = C["text.primary"]
        if snapshot.state == STATE_CONNECTED:
            title, color = f"✓ {title}", STATUS_PILLS["success"]["fg"]
        elif snapshot.state == STATE_FAILED:
            title, color = f"! {title}", STATUS_PILLS["danger"]["fg"]
        self._label(title, "title", color)
        self._label(snapshot.description if self.vm.skipped else description)
        if not self.vm.skipped:
            if snapshot.state in (STATE_CHECKING, STATE_INSTALLING):
                if snapshot.step_text:
                    self._label(copy.AI_CONNECT_INSTALLING_STEP_FMT.format(step=snapshot.step_text))
                self._progress = DfProgress(self._content, maximum=1)
                self._progress.pack(fill="x", pady=S(6))
                if snapshot.progress_ratio is None:
                    if self.busy:
                        self._progress.start_indeterminate()
                else:
                    self._progress.set_value(snapshot.progress_ratio)
            if snapshot.state == STATE_AWAITING_SCAN:
                self._label(copy.AI_CONNECT_PHONE_SCAN_NOTE, "caption", C["text.tertiary"])
                if self._qr_image is not None:
                    tk.Label(self._content, image=self._qr_image, bg=C["bg.surface"], bd=0).pack(anchor="w")
            if command or self.show_skip:
                actions = tk.Frame(self._content, bg=C["bg.surface"])
                actions.pack(fill="x", pady=(S(6), 0))
                if command:
                    DfButton(actions, action, command, size="sm",
                             variant="secondary" if snapshot.state in (STATE_CONNECTED, STATE_INSTALLING)
                             else "primary").pack(side="left")
                if snapshot.failure_detail:
                    DfButton(actions, copy.AI_CONNECT_VIEW_LOG, self._show_log,
                             variant="link", size="sm").pack(side="left", padx=S(6))
                if self.show_skip:
                    DfButton(actions, copy.WIZARD_SKIP_AI, self.skip,
                             variant="link", size="sm").pack(side="right")
        if notify and self.on_state_changed:
            self.on_state_changed(snapshot)

    def _label(self, text, font="body", color=None):
        label = tk.Label(self._content, text=text, font=font_tuple(font), bg=C["bg.surface"],
                         fg=color or C["text.secondary"], justify="left", anchor="w",
                         wraplength=S(440))
        label.pack(fill="x", pady=(0, S(4)))

    def _show_log(self):
        detail = self.vm.snapshot.failure_detail
        dialog = DfDialog(self, copy.AI_CONNECT_DETAIL_TITLE, width=560, height=320,
                          modal=True, resizable=True, app_dir=self.app_dir)
        log = DfScrolledText(dialog.body, wrap="word", font=font_tuple("mono"))
        log.insert("1.0", detail)
        log.configure(state="disabled")
        log.pack(fill="both", expand=True)
        DfButton(dialog.footer, copy.CLOSE, dialog.close).pack(side="right")

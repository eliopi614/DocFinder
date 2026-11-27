"""Single-window onboarding and shared setup helpers for DocFinder."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
import shutil
import stat
import subprocess
import tempfile
import time
import tkinter as tk
from tkinter import messagebox, ttk

from ui import copy_text as copy
from ui.theme import COLORS as C, S, SIZES, font_tuple
from ui.kit.dpi import set_window_size
from ui.kit.widgets import DfButton, DfCard
from ui.kit.feedback import DfBanner, DfProgress
from ui.kit.scroll import DfScrollFrame
from ui.kit.stepper import DfStepper
from ui.app_icon import apply_window_icon
from ui.dialog_focus import owned_message
from ui.library_dialog import front_dialog

from core.config import (
    doubao_subprocess_env,
    get_app_dir,
    get_bundled_doubao_cli,
    load_config,
    save_config,
)


_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def _cli_command(exe, *args):
    # Only fixed operation arguments are accepted here. The selected path is
    # expanded after cmd has parsed control characters.
    if exe.lower().endswith((".cmd", ".bat")):
        env = dict(os.environ, DOCFINDER_SETUP_CLI=exe)
        fixed_args = subprocess.list2cmdline(args)
        return f'cmd.exe /d /v:on /s /c ""!DOCFINDER_SETUP_CLI!" {fixed_args}"', env
    return [exe, *args], None


_QR_KEYWORDS = ("doubao", "qr", "login", "auth", "scan", "code")
_QR_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv"}


_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_QR_LIMIT = 4 * 1024 * 1024
_PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"


def _plain_path(path, directory=False):
    info = os.lstat(path)
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if expected(info.st_mode) and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return info
    return None


def _find_recent_qr_png(search_dirs: list[str], since_ts: float, max_depth: int = 2, *,
                        complete=False) -> str | None:
    newest_path = None
    newest_mtime = since_ts
    pending = [(os.path.abspath(base), 0, index == 0, False)
               for index, base in enumerate(search_dirs) if base]
    while pending:
        directory, depth, primary, matching = pending.pop()
        try:
            if not _plain_path(directory, directory=True):
                continue
            with os.scandir(directory) as entries:
                for entry in entries:
                    try:
                        name = entry.name.lower()
                        if depth < max_depth and name not in _QR_SKIP_DIRS and _plain_path(entry.path, directory=True):
                            pending.append((entry.path, depth + 1, primary,
                                            matching or any(key in name for key in _QR_KEYWORDS)))
                            continue
                        if not name.endswith(".png") or not (
                            primary or matching or any(key in name for key in _QR_KEYWORDS)
                        ):
                            continue
                        info = _plain_path(entry.path)
                        if not info or not 200 < info.st_size <= _QR_LIMIT or info.st_mtime < newest_mtime:
                            continue
                        with open(entry.path, "rb") as png:
                            if png.read(len(_PNG_MAGIC)) != _PNG_MAGIC:
                                continue
                            if complete:
                                png.seek(-len(_PNG_END), os.SEEK_END)
                                if png.read(len(_PNG_END)) != _PNG_END:
                                    continue
                            read_info = os.fstat(png.fileno())
                            current = _plain_path(entry.path)
                            if not current or not os.path.samestat(read_info, current):
                                continue
                        newest_path, newest_mtime = entry.path, info.st_mtime
                    except OSError:
                        continue
        except OSError:
            continue
    return newest_path


class _LoginJob:
    """Close a Windows Job Object to terminate the CLI and its descendants."""

    def __enter__(self):
        self.handle = None
        if os.name != "nt":
            return self

        class BasicLimits(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                        ("flags", wintypes.DWORD), ("min_ws", ctypes.c_size_t),
                        ("max_ws", ctypes.c_size_t), ("active_limit", wintypes.DWORD),
                        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                        ("scheduling", wintypes.DWORD)]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("basic", BasicLimits), ("io", ctypes.c_uint64 * 6),
                        ("memory", ctypes.c_size_t * 4)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        kernel.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        kernel.QueryInformationJobObject.argtypes = (
            wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.kernel = kernel
        self.handle = kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error
        return self

    def start(self, proc):
        if self.handle is None:
            return
        if not self.kernel.AssignProcessToJobObject(self.handle, int(proc._handle)):
            raise ctypes.WinError(ctypes.get_last_error())
        # The child is still suspended, so it cannot spawn outside the job.
        resume = ctypes.WinDLL("ntdll").NtResumeProcess
        resume.argtypes = (wintypes.HANDLE,)
        resume.restype = ctypes.c_long
        status = resume(int(proc._handle))
        if status < 0:
            raise OSError(copy.LOGIN_RESUME_ERROR.format(count=status & 4294967295))

    def terminate_and_wait(self):
        if not self.handle:
            return

        class Accounting(ctypes.Structure):
            _fields_ = [("times", ctypes.c_int64 * 4), ("faults", wintypes.DWORD),
                        ("total", wintypes.DWORD), ("active", wintypes.DWORD),
                        ("terminated", wintypes.DWORD)]

        if not self.kernel.TerminateJobObject(self.handle, 1):
            return  # The kill-on-close limit remains in effect.
        accounting = Accounting()
        deadline = time.monotonic() + 3
        while self.kernel.QueryInformationJobObject(
            self.handle, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None
        ) and accounting.active and time.monotonic() < deadline:
            time.sleep(0.02)

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None

    def __exit__(self, *_):
        self.close()


def _run_png_login(exe, cwd, on_qr, *, cancelled=None, timeout=180):
    args, env = _cli_command(exe, "login", "--qr=png")
    env = doubao_subprocess_env(env)
    env.update(TEMP=cwd, TMP=cwd, TMPDIR=cwd)
    deadline = time.monotonic() + timeout
    opened = False

    def publish_qr():
        nonlocal opened
        if opened:
            return
        found = _find_recent_qr_png([cwd], 0, complete=True)
        if found:
            try:
                with open(found, "rb") as file:
                    png = file.read(_QR_LIMIT + 1)
            except OSError:
                return
            # A complete PNG ends in the empty IEND chunk and its fixed CRC.
            if len(png) <= _QR_LIMIT and png.startswith(_PNG_MAGIC) and png.endswith(_PNG_END):
                on_qr(png)
                opened = True

    if cancelled is not None and cancelled.is_set():
        return -1, copy.LOGIN_CANCELLED
    flags = (subprocess.CREATE_NEW_CONSOLE | 0x4) if os.name == "nt" else 0
    startupinfo = None
    if os.name == "nt":
        startupinfo = subprocess.STARTUPINFO()
        startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startupinfo.wShowWindow = 7  # SW_SHOWMINNOACTIVE: keep console minimized and unfocused
    reason = ""
    with _LoginJob() as job, tempfile.TemporaryFile(dir=cwd) as output:
        with subprocess.Popen(args, cwd=cwd, env=env, creationflags=flags,
                              startupinfo=startupinfo,
                              stdout=output, stderr=subprocess.STDOUT) as proc:
            try:
                job.start(proc)
                while proc.poll() is None:
                    if cancelled is not None and cancelled.is_set():
                        reason = copy.LOGIN_CANCELLED
                        break
                    if time.monotonic() >= deadline:
                        reason = copy.LOGIN_QR_TIMEOUT
                        break
                    publish_qr()
                    try:
                        proc.wait(timeout=min(0.2, max(0, deadline - time.monotonic())))
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                job.terminate_and_wait()
                job.close()
                if proc.poll() is None:
                    proc.kill()
                code = proc.wait()
            if not reason:
                publish_qr()
        output.seek(max(0, os.fstat(output.fileno()).st_size - 4096))
        detail = _ANSI.sub("", output.read().decode("utf-8", errors="replace")).strip()
    if not reason and code:
        reason = copy.ENGINE_EXIT_CODE.format(code=code)
    return code or (-1 if reason else 0), "\n".join(part for part in (reason, detail) if part)


def discover_doubao_cli() -> str | None:
    """Search bundled engine first, then common Windows locations and PATH (never desktop GUI)."""
    candidates: list[str] = []
    bundled = get_bundled_doubao_cli()
    if bundled:
        candidates.append(bundled)
    candidates.extend([
        os.path.join(get_app_dir(), "bundled", "doubao_cli", "doubao.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\doubao_cli\app\current\doubao.exe"),
        os.path.expandvars(r"%APPDATA%\npm\doubao.cmd"),
        os.path.expandvars(r"%APPDATA%\npm\doubao.exe"),
    ])
    for name in ("doubao.exe", "doubao.cmd", "doubao"):
        found = shutil.which(name)
        if found:
            candidates.append(found)

    cli_root = os.path.expandvars(r"%LOCALAPPDATA%\doubao_cli")
    if os.path.isdir(cli_root):
        for dirpath, _dirnames, filenames in os.walk(cli_root):
            for fn in filenames:
                if fn.lower() == "doubao.exe":
                    candidates.append(os.path.join(dirpath, fn))

    seen: set[str] = set()
    for path in candidates:
        norm = os.path.normpath(path)
        key = norm.lower()
        if key in seen:
            continue
        seen.add(key)
        if "\\doubao\\application\\doubao.exe" in key:
            continue
        if os.path.isfile(norm):
            return norm
    return None



def _auth_status(exe):
    args, env = _cli_command(exe, "auth", "status")
    env = doubao_subprocess_env(env)
    result = subprocess.run(args, stdin=subprocess.DEVNULL, env=env, capture_output=True, timeout=15, encoding="utf-8",
                            errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    text = _ANSI.sub("", result.stdout + "\n" + result.stderr).casefold()
    # Match provider response markers independently of the UI copy.
    if any(marker in text for marker in ("未登录", "尚未登录", "not logged in", "not authenticated", "unauthenticated")):
        return False, copy.LOGIN_NOT_CONNECTED_HINT
    if result.returncode == 0 and any(marker in text for marker in ("登录成功", "已登录", "authenticated", "logged in")):
        return True, copy.LOGIN_CONNECTED_HINT
    return False, copy.LOGIN_UNCONFIRMED_HINT.format(returncode=result.returncode)


def _tray_settings_controls(parent, owner):
    def open_settings():
        try:
            from ui.app_icon import open_windows_tray_settings

            if open_windows_tray_settings() is False:
                raise OSError(copy.TASKBAR_SETTINGS_REJECTED)
        except Exception as exc:
            owned_message(owner, messagebox.showwarning, copy.TASKBAR_SETTINGS_ERROR,
                          copy.TASKBAR_SETTINGS_FALLBACK.format(exc=exc))

    DfButton(parent, text=copy.SETTINGS_TASKBAR_PIN, command=open_settings).pack(anchor="w", pady=(S(8), S(2)))
    ttk.Label(parent, text=copy.TASKBAR_SETTINGS_HINT,
              wraplength=S(490)).pack(anchor="w")


def _shortcut_button(parent, owner):
    def create():
        try:
            from ui.app_icon import create_desktop_shortcut

            path = create_desktop_shortcut(owner.app_dir)
        except Exception as exc:
            owned_message(owner, messagebox.showerror, copy.DESKTOP_SHORTCUT_ERROR, str(exc))
        else:
            owned_message(owner, messagebox.showinfo, copy.DESKTOP_SHORTCUT_CREATED,
                          copy.DESKTOP_SHORTCUT_HINT.format(path=path))

    return DfButton(parent, text=copy.SETTINGS_DESKTOP_SHORTCUT, command=create)


def _tick_checkbutton(parent, text, variable):
    # Keep the widget class used by settings clients and bind the ttk behavior.
    button = ttk.Checkbutton(parent, class_="Checkbutton", style="Df.Page.TCheckbutton",
                             text=text, variable=variable)
    widget, _, toplevel, all_windows = button.bindtags()
    button.bindtags((widget, "TCheckbutton", toplevel, all_windows))
    return button


def _run_setup_command(exe, *args, timeout, extra_path=None):
    command, env = _cli_command(exe, *args)
    if extra_path:
        env = dict(os.environ if env is None else env)
        env["PATH"] = extra_path + os.pathsep + env.get("PATH", "")
    try:
        result = subprocess.run(command, env=env, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=timeout,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(copy.SETUP_OPERATION_TIMEOUT) from exc
    if result.returncode:
        detail = (result.stderr.strip() or result.stdout.strip())[-260:]
        raise RuntimeError(detail or copy.SETUP_INSTALLER_EXIT_CODE.format(returncode=result.returncode))


def _find_npm():
    candidate = shutil.which("npm.cmd") or shutil.which("npm")
    if candidate:
        return candidate
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA")):
        if base:
            for directory in (os.path.join(base, "nodejs"), os.path.join(base, "Programs", "nodejs")):
                path = os.path.join(directory, "npm.cmd")
                if os.path.isfile(path):
                    return path
    return None


def _refresh_node_path(npm):
    if npm:
        directory = os.path.dirname(npm)
        path = os.environ.get("PATH", "")
        if directory and _path_key(directory) not in {_path_key(entry) for entry in path.split(os.pathsep) if entry}:
            # Keep freshly installed Node visible to npm shims in this running application.
            os.environ["PATH"] = directory + os.pathsep + path


def _find_or_install_cli(configured, progress):
    if configured:
        path = os.path.abspath(os.path.expandvars(configured))
        if os.path.isfile(path) and "\\doubao\\application\\doubao.exe" not in path.casefold():
            if path.lower().endswith((".cmd", ".bat")):
                _refresh_node_path(_find_npm())
            return path
    found = discover_doubao_cli()
    if found:
        if found.lower().endswith((".cmd", ".bat")):
            _refresh_node_path(_find_npm())
        return found
    npm = _find_npm()
    if not npm:
        winget = shutil.which("winget.exe") or shutil.which("winget")
        if not winget:
            raise RuntimeError(copy.SETUP_NODE_REQUIRED)
        progress(copy.SETUP_NODE_INSTALLING)
        try:
            _run_setup_command(winget, "install", "-e", "--id", "OpenJS.NodeJS.LTS",
                               "--accept-source-agreements", "--accept-package-agreements", timeout=600)
        except (OSError, RuntimeError) as exc:
            raise RuntimeError(copy.SETUP_NODE_INSTALL_ERROR.format(exc=exc)) from exc
        npm = _find_npm()
        if not npm:
            raise RuntimeError(copy.SETUP_NPM_NOT_FOUND)
    _refresh_node_path(npm)
    progress(copy.SETUP_ENGINE_INSTALLING)
    try:
        _run_setup_command(npm, "install", "-g", "@bytedance/doubao-cli",
                           "--registry=https://registry.npmjs.org/", timeout=300,
                           extra_path=os.path.dirname(npm))
    except (OSError, RuntimeError) as exc:
        raise RuntimeError(copy.SETUP_ENGINE_INSTALL_ERROR.format(exc=exc)) from exc
    found = discover_doubao_cli()
    if not found:
        raise RuntimeError(copy.SETUP_ENGINE_NOT_FOUND)
    return found


def _configure_context_menu(app_dir, install):
    script = "install_context_menu.ps1" if install else "uninstall_context_menu.ps1"
    path = os.path.join(app_dir, "scripts", script)
    if not os.path.isfile(path):
        raise FileNotFoundError(copy.SETUP_CONTEXT_MENU_MISSING)
    _run_setup_command("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path, timeout=30)


def _configure_local_environment(app_dir, progress):
    from core.autostart import is_autostart_enabled, set_autostart
    from ui.app_icon import create_desktop_shortcut

    def startup():
        if not is_autostart_enabled(app_dir) and not set_autostart(True, app_dir):
            raise OSError(copy.STARTUP_SETTINGS_REJECTED)

    errors = []
    autostart = False
    for label, action in ((copy.STARTUP_FEATURE, startup), (copy.CONTEXT_MENU_FEATURE, lambda: _configure_context_menu(app_dir, True)),
                          (copy.DESKTOP_SHORTCUT_FEATURE, lambda: create_desktop_shortcut(app_dir))):
        progress(copy.SETUP_FEATURE_PROGRESS.format(label=label))
        try:
            action()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            errors.append(f"{label}：{exc}")
        else:
            if label == copy.STARTUP_FEATURE:
                autostart = True
    return autostart, errors


class OnboardingWizard(tk.Toplevel):
    def __init__(self, master, app_dir, db, config_path, *, open_library=None,
                 on_done=None, on_config_changed=None, quota=None, on_quota=None,
                 on_ai_organize=None):
        super().__init__(master, bg=C["bg.page"])
        self.transient(master)
        apply_window_icon(self, app_dir)
        self.title(copy.ONBOARDING_WINDOW_TITLE)
        set_window_size(self, SIZES["onboarding.width"], SIZES["onboarding.height"], center_on=master)
        self.resizable(False, False)
        self.app_dir = app_dir
        self.db = db
        self.config_path = config_path
        self.on_done = on_done
        self.on_config_changed = on_config_changed
        self.quota = quota
        self.on_quota = on_quota
        self.on_ai_organize = on_ai_organize
        self.step = 0
        self.panel = None
        self.ai_card = None
        self._ai_connected = False
        self._import_summary = None
        self._import_job = None
        self._finished = False
        self._destroying = False
        self._use_ai = tk.BooleanVar(self, False)
        self._privacy_ack = tk.BooleanVar(self, False)

        header = tk.Frame(self, bg=C["bg.page"])
        header.pack(fill="x", padx=S(18), pady=(S(8), 0))
        self.stepper = DfStepper(header, copy.WIZARD_STEPS, current=0)
        self.stepper.pack(fill="x")
        footer = tk.Frame(self, bg=C["bg.page"])
        footer.pack(side="bottom", fill="x", padx=S(18), pady=S(12))
        self.back = DfButton(footer, copy.WIZARD_BACK_ARROW, self._back)
        self.next = DfButton(footer, copy.WIZARD_NEXT_ARROW, self._next, variant="primary")
        self.skip_ai = DfButton(footer, copy.WIZARD_SKIP_AI, self._skip_ai, variant="link")
        body = tk.Frame(self, bg=C["bg.page"])
        body.pack(fill="both", expand=True, padx=S(18))
        self.pages = [tk.Frame(body, bg=C["bg.page"]) for _ in copy.WIZARD_STEPS]
        self._build_welcome(self.pages[0])
        self._show_step(0)
        self.protocol("WM_DELETE_WINDOW", self._close)
        front_dialog(self)

    @staticmethod
    def _label(parent, text, role="body", *, wrap=680):
        return tk.Label(parent, text=text, bg=parent.cget("bg"), fg=C["text.primary"],
                        font=font_tuple(role), anchor="w", justify="left", wraplength=S(wrap))

    def _build_welcome(self, page):
        scroll = DfScrollFrame(page)
        scroll.pack(fill="both", expand=True)
        content = scroll.content
        self._label(content, copy.WIZARD_WELCOME_TITLE, "display").pack(fill="x")
        self._label(content, copy.WIZARD_WELCOME_SUBTITLE).pack(fill="x", pady=(S(3), S(8)))

        cards = tk.Frame(content, bg=content.cget("bg"))
        cards.pack(fill="x")
        self._choice_cards = []
        for column, (use_ai, title, desc) in enumerate((
            (False, copy.WIZARD_CARD_LOCAL_TITLE, copy.WIZARD_CARD_LOCAL_DESC),
            (True, copy.WIZARD_CARD_AI_TITLE, copy.WIZARD_CARD_AI_DESC),
        )):
            cards.columnconfigure(column, weight=1, uniform="choice")
            card = DfCard(cards)
            card.grid(row=0, column=column, sticky="nsew", padx=(0, S(8)) if not use_ai else 0)
            self._choice_cards.append(card)
            radio = tk.Radiobutton(
                card, text=title, variable=self._use_ai, value=use_ai, command=self._update_welcome,
                bg=C["bg.surface"], activebackground=C["bg.hover"], fg=C["text.primary"],
                selectcolor=C["bg.surface"], font=font_tuple("bodyStrong"),
            )
            radio.pack(anchor="w", padx=S(8), pady=(S(4), 0))
            description = self._label(card, desc, wrap=300)
            description.pack(fill="x", padx=S(12), pady=(0, S(4)))
            for target in (card, description):
                target.bind("<Button-1>", lambda _event, button=radio: button.invoke())
            if use_ai:
                DfButton(card, copy.WIZARD_AI_WHAT_SENT, self._show_privacy,
                         variant="link", size="sm").pack(anchor="w", padx=S(8))

        self._privacy = DfCard(content)
        for mode, sent, when in copy.PRIVACY_TABLE:
            row = tk.Frame(self._privacy, bg=C["bg.surface"])
            row.pack(fill="x", padx=S(8), pady=S(2))
            mode_label = self._label(row, mode, "bodyStrong")
            mode_label.configure(width=10)
            mode_label.pack(side="left")
            self._label(row, f"{sent}（{when}）", "caption", wrap=560).pack(side="left", fill="x", expand=True)
        ack = _tick_checkbutton(self._privacy, copy.WIZARD_PRIVACY_ACK, self._privacy_ack)
        ack.configure(command=self._update_nav)
        ack.pack(anchor="w", padx=S(8), pady=S(4))

        self._why_button = DfButton(content, copy.WIZARD_WHY_ENGINE_TOGGLE,
                                    self._toggle_explanation, variant="link", size="sm")
        self._why_button.pack(anchor="w", pady=(S(4), 0))
        self._explanation = tk.Frame(content, bg=content.cget("bg"))
        for line in (copy.ENGINE_EXPLAIN_LEAD, *copy.ENGINE_EXPLAIN_BULLETS):
            self._label(self._explanation, line, "caption").pack(fill="x", pady=S(2))
        self._update_welcome()

    def _update_welcome(self):
        selected = int(self._use_ai.get())
        for index, card in enumerate(self._choice_cards):
            card.configure(highlightbackground=C["border.focus" if index == selected else "border.default"])
        if selected:
            self._privacy.pack(fill="x", pady=(S(8), 0), before=self._why_button)
        else:
            self._privacy.pack_forget()
            self._privacy_ack.set(False)
        self._update_nav()

    def _show_privacy(self):
        from ui.main_window.ai_confirm import AIPrivacyDialog

        AIPrivacyDialog(self, app_dir=self.app_dir)

    def _toggle_explanation(self):
        if self._explanation.winfo_manager():
            self._explanation.pack_forget()
            self._why_button.configure(text=copy.WIZARD_WHY_ENGINE_TOGGLE)
        else:
            self._explanation.pack(fill="x")
            self._why_button.configure(text=copy.WIZARD_WHY_ENGINE_OPEN)

    def _show_step(self, step):
        self.pages[self.step].pack_forget()
        self.step = step
        self.stepper.set_step(step)
        self.pages[step].pack(fill="both", expand=True)
        if step == 1:
            if self.ai_card is None:
                from ui.ai_connect_card import DfAIConnectCard

                self.ai_card = DfAIConnectCard(
                    self.pages[1], self.config_path, app_dir=self.app_dir, show_skip=False,
                    auto_check=False, on_state_changed=self._update_nav,
                )
                self.ai_card.pack(fill="x", pady=S(8))
            self.ai_card.start_check()
        elif step == 2:
            self._show_library()
        self._update_nav()

    def _show_library(self):
        if self.panel is not None:
            refresh = getattr(self.panel, "refresh_ai_consent", None)
            if refresh:
                refresh()
            return
        page = self.pages[2]
        for child in page.winfo_children():
            child.destroy()
        self._label(page, copy.WIZARD_STEP3_TITLE, "title").pack(fill="x", pady=(0, S(6)))
        if self.db is None:
            DfBanner(page, copy.LIBRARY_DATABASE_ERROR, kind="warning").pack(fill="x")
            return
        try:
            from ui.library_panel import DfLibraryPanel
        except ImportError:
            DfBanner(page, copy.LIBRARY_ACTION_ERROR_HINT, kind="warning").pack(fill="x")
            return
        self.panel = DfLibraryPanel(
            page, self.db, self.config_path, layout_mode="compact",
            roots=load_config(self.config_path).get("watch_dirs", []), initial_mode="all",
            from_onboarding=True, quota=self.quota, on_import=self.on_done,
            on_complete=self._on_panel_import_done, on_quota=self.on_quota,
            on_state_changed=self._update_nav,
        )
        self.panel.pack(fill="both", expand=True)

    def _update_nav(self, *_args):
        if self._destroying:
            return
        self.back.pack_forget()
        self.next.pack_forget()
        self.skip_ai.pack_forget()
        if self.step in (1, 2):
            self.back.pack(side="left")
            self.back.set_enabled(self.step == 1 or not self._panel_busy())
        if self.step == 3:
            return
        self.next.configure(text=copy.WIZARD_START_IMPORT_ARROW if self.step == 2 else copy.WIZARD_NEXT_ARROW)
        self.next.pack(side="right")
        if self.step == 0:
            ready = not self._use_ai.get() or self._privacy_ack.get()
        elif self.step == 1:
            self.skip_ai.pack(side="right", padx=S(8))
            ready = self.ai_card is not None and self.ai_card.vm.ai_enabled
        else:
            ready = self.panel is not None and not self._panel_busy() and self.panel.has_folders()
            vm = getattr(self.panel, "vm", None)
            if ready and vm and vm.scanned and vm.mode != "all":
                ready = bool(vm.checked_paths)
        self.next.set_enabled(ready)

    def _back(self):
        if self.step == 1:
            self.ai_card.cancel_active()
            self._show_step(0)
        elif self.step == 2 and not self._panel_busy():
            self._show_step(1 if self._use_ai.get() else 0)

    def _next(self):
        if self.step == 0:
            if self._use_ai.get():
                if self._privacy_ack.get():
                    self._show_step(1)
            else:
                self._enter_library(False)
        elif self.step == 1 and self.ai_card.vm.ai_enabled:
            self._enter_library(True)
        elif self.step == 2 and self.panel and not self._panel_busy() and self.panel.has_folders():
            self._start_collection()

    def _skip_ai(self):
        self.ai_card.cancel_active()
        self._enter_library(False)

    def _enter_library(self, consent):
        if self._save(ai_consent_granted=consent):
            self._ai_connected = consent
            if self.on_config_changed:
                self.on_config_changed()
            self._show_step(2)

    @property
    def login_stop(self):
        return getattr(self.ai_card, "login_stop", None)

    def _panel_busy(self):
        if self.panel is None:
            return False
        is_busy = getattr(self.panel, "is_busy", None)
        if callable(is_busy):
            return bool(is_busy())
        return bool(getattr(self.panel, "busy", False))

    def _start_collection(self):
        vm = getattr(self.panel, "vm", None)
        if vm and not vm.scanned and vm.mode != "all":
            self.panel.start_scan()
            self._update_nav()
            return
        if vm and vm.scanned and vm.mode != "all" and not vm.checked_paths:
            return
        self._show_import_progress()
        try:
            if vm and vm.mode == "all" and not vm.scanned:
                self.panel.start_scan()
            else:
                self.panel.start_import()
        finally:
            if self._import_summary is None and not self._panel_busy():
                self._cancel_import_poll()
                self._show_step(2)

    def _show_import_progress(self):
        self._import_summary = None
        page = self.pages[3]
        for child in page.winfo_children():
            child.destroy()
        self._progress_title = self._label(page, copy.LIBRARY_IMPORTING, "title")
        self._progress_title.pack(fill="x", pady=S(8))
        self._import_progress = DfProgress(page)
        self._import_progress.pack(fill="x", pady=S(8))
        self._stop_button = DfButton(page, copy.TASK_STOP_BTN, self._stop_import)
        self._stop_button.pack(anchor="w")
        self._show_step(3)
        self._import_job = self.after(80, self._update_import_progress)

    def _update_import_progress(self):
        self._import_job = None
        done, total = getattr(self.panel, "import_progress", (0, 0))
        self._progress_title.configure(text=copy.WIZARD_IMPORTING_TITLE_FMT.format(total=total))
        self._import_progress.set_value(done, max(total, 1))
        if self._import_summary is None and self.step == 3:
            if self._panel_busy():
                self._import_job = self.after(80, self._update_import_progress)
            else:
                self._show_step(2)

    def _cancel_import_poll(self):
        if self._import_job is not None:
            self.after_cancel(self._import_job)
            self._import_job = None

    def _stop_import(self):
        self._stop_button.set_enabled(False)
        self._stop_button.configure(text=copy.TASK_STOPPING)
        self._cancel_panel_work()

    def _cancel_panel_work(self):
        for name in ("stop_active_task", "cancel_active"):
            cancel = getattr(self.panel, name, None)
            if callable(cancel):
                cancel()
                return

    def _on_panel_import_done(self, summary):
        if self._destroying:
            return
        self._import_summary = summary
        self._cancel_import_poll()
        self._show_step(3)
        page = self.pages[3]
        for child in page.winfo_children():
            child.destroy()

        paths = self._imported_paths()
        count = self._summary_value("added", len(paths))
        stopped = self._summary_value("stopped", False)
        DfBanner(page, copy.WIZARD_IMPORT_DONE_TITLE_FMT.format(count=count),
                 kind="success").pack(fill="x", pady=S(8))
        if stopped:
            DfBanner(page, copy.WIZARD_IMPORT_STOPPED_TITLE, kind="warning").pack(fill="x")
        self._label(page, copy.WIZARD_IMPORT_DETAIL_FMT.format(
            empty=self._summary_value("empty"),
            unreadable=self._summary_value("read_failed", self._summary_value("unreadable")),
        )).pack(fill="x", pady=S(8))
        DfButton(page, copy.WIZARD_OPEN_MAIN, self._finish, variant="primary").pack(anchor="w")

    def _summary_value(self, key, default=0):
        if isinstance(self._import_summary, dict):
            return self._import_summary.get(key, default)
        return getattr(self._import_summary, key, default)

    def _imported_paths(self):
        getter = getattr(self.panel, "imported_paths", None)
        if callable(getter):
            paths = getter()
            if paths:
                return paths
        paths = self._summary_value("imported_paths", self._summary_value("succeeded", ()))
        return paths if isinstance(paths, (list, tuple)) else ()

    def _finish(self):
        if not self._save(onboarding_done=True):
            return
        self._finished = True
        try:
            if self.on_done:
                self.on_done()
            if self._ai_connected and self.on_ai_organize and self.panel.want_auto_fast_ai():
                paths = self._imported_paths()
                if paths:
                    self.on_ai_organize(paths)
        finally:
            self.destroy()

    def _save(self, **updates):
        try:
            cfg = load_config(self.config_path)
            cfg.update(updates)
            save_config(self.config_path, cfg)
        except OSError as exc:
            owned_message(self, messagebox.showerror, copy.SAVE_CONFIG_ERROR, str(exc))
            return False
        return True

    def _close(self):
        if self._finished or owned_message(
            self, messagebox.askyesno, copy.WIZARD_CLOSE_CONFIRM_TITLE, copy.WIZARD_CLOSE_CONFIRM_MSG,
        ):
            try:
                if not self._finished and self.on_done:
                    self.on_done()
            finally:
                self.destroy()

    def destroy(self):
        self._destroying = True
        self._cancel_import_poll()
        if self._panel_busy():
            self._cancel_panel_work()
        super().destroy()


try:
    from ui.settings_dialog import SettingsDialog  # noqa: F401
except Exception:
    SettingsDialog = None

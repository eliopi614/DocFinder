"""Two-step setup wizard and settings for DocFinder."""

from __future__ import annotations

import os
import queue
import re
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from ui.app_icon import apply_window_icon
from ui.dialog_focus import owned_message
from ui.library_dialog import MODES, WorkspaceList, front_dialog

from core.config import get_app_dir, load_config, save_config
from core.db import _path_key
from core.library import iter_work_documents


_PNG_PATH = re.compile(
    r"""[A-Za-z]:[\\/][^\r\n"'<>|?*]*?\.png\b|\\\\[^\r\n"'<>|?*]*?\.png\b|["']([^"']+?\.png)["']|(?:^|\s)([^\s"'<>|]+?\.png)\b""",
    re.IGNORECASE,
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


def _run_png_login(exe, cwd, on_qr):
    args, env = _cli_command(exe, "login", "--qr=png")
    opened = False
    last_line = ""
    with subprocess.Popen(
        args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd, env=env,
        text=True, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        expired = threading.Event()

        def time_out():
            if proc.poll() is None:
                expired.set()
                proc.kill()

        timer = threading.Timer(180, time_out)
        timer.daemon = True
        timer.start()
        try:
            for line in proc.stdout:
                line = _ANSI.sub("", line).strip()
                if line:
                    last_line = line
                if opened:
                    continue
                for match in _PNG_PATH.finditer(line):
                    candidate = match.group(1) or match.group(2) or match.group()
                    path = os.path.abspath(os.path.join(cwd, candidate.strip()))
                    if os.path.isfile(path):
                        on_qr(path)
                        opened = True
                        break
            code = proc.wait()
        finally:
            timer.cancel()
        if expired.is_set():
            return code, "二维码登录超时，请重新生成二维码。"
        return code, last_line


def discover_doubao_cli() -> str | None:
    """Search common Windows locations and PATH for Doubao CLI (never matching desktop GUI)."""
    candidates: list[str] = [
        os.path.join(get_app_dir(), "bundled", "doubao_cli", "doubao.exe"),
        os.path.expandvars(r"%LOCALAPPDATA%\doubao_cli\app\current\doubao.exe"),
        os.path.expandvars(r"%APPDATA%\npm\doubao.cmd"),
        os.path.expandvars(r"%APPDATA%\npm\doubao.exe"),
    ]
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
    result = subprocess.run(args, env=env, capture_output=True, timeout=15, encoding="utf-8",
                            errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    text = _ANSI.sub("", result.stdout + "\n" + result.stderr).casefold()
    if any(marker in text for marker in ("未登录", "尚未登录", "not logged in", "not authenticated", "unauthenticated")):
        return False, "账号未登录，请点击「扫码登录豆包」。"
    if result.returncode == 0 and any(marker in text for marker in ("登录成功", "已登录", "authenticated", "logged in")):
        return True, "豆包账号已登录，可以进入下一步。"
    return False, f"未能确认登录状态（退出码 {result.returncode}），请扫码登录后重试。"


def _tray_settings_controls(parent, owner):
    def open_settings():
        try:
            from ui.app_icon import open_windows_tray_settings

            if open_windows_tray_settings() is False:
                raise OSError("Windows 未能打开任务栏设置。")
        except Exception as exc:
            owned_message(owner, messagebox.showwarning, "无法打开任务栏设置",
                          f"可手动打开 Windows 设置 → 个性化 → 任务栏。\n{exc}")

    ttk.Button(parent, text="一键设置任务栏常驻显示", command=open_settings).pack(anchor="w", pady=(8, 2))
    ttk.Label(parent, text="在系统设置中将 DocFinder 开关打开，即可常驻任务栏托盘。",
              wraplength=490).pack(anchor="w")


def _shortcut_button(parent, owner):
    def create():
        try:
            from ui.app_icon import create_desktop_shortcut

            path = create_desktop_shortcut(owner.app_dir)
        except Exception as exc:
            owned_message(owner, messagebox.showerror, "无法创建桌面快捷方式", str(exc))
        else:
            owned_message(owner, messagebox.showinfo, "已创建桌面快捷方式",
                          f"{path}\n双击 DocFinder 图标即可启动。")

    return ttk.Button(parent, text="一键创建桌面快捷方式", command=create)


def _tick_checkbutton(parent, text, variable):
    # Draw the indicator explicitly so Windows/Tk theme differences cannot substitute an X.
    off = tk.PhotoImage(master=parent, width=16, height=16)
    off.put("#66758A", to=(1, 1, 15, 15))
    off.put("#FFFFFF", to=(2, 2, 14, 14))
    on = off.copy()
    on.put("#2563EB", to=(2, 2, 14, 14))
    for x, y in ((4, 7), (5, 8), (6, 9), (7, 8), (8, 7), (9, 6), (10, 5), (11, 4)):
        on.put("#FFFFFF", to=(x, y, x + 1, y + 2))
    button = tk.Checkbutton(parent, text=text, variable=variable, indicatoron=False,
                            image=off, selectimage=on, compound="left", anchor="w",
                            background="#F0F0F0", activebackground="#F0F0F0",
                            selectcolor="#F0F0F0", relief="flat", offrelief="flat",
                            overrelief="flat", padx=2, pady=1)
    button.indicator_images = (off, on)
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
        raise RuntimeError("操作超时，请检查网络或安装窗口后重试。") from exc
    if result.returncode:
        detail = (result.stderr.strip() or result.stdout.strip())[-260:]
        raise RuntimeError(detail or f"安装程序退出码 {result.returncode}")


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
            raise RuntimeError("电脑没有 npm 或 winget。请先安装 Node.js LTS，再点击「一键配置环境」。")
        progress("正在用 winget 安装 Node.js LTS，请留意 Windows 安装提示…")
        try:
            _run_setup_command(winget, "install", "-e", "--id", "OpenJS.NodeJS.LTS",
                               "--accept-source-agreements", "--accept-package-agreements", timeout=600)
        except (OSError, RuntimeError) as exc:
            raise RuntimeError(f"Node.js 自动安装失败。请手动安装 Node.js LTS 后重试。\n{exc}") from exc
        npm = _find_npm()
        if not npm:
            raise RuntimeError("Node.js 安装后仍未找到 npm。请重开 DocFinder，或确认 Node.js 已安装并重试。")
    _refresh_node_path(npm)
    progress("正在通过 npm 安装豆包工作 CLI…")
    try:
        _run_setup_command(npm, "install", "-g", "@bytedance/doubao-cli",
                           "--registry=https://registry.npmjs.org/", timeout=300,
                           extra_path=os.path.dirname(npm))
    except (OSError, RuntimeError) as exc:
        raise RuntimeError(f"豆包 CLI 安装失败。请检查网络后重试，或在设置中指定已安装的 CLI。\n{exc}") from exc
    found = discover_doubao_cli()
    if not found:
        raise RuntimeError("安装已完成，但未找到豆包 CLI。可重开 DocFinder 后再试，或在设置中指定 CLI。")
    return found


def _configure_context_menu(app_dir, install):
    script = "install_context_menu.ps1" if install else "uninstall_context_menu.ps1"
    path = os.path.join(app_dir, "scripts", script)
    if not os.path.isfile(path):
        raise FileNotFoundError("程序目录缺少右键菜单脚本，请核对安装包中的 scripts 文件夹。")
    _run_setup_command("powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", path, timeout=30)


def _configure_local_environment(app_dir, progress):
    from core.autostart import is_autostart_enabled, set_autostart
    from ui.app_icon import create_desktop_shortcut

    def startup():
        if not is_autostart_enabled(app_dir) and not set_autostart(True, app_dir):
            raise OSError("Windows 拒绝修改开机启动设置。")

    errors = []
    autostart = False
    for label, action in (("开机自启", startup), ("资源管理器右键菜单", lambda: _configure_context_menu(app_dir, True)),
                          ("桌面快捷方式", lambda: create_desktop_shortcut(app_dir))):
        progress(f"正在配置{label}…")
        try:
            action()
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            errors.append(f"{label}：{exc}")
        else:
            if label == "开机自启":
                autostart = True
    return autostart, errors


class OnboardingWizard(tk.Toplevel):
    TITLES = ("环境配置与授权", "选择工作区与首次建库")

    def __init__(self, master, app_dir, db, config_path, *, open_library,
                 on_done=None, on_config_changed=None):
        super().__init__(master)
        self.transient(master)
        apply_window_icon(self, app_dir)
        self.title("DocFinder V2.7 · 新手向导")
        self.geometry("680x515")
        self.resizable(False, False)
        self.app_dir = app_dir
        self.db = db
        self.config_path = config_path
        self.open_library = open_library
        self.on_done = on_done
        self.on_config_changed = on_config_changed
        self.library = None
        self.step = 0
        self.busy = False
        self.local_done = False
        self.cli = None
        self.logged_in = False
        self.events = queue.SimpleQueue()
        self.estimate_stop = threading.Event()
        self.estimate_job = None
        self.estimate_id = 0
        cfg = load_config(config_path)
        self.consent = tk.BooleanVar(value=cfg["ai_consent_granted"])
        self.mode = tk.StringVar(value="A")
        self.heading = tk.StringVar()
        self.status = tk.StringVar()
        self.gate = tk.StringVar()
        self.auth = tk.StringVar()
        self.estimate_status = tk.StringVar()
        self._build(cfg.get("watch_dirs", []))
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.poll_job = self.after(80, self._poll)
        front_dialog(self)

    def _build(self, roots):
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, textvariable=self.heading, font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w")
        footer = ttk.Frame(body)
        footer.pack(side="bottom", fill="x")
        self.back = ttk.Button(footer, text="上一步", command=lambda: self._show_step(0))
        self.back.pack(side="left")
        self.next = ttk.Button(footer, command=self._next)
        self.next.pack(side="right")
        ttk.Label(body, textvariable=self.status, wraplength=625, justify="left").pack(side="bottom", fill="x", pady=5)
        self.gate_label = ttk.Label(body, textvariable=self.gate, wraplength=625, foreground="#8A4B10")
        self.gate_label.pack(side="bottom", fill="x", pady=(0, 2))
        content = ttk.Frame(body)
        content.pack(fill="both", expand=True, pady=(12, 0))
        self.pages = [ttk.Frame(content) for _ in self.TITLES]
        page = self.pages[0]
        ttk.Label(page, text="资料库和标签保存在本地。\n使用 AI 时，文件名、正文节选或搜索语句会发送给豆包。\n"
                  "敏感文件请勿使用 AI。", justify="left").pack(anchor="w", pady=(0, 8))
        self.choices = []
        for value, text in ((True, "同意允许豆包 CLI 读取文件（推荐，开启 AI 智能标签与摘要）"),
                            (False, "暂不允许（仅使用本地离线检索与手动打标签）")):
            button = ttk.Radiobutton(page, text=text, value=value, variable=self.consent, command=self._controls)
            button.pack(anchor="w", pady=3)
            self.choices.append(button)
        self.ai_actions = ttk.Frame(page)
        self.setup_button = ttk.Button(self.ai_actions, text="1. 一键配置环境", command=self._configure_ai)
        self.login_button = ttk.Button(self.ai_actions, text="2. 扫码登录豆包", command=self._login)
        for button in (self.setup_button, self.login_button):
            button.pack(anchor="w", ipadx=8, ipady=6, pady=4)
        self.auth_label = ttk.Label(self.ai_actions, textvariable=self.auth)
        self.auth_label.pack(anchor="w", pady=4)
        self.offline_button = ttk.Button(page, text="一键开启本地快捷方式与右键菜单",
                                         command=self._configure_offline)
        page = self.pages[1]
        ttk.Label(page, text="自动扫描仅包含 Word、PPT、PDF 和 Excel 文档。").pack(anchor="w", pady=(0, 6))
        self.workspace = WorkspaceList(page, roots, self._estimate)
        self.workspace.pack(fill="x")
        ttk.Label(page, textvariable=self.estimate_status).pack(anchor="w", pady=(5, 10))
        ttk.Label(page, text="首次入库方式").pack(anchor="w")
        for mode, label in MODES:
            button = ttk.Radiobutton(page, value=mode, text=label, variable=self.mode)
            button.pack(anchor="w", pady=3)
            if mode == "B":
                self.ai_mode = button
        self._show_step(0)

    def _show_step(self, step):
        self.pages[self.step].pack_forget()
        self.step = step
        self.heading.set(f"{step + 1} / 2 · {self.TITLES[step]}")
        self.pages[step].pack(fill="both", expand=True)
        if step == 1:
            self._estimate()
        self._controls()

    def _controls(self):
        idle = not self.busy
        enabled = self.consent.get()
        if enabled:
            self.offline_button.pack_forget()
            self.ai_actions.pack(anchor="w", pady=(8, 0))
        else:
            self.ai_actions.pack_forget()
            self.offline_button.pack(anchor="w", pady=12, ipady=6)
            if self.mode.get() == "B":
                self.mode.set("A")
        self.ai_mode.configure(state="normal" if enabled else "disabled")
        for button in (*self.choices, self.setup_button, self.offline_button):
            button.configure(state="normal" if idle else "disabled")
        self.login_button.configure(state="normal" if idle and self.cli else "disabled")
        self.back.configure(state="normal" if idle and self.step == 1 else "disabled")
        self.auth.set("✅ 已登录" if self.logged_in else "尚未登录" if self.cli else "尚未找到豆包 CLI")
        self.auth_label.configure(foreground="#17683E" if self.logged_in else "#765121")
        ready = (not enabled or bool(self.cli and self.logged_in)) if self.step == 0 else bool(self.workspace.paths())
        self.next.configure(text="下一步" if self.step == 0 else "开始建库",
                            state="normal" if idle and ready else "disabled")
        self.gate.set("请先完成一键配置并扫码登录豆包。" if self.step == 0 and enabled and not ready else "")

    def _next(self):
        if self.busy:
            return
        if self.step == 0:
            if self.consent.get():
                if self.cli and self.logged_in:
                    self._advance()
            elif self.local_done:
                self._advance()
            else:
                self._configure_offline(advance=True)
            return
        roots = self.workspace.paths()
        if not roots:
            return
        if self.db is None:
            owned_message(self, messagebox.showerror, "数据库不可用", "请先恢复数据库连接。")
            return
        if self.library is not None and self.library.winfo_exists():
            front_dialog(self.library)
            return
        cfg = load_config(self.config_path)
        cfg["watch_dirs"] = roots
        if not self._save(cfg):
            return
        mode = self.mode.get()
        if mode == "B" and not cfg["ai_consent_granted"]:
            self.mode.set("A")
            self.status.set("AI 已关闭，请选择 A 或 C 入库。")
            return
        self.library = self.open_library(master=self, roots=roots, mode=mode,
                                         autostart=True, from_onboarding=True, on_complete=self._complete)

    def _advance(self):
        cfg = load_config(self.config_path)
        cfg["ai_consent_granted"] = self.consent.get()
        if self._save(cfg):
            if self.on_config_changed:
                self.on_config_changed()
            self._show_step(1)

    def _configure_ai(self):
        if not self.busy and self.consent.get():
            self.cli = None
            self.logged_in = False
            self._configure(include_ai=True)

    def _configure_offline(self, advance=False):
        if not self.busy and not self.consent.get():
            self._configure(include_ai=False, advance=advance)

    def _configure(self, *, include_ai, advance=False):
        configured = load_config(self.config_path).get("doubao_exe")
        local_done = self.local_done

        def setup():
            progress = lambda note: self.events.put(("progress", note))
            if local_done:
                startup, errors = True, []
            else:
                startup, errors = _configure_local_environment(self.app_dir, progress)
            path = None
            logged = False
            if include_ai:
                try:
                    path = _find_or_install_cli(configured, progress)
                    progress("已找到豆包 CLI，正在检查登录状态…")
                    logged, note = _auth_status(path)
                except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                    note = str(exc)
            else:
                note = "本地环境配置完成。" if not errors else "部分本地功能未启用，可稍后在设置中重试。"
            return startup, errors, path, logged, note

        def done(result):
            startup, errors, path, logged, note = result
            cfg = load_config(self.config_path)
            cfg.update(close_to_tray=True, autostart_enabled=startup)
            if path:
                cfg["doubao_exe"] = path
            if not self._save(cfg):
                self.status.set("配置未保存，请检查程序目录权限后重试。")
                return
            self.local_done = not errors
            if include_ai:
                self.cli, self.logged_in = path, logged
            self.status.set("\n".join((note, *errors))[:570])
            if advance:
                self._advance()

        self._job(setup, done, "正在配置 DocFinder…")

    def _login(self):
        if self.busy or not self.cli or not self.consent.get():
            return
        exe = self.cli
        self.logged_in = False

        def login():
            with tempfile.TemporaryDirectory(prefix="docfinder-login-") as directory:
                code, detail = _run_png_login(exe, directory, lambda path: self.events.put(("qr", path)))
            if code:
                raise RuntimeError(f"扫码登录未完成，请重试。\n{detail}")
            return _auth_status(exe)

        def done(result):
            self.logged_in, note = result
            self.status.set(note)

        self._job(login, done, "正在生成二维码…")

    def _complete(self, library):
        cfg = load_config(self.config_path)
        cfg["onboarding_done"] = True
        if not self._save(cfg):
            return
        library.destroy()
        if self.on_done:
            self.on_done()
        self.destroy()

    def _save(self, cfg):
        try:
            save_config(self.config_path, cfg)
        except OSError as exc:
            owned_message(self, messagebox.showerror, "无法保存配置", str(exc))
            return False
        return True

    def _close(self):
        if self.busy:
            return
        if self.library is not None and self.library.winfo_exists():
            front_dialog(self.library)
        else:
            self.destroy()

    def destroy(self):
        self.estimate_stop.set()
        if self.estimate_job is not None:
            self.after_cancel(self.estimate_job)
        self.after_cancel(self.poll_job)
        super().destroy()

    def _estimate(self):
        self.estimate_stop.set()
        if self.estimate_job is not None:
            self.after_cancel(self.estimate_job)
        self.estimate_id += 1
        generation = self.estimate_id
        roots = self.workspace.paths()
        self.estimate_status.set("正在统计预估文档数…" if roots else "请添加至少一个工作区目录。")
        self._controls()
        if not roots:
            self.estimate_job = None
            return
        stop = self.estimate_stop = threading.Event()

        def start():
            self.estimate_job = None

            def worker():
                keys = {_path_key(path) for path in iter_work_documents(roots, stop.is_set)}
                if not stop.is_set():
                    self.events.put(("estimate", (generation, len(keys))))

            threading.Thread(target=worker, daemon=True).start()

        self.estimate_job = self.after(160, start)

    def _job(self, action, done, message):
        self.busy = True
        self._controls()
        self.status.set(message)

        def worker():
            try:
                value = action()
            except Exception as exc:
                self.events.put(("finished", (done, None, str(exc))))
            else:
                self.events.put(("finished", (done, value, None)))

        threading.Thread(target=worker, daemon=True).start()

    def _poll(self):
        while True:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == "estimate":
                generation, count = value
                if generation == self.estimate_id:
                    self.estimate_status.set(f"预计可扫描 {count:,} 个文档。")
            elif kind == "progress":
                self.status.set(value)
            elif kind == "qr":
                try:
                    os.startfile(value)
                    self.status.set("二维码已打开，请使用豆包 App 扫码。")
                except OSError as exc:
                    self.status.set(f"无法打开二维码：{exc}")
            elif kind == "finished":
                done, result, error = value
                self.busy = False
                if error:
                    self.status.set(f"操作失败：{error}")
                else:
                    done(result)
                self._controls()
        self.poll_job = self.after(80, self._poll)



class SettingsDialog(tk.Toplevel):
    def __init__(self, master, config_path, on_saved=None, *, app_dir=None, on_reread_all=None):
        super().__init__(master)
        self.transient(master)
        self.title("DocFinder V2.7 · 设置")
        self.geometry("620x610")
        self.resizable(False, False)
        self.app_dir = app_dir or get_app_dir()
        apply_window_icon(self, self.app_dir)
        self.config_path = config_path
        self.on_saved = on_saved
        self._registry_job = None
        cfg = load_config(config_path)
        self.consent = tk.BooleanVar(value=cfg["ai_consent_granted"])
        self.cli = tk.StringVar(value=cfg.get("doubao_exe", ""))
        self.autostart = tk.BooleanVar(value=cfg["autostart_enabled"])
        self.tray = tk.BooleanVar(value=cfg.get("close_to_tray", True))
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="豆包工作 CLI 路径").pack(anchor="w")
        ttk.Entry(body, textvariable=self.cli).pack(fill="x", pady=(4, 10))
        _tick_checkbutton(body, "点 X 最小化到托盘", self.tray).pack(anchor="w")
        _tick_checkbutton(body, "允许豆包 CLI 读取文件（开启 AI 功能）",
                          self.consent).pack(anchor="w", pady=(5, 0))
        ttk.Label(body, text="关闭后，后续 AI 请求将停止。已发送的请求无法撤回。",
                  wraplength=490).pack(anchor="w", pady=(2, 0))
        _tick_checkbutton(body, "开机自动启动 DocFinder", self.autostart).pack(anchor="w", pady=(5, 0))
        _tray_settings_controls(body, self)
        self.shortcut_button = _shortcut_button(body, self)
        self.shortcut_button.pack(anchor="w", pady=(8, 0))
        registry = ttk.Frame(body)
        registry.pack(fill="x", pady=(8, 0))
        self.registry_buttons = []
        for install, label in ((True, "一键注册右键菜单"), (False, "卸载右键菜单")):
            button = ttk.Button(registry, text=label, command=lambda mode=install: self._registry(mode))
            button.pack(side="left", padx=(0, 6))
            self.registry_buttons.append(button)
        about = ttk.LabelFrame(body, text="关于", padding=8)
        about.pack(fill="x", pady=(10, 0))
        ttk.Label(about, text="V2.7").pack(anchor="w")
        ttk.Label(about, text="CXB（Gemini/CodeX共同完成，许愿式编程，使用反馈和软件更新请到GITHUB）",
                  wraplength=520).pack(anchor="w")
        link = tk.Button(about, text="https://github.com/eliopi614/DocFinder", fg="#1559B3", relief="flat",
                         cursor="hand2", font=("Microsoft YaHei UI", 9, "underline"),
                         command=self._open_github)
        link.pack(anchor="w")
        if on_reread_all is not None:
            ttk.Button(body, text="按 V2.7 新规则全量重跑精读", command=on_reread_all).pack(
                anchor="w", pady=(8, 0))
        self.save_button = ttk.Button(body, text="保存设置", command=self._save)
        self.save_button.pack(side="bottom", anchor="e", pady=10)
        front_dialog(self)

    def _registry(self, install):
        result = queue.SimpleQueue()
        for button in self.registry_buttons:
            button.configure(state="disabled")

        def worker():
            try:
                _configure_context_menu(self.app_dir, install)
            except Exception as exc:
                result.put(str(exc))
            else:
                result.put("")

        def poll():
            self._registry_job = None
            try:
                error = result.get_nowait()
            except queue.Empty:
                self._registry_job = self.after(75, poll)
                return
            for button in self.registry_buttons:
                button.configure(state="normal")
            notice = "右键菜单已注册。" if install else "右键菜单已卸载。"
            owned_message(self, messagebox.showerror if error else messagebox.showinfo,
                          "右键菜单", error or notice)

        threading.Thread(target=worker, daemon=True).start()
        self._registry_job = self.after(75, poll)

    def destroy(self):
        if self._registry_job is not None:
            self.after_cancel(self._registry_job)
        super().destroy()

    def _open_github(self):
        if not webbrowser.open("https://github.com/eliopi614/DocFinder"):
            owned_message(self, messagebox.showwarning, "无法打开浏览器", "请手动打开 https://github.com/eliopi614/DocFinder。")

    def _save(self):
        cfg = load_config(self.config_path)
        requested = self.autostart.get()
        autostart_error = ""
        try:
            from core.autostart import is_autostart_enabled, set_autostart

            registered = is_autostart_enabled(self.app_dir) if requested else is_autostart_enabled()
            if requested != registered and not set_autostart(requested, self.app_dir):
                raise OSError("Windows 未能更新当前用户的开机启动设置。")
        except Exception as exc:
            autostart_error = str(exc)
        cfg.update(doubao_exe=self.cli.get().strip(), close_to_tray=self.tray.get(),
                   ai_consent_granted=self.consent.get(), config_version=2)
        if not autostart_error:
            cfg["autostart_enabled"] = requested
        try:
            save_config(self.config_path, cfg)
        except OSError as exc:
            owned_message(self, messagebox.showerror, "无法保存设置", str(exc))
            return
        if autostart_error:
            owned_message(self, messagebox.showwarning, "开机启动设置未更新", autostart_error)
        if self.on_saved:
            self.on_saved()
        self.destroy()

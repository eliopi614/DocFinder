"""Four-step setup wizard and settings for DocFinder."""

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
from tkinter import filedialog, messagebox, ttk

from ui.app_icon import apply_window_icon
from ui.dialog_focus import owned_message
from ui.library_dialog import MODES, WorkspaceList, front_dialog

from core.config import load_config, save_config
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
    if any(marker in text for marker in ("未登录", "尚未登录", "not logged in", "not authenticated")):
        return "账号未登录。可以一键登录，也可以跳过。"
    if result.returncode == 0 and any(marker in text for marker in ("登录成功", "已登录", "authenticated", "logged in")):
        return "账号已登录。"
    return f"无法确认登录状态（退出码 {result.returncode}）。"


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


class OnboardingWizard(tk.Toplevel):
    TITLES = ("豆包 CLI", "托盘与右键", "工作区", "首次入库")

    def __init__(self, master, app_dir, db, config_path, *, open_library,
                 on_done=None, on_config_changed=None):
        super().__init__(master)
        self.transient(master)
        apply_window_icon(self, app_dir)
        self.title("DocFinder V2.6 · 新手向导")
        self.geometry("680x500")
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
        self.events = queue.SimpleQueue()
        self.estimate_stop = threading.Event()
        self.estimate_job = None
        self.estimate_id = 0
        cfg = load_config(config_path)
        self.doubao_var = tk.StringVar(value=cfg.get("doubao_exe", ""))
        self.consent = tk.BooleanVar(value=cfg["ai_consent_granted"])
        self.tray_var = tk.BooleanVar(value=cfg.get("close_to_tray", True))
        self.mode = tk.StringVar(value="A")
        self.heading = tk.StringVar()
        self.cli_status = tk.StringVar(value="可以查找已安装的豆包 CLI，或跳过，在离线模式下建库。")
        self.tray_status = tk.StringVar()
        self.estimate_status = tk.StringVar()
        self.cli_actions = []
        self._build(cfg.get("watch_dirs", []))
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.poll_job = self.after(80, self._poll)
        front_dialog(self)

    def _build(self, roots):
        body = ttk.Frame(self, padding=18)
        body.pack(fill="both", expand=True)
        ttk.Label(body, textvariable=self.heading, font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w")
        self.content = ttk.Frame(body)
        self.content.pack(fill="both", expand=True, pady=12)
        self.pages = [ttk.Frame(self.content) for _ in self.TITLES]
        self._cli_page(self.pages[0])
        self._tray_page(self.pages[1])
        page = self.pages[2]
        ttk.Label(page, text="自动扫描仅包含 Word、PPT、PDF 和 Excel 文档。").pack(anchor="w", pady=(0, 8))
        self.workspace = WorkspaceList(page, roots, self._estimate)
        self.workspace.pack(fill="x")
        ttk.Label(page, textvariable=self.estimate_status).pack(anchor="w", pady=8)

        page = self.pages[3]
        self.ai_mode = None
        for (mode, label), detail in zip(MODES, (
            "将工作区中发现的未入库文档直接加入资料库。",
            "豆包根据文件名给出建议，勾选确认后入库。",
            "自己勾选扫描结果，也可以添加指定文件。",
        )):
            button = ttk.Radiobutton(page, value=mode, text=label, variable=self.mode)
            button.pack(anchor="w")
            if mode == "B":
                self.ai_mode = button
            ttk.Label(page, text=detail, wraplength=480).pack(anchor="w", padx=24, pady=(2, 8))

        ttk.Label(page, text="AI 已关闭时，可在「设置」重新开启 AI 粗读。").pack(anchor="w")
        footer = ttk.Frame(body)
        footer.pack(fill="x")
        self.back = ttk.Button(footer, text="上一步", command=lambda: self._show_step(self.step - 1))
        self.back.pack(side="left")
        self.skip = ttk.Button(footer, text="跳过（不用 AI 功能）", command=self._skip_ai)
        self.skip.pack(side="right", padx=(8, 0))
        self.next = ttk.Button(footer, command=self._next)
        self.next.pack(side="right")
        self._show_step(0)

    def _cli_page(self, page):
        ttk.Label(page, text="数据安全与授权", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w")
        ttk.Label(page, text="资料库和标签保存在本地，DocFinder 不会私自上传。\n"
                  "使用 AI 时，文件名、正文节选或搜索语句会发送给豆包。\n"
                  "敏感文件请勿使用 AI。", justify="left").pack(anchor="w", pady=(4, 6))
        for choice, label in ((True, "同意允许豆包 CLI 读取文件"),
                              (False, "暂不允许（禁用 AI，仅用本地离线功能）")):
            ttk.Radiobutton(page, text=label, value=choice, variable=self.consent,
                            command=self._controls).pack(anchor="w", pady=(0, 3))
        ttk.Label(page, text="豆包工作 CLI 路径").pack(anchor="w")
        path = ttk.Frame(page)
        path.pack(fill="x", pady=(4, 8))
        self.cli_entry = ttk.Entry(path, textvariable=self.doubao_var)
        self.cli_entry.pack(side="left", fill="x", expand=True)
        browse = ttk.Button(path, text="浏览…", command=self._browse)
        browse.pack(side="left", padx=(6, 0))
        self.cli_actions.extend((self.cli_entry, browse))
        buttons = ttk.Frame(page)
        buttons.pack(fill="x")
        for label, command in (("一键查找", self._find), ("一键下载安装", self._install),
                               ("一键登录", self._login), ("检查登录状态", self._check_auth)):
            button = ttk.Button(buttons, text=label, command=command)
            button.pack(side="left", padx=(0, 6))
            self.cli_actions.append(button)
        ttk.Label(page, textvariable=self.cli_status, wraplength=560).pack(anchor="w", pady=(10, 0))

    def _tray_page(self, page):
        ttk.Checkbutton(page, text="点 X 最小化到托盘", variable=self.tray_var).pack(anchor="w")
        ttk.Label(page, text="左键点托盘图标可搜索，右键菜单可打开主界面或退出。").pack(anchor="w", pady=8)
        buttons = ttk.Frame(page)
        buttons.pack(fill="x", pady=8)
        self.registry_buttons = []
        for label, script in (("一键注册右键菜单", "install_context_menu.ps1"),
                              ("卸载右键菜单", "uninstall_context_menu.ps1")):
            button = ttk.Button(buttons, text=label, command=lambda name=script: self._registry(name))
            button.pack(side="left", padx=(0, 8))
            self.registry_buttons.append(button)
        ttk.Label(page, textvariable=self.tray_status, wraplength=480).pack(anchor="w")
        _tray_settings_controls(page, self)
        self.shortcut_button = _shortcut_button(page, self)
        self.shortcut_button.pack(anchor="w", pady=(8, 0))

    def _show_step(self, step):
        self.pages[self.step].pack_forget()
        self.step = step
        self.heading.set(f"{step + 1} / 4 · {self.TITLES[step]}")
        self.pages[step].pack(fill="both", expand=True)
        if step == 0:
            self.skip.pack(side="right", padx=(8, 0))
        else:
            self.skip.pack_forget()
        if step == 2:
            self._estimate()
        self._controls()

    def _controls(self):
        idle = not self.busy
        enabled = self.consent.get()
        for button in self.cli_actions:
            button.configure(state="normal" if idle and enabled else "disabled")
        self.ai_mode.configure(state="normal" if enabled else "disabled")
        if not enabled and self.mode.get() == "B":
            self.mode.set("A")
        for button in (*self.registry_buttons, self.skip):
            button.configure(state="normal" if idle else "disabled")
        self.back.configure(state="normal" if self.step > 0 and idle else "disabled")
        self.next.configure(text="开始建库" if self.step == 3 else "下一步",
                            state="normal" if idle and (self.step != 2 or self.workspace.paths()) else "disabled")

    def _skip_ai(self):
        self.consent.set(False)
        self._next()

    def _next(self):
        if self.step == 0:
            cfg = load_config(self.config_path)
            cfg.update(ai_consent_granted=self.consent.get(), doubao_exe=self.doubao_var.get().strip())
            if not self._save(cfg):
                return
            if self.on_config_changed:
                self.on_config_changed()
        if self.step < 3:
            self._show_step(self.step + 1)
            return
        if self.db is None:
            owned_message(self, messagebox.showerror, "数据库不可用", "请先恢复数据库连接。")
            return
        if self.library is not None and self.library.winfo_exists():
            front_dialog(self.library)
            return
        cfg = load_config(self.config_path)
        cfg.update(doubao_exe=self.doubao_var.get().strip(), close_to_tray=self.tray_var.get(),
                   watch_dirs=self.workspace.paths(), config_version=2)
        if self.mode.get() == "B" and not cfg["ai_consent_granted"]:
            self.consent.set(False)
            self._controls()
            owned_message(self, messagebox.showinfo, "AI 已关闭", "可在「设置」开启 AI 后使用 AI 粗读。")
            return
        if not self._save(cfg):
            return
        if self.on_config_changed:
            self.on_config_changed()
        self.library = self.open_library(
            master=self, roots=cfg["watch_dirs"], mode=self.mode.get(),
            autostart=True, from_onboarding=True, on_complete=self._complete,
        )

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
        if self.library is not None and self.library.winfo_exists():
            front_dialog(self.library)
            return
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
                keys = set()
                for path in iter_work_documents(roots, stop.is_set):
                    keys.add(_path_key(path))
                if not stop.is_set():
                    self.events.put(("estimate", (generation, len(keys))))
            threading.Thread(target=worker, daemon=True).start()

        self.estimate_job = self.after(160, start)

    def _job(self, action, done, status, text):
        self.busy = True
        self._controls()
        status.set(text)

        def worker():
            try:
                value = action()
            except Exception as exc:
                self.events.put(("finished", (done, status, None, str(exc))))
            else:
                self.events.put(("finished", (done, status, value, None)))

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
            elif kind == "qr":
                try:
                    os.startfile(value)
                    self.cli_status.set("二维码已打开，请用豆包 App 扫码。")
                except OSError as exc:
                    self.cli_status.set(f"无法打开二维码（{value}）：{exc}")
            elif kind == "finished":
                done, status, result, error = value
                self.busy = False
                self._controls()
                if error:
                    status.set(f"操作失败：{error}")
                else:
                    done(result)
        self.poll_job = self.after(80, self._poll)

    def _browse(self):
        path = filedialog.askopenfilename(parent=self, title="选择豆包工作 CLI",
                                         filetypes=[("豆包 CLI", "*.exe *.cmd")])
        if path:
            self.doubao_var.set(os.path.normpath(path))
            self._check_auth()

    def _find(self):
        def done(found):
            if found:
                self.doubao_var.set(found)
                self._check_auth()
            else:
                self.cli_status.set("未找到豆包工作 CLI。可以一键下载安装或手动指定路径。")

        self._job(discover_doubao_cli, done, self.cli_status, "正在查找豆包工作 CLI…")

    def _install(self):
        npm = shutil.which("npm.cmd") or shutil.which("npm")
        if not npm:
            webbrowser.open("https://www.doubao.com/")
            self.cli_status.set("未找到 npm，已请求打开豆包官网。")
            return

        def install():
            args, env = _cli_command(npm, "install", "-g", "@bytedance/doubao-cli")
            result = subprocess.run(args, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=300,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if result.returncode:
                raise RuntimeError((result.stderr or result.stdout)[-500:] or f"退出码 {result.returncode}")
            return discover_doubao_cli()

        def installed(found):
            if found:
                self.doubao_var.set(found)
                self._check_auth()
            else:
                self.cli_status.set("安装命令已完成，请浏览选择豆包 CLI 或重新查找。")

        self._job(install, installed, self.cli_status, "正在通过 npm 安装豆包工作 CLI…")

    def _selected_cli(self):
        value = self.doubao_var.get().strip()
        path = os.path.normpath(os.path.expandvars(value))
        if not value or not os.path.isfile(path) or "\\doubao\\application\\doubao.exe" in path.casefold():
            self.cli_status.set("请选择有效的豆包工作 CLI 程序。")
            return None
        return os.path.abspath(path)

    def _check_auth(self):
        exe = self._selected_cli()
        if exe:
            self._job(lambda: _auth_status(exe), self.cli_status.set, self.cli_status, "正在检查豆包登录状态…")

    def _login(self):
        exe = self._selected_cli()
        if not exe:
            return

        def login():
            with tempfile.TemporaryDirectory(prefix="docfinder-login-") as directory:
                code, detail = _run_png_login(exe, directory, lambda path: self.events.put(("qr", path)))
                if code:
                    raise RuntimeError(f"登录失败（退出码 {code}）：{detail}")
                return _auth_status(exe)

        self._job(login, self.cli_status.set, self.cli_status, "正在生成二维码…")

    def _registry(self, script):
        def run():
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                 os.path.join(self.app_dir, "scripts", script)],
                capture_output=True, encoding="utf-8", errors="replace", timeout=30,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode:
                raise RuntimeError((result.stderr or result.stdout)[-500:] or f"退出码 {result.returncode}")

        note = "右键菜单已注册。" if script == "install_context_menu.ps1" else "右键菜单已卸载。"
        self._job(run, lambda _: self.tray_status.set(note), self.tray_status, "正在更新右键菜单…")


class SettingsDialog(tk.Toplevel):
    def __init__(self, master, config_path, on_saved=None, *, app_dir=None, on_reread_all=None):
        super().__init__(master)
        self.transient(master)
        self.title("DocFinder V2.6 · 设置")
        self.geometry("580x560")
        self.resizable(False, False)
        self.app_dir = app_dir or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        apply_window_icon(self, self.app_dir)
        self.config_path = config_path
        self.on_saved = on_saved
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
        about = ttk.LabelFrame(body, text="关于", padding=8)
        about.pack(fill="x", pady=(10, 0))
        ttk.Label(about, text="V2.6").pack(anchor="w")
        ttk.Label(about, text="CXB（Gemini/CodeX共同完成，许愿式编程，使用反馈和软件更新请到GITHUB）",
                  wraplength=520).pack(anchor="w")
        link = tk.Button(about, text="https://github.com/eliopi614/DocFinder", fg="#1559B3", relief="flat",
                         cursor="hand2", font=("Microsoft YaHei UI", 9, "underline"),
                         command=self._open_github)
        link.pack(anchor="w")
        if on_reread_all is not None:
            ttk.Button(body, text="按 V2.6 新规则全量重跑精读", command=on_reread_all).pack(
                anchor="w", pady=(8, 0))
        self.save_button = ttk.Button(body, text="保存设置", command=self._save)
        self.save_button.pack(side="bottom", anchor="e", pady=10)
        front_dialog(self)

    def _open_github(self):
        if not webbrowser.open("https://github.com/eliopi614/DocFinder"):
            owned_message(self, messagebox.showwarning, "无法打开浏览器", "请手动打开 https://github.com/eliopi614/DocFinder。")

    def _save(self):
        cfg = load_config(self.config_path)
        requested = self.autostart.get()
        autostart_error = ""
        try:
            from core.autostart import is_autostart_enabled, set_autostart

            if requested != is_autostart_enabled() and not set_autostart(requested, self.app_dir):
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

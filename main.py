"""DocFinder 主入口。

用法:
    python main.py                      启动托盘 + 搜索主窗口
    python main.py --tag <path1> ...    右键批量打标（单实例 TCP 聚合）
    python main.py --sync <dir1> ...    命令行同步目录到索引库
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading

ROOT_DIR = os.path.dirname(os.path.abspath(__file__))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

DATA_DIR = os.path.join(ROOT_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "docfinder.db")
TRAY_ADDRESS = ("127.0.0.1", 48922)


def _set_app_user_model_id() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            setter = ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID
            setter.argtypes = (ctypes.c_wchar_p,)
            setter.restype = ctypes.c_long
            setter("CXB.DocFinder.App")
        except (AttributeError, OSError):
            pass


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _safe_stdout() -> None:
    """pythonw 下 stdout 可能为 None，避免 print 崩溃。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and stream.encoding and stream.encoding.lower() != "utf-8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def ensure_db_dir() -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
    except OSError:
        pass


def _serve_tray(listener, show_requested, stopping):
    while not stopping.is_set():
        try:
            connection, _ = listener.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        with connection:
            connection.settimeout(0.3)
            try:
                with connection.makefile("rb") as request:
                    if request.readline(6) == b"show\n":
                        show_requested.set()
                        connection.sendall(b"ok\n")
            except OSError:
                continue


def _signal_existing_tray():
    try:
        with socket.create_connection(TRAY_ADDRESS, timeout=1) as connection:
            connection.sendall(b"show\n")
            connection.shutdown(socket.SHUT_WR)
            with connection.makefile("rb") as reply:
                return reply.readline(4) == b"ok\n"
    except OSError:
        return False


def cmd_tray() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            listener.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        try:
            listener.bind(TRAY_ADDRESS)
            listener.listen(8)
        except OSError as exc:
            if _signal_existing_tray():
                return 0
            from tkinter import messagebox

            messagebox.showerror("DocFinder 无法启动", f"无法建立本地单实例连接：{exc}")
            return 1

        listener.settimeout(0.3)
        show_requested, stopping = threading.Event(), threading.Event()
        service = threading.Thread(target=_serve_tray, args=(listener, show_requested, stopping),
                                   daemon=True)
        service.start()
        try:
            from ui.tray_app import run_tray_app

            run_tray_app(DB_PATH, show_requested=show_requested)
        finally:
            stopping.set()
    return 0


def cmd_tag(paths: list[str]) -> int:
    from ui.tag_dialog import launch_batch_tag_dialog

    if not paths:
        print("--tag 需要至少一个文件或文件夹路径")
        return 2
    merged = launch_batch_tag_dialog(paths, DB_PATH)
    return 0 if merged is not None else 0


def cmd_sync(dirs: list[str]) -> int:
    from core.db import DocFinderDB
    from core.scanner import sync_directories

    if not dirs:
        print("--sync 需要至少一个目录")
        return 2
    valid = [d for d in dirs if os.path.isdir(d)]
    missing = [d for d in dirs if not os.path.isdir(d)]
    for d in missing:
        print(f"[跳过] 目录不存在：{d}")
    if not valid:
        print("没有可同步的有效目录")
        return 2
    db = DocFinderDB(DB_PATH)
    try:
        result = sync_directories(db, valid)
    finally:
        db.close()
    print(
        f"同步完成：扫描 {result['scanned']}，更新位置 {result['updated']}，移除索引 {result['removed']}。"
        f"另发现 {result['new_documents']} 个未入库新文档，可在资料库管理入库。"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="DocFinder",
        description="轻量级 AI 文档版 Everything",
    )
    parser.add_argument(
        "paths",
        nargs="*",
        help="（可选）右键菜单传入的路径，等同 --tag",
    )
    parser.add_argument("--tag", nargs="+", metavar="PATH", help="批量打标弹窗")
    parser.add_argument(
        "--sync",
        "--scan",
        dest="sync",
        nargs="+",
        metavar="DIR",
        help="命令行同步目录",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _safe_stdout()
    args = build_parser().parse_args(argv)
    ensure_db_dir()
    _enable_dpi_awareness()
    _set_app_user_model_id()

    if args.tag:
        return cmd_tag(args.tag)
    if args.sync:
        return cmd_sync(args.sync)
    if args.paths:
        return cmd_tag(args.paths)
    return cmd_tray()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)

"""DocFinder 主入口。

用法:
    python main.py                      启动托盘 + 搜索主窗口
    python main.py --tag <path1> ...    右键批量打标（单实例 TCP 聚合，极速冷启动）
    python main.py --sync <dir1> ...    命令行同步目录到索引库
    python main.py --cleanup            静默清理自启、右键菜单、快捷方式与托盘残留
"""

from __future__ import annotations

import os
import sys

from core.config import get_data_dir, get_install_dir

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


def _safe_stdout() -> None:
    """pythonw 下 stdout 可能为 None，避免 print 崩溃。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None and stream.encoding and stream.encoding.lower() != "utf-8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _db_path() -> str:
    return os.path.join(get_data_dir(), "docfinder.db")


def ensure_db_dir() -> None:
    try:
        os.makedirs(os.path.dirname(_db_path()), exist_ok=True)
    except OSError:
        pass


def _serve_tray(listener, show_requested, stopping, quit_requested=None):
    import socket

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
                    cmd = request.readline(8)
                    if cmd == b"show\n":
                        show_requested.set()
                        connection.sendall(b"ok\n")
                    elif cmd == b"quit\n":
                        if quit_requested is not None:
                            quit_requested.set()
                        connection.sendall(b"ok\n")
            except OSError:
                continue


def _signal_existing_tray():
    import socket

    try:
        with socket.create_connection(TRAY_ADDRESS, timeout=1) as connection:
            connection.sendall(b"show\n")
            connection.shutdown(socket.SHUT_WR)
            with connection.makefile("rb") as reply:
                return reply.readline(4) == b"ok\n"
    except OSError:
        return False


def cmd_tray() -> int:
    import socket
    import threading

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

            from ui import copy_text as copy

            messagebox.showerror(copy.STARTUP_ERROR_TITLE, copy.STARTUP_CONNECT_ERROR.format(error=exc))
            return 1

        listener.settimeout(0.3)
        show_requested, quit_requested, stopping = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )
        service = threading.Thread(
            target=_serve_tray,
            args=(listener, show_requested, stopping, quit_requested),
            daemon=True,
        )
        service.start()
        try:
            from ui.tray_app import run_tray_app

            run_tray_app(_db_path(), show_requested=show_requested, quit_requested=quit_requested)
        finally:
            stopping.set()
    return 0


def cmd_tag(paths: list[str]) -> int:
    from ui.tag_dialog import launch_batch_tag_dialog

    if not paths:
        print("--tag 需要至少一个文件或文件夹路径")
        return 2
    ensure_db_dir()
    launch_batch_tag_dialog(paths, _db_path())
    return 0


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
    ensure_db_dir()
    db = DocFinderDB(_db_path())
    try:
        result = sync_directories(db, valid)
    finally:
        db.close()
    print(
        f"同步完成：扫描 {result['scanned']}，更新位置 {result['updated']}，移除索引 {result['removed']}。"
        f"另发现 {result['new_documents']} 个未入库新文档，可在资料库管理入库。"
    )
    return 0


def cmd_cleanup() -> int:
    from core.system_cleanup import cleanup_system_integration

    cleanup_system_integration(get_install_dir())
    return 0


def build_parser():
    import argparse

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
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="静默清理自启动、右键菜单、快捷方式与托盘残留",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    _safe_stdout()
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Fast-path: --cleanup requires neither Tkinter nor database initialization.
    if raw_argv == ["--cleanup"]:
        return cmd_cleanup()

    # Fast-path: --tag skips argparse, tray, and heavy engine modules for sub-second startup.
    if raw_argv and raw_argv[0] == "--tag" and len(raw_argv) >= 2 and not any(
        token in ("-h", "--help") for token in raw_argv[1:]
    ):
        from ui.kit.dpi import init_dpi_awareness

        init_dpi_awareness()
        _set_app_user_model_id()
        return cmd_tag(raw_argv[1:])

    args = build_parser().parse_args(raw_argv)
    if args.cleanup:
        return cmd_cleanup()

    ensure_db_dir()
    from ui.kit.dpi import init_dpi_awareness

    init_dpi_awareness()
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

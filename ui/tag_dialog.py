"""右键批量打标弹窗（含 127.0.0.1:48921 单实例短时聚合）。

Windows 资源管理器在框选多个文件后右键时，会为每个文件分别启动一次进程。
本模块用本地 TCP 端口做 350ms 聚合：第一个进程监听并在窗口期内收集其余进程
送来的路径，去重后只弹出一个批量打标窗口；后续进程只负责投递路径后退出。
"""

from __future__ import annotations

import json
import os
import re
import socket
import time
from typing import Iterable, List, Optional

from core.config import get_app_dir
from ui.app_icon import apply_window_icon

AGGREGATE_HOST = "127.0.0.1"
AGGREGATE_PORT = 48921
AGGREGATE_WINDOW_MS = 350

_BG = "#F4F6FA"
_CARD = "#FFFFFF"
_BORDER = "#E3E7EE"
_TEXT = "#202430"
_MUTED = "#7A8296"
_ACCENT = "#2563EB"
_ACCENT_HOVER = "#1D4ED8"
_DANGER = "#C2410C"
_UI_FONT = ("Microsoft YaHei UI", 10)
_UI_FONT_SM = ("Microsoft YaHei UI", 9)
_TITLE_FONT = ("Microsoft YaHei UI", 12, "bold")


# --------------------------------------------------------------------------- #
# 路径与标签工具
# --------------------------------------------------------------------------- #
def _normalize_paths(paths: Iterable[str]) -> List[str]:
    """去引号、转绝对路径、按大小写不敏感去重。"""
    seen = set()
    result: List[str] = []
    for raw in paths or []:
        if raw is None:
            continue
        p = str(raw).strip().strip('"').strip("'")
        if not p:
            continue
        p = os.path.normpath(os.path.abspath(p))
        key = p.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(p)
    return result


def split_tags(text: str) -> List[str]:
    """把「空格 / 逗号 / 分号 / 顿号」分隔的输入拆成标签列表。"""
    parts = re.split(r"[,\uFF0C\u3001;\uFF1B、\s]+", text or "")
    tags: List[str] = []
    seen = set()
    for part in parts:
        tag = part.strip().strip("#").strip()
        if not tag:
            continue
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        tags.append(tag)
    return tags


# --------------------------------------------------------------------------- #
# 单实例聚合（TCP）
# --------------------------------------------------------------------------- #
def _try_listen() -> Optional[socket.socket]:
    """尝试独占监听聚合端口；失败说明已有实例在聚合。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # 不使用 SO_REUSEADDR：Windows 上它允许端口被重复绑定，会破坏单实例语义
        sock.bind((AGGREGATE_HOST, AGGREGATE_PORT))
        sock.listen(64)
        sock.settimeout(0.05)
        return sock
    except OSError:
        try:
            sock.close()
        except OSError:
            pass
        return None


def _send_paths(paths: List[str]) -> bool:
    """把本进程的路径投递给正在聚合的实例。"""
    payload = json.dumps({"paths": paths}, ensure_ascii=False).encode("utf-8")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(1.0)
    try:
        sock.connect((AGGREGATE_HOST, AGGREGATE_PORT))
        sock.sendall(payload)
        try:
            sock.shutdown(socket.SHUT_WR)
        except OSError:
            pass
        sock.recv(64)  # 等待对端确认/关闭，确保数据已落地
        return True
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass


def _read_payload(conn: socket.socket) -> List[str]:
    chunks: List[bytes] = []
    total = 0
    conn.settimeout(0.25)
    while True:
        try:
            data = conn.recv(4096)
        except socket.timeout:
            break
        except OSError:
            break
        if not data:
            break
        chunks.append(data)
        total += len(data)
        if total > 512 * 1024:
            break
    if not chunks:
        return []
    raw = b"".join(chunks).decode("utf-8", "replace")
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return [str(p) for p in data.get("paths") or []]
        if isinstance(data, list):
            return [str(p) for p in data]
    except ValueError:
        pass
    return [line for line in raw.splitlines() if line.strip()]


def _collect_paths(
    server: socket.socket,
    seed: List[str],
    window_ms: int,
    max_total_ms: int = 1800,
) -> List[str]:
    """在窗口期内持续接收其他进程投递的路径。

    基础窗口为 window_ms（默认 350ms）。一旦确实收到了同批兄弟进程的投递，
    就把截止时间顺延 window_ms（总时长不超过 max_total_ms），以抵御低配机器上
    pythonw 冷启动抖动；没有兄弟进程时仍然只等 350ms，单选右键不会变慢。
    """
    collected: List[str] = list(seed)
    start = time.monotonic()
    deadline = start + window_ms / 1000.0
    hard_deadline = start + max_total_ms / 1000.0
    while True:
        remain = min(deadline, hard_deadline) - time.monotonic()
        if remain <= 0:
            break
        try:
            server.settimeout(min(remain, 0.05))
            conn, _addr = server.accept()
        except socket.timeout:
            continue
        except OSError:
            break
        try:
            received = _read_payload(conn)
            collected.extend(received)
            try:
                conn.sendall(b"ok")
            except OSError:
                pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
        if received:
            deadline = min(time.monotonic() + window_ms / 1000.0, hard_deadline)
    return _normalize_paths(collected)


# --------------------------------------------------------------------------- #
# 弹窗
# --------------------------------------------------------------------------- #
def _load_history_tags(db_path: str, limit: int = 24) -> List[str]:
    try:
        from core.db import DocFinderDB

        db = DocFinderDB(db_path)
        rows = db.get_all_tags(limit=limit)
    except Exception:
        return []
    tags: List[str] = []
    for row in rows or []:
        if isinstance(row, (tuple, list)) and row:
            tags.append(str(row[0]))
        elif isinstance(row, str):
            tags.append(row)
    return tags


def _apply_tags(
    db_path: str, paths: List[str], add_tags: List[str], remove_tags: List[str]
) -> dict:
    """调用 db.batch_update_tags，返回 {"updated": int, "ads_failed": [path...]}。"""
    from core.db import DocFinderDB

    db = DocFinderDB(db_path=db_path)
    result = db.batch_update_tags(paths, add_tags, remove_tags if remove_tags else None)
    if not isinstance(result, dict):
        return {"updated": int(result or 0), "ads_failed": []}
    return {
        "updated": int(result.get("updated") or 0),
        "ads_failed": list(result.get("ads_failed") or []),
    }


def _load_existing_tags(db_path: str, paths: List[str]) -> dict:
    """读取所选文件已有标签：{path: {"manual": [...], "ai": [...]}}。"""
    from core.db import DocFinderDB

    db = DocFinderDB(db_path=db_path)
    return db.get_tags_for(paths) or {}


def _load_item_summary(db_path: str, path: str) -> str:
    """回显单个文件已入库的摘要；读取失败时返回空串。"""
    try:
        from core.db import DocFinderDB

        db = DocFinderDB(db_path=db_path)
        try:
            item = db.get_item(path)
        finally:
            db.close()
        return str((item or {}).get("summary") or "")
    except Exception:
        return ""


def _update_manual_summary(db_path: str, path: str, summary: str) -> bool:
    """只更新当前这一个文件的摘要，绝不连带相似文件。

    优先使用 db.update_manual_summary（若该版本已提供）；否则回退到
    db.upsert_item，并显式回填 manual_tags / ai_tags / ai_level 等字段。
    """
    from datetime import datetime, timezone

    from core.db import DocFinderDB
    from core.models import ItemMeta

    db = DocFinderDB(db_path=db_path)
    try:
        updater = getattr(db, "update_manual_summary", None)
        if callable(updater):
            try:
                # 兼容返回 None 的实现：只有明确返回 False 才视为失败
                return updater(path, summary) is not False
            except Exception:
                pass  # 方法存在但执行失败时回退到 upsert_item

        item = db.get_item(path)
        if item is not None:
            meta = ItemMeta(
                manual_tags=list(item.get("manual_tags") or []),
                ai_tags=list(item.get("ai_tags") or []),
                summary=summary,
                doc_date=item.get("doc_date") or "",
                doc_type=item.get("doc_type") or "",
                entities=list(item.get("entities") or []),
                updated_at=datetime.now(timezone.utc).isoformat(),
            )
            db.upsert_item(
                item["path"],
                meta,
                int(item.get("size") or 0),
                float(item.get("mtime") or 0.0),
                bool(item.get("is_dir")),
                ai_level=item.get("ai_level") or "none",
            )
            return True

        # 尚未入库：只针对当前路径建一条最小记录
        try:
            info = os.stat(path)
            size, mtime = info.st_size, info.st_mtime
        except OSError:
            size, mtime = 0, 0.0
        meta = ItemMeta(
            summary=summary,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        db.upsert_item(path, meta, size, mtime, False)
        return True
    finally:
        db.close()


def _show_tag_dialog(paths: List[str], db_path: str, master=None) -> None:
    """构建并显示批量打标窗口（master 为 None 时自建 root 并进入 mainloop）。"""
    import tkinter as tk
    from tkinter import ttk

    paths = _normalize_paths(paths)
    own_root = master is None
    win = tk.Tk() if own_root else tk.Toplevel(master)
    apply_window_icon(win)
    win.title("DocFinder · 查看/修改文件信息")
    win.configure(bg=_BG)
    win.resizable(False, False)

    names = [os.path.basename(p.rstrip("\\/")) or p for p in paths]
    head_count = len(paths)
    single_file = head_count == 1
    pending = []

    def _after(ms: int, func):
        """登记定时任务，窗口销毁时统一取消，避免残留 Tcl 回调报错。"""
        try:
            tid = win.after(ms, func)
            pending.append(tid)
            return tid
        except Exception:
            return None

    outer = tk.Frame(win, bg=_BG, padx=16, pady=14)
    outer.pack(fill="both", expand=True)

    # ---- 卡片：选中项目 ----
    card = tk.Frame(outer, bg=_CARD, highlightbackground=_BORDER, highlightthickness=1)
    card.pack(fill="x")

    tk.Label(
        card,
        text=f"已选中 {head_count} 个项目",
        font=_TITLE_FONT,
        bg=_CARD,
        fg=_TEXT,
        anchor="w",
    ).pack(fill="x", padx=14, pady=(12, 2))

    shown = names[:5]
    lines = [f"{i + 1}. {n}" for i, n in enumerate(shown)]
    if head_count > len(shown):
        lines.append(f"… 等 {head_count - len(shown)} 项")
    item_text = "\n".join(lines) if lines else "（未接收到路径）"
    tk.Label(
        card,
        text=item_text,
        font=_UI_FONT_SM,
        bg=_CARD,
        fg=_MUTED,
        anchor="w",
        justify="left",
    ).pack(fill="x", padx=16, pady=(0, 10))

    if paths:
        base = os.path.dirname(paths[0]) or paths[0]
        tk.Label(
            card,
            text=f"位置：{base}",
            font=_UI_FONT_SM,
            bg=_CARD,
            fg="#9AA2B1",
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 12))

    # ---- 当前已有标签（Bug 2：回显 + 点击 × 移除）----
    existing_head = tk.Label(
        outer,
        text="当前已有标签",
        font=_UI_FONT_SM,
        bg=_BG,
        fg=_MUTED,
        anchor="w",
    )
    existing_head.pack(fill="x", pady=(12, 2))

    existing_wrap = tk.Frame(outer, bg=_BG)
    existing_wrap.pack(fill="x")
    existing_hint = tk.Label(
        outer,
        text="",
        font=_UI_FONT_SM,
        bg=_BG,
        fg="#9AA2B1",
        anchor="w",
        justify="left",
    )

    # ---- 文件摘要（仅单选 1 个文件时可编辑）----
    original_summary = ""
    summary_text: Optional[tk.Text] = None
    if single_file:
        tk.Label(
            outer,
            text="文件摘要（可手动修改）",
            font=_UI_FONT_SM,
            bg=_BG,
            fg=_MUTED,
            anchor="w",
        ).pack(fill="x", pady=(12, 4))

        summary_box = tk.Frame(
            outer, bg=_CARD, highlightbackground=_BORDER, highlightthickness=1
        )
        summary_box.pack(fill="x")
        summary_text = tk.Text(
            summary_box,
            height=4,
            wrap="word",
            font=_UI_FONT,
            bg=_CARD,
            fg=_TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            insertbackground=_TEXT,
            padx=8,
            pady=6,
            undo=True,
        )
        summary_text.pack(fill="both", expand=True)

        original_summary = _load_item_summary(db_path, paths[0])
        if original_summary:
            summary_text.insert("1.0", original_summary)

    # ---- 输入区 ----
    tk.Label(
        outer,
        text="输入标签（空格或逗号分隔多个）",
        font=_UI_FONT_SM,
        bg=_BG,
        fg=_MUTED,
        anchor="w",
    ).pack(fill="x", pady=(12, 4))

    entry_var = tk.StringVar()
    entry = tk.Entry(
        outer,
        textvariable=entry_var,
        font=_UI_FONT,
        bg=_CARD,
        fg=_TEXT,
        relief="flat",
        highlightthickness=1,
        highlightbackground=_BORDER,
        highlightcolor=_ACCENT,
        insertbackground=_TEXT,
    )
    entry.pack(fill="x", ipady=6)

    # ---- 常用历史标签 ----
    history = _load_history_tags(db_path)
    if history:
        tk.Label(
            outer,
            text="常用标签",
            font=_UI_FONT_SM,
            bg=_BG,
            fg=_MUTED,
            anchor="w",
        ).pack(fill="x", pady=(12, 4))
        chip_wrap = tk.Frame(outer, bg=_BG)
        chip_wrap.pack(fill="x")
        for idx, tag in enumerate(history):
            chip = tk.Button(
                chip_wrap,
                text=tag,
                font=_UI_FONT_SM,
                bg="#EAF0FB",
                fg="#1F4FA8",
                activebackground="#D9E4F8",
                activeforeground="#1F4FA8",
                relief="flat",
                bd=0,
                padx=9,
                pady=3,
                cursor="hand2",
                command=lambda t=tag: _add_token(t),
            )
            chip.grid(row=idx // 4, column=idx % 4, padx=(0, 6), pady=3, sticky="w")
        chip_wrap.grid_columnconfigure(3, weight=1)

    def _add_token(tag: str) -> None:
        current = split_tags(entry_var.get())
        current.append(tag)
        entry_var.set(" ".join(current))
        entry.icursor("end")
        entry.focus_set()

    # ---- 状态与按钮 ----
    status_var = tk.StringVar(
        value=(
            "回车 = 保存标签与摘要 · 标签上的 × 可移除 · Esc 关闭"
            if single_file
            else "回车 = 保存标签 · 标签上的 × 可移除 · Esc 关闭"
        )
    )
    status = tk.Label(
        outer,
        textvariable=status_var,
        font=_UI_FONT_SM,
        bg=_BG,
        fg=_MUTED,
        anchor="w",
        justify="left",
    )
    status.pack(fill="x", pady=(12, 8))

    btn_row = tk.Frame(outer, bg=_BG)
    btn_row.pack(fill="x")

    def _set_status(text: str, error: bool = False, success: bool = False) -> None:
        status_var.set(text)
        if error:
            status.configure(fg=_DANGER)
        elif success:
            status.configure(fg="#15803D")
        else:
            status.configure(fg=_MUTED)

    def _save_message(updated: int, ads_failed: List[str]) -> str:
        """统一结果文案：「已保存 N 项」/「已保存 N 项（其中 M 项…已保存在数据库）」。"""
        if updated <= 0:
            return "没有文件被更新（文件可能已被移动或删除）"
        if ads_failed:
            return (
                f"已保存 {updated} 项（其中 {len(ads_failed)} 项不支持隐形标签，"
                "已保存在数据库）"
            )
        return f"已保存 {updated} 项"

    def _refit() -> None:
        """已有标签区高度会变化，重新适应窗口尺寸但保持位置不跳。"""
        try:
            win.update_idletasks()
            w = max(520, win.winfo_reqwidth())
            h = win.winfo_reqheight()
            win.geometry(f"{w}x{h}+{max(0, win.winfo_x())}+{max(0, win.winfo_y())}")
        except Exception:
            pass

    def _chip_flow(parent):
        """简易流式布局：返回 add(factory, width)，自动按宽度换行。"""
        state = {"row": None, "used": 0}

        def add(factory, width: int):
            row = state["row"]
            if row is None or state["used"] + width > 470:
                row = tk.Frame(parent, bg=_BG)
                row.pack(fill="x")
                state["row"] = row
                state["used"] = 0
            chip = factory(row)
            chip.pack(side="left", padx=(0, 6), pady=3)
            state["used"] += width + 6
            return chip

        return add

    def _text_width(text: str) -> int:
        return sum(13 if ord(ch) > 127 else 7 for ch in text) + 30

    def _render_existing() -> None:
        for child in list(existing_wrap.winfo_children()):
            child.destroy()
        existing_hint.pack_forget()
        try:
            tag_map = _load_existing_tags(db_path, paths)
        except Exception as exc:
            existing_hint.configure(text=f"读取已有标签失败：{exc}", fg=_DANGER)
            existing_hint.pack(fill="x", pady=(2, 0))
            return

        manual_counts: dict = {}
        manual_spelling: dict = {}
        ai_counts: dict = {}
        ai_spelling: dict = {}
        for info in tag_map.values():
            for tag in info.get("manual") or []:
                tag = str(tag)
                key = tag.casefold()
                manual_spelling.setdefault(key, tag)
                manual_counts[key] = manual_counts.get(key, 0) + 1
            for tag in info.get("ai") or []:
                tag = str(tag)
                key = tag.casefold()
                if key in manual_spelling:
                    continue  # 手动标签优先，避免重复展示
                ai_spelling.setdefault(key, tag)
                ai_counts[key] = ai_counts.get(key, 0) + 1

        total = head_count
        multi = len(paths) > 1
        add_manual = _chip_flow(existing_wrap)
        add_ai = _chip_flow(existing_wrap)

        def _remove(tag: str) -> None:
            try:
                result = _apply_tags(db_path, paths, [], [tag])
            except Exception as exc:
                _set_status(f"移除失败：{exc}", error=True)
                return
            updated = result["updated"]
            ads_failed = result["ads_failed"]
            message = f"已移除标签「{tag}」，影响 {updated} 项"
            if ads_failed:
                message += (
                    f"（其中 {len(ads_failed)} 项不支持隐形标签，已保存在数据库）"
                )
            _set_status(message, success=updated > 0)
            _render_existing()
            _refit()

        manual_keys = sorted(manual_counts, key=lambda k: (-manual_counts[k], k))
        for key in manual_keys:
            tag = manual_spelling[key]
            suffix = f" {manual_counts[key]}/{total}" if multi else ""
            text = f"{tag}{suffix}  ×"
            chip = add_manual(
                lambda row, t=tag, txt=text: tk.Button(
                    row,
                    text=txt,
                    font=_UI_FONT_SM,
                    bg="#E8EEF9",
                    fg="#1F3F7A",
                    activebackground="#D6E2F5",
                    activeforeground="#1F3F7A",
                    relief="flat",
                    bd=0,
                    padx=8,
                    pady=3,
                    cursor="hand2",
                    command=lambda t=t: _remove(t),
                ),
                _text_width(text),
            )
            chip.bind("<Enter>", lambda _e, w=chip: w.configure(bg="#FBE3DE"))
            chip.bind("<Leave>", lambda _e, w=chip: w.configure(bg="#E8EEF9"))

        ai_keys = sorted(ai_counts, key=lambda k: (-ai_counts[k], k))
        for key in ai_keys:
            tag = ai_spelling[key]
            suffix = f" {ai_counts[key]}/{total}" if multi else ""
            text = f"{tag}{suffix} · AI"
            add_ai(
                lambda row, txt=text: tk.Label(
                    row,
                    text=txt,
                    font=_UI_FONT_SM,
                    bg="#EDEFF4",
                    fg="#8A92A3",
                    padx=8,
                    pady=3,
                ),
                _text_width(text),
            )

        if not manual_keys and not ai_keys:
            tip = "该文件暂无标签，可在下方输入框添加。" if not multi else "所选文件暂无标签。"
            existing_hint.configure(text=tip, fg="#9AA2B1")
            existing_hint.pack(fill="x", pady=(2, 0))
            return

        if multi:
            existing_hint.configure(
                text="蓝色 = 手动标签（点击 × 移除，n/总数 表示带有该标签的文件数）；灰色 = AI 标签（只读）",
                fg="#9AA2B1",
            )
            existing_hint.pack(fill="x", pady=(2, 0))
        elif ai_keys:
            existing_hint.configure(text="灰色为 AI 标签，只读；蓝色手动标签可点击 × 移除。", fg="#9AA2B1")
            existing_hint.pack(fill="x", pady=(2, 0))

    def _summary_value() -> str:
        if summary_text is None:
            return ""
        try:
            return summary_text.get("1.0", "end-1c")
        except Exception:
            return ""

    def _summary_changed() -> bool:
        return single_file and _summary_value().strip() != original_summary.strip()

    def _save_summary() -> bool:
        nonlocal original_summary
        text = _summary_value().strip()
        try:
            ok = _update_manual_summary(db_path, paths[0], text)
        except Exception as exc:
            _set_status(f"摘要保存失败：{exc}", error=True)
            return False
        if ok:
            original_summary = text
            return True
        _set_status("摘要保存失败：文件可能已被移动或删除", error=True)
        return False

    def _apply(mode: str) -> None:
        tags = split_tags(entry_var.get())
        summary_dirty = mode == "add" and _summary_changed()
        if not tags and not summary_dirty:
            if single_file and mode == "add":
                _set_status("请输入标签，或修改摘要后点击保存", error=True)
            else:
                _set_status("请先输入标签", error=True)
            entry.focus_set()
            return

        updated = 0
        ads_failed: List[str] = []
        if tags:
            try:
                result = _apply_tags(
                    db_path,
                    paths,
                    tags if mode == "add" else [],
                    [] if mode == "add" else tags,
                )
            except Exception as exc:  # 数据库未就绪时给出可读提示
                _set_status(f"保存失败：{exc}", error=True)
                return
            updated = result["updated"]
            ads_failed = result["ads_failed"]

        summary_saved = False
        summary_error = False
        if summary_dirty:
            summary_saved = _save_summary()
            summary_error = not summary_saved

        parts: List[str] = []
        if tags:
            part = _save_message(updated, ads_failed)
            if mode == "add" and updated > 0:
                part += f"：{'、'.join(tags)}"
            parts.append(part)
        if summary_saved:
            parts.append("摘要已更新")
        elif summary_error:
            parts.append("摘要未保存")
        message = "；".join(parts) or "没有需要保存的修改"

        success = updated > 0 or summary_saved
        _set_status(message, error=not success, success=success)

        if success:
            if mode == "add" and tags:
                entry_var.set("")
            cancel_btn.configure(text="关闭")
            _render_existing()
            _refit()
            entry.focus_set()

    def _close() -> None:
        for tid in list(pending):
            try:
                win.after_cancel(tid)
            except Exception:
                pass
        pending.clear()
        try:
            win.destroy()
        except Exception:
            pass

    def _make_button(text: str, bg: str, fg: str, hover: str, cmd) -> tk.Button:
        btn = tk.Button(
            btn_row,
            text=text,
            font=_UI_FONT,
            bg=bg,
            fg=fg,
            activebackground=hover,
            activeforeground=fg,
            relief="flat",
            bd=0,
            padx=16,
            pady=7,
            cursor="hand2",
            command=cmd,
        )
        btn.bind("<Enter>", lambda _e: btn.configure(bg=hover))
        btn.bind("<Leave>", lambda _e: btn.configure(bg=bg))
        return btn

    cancel_btn = _make_button("取消", "#EEF1F6", _MUTED, "#E2E7F0", _close)
    cancel_btn.pack(side="right", padx=(8, 0))
    add_btn = _make_button("追加标签", _ACCENT, "#FFFFFF", _ACCENT_HOVER, lambda: _apply("add"))
    add_btn.pack(side="right", padx=(8, 0))
    remove_btn = _make_button("移除标签", "#FBEFE9", "#9A3412", "#F6E0D5", lambda: _apply("remove"))
    remove_btn.pack(side="right")

    entry.bind("<Return>", lambda _e: _apply("add"))
    entry.bind("<KP_Enter>", lambda _e: _apply("add"))
    win.bind("<Escape>", lambda _e: _close())

    _render_existing()

    try:
        win.update_idletasks()
        w = max(520, win.winfo_reqwidth())
        h = win.winfo_reqheight()
        sw = win.winfo_screenwidth()
        sh = win.winfo_screenheight()
        x = int((sw - w) / 2)
        y = int((sh - h) / 2.4)
        win.geometry(f"{w}x{h}+{max(0, x)}+{max(0, y)}")
        win.attributes("-topmost", True)
        _after(700, lambda: _drop_topmost(win))
        win.lift()
        win.focus_force()
        entry.focus_set()
    except Exception:
        pass

    if own_root:
        win.mainloop()
    else:
        win.wait_window()


def _drop_topmost(win) -> None:
    try:
        if win.winfo_exists():
            win.attributes("-topmost", False)
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# 对外接口
# --------------------------------------------------------------------------- #
def launch_batch_tag_dialog(paths: List[str], db_path: str | None = None) -> List[str]:
    """右键批量打标入口：单实例聚合后只弹出一个窗口。

    返回最终参与打标的路径列表（供 main.py 调试/日志使用）。
    """
    db_path = db_path or _default_db_path()
    seed = _normalize_paths(paths)

    server = _try_listen()
    if server is None:
        # 已有实例在聚合：投递路径后立即退出
        if seed and _send_paths(seed):
            return []
        # 端口被占但投递失败（例如上一个窗口已关闭）→ 自己单独开窗
        if seed:
            _show_tag_dialog(seed, db_path)
        return seed

    try:
        merged = _collect_paths(server, seed, AGGREGATE_WINDOW_MS)
    finally:
        try:
            server.close()
        except OSError:
            pass

    if not merged:
        return []
    _show_tag_dialog(merged, db_path)
    return merged


def show_tag_dialog(paths: List[str], db_path: str | None = None, master=None) -> None:
    """不聚合、直接在指定父窗口内弹出打标窗（供托盘界面「编辑标签」使用）。"""
    _show_tag_dialog(_normalize_paths(paths), db_path or _default_db_path(), master=master)


def _default_db_path() -> str:
    return os.path.join(get_app_dir(), "data", "docfinder.db")


if __name__ == "__main__":  # 便于快速手测
    import sys

    print(launch_batch_tag_dialog(sys.argv[1:]))

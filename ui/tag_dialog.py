"""单文件与批量打标窗（手册 4.5：暂存 → 保存模型 + 127.0.0.1:48921 单实例聚合）。

本模块顶层故意不导入 tkinter / ui.kit / core.db：
- 右键多选触发的后续进程只需投递路径后立即退出，零 Tk 启动开销；
- 首个聚合进程完成聚合后才按需加载 Tk 与 ui/kit 组件，实现 `--tag` 极速冷启动。
"""

from __future__ import annotations

import json
import os
import re
import socket
import time
from typing import Iterable, List, Optional

from core.config import get_data_dir

AGGREGATE_HOST = "127.0.0.1"
AGGREGATE_PORT = 48921
AGGREGATE_WINDOW_MS = 350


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
# 暂存 → 保存纯逻辑状态机（零 Tk 依赖，可独立单测）
# --------------------------------------------------------------------------- #
class TagStagingState:
    """Manages staged tag additions, removals, batch fill-alls, and summary edits."""

    def __init__(
        self,
        total_files: int,
        manual_counts: dict[str, int] | None = None,
        manual_spelling: dict[str, str] | None = None,
        original_summary: str = "",
        *,
        summary_editable: bool = True,
    ) -> None:
        self.total_files = max(1, int(total_files))
        self.multi = self.total_files > 1
        self.manual_counts: dict[str, int] = dict(manual_counts or {})
        self.manual_spelling: dict[str, str] = dict(manual_spelling or {})
        self.original_summary = (original_summary or "").strip()
        self.current_summary = self.original_summary
        self.summary_editable = bool(summary_editable) and not self.multi

        self.pending_add: dict[str, str] = {}   # casefold -> display spelling
        self.pending_remove: set[str] = set()   # casefold keys of existing manual tags
        self.pending_fill: set[str] = set()     # casefold keys of partial manual tags (multi only)
        self.include_copies: bool = False
        self.copy_count: int = 0

    def stage_add(self, tags: Iterable[str]) -> list[str]:
        """Stage one or more tags for addition (never writes to DB)."""
        added: list[str] = []
        for raw in tags:
            tag = str(raw).strip()
            if not tag:
                continue
            key = tag.casefold()
            if key in self.pending_remove:
                self.pending_remove.discard(key)
                added.append(self.manual_spelling.get(key, tag))
                continue
            existing_count = self.manual_counts.get(key, 0)
            if existing_count >= self.total_files:
                continue
            if existing_count > 0 and self.multi:
                if key not in self.pending_fill:
                    self.pending_fill.add(key)
                    added.append(self.manual_spelling.get(key, tag))
                continue
            if key not in self.pending_add:
                self.pending_add[key] = tag
                added.append(tag)
        return added

    def unstage_add(self, tag: str) -> None:
        self.pending_add.pop(tag.casefold(), None)

    def toggle_remove(self, tag: str) -> bool:
        """Toggle staged removal for an existing manual tag; returns True if now marked removed."""
        key = tag.casefold()
        if key not in self.manual_counts:
            return False
        if key in self.pending_remove:
            self.pending_remove.discard(key)
            return False
        self.pending_fill.discard(key)
        self.pending_remove.add(key)
        return True

    def toggle_fill_all(self, tag: str) -> bool:
        """Batch mode: toggle filling a partially covered tag to all selected files."""
        key = tag.casefold()
        count = self.manual_counts.get(key, 0)
        if not self.multi or not (0 < count < self.total_files):
            return False
        if key in self.pending_fill:
            self.pending_fill.discard(key)
            return False
        self.pending_remove.discard(key)
        self.pending_fill.add(key)
        return True

    def set_summary(self, text: str) -> None:
        if self.summary_editable:
            self.current_summary = (text or "").strip()

    @property
    def summary_changed(self) -> bool:
        return self.summary_editable and self.current_summary != self.original_summary

    def has_changes(self) -> bool:
        return bool(
            self.pending_add
            or self.pending_remove
            or self.pending_fill
            or self.summary_changed
        )

    def commit_plan(self) -> tuple[list[str], list[str], bool, str]:
        """Return ``(add_tags, remove_tags, summary_changed, new_summary)``."""
        add_tags = list(self.pending_add.values()) + [
            self.manual_spelling[k] for k in sorted(self.pending_fill) if k in self.manual_spelling
        ]
        remove_tags = [
            self.manual_spelling[k] for k in sorted(self.pending_remove) if k in self.manual_spelling
        ]
        return add_tags, remove_tags, self.summary_changed, self.current_summary

    def preview_text(self) -> str:
        from ui import copy_text as copy

        if not self.has_changes():
            return copy.TAG_NO_PENDING_HINT_BATCH if self.multi else copy.TAG_NO_PENDING_HINT_SINGLE

        if not self.multi:
            parts: list[str] = []
            if self.pending_add:
                parts.append(copy.TAG_MOD_ADD_FMT.format(count=len(self.pending_add)))
            if self.pending_remove:
                parts.append(copy.TAG_MOD_REMOVE_FMT.format(count=len(self.pending_remove)))
            if self.summary_changed:
                parts.append(copy.TAG_MOD_SUMMARY)
            return copy.TAG_SINGLE_MODIFIED_PREFIX + "，".join(parts)

        clauses: list[str] = []
        if self.pending_add:
            tags_str = "、".join(self.pending_add.values())
            clauses.append(copy.TAG_BATCH_WILL_ADD_FMT.format(count=self.total_files, tags=tags_str))
        if self.pending_fill:
            tags_str = "、".join(self.manual_spelling[k] for k in sorted(self.pending_fill) if k in self.manual_spelling)
            clauses.append(copy.TAG_BATCH_WILL_FILL_FMT.format(tags=tags_str))
        if self.pending_remove:
            tags_str = "、".join(self.manual_spelling[k] for k in sorted(self.pending_remove) if k in self.manual_spelling)
            clauses.append(copy.TAG_BATCH_WILL_REMOVE_FMT.format(tags=tags_str))
        text = copy.TAG_BATCH_WILL_PREFIX + "；".join(clauses)
        if self.include_copies and self.copy_count > 0:
            text += copy.TAG_BATCH_WILL_COPIES_FMT.format(count=self.copy_count)
        return text


# --------------------------------------------------------------------------- #
# 单实例聚合（TCP）
# --------------------------------------------------------------------------- #
def _try_listen() -> Optional[socket.socket]:
    """尝试独占监听聚合端口；失败说明已有实例在聚合。"""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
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
        sock.recv(64)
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
        except (socket.timeout, OSError):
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
    """在窗口期内持续接收其他进程投递的路径。"""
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
# 数据库读写辅助（按需延迟导入 core.db）
# --------------------------------------------------------------------------- #
def _load_history_tags(db_path: str, limit: int = 18) -> List[str]:
    try:
        from core.db import DocFinderDB

        db = DocFinderDB(db_path)
        try:
            rows = db.get_all_tags(limit=limit)
        finally:
            db.close()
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
    try:
        result = db.batch_update_tags(paths, add_tags, remove_tags if remove_tags else None)
    finally:
        db.close()
    if not isinstance(result, dict):
        return {"updated": int(result or 0), "ads_failed": []}
    return {
        "updated": int(result.get("updated") or 0),
        "ads_failed": list(result.get("ads_failed") or []),
        "failed": list(result.get("failed") or []),
    }


def _load_existing_tags(db_path: str, paths: List[str]) -> dict:
    """读取所选文件已有标签：{path: {"manual": [...], "ai": [...]}}。"""
    from core.db import DocFinderDB

    db = DocFinderDB(db_path=db_path)
    try:
        return db.get_tags_for(paths) or {}
    finally:
        db.close()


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


def _load_duplicate_copy_paths(db_path: str, paths: List[str]) -> List[str]:
    """查找选中文件之外的同内容副本路径（仅在批量模式展示复选框）。"""
    if len(paths) <= 1:
        return []
    try:
        from core.db import DocFinderDB

        selected_keys = {os.path.normpath(os.path.abspath(p)).casefold() for p in paths}
        copy_paths: list[str] = []
        seen = set(selected_keys)
        db = DocFinderDB(db_path=db_path)
        try:
            for p in paths:
                item = db.get_item(p)
                chash = (item or {}).get("content_hash")
                if not chash:
                    continue
                for dup in db.get_duplicates(chash, exclude_path=p) or []:
                    dp = str(dup.get("path") or "")
                    if not dp:
                        continue
                    key = os.path.normpath(os.path.abspath(dp)).casefold()
                    if key not in seen:
                        seen.add(key)
                        copy_paths.append(dp)
        finally:
            db.close()
        return copy_paths
    except Exception:
        return []


def _update_manual_summary(db_path: str, path: str, summary: str, *, on_ads_failure=None) -> bool:
    """Update just the selected file, allowing an existing file to be indexed."""
    from datetime import datetime, timezone

    from core.ads_meta import read_meta
    from core.db import DocFinderDB
    from core.models import ItemMeta

    db = DocFinderDB(db_path)
    try:
        if not os.path.isfile(path):
            return False
        if db.get_item(path) is None:
            db.upsert_item(
                path,
                read_meta(path) or ItemMeta(updated_at=datetime.now(timezone.utc).isoformat()),
            )
        return db.update_manual_summary(path, summary, on_ads_failure=on_ads_failure)
    finally:
        db.close()


# --------------------------------------------------------------------------- #
# V3 打标窗（手册 4.5：严格复用 ui/kit 与 ui/theme，零硬编码 Hex）
# --------------------------------------------------------------------------- #
def _type_badge_for_path(path: str) -> tuple[str, str]:
    ext = os.path.splitext(path)[1].lower()
    if ext in (".doc", ".docx"):
        return "W", "word"
    if ext in (".xls", ".xlsx", ".csv"):
        return "X", "excel"
    if ext in (".ppt", ".pptx"):
        return "P", "ppt"
    if ext == ".pdf":
        return "PDF", "pdf"
    return "F", "other"


def _show_tag_dialog(
    paths: List[str],
    db_path: str,
    master=None,
    *,
    is_reading: bool = False,
) -> None:
    """构建并显示 V3 打标窗口（单文件 / 批量统一采用暂存 → 保存模型）。"""
    import tkinter as tk
    from tkinter import font as tkfont, ttk

    from ui import copy_text as copy
    from ui.app_icon import apply_window_icon
    from ui.kit.dialogs import DfConfirmSheet
    from ui.kit.dpi import center_window, init_dpi_awareness, sync_scale
    from ui.kit.scroll import DfScrollFrame
    from ui.kit.style import apply_v3_style
    from ui.kit.widgets import DfBadge, DfButton, DfCard, DfChip
    from ui.theme import COLORS as C, RADIUS, S, SPACE, STATUS_PILLS, font_tuple

    paths = _normalize_paths(paths)
    own_root = master is None
    if own_root:
        init_dpi_awareness()
    win = tk.Tk() if own_root else tk.Toplevel(master)
    win.withdraw()
    if own_root:
        sync_scale(win)
        apply_v3_style(win)
    apply_window_icon(win)

    head_count = len(paths)
    single_file = head_count == 1
    names = [os.path.basename(p.rstrip("\\/")) or p for p in paths]
    win.title(
        copy.TAG_SINGLE_TITLE
        if single_file
        else copy.TAG_BATCH_TITLE_FMT.format(count=head_count)
    )
    win.configure(bg=C["bg.page"])
    win.resizable(False, False)

    # 读取已有标签、摘要、常用标签与同内容副本
    manual_counts: dict[str, int] = {}
    manual_spelling: dict[str, str] = {}
    ai_counts: dict[str, int] = {}
    ai_spelling: dict[str, str] = {}
    load_error = ""
    try:
        tag_map = _load_existing_tags(db_path, paths)
    except Exception as exc:
        tag_map = {}
        load_error = copy.TAG_LOAD_ERROR.format(exc=exc)

    for info in tag_map.values():
        for tag in info.get("manual") or []:
            tag_s = str(tag).strip()
            if not tag_s:
                continue
            key = tag_s.casefold()
            manual_spelling.setdefault(key, tag_s)
            manual_counts[key] = manual_counts.get(key, 0) + 1
        for tag in info.get("ai") or []:
            tag_s = str(tag).strip()
            if not tag_s:
                continue
            key = tag_s.casefold()
            if key in manual_spelling:
                continue
            ai_spelling.setdefault(key, tag_s)
            ai_counts[key] = ai_counts.get(key, 0) + 1

    original_summary = _load_item_summary(db_path, paths[0]) if single_file and paths else ""
    duplicate_copies = _load_duplicate_copy_paths(db_path, paths) if not single_file else []
    history_tags = _load_history_tags(db_path, limit=16)

    state = TagStagingState(
        total_files=max(1, head_count),
        manual_counts=manual_counts,
        manual_spelling=manual_spelling,
        original_summary=original_summary,
        summary_editable=single_file and not is_reading,
    )
    state.copy_count = len(duplicate_copies)

    pending_jobs: list[str] = []

    def _after(ms: int, func):
        try:
            tid = win.after(ms, func)
            pending_jobs.append(tid)
            return tid
        except Exception:
            return None

    # 主容器（底部固定按钮行 + 上方主体）
    footer = tk.Frame(win, bg=C["bg.page"], bd=0)
    footer.pack(side="bottom", fill="x", padx=S(SPACE["xl"]), pady=(S(SPACE["s"]), S(SPACE["l"])))

    status_var = tk.StringVar(value=state.preview_text())
    status_label = tk.Label(
        footer,
        textvariable=status_var,
        font=font_tuple("caption"),
        bg=C["bg.page"],
        fg=C["text.secondary"],
        anchor="w",
        justify="left",
        wraplength=S(480),
        bd=0,
    )
    status_label.pack(fill="x", pady=(0, S(SPACE["s"])))

    btn_row = tk.Frame(footer, bg=C["bg.page"], bd=0)
    btn_row.pack(fill="x")

    scroll = DfScrollFrame(win)
    scroll.configure(bg=C["bg.page"])
    scroll.canvas.configure(bg=C["bg.page"])
    scroll.content.configure(bg=C["bg.page"])
    scroll.pack(fill="both", expand=True, padx=S(SPACE["xl"]), pady=(S(SPACE["l"]), 0))
    outer = scroll.content

    # ---- 1. 顶部文件头 ----
    if single_file and paths:
        header_card = DfCard(outer, padx=S(SPACE["m"]), pady=S(SPACE["m"]))
        header_card.pack(fill="x", pady=(0, S(SPACE["m"])))
        row = tk.Frame(header_card, bg=C["bg.surface"], bd=0)
        row.pack(fill="x")
        _badge_txt, badge_key = _type_badge_for_path(paths[0])
        try:
            DfBadge(row, badge_key).pack(side="left", anchor="n", padx=(0, S(SPACE["s"])))
        except Exception:
            tk.Label(
                row,
                text=_badge_txt,
                font=font_tuple("caption"),
                bg=C["primary.soft"],
                fg=C["primary.pressed"],
                padx=S(6),
                pady=S(2),
                bd=0,
            ).pack(side="left", anchor="n", padx=(0, S(SPACE["s"])))
        info_col = tk.Frame(row, bg=C["bg.surface"], bd=0)
        info_col.pack(side="left", fill="x", expand=True)
        tk.Label(
            info_col,
            text=names[0],
            font=font_tuple("bodyStrong"),
            bg=C["bg.surface"],
            fg=C["text.primary"],
            anchor="w",
            justify="left",
            wraplength=S(410),
            bd=0,
        ).pack(fill="x")
        tk.Label(
            info_col,
            text=os.path.dirname(paths[0]) or paths[0],
            font=font_tuple("caption"),
            bg=C["bg.surface"],
            fg=C["text.secondary"],
            anchor="w",
            justify="left",
            wraplength=S(410),
            bd=0,
        ).pack(fill="x", pady=(S(2), 0))
    else:
        batch_open = {"value": False}
        header_card = DfCard(outer, padx=S(SPACE["s"]), pady=S(SPACE["s"]))
        header_card.pack(fill="x", pady=(0, S(SPACE["m"])))
        file_list_box = tk.Frame(header_card, bg=C["bg.surface"], bd=0)

        def _toggle_batch_files() -> None:
            batch_open["value"] = not batch_open["value"]
            if batch_open["value"]:
                toggle_btn.set_text(copy.TAG_BATCH_FILES_OPEN_FMT.format(count=head_count))
                file_list_box.pack(fill="x", pady=(S(SPACE["xs"]), 0))
            else:
                toggle_btn.set_text(copy.TAG_BATCH_FILES_TOGGLE_FMT.format(count=head_count))
                file_list_box.pack_forget()

        toggle_btn = DfButton(
            header_card,
            copy.TAG_BATCH_FILES_TOGGLE_FMT.format(count=head_count),
            _toggle_batch_files,
            variant="link",
            size="sm",
            background=C["bg.surface"],
        )
        toggle_btn.pack(anchor="w")

        shown = names[:12]
        lines = [f"{idx + 1}. {n}" for idx, n in enumerate(shown)]
        if head_count > len(shown):
            lines.append(copy.TAG_MORE_ITEMS.format(count=head_count - len(shown)))
        tk.Label(
            file_list_box,
            text="\n".join(lines) if lines else copy.TAG_NO_PATHS,
            font=font_tuple("caption"),
            bg=C["bg.surface"],
            fg=C["text.secondary"],
            anchor="w",
            justify="left",
            bd=0,
        ).pack(fill="x", padx=S(SPACE["s"]), pady=(0, S(SPACE["xs"])))

    # ---- 分隔标题辅助 ----
    def _section_header(title: str) -> None:
        sec = tk.Frame(outer, bg=C["bg.page"], bd=0)
        sec.pack(fill="x", pady=(S(SPACE["m"]), S(SPACE["xs"])))
        tk.Label(
            sec,
            text=title,
            font=font_tuple("bodyStrong"),
            bg=C["bg.page"],
            fg=C["text.primary"],
            anchor="w",
            bd=0,
        ).pack(side="left")

    # ---- 流式胶囊辅助 ----
    def _make_flow(parent: tk.Widget, max_width: int = 468):
        box_state = {"row": None, "used": 0}
        cap_font = tkfont.Font(root=win, font=font_tuple("caption"))

        def add_widget(factory, text_for_width: str, extra_px: int = 26):
            width = cap_font.measure(text_for_width) + S(extra_px)
            limit = S(max_width)
            row = box_state["row"]
            if row is None or (box_state["used"] > 0 and box_state["used"] + width > limit):
                row = tk.Frame(parent, bg=C["bg.page"], bd=0)
                row.pack(fill="x", pady=(0, S(4)))
                box_state["row"] = row
                box_state["used"] = 0
            widget = factory(row)
            widget.pack(side="left", padx=(0, S(6)))
            box_state["used"] += width + S(6)
            return widget

        return add_widget

    def _dashed_chip(parent: tk.Widget, text: str, command) -> tk.Canvas:
        """Canvas pill with a true dashed border for staged-to-add tags."""
        cap_font = tkfont.Font(root=win, font=font_tuple("caption"))
        w = cap_font.measure(text) + S(20)
        h = S(24)
        canvas = tk.Canvas(
            parent,
            width=w,
            height=h,
            bd=0,
            highlightthickness=0,
            bg=C["bg.page"],
            cursor="hand2",
        )
        canvas.create_rectangle(
            S(1),
            S(1),
            w - S(2),
            h - S(2),
            fill=C["primary.soft"],
            outline=C["primary"],
            width=S(1),
            dash=(4, 2),
        )
        canvas.create_text(
            w // 2,
            h // 2,
            text=text,
            fill=C["primary.pressed"],
            font=font_tuple("caption"),
        )
        canvas.bind("<ButtonRelease-1>", lambda _e: command())
        return canvas

    def _manual_chip(
        parent: tk.Widget,
        text: str,
        *,
        removed: bool = False,
        command=None,
    ) -> tk.Canvas:
        """Clickable chip for existing manual tags (solid blue; strikethrough danger when staged for removal)."""
        base_font = font_tuple("caption")
        font_obj = tkfont.Font(root=win, font=base_font)
        if removed:
            font_obj.configure(overstrike=True)
        w = font_obj.measure(text) + S(18)
        h = S(24)
        bg_color = C["danger.soft"] if removed else C["primary.soft"]
        fg_color = STATUS_PILLS["danger"]["fg"] if removed else C["primary.pressed"]
        edge_color = C["danger.solid"] if removed else C["border.default"]
        canvas = tk.Canvas(
            parent,
            width=w,
            height=h,
            bd=0,
            highlightthickness=0,
            bg=C["bg.page"],
            cursor="hand2",
        )
        rect_id = canvas.create_rectangle(
            S(1),
            S(1),
            w - S(2),
            h - S(2),
            fill=bg_color,
            outline=edge_color,
            width=S(1),
        )
        canvas.create_text(w // 2, h // 2, text=text, fill=fg_color, font=font_obj)
        if command is not None:
            canvas.bind("<ButtonRelease-1>", lambda _e: command())
            canvas.bind(
                "<Enter>",
                lambda _e: canvas.itemconfigure(
                    rect_id, fill=C["danger.soft"] if not removed else C["bg.hover"]
                ),
            )
            canvas.bind("<Leave>", lambda _e: canvas.itemconfigure(rect_id, fill=bg_color))
        return canvas

    # ---- 2. 我的标签区 ----
    _section_header(copy.TAG_SECTION_MINE_BATCH if not single_file else copy.TAG_SECTION_MINE)
    mine_wrap = tk.Frame(outer, bg=C["bg.page"], bd=0)
    mine_wrap.pack(fill="x")

    # ---- 3. 标签输入框 + 添加按钮 ----
    input_row = tk.Frame(outer, bg=C["bg.page"], bd=0)
    input_row.pack(fill="x", pady=(S(SPACE["s"]), 0))
    entry_var = tk.StringVar()
    entry = ttk.Entry(input_row, textvariable=entry_var, style="Df.TEntry")
    entry.pack(side="left", fill="x", expand=True, padx=(0, S(SPACE["s"])))

    def _stage_from_entry(_event=None) -> str:
        tags = split_tags(entry_var.get())
        if tags:
            state.stage_add(tags)
            entry_var.set("")
            _render_mine()
            _sync_footer()
        entry.focus_set()
        return "break"

    add_btn = DfButton(
        input_row,
        copy.TAG_ADD_BTN,
        _stage_from_entry,
        variant="secondary",
        size="sm",
        background=C["bg.page"],
    )
    add_btn.pack(side="right")

    # ---- 4. 常用历史标签（仅填入输入框，不自动变胶囊/不提交）----
    if history_tags:
        common_row = tk.Frame(outer, bg=C["bg.page"], bd=0)
        common_row.pack(fill="x", pady=(S(SPACE["s"]), 0))
        tk.Label(
            common_row,
            text=copy.TAG_COMMON_PREFIX,
            font=font_tuple("caption"),
            bg=C["bg.page"],
            fg=C["text.secondary"],
            anchor="w",
            bd=0,
        ).pack(anchor="w", pady=(0, S(2)))
        common_wrap = tk.Frame(common_row, bg=C["bg.page"], bd=0)
        common_wrap.pack(fill="x")
        add_common = _make_flow(common_wrap)

        def _append_to_input(tag: str) -> None:
            current = entry_var.get().strip()
            existing = split_tags(current)
            if tag.casefold() not in {t.casefold() for t in existing}:
                entry_var.set(f"{current} {tag}".strip() if current else tag)
            entry.icursor("end")
            entry.focus_set()

        for tag in history_tags:
            add_common(
                lambda r, t=tag: DfButton(
                    r,
                    t,
                    lambda t=t: _append_to_input(t),
                    variant="secondary",
                    size="sm",
                    background=C["bg.page"],
                ),
                tag,
                extra_px=20,
            )

        tk.Label(
            outer,
            text=copy.TAG_COMMON_HINT,
            font=font_tuple("caption"),
            bg=C["bg.page"],
            fg=C["text.tertiary"],
            anchor="w",
            bd=0,
        ).pack(fill="x", pady=(S(2), 0))

    # ---- 5. AI 标签区（只读，无 ×）----
    _section_header(copy.TAG_SECTION_AI_BATCH if not single_file else copy.TAG_SECTION_AI)
    ai_wrap = tk.Frame(outer, bg=C["bg.page"], bd=0)
    ai_wrap.pack(fill="x")
    ai_keys = sorted(ai_counts, key=lambda k: (-ai_counts[k], k))
    if ai_keys:
        add_ai = _make_flow(ai_wrap)
        for key in ai_keys:
            tag = ai_spelling[key]
            suffix = f" {ai_counts[key]}/{head_count}" if not single_file else ""
            label_text = f"{tag}{suffix}"
            add_ai(
                lambda r, txt=label_text: DfChip(r, txt, token="ai", locked=True),
                label_text + copy.TAG_AI_LOCK_SUFFIX,
                extra_px=28,
            )
    else:
        tk.Label(
            ai_wrap,
            text=copy.TAG_NONE_AI,
            font=font_tuple("caption"),
            bg=C["bg.page"],
            fg=C["text.tertiary"],
            anchor="w",
            bd=0,
        ).pack(anchor="w")

    # ---- 6. 摘要区（单文件可编辑；批量仅提示）----
    summary_text: Optional[tk.Text] = None
    if single_file:
        _section_header(copy.TAG_SECTION_SUMMARY)
        if is_reading:
            tk.Label(
                outer,
                text=copy.TAG_SUMMARY_READING_LOCKED,
                font=font_tuple("caption"),
                bg=C["bg.page"],
                fg=STATUS_PILLS["ai"]["fg"],
                anchor="w",
                bd=0,
            ).pack(fill="x", pady=(0, S(4)))
        summary_box = tk.Frame(
            outer,
            bg=C["bg.surface"],
            highlightbackground=C["border.default"],
            highlightthickness=S(1),
            bd=0,
        )
        summary_box.pack(fill="x")
        summary_text = tk.Text(
            summary_box,
            height=4,
            wrap="word",
            font=font_tuple("body"),
            bg=C["bg.subtle"] if is_reading else C["bg.surface"],
            fg=C["text.secondary"] if is_reading else C["text.primary"],
            relief="flat",
            bd=0,
            highlightthickness=0,
            insertbackground=C["text.primary"],
            padx=S(8),
            pady=S(6),
            undo=True,
        )
        summary_text.pack(fill="both", expand=True)
        if original_summary:
            summary_text.insert("1.0", original_summary)
        if is_reading:
            summary_text.configure(state="disabled")
        else:
            def _on_summary_key(_event=None) -> None:
                if summary_text is not None:
                    state.set_summary(summary_text.get("1.0", "end-1c"))
                    _sync_footer()

            summary_text.bind("<KeyRelease>", _on_summary_key)
    else:
        tk.Label(
            outer,
            text=copy.TAG_BATCH_NO_SUMMARY,
            font=font_tuple("caption"),
            bg=C["bg.page"],
            fg=C["text.tertiary"],
            anchor="w",
            bd=0,
        ).pack(fill="x", pady=(S(SPACE["m"]), 0))

        if duplicate_copies:
            copies_var = tk.BooleanVar(value=False)

            def _on_copies_toggle() -> None:
                state.include_copies = bool(copies_var.get())
                _sync_footer()

            cb = ttk.Checkbutton(
                outer,
                text=copy.TAG_INCLUDE_COPIES_FMT.format(count=len(duplicate_copies)),
                variable=copies_var,
                command=_on_copies_toggle,
                style="Df.Page.TCheckbutton",
            )
            cb.pack(anchor="w", pady=(S(SPACE["s"]), 0))

    # ---- 渲染「我的标签」区（已有 + 待移除 + 待补齐 + 待添加）----
    def _render_mine() -> None:
        for child in list(mine_wrap.winfo_children()):
            child.destroy()
        if load_error:
            tk.Label(
                mine_wrap,
                text=load_error,
                font=font_tuple("caption"),
                bg=C["bg.page"],
                fg=C["danger.solid"],
                anchor="w",
                bd=0,
            ).pack(anchor="w")
            return

        manual_keys = sorted(state.manual_counts, key=lambda k: (-state.manual_counts[k], k))
        if not manual_keys and not state.pending_add:
            tip = copy.TAG_FILE_HAS_NO_TAGS if single_file else copy.TAG_SELECTION_HAS_NO_TAGS
            tk.Label(
                mine_wrap,
                text=tip,
                font=font_tuple("caption"),
                bg=C["bg.page"],
                fg=C["text.tertiary"],
                anchor="w",
                bd=0,
            ).pack(anchor="w")
            return

        add_flow = _make_flow(mine_wrap)
        for key in manual_keys:
            tag = state.manual_spelling[key]
            count = state.manual_counts[key]
            is_removed = key in state.pending_remove
            is_filled = key in state.pending_fill
            if not single_file:
                cov = f" {count}→{head_count}" if is_filled else f" {count}/{head_count}"
            else:
                cov = ""
            chip_text = f"{tag}{cov} ×"

            def _toggle_rem(t=tag):
                state.toggle_remove(t)
                _render_mine()
                _sync_footer()

            add_flow(
                lambda r, txt=chip_text, rem=is_removed, fn=_toggle_rem: _manual_chip(
                    r, txt, removed=rem, command=fn
                ),
                chip_text,
                extra_px=20,
            )
            if not single_file and 0 < count < head_count and not is_removed:
                btn_txt = copy.TAG_FILL_ALL_UNDO_BTN if is_filled else copy.TAG_FILL_ALL_BTN

                def _toggle_fill(t=tag):
                    state.toggle_fill_all(t)
                    _render_mine()
                    _sync_footer()

                add_flow(
                    lambda r, txt=btn_txt, fn=_toggle_fill: DfButton(
                        r, txt, fn, variant="link", size="sm", background=C["bg.page"]
                    ),
                    btn_txt,
                    extra_px=12,
                )

        for key, tag in list(state.pending_add.items()):
            cov = f" 0→{head_count}" if not single_file else ""
            chip_text = f"{tag}{cov} ×"

            def _undo_add(t=tag):
                state.unstage_add(t)
                _render_mine()
                _sync_footer()

            add_flow(
                lambda r, txt=chip_text, fn=_undo_add: _dashed_chip(r, txt, fn),
                chip_text,
                extra_px=22,
            )

    # ---- 底部状态与按钮 ----
    def _set_status(text: str, *, error: bool = False, success: bool = False) -> None:
        status_var.set(text)
        if error:
            status_label.configure(fg=C["danger.solid"])
        elif success:
            status_label.configure(fg=STATUS_PILLS["success"]["fg"])
        else:
            status_label.configure(fg=C["text.secondary"])

    def _sync_footer() -> None:
        _set_status(state.preview_text())
        save_btn.set_enabled(state.has_changes())

    def _destroy_now() -> None:
        for tid in list(pending_jobs):
            try:
                win.after_cancel(tid)
            except Exception:
                pass
        pending_jobs.clear()
        try:
            win.destroy()
        except Exception:
            pass

    def _request_close() -> None:
        if state.has_changes():
            confirmed = {"discard": False}

            def _do_discard():
                confirmed["discard"] = True

            sheet = DfConfirmSheet(
                win,
                copy.TAG_DISCARD_TITLE,
                copy.TAG_DISCARD_MSG,
                confirm_text=copy.TAG_DISCARD_CONFIRM,
                cancel_text=copy.TAG_KEEP_EDITING,
                danger=True,
                on_confirm=_do_discard,
            )
            win.wait_window(sheet)
            if not confirmed["discard"]:
                return
        _destroy_now()

    def _save() -> None:
        # 若输入框还有未回车的标签，一并暂存
        leftover = split_tags(entry_var.get())
        if leftover:
            state.stage_add(leftover)
            entry_var.set("")
        if summary_text is not None and state.summary_editable:
            state.set_summary(summary_text.get("1.0", "end-1c"))

        if not state.has_changes():
            return

        add_tags, remove_tags, summary_dirty, new_summary = state.commit_plan()
        target_paths = list(paths)
        if not single_file and state.include_copies and duplicate_copies:
            target_paths.extend(duplicate_copies)

        ads_failed: list[str] = []
        if add_tags or remove_tags:
            try:
                result = _apply_tags(db_path, target_paths, add_tags, remove_tags)
            except Exception as exc:
                _set_status(copy.TAG_SAVE_ERROR.format(exc=exc), error=True)
                return
            ads_failed.extend(result.get("ads_failed") or [])
            failed = result.get("failed") or []
            if failed:
                first_path, first_err = failed[0]
                _set_status(
                    copy.TAG_FIRST_ERROR.format(
                        failed_count=len(failed),
                        count=os.path.basename(first_path),
                        error=first_err,
                    ),
                    error=True,
                )
                return

        if summary_dirty and paths:
            summary_ads_failed: list[str] = []
            try:
                ok = _update_manual_summary(
                    db_path, paths[0], new_summary, on_ads_failure=summary_ads_failed.append
                )
            except Exception as exc:
                _set_status(copy.TAG_SUMMARY_SAVE_ERROR.format(exc=exc), error=True)
                return
            if not ok:
                _set_status(copy.TAG_SUMMARY_FILE_MISSING, error=True)
                return

        _destroy_now()

    save_btn = DfButton(
        btn_row,
        copy.TAG_SAVE_BTN,
        _save,
        variant="primary",
        background=C["bg.page"],
    )
    save_btn.pack(side="right", padx=(S(SPACE["s"]), 0))
    cancel_btn = DfButton(
        btn_row,
        copy.CANCEL,
        _request_close,
        variant="secondary",
        background=C["bg.page"],
    )
    cancel_btn.pack(side="right")

    entry.bind("<Return>", _stage_from_entry)
    entry.bind("<KP_Enter>", _stage_from_entry)
    win.bind("<Escape>", lambda _e: _request_close())
    win.protocol("WM_DELETE_WINDOW", _request_close)

    # 供自动化/测试检查的句柄
    win._tag_state = state
    win._tag_entry = entry
    win._tag_save_btn = save_btn
    win._tag_cancel_btn = cancel_btn

    _render_mine()
    _sync_footer()

    try:
        win.update_idletasks()
        w = S(520)
        h = min(S(620), max(S(440), outer.winfo_reqheight() + footer.winfo_reqheight() + S(48)))
        center_window(win, parent=master, width=w, height=h)
        win.deiconify()
        win.attributes("-topmost", True)
        _after(700, lambda: _drop_topmost(win))
        win.lift()
        win.focus_force()
        entry.focus_set()
    except Exception:
        try:
            win.deiconify()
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
    """右键批量打标入口：单实例聚合后只弹出一个窗口。"""
    db_path = db_path or _default_db_path()
    seed = _normalize_paths(paths)

    server = _try_listen()
    if server is None:
        if seed and _send_paths(seed):
            return []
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


def show_tag_dialog(
    paths: List[str],
    db_path: str | None = None,
    master=None,
    *,
    is_reading: bool = False,
) -> None:
    """不聚合、直接在指定父窗口内弹出打标窗（供主界面「编辑标签和摘要」使用）。"""
    _show_tag_dialog(
        _normalize_paths(paths),
        db_path or _default_db_path(),
        master=master,
        is_reading=is_reading,
    )


def _default_db_path() -> str:
    return os.path.join(get_data_dir(), "docfinder.db")


if __name__ == "__main__":
    import sys

    print(launch_batch_tag_dialog(sys.argv[1:]))

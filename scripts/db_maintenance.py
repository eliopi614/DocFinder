"""DocFinder 资料库维护工具。

仅供本机双击或命令行运行，用于安全清理 data/docfinder.db 中的 AI 内容与索引：

    1  仅清除精读内容（保留粗读结果、已入库文件列表、工作区配置和手动标签）
    2  清除全部 AI 摘要与标签（含粗读与精读）
    3  清空整个资料库索引（保留 data/config.json，绝不删除硬盘上的原文件）
    0  取消退出

任何清理动作执行前，都会先用 sqlite3.Connection.backup() 生成一致性快照，
备份文件写入 data/backups/docfinder_YYYYMMDD_HHMMSS.db，并打印备份路径。
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(SCRIPT_DIR)
DATA_DIR = os.path.join(ROOT_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "docfinder.db")
BACKUP_DIR = os.path.join(DATA_DIR, "backups")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")

REQUIRED_COLUMNS = ("summary", "ai_tags", "entities", "doc_date", "doc_type", "search_text")

MENU_ITEMS = (
    ("1", "仅清除精读内容（保留粗读结果、文件列表与手动标签）"),
    ("2", "清除全部 AI 摘要与标签（含粗读与精读）"),
    ("3", "清空整个资料库索引（保留工作区配置，不删除任何原文件）"),
    ("0", "取消退出"),
)


def _safe_stdout() -> None:
    """控制台编码不兼容时避免 print 抛异常。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            if stream is not None:
                stream.reconfigure(errors="replace")
        except Exception:
            pass


def _print_menu() -> None:
    print()
    print("请选择要执行的操作：")
    for key, text in MENU_ITEMS:
        print(f"  {key}  {text}")


def _check_schema(conn: sqlite3.Connection) -> tuple[bool, bool]:
    """返回 (是否支持 ai_level, 是否存在 FTS 索引表)。"""
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        )
    }
    if "items" not in tables:
        raise RuntimeError("数据库中没有 items 表，可能不是 DocFinder 的资料库。")
    columns = {row[1] for row in conn.execute("PRAGMA table_info(items)")}
    missing = [name for name in REQUIRED_COLUMNS if name not in columns]
    if missing:
        raise RuntimeError(
            "数据库结构过旧，缺少字段：" + "、".join(missing)
            + "。请先启动一次新版 DocFinder 完成升级。"
        )
    return "ai_level" in columns, "item_search" in tables


def backup_database(conn: sqlite3.Connection) -> str:
    """用 sqlite3.Connection.backup() 生成一致性快照，返回备份文件路径。"""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    try:
        free_bytes = shutil.disk_usage(BACKUP_DIR).free
        if free_bytes < os.path.getsize(DB_PATH):
            print("[警告] 备份目录剩余空间不足，仍会尝试备份。")
    except OSError:
        pass

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = os.path.join(BACKUP_DIR, f"docfinder_{stamp}.db")
    suffix = 1
    while os.path.exists(target):
        target = os.path.join(BACKUP_DIR, f"docfinder_{stamp}_{suffix}.db")
        suffix += 1

    conn.commit()  # backup() 要求源连接没有未提交事务
    destination = sqlite3.connect(target)
    try:
        conn.backup(destination)
    finally:
        destination.close()

    if not os.path.isfile(target) or os.path.getsize(target) == 0:
        raise RuntimeError(f"备份文件创建失败：{target}")
    return target


def _rebuild_fts(conn: sqlite3.Connection, has_fts: bool) -> None:
    """FTS 为外部内容表，内容列改动后统一重建一次索引。"""
    if has_fts:
        conn.execute("INSERT INTO item_search(item_search) VALUES('rebuild')")


def _count_with_ai_content(conn: sqlite3.Connection) -> int:
    return conn.execute(
        """
        SELECT COUNT(*) FROM items
        WHERE trim(summary) <> ''
           OR trim(doc_date) <> ''
           OR trim(doc_type) <> ''
           OR json_array_length(ai_tags) > 0
           OR json_array_length(entities) > 0
        """
    ).fetchone()[0]


def _reset_ai_rows(conn: sqlite3.Connection, level_filter: bool, has_fts: bool) -> tuple[int, int]:
    """清空 AI 字段并按 core.db 的规则重算 search_text，返回 (处理条数, 原含 AI 内容条数)。"""
    where = "WHERE ai_level IN ('fine', 'read_failed')" if level_filter else ""
    rows = conn.execute(
        f"""
        SELECT id, name, path,
               COALESCE((SELECT group_concat(value, char(10))
                         FROM json_each(items.manual_tags)), '') AS tag_text
        FROM items {where}
        """
    ).fetchall()
    if level_filter:
        had_content = conn.execute(
            """
            SELECT COUNT(*) FROM items
            WHERE ai_level IN ('fine', 'read_failed')
              AND (trim(summary) <> ''
                   OR trim(doc_date) <> ''
                   OR trim(doc_type) <> ''
                   OR json_array_length(ai_tags) > 0
                   OR json_array_length(entities) > 0)
            """
        ).fetchone()[0]
    else:
        had_content = _count_with_ai_content(conn)

    columns = {row[1] for row in conn.execute("PRAGMA table_info(items)")}
    empty_reset = ", is_empty = 0" if "is_empty" in columns else ""
    with conn:
        for item_id, name, path, tag_text in rows:
            search_text = "\n".join((name, path, tag_text)).casefold()
            conn.execute(
                f"""
                UPDATE items
                   SET summary = '', ai_tags = '[]', entities = '[]',
                       doc_date = '', doc_type = '', ai_level = 'none'{empty_reset},
                       search_text = ?
                 WHERE id = ?
                """,
                (search_text, item_id),
            )
        _rebuild_fts(conn, has_fts)
    return len(rows), had_content


def _clear_whole_index(conn: sqlite3.Connection, has_fts: bool) -> int:
    """清空 items 表与 FTS 索引，保留 data/config.json 与硬盘原文件。"""
    with conn:
        deleted = conn.execute("DELETE FROM items").rowcount
        conn.execute("DELETE FROM last_sync")
        _rebuild_fts(conn, has_fts)
    return deleted


def _run_operation(conn: sqlite3.Connection, choice: str, has_fts: bool) -> None:
    print()
    print(f"[备份] 正在生成 {os.path.basename(DB_PATH)} 的一致性快照...")
    backup_path = backup_database(conn)
    print(f"[备份] 已保存到：{backup_path}")
    print("[执行] 备份完成，开始处理，请勿关闭窗口...")

    if choice == "1":
        processed, had_content = _reset_ai_rows(conn, True, has_fts)
        print(f"[完成] 已清除精读内容：处理 {processed} 条记录"
              f"（其中 {had_content} 条原本含 AI 内容），已置为待读状态。")
    elif choice == "2":
        processed, had_content = _reset_ai_rows(conn, False, has_fts)
        print(f"[完成] 已清除全部 AI 摘要与标签：处理 {processed} 条记录"
              f"（其中 {had_content} 条原本含 AI 内容），已置为待读状态。")
    else:
        deleted = _clear_whole_index(conn, has_fts)
        print(f"[完成] 已清空资料库索引：删除 {deleted} 条记录。")
        if os.path.isfile(CONFIG_PATH):
            print("[保留] 工作区配置 data/config.json 未做任何改动。")
        else:
            print("[提示] 未找到 data/config.json，工作区配置保持原样。")
        print("[提醒] 硬盘上的原始文件一个都没有删除。")

    if not has_fts:
        print("[提示] 数据库中没有 item_search 表，已跳过 FTS 索引重建。")
    print("[提示] 重新打开 DocFinder 后即可按需重新同步与生成摘要。")


def main() -> int:
    _safe_stdout()
    print("=" * 58)
    print(" DocFinder 资料库维护工具")
    print("=" * 58)

    if not os.path.isfile(DB_PATH):
        print(f"未找到资料库文件：{DB_PATH}")
        print("请先启动一次 DocFinder，让它完成初始化后再运行本工具。")
        return 1

    print(f"资料库：{DB_PATH}")
    print("提示：操作前请先退出正在运行的 DocFinder（含托盘图标），避免文件占用。")

    try:
        conn = sqlite3.connect(DB_PATH, timeout=15)
    except sqlite3.Error as exc:
        print(f"无法打开资料库：{exc}")
        return 1

    try:
        try:
            has_level, has_fts = _check_schema(conn)
        except (RuntimeError, sqlite3.Error) as exc:
            print(f"无法读取资料库结构：{exc}")
            return 1

        while True:
            _print_menu()
            try:
                choice = input("请输入序号并回车（0 退出）：").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n已退出。")
                return 0

            if choice == "0":
                print("已取消，本次没有做任何改动。")
                return 0
            if choice not in ("1", "2", "3"):
                print("输入无效，请输入 1、2、3 或 0。")
                continue
            if choice in ("1", "2") and not has_level:
                print("当前数据库缺少 ai_level 字段，请先启动一次新版 DocFinder 完成升级。")
                continue

            try:
                _run_operation(conn, choice, has_fts)
            except sqlite3.OperationalError as exc:
                print(f"[失败] 数据库操作失败：{exc}")
                print("请确认已退出 DocFinder 后重试；若已生成备份，可用备份文件恢复。")
            except (sqlite3.Error, RuntimeError, OSError) as exc:
                print(f"[失败] {exc}")

            print()
            try:
                input("按回车键返回菜单...")
            except (EOFError, KeyboardInterrupt):
                return 0
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已中断退出，未完成的改动已回滚。")
        sys.exit(130)

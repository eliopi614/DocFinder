import ctypes
import os
import sqlite3
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.ads_meta import ADS_STREAM_NAME, FOLDER_META_FILE, merge_manual_tags, read_meta, write_meta
from core.config import default_config, desktop_dir
from core.db import DocFinderDB
from core.models import (
    CATEGORY_ALL, CATEGORY_EXCEL, CATEGORY_FOLDER, CATEGORY_OTHER, CATEGORY_PPT,
    WORK_EXTENSIONS, ItemMeta, classify_path, is_work_document, normalize_tags,
)


class CoreTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "库"
        self.root.mkdir()
        self.db_path = self.base / "index.db"
        self.db = DocFinderDB(self.db_path)
        self.addCleanup(self.db.close)

    def make_file(self, name):
        path = self.root / name
        path.write_text("DocFinder 测试", encoding="utf-8")
        return path

    def test_search_categories_dates_and_literal_terms(self):
        fixture = [
            ("Straße报价.xlsx", ItemMeta(["甲方"], ["Cloud"], "采购项目", "2026-09-15", "合同", ["供应商"]), False),
            ("会议.PPT", ItemMeta(doc_date="2026-09-14"), False),
            ("资料.pdf", ItemMeta(doc_date="2026-09-16"), True),
            ("笔记.txt", ItemMeta(summary='字面 a"b 100%'), False),
        ]
        for name, meta, is_dir in fixture:
            self.db.upsert_item(self.root / name, meta, is_dir=is_dir)
        for category, name in zip(
            (CATEGORY_EXCEL, CATEGORY_PPT, CATEGORY_FOLDER, CATEGORY_OTHER),
            (entry[0] for entry in fixture),
        ):
            self.assertEqual([row["name"] for row in self.db.search(category=category)], [name])
        self.assertEqual(len(self.db.search(category=CATEGORY_ALL)), 4)
        self.assertEqual(len(self.db.search("STRASSE   CLOUD 甲方 采购 供应商 合同 库")), 1)
        self.assertEqual(self.db.search("cloud 缺失"), [])
        self.assertEqual(len(self.db.search('a"b 100%')), 1)
        self.assertEqual(self.db.search("100_"), [])
        self.assertEqual(len(self.db.search(date_from="2026-09-15")), 2)
        self.assertEqual(len(self.db.search(date_to="2026-09-15")), 2)
        self.assertEqual(len(self.db.search("采购", CATEGORY_EXCEL, "2026-09-15", "2026-09-15")), 1)
        self.assertEqual(len(self.db.search(limit=1)), 1)
        self.assertEqual(self.db.search(limit=0), [])

    def test_merge_batch_frequency_and_wal(self):
        path = self.make_file("报告.pdf")
        folder = self.root / "项目"
        folder.mkdir()
        original = ItemMeta(["旧标签", "保留"], ["Cloud"], "摘要", "2026-09-15", "报告", ["单位"])
        self.assertTrue(write_meta(path, original))
        merged = merge_manual_tags(path, [" 新标签 ", "新标签"], ["旧标签"])
        self.assertEqual(merged.manual_tags, ["保留", "新标签"])
        self.assertTrue(merged.updated_at)
        self.assertEqual(
            (merged.ai_tags, merged.summary, merged.doc_date, merged.doc_type, merged.entities),
            (original.ai_tags, original.summary, original.doc_date, original.doc_type, original.entities),
        )
        self.assertEqual(self.db.batch_update_tags(
            [path, folder, path, self.root / "缺失"], ["cloud", " 常用 "], ["新标签"],
        ), dict(updated=2, ads_failed=[]))
        self.assertEqual(read_meta(path).manual_tags, ["保留", "cloud", "常用"])
        self.assertEqual(read_meta(folder).manual_tags, ["cloud", "常用"])
        self.assertEqual(self.db.get_item(path)["ai_tags"], ["Cloud"])
        self.assertEqual(len(self.db.search("cloud 常用")), 2)
        self.assertEqual(self.db.get_all_tags(2), [("cloud", 2), ("常用", 2)])
        self.assertEqual(self.db.batch_update_tags([path, folder], [], ["CLOUD"]), dict(updated=2, ads_failed=[]))
        self.assertEqual(len(self.db.search("cloud")), 1)
        self.db.delete_item(path)
        self.assertEqual(self.db.search("cloud"), [])
        with sqlite3.connect(self.db_path) as connection:
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        connection.close()


    def test_work_extensions_and_categories(self):
        expected = {
            ".doc": "word", ".docx": "word", ".xls": "excel", ".xlsx": "excel",
            ".ppt": "ppt", ".pptx": "ppt", ".pdf": "pdf",
        }
        self.assertEqual(WORK_EXTENSIONS, expected.keys())
        for extension, category in expected.items():
            with self.subTest(extension=extension):
                name = "示例" + extension.upper()
                self.assertEqual(classify_path(name), category)
                self.assertTrue(is_work_document(name))
        for name in ("~$示例.docx", ".隐藏.pdf", "README", "示例.wps", "示例.txt"):
            self.assertFalse(is_work_document(name))
        self.assertEqual(classify_path("目录.pdf", True), CATEGORY_FOLDER)
        self.assertEqual(classify_path("记录.txt"), CATEGORY_OTHER)

    def test_normalize_is_stable_and_meta_defaults_are_independent(self):
        self.assertEqual(normalize_tags([" #客户 ", "", "Client", "CLIENT", 1]), ["客户", "Client"])
        meta = ItemMeta()
        meta.manual_tags.append("客户")
        self.assertEqual(ItemMeta().manual_tags, [])

    def test_ads_denial_still_persists_and_stale_ads_cannot_resurrect_tags(self):
        path = self.make_file("合同.docx")
        self.assertTrue(write_meta(path, ItemMeta(manual_tags=["旧"])))
        def reject_stream(filename, *args, **kwargs):
            if os.fspath(filename).endswith(f":{ADS_STREAM_NAME}") and "w" in args:
                raise PermissionError("ADS unavailable")
            return open(filename, *args, **kwargs)

        with patch("core.ads_meta.open", side_effect=reject_stream, create=True):
            first = self.db.batch_update_tags([path, path, self.root / "缺失"], ["新"], ["旧"])
            second = self.db.batch_update_tags([path], ["追加"])
        self.assertEqual(first, dict(updated=1, ads_failed=[str(path)]))
        self.assertEqual(second, dict(updated=1, ads_failed=[str(path)]))
        self.assertEqual(read_meta(path).manual_tags, ["旧"])
        self.assertEqual(self.db.get_tags_for([path])[path], dict(manual=["新", "追加"], ai=[]))

    def test_directory_sidecar_is_hidden_and_falls_back(self):
        folder = self.root / "项目"
        folder.mkdir()
        meta = ItemMeta(manual_tags=["项目"])
        self.assertTrue(write_meta(folder, meta))
        sidecar = folder / FOLDER_META_FILE
        self.assertTrue(sidecar.stat().st_file_attributes & stat.FILE_ATTRIBUTE_HIDDEN)
        with patch("core.ads_meta._ads_path", return_value=str(folder / "missing-stream")):
            self.assertEqual(read_meta(folder), meta)

    def test_cross_connection_data_version_and_tag_echo(self):
        path = self.make_file("表格.xlsx")
        second = DocFinderDB(self.db_path)
        self.addCleanup(second.close)
        before = self.db.data_version()
        second.batch_update_tags([path], ["手动"])
        second.update_ai_meta(path, "摘要", ["智能"], "", "表格", [])
        self.assertNotEqual(self.db.data_version(), before)
        self.assertEqual(self.db.get_tags_for([str(path), str(path) + ".missing"]), {
            str(path): dict(manual=["手动"], ai=["智能"]),
            str(path) + ".missing": dict(manual=[], ai=[]),
        })

    def test_migration_reclassifies_and_only_removes_unannotated_nonwork_index_rows(self):
        trash = self.make_file("garbage.txt")
        tagged = self.make_file("tagged.txt")
        summary = self.make_file("summary.png")
        doc = self.make_file("document.DOCX")
        for path, meta in [(trash, ItemMeta()), (tagged, ItemMeta(manual_tags=["保留"])),
                           (summary, ItemMeta(summary="保留摘要")), (doc, ItemMeta())]:
            self.db.upsert_item(path, meta)
        self.assertTrue(write_meta(trash, ItemMeta(ai_tags=["原 ADS"])))
        with sqlite3.connect(self.db_path) as legacy:
            legacy.execute("ALTER TABLE items DROP COLUMN ai_level")
            legacy.execute("ALTER TABLE items DROP COLUMN file_identity")
            legacy.execute("UPDATE items SET category='legacy'")
            legacy.execute("PRAGMA user_version=0")
        legacy.close()

        migrated = DocFinderDB(self.db_path)
        self.addCleanup(migrated.close)
        self.assertEqual(migrated._connection.execute("PRAGMA user_version").fetchone()[0], 6)
        self.assertEqual(migrated._connection.execute("PRAGMA busy_timeout").fetchone()[0], 10000)
        self.assertIsNone(migrated.get_item(trash))
        self.assertEqual(migrated.search("garbage"), [])
        self.assertTrue(trash.is_file())
        self.assertEqual(read_meta(trash).ai_tags, ["原 ADS"])
        self.assertEqual(migrated.get_item(tagged)["category"], CATEGORY_OTHER)
        self.assertEqual(migrated.get_item(summary)["summary"], "保留摘要")
        self.assertEqual(migrated.get_item(doc)["category"], "word")

    def test_latest_sync_and_overview(self):
        self.assertIsNone(self.db.get_last_sync())
        self.db.upsert_item(self.root / "概览.docx", ItemMeta(summary="摘要", manual_tags=["手动"]))
        self.db.record_sync("2026-11-27T10:00:00+08:00", True)
        self.assertEqual(self.db.index_counts(), (1, 1, 1))
        self.assertEqual(self.db.get_last_sync(), ("2026-11-27T10:00:00+08:00", True))


class ConfigTests(unittest.TestCase):
    def test_defaults_use_only_shell_desktop(self):
        def get_folder(hwnd, csidl, token, flags, buffer):
            self.assertEqual((hwnd, csidl, token, flags), (None, 0x10, None, 0))
            buffer.value = r"C:\redirected\Desktop"
            return 0

        with patch.object(ctypes.windll.shell32, "SHGetFolderPathW", side_effect=get_folder):
            config = default_config()
        self.assertEqual(config["watch_dirs"], [r"C:\redirected\Desktop"])
        self.assertIs(config["close_to_tray"], True)
        self.assertEqual(config["config_version"], 2)

    def test_failed_shell_lookup_falls_back_to_desktop(self):
        with patch.object(ctypes.windll.shell32, "SHGetFolderPathW", return_value=-1):
            self.assertEqual(desktop_dir(), os.path.expanduser(r"~\Desktop"))

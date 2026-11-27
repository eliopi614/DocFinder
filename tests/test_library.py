import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from core.ai_client import DoubaoError
from core.ads_meta import write_meta
from core.db import DocFinderDB
from core.library import ai_tag_documents, import_documents, iter_work_documents, scan_new_documents
from core.models import ItemMeta
from core.scanner import sync_directories


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.root = self.base / "work"
        self.root.mkdir()
        self.db_path = self.base / "index.db"
        self.db = DocFinderDB(self.db_path)
        self.addCleanup(self.db.close)

        extraction = patch("core.library.extract_text", return_value="sample text")
        extraction.start()
        self.addCleanup(extraction.stop)

    def file(self, name):
        path = self.root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("example", encoding="utf-8")
        return str(path)

    def test_scan_only_seven_extensions(self):
        wanted = {self.file(f"work.{ext}") for ext in ("doc", "DOCX", "ppt", "PPTX", "pdf", "xls", "xlsx")}
        for name in ("notes.txt", "photo.png", "run.exe", "~$temp.docx", ".hidden.pdf"):
            self.file(name)
        self.assertEqual(set(iter_work_documents([self.root])), wanted)

    def test_excluded_subdirectories_and_explicit_excluded_root(self):
        wanted = self.file("safe/yes.docx")
        for folder in ("Windows", "node_modules", ".git", ".hidden", "tmp"):
            self.file(f"{folder}/no.pdf")
        self.assertEqual(list(iter_work_documents([self.root, self.root / "Windows"])), [wanted])

    def test_scan_deduplicates_nested_roots_and_existing_keys(self):
        existing = self.file("folder/old.docx")
        new = self.file("folder/new.PDF")
        self.db.upsert_item(existing, ItemMeta())
        items, skipped = scan_new_documents(self.db, [self.root, self.root / "folder", self.root])
        self.assertEqual(([(item["path"], item["category"]) for item in items], skipped), ([(new, "pdf")], 1))

    def test_import_deduplicates_and_reads_ads(self):
        path = self.file("contract.pdf")
        self.assertTrue(write_meta(path, ItemMeta(manual_tags=["手工"], summary="ADS")))
        item = dict(path=path, suggested_tags=[" 客户 ", "客户"], summary="建议")
        alias = dict(path=path.upper(), summary="不能覆盖")
        self.assertEqual(import_documents(self.db, [item, alias]), dict(added=1, skipped=1, failed=[]))
        self.assertEqual(import_documents(self.db, [item]), dict(added=0, skipped=1, failed=[]))
        row = self.db.get_item(path)
        self.assertEqual((row["manual_tags"], row["ai_tags"], row["summary"]), (["手工"], ["客户"], "建议"))

    def test_concurrent_import_uses_transactional_second_check(self):
        path = self.file("race.pdf")
        other = DocFinderDB(self.db_path)
        self.addCleanup(other.close)
        with patch.object(other, "indexed_keys", return_value=set()):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(import_documents, self.db, [{"path": path}])
                second = pool.submit(import_documents, other, [{"path": path}])
                self.assertEqual(sorted([first.result()["added"], second.result()["added"]]), [0, 1])

    def test_import_reports_missing_file_and_progress(self):
        path = str(self.root / "missing.pdf")
        progress = []
        result = import_documents(self.db, [{"path": path}], on_progress=lambda *args: progress.append(args))
        self.assertEqual(result, dict(added=0, skipped=0, failed=[path]))
        self.assertEqual(progress, [(1, path)])

    def test_pending_and_force_keep_manual_metadata(self):
        pending = self.file("a.docx")
        tagged = self.file("b.xlsx")
        summarized = self.file("c.pdf")
        other = self.file("d.txt")
        self.db.upsert_item(pending, ItemMeta(manual_tags=["保留"]))
        self.db.upsert_item(tagged, ItemMeta(ai_tags=["已有"]))
        self.db.upsert_item(summarized, ItemMeta(summary="既有"))
        self.db.upsert_item(other, ItemMeta())
        self.assertEqual(self.db.pending_ai_paths(limit=1), [pending])
        self.assertEqual(self.db.pending_ai_paths(limit=0), [])
        self.assertEqual(self.db.pending_ai_paths(), [pending])
        response = dict(summary="新摘要", ai_tags=["新"], doc_date="", doc_type="合同", entities=[])
        callbacks = []
        def reply(items, *_args, **_kwargs):
            return {"items": [dict(response, index=index) for index in range(len(items))],
                    "session_id": None}

        with patch("core.library.summarize_documents_batch", side_effect=reply) as summarize:
            result = ai_tag_documents(self.db, [pending, tagged, summarized, other], None, on_item=lambda *args: callbacks.append(args))
            self.assertEqual((result, summarize.call_count), (dict(done=1, failed=[]), 1))
            self.assertEqual(ai_tag_documents(self.db, [pending, tagged], None, force=True)["done"], 2)
        self.assertEqual(self.db.get_item(pending)["manual_tags"], ["保留"])
        self.assertEqual(self.db.get_item(tagged)["ai_tags"], ["新"])
        self.assertEqual(callbacks[0][0], pending)
        self.assertIsNone(callbacks[0][2])
        self.assertEqual(self.db.pending_ai_paths(), [])

    def test_ai_error_and_cancel_callbacks(self):
        path = self.file("error.pdf")
        self.db.upsert_item(path, ItemMeta())
        calls = []
        with patch("core.library.summarize_documents_batch", side_effect=DoubaoError("失败")) as run:
            self.assertEqual(ai_tag_documents(self.db, [path], None, cancelled=lambda: True)["done"], 0)
            result = ai_tag_documents(self.db, [path], None, on_item=lambda *args: calls.append(args))
            self.assertEqual(run.call_count, 1)
        self.assertEqual(result["failed"], [(path, "失败")])
        self.assertEqual(calls, [(path, None, "失败")])

    def test_sync_updates_a_move_without_ads_and_counts_unindexed_file(self):
        old = self.file("old.docx")
        self.db.upsert_item(old, ItemMeta(manual_tags=["仅存SQLite"]))
        moved = str(self.root / "moved.docx")
        os.rename(old, moved)
        new = self.file("new.pdf")
        self.assertTrue(write_meta(new, ItemMeta(manual_tags=["从不自动入库"])))
        counts = sync_directories(self.db, [self.root])
        self.assertEqual(counts, dict(scanned=2, added=0, updated=1, removed=0, new_documents=1))
        self.assertIsNone(self.db.get_item(old))
        self.assertIsNone(self.db.get_item(new))
        self.assertEqual(self.db.get_item(moved)["manual_tags"], ["仅存SQLite"])

    def test_sync_deletes_only_missing_paths_in_available_roots(self):
        path = self.file("gone.pdf")
        outside = str(self.base / "other.pdf")
        offline = str(self.base / "offline" / "unavailable.pdf")
        for file in (path, outside, offline):
            self.db.upsert_item(file, ItemMeta())
        os.unlink(path)
        self.assertEqual(sync_directories(self.db, [self.root], remove_missing=False)["removed"], 0)
        self.assertEqual(sync_directories(self.db, [self.root, self.base / "offline"])["removed"], 1)
        self.assertIsNotNone(self.db.get_item(outside))
        self.assertIsNotNone(self.db.get_item(offline))

    def test_sync_does_not_credit_an_ambiguous_hardlink_as_a_move(self):
        original = self.file("original.pdf")
        self.db.upsert_item(original, ItemMeta(manual_tags=["仅原文件"]))
        first = str(self.root / "first.pdf")
        second = str(self.root / "second.pdf")
        os.link(original, first)
        os.link(original, second)
        os.unlink(original)

        counts = sync_directories(self.db, [self.root])
        self.assertEqual((counts["updated"], counts["removed"], counts["new_documents"]), (0, 1, 2))
        self.assertEqual(self.db.indexed_keys(), set())


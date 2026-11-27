import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.db import DocFinderDB
from core.dedup import group_similar_documents
from core.full_scan import classify_candidates_with_ai
from core.library import ai_tag_documents, import_documents
from core.models import ItemMeta
from core.scanner import sync_directories


class DedupTests(unittest.TestCase):
    def test_same_name_across_directories_prefers_docx_and_keeps_original_items(self):
        formats = [".pdf", ".xls", ".xlsx", ".ppt", ".pptx", ".doc", ".docx"]
        items = [{"path": f"dir{index}/采购计划{ext}", "marker": index}
                 for index, ext in enumerate(formats)]
        group, = group_similar_documents(items)
        self.assertEqual(group, list(reversed(items)))
        self.assertIs(group[0], items[-1])

    def test_normalizes_dates_versions_and_copies_repeatedly(self):
        names = [
            "设备采购清单 20261120_v2 (1).pdf",
            "设备采购清单_1120_终版.doc",
            "设备采购清单 2026-11-20 副本.docx",
            "设备采购清单－修改版　(２).pptx",
            "设备采购清单 定稿.ppt",
        ]
        group, = group_similar_documents(names)
        self.assertEqual(group[0], names[2])
        self.assertCountEqual(group, names)

    def test_fuzzy_group_matches_long_stems_and_keeps_short_near_matches_apart(self):
        names = ["AnnualProcurementReport.pdf", "AnnualProcurementReports.docx",
                 "ABC.pdf", "ABD.doc", "Unrelated.xlsx"]
        groups = group_similar_documents(names)
        self.assertEqual(groups, [[names[1], names[0]], [names[2]], [names[3]], [names[4]]])

    def test_classification_expands_each_batch_before_callback(self):
        paths = ["会议纪要.pdf", "签到名单.xlsx", "会议纪要_v1.docx"]
        items = [{"path": path, "category": str(index)} for index, path in enumerate(paths)]
        batches, progress, logs, grouped = [], [], [], []
        raw = json.dumps(dict(work_confirmed=[dict(index=0, suggested_tags=["示例"], summary="摘要")]))
        with patch("core.full_scan._run_doubao", return_value=raw) as run:
            result = classify_candidates_with_ai(
                items, batch_size=1, on_batch=lambda batch, done: batches.append((batch, done)),
                on_progress=lambda *args: progress.append(args), on_log=logs.append,
                on_grouped=grouped.append,
            )
        self.assertEqual(run.call_count, 2)
        prompt = run.call_args_list[0].args[0]
        self.assertIn(paths[2], prompt)
        self.assertNotIn(paths[0], prompt)
        self.assertEqual([done for _, done in batches], [2, 3])
        self.assertEqual(progress, [(0, 3, 0, 2), (2, 3, 1, 2), (3, 3, 2, 2)])
        self.assertEqual(grouped, [1])
        self.assertIn("跳过 1", logs[0])
        self.assertEqual([row["category"] for row in result["work_confirmed"]], ["2", "0", "1"])
        self.assertTrue(all(row["summary"] == "摘要" for row in result["work_confirmed"]))


class AILevelTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db_path = self.root / "index.db"
        self.db = DocFinderDB(self.db_path)
        self.addCleanup(self.db.close)

    def file(self, name, meta=None):
        path = self.root / name
        path.write_bytes(b"nonempty test document")
        if meta is not None:
            self.db.upsert_item(path, meta)
        return str(path)

    def test_migrates_v2_levels_and_applies_status_and_category_inside_query(self):
        summary = self.file("summary.docx", ItemMeta(summary="摘要"))
        tag = self.file("tag.pdf", ItemMeta(ai_tags=["AI"]))
        pending = self.file("pending.pdf", ItemMeta(manual_tags=["手动"]))
        with sqlite3.connect(self.db_path) as legacy:
            legacy.execute("ALTER TABLE items DROP COLUMN ai_level")
            legacy.execute("PRAGMA user_version=2")
        legacy.close()
        migrated = DocFinderDB(self.db_path)
        self.addCleanup(migrated.close)

        with sqlite3.connect(self.db_path) as check:
            self.assertEqual(check.execute("PRAGMA user_version").fetchone()[0], 6)
        check.close()
        self.assertEqual({row["path"] for row in migrated.search(ai_level="coarse")}, {summary, tag})
        self.assertEqual([row["path"] for row in migrated.search(category="pdf", limit=1, ai_level="coarse")], [tag])
        self.assertEqual([row["path"] for row in migrated.search(ai_level="none")], [pending])
        self.assertEqual([row["path"] for row in migrated.search(ai_level="manual", pending_only=True)], [pending])
        migrated.update_ai_meta(pending, "精读摘要", ["标记"], "", "", [])
        self.assertEqual(migrated.search(ai_level="manual", pending_only=True), [])
        self.assertEqual([row["path"] for row in migrated.search(ai_level="fine")], [pending])
        self.assertEqual(migrated.get_tags_for([pending])[pending]["manual"], ["手动"])

    def test_ai_inventory_import_creates_coarse_level(self):
        path = self.file("review.pdf")
        result = import_documents(self.db, [dict(path=path, suggested_tags=["复核"], summary="文件名摘要")])
        self.assertEqual(result["added"], 1)
        self.assertEqual(self.db.get_item(path)["ai_level"], "coarse")

    def test_fine_reads_only_docx_and_reuses_result_preserving_each_manual_tag(self):
        pdf = self.file("合同审阅.pdf", ItemMeta(manual_tags=["PDF"]))
        docx = self.file("合同审阅_v2.docx", ItemMeta(manual_tags=["Word"], summary="原粗读"))
        progress = []
        data = dict(summary="精读摘要", ai_tags=["合同"], doc_date="", doc_type="合同", entities=[])
        with patch("core.library.extract_text", return_value="正文") as extract:
            with patch("core.library.summarize_documents_batch",
                       return_value={"items": [dict(data, index=0)], "session_id": None}) as summarize:
                result = ai_tag_documents(self.db, [pdf, docx], None, force=True,
                                          on_progress=lambda *args: progress.append(args))
        extract.assert_called_once_with(docx, max_chars=1800)
        self.assertEqual(summarize.call_args.args[0][0]["path"], docx)
        self.assertEqual(result, dict(done=2, failed=[]))
        self.assertEqual(progress, [(0, 2, 0, 1), (2, 2, 1, 1)])
        for path, tag in ((pdf, "PDF"), (docx, "Word")):
            row = self.db.get_item(path)
            self.assertEqual((row["summary"], row["ai_level"], row["manual_tags"]),
                             ("精读摘要", "fine", [tag]))

    def test_coarse_uses_filenames_without_extracting_and_saves_group(self):
        pdf = self.file("同名报价.pdf", ItemMeta())
        docx = self.file("同名报价.docx", ItemMeta(manual_tags=["本人"]))
        raw = json.dumps(dict(work_confirmed=[dict(index=0, suggested_tags=["报价"], summary="粗读")]))
        with patch("core.library.extract_text") as extract:
            with patch("core.full_scan._run_doubao", return_value=raw) as run:
                self.assertEqual(ai_tag_documents(self.db, [pdf, docx], None, ai_level="coarse"),
                                 dict(done=2, failed=[]))
        extract.assert_not_called()
        self.assertIn("同名报价.docx", run.call_args.args[0])
        self.assertNotIn("同名报价.pdf", run.call_args.args[0])
        self.assertEqual(self.db.get_item(pdf)["ai_level"], "coarse")
        self.assertEqual(self.db.get_item(docx)["manual_tags"], ["本人"])

    def test_manual_tag_edit_and_workspace_move_preserve_fine_level(self):
        path = self.file("original.docx", ItemMeta())
        self.db.update_ai_meta(path, "精读", ["AI"], "", "", [])
        self.db.batch_update_tags([path], ["手动"])
        self.assertEqual(self.db.get_item(path)["ai_level"], "fine")
        target = self.root / "destination.docx"
        Path(path).rename(target)
        self.assertEqual(sync_directories(self.db, [self.root])["updated"], 1)
        self.assertEqual(self.db.get_item(target)["ai_level"], "fine")

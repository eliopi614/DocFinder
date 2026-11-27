import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core.ai_client import ARCHIVE_RULES, GENRE_TERMS, DocumentReadError, direct_read_document
from core.db import DocFinderDB
from core.extractor import is_empty_document
from core.library import ai_tag_documents
from core.models import ItemMeta


class V26Tests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.db_path = self.base / "index.db"
        self.db = DocFinderDB(self.db_path)
        self.addCleanup(self.db.close)

    def office(self, name, parts):
        path = self.base / name
        with zipfile.ZipFile(path, "w") as archive:
            for part, body in parts.items():
                archive.writestr(part, body)
        return path

    def test_direct_prompt_reuses_archive_rules_and_unreadable_result(self):
        file = self.base / "scan.pdf"
        file.write_bytes(b"%PDF-1.6")
        with patch("core.ai_client._run_doubao", return_value=json.dumps({"summary": "sample"})) as run:
            direct_read_document(str(file))
        prompt = run.call_args.args[0]
        self.assertIn(ARCHIVE_RULES, prompt)
        self.assertIn("【体裁】", prompt)
        self.assertIn('{"read_failed":true}', prompt)
        for tag in GENRE_TERMS:
            self.assertIn(tag, prompt)
        with patch("core.ai_client.save_raw_output", return_value=""):
            with patch("core.ai_client._run_doubao", return_value='{"read_failed":true}'):
                with self.assertRaises(DocumentReadError):
                    direct_read_document(str(file))

    def test_legal_blank_office_and_whitespace_are_empty_but_media_is_not(self):
        word = self.office("blank.docx", {"word/document.xml": "<document><t> </t></document>"})
        excel = self.office("blank.xlsx", {"xl/workbook.xml": "<workbook/>",
                                           "xl/worksheets/sheet1.xml": "<worksheet/>"})
        slides = self.office("blank.pptx", {"ppt/presentation.xml": "<presentation/>",
                                            "ppt/slides/slide1.xml": "<sld/>",
                                            "ppt/slideMasters/slideMaster1.xml": "<master><t>Template</t></master>"})
        image = self.office("image.docx", {"word/document.xml": "<document/>",
                                           "word/media/image.png": b"image"})
        broken = self.office("broken.docx", {"word/document.xml": "<document/>",
                                             "word/header1.xml": "<broken"})
        text = self.base / "spaces.txt"
        text.write_text(" \r\n\t", encoding="utf-16")
        for path in (word, excel, slides, text):
            with self.subTest(path=path):
                self.assertTrue(is_empty_document(str(path)))
        for path in (image, broken, self.base / "missing.docx"):
            with self.subTest(path=path):
                self.assertFalse(is_empty_document(str(path)))

    def test_fine_and_direct_skip_empties_and_classify_unreadable(self):
        zero = self.base / "zero.pdf"
        zero.touch()
        blank = self.office("blank.docx", {"word/document.xml": "<document/>"})
        damaged = self.base / "damaged.docx"
        damaged.write_bytes(b"not an archive")
        scanned = self.base / "blank.pdf"
        scanned.write_bytes(b"%PDF-1.6\n1 0 obj\n<< /Subtype /Image >>\nstream\npixels\nendstream\nendobj")
        paths = [zero, blank, damaged, scanned]
        for path in paths:
            self.db.upsert_item(path, ItemMeta(manual_tags=["preserved"], summary="previous"))

        with patch("core.library.summarize_documents_batch") as cli:
            stats = ai_tag_documents(self.db, paths, None, force=True)
        self.assertEqual(stats["done"], 2)
        cli.assert_not_called()
        self.assertEqual({Path(item["path"]) for item in self.db.search(ai_level="empty")}, {zero, blank})
        self.assertEqual({Path(item["path"]) for item in self.db.search(ai_level="read_failed")}, {damaged, scanned})
        self.assertEqual(self.db.search(pending_only=True), [])
        with patch("core.library.direct_read_document") as cli:
            self.assertEqual(ai_tag_documents(self.db, [zero, blank], None, force=True, ai_level="direct")["done"], 2)
        cli.assert_not_called()
        with patch("core.library.direct_read_document", side_effect=DocumentReadError("unreadable")) as cli:
            ai_tag_documents(self.db, [scanned], None, force=True, ai_level="direct")
        cli.assert_called_once()
        self.assertEqual(cli.call_args.args, (str(scanned), None))
        self.assertIsNone(cli.call_args.kwargs.get("session_id"))
        self.assertEqual(self.db.get_item(scanned)["ai_level"], "read_failed")
        self.assertEqual(self.db.get_item(blank)["summary"], "")
        self.assertEqual(self.db.get_item(blank)["manual_tags"], ["preserved"])

    def test_additive_migration_preserves_existing_metadata(self):
        path = self.base / "old.docx"
        self.db.upsert_item(path, ItemMeta(summary="old summary", manual_tags=["manual"]), ai_level="fine")
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("ALTER TABLE items DROP COLUMN is_empty")
            conn.execute("PRAGMA user_version=5")
        conn.close()
        upgraded = DocFinderDB(self.db_path)
        self.addCleanup(upgraded.close)
        self.assertEqual(upgraded.get_item(path)["ai_level"], "fine")
        self.assertEqual(upgraded.search("summary")[0]["manual_tags"], ["manual"])

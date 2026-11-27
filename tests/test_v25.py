import hashlib
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape

from core.ai_client import GENRE_TERMS, summarize_documents_batch
from core.db import DocFinderDB, compute_content_hash
from core.extractor import extract_text
from core.library import import_documents
from core.models import ItemMeta
from core.scanner import sync_directories


class V25Tests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.db_path = self.folder / "sample.db"
        self.db = DocFinderDB(self.db_path)
        self.addCleanup(self.db.close)

    def test_word_and_pdf_skip_toc_then_sample_750_550_400(self):
        body = ["A" * 1200, "B" * 1200, "C" * 1200]
        lines = ["Contents", "INDEX ONE ..... 1", "INDEX TWO ..... 2", *body]
        doc = self.folder / "sample.docx"
        with zipfile.ZipFile(doc, "w") as archive:
            xml = "".join(f"<p><t>{escape(text)}</t></p>" for text in lines)
            archive.writestr("word/document.xml", f"<document>{xml}</document>")
        pdf = self.folder / "sample.pdf"
        content = "BT " + " ".join(f"({text}) Tj" for text in lines) + " ET"
        pdf.write_bytes(f"%PDF-1.6\n1 0 obj\n<<>>\nstream\n{content}\nendstream\nendobj".encode())
        for path in (doc, pdf):
            with self.subTest(path=path):
                segments = extract_text(path, 1800).split("\n\n")
                self.assertEqual(segments, ["A" * 750, "B" * 550, "C" * 400])

    def test_dense_word_catalog_keeps_entire_short_body(self):
        doc = self.folder / "short.docx"
        with zipfile.ZipFile(doc, "w") as archive:
            archive.writestr("word/document.xml", "<doc><p><t>1.1 index</t></p>"
                             "<p><t>1.2 index</t></p><p><t>1.3 index</t></p>"
                             "<p><t>Complete short body.</t></p></doc>")
        self.assertEqual(extract_text(doc, 1800), "Complete short body.")

    def test_ppt_keeps_cover_and_overview_and_uniform_titles_with_first_sentence(self):
        deck = self.folder / "slides.pptx"
        with zipfile.ZipFile(deck, "w") as archive:
            for page in range(1, 15):
                archive.writestr(f"ppt/slides/slide{page}.xml",
                    f'<slide><sp><ph type="title"/><p><t>Title{page}</t></p></sp>'
                    f"<sp><p><t>First{page}. Later{page}.</t></p>"
                    f"<p><t>Second paragraph {page}</t></p></sp></slide>")
        sampled = extract_text(deck, 1800)
        self.assertTrue(sampled.startswith("Title1"))
        self.assertIn("Later1", sampled)
        self.assertIn("Title2", sampled)
        self.assertIn("Title3", sampled)
        self.assertIn("[4] Title4", sampled)
        self.assertIn("[14] Title14", sampled)
        self.assertIn("First14.", sampled)
        self.assertNotIn("Later14", sampled)
        self.assertNotIn("Second paragraph 14", sampled)
        self.assertEqual(sum(line.startswith("[") for line in sampled.splitlines()), 6)

    def test_fts_columns_and_both_long_and_short_name_only_filters(self):
        fixtures = [
            ("needle.pdf", ItemMeta()),
            ("manual.pdf", ItemMeta(manual_tags=["needle"])),
            ("ai.pdf", ItemMeta(ai_tags=["needle"])),
            ("summary.pdf", ItemMeta(summary="needle short xy")),
        ]
        for name, meta in fixtures:
            self.db.upsert_item(self.folder / name, meta)
        self.assertEqual([row["name"] for row in self.db.search("needle")], [name for name, _ in fixtures])
        narrow = [row["name"] for row in self.db.search("needle", tags_and_name_only=True)]
        self.assertEqual(narrow, [name for name, _ in fixtures[:3]])
        self.assertEqual(self.db.search("xy", tags_and_name_only=True), [])
        self.assertEqual([row["name"] for row in self.db.search("needle xy")], ["summary.pdf"])

    def test_noise_penalty_and_explicit_genre_query(self):
        self.db.upsert_item(self.folder / "needle.pdf", ItemMeta(ai_tags=["汇总目录"]))
        self.db.upsert_item(self.folder / "apples.pdf", ItemMeta(ai_tags=["合同协议", "目录"], summary="needle"))
        self.assertEqual(self.db.search("needle")[0]["name"], "apples.pdf")
        self.assertEqual(self.db.search("needle 目录")[0]["name"], "needle.pdf")

    def test_fingerprints_fold_by_latest_mtime_before_limit_and_keep_paths(self):
        payload = b"a" * 4096 + b"b" * 500 + b"c" * 4096
        old = self.folder / "older.pdf"
        sub = self.folder / "nested"
        sub.mkdir()
        latest = sub / "newer.pdf"
        for path, mtime in ((old, 10), (latest, 20)):
            path.write_bytes(payload)
            os.utime(path, (mtime, mtime))
        self.assertEqual(compute_content_hash(old),
                         f"{len(payload)}:{hashlib.sha1(payload[:4096]).hexdigest()}:{hashlib.sha1(payload[-4096:]).hexdigest()}")
        import_documents(self.db, [{"path": old}, {"path": latest}])
        row, = self.db.search(limit=1, fold_duplicates=True)
        self.assertEqual((row["path"], row["duplicate_count"]), (str(latest), 1))
        self.assertEqual(self.db.duplicate_paths(row["content_hash"], latest), [str(old)])
        latest.write_bytes(payload + b"x")
        sync_directories(self.db, [self.folder])
        self.assertEqual(len(self.db.search(fold_duplicates=True)), 2)

    def test_v4_upgrade_retains_values_and_sync_backfills_missing_hash(self):
        path = self.folder / "item.pdf"
        path.write_bytes(b"content")
        self.db.upsert_item(path, ItemMeta(manual_tags=["private"], summary="legacy"), ai_level="fine")
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("DROP INDEX items_content_hash")
            conn.execute("ALTER TABLE items DROP COLUMN content_hash")
            conn.execute("PRAGMA user_version=4")
        conn.close()
        migrated = DocFinderDB(self.db_path)
        self.addCleanup(migrated.close)
        row, = migrated.search("legacy")
        self.assertEqual((row["ai_level"], row["manual_tags"], row["content_hash"]), ("fine", ["private"], ""))
        sync_directories(migrated, [self.folder])
        self.assertEqual(migrated.get_item(path)["content_hash"], compute_content_hash(path))

    def test_weighted_index_reflects_metadata_changed_by_other_sqlite_connection(self):
        path = self.folder / "data.pdf"
        self.db.upsert_item(path, ItemMeta(manual_tags=["private"], summary="old summary"))
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("UPDATE items SET summary = ''")
        conn.close()
        self.assertFalse(self.db.search("summary"))
        self.assertEqual(len(self.db.search("private", tags_and_name_only=True)), 1)

    def test_fine_prompt_includes_genres_and_exclusions_without_breaking_parser(self):
        reply = {"items": [{"index": 0, "summary": "【汇总目录】项目 + 提供材料入口",
                            "ai_tags": ["汇总目录", "项目", "材料入口"]}]}
        with patch("core.ai_client._run_doubao", return_value=json.dumps(reply, ensure_ascii=False)) as run:
            result = summarize_documents_batch([{"path": "目录.docx", "text": "正文"}])
        prompt = run.call_args.args[0]
        for genre in GENRE_TERMS:
            self.assertIn(genre, prompt)
        self.assertIn("严禁把顺带罗列", prompt)
        self.assertEqual(result["items"][0]["ai_tags"], reply["items"][0]["ai_tags"])

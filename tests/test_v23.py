import json
import os
import sqlite3
import subprocess
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from core import ai_client
from core.db import DocFinderDB
from core.extractor import extract_text
from core.full_scan import classify_candidates_with_ai
from core.library import ai_tag_documents
from core.models import ItemMeta

_METADATA = dict(summary="Verified summary", ai_tags=["AI"], doc_date="", doc_type="", entities=[])


def result(items, session_id):
    return dict(items=[dict(_METADATA, index=index) for index in range(len(items))],
                session_id=session_id)


class ClientV23Tests(unittest.TestCase):
    def test_resume_argument_and_response_session_with_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "doubao.exe"
            exe.touch()
            raw = json.dumps({"type": "result", "session_id": "new", "result": result([{}], None)}).encode()
            process = subprocess.CompletedProcess([], 0, raw, b"")
            with patch.object(ai_client, "WORK_DIR", tmp), patch.object(ai_client.subprocess, "run",
                                                                       return_value=process) as run:
                response = ai_client.summarize_documents_batch(
                    [{"path": "file.docx", "text": "a" * 1900}], str(exe), session_id="old")
        args = run.call_args.args[0]
        self.assertEqual(args[args.index("--resume") + 1], "old")
        self.assertIn("a" * 1800, run.call_args.kwargs["input"].decode())
        self.assertNotIn("a" * 1801, run.call_args.kwargs["input"].decode())
        self.assertEqual(response["session_id"], "new")
        self.assertEqual(response["items"], [dict(_METADATA, index=0)])

    def test_capacity_envelope_and_plain_captcha_stop_before_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "doubao.exe"
            exe.touch()
            outcomes = (
                subprocess.CompletedProcess([], 1, b'{"type":"result","is_error":true,"error":"capacity_exceeded"}', b""),
                subprocess.CompletedProcess([], 0, b"", b"captcha required"),
                subprocess.CompletedProcess([], 0, b"capacity_exceeded", b""),
            )
            for process in outcomes:
                with patch.multiple(ai_client, WORK_DIR=tmp, LOG_DIR=tmp):
                    with patch.object(ai_client.subprocess, "run", return_value=process) as run:
                        with self.assertRaises(ai_client.DoubaoError) as failure:
                            ai_client._run_doubao("prompt", str(exe))
                    self.assertTrue(failure.exception.is_rate_limited)
                    self.assertIn(ai_client.RATE_LIMIT_MESSAGE, str(failure.exception))
                    self.assertTrue(Path(failure.exception.log_path).is_file())
                    self.assertEqual(run.call_count, 1)

    def test_direct_read_receives_read_only_copy_and_preserves_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "original.doc"
            original = b"private sample"
            path.write_bytes(original)
            snapshots = []

            def run(prompt, **options):
                target = Path(options["read_directory"]) / "document.doc"
                snapshots.append(target)
                self.assertEqual(target.read_bytes(), original)
                self.assertIn(json.dumps(str(target), ensure_ascii=False), prompt)
                self.assertNotIn(str(path), prompt)
                self.assertEqual(os.stat(target).st_mode & 0o200, 0)
                return json.dumps({"type": "result", "session_id": "direct", "result": _METADATA})

            with patch.object(ai_client, "_run_doubao", side_effect=run):
                self.assertEqual(ai_client.direct_read_document(str(path))["session_id"], "direct")
            self.assertEqual(path.read_bytes(), original)
            self.assertFalse(snapshots[0].exists())

    def test_standard_library_extracts_basic_pdf_and_ignores_scanned_only(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.pdf"
            text = b"BT [(Quarterly) 15 ( report)] TJ (Notes) Tj ET"
            path.write_bytes(b"%PDF-1.6\n1 0 obj\n<< /Filter /FlateDecode >>\nstream\n" +
                             zlib.compress(text) + b"\nendstream\nendobj")
            self.assertEqual(extract_text(path, 1800), "Quarterly report\nNotes")
            path.write_bytes(b"%PDF-1.6\n1 0 obj\n<< /Subtype /Image >>\nstream\nimage\nendstream\nendobj")
            self.assertEqual(extract_text(path, 1800), "")


class PipelineV23Tests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.db_path = self.folder / "test.db"
        self.db = DocFinderDB(self.db_path)
        self.addCleanup(self.db.close)
        pause = patch("core.library.time.sleep")
        pause.start()
        self.addCleanup(pause.stop)

    def files(self, count):
        paths = []
        for index in range(count):
            path = self.folder / f"{index:03}.docx"
            path.write_bytes(b"nonempty test document")
            self.db.upsert_item(path, ItemMeta(manual_tags=["manual"]))
            paths.append(str(path))
        return paths

    def test_coarse_reuses_session_resets_after_300_and_stops_on_rate_limit(self):
        seen = []
        reported = []

        def cli(prompt, **kwargs):
            seen.append(kwargs.get("session_id"))
            if len(seen) == 22:
                raise ai_client.DoubaoError("capacity_exceeded", is_rate_limited=True)
            return json.dumps({"type": "result", "session_id": f"sid-{len(seen)}",
                               "result": {"ignored": list(range(15))}})

        paths = [{"path": f"{index:03}.pdf"} for index in range(340)]
        with patch("core.full_scan._run_doubao", side_effect=cli):
            with self.assertRaisesRegex(ai_client.DoubaoError, "已保存当前进度"):
                classify_candidates_with_ai(paths, on_batch=lambda _batch, done: reported.append(done))
        self.assertEqual(seen[0:2], [None, "sid-1"])
        self.assertEqual(seen[19:22], ["sid-19", None, "sid-21"])
        self.assertEqual(reported[-1], 315)

    def test_fine_dynamic_boxing_and_character_rotation(self):
        paths = self.files(75)
        seen = []

        def batch(items, _cli, *, session_id):
            seen.append((session_id, len(items), sum(len(item["text"]) for item in items)))
            return result(items, f"sid-{len(seen)}")

        with patch("core.library.extract_text", return_value="A" * 2500) as extract:
            with patch("core.library.summarize_documents_batch", side_effect=batch):
                done = ai_tag_documents(self.db, paths, None, force=True)
        self.assertEqual(done["done"], 75)
        self.assertTrue(all(4 <= size <= 8 and length <= 10_000 for _, size, length in seen))
        self.assertEqual(seen[0:2], [(None, 5, 9000), ("sid-1", 5, 9000)])
        self.assertEqual(seen[13][0], None)
        self.assertTrue(all(call.kwargs == {"max_chars": 1800} for call in extract.call_args_list))

    def test_fine_rotates_after_80_and_keeps_completed_work_when_rate_limited(self):
        paths = self.files(100)
        seen = []

        def batch(items, _cli, *, session_id):
            seen.append(session_id)
            if len(seen) == 12:
                raise ai_client.DoubaoError("429", is_rate_limited=True)
            return result(items, f"sid-{len(seen)}")

        progress = []
        with patch("core.library.extract_text", return_value="short"):
            with patch("core.library.summarize_documents_batch", side_effect=batch):
                with self.assertRaisesRegex(ai_client.DoubaoError, "额度不足"):
                    ai_tag_documents(self.db, paths, None, force=True,
                                     on_progress=lambda *args: progress.append(args))
        self.assertEqual((seen[9], seen[10], seen[11]), ("sid-9", None, "sid-11"))
        self.assertEqual(progress[-1][0], 88)
        self.assertEqual(len(self.db.search(ai_level="fine")), 88)
        self.assertEqual(len(self.db.search(ai_level="none")), 12)

    def test_empty_content_marks_read_failed_without_cli_and_preserves_metadata(self):
        path, = self.files(1)
        self.db.update_ai_meta(path, **_METADATA)
        with patch("core.library.extract_text", return_value="   "):
            with patch("core.library.summarize_documents_batch") as call:
                stats = ai_tag_documents(self.db, [path], None, force=True)
        call.assert_not_called()
        self.assertEqual(len(stats["failed"]), 1)
        row, = self.db.search(ai_level="read_failed")
        self.assertEqual(row["path"], path)
        self.assertEqual(row["summary"], _METADATA["summary"])
        self.assertEqual(row["manual_tags"], ["manual"])

    def test_v3_upgrade_retains_levels_and_fts_and_summary_is_single_file(self):
        first, peer = self.files(2)
        self.db.update_ai_meta(first, **_METADATA)
        self.db.update_ai_meta(peer, **_METADATA, ai_level="coarse")
        with sqlite3.connect(self.db_path) as old:
            old.execute("CREATE TEMP TABLE levels AS SELECT id, ai_level FROM items")
            old.execute("ALTER TABLE items DROP COLUMN ai_level")
            old.execute("ALTER TABLE items ADD COLUMN ai_level TEXT NOT NULL DEFAULT 'none' "
                        "CHECK(ai_level IN ('none','coarse','fine'))")
            old.execute("UPDATE items SET ai_level=(SELECT ai_level FROM levels WHERE id=items.id)")
            old.execute("PRAGMA user_version=3")
        old.close()
        migrated = DocFinderDB(self.db_path)
        self.addCleanup(migrated.close)
        with sqlite3.connect(self.db_path) as check:
            self.assertEqual(check.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            check.execute("INSERT INTO item_search(item_search, rank) VALUES ('integrity-check', 1)")
        check.close()
        self.assertEqual(migrated.get_item(first)["ai_level"], "fine")
        self.assertEqual(migrated.get_item(peer)["ai_level"], "coarse")
        before = migrated.get_item(peer)
        with patch("core.db.write_meta", return_value=False) as ads:
            self.assertTrue(migrated.update_manual_summary(first, "Unique new summary"))
            ads.assert_called_once()
        self.assertFalse(migrated.update_manual_summary(self.folder / "missing.docx", "x"))
        self.assertEqual(migrated.get_item(peer), before)
        self.assertEqual(migrated.get_item(first)["manual_tags"], ["manual"])
        with sqlite3.connect(self.db_path) as check:
            self.assertEqual(check.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            check.execute("INSERT INTO item_search(item_search, rank) VALUES ('integrity-check', 1)")
        check.close()
        self.assertEqual(migrated.get_item(first)["ai_level"], "fine")
        self.assertEqual([row["path"] for row in migrated.search("Unique")], [first])
        self.assertTrue(migrated.mark_read_failed(first))
        self.assertEqual(migrated.search(ai_level="read_failed")[0]["path"], first)

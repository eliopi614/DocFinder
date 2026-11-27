from concurrent.futures import ThreadPoolExecutor
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
import zipfile
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core import ai_client, extractor, library, scanner
from core.config import load_config, save_config
from core.db import DocFinderDB
from core.library import ai_tag_documents
from core.models import ItemMeta
from core.quota import QuotaTracker
from scripts import db_maintenance
from ui import app_icon, onboarding, tray_app


class V274QrDiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def _write_png(self, rel: str, size: int = 512) -> Path:
        p = self.base / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * size)
        return p

    def test_finds_nested_qr_png_up_to_depth_2(self):
        since = time.time() - 5.0
        primary = self.base / "cwd"
        primary.mkdir()
        temp_root = self.base / "temp"
        nested = self._write_png("temp/doubao-login-123/sub/auth.png")
        too_deep = self._write_png("temp/doubao-login-123/sub/deep/qr_newer.png")
        os.utime(too_deep, (time.time() + 10, time.time() + 10))
        skipped = self._write_png("temp/node_modules/doubao_qr.png")
        os.utime(skipped, (time.time() + 20, time.time() + 20))

        found = onboarding._find_recent_qr_png([str(primary), str(temp_root)], since)
        self.assertEqual(os.path.normcase(found), os.path.normcase(str(nested)))

    def test_ignores_small_or_unrelated_png_in_secondary_dir(self):
        since = time.time() - 5.0
        primary = self.base / "cwd"
        primary.mkdir()
        temp_root = self.base / "temp"
        self._write_png("temp/random_dir/wallpaper.png", size=1024)
        self._write_png("temp/doubao_tiny.png", size=100)

        self.assertIsNone(onboarding._find_recent_qr_png([str(primary), str(temp_root)], since))


class V274DirectReadSessionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.db = DocFinderDB(self.base / "index.db")
        self.addCleanup(self.db.close)

    def _make_pdf(self, name: str) -> str:
        p = self.base / name
        p.write_bytes(b"%PDF-1.6\n1 0 obj\n<< /Subtype /Image >>\nendobj\n")
        self.db.upsert_item(str(p), ItemMeta())
        return str(p)

    def test_direct_read_reuses_session_and_rotates_after_20(self):
        paths = [self._make_pdf(f"scan_{i:02d}.pdf") for i in range(21)]
        seen_sessions = []
        seen_work_dirs = []

        def fake_direct(path, exe, *, session_id=None, work_dir=None):
            seen_sessions.append(session_id)
            seen_work_dirs.append(work_dir)
            sid = session_id or f"sess-{len(seen_sessions)}"
            return {
                "summary": "【合同协议】测试摘要",
                "ai_tags": ["合同协议"],
                "doc_date": "",
                "doc_type": "合同协议",
                "entities": [],
                "session_id": sid,
            }

        with patch("core.library.direct_read_document", side_effect=fake_direct), \
             patch("core.library.time.sleep"):
            stats = ai_tag_documents(self.db, paths, "doubao.exe", force=True, ai_level="direct")

        self.assertEqual(stats["done"], 21)
        self.assertEqual(stats["failed"], [])
        self.assertIsNone(seen_sessions[0])
        self.assertTrue(all(s == "sess-1" for s in seen_sessions[1:20]))
        self.assertIsNone(seen_sessions[20])
        # The caller reuses only the session; direct_read_document owns its sandbox.
        self.assertEqual(seen_work_dirs, [None] * 21)

    def test_direct_read_shared_work_dir_cleans_temporary_copy(self):
        pdf = self._make_pdf("single.pdf")
        shared = self.base / "shared_sandbox"
        shared.mkdir()
        captured_dir = []

        def fake_run(prompt, **kwargs):
            captured_dir.append(kwargs.get("read_directory"))
            return '{"type":"result","is_error":false,"result":"{\\"summary\\":\\"【合同协议】摘要\\",\\"ai_tags\\":[\\"合同协议\\"]}","session_id":"s-direct"}'

        with patch.object(ai_client, "_run_doubao", side_effect=fake_run):
            out = ai_client.direct_read_document(pdf, "doubao.exe", session_id="s-prev", work_dir=str(shared))

        self.assertEqual(out["session_id"], "s-direct")
        self.assertEqual([Path(path).parent for path in captured_dir], [shared])
        self.assertFalse(Path(captured_dir[0]).exists())
        self.assertEqual(list(shared.iterdir()), [])


class V274UiThrottleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.db_path = self.base / "index.db"
        self.cfg_path = self.base / "config.json"
        save_config(self.cfg_path, {"onboarding_done": True, "watch_dirs": [str(self.base)]})
        with patch.object(tray_app.DocFinderApp, "_setup_tray"), \
             patch.object(tray_app.DocFinderApp, "_config_path", return_value=str(self.cfg_path)):
            self.app = tray_app.DocFinderApp(db_path=str(self.db_path))
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        self.app._closed = True
        for job_attr in ("_version_job", "_event_job", "_search_job", "_onboarding_job", "_quit_job"):
            job = getattr(self.app, job_attr, None)
            if job:
                try:
                    self.app.root.after_cancel(job)
                except tk.TclError:
                    pass
        if self.app.db is not None:
            self.app.db.close()
        self.app.root.destroy()

    def test_completion_preserves_progress_in_same_event_tick(self):
        self.app._tag_level = "fine"
        self.app._tag_stop = threading.Event()
        self.app._post(self.app._ai_progress, 1000, 1000, 0, 0)
        self.app._post(self.app._ai_tag_finished, 1000, [], False, "")
        self.app.root.after_cancel(self.app._event_job)
        self.app._poll_events()
        self.assertEqual(self.app.feedback.progress_state[:2], (1000, 1000))

    def test_main_quit_requests_login_cancel_before_destroying_gui(self):
        wizard = Mock()
        wizard.login_stop = threading.Event()
        self.app._onboarding_win = wizard
        try:
            self.app._quit()
            self.assertTrue(wizard.login_stop.is_set())
            self.assertFalse(self.app._closed)
        finally:
            if self.app._quit_job is not None:
                self.app.root.after_cancel(self.app._quit_job)
            self.app._onboarding_win = None

    def test_refresh_deadline_defers_pending_database_work(self):
        self.app._pending_results_refresh = True
        with patch.object(self.app, "_refresh_results") as refresh:
            self.app._flush_pending_ui(deadline=time.monotonic() - 1)
        refresh.assert_not_called()
        self.assertTrue(self.app._pending_results_refresh)

    def test_version_title_is_v274(self):
        self.assertIn("V3.0.0", self.app.root.title())

    def test_poll_events_throttles_and_coalesces_read_failed_storm(self):
        # Simulate 120 rapid read_failed events + 20 progress events
        for i in range(120):
            p = str(self.base / f"scan_{i}.pdf")
            self.app._post(self.app._ai_tag_item_done, p, "本地未提取到正文，可选择 AI 直读。")
        for i in range(1, 21):
            self.app._post(self.app._ai_progress, i * 6, 120, 0, 0)

        self.app.state_filter.set("read_failed")
        with patch.object(self.app, "_refresh_overview") as mock_overview, \
             patch.object(self.app, "_refresh_results", return_value=True) as mock_results:
            self.app._last_ui_flush = 0.0
            self.app._poll_events()
            # At most 40 events processed per tick, so queue still has remaining events
            self.assertFalse(self.app._events.empty())
            # Heavy refreshes are coalesced to at most 1 per 80ms window
            self.assertLessEqual(mock_overview.call_count, 1)
            self.assertLessEqual(mock_results.call_count, 1)

            # Immediate second poll within 80ms should not trigger another heavy refresh
            self.app._poll_events()
            self.assertLessEqual(mock_overview.call_count, 1)
            self.assertLessEqual(mock_results.call_count, 1)


class V274RegressionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def indexed(self):
        db = DocFinderDB(self.root / "index.db")
        self.addCleanup(db.close)
        return db

    def document(self, name, payload):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
        return path

    def test_direct_locked_copy_is_isolated_and_copy_failure_is_cleaned(self):
        path = self.document("document.pdf", b"private")
        seen = []
        blocked_copy = None

        def reply(prompt, **kwargs):
            nonlocal blocked_copy
            folder = Path(kwargs["read_directory"])
            copy, = folder.iterdir()
            seen.append(folder)
            if len(seen) == 1:
                blocked_copy = copy
            return '{"summary":"ok"}'

        original_remove = ai_client.shutil.rmtree

        def remove(folder, *args, **kwargs):
            if blocked_copy and Path(folder) == blocked_copy.parent:
                raise PermissionError("simulated file in use")
            return original_remove(folder, *args, **kwargs)

        with self.assertLogs("core.ai_client", level="WARNING"), \
             patch.object(ai_client, "_run_doubao", side_effect=reply), \
             patch.object(ai_client.shutil, "rmtree", side_effect=remove):
            for _ in range(2):
                self.assertEqual(ai_client.direct_read_document(path, work_dir=self.root)["summary"], "ok")
        self.assertNotEqual(*seen)
        self.assertTrue(blocked_copy.exists())
        self.assertFalse(seen[1].exists())

        def partial(_source, destination):
            Path(destination).write_bytes(b"partial")
            raise OSError("copy failed")

        with patch.object(ai_client.shutil, "copyfile", side_effect=partial):
            with self.assertRaisesRegex(OSError, "copy failed"):
                ai_client.direct_read_document(path, work_dir=self.root)
        self.assertCountEqual(self.root.iterdir(), [path, seen[0]])

    def test_expired_session_retries_the_same_document_once(self):
        db = self.indexed()
        paths = [str(self.document(f"{n}.pdf", b"%PDF-1.4 fixture")) for n in range(3)]
        for path in paths:
            db.upsert_item(path, ItemMeta())
        result = dict(summary="ok", ai_tags=[], doc_date="", doc_type="", entities=[], session_id="initial")
        fresh = dict(result, session_id="new")
        replies = [result, ai_client.SessionExpiredError("expired"), fresh, fresh]
        with patch.object(library, "direct_read_document", side_effect=replies) as read, \
             patch.object(library.time, "sleep"):
            self.assertEqual(library.ai_tag_documents(db, paths, "mock", ai_level="direct", force=True),
                             dict(done=3, failed=[]))
        self.assertEqual([call.args[0] for call in read.call_args_list], [paths[0], paths[1], paths[1], paths[2]])
        self.assertEqual([call.kwargs.get("session_id") for call in read.call_args_list],
                         [None, "initial", None, "new"])

    def test_coarse_resets_session_after_failed_batch(self):
        from core import full_scan

        classified = dict(work_confirmed=[], need_review=[], ignored=[])
        with patch.object(full_scan, "_classify_batch", side_effect=[
            (classified, "old"), ai_client.DoubaoError("expired", log_path="mock"), (classified, "new"),
        ]) as classify, patch.object(full_scan.time, "sleep"):
            full_scan.classify_candidates_with_ai(
                [{"path": p} for p in ("a.pdf", "b.pdf", "c.pdf")], batch_size=1)
        self.assertEqual([call.kwargs["session_id"] for call in classify.call_args_list],
                         [None, "old", None])

    def test_qr_magic_and_windows_directory_junction(self):
        valid = self.document("qr.png", onboarding._PNG_MAGIC + b"x" * 300)
        self.document("unrelated.png", b"invalid" * 50)
        self.assertEqual(onboarding._find_recent_qr_png([str(self.root)], 0), str(valid))
        with patch.object(onboarding, "_plain_path", side_effect=PermissionError("denied")):
            self.assertIsNone(onboarding._find_recent_qr_png([str(self.root)], 0))
        if os.name == "nt":
            link = self.root / "loop"
            subprocess.run([os.environ["COMSPEC"], "/d", "/c", "mklink", "/J", str(link), str(self.root)],
                           capture_output=True, check=True, timeout=5)
            try:
                self.assertEqual(onboarding._find_recent_qr_png([str(self.root)], 0), str(valid))
            finally:
                os.rmdir(link)

    def test_fast_login_exit_still_publishes_png_and_diagnostic(self):
        png = onboarding._PNG_MAGIC + b"x" * 300 + onboarding._PNG_END
        command = [sys.executable, "-c",
                   f"from pathlib import Path; Path('qr.png').write_bytes({png!r}); print('test diagnostic'); raise SystemExit(7)"]
        events = []
        with patch.object(onboarding, "_cli_command", return_value=(command, None)):
            code, detail = onboarding._run_png_login("mock.exe", str(self.root), events.append, timeout=10)
        self.assertEqual(code, 7)
        self.assertIn("test diagnostic", detail)
        self.assertEqual(events, [png])

    def test_login_timeout_reports_reason(self):
        command = [sys.executable, "-c", "import time; time.sleep(20)"]
        with patch.object(onboarding, "_cli_command", return_value=(command, None)):
            code, detail = onboarding._run_png_login("mock.exe", str(self.root), Mock(), timeout=0.3)
        self.assertNotEqual(code, 0)
        self.assertIn("超时", detail)

    def test_login_cancel_terminates_cmd_descendant(self):
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes

        child = self.root / "child.py"
        child.write_text("import os,time; from pathlib import Path\n"
                         "Path('child.pid').write_text(str(os.getpid()))\ntime.sleep(20)\n", encoding="utf-8")
        shim = self.root / "cli.cmd"
        shim.write_bytes(b'@echo off\r\n"%DOCFINDER_TEST_PY%" child.py\r\n')
        stop = threading.Event()
        pid_path = self.root / "child.pid"

        def cancel():
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and not pid_path.exists():
                time.sleep(0.025)
            stop.set()

        watcher = threading.Thread(target=cancel)
        watcher.start()
        try:
            with patch.dict(os.environ, DOCFINDER_TEST_PY=sys.executable):
                code, detail = onboarding._run_png_login(str(shim), str(self.root), Mock(),
                                                         cancelled=stop, timeout=10)
        finally:
            watcher.join(10)
        self.assertNotEqual(code, 0)
        self.assertIn("已取消", detail)
        pid = int(pid_path.read_text())
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel.OpenProcess(0x100000, False, pid)
        if handle:
            try:
                self.assertEqual(kernel.WaitForSingleObject(handle, 2000), 0)
            finally:
                kernel.CloseHandle(handle)
        else:
            self.assertEqual(ctypes.get_last_error(), 87)

    def test_sync_hashes_outside_writer_and_resets_empty_state(self):
        db = self.indexed()
        path = self.document("changed.pdf", b"")
        db.upsert_item(path, ItemMeta(manual_tags=["kept"]))
        db.mark_empty(path)
        path.write_bytes(b"new content")
        hashing = threading.Event()
        query_done = threading.Event()
        real_hash = scanner.compute_content_hash

        def digest(path):
            hashing.set()
            if not query_done.wait(5):
                raise AssertionError("query blocked behind hash")
            return real_hash(path)

        with patch.object(scanner, "compute_content_hash", side_effect=digest):
            with ThreadPoolExecutor(2) as workers:
                sync = workers.submit(scanner.sync_directories, db, [str(self.root)])
                try:
                    self.assertTrue(hashing.wait(3))
                    self.assertEqual(len(workers.submit(db.search).result(2)), 1)
                finally:
                    query_done.set()
                sync.result(5)
        row = db.get_item(path)
        self.assertEqual((row["ai_level"], row["manual_tags"]), ("none", ["kept"]))
        db.mark_empty(path)
        db_maintenance._reset_ai_rows(db._connection, False, True)
        self.assertEqual(db.get_item(path)["ai_level"], "none")

    def test_busy_import_returns_per_file_failure(self):
        db = self.indexed()
        other = DocFinderDB(self.root / "index.db")
        self.addCleanup(other.close)
        other._connection.execute("PRAGMA busy_timeout=50")
        first = self.document("one.pdf", b"one")
        second = self.document("two.pdf", b"two")
        with db._transaction():
            result = library.import_documents(other, [{"path": first}, {"path": second}])
        self.assertEqual(result["failed"], [str(first), str(second)])

    def test_same_name_different_content_and_verified_word_pdf_conversion(self):
        db = self.indexed()
        first = self.document("one/Report.pdf", b"%PDF-1.4 different")
        second = self.document("two/Report.pdf", b"%PDF-1.4 another")
        for path in (first, second):
            db.upsert_item(path, ItemMeta())

        def summarize(items, _exe, **_):
            return {"items": [dict(index=i, summary=item["text"], ai_tags=[], doc_date="",
                                   doc_type="", entities=[]) for i, item in enumerate(items)]}

        with patch.object(library, "extract_text", side_effect=lambda path, **_: Path(path).read_text()), \
             patch.object(library, "summarize_documents_batch", side_effect=summarize):
            result = library.ai_tag_documents(db, [str(first), str(second)], "mock", force=True)
        self.assertEqual(result["done"], 2)
        self.assertNotEqual(db.get_item(first)["summary"], db.get_item(second)["summary"])

        pdf = self.document("converted/contract.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nstream\n"
                            b"BT (Contract terms) Tj ET\nendstream\nendobj\n")
        docx = self.root / "contract.docx"
        with zipfile.ZipFile(docx, "w") as archive:
            archive.writestr("word/document.xml",
                             '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                             '<w:body><w:p><w:r><w:t>Contract terms</w:t></w:r></w:p></w:body></w:document>')
        self.assertEqual(list(library._verified_read_groups([str(pdf), str(docx)])), [[str(docx), str(pdf)]])

    def test_wrong_config_types_and_unknown_consent_default(self):
        path = self.document("config.json", b'{"config_version":2,"onboarding_done":true,"watch_dirs":null,"doubao_exe":4}')
        loaded = load_config(path)
        self.assertFalse(loaded["ai_consent_granted"])
        self.assertIsInstance(loaded["watch_dirs"], list)
        self.assertIsInstance(loaded["doubao_exe"], str)

    def test_ads_failures_and_partial_batch_have_independent_outcomes(self):
        db = self.indexed()
        first = str(self.document("one.pdf", b"one"))
        second = str(self.document("two.pdf", b"two"))
        for path in (first, second):
            db.upsert_item(path, ItemMeta())
        warnings = []
        with patch("core.db.write_meta", return_value=False):
            db.update_ai_meta(first, "AI", [], "", "", [], on_ads_failure=warnings.append)
            self.assertTrue(db.update_manual_summary(first, "manual", on_ads_failure=warnings.append))
        self.assertEqual(warnings, [first, first])
        self.assertEqual(db.get_item(first)["summary"], "manual")
        upsert = db._upsert

        def write(path, *args, **kwargs):
            if path == second:
                raise sqlite3.OperationalError("simulated write failure")
            return upsert(path, *args, **kwargs)

        with patch.object(db, "_upsert", side_effect=write):
            result = db.batch_update_tags([first, second], ["tag"])
        self.assertEqual(result["updated_paths"], [first])
        self.assertEqual(result["failed"], [(second, "simulated write failure")])
        self.assertEqual(db.get_item(first)["manual_tags"], ["tag"])
        self.assertEqual(db.get_item(second)["manual_tags"], [])

    def test_distinct_file_middles_and_legacy_sample_hash_never_fold(self):
        db = self.indexed()
        paths = [self.document(f"{n}.pdf", b"a" * 4096 + bytes([n]) + b"z" * 4096) for n in range(2)]
        for path in paths:
            db.upsert_item(path, ItemMeta())
        self.assertEqual(len(db.search(fold_duplicates=True)), 2)
        with db._connection:
            db._connection.execute("UPDATE items SET content_hash = 'legacy-sample'")
        self.assertEqual(len(db.search(fold_duplicates=True)), 2)
        scanner.sync_directories(db, [str(self.root)])
        self.assertTrue(all(db.get_item(path)["content_hash"].startswith("sha256:") for path in paths))

    def test_quota_instances_merge_increments(self):
        path = self.root / "quota.json"
        trackers = [QuotaTracker(path), QuotaTracker(path)]
        for tracker in trackers:
            with tracker.task("fine") as task:
                task.record_call(10)
        self.assertEqual(QuotaTracker(path).today()["calls"], 2)

    def test_pdf_encrypt_uses_structural_dictionary(self):
        body = (b"%PDF-1.4\n1 0 obj\n<<>>\nstream\nBT (literal /Encrypt phrase) Tj ET\n"
                b"endstream\nendobj\n")
        document = self.document("normal.pdf", body)
        self.assertEqual(extractor.extract_text(document), "literal /Encrypt phrase")
        document.write_bytes(body + b"trailer\n<< /Encrypt 9 0 R >>\n%%EOF")
        self.assertEqual(extractor.extract_text(document), "")

    def test_launchers_keep_cp936_crlf_and_forward_python_result(self):
        if os.name != "nt":
            return
        fixture = self.root / "main.py"
        fixture.write_text("raise SystemExit(19)\n", encoding="utf-8")
        source = Path(__file__).resolve().parents[1]
        env = dict(os.environ, PATH=os.pathsep.join((str(Path(sys.executable).parent), os.environ["PATH"])))
        for name, arguments in (("Start-DocFinder.bat", []), ("Tag-Files.bat", ["fixture.pdf"])):
            with self.subTest(name=name):
                launcher = self.root / name
                shutil.copyfile(source / name, launcher)
                raw = launcher.read_bytes()
                self.assertTrue(raw.decode("cp936"))
                self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
                done = subprocess.run([os.environ["COMSPEC"], "/d", "/c", name, *arguments],
                                      cwd=self.root, env=env, input=b"\r\n", capture_output=True, timeout=15)
                self.assertEqual(done.returncode, 19)
                self.assertIn(b"Python failed", done.stdout)

    def test_quota_writers_in_separate_processes_keep_both_increments(self):
        stats = self.root / "quota.json"
        ready = [self.root / f"ready{number}" for number in range(2)]
        gate = self.root / "go"
        code = """import sys, time
from pathlib import Path
from core.quota import QuotaTracker
tracker = QuotaTracker(sys.argv[1])
Path(sys.argv[2]).touch()
deadline = time.monotonic() + 8
while not Path(sys.argv[3]).exists():
    if time.monotonic() > deadline:
        raise TimeoutError("test gate")
    time.sleep(0.01)
with tracker.task("fine") as task:
    task.record_call(10)
if tracker.last_error:
    raise RuntimeError(tracker.last_error)
"""
        children = []
        try:
            for marker in ready:
                children.append(subprocess.Popen([sys.executable, "-c", code, str(stats), str(marker), str(gate)]))
            deadline = time.monotonic() + 6
            while not all(marker.exists() for marker in ready) and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(all(marker.exists() for marker in ready))
            gate.touch()
            for child in children:
                self.assertEqual(child.wait(timeout=10), 0)
        finally:
            for child in children:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        self.assertEqual(QuotaTracker(stats).today()["calls"], 2)

    def test_exact_tray_match_with_mock_registry(self):
        import winreg

        install = self.root / "active"
        values = iter([(str(self.root / "other" / "DocFinder.exe"), 1),
                       (str(install / "DocFinder.exe").upper(), 1)])
        with patch.object(winreg, "OpenKey"), \
             patch.object(winreg, "QueryInfoKey", return_value=(2, 0, 0)), \
             patch.object(winreg, "EnumKey", side_effect=["other", "active"]), \
             patch.object(winreg, "QueryValueEx", side_effect=values), \
             patch.object(winreg, "SetValueEx") as set_value:
            self.assertTrue(app_icon.promote_tray_icon(str(install)))
        set_value.assert_called_once()


if __name__ == "__main__":
    unittest.main()

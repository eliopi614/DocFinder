import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import ai_client
from core.config import ai_allowed, save_config
from core.quota import QuotaTracker


class QuotaTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.path = self.base / "stats.json"
        self.tracker = QuotaTracker(self.path)
        self.exe = self.base / "doubao.exe"
        self.exe.touch()

    def test_new_and_legacy_config_and_explicit_revocation(self):
        config = self.base / "config.json"
        self.assertFalse(ai_allowed(config))
        config.write_text('{"onboarding_done":true}', encoding="utf-8")
        self.assertTrue(ai_allowed(config))
        save_config(config, {"onboarding_done": True, "ai_consent_granted": False})
        self.assertFalse(ai_allowed(config))
        config.write_text('{"ai_consent_granted":"true"}', encoding="utf-8")
        self.assertFalse(ai_allowed(config))

    def test_real_invocation_hooks_count_prompt_characters_and_balance_delta(self):
        def reply(**fields):
            return subprocess.CompletedProcess([], 0, json.dumps(dict(
                type="result", result={"summary": "private"}, **fields)).encode(), b"")

        with patch.object(ai_client, "WORK_DIR", str(self.base)):
            with patch.object(ai_client.subprocess, "run", side_effect=[
                reply(credits=20, usage=4), reply(credits=17, usage=5),
            ]):
                with self.tracker.task("fine") as job:
                    ai_client._run_doubao("first", str(self.exe))
                    ai_client._run_doubao("second\ud800", str(self.exe))
                    job.files = 3
        state = QuotaTracker(self.path).today()
        self.assertEqual((state["calls"], state["files"], state["input_chars"]), (2, 3, 11))
        self.assertEqual(state["last"]["balance_change"], {"credits": 3})
        self.assertEqual(state["last"]["usage"], {"usage": 9})
        saved = self.path.read_text(encoding="utf-8")
        self.assertNotIn("private", saved)
        self.assertNotIn("second", saved)

    def test_single_balance_or_model_content_does_not_fabricate_a_delta(self):
        with self.tracker.task("inventory") as job:
            job.record_call(20)
            job.record_output('{"type":"result","credits":19,"result":{"quota":1000,"usage":200}}')
        result = self.tracker.today()
        self.assertEqual(result["last"]["balance_change"], {})
        self.assertEqual(result["last"]["usage"], {})
        with self.tracker.task("search") as job:
            job.record_call(40)
            job.record_output('[cli-log] run\n{"type":"result","quota":{"before":80,"after":72}}')
        self.assertEqual(self.tracker.today()["last"]["balance_change"], {"quota": 8})
        self.assertEqual([task["kind"] for task in json.loads(self.path.read_text())["tasks"]],
                         ["inventory", "search"])

    def test_revocation_before_fallback_prevents_another_subprocess(self):
        with patch.object(ai_client, "WORK_DIR", str(self.base)):
            failure = subprocess.CompletedProcess([], 1, b"", b"stdin not supported")
            with patch.object(ai_client.subprocess, "run", return_value=failure) as run:
                with self.tracker.task("coarse", allowed=lambda: run.call_count == 0):
                    with self.assertRaisesRegex(ai_client.DoubaoError, "AI 功能已关闭"):
                        ai_client._run_doubao("test", str(self.exe))
        self.assertEqual(run.call_count, 1)
        self.assertEqual(self.tracker.today()["calls"], 1)

    def test_denied_job_never_invokes_subprocess_or_writes_stats(self):
        with patch.object(ai_client, "WORK_DIR", str(self.base)):
            with patch.object(ai_client.subprocess, "run") as run:
                with self.tracker.task("search", allowed=lambda: False):
                    with self.assertRaises(ai_client.DoubaoError):
                        ai_client._run_doubao("test", str(self.exe))
        run.assert_not_called()
        self.assertFalse(self.path.exists())

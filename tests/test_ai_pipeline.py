import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from core import ai_client, full_scan
from core.extractor import extract_text

FIXTURES = Path(__file__).with_name("fixtures")
SUMMARY = {"summary": "合同摘要", "ai_tags": ["采购"], "doc_type": "合同"}
SECTIONS = ("work_confirmed", "need_review", "ignored")


def envelope(value, **kwargs):
    return json.dumps(dict(type="result", result=value, **kwargs), ensure_ascii=False)


class AIClientTests(unittest.TestCase):
    def test_result_string_with_code_fence_and_competing_object(self):
        raw = envelope('前言 {"unrelated":true}\n```json\n' + json.dumps(SUMMARY) + '\n```\n后记')
        self.assertEqual(ai_client.extract_json_object(raw, SUMMARY), SUMMARY)

    def test_result_object(self):
        self.assertEqual(ai_client.extract_json_object(envelope(SUMMARY), SUMMARY), SUMMARY)

    def test_result_list_keeps_object_boundaries(self):
        raw = envelope([dict(text="前言"), SUMMARY])
        self.assertEqual(ai_client.extract_json_object(raw, SUMMARY), SUMMARY)

    def test_multilayer_json_strings(self):
        nested = json.dumps(json.dumps(SUMMARY, ensure_ascii=False), ensure_ascii=False)
        self.assertEqual(ai_client.extract_json_object(envelope(nested), SUMMARY), SUMMARY)

    def test_log_lines_and_stream_json(self):
        raw = '[cli-chat] test\n{"type":"start"}\n' + envelope(SUMMARY) + '\n[cli-chat] end'
        self.assertEqual(ai_client.extract_json_object(raw, SUMMARY), SUMMARY)

    def test_cli_error_envelope_raises(self):
        with self.assertRaisesRegex(ai_client.DoubaoError, "账户不可用"):
            ai_client.unwrap_cli_output(envelope("账户不可用", is_error=True))

    def test_salvages_only_complete_entries_after_truncation(self):
        # Recreate the V1.3 structure and mid-item truncation described in DESIGN-V2.0.
        raw = envelope('{"ignored":[{"index":"2","summary":"含99"},3],'
                       '"work_confirmed":[{"suggested_folder":"合同","index":0,'
                       '"suggested_tags":["采购"],"summary":"采购摘要"},{"index":1,"summary":"截')
        recovered = ai_client.salvage_classification(raw)
        self.assertEqual([item["index"] for item in recovered["work_confirmed"]], [0])
        self.assertEqual(recovered["ignored"], [{"index": "2", "summary": "含99"}, 3])

    def test_unparseable_summary_logs_raw_response(self):
        raw = envelope("无有效结构")
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(ai_client, "LOG_DIR", str(Path(folder) / "data" / "logs")):
                with patch.object(ai_client, "_run_doubao", return_value=raw):
                    with self.assertRaisesRegex(ai_client.DoubaoError, "回复开头：无有效结构") as error:
                        ai_client.summarize_document("sample.pdf", "")
            log = Path(error.exception.log_path)
            self.assertTrue(log.name.startswith("parse_fail_raw_"))
            self.assertEqual(log.read_text(encoding="utf-8"), raw)

    def test_real_summary_fixture(self):
        raw = (FIXTURES / "doubao_summary.txt").read_text(encoding="utf-8")
        self.assertEqual(json.loads(raw)["type"], "result")
        with patch.object(ai_client, "_run_doubao", return_value=raw):
            data = ai_client.summarize_document("示例设备采购会议纪要.docx", "示例")
        self.assertIn("显示器", data["summary"])
        self.assertTrue(data["ai_tags"])

    def test_stdin_unsupported_falls_back_to_list_argv(self):
        prompt = '需要保留的 "引号" 和中文'
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "doubao.exe"
            exe.touch()
            failed = subprocess.CompletedProcess([], 1, b"", b"stdin is not supported")
            success = subprocess.CompletedProcess([], 0, envelope(SUMMARY).encode(), b"")
            with patch.object(ai_client, "WORK_DIR", folder):
                with patch.object(ai_client.subprocess, "run", side_effect=[failed, success]) as run:
                    self.assertEqual(ai_client.extract_json_object(ai_client._run_doubao(prompt, str(exe)), SUMMARY), SUMMARY)
        stdin_call, argv_call = run.call_args_list
        self.assertEqual(stdin_call.args[0][-2:], ["-p", "-"])
        self.assertEqual(stdin_call.kwargs["input"], prompt.encode("utf-8"))
        self.assertEqual(argv_call.args[0][-2:], ["-p", prompt])
        self.assertEqual(argv_call.kwargs["stdin"], subprocess.DEVNULL)

    def test_nonzero_exit_with_stdout_is_failure_and_logs(self):
        failure = subprocess.CompletedProcess([], 7, envelope(SUMMARY).encode(), b"service failure")
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "doubao.exe"
            exe.touch()
            with patch.multiple(ai_client, LOG_DIR=folder, WORK_DIR=folder):
                with patch.object(ai_client.subprocess, "run", return_value=failure) as run:
                    with self.assertRaisesRegex(ai_client.DoubaoError, "退出码 7") as error:
                        ai_client._run_doubao("test", str(exe))
            self.assertEqual(run.call_count, 1)
            self.assertIn("service failure", Path(error.exception.log_path).read_text(encoding="utf-8"))

    def test_parse_nl_query_new_category(self):
        with patch.object(ai_client, "_run_doubao", return_value='{"keywords":["预算"],"category":"excel"}'):
            self.assertEqual(ai_client.parse_nl_query("预算表")["category"], "excel")

    def test_extractor_reads_docx_without_dependencies(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.docx"
            with zipfile.ZipFile(path, "w") as package:
                package.writestr("word/document.xml",
                                 '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                                 '<w:body><w:p><w:r><w:t>示例采购</w:t></w:r></w:p></w:body></w:document>')
            self.assertIn("示例采购", extract_text(path))


class ClassificationTests(unittest.TestCase):
    def candidates(self, count):
        return [dict(path=f"example/{index}.pdf", name=f"{index}.pdf") for index in range(count)]

    def test_batches_are_capped_at_fifteen_and_prompt_is_compact(self):
        calls = []
        raw = envelope(dict(work_confirmed=[dict(index="0", suggested_tags=["A", "a", "B", "C", "D"],
                                               summary="样" * 90)], need_review=[], ignored=[{"index": "1"}]))
        with patch.object(full_scan, "_run_doubao", return_value=raw) as run:
            result = full_scan.classify_candidates_with_ai(self.candidates(31), batch_size=100,
                                                          on_batch=lambda _, count: calls.append(count))
        self.assertEqual(calls, [15, 30, 31])
        self.assertEqual([item["name"] for item in result["work_confirmed"]], ["0.pdf", "15.pdf", "30.pdf"])
        self.assertEqual([item["name"] for item in result["ignored"]], ["1.pdf", "16.pdf"])
        self.assertEqual(result["work_confirmed"][0]["suggested_tags"], ["A", "B", "C"])
        self.assertEqual(result["work_confirmed"][0]["summary"], "样" * 80)
        prompt = run.call_args_list[0].args[0]
        self.assertNotIn("suggested_folder", prompt)
        self.assertNotIn("example/", prompt)
        self.assertNotIn("15.pdf", prompt)

    def test_one_bad_batch_logs_and_keeps_later_results(self):
        success = envelope(dict(work_confirmed=[dict(index=0)]))
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(ai_client, "LOG_DIR", folder):
                with patch.object(full_scan, "_run_doubao", side_effect=["unparseable", success]):
                    result = full_scan.classify_candidates_with_ai(self.candidates(16))
            self.assertEqual(len(result["need_review"]), 15)
            self.assertEqual(len(result["work_confirmed"]), 1)
            self.assertEqual(len(result["errors"]), 1)
            log, = Path(folder).glob("parse_fail_raw_*.txt")
            self.assertEqual(log.read_text(encoding="utf-8"), "unparseable")
            self.assertIn(str(log), result["need_review"][0]["reason"])

    def test_all_failed_batches_raise_with_logs(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(ai_client, "LOG_DIR", folder):
                with patch.object(full_scan, "_run_doubao", return_value='{"ignored":[999]}'):
                    with self.assertRaisesRegex(ai_client.DoubaoError, "所有已执行") as error:
                        full_scan.classify_candidates_with_ai(self.candidates(16))
            self.assertEqual(len(list(Path(folder).glob("parse_fail_raw_*.txt"))), 2)
            self.assertIn(folder, str(error.exception))

    def test_cancel_between_batches(self):
        raw = envelope(dict(ignored=[0]))
        with patch.object(full_scan, "_run_doubao", return_value=raw) as run:
            decisions = iter([False, True])
            result = full_scan.classify_candidates_with_ai(self.candidates(16), cancelled=lambda: next(decisions))
        self.assertEqual(run.call_count, 1)
        self.assertEqual(len(result["need_review"]) + len(result["ignored"]), 15)

    def test_real_classification_fixture(self):
        raw = (FIXTURES / "doubao_classification.txt").read_text(encoding="utf-8")
        self.assertEqual(json.loads(raw)["type"], "result")
        with patch.object(full_scan, "_run_doubao", return_value=raw):
            result = full_scan.classify_candidates_with_ai(self.candidates(15))
        self.assertEqual([len(result[key]) for key in SECTIONS], [13, 1, 1])
        self.assertEqual(result["errors"], [])

    def test_truncated_batch_keeps_complete_items_and_flags_unreturned_indices(self):
        raw = envelope(json.dumps('{"work_confirmed":[{"index":"0","summary":"完成"},{"index":1'))
        with patch.object(full_scan, "_run_doubao", return_value=raw):
            result = full_scan.classify_candidates_with_ai(self.candidates(2))
        self.assertEqual(result["work_confirmed"][0]["name"], "0.pdf")
        self.assertEqual(result["need_review"][0]["name"], "1.pdf")
        self.assertEqual(result["errors"], [])

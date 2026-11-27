import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import ai_client


class BatchRepairTests(unittest.TestCase):
    def test_all_eight_records_recovered_with_internal_ascii_quotes(self):
        summary = '合同"388元/台"与现行"388元/套"'
        records = [
            '{"index":%d,"summary":"%s","doc_date":"2026-11-27","doc_type":"合同",'
            '"entities":["采购组"],"ai_tags":["报价"]}' % (index, summary)
            for index in range(8)
        ]
        quoted = '{"items":[' + ",".join(records) + "]}"
        with self.assertRaises(json.JSONDecodeError):
            json.loads(quoted)
        raw = json.dumps(dict(type="result", session_id="sample", result=quoted), ensure_ascii=False)
        documents = [{"path": f"{index}.docx", "text": "采购记录"} for index in range(8)]
        with patch.object(ai_client, "_run_doubao", return_value=raw) as run:
            result = ai_client.summarize_documents_batch(documents)
        self.assertEqual([item["index"] for item in result["items"]], list(range(8)))
        self.assertTrue(all(item["summary"] == summary for item in result["items"]))
        self.assertEqual(result["session_id"], "sample")
        self.assertIn("直角引号", run.call_args.args[0])
        self.assertIn("60", run.call_args.args[0])

    def test_one_unrecoverable_record_preserves_valid_neighbors(self):
        raw = ('{"items":[{"index":0,"summary":"valid \\"quotation\\""},'
               '{"index":1,"summary":invalid},'
               '{"summary":"after "broken quotes"","index":2}]}')
        items = ai_client.salvage_batch_items(raw)
        self.assertEqual([(item["index"], item["summary"]) for item in items],
                         [(0, 'valid "quotation"'), (2, 'after "broken quotes"')])

    def test_parse_error_shows_clean_first_150_chars_and_log_path(self):
        payload = "invalid\r\n\x1b[31m" + "内容" * 120
        raw = json.dumps({"type": "result", "result": payload}, ensure_ascii=False)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(ai_client, "LOG_DIR", directory):
                with patch.object(ai_client, "_run_doubao", return_value=raw):
                    with self.assertRaises(ai_client.DoubaoError) as error:
                        ai_client.summarize_documents_batch([{"path": str(index), "text": "x"} for index in range(2)])
            message = str(error.exception)
            preview = message.split("原始输出预览：", 1)[1].splitlines()[0]
            self.assertEqual(len(preview), 150)
            self.assertTrue(preview.startswith("invalid 内容"))
            self.assertNotIn("\x1b", message)
            self.assertTrue(Path(error.exception.log_path).is_file())

    def test_cli_error_message_contains_unwrapped_diagnostic(self):
        raw = json.dumps({"type": "result", "is_error": True, "message": "capacity_exceeded\nneed captcha"})
        message = str(ai_client.DoubaoError(ai_client.RATE_LIMIT_MESSAGE, raw, is_rate_limited=True))
        self.assertIn("原始输出预览：capacity_exceeded need captcha", message)

    def test_truncated_member_does_not_swallow_next_record(self):
        raw = '{"items":[{"index":0,"summary":oops,{"index":1,"summary":"safe"}]}'
        self.assertEqual(ai_client.salvage_batch_items(raw), [{"index": 1, "summary": "safe"}])

import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from core import ai_client
from core.db import DocFinderDB
from core.models import ItemMeta


class SearchV299Tests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.db = DocFinderDB(self.root / "index.sqlite3")
        self.addCleanup(self.db.close)

    def add(self, name, *, mtime=0, content=None, **metadata):
        path = self.root / name
        if content is not None:
            path.write_bytes(content)
        self.db.upsert_item(path, ItemMeta(**metadata), mtime=mtime)

    def names(self, *args, **kwargs):
        return [item["name"] for item in self.db.search(*args, **kwargs)]

    def test_date_bounds_use_business_date_or_local_mtime(self):
        day = "2025-04-12"
        start = datetime(2025, 4, 12).timestamp()
        end = datetime(2025, 4, 12, 23, 59, 59, 999999).timestamp()
        next_day = datetime(2025, 4, 13).timestamp()
        self.add("before.pdf", mtime=start - 1)
        self.add("start.pdf", mtime=start)
        self.add("end.pdf", mtime=end)
        self.add("after.pdf", mtime=next_day)
        self.add("dated.pdf", mtime=next_day, doc_date=day)
        self.add("dated-before.pdf", mtime=start, doc_date="2025-04-11")
        self.add("dated-after.pdf", mtime=start, doc_date="2025-04-13")
        same_day = {"start.pdf", "end.pdf", "dated.pdf"}
        before = {"before.pdf", "dated-before.pdf"}
        after = {"after.pdf", "dated-after.pdf"}
        for bounds, expected in (
            ({"date_from": day}, same_day | after),
            ({"date_to": day}, same_day | before),
            ({"date_from": day, "date_to": day}, same_day),
            ({"date_from": "2025-02-30", "date_to": day}, same_day | before),
            ({"date_from": day, "date_to": "2025-4-12"}, same_day | after),
        ):
            with self.subTest(bounds=bounds):
                self.assertEqual(set(self.names(**bounds)), expected)

    def test_or_counts_unique_long_and_short_terms(self):
        self.add("all.docx", manual_tags=["预算", "Q7"], summary="invoice")
        self.add("two.xlsx", ai_tags=["预算", "invoice"])
        self.add("short.pdf", manual_tags=["Q7"])
        self.add("long.pdf", entities=["invoice"])
        self.add("unrelated.pdf")
        query = "Q7 预算 invoice q7"
        self.assertEqual(self.names(query, match_mode="and"), ["all.docx"])
        union = self.names(query, match_mode="or", preferred_category="excel")
        self.assertEqual(union[:2], ["all.docx", "two.xlsx"])
        self.assertCountEqual(union[2:], ["short.pdf", "long.pdf"])
        scoped = self.names(query, match_mode="or", tags_and_name_only=True)
        self.assertCountEqual(scoped[:2], ["two.xlsx", "all.docx"])
        self.assertEqual(scoped[2:], ["short.pdf"])
        self.assertCountEqual(self.names("invoice missing", match_mode="or"),
                              ["all.docx", "two.xlsx", "long.pdf"])
        self.assertCountEqual(self.names("预算 Q7", match_mode="or"),
                              ["all.docx", "two.xlsx", "short.pdf"])

    def test_preferred_category_boosts_format_without_filtering(self):
        self.add("invoice.docx", manual_tags=["invoice"])
        self.add("invoice.pdf")
        self.add("sheet.xlsx", summary="invoice")
        for mode in ("and", "or"):
            with self.subTest(mode=mode):
                names = self.names("invoice", match_mode=mode, preferred_category="excel")
                self.assertEqual(names[0], "sheet.xlsx")
                self.assertCountEqual(names[1:], ["invoice.docx", "invoice.pdf"])

    def test_folded_groups_use_best_matching_copy_scores(self):
        self.add("new.pdf", mtime=2, content=b"duplicate", manual_tags=["预算"])
        self.add("old.xlsx", mtime=1, content=b"duplicate", manual_tags=["预算", "Q7"])
        self.add("competing.docx", manual_tags=["预算", "Q7"])
        self.add("single.xlsx", manual_tags=["预算"])
        items = self.db.search("预算 Q7", match_mode="or", preferred_category="excel",
                               fold_duplicates=True)
        self.assertEqual([item["name"] for item in items],
                         ["new.pdf", "competing.docx", "single.xlsx"])
        self.assertEqual(items[0]["duplicate_count"], 1)
        internal = {"position", "group_score", "relevance", "hit_count", "cat_boost",
                    "group_hit_count", "group_cat_boost"}
        for item in items:
            self.assertTrue(internal.isdisjoint(item))


class ParseNaturalLanguageQueryTests(unittest.TestCase):
    def test_guessed_category_is_soft_and_explicit_format_overrides_model(self):
        response = json.dumps({
            "keywords": ["装修", "花费"], "date_from": "2025-01-01",
            "date_to": "2025-12-31", "category": "excel", "category_explicit": True,
        })
        with patch.object(ai_client, "_run_doubao", return_value=response):
            guessed = ai_client.parse_nl_query("去年的装修花费")
            self.assertEqual(guessed, {
                "keywords": ["装修", "花费"], "date_from": "2025-01-01",
                "date_to": "2025-12-31", "category": "excel", "category_explicit": False,
            })
            self.assertIs(ai_client.parse_nl_query("报销文档")["category_explicit"], False)
            self.assertIs(ai_client.parse_nl_query("password")["category_explicit"], False)
        response = json.dumps({"keywords": ["报销", "费用"], "category": "excel"})
        with patch.object(ai_client, "_run_doubao", return_value=response):
            explicit = ai_client.parse_nl_query("上个月的报销 PDF")
            self.assertEqual(explicit["category"], "pdf")
            self.assertIs(explicit["category_explicit"], True)
            self.assertEqual(ai_client.parse_nl_query("报销invoice.doc")["category"], "word")

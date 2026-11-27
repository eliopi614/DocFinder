"""UI integration regression tests for DocFinder V2.9.9-2."""

from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from core.db import DocFinderDB
from core.models import ItemMeta
from ui import copy_text as copy
from ui import tray_app


class TestMainWindowV2992(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "docfinder.db")
        db = DocFinderDB(self.db_path)
        db.upsert_item(
            os.path.join(self._tmp.name, "2025装修合同.docx"),
            ItemMeta(
                summary="【合同协议】509室装修施工合同",
                ai_tags=["合同协议", "装修", "509室"],
                doc_date="2025-05-10",
            ),
            size=1024,
            mtime=1746835200.0,
            ai_level="fine",
        )
        db.upsert_item(
            os.path.join(self._tmp.name, "509装修预算表.xlsx"),
            ItemMeta(
                summary="【报价预算】509室装修花费明细",
                ai_tags=["报价预算", "装修", "花费"],
                doc_date="2025-06-15",
            ),
            size=2048,
            mtime=1749945600.0,
            ai_level="fine",
        )
        db.upsert_item(
            os.path.join(self._tmp.name, "2026年度计划.pdf"),
            ItemMeta(
                summary="【工作规划】2026年工作安排",
                ai_tags=["工作规划", "年度计划"],
                doc_date="2026-02-01",
            ),
            size=3072,
            mtime=1769904000.0,
            ai_level="fine",
        )
        db.close()

        with mock.patch.dict(os.environ, {"DOCFINDER_HOST_TRAY": "1"}, clear=False):
            self.app = tray_app.DocFinderApp(self.db_path)
        self.app.root.withdraw()
        self.app.root.update_idletasks()

    def tearDown(self):
        self.app._quit()
        if self.app.db is not None:
            self.app.db.close()
        self._tmp.cleanup()

    def test_version_and_fine_confirm_copy(self):
        self.assertEqual(copy.APP_VERSION_V3, "V3.0.0")
        self.assertIn("头中尾", copy.AI_CONFIRM_BUCKET_FINE_FMT)
        self.assertTrue(hasattr(self.app, "refresh_btn"))
        self.assertEqual(self.app.refresh_btn.command, self.app._sync_clicked)

    def test_ai_search_backfills_date_picker_and_soft_boosts_category(self):
        self.app._update_config(ai_consent_granted=True)
        self.app._ai_enabled = True
        self.app._search_mode = 1
        self.app._ai_search_done(
            "去年的装修合同和花费",
            {
                "keywords": ["装修", "合同", "花费"],
                "date_from": "2025-01-01",
                "date_to": "2025-12-31",
                "category": "excel",
                "category_explicit": False,
            },
            "",
        )
        self.app.root.update_idletasks()

        # Visible dual date picker must be synced with AI parsed dates
        self.assertEqual(self.app.date_picker.get_range(), ("2025-01-01", "2025-12-31"))
        self.assertEqual((self.app._date_from, self.app._date_to), ("2025-01-01", "2025-12-31"))
        # Inferred category must NOT hard-filter Word docs out; Excel is soft-boosted first
        self.assertEqual(self.app.category_var.get(), "all")
        names = [row["name"] for row in self.app._rows.values()]
        self.assertEqual(len(names), 2)
        self.assertEqual(names[0], "509装修预算表.xlsx")
        self.assertIn("2025装修合同.docx", names)

    def test_local_multi_term_and_zero_results_falls_back_to_or(self):
        self.app._search_mode = 0
        self.app.tags_and_name_only.set(False)
        self.app.search_var.set("装修 年度计划")
        self.app._refresh_results()
        self.assertTrue(self.app._fallback_or_active)
        names = {row["name"] for row in self.app._rows.values()}
        self.assertIn("2025装修合同.docx", names)
        self.assertIn("2026年度计划.pdf", names)

    def test_help_tip_click_stays_open_until_hidden(self):
        tip_widget = self.app.only_tip
        tip_widget.toggle_tip()
        self.app.root.update_idletasks()
        self.assertIsNotNone(tip_widget.tip)
        self.assertTrue(tip_widget.tip.winfo_exists())
        tip_widget.hide_tip()
        self.assertIsNone(tip_widget.tip)


if __name__ == "__main__":
    unittest.main()

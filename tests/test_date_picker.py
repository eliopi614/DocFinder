"""Unit tests for pure-Tkinter dual date-range picker (ui/kit/date_picker.py)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import re
import tkinter as tk
import unittest

from ui.kit.date_picker import (
    DfDateRangePicker,
    compute_preset_range,
    normalize_date_range,
    parse_iso_date,
)
from ui.kit.dpi import sync_scale
from ui.kit.style import apply_v3_style


class DatePickerLogicTests(unittest.TestCase):
    def test_parse_iso_date_valid_and_invalid(self):
        self.assertEqual(parse_iso_date("2026-11-28"), date(2026, 11, 28))
        self.assertEqual(parse_iso_date("2026-3-5"), date(2026, 3, 5))
        self.assertIsNone(parse_iso_date(""))
        self.assertIsNone(parse_iso_date("2026-02-30"))
        self.assertIsNone(parse_iso_date("not-a-date"))

    def test_compute_preset_ranges(self):
        today = date(2026, 11, 28)
        self.assertEqual(compute_preset_range("last_7_days", today), ("2026-11-22", "2026-11-28"))
        self.assertEqual(compute_preset_range("last_30_days", today), ("2026-10-30", "2026-11-28"))
        self.assertEqual(compute_preset_range("this_year", today), ("2026-01-01", "2026-11-28"))
        self.assertEqual(compute_preset_range("last_year", today), ("2025-01-01", "2025-12-31"))

    def test_normalize_date_range_swaps_reversed(self):
        self.assertEqual(normalize_date_range("2026-12-01", "2026-01-01"), ("2026-01-01", "2026-12-01"))
        self.assertEqual(normalize_date_range("2026-05-01", ""), ("2026-05-01", ""))
        self.assertEqual(normalize_date_range("", "2026-05-31"), ("", "2026-05-31"))
        self.assertEqual(normalize_date_range("invalid", "2026-05-31"), ("", "2026-05-31"))


class DatePickerWidgetTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        sync_scale(self.root)
        apply_v3_style(self.root)

    def tearDown(self):
        self.root.destroy()

    def test_set_range_clear_and_popup_lifecycle(self):
        events: list[tuple[str, str]] = []
        picker = DfDateRangePicker(self.root, on_change=lambda s, e: events.append((s, e)))
        picker.pack()
        self.root.update_idletasks()

        self.assertEqual(picker.get_range(), ("", ""))
        self.assertEqual(picker.clear_btn.winfo_manager(), "")

        picker.set_range("2025-01-01", "2025-12-31", notify=False)
        self.assertEqual(picker.get_range(), ("2025-01-01", "2025-12-31"))
        self.assertEqual(events, [])
        self.assertEqual(picker.clear_btn.winfo_manager(), "pack")

        popup = picker.open_popup("start")
        self.assertIsNotNone(popup)
        self.root.update_idletasks()
        picker.close_popup()
        self.assertIsNone(picker._popup)

        picker.clear(notify=True)
        self.assertEqual(picker.get_range(), ("", ""))
        self.assertEqual(events, [("", "")])
        self.assertEqual(picker.clear_btn.winfo_manager(), "")

    def test_static_guard_no_hex_no_ttk_button_no_non_bmp(self):
        src = Path(__file__).resolve().parents[1] / "ui" / "kit" / "date_picker.py"
        text = src.read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"#[0-9A-Fa-f]{6}\b", text), [])
        self.assertNotIn("ttk.Button", text)
        self.assertEqual([ch for ch in text if ord(ch) > 0xFFFF], [])


if __name__ == "__main__":
    unittest.main()

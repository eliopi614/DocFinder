"""Unit tests for the V3 kit feedback, dialog and stepper components."""
import re
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

from ui import theme
from ui.kit import (DfBanner, DfButton, DfConfirmSheet, DfDialog, DfEmptyState,
                    DfProgress, DfStepper, DfToast, apply_v3_style)
from ui.theme import COLORS, S, SIZES, SPACE, STATUS_PILLS

ROOT_DIR = Path(__file__).resolve().parents[1]
NEW_SOURCES = ("ui/kit/feedback.py", "ui/kit/dialogs.py", "ui/kit/stepper.py",
               "ui/kit/__init__.py")


def option_number(widget, option):
    """Tk 8.6 may return Tcl_Obj for numeric options; read it through text."""
    return float(str(widget.cget(option)).strip())


class KitTestCase(unittest.TestCase):
    def setUp(self):
        self.errors = []
        self.root = tk.Tk()
        self.root.geometry("640x480+40+40")
        self.root.report_callback_exception = self._record
        apply_v3_style(self.root)
        self.root.update()
        self.addCleanup(self._teardown)

    def _record(self, *exc_info):
        self.errors.append(exc_info)

    def _teardown(self):
        for toast in list(DfToast._running.values()):
            toast.close()
        try:
            self.root.update()
        except tk.TclError:
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        self.assertEqual([], self.errors, "background Tk callbacks raised")

    def settle(self):
        self.root.update_idletasks()
        self.root.update()

    def wait_for(self, predicate, timeout=3.0):
        deadline = time.monotonic() + timeout
        while not predicate() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        return predicate()

    def surface(self):
        frame = tk.Frame(self.root, bg=COLORS["bg.surface"])
        frame.pack(fill="both", expand=True)
        return frame


class DfButtonTests(KitTestCase):
    def test_variants_render_and_disable(self):
        frame = self.surface()
        calls = []
        button = DfButton(frame, "确认", lambda: calls.append("click"))
        button.pack()
        self.settle()
        self.assertEqual(button.cget("bg"), COLORS["bg.surface"])
        self.assertEqual(button.winfo_reqheight(), S(SIZES["button.height"]))
        button.invoke()
        self.assertEqual(calls, ["click"])
        button.set_enabled(False)
        button.invoke()
        self.assertEqual(calls, ["click"])
        self.assertFalse(button.enabled)

        small = DfButton(frame, "查看", variant="link", size="sm")
        small.pack()
        self.settle()
        self.assertEqual(small.winfo_reqheight(), S(SIZES["button.height.small"]))

        primary = DfButton(frame, "开始", variant="primary")
        primary.pack()
        self.settle()
        fills = [primary.itemcget(item, "fill") for item in primary.find_all()
                 if primary.type(item) == "polygon"]
        self.assertIn(COLORS["primary"], fills)


class DfBannerTests(KitTestCase):
    def test_kind_styling_actions_and_text_updates(self):
        frame = self.surface()
        calls = []
        banner = DfBanner(frame, "读不出文字的文件需要重新整理。", kind="warning",
                          actions=[("重试", lambda: calls.append("retry")),
                                   ("查看原因", lambda: calls.append("why")),
                                   ("不会显示", lambda: calls.append("extra"))])
        banner.pack(fill="x")
        self.settle()

        palette = STATUS_PILLS["warning"]
        self.assertEqual(banner.cget("bg"), palette["bg"])
        self.assertEqual(banner.rail.cget("bg"), palette["fg"])
        self.assertEqual(int(option_number(banner.rail, "width")), S(SPACE["xs"]))
        self.assertEqual(banner.label.cget("text"), "读不出文字的文件需要重新整理。")
        self.assertGreater(int(option_number(banner.label, "wraplength")), 0)
        self.assertEqual(len(banner.action_buttons), 2)

        banner.action_buttons[0].invoke()
        self.assertEqual(calls, ["retry"])
        banner.set_text("已重新整理 3 个文件。")
        self.assertEqual(banner.label.cget("text"), "已重新整理 3 个文件。")
        self.assertEqual(banner.text, "已重新整理 3 个文件。")

    def test_rejects_unknown_kind(self):
        with self.assertRaises(ValueError):
            DfBanner(self.root, "x", kind="neutral")


class DfToastTests(KitTestCase):
    def test_show_fades_out_and_cleans_up(self):
        toast = DfToast.show(self.root, "已取消之前的勾选", duration_ms=120)
        self.settle()
        self.assertTrue(toast.window.winfo_exists())
        self.assertTrue(bool(toast.window.overrideredirect()))
        self.assertEqual(toast.label.cget("text"), "已取消之前的勾选")
        self.assertGreaterEqual(toast.window.winfo_x(), 0)

        self.assertTrue(self.wait_for(lambda: not toast.window.winfo_exists(), 3))
        self.assertEqual([], list(DfToast._running))

    def test_second_toast_replaces_the_first_and_action_runs(self):
        calls = []
        first = DfToast.show(self.root, "第一条", duration_ms=5000)
        second = DfToast.show(self.root, "第二条", duration_ms=5000,
                              action=("撤销", lambda: calls.append("undo")))
        self.settle()
        self.assertFalse(first.window.winfo_exists())
        self.assertTrue(second.window.winfo_exists())
        self.assertIsNotNone(second.action_button)
        second.action_button.invoke()
        self.assertEqual(calls, ["undo"])
        self.assertFalse(second.window.winfo_exists())

    def test_destroyed_master_cancels_pending_timers(self):
        host = tk.Toplevel(self.root)
        toast = DfToast.show(host, "正在整理，请稍候", duration_ms=4000)
        self.settle()
        host.destroy()
        self.settle()
        self.assertFalse(toast.window.winfo_exists())
        toast.close()  # idempotent, must not raise


class DfEmptyStateTests(KitTestCase):
    def test_icon_copy_and_action_limit(self):
        frame = self.surface()
        calls = []
        empty = DfEmptyState(frame, "document", "资料库里还没有文件",
                             "添加一个常看的文件夹，DocFinder 会自动整理。",
                             actions=[("添加文件夹", lambda: calls.append("add")),
                                      ("看一遍引导", lambda: calls.append("tour")),
                                      ("第三个", lambda: calls.append("x"))])
        empty.pack(fill="both", expand=True)
        self.settle()

        self.assertEqual(empty.icon_label.cget("text"), theme.glyph("document"))
        self.assertEqual(empty.icon_label.cget("fg"), COLORS["text.tertiary"])
        self.assertEqual(empty.title_label.cget("text"), "资料库里还没有文件")
        self.assertEqual(empty.title_label.cget("fg"), COLORS["text.primary"])
        self.assertEqual(empty.description_label.cget("fg"), COLORS["text.secondary"])
        self.assertEqual(len(empty.action_buttons), 2)
        self.assertEqual([button.variant for button in empty.action_buttons],
                         ["primary", "secondary"])
        empty.action_buttons[0].invoke()
        self.assertEqual(calls, ["add"])


class DfProgressTests(KitTestCase):
    def test_value_clamping_and_indeterminate_round_trip(self):
        progress = DfProgress(self.root, maximum=10)
        progress.pack(fill="x")
        self.settle()

        self.assertEqual(progress.set_value(4, 10), 4.0)
        self.assertEqual(option_number(progress.bar, "value"), 4.0)
        self.assertEqual(progress.set_value(120, 10), 10.0)
        self.assertEqual(progress.set_value(3, 12), 3.0)
        self.assertEqual(option_number(progress.bar, "maximum"), 12.0)

        progress.start_indeterminate()
        self.assertTrue(progress.indeterminate)
        self.assertEqual(str(progress.bar.cget("mode")), "indeterminate")
        progress.stop()
        self.assertFalse(progress.indeterminate)
        self.assertEqual(str(progress.bar.cget("mode")), "determinate")
        self.assertEqual(option_number(progress.bar, "value"), progress.value)
        progress.stop()  # safe when already stopped


class DfDialogTests(KitTestCase):
    def make_dialog(self, **kwargs):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        dialog = DfDialog(self.root, "测试弹窗", app_dir=temp.name, **kwargs)
        self.addCleanup(dialog.close)
        self.settle()
        return dialog

    def test_layout_icon_grab_and_escape(self):
        dialog = self.make_dialog(width=420, height=260)
        self.assertEqual(dialog.cget("bg"), COLORS["bg.page"])
        self.assertEqual(tuple(map(int, dialog.resizable())), (0, 0))
        self.assertEqual(dialog.body.cget("bg"), COLORS["bg.page"])
        self.assertTrue(dialog.body.winfo_exists())
        self.assertTrue(dialog.footer.winfo_exists())
        self.assertIsNotNone(dialog._docfinder_icon_path)
        self.assertTrue(self.wait_for(lambda: self.root.grab_current() == dialog, 2))
        self.assertGreaterEqual(dialog.winfo_width(), S(420))

        dialog.event_generate("<Escape>")
        self.settle()
        self.assertFalse(dialog.winfo_exists())
        self.assertIsNone(self.root.grab_current())

    def test_non_modal_dialog_does_not_grab(self):
        dialog = self.make_dialog(width=360, modal=False)
        self.assertIsNone(self.root.grab_current())
        dialog.close()
        self.settle()
        self.assertFalse(dialog.winfo_exists())

    def test_close_restores_focus_to_parent(self):
        dialog = self.make_dialog(width=360)
        dialog.close()
        self.settle()
        self.assertFalse(dialog.winfo_exists())
        self.assertIsNone(self.root.grab_current())
        self.assertTrue(self.root.winfo_exists())


class DfConfirmSheetTests(KitTestCase):
    def make_sheet(self, **kwargs):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        sheet = DfConfirmSheet(self.root, "删除 3 个文件？",
                               "删除后可以在回收站找回，资料库里的记录会一并清掉。",
                               app_dir=temp.name, **kwargs)
        self.addCleanup(sheet.close)
        self.settle()
        return sheet

    def test_cancel_keeps_result_false(self):
        sheet = self.make_sheet(warning="同名副本不会被一起删除。",
                                items=["D:/资料/a.pdf", "D:/资料/b.pdf", "D:/资料/c.pdf"])
        self.assertGreaterEqual(sheet.winfo_width(), S(SIZES["confirm.width"]))
        self.assertEqual(sheet.heading.cget("text"), "删除 3 个文件？")
        self.assertIsNotNone(sheet.banner)
        self.assertFalse(sheet.item_list.winfo_ismapped())
        self.assertFalse(sheet.result)
        sheet.cancel_button.invoke()
        self.settle()
        self.assertFalse(sheet.result)
        self.assertFalse(sheet.winfo_exists())

    def test_items_expand_and_confirm_sets_result(self):
        sheet = self.make_sheet(items=["D:/资料/a.pdf", "D:/资料/b.pdf"])
        sheet.toggle_button.invoke()
        self.settle()
        self.assertTrue(sheet.item_list.winfo_ismapped())
        sheet.toggle_button.invoke()
        self.settle()
        self.assertFalse(sheet.item_list.winfo_ismapped())

        sheet.confirm_button.invoke()
        self.settle()
        self.assertTrue(sheet.result)
        self.assertFalse(sheet.winfo_exists())

    def test_delay_blocks_confirm_until_unlocked(self):
        sheet = self.make_sheet(delay_ms=400)
        self.assertFalse(sheet.confirm_button.enabled)
        self.assertIn("秒后可确认", sheet.countdown_label.cget("text"))
        sheet.confirm_button.invoke()
        self.settle()
        self.assertFalse(sheet.result)
        self.assertTrue(sheet.winfo_exists())

        self.assertTrue(self.wait_for(lambda: sheet.confirm_button.enabled, 3))
        self.assertEqual(sheet.countdown_label.cget("text"), "")
        sheet.confirm_button.invoke()
        self.settle()
        self.assertTrue(sheet.result)
        self.assertFalse(sheet.winfo_exists())


class DfStepperTests(KitTestCase):
    def test_step_states_and_clamping(self):
        steps = ["欢迎", "选择文件夹", "启用 AI", "开始使用"]
        stepper = DfStepper(self.root, steps, current=1)
        stepper.pack(fill="x")
        self.settle()
        self.assertEqual(stepper.current, 1)

        def texts():
            return [stepper.itemcget(item, "text") for item in stepper.find_all()
                    if stepper.type(item) == "text"]

        def ovals():
            return [item for item in stepper.find_all() if stepper.type(item) == "oval"]

        self.assertEqual(len(ovals()), len(steps))
        self.assertEqual(texts().count(theme.glyph("check")), 1)
        self.assertEqual(stepper.itemcget(ovals()[0], "fill"), COLORS["primary"])
        self.assertEqual(stepper.itemcget(ovals()[1], "fill"), "")
        self.assertEqual(stepper.itemcget(ovals()[1], "outline"), COLORS["primary"])
        self.assertEqual(stepper.itemcget(ovals()[2], "outline"), COLORS["border.strong"])

        stepper.set_step(3)
        self.settle()
        self.assertEqual(stepper.current, 3)
        self.assertEqual(texts().count(theme.glyph("check")), 3)

        self.assertEqual(stepper.set_step(99), 3)
        self.assertEqual(stepper.set_step(-4), 0)
        self.assertEqual(texts().count(theme.glyph("check")), 0)

    def test_requires_at_least_one_step(self):
        with self.assertRaises(ValueError):
            DfStepper(self.root, [])


class SourceHygieneTests(unittest.TestCase):
    def test_new_modules_stay_bmp_and_token_coloured(self):
        for name in NEW_SOURCES:
            source = (ROOT_DIR / name).read_text(encoding="utf-8")
            self.assertTrue(all(ord(char) <= 0xFFFF for char in source), name)
            self.assertIsNone(re.search(r"#[0-9A-Fa-f]{6}\b", source), name)


if __name__ == "__main__":
    unittest.main()

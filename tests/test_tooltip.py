import tkinter as tk
import unittest

from ui.hover_tooltip import HoverTooltip


class TooltipTests(unittest.TestCase):
    def test_show_creates_a_mapped_label_with_readable_text_properties(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        button = tk.Button(root, text="测试")
        button.pack()
        root.update()
        tooltip = HoverTooltip(button, "资料库管理")
        tooltip._show()
        root.update()

        def labels(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Label):
                    yield child
                yield from labels(child)

        label, = labels(tooltip._tip)
        self.assertEqual(label.cget("text"), "资料库管理")
        self.assertNotEqual(label.cget("fg"), label.cget("bg"))
        self.assertEqual(label.winfo_toplevel(), tooltip._tip)
        self.assertTrue(label.winfo_ismapped())

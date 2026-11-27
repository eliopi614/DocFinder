"""Flat ttk styles shared across the V3 controls."""
import tkinter as tk
from tkinter import ttk

from ui.theme import COLORS as C, RADIUS, S, SIZES, SPACE, font_tuple
from .widgets import icon_image


def apply_v3_style(root):
    style = ttk.Style(root)
    style.theme_use("clam")
    surface = C["bg.surface"]
    border = C["border.default"]
    flat = dict(bordercolor=border, lightcolor=surface, darkcolor=surface,
                relief="flat", borderwidth=0)
    style.configure(".", background=surface, foreground=C["text.primary"],
                    font=font_tuple("body"), **flat)
    for name in ("TFrame", "TLabel"):
        style.configure(name, background=C["bg.page"])
    style.configure("Df.Surface.TLabel", background=surface)
    for widget_class in ("Text", "Listbox", "Entry"):
        for option, value in (
            ("background", surface), ("foreground", C["text.primary"]),
            ("font", font_tuple("body")), ("relief", "flat"),
            ("highlightBackground", border), ("highlightColor", C["border.focus"]),
            ("highlightThickness", S(1)), ("borderWidth", 0),
            ("selectBackground", C["bg.focusRow"]), ("selectForeground", C["text.primary"]),
        ):
            root.option_add(f"*{widget_class}.{option}", value)
    root.option_add("*TCombobox*Listbox.font", font_tuple("body"))
    root.option_add("*TCombobox*Listbox.background", surface)
    root.option_add("*TCombobox*Listbox.selectBackground", C["primary.soft"])
    root.option_add("*TCombobox*Listbox.selectForeground", C["primary"])

    style.configure("Df.Treeview", background=surface, fieldbackground=surface,
                    rowheight=S(SIZES["row.height"]), padding=0)
    style.layout("Df.Treeview.Item", [("Treeitem.padding", {
        "sticky": "nswe", "children": [("Treeitem.image", {"side": "left"})]
    })])
    heading_layout = style.layout("Treeview.Heading")
    heading_layout[1][1]["children"][0][1]["children"][0][1]["side"] = "left"
    style.layout("Df.Treeview.Heading", heading_layout)
    style.map("Df.Treeview", background=[("selected", C["bg.focusRow"])],
              foreground=[("selected", C["text.primary"])])
    subtle = C["bg.subtle"]
    style.configure("Df.Treeview.Heading", background=subtle, foreground=C["text.secondary"],
                    font=font_tuple("captionStrong"), padding=(S(SPACE["xs"]), S(SPACE["s"])),
                    relief="flat", lightcolor=subtle, darkcolor=subtle)
    style.map("Df.Treeview.Heading", background=[("active", C["bg.hover"]),
                                                 ("pressed", C["bg.hover"])])

    for orientation in ("Vertical", "Horizontal"):
        name = f"Df.{orientation}.TScrollbar"
        layout = [(f"{orientation}.Scrollbar.trough", {
            "sticky": "nswe", "children": [(f"{orientation}.Scrollbar.thumb",
                                          {"sticky": "nswe", "expand": True})]
        })]
        style.layout(name, layout)
        thumb = C["border.strong"]
        style.configure(name, arrowsize=S(SPACE["s"]), background=thumb,
                        troughcolor=subtle, bordercolor=subtle,
                        lightcolor=thumb, darkcolor=thumb, gripcount=0)
        style.map(name, background=[("active", C["text.tertiary"])])

    indicator = "Df.Checkbutton.indicator"
    if indicator not in style.element_names():
        style.element_create(indicator, "image", icon_image(root, "header_unchecked"),
                             ("selected", icon_image(root, "header_checked")))
    checkbox_layout = [("Checkbutton.padding", {
        "sticky": "nswe", "children": [
            (indicator, {"side": "left", "sticky": "w"}),
            ("Checkbutton.focus", {"side": "left", "children": [
                ("Checkbutton.label", {"sticky": "w"})
            ]})
        ]
    })]
    style.layout("Df.TCheckbutton", checkbox_layout)
    style.layout("Df.Page.TCheckbutton", checkbox_layout)
    style.configure("Df.Page.TCheckbutton", background=C["bg.page"])
    style.layout("Df.Page.TRadiobutton", style.layout("TRadiobutton"))
    for widget in ("TCheckbutton", "TRadiobutton"):
        for scope, background in (("Df", surface), ("Df.Page", C["bg.page"])):
            name = f"{scope}.{widget}"
            style.configure(name, background=background)
            style.map(name, background=[("disabled", background), ("active", background)],
                      foreground=[("disabled", C["text.tertiary"])])
            if widget == "TRadiobutton":
                style.configure(name, indicatorbackground=surface, indicatorforeground=C["primary"],
                                indicatormargin=(0, 0, S(4), 0))
                style.map(name, indicatorbackground=[("disabled", subtle), ("selected", C["primary.soft"])],
                          indicatorforeground=[("disabled", C["text.disabled"]), ("selected", C["primary"])])
    style.configure("Df.TEntry", fieldbackground=surface, borderwidth=S(1), padding=S(SPACE["xs"]))
    style.map("Df.TEntry", bordercolor=[("focus", C["border.focus"])],
              fieldbackground=[("disabled", subtle)])
    style.configure("Df.TLabelframe", borderwidth=S(1), relief="solid", bordercolor=border)
    style.configure("Df.TLabelframe.Label", font=font_tuple("section"), background=C["bg.page"])
    style.configure("Df.TCombobox", padding=S(SPACE["xs"]), fieldbackground=surface,
                    selectbackground=surface, selectforeground=C["text.primary"],
                    arrowcolor=C["text.secondary"], borderwidth=S(1))
    style.map("Df.TCombobox", fieldbackground=[("readonly", surface),
                                               ("disabled", subtle)],
              bordercolor=[("focus", C["border.focus"]), ("active", C["border.strong"])])
    style.configure("Df.TPanedwindow", background=C["bg.page"])
    style.configure("Sash", sashthickness=S(SPACE["xs"]), gripcount=0)
    style.configure("Df.Horizontal.TProgressbar", background=C["primary"],
                    troughcolor=C["primary.soft"], lightcolor=C["primary"],
                    darkcolor=C["primary"], thickness=S(RADIUS["button"]))
    return style


class DfScrolledText(tk.Text):
    """Text with a themed scrollbar and the standard ScrolledText geometry interface."""

    def __init__(self, master, **options):
        self.frame = ttk.Frame(master)
        self.vbar = ttk.Scrollbar(self.frame, style="Df.Vertical.TScrollbar")
        self.vbar.pack(side="right", fill="y")
        super().__init__(self.frame, yscrollcommand=self.vbar.set, **options)
        super().pack(side="left", fill="both", expand=True)
        self.vbar.configure(command=self.yview)
        for method in ("pack", "grid", "place"):
            for operation in ("", "_configure", "_forget", "_info"):
                name = method + operation
                setattr(self, name, getattr(self.frame, name))


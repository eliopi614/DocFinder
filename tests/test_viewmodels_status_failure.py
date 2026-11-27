"""Unit tests for the Phase 2 ViewModels: status_map and failure_vm.

These modules are pure logic: no tkinter, no disk IO. Tests cover the nine
status codes, single-pill priority conflicts, disabled actions, doc-type
families, real error texts from core/ai_client.py, core/library.py and
core/file_removal.py, plus the "no bulk deep read" red line.
"""

import dataclasses
import re
import unittest
from pathlib import Path

from ui.copy_text import AI_RATE_LIMIT, STATUS_META, STATUS_PRIORITY
from ui.viewmodels import failure_vm, status_map
from ui.viewmodels.status_map import StatusView, format_display_name, map_file_status, resolve_doc_type_family, resolve_status_code
from ui.viewmodels.failure_vm import (CAT_AI_FAILED, CAT_EMPTY, CAT_FILE_LOCKED, CAT_FILE_MISSING, CAT_OTHER,
                                      CAT_RATE_LIMITED, CAT_READ_FAILED, CAT_RECYCLE_FAILED, FailureItem,
                                      classify_failure, group_failures)

ROOT_DIR = Path(__file__).resolve().parents[1]
VIEWMODEL_FILES = (ROOT_DIR / "ui" / "viewmodels" / "status_map.py",
                   ROOT_DIR / "ui" / "viewmodels" / "failure_vm.py")


class StatusCodeTests(unittest.TestCase):
    """resolve_status_code: nine codes and single-pill priorities."""

    def test_all_nine_codes_resolve(self):
        cases = {
            "reading": {"is_reading": True},
            "read_failed": {"ai_level": "read_failed"},
            "ai_failed": {"is_ai_failed": True},
            "rate_limited": {"is_rate_limited": True},
            "empty": {"is_empty": True},
            "fine": {"ai_level": "fine"},
            "coarse": {"ai_level": "coarse"},
            "manual": {"manual_tags": ("合同",)},
            "none": {},
        }
        for expected, kwargs in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(resolve_status_code(**kwargs), expected)

    def test_all_nine_codes_map_to_copy_text(self):
        views = {
            "reading": map_file_status(None, is_reading=True),
            "read_failed": map_file_status({"ai_level": "read_failed"}),
            "ai_failed": map_file_status(None, is_ai_failed=True),
            "rate_limited": map_file_status(None, is_rate_limited=True),
            "empty": map_file_status({"ai_level": "empty"}),
            "fine": map_file_status({"ai_level": "fine"}),
            "coarse": map_file_status({"ai_level": "coarse"}),
            "manual": map_file_status({"manual_tags": ["a"]}),
            "none": map_file_status({"ai_level": "none"}),
        }
        self.assertEqual(tuple(views), STATUS_PRIORITY)
        for code, view in views.items():
            with self.subTest(code=code):
                meta = STATUS_META[code]
                self.assertIsInstance(view, StatusView)
                self.assertEqual(view.code, code)
                self.assertEqual(view.list_text, meta["list"])
                self.assertEqual(view.pill_text, meta["pill"])
                self.assertEqual(view.pill_token, meta["token"])
                self.assertEqual(view.primary_action, meta["primary"])
                self.assertEqual(view.secondary_action, meta["secondary"])

    def test_reading_beats_read_failed(self):
        self.assertEqual(resolve_status_code({"ai_level": "read_failed"}, is_reading=True), "reading")

    def test_read_failed_beats_fine(self):
        self.assertEqual(resolve_status_code({"ai_level": "read_failed", "manual_tags": ["x"]}), "read_failed")

    def test_empty_beats_manual(self):
        self.assertEqual(resolve_status_code({"ai_level": "none", "manual_tags": ["x"]}, is_empty=True), "empty")

    def test_rate_limited_is_not_masked_by_ai_failed(self):
        self.assertEqual(resolve_status_code(None, is_ai_failed=True, is_rate_limited=True), "rate_limited")

    def test_fine_beats_coarse_and_manual(self):
        self.assertEqual(resolve_status_code({"ai_level": "coarse", "manual_tags": ["x"]}), "coarse")
        self.assertEqual(resolve_status_code({"ai_level": "fine", "manual_tags": ["x"]}), "fine")

    def test_item_dict_without_is_empty_but_ai_level_empty(self):
        # core/db.py 的 _item() 会把 is_empty 折叠成 ai_level == "empty"。
        self.assertEqual(resolve_status_code({"ai_level": "empty"}), "empty")

    def test_priority_order_matches_copy_text(self):
        self.assertEqual(status_map.status_priority_order(), STATUS_PRIORITY)
        self.assertEqual(status_map.STATUS_CODES, STATUS_PRIORITY)


class StatusViewTests(unittest.TestCase):
    """StatusView flags, disabled actions and manual-tag mark."""

    def test_status_view_is_frozen(self):
        view = map_file_status({"ai_level": "fine"})
        with self.assertRaises(dataclasses.FrozenInstanceError):
            view.code = "coarse"

    def test_manual_tag_mark_coexists_with_main_pill(self):
        view = map_file_status({"ai_level": "fine", "manual_tags": ["合同", "发票"]})
        self.assertTrue(view.has_manual_tag_mark)
        self.assertEqual(view.pill_text, "已细致整理")
        self.assertEqual(view.code, "fine")

    def test_no_manual_tag_mark_when_tags_empty(self):
        self.assertFalse(map_file_status({"ai_level": "fine", "manual_tags": []}).has_manual_tag_mark)
        self.assertFalse(map_file_status(None).has_manual_tag_mark)

    def test_empty_disables_all_ai_actions(self):
        view = map_file_status({"ai_level": "empty"})
        self.assertEqual(view.disabled_actions,
                         ("ai_smart", "ai_coarse", "ai_fine", "ai_direct"))
        self.assertEqual(view.disabled_reason, "空白文件不需要 AI 整理")
        self.assertFalse(view.allow_ai_direct_in_primary)

    def test_read_failed_disables_coarse_and_fine_only(self):
        view = map_file_status({"ai_level": "read_failed"})
        self.assertEqual(view.disabled_actions, ("ai_coarse", "ai_fine"))
        self.assertIn("无法快速整理或细致整理", view.disabled_reason)
        self.assertTrue(view.allow_ai_direct_in_primary)

    def test_reading_disables_edit_summary(self):
        view = map_file_status(None, is_reading=True)
        self.assertEqual(view.disabled_actions, ("edit_summary",))
        self.assertEqual(view.disabled_reason, "整理完成后可编辑")
        self.assertFalse(view.allow_edit_summary)

    def test_other_statuses_allow_edit_summary(self):
        for item in ({"ai_level": "fine"}, {"ai_level": "coarse"}, {"manual_tags": ["x"]},
                     {"ai_level": "read_failed"}, {"ai_level": "empty"}, None):
            with self.subTest(item=item):
                self.assertTrue(map_file_status(item).allow_edit_summary)

    def test_ai_failed_and_rate_limited_do_not_recommend_deep_read(self):
        for kwargs in ({"is_ai_failed": True}, {"is_rate_limited": True}):
            with self.subTest(kwargs=kwargs):
                view = map_file_status(None, **kwargs)
                self.assertIn("ai_direct_recommended", view.disabled_actions)
                self.assertTrue(view.disabled_reason)
                self.assertFalse(view.allow_ai_direct_in_primary)

    def _view_for(self, code):
        if code == "reading":
            return map_file_status(None, is_reading=True)
        if code == "ai_failed":
            return map_file_status(None, is_ai_failed=True)
        if code == "rate_limited":
            return map_file_status(None, is_rate_limited=True)
        if code == "manual":
            return map_file_status({"ai_level": "none", "manual_tags": ["x"]})
        return map_file_status({"ai_level": code})

    def test_only_read_failed_allows_ai_direct_in_primary(self):
        allowed = [code for code in STATUS_PRIORITY
                   if self._view_for(code).allow_ai_direct_in_primary]
        self.assertEqual(allowed, ["read_failed"])

    def test_healthy_statuses_have_no_disabled_actions(self):
        # fine / coarse / manual / none 不禁用任何操作，也没有禁用理由。
        for code in ("fine", "coarse", "manual", "none"):
            with self.subTest(code=code):
                view = self._view_for(code)
                self.assertEqual(view.disabled_actions, ())
                self.assertEqual(view.disabled_reason, "")


class DocTypeAndNameTests(unittest.TestCase):
    """Doc-type family badges and list display names."""

    def test_doc_type_family_extensions(self):
        cases = {
            "合同.docx": "word", "旧稿.doc": "word", "WPS.WPS": "word",
            "报表.xlsx": "excel", "旧表.xls": "excel", "清单.et": "excel", "导出.csv": "excel",
            "汇报.pptx": "ppt", "旧版.ppt": "ppt", "演示.dps": "ppt",
            "扫描件.PDF": "pdf",
            "笔记.md": "text", "日志.log": "text", "配置.json": "text",
            "设定.yaml": "text", "参数.yml": "text", "说明.txt": "text", "正文.xml": "text",
            "配置.ini": "text", "说明.markdown": "text",
            "照片.jpg": "other", "无扩展名": "other",
        }
        for name, family in cases.items():
            with self.subTest(name=name):
                self.assertEqual(resolve_doc_type_family(name), family)

    def test_doc_type_family_full_path_and_category_fallback(self):
        self.assertEqual(resolve_doc_type_family(r"C:\文档\合同.docx"), "word")
        self.assertEqual(resolve_doc_type_family("无扩展名", "excel"), "excel")
        self.assertEqual(resolve_doc_type_family("无扩展名", "folder"), "other")
        self.assertEqual(resolve_doc_type_family("", ""), "other")

    def test_format_display_name_marks(self):
        self.assertEqual(format_display_name("合同.pdf"), "合同.pdf")
        self.assertEqual(format_display_name("合同.pdf", has_manual_tags=True), "合同.pdf ✎")
        self.assertEqual(format_display_name("合同.pdf", duplicate_count=3), "合同.pdf ⧉+3")
        self.assertEqual(format_display_name("合同.pdf", has_manual_tags=True, duplicate_count=2),
                         "合同.pdf ✎ ⧉+2")
        self.assertEqual(format_display_name("合同.pdf", duplicate_count=0), "合同.pdf")


class FailureClassifyTests(unittest.TestCase):
    """classify_failure: real error texts from core modules."""

    def test_rate_limit_message_from_ai_client(self):
        item = classify_failure(r"C:\a\合同.pdf", AI_RATE_LIMIT)
        self.assertEqual(item.category, CAT_RATE_LIMITED)
        self.assertEqual(item.raw_error, AI_RATE_LIMIT)
        self.assertEqual(item.name, "合同.pdf")

    def test_rate_limit_real_text_and_flags(self):
        real = "豆包触发限流/额度不足，已保存当前进度，请稍后重试或去豆包电脑版领免费额度。"
        self.assertEqual(classify_failure("a.pdf", real).category, CAT_RATE_LIMITED)
        self.assertEqual(classify_failure("a.pdf", "capacity_exceeded").category, CAT_RATE_LIMITED)
        self.assertEqual(classify_failure("a.pdf", "HTTP 429 too many requests").category, CAT_RATE_LIMITED)
        self.assertEqual(classify_failure("a.pdf", "出现验证码").category, CAT_RATE_LIMITED)
        self.assertEqual(classify_failure("a.pdf", "别的问题", is_rate_limited=True).category,
                         CAT_RATE_LIMITED)

    def test_read_failed_text_from_library(self):
        item = classify_failure(r"C:\a\扫描.pdf", "本地未提取到正文，可选择 AI 直读。",
                                last_ai_mode="fine")
        self.assertEqual(item.category, CAT_READ_FAILED)
        self.assertEqual(item.last_ai_mode, "fine")
        self.assertEqual(classify_failure("a.pdf", "未能读取文件正文").category, CAT_READ_FAILED)
        self.assertEqual(classify_failure("a.pdf", "x", is_read_failed=True).category, CAT_READ_FAILED)

    def test_empty_document(self):
        self.assertEqual(classify_failure(r"C:\a\空.docx", "空文档，已跳过豆包").category, CAT_EMPTY)
        self.assertEqual(classify_failure("a.docx", "空白文件").category, CAT_EMPTY)

    def test_recycle_failure_texts_from_file_removal(self):
        for text in ("当前系统不支持 Windows 回收站。",
                     "只支持将普通文件移至回收站。",
                     "该位置不支持安全移至本机回收站。",
                     "Windows 未完成回收站操作（返回码 0x1）。",
                     "文件已移至回收站，但索引移除失败"):
            with self.subTest(text=text):
                self.assertEqual(classify_failure("a.pdf", text).category, CAT_RECYCLE_FAILED)
        self.assertEqual(classify_failure("a.pdf", "随便的错误", source="recycle").category,
                         CAT_RECYCLE_FAILED)

    def test_file_locked(self):
        self.assertEqual(classify_failure("a.pdf", "文件被其他程序占用").category, CAT_FILE_LOCKED)
        self.assertEqual(classify_failure("a.pdf", "[WinError 32] 另一个程序正在使用此文件").category,
                         CAT_FILE_LOCKED)
        self.assertEqual(classify_failure("a.pdf", "PermissionError: [WinError 33]").category,
                         CAT_FILE_LOCKED)
        self.assertEqual(classify_failure("a.pdf", "拒绝访问").category, CAT_FILE_LOCKED)

    def test_file_missing(self):
        self.assertEqual(classify_failure("a.pdf",
                                          r"找不到已入库的文件：C:\a\a.pdf").category,
                         CAT_FILE_MISSING)
        self.assertEqual(classify_failure("a.pdf", "文件不存在").category, CAT_FILE_MISSING)
        self.assertEqual(classify_failure("a.pdf", "FileNotFoundError: No such file").category,
                         CAT_FILE_MISSING)

    def test_ai_failed_texts(self):
        self.assertEqual(classify_failure("a.pdf", "豆包 CLI 超时（180s）").category, CAT_AI_FAILED)
        self.assertEqual(classify_failure("a.pdf", "快速整理：无法从豆包回复中解析出 JSON。").category,
                         CAT_AI_FAILED)
        self.assertEqual(classify_failure("a.pdf", "AI 未返回结果").category, CAT_AI_FAILED)
        self.assertEqual(classify_failure("a.pdf", "莫名错误", source="ai").category, CAT_AI_FAILED)

    def test_other_never_invents_reason(self):
        item = classify_failure("a.pdf", "某个未知的本地错误", source="ui")
        self.assertEqual(item.category, CAT_OTHER)
        self.assertEqual(item.plain_reason, failure_vm.PLAIN_REASONS[CAT_OTHER])
        self.assertNotIn("AI", item.plain_reason)


class FailureGroupTests(unittest.TestCase):
    """group_failures: fixed order, fixed remedies, no bulk deep read."""

    def _item(self, path, error, **kwargs):
        return classify_failure(path, error, **kwargs)

    def test_group_order_is_fixed_and_skips_empty(self):
        items = [
            self._item("1.pdf", "某个未知的本地错误", source="ui"),
            self._item("2.pdf", "文件不存在"),
            self._item("3.pdf", "[WinError 32] 占用"),
            self._item("4.pdf", "当前系统不支持 Windows 回收站。"),
            self._item("5.docx", "空白文件"),
            self._item("6.pdf", "AI 未返回结果"),
            self._item("7.pdf", AI_RATE_LIMIT),
            self._item("8.pdf", "本地未提取到正文，可选择 AI 直读。"),
        ]
        groups = group_failures(items)
        self.assertEqual([g.category for g in groups], list(failure_vm.GROUP_ORDER))
        self.assertEqual(sum(len(g.items) for g in groups), len(items))
        self.assertEqual([i.path for i in groups[0].items], ["8.pdf"])

    def test_empty_group_input_returns_empty_list(self):
        self.assertEqual(group_failures([]), [])

    def test_remedies_per_group(self):
        expected = {
            CAT_READ_FAILED: ("深度识别这 2 个…", ("只手动打标签", "导出清单")),
            CAT_AI_FAILED: ("稍后重试这 2 个（用原来的方式）", ("查看原因",)),
            CAT_RATE_LIMITED: ("稍后重试这 2 个（用原来的方式）", ("领取今日 AI 次数",)),
            CAT_EMPTY: ("在列表中查看", ()),
            CAT_RECYCLE_FAILED: ("重试", ("打开所在文件夹",)),
            CAT_FILE_LOCKED: ("重试", ("打开所在文件夹",)),
            CAT_FILE_MISSING: ("从资料库移除", ()),
            CAT_OTHER: ("查看详细记录", ("打开所在文件夹",)),
        }
        seeds = {
            CAT_READ_FAILED: "本地未提取到正文，可选择 AI 直读。",
            CAT_AI_FAILED: "AI 未返回结果",
            CAT_RATE_LIMITED: AI_RATE_LIMIT,
            CAT_EMPTY: "空白文件",
            CAT_RECYCLE_FAILED: "当前系统不支持 Windows 回收站。",
            CAT_FILE_LOCKED: "[WinError 32] 文件被占用",
            CAT_FILE_MISSING: "文件不存在",
            CAT_OTHER: "某个未知的本地错误",
        }
        items = []
        for index, category in enumerate(failure_vm.GROUP_ORDER):
            source = "ui" if category == CAT_OTHER else "ai"
            items.append(classify_failure(f"{index}-1.pdf", seeds[category], source=source))
            items.append(classify_failure(f"{index}-2.pdf", seeds[category], source=source))
        groups = {g.category: g for g in group_failures(items)}
        for category, (primary, secondary) in expected.items():
            with self.subTest(category=category):
                self.assertEqual(groups[category].primary_remedy, primary)
                self.assertEqual(groups[category].secondary_remedies, secondary)
                self.assertEqual(groups[category].pill_token,
                                 failure_vm._GROUP_META[category]["token"])
                self.assertEqual(groups[category].title,
                                 failure_vm._GROUP_META[category]["title"])

    def test_no_bulk_deep_read_outside_read_failed(self):
        seeds = {
            CAT_AI_FAILED: "AI 未返回结果",
            CAT_RATE_LIMITED: AI_RATE_LIMIT,
            CAT_EMPTY: "空白文件",
            CAT_RECYCLE_FAILED: "当前系统不支持 Windows 回收站。",
            CAT_FILE_LOCKED: "[WinError 32] 文件被占用",
            CAT_FILE_MISSING: "文件不存在",
            CAT_OTHER: "某个未知的本地错误",
        }
        items = [classify_failure(f"{index}.pdf", text,
                                  source="ui" if category == CAT_OTHER else "ai")
                 for index, (category, text) in enumerate(seeds.items())]
        items.append(classify_failure("deep.pdf", "本地未提取到正文，可选择 AI 直读。"))
        groups = group_failures(items)
        for group in groups:
            with self.subTest(category=group.category):
                if group.category == CAT_READ_FAILED:
                    self.assertTrue(group.allow_deep_read)
                    continue
                self.assertFalse(group.allow_deep_read)
                self.assertNotIn("深度识别", group.primary_remedy)
                self.assertFalse(any("深度识别" in remedy for remedy in group.secondary_remedies))

    def test_unknown_category_falls_back_to_other_group(self):
        bogus = FailureItem(path="x.pdf", name="x.pdf", category="mystery",
                            raw_error="?", plain_reason="?")
        groups = group_failures([bogus])
        self.assertEqual([g.category for g in groups], [CAT_OTHER])


class PurityTests(unittest.TestCase):
    """ViewModels must stay pure: no tkinter import, no disk IO calls."""

    def test_viewmodels_do_not_import_tkinter(self):
        pattern = re.compile(r"^\s*(import|from)\s+(tkinter|tkinter\.|ttk)", re.MULTILINE)
        for path in VIEWMODEL_FILES:
            with self.subTest(path=path.name):
                source = path.read_text(encoding="utf-8")
                self.assertIsNone(pattern.search(source))
                self.assertNotIn("tkinter", source)

    def test_failure_item_is_frozen(self):
        item = classify_failure("a.pdf", AI_RATE_LIMIT)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            item.category = CAT_OTHER


if __name__ == "__main__":
    unittest.main()

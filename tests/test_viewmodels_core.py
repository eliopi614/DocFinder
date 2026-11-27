import tempfile
import unittest
from pathlib import Path
from queue import Queue
from threading import Thread, get_ident
from unittest.mock import patch

from core.ai_client import DoubaoError
from core.db import DocFinderDB
from core.library import ai_tag_documents, import_documents
from core.models import ItemMeta
from ui.viewmodels import ai_connect_vm as connect
from ui.viewmodels.ai_planner import PlanItem, apply_threshold_choice, build_ai_plan
from ui.viewmodels.task_vm import MAX_LOG_LINES, TaskCenterViewModel, TaskState


def item(path, status="none", last_failed_mode="", duplicate_count=0):
    return PlanItem(path, path, status, last_failed_mode, duplicate_count)


def items(count):
    return [item(str(index)) for index in range(count)]


class PlannerTests(unittest.TestCase):
    def test_empty_and_reading_are_skipped(self):
        plan = build_ai_plan([item("empty", "empty"), item("in progress", "reading")])
        self.assertEqual(plan.skipped_empty, ("empty",))
        self.assertEqual(plan.skipped_reading, ("in progress",))
        self.assertEqual(plan.total_to_send, 0)
        self.assertFalse(plan.confirm_required)

    def test_unreadable_waits_for_explicit_deep_read(self):
        unreadable = item("scan.pdf", "read_failed")
        for mode in ("smart", "fine", "coarse"):
            with self.subTest(mode=mode):
                plan = build_ai_plan([unreadable], mode=mode)
                self.assertEqual(plan.pending_deep_read, ("scan.pdf",))
                self.assertEqual((plan.coarse_items, plan.fine_items, plan.direct_items), ((), (), ()))
        self.assertEqual(build_ai_plan([unreadable], mode="direct").direct_items, ("scan.pdf",))

    def test_smart_skips_fine_unless_forced(self):
        fine = [item("a", "fine")]
        self.assertEqual(build_ai_plan(fine).skipped_already_fine, ("a",))
        self.assertEqual(build_ai_plan(fine, force_reread=True).fine_items, ("a",))

    def test_explicit_modes_rerun_already_fine(self):
        fine = [item("a", "fine")]
        self.assertEqual(build_ai_plan(fine, mode="fine").fine_items, ("a",))
        self.assertEqual(build_ai_plan(fine, mode="coarse").coarse_items, ("a",))

    def test_smart_routes_unprocessed_coarse_and_manual(self):
        plan = build_ai_plan([item(status, status) for status in ("none", "coarse", "manual")])
        self.assertEqual(plan.fine_items, ("none", "coarse", "manual"))

    def test_record_flags_and_duplicates(self):
        records = [
            dict(path="a", name="a", ai_level="none", manual_tags=["tag"], duplicate_count=3),
            dict(path="b", name="b", ai_level="fine", is_reading=True, duplicate_count=2),
            dict(path="c", name="c", ai_level="empty", ai_failed=True),
            dict(path="d", name="d", ai_level="none", rate_limited=True, last_failed_mode="coarse"),
        ]
        plan = build_ai_plan(records)
        self.assertEqual(plan.duplicate_group_count, 2)
        self.assertEqual(plan.fine_items, ("a",))
        self.assertEqual(plan.skipped_reading, ("b",))
        self.assertEqual(plan.skipped_empty, ("c",))
        self.assertEqual(plan.retry_coarse_items, ("d",))
        self.assertEqual(plan.total_to_send, 2)

    def test_failures_and_rate_limits_never_automatically_deep_read(self):
        for status in ("ai_failed", "rate_limited"):
            for last_mode in ("coarse", "fine", "direct", "", "other"):
                with self.subTest(status=status, last_mode=last_mode):
                    plan = build_ai_plan([item("a", status, last_mode)])
                    self.assertEqual(plan.direct_items, ())
                    self.assertEqual(plan.retry_coarse_items, ("a",) if last_mode == "coarse" else ())
                    self.assertEqual(plan.retry_fine_items, () if last_mode == "coarse" else ("a",))

    def test_threshold_counts_fine_retries(self):
        self.assertFalse(build_ai_plan(items(500)).exceeds_fine_threshold)
        plan = build_ai_plan(items(500) + [item("retry", "ai_failed", "fine")])
        self.assertTrue(plan.exceeds_fine_threshold)
        self.assertEqual(plan.total_to_send, 501)

    def test_top_500_preserves_original_order_across_fine_buckets(self):
        plan = build_ai_plan([item("retry", "ai_failed", "fine"), *items(501),
                              item("fast", "ai_failed", "coarse")])
        trimmed = apply_threshold_choice(plan, "top_500")
        self.assertEqual(trimmed.retry_fine_items, ("retry",))
        self.assertEqual(trimmed.fine_items, tuple(str(i) for i in range(499)))
        self.assertEqual(trimmed.retry_coarse_items, ("fast",))
        self.assertEqual(trimmed.total_to_send, 501)
        self.assertFalse(trimmed.exceeds_fine_threshold)
        self.assertTrue(trimmed.confirm_required)
        self.assertTrue(plan.exceeds_fine_threshold)

    def test_all_coarse_converts_fine_and_retries(self):
        plan = build_ai_plan([item("retry", "rate_limited", "direct"), *items(500)])
        converted = apply_threshold_choice(plan, "all_coarse")
        self.assertEqual(converted.coarse_items, ("retry", *plan.fine_items))
        self.assertEqual((converted.fine_items, converted.retry_fine_items, converted.direct_items), ((), (), ()))
        self.assertEqual(converted.total_to_send, 501)
        self.assertFalse(converted.exceeds_fine_threshold)

    def test_confirmation_at_50_and_51(self):
        for mode in ("smart", "fine", "coarse"):
            with self.subTest(mode=mode):
                self.assertTrue(build_ai_plan(items(50), mode=mode).confirm_required)
                plan = build_ai_plan(items(50), mode=mode, skip_confirm_under_50=True)
                self.assertTrue(plan.allow_remember_skip_confirm)
                self.assertFalse(plan.confirm_required)
                self.assertTrue(build_ai_plan(items(51), mode=mode, skip_confirm_under_50=True).confirm_required)

    def test_direct_always_confirms_and_never_remembers(self):
        for selection in ([], items(1), [item("blank", "empty"), item("busy", "reading")]):
            plan = build_ai_plan(selection, mode="direct", skip_confirm_under_50=True)
            self.assertTrue(plan.confirm_required)
            self.assertFalse(plan.allow_remember_skip_confirm)
        self.assertEqual(plan.direct_items, ())

    def test_disabled_ai_sends_nothing_and_reports_usage(self):
        plan = build_ai_plan(items(3), ai_enabled=False, today_ai_calls=12)
        self.assertEqual(plan.total_to_send, 0)
        self.assertIn("12", " ".join(plan.warning_lines))


class TaskTests(unittest.TestCase):
    def test_queue_stop_partial_and_resume(self):
        vm = TaskCenterViewModel()
        first = vm.submit_task("fine", "First", ["a", "b", "c"])
        second = vm.submit_task("direct", "Second", ["d"])
        self.assertEqual(first.state, TaskState.QUEUED)
        self.assertEqual(vm.start_task(first.task_id).state, TaskState.RUNNING)
        self.assertIsNone(vm.start_task(second.task_id))
        vm.update_progress(first.task_id, 1, 3, "a")
        self.assertTrue(vm.request_stop(first.task_id))
        self.assertEqual(vm.active_task.state, TaskState.STOPPING)
        self.assertFalse(vm.request_stop(first.task_id))
        partial = vm.complete_task(first.task_id, dict(done=1, stopped=True, remaining=["b", "c"]))
        self.assertEqual(partial.state, TaskState.PARTIAL)
        self.assertTrue(partial.can_resume)
        self.assertIsNotNone(partial.finished_at)
        payload = vm.build_resume_payload(first.task_id)
        self.assertEqual(payload, {"kind": "fine", "paths": ("b", "c")})
        resumed = vm.submit_task(**payload)
        self.assertEqual(vm.queued_tasks, (second, resumed))
        vm.start_task(second.task_id)
        vm.complete_task(second.task_id, dict(done=1))
        self.assertEqual(vm.start_task(resumed.task_id).remaining_paths, ("b", "c"))

    def test_partial_falls_back_to_unprocessed_suffix(self):
        vm = TaskCenterViewModel()
        task = vm.submit_task("sync", paths=("a", "b"))
        vm.start_task(task.task_id)
        task = vm.complete_task(task.task_id, dict(done=1, stopped=True))
        self.assertEqual(task.state, TaskState.PARTIAL)
        self.assertEqual(task.remaining_paths, ("b",))

    def test_stop_at_end_completes(self):
        vm = TaskCenterViewModel()
        task = vm.submit_task("remove", paths=("a",))
        vm.start_task(task.task_id)
        vm.request_stop(task.task_id)
        finished = vm.complete_task(task.task_id, dict(done=1, stopped=True))
        self.assertEqual(finished.state, TaskState.COMPLETED)
        self.assertFalse(finished.can_resume)

    def test_rate_limit_is_failed_and_keeps_remaining(self):
        vm = TaskCenterViewModel()
        task = vm.submit_task("fine", paths=("a",))
        vm.start_task(task.task_id)
        finished = vm.complete_task(task.task_id, dict(rate_limited=True, remaining=["a"]))
        self.assertEqual(finished.state, TaskState.FAILED)
        self.assertTrue(finished.rate_limited)
        self.assertEqual(vm.build_resume_payload(task.task_id)["paths"], ("a",))

    def test_log_buffer_retains_most_recent_500_lines(self):
        vm = TaskCenterViewModel()
        for index in range(510):
            vm.append_log(str(index))
        self.assertEqual(len(vm.logs), MAX_LOG_LINES)
        self.assertEqual((vm.logs[0], vm.logs[-1]), ("10", "509"))

    def test_worker_events_reach_listener_through_dispatcher(self):
        pending = Queue()
        vm = TaskCenterViewModel(dispatcher=pending.put)
        seen = []
        vm.subscribe(lambda event: seen.append((get_ident(), event)))
        task = vm.submit_task("fine", paths=("a",))
        callbacks = vm.make_library_callbacks(task.task_id)

        def worker():
            callbacks["on_start"](["a"])
            callbacks["on_progress"](1, 1, 1, 1)
            callbacks["on_log"]("line")
            callbacks["on_complete"](dict(done=1, succeeded=["a"]))

        thread = Thread(target=worker)
        thread.start()
        thread.join()
        self.assertEqual(seen, [])
        while not pending.empty():
            pending.get_nowait()()
        self.assertTrue(all(thread_id == get_ident() for thread_id, _ in seen))
        self.assertEqual(seen[2][1].current_item, "a")
        self.assertEqual(seen[-2][1], "line")
        self.assertEqual(seen[-1][1].state, TaskState.COMPLETED)


class ConnectTests(unittest.TestCase):
    def test_all_six_states_allow_skip(self):
        vm = connect.AIConnectViewModel()
        snapshots = [
            vm.begin_check(), vm.apply_check_result(None, False), vm.begin_install("准备"),
            vm.apply_check_result("doubao.exe", False), vm.apply_check_result("doubao.exe", True),
            vm.mark_failed("unexpected"),
        ]
        self.assertEqual([snapshot.state for snapshot in snapshots], [
            connect.STATE_CHECKING, connect.STATE_NOT_INSTALLED, connect.STATE_INSTALLING,
            connect.STATE_AWAITING_SCAN, connect.STATE_CONNECTED, connect.STATE_FAILED,
        ])
        for snapshot in snapshots:
            with self.subTest(state=snapshot.state):
                self.assertTrue(snapshot.can_skip)
                self.assertEqual(snapshot.can_proceed, snapshot.state == connect.STATE_CONNECTED)

    def test_install_progress(self):
        vm = connect.AIConnectViewModel()
        vm.begin_install()
        self.assertEqual(vm.update_install_progress("下载", 0.4).progress_ratio, 0.4)
        snapshot = vm.update_install_progress("安装")
        self.assertIsNone(snapshot.progress_ratio)
        self.assertEqual(snapshot.step_text, "安装")

    def test_qr_refresh_and_external_fallback(self):
        vm = connect.AIConnectViewModel()
        embedded = vm.begin_scan(b"png")
        external = vm.begin_scan(external_window_fallback=True)
        refreshed = vm.update_qr(b"new")
        self.assertEqual(embedded.qr_png_bytes, b"png")
        self.assertIsNone(external.qr_png_bytes)
        self.assertTrue(external.external_window_fallback)
        self.assertNotEqual(embedded.description, external.description)
        self.assertEqual(refreshed.qr_png_bytes, b"new")
        self.assertFalse(refreshed.external_window_fallback)

    def test_error_categories_and_copy(self):
        cases = {
            "DNS timeout": ("network", "请检查网络后重试"),
            "WinError 5": ("security_block", "可能被安全软件拦截了，请允许后重试"),
            "QR timeout": ("qr_expired", "二维码过期了，点重试获取新的"),
            "扫码已取消": ("cancelled", "已取消连接，可以随时重试或先跳过"),
            "exit code 99": ("unknown", "出了点问题，可以先跳过，以后在设置里再连接"),
        }
        for error, expected in cases.items():
            with self.subTest(error=error):
                self.assertEqual(connect.classify_connect_error(error), expected)

    def test_check_exception_retains_detail(self):
        vm = connect.AIConnectViewModel()
        snapshot = vm.apply_check_result(None, False, "permission denied")
        self.assertEqual(snapshot.state, connect.STATE_FAILED)
        self.assertEqual(snapshot.failure_category, "security_block")
        self.assertEqual(snapshot.failure_detail, "permission denied")

    def test_skip_keeps_ai_disabled_when_late_result_arrives(self):
        vm = connect.AIConnectViewModel()
        vm.begin_scan(b"png")
        skipped = vm.skip()
        self.assertTrue(vm.skipped)
        self.assertTrue(skipped.can_proceed)
        self.assertIsNone(skipped.qr_png_bytes)
        self.assertEqual(vm.mark_connected(), skipped)
        self.assertEqual(vm.update_qr(b"late"), skipped)
        self.assertFalse(vm.ai_enabled)
        vm.begin_check()
        vm.apply_check_result("doubao.exe", True)
        self.assertTrue(vm.ai_enabled)


class LibraryCallbackTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.db = DocFinderDB(self.root / "index.db")
        self.addCleanup(self.db.close)
        self.paths = []
        for name in ("合同.pdf", "会议.pdf", "计划.pdf"):
            path = self.root / name
            path.write_text(name, encoding="utf-8")
            self.paths.append(str(path))
        self.entry = dict(summary="摘要", ai_tags=["测试"], doc_date="", doc_type="", entities=[])

    def index(self):
        for path in self.paths:
            self.db.upsert_item(path, ItemMeta())

    def test_normal_import_retains_return_keys(self):
        path = self.paths[0]
        summaries = []
        result = import_documents(self.db, [{"path": path}] * 2, on_complete=summaries.append)
        self.assertEqual(result, dict(added=1, skipped=1, failed=[]))
        self.assertEqual(summaries, [dict(result, remaining=[], stopped=False)])

    def test_cancelled_import_reports_ordered_remaining_generator(self):
        summaries, progress = [], []
        result = import_documents(
            self.db, ({"path": path} for path in self.paths), cancelled=lambda: bool(progress),
            on_progress=lambda *event: progress.append(event), on_complete=summaries.append,
        )
        self.assertEqual(result, dict(added=1, skipped=0, failed=[]))
        self.assertEqual(summaries, [dict(result, remaining=self.paths[1:], stopped=True)])

    def test_normal_ai_reports_success_and_blank_separately(self):
        self.index()
        first, second, _ = self.paths
        summaries = []
        with patch("core.library.is_empty_document", side_effect=lambda path: path == second):
            with patch("core.library.direct_read_document", return_value=self.entry):
                result = ai_tag_documents(self.db, [first, second], None, ai_level="direct",
                                          on_complete=summaries.append)
        self.assertEqual(result, dict(done=2, failed=[]))
        self.assertEqual(summaries, [dict(
            ai_level="direct", total=2, done=2, succeeded=[first], skipped=[second],
            failed=[], remaining=[], stopped=False, rate_limited=False,
        )])

    def test_cancelled_ai_reports_ordered_remaining_and_preserves_return_keys(self):
        self.index()
        summaries, attempted = [], []

        def reply(path, *_args, **_kwargs):
            attempted.append(path)
            return self.entry

        with patch("core.library.direct_read_document", side_effect=reply):
            result = ai_tag_documents(self.db, self.paths, None, ai_level="direct",
                                      cancelled=lambda: bool(attempted), on_complete=summaries.append)
        self.assertEqual(result, dict(done=1, failed=[]))
        self.assertEqual(summaries, [dict(
            ai_level="direct", total=3, done=1, succeeded=self.paths[:1], skipped=[],
            failed=[], remaining=self.paths[1:], stopped=True, rate_limited=False,
        )])

    def test_cancel_before_ai_eligibility_still_reports_resume_paths(self):
        self.index()
        summaries = []
        result = ai_tag_documents(self.db, iter(self.paths), None, cancelled=lambda: True,
                                  on_complete=summaries.append)
        self.assertEqual(result, dict(done=0, failed=[]))
        self.assertEqual(summaries[0]["remaining"], self.paths)
        self.assertTrue(summaries[0]["stopped"])

    def test_failed_attempt_is_not_remaining_even_with_failure_limit_zero(self):
        self.index()
        summaries, attempted = [], []

        def fail(path, *_args, **_kwargs):
            attempted.append(path)
            raise DoubaoError("failed")

        with patch("core.library.direct_read_document", side_effect=fail):
            result = ai_tag_documents(self.db, self.paths, None, ai_level="direct",
                                      cancelled=lambda: bool(attempted), on_complete=summaries.append,
                                      failure_limit=0)
        self.assertEqual(result, dict(done=0, failed=[]))
        self.assertEqual(summaries[0]["remaining"], self.paths[1:])
        self.assertTrue(summaries[0]["stopped"])

    def test_rate_limit_reports_before_reraising_in_direct_and_coarse(self):
        self.index()
        for mode, target in (("direct", "direct_read_document"), ("coarse", "classify_candidates_with_ai")):
            with self.subTest(mode=mode):
                summaries = []
                with patch(f"core.library.{target}", side_effect=DoubaoError("busy", is_rate_limited=True)):
                    with self.assertRaises(DoubaoError) as caught:
                        ai_tag_documents(self.db, self.paths, None, ai_level=mode, on_complete=summaries.append)
                self.assertTrue(caught.exception.is_rate_limited)
                self.assertEqual(len(summaries), 1)
                self.assertTrue(summaries[0]["rate_limited"])
                self.assertFalse(summaries[0]["stopped"])
                self.assertEqual(summaries[0]["remaining"], self.paths)

    def test_coarse_cancellation_reports_pending_paths(self):
        self.index()
        summaries, progress = [], []
        result = ai_tag_documents(
            self.db, self.paths, None, ai_level="coarse", cancelled=lambda: bool(progress),
            on_progress=lambda *event: progress.append(event), on_complete=summaries.append,
        )
        self.assertEqual(result, dict(done=0, failed=[]))
        self.assertEqual(len(progress), 1)
        self.assertEqual(summaries[0]["remaining"], self.paths)
        self.assertTrue(summaries[0]["stopped"])

    def test_task_callbacks_integrate_with_library(self):
        self.index()
        vm = TaskCenterViewModel()
        event_log = []
        vm.subscribe(event_log.append)
        task = vm.submit_task("direct", "深度识别", self.paths[:1])
        with patch("core.library.direct_read_document", return_value=self.entry):
            result = ai_tag_documents(self.db, self.paths[:1], None, ai_level="direct",
                                      **vm.make_library_callbacks(task.task_id))
        self.assertEqual(result, dict(done=1, failed=[]))
        self.assertIsNone(vm.active_task)
        self.assertEqual(vm.history[0].state, TaskState.COMPLETED)
        self.assertEqual(vm.history[0].succeeded, 1)
        self.assertTrue(any(getattr(event, "current_item", None) == self.paths[0] for event in event_log))
        self.assertTrue(vm.logs)


if __name__ == "__main__":
    unittest.main()


"""Track task lifecycle and adapt library callbacks for UI consumers."""

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from enum import Enum
from threading import RLock
from time import time
from uuid import uuid4

MAX_LOG_LINES = 500
_TASK_KINDS = frozenset(("coarse", "fine", "direct", "import", "sync", "remove"))


class TaskState(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    STOPPING = "stopping"
    PARTIAL = "partial"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass(frozen=True)
class TaskRecord:
    task_id: str
    kind: str
    title: str
    state: TaskState = TaskState.QUEUED
    total: int = 0
    done: int = 0
    succeeded: int = 0
    skipped: int = 0
    failed: int = 0
    current_item: str = ""
    remaining_paths: tuple[str, ...] = ()
    failures: tuple[tuple[str, str], ...] = ()
    error: str = ""
    rate_limited: bool = False
    can_resume: bool = False
    created_at: float = field(default_factory=time)
    finished_at: float | None = None


class TaskCenterViewModel:
    def __init__(self, dispatcher: Callable[[Callable[[], None]], None] | None = None):
        self._dispatcher = dispatcher
        self._lock = RLock()
        self._active_task: TaskRecord | None = None
        self._queued_tasks: deque[TaskRecord] = deque()
        self._history: list[TaskRecord] = []
        self._finished_by_id: dict[str, TaskRecord] = {}
        self._logs: deque[str] = deque(maxlen=MAX_LOG_LINES)
        self._listeners: list[Callable[[TaskRecord | str], None]] = []

    @property
    def active_task(self):
        with self._lock:
            return self._active_task

    @property
    def queued_tasks(self):
        with self._lock:
            return tuple(self._queued_tasks)

    @property
    def history(self):
        with self._lock:
            return tuple(self._history)

    @property
    def logs(self):
        with self._lock:
            return tuple(self._logs)

    def subscribe(self, listener):
        """Listen for immutable task snapshots and log lines."""
        with self._lock:
            self._listeners.append(listener)

    def _notify(self, event):
        with self._lock:
            listeners = tuple(self._listeners)

        def deliver():
            for listener in listeners:
                listener(event)

        if listeners:
            if self._dispatcher is None:
                deliver()
            else:
                self._dispatcher(deliver)

    def submit_task(self, kind: str, title: str = "", paths: Iterable[str] = (),
                    *, total: int | None = None, task_id: str | None = None) -> TaskRecord:
        if kind not in _TASK_KINDS:
            raise ValueError(f"Unknown task kind: {kind}")
        paths = tuple(paths)
        record = TaskRecord(task_id or uuid4().hex, kind, title,
                            total=len(paths) if total is None else total, remaining_paths=paths)
        with self._lock:
            if (record.task_id in self._finished_by_id or self._is_active(record.task_id)
                    or any(task.task_id == record.task_id for task in self._queued_tasks)):
                raise ValueError(f"Duplicate task ID: {record.task_id}")
            self._queued_tasks.append(record)
        self._notify(record)
        return record

    def _is_active(self, task_id):
        return self._active_task is not None and self._active_task.task_id == task_id

    def start_task(self, task_id: str) -> TaskRecord | None:
        """Claim the head of the queue before starting a worker."""
        with self._lock:
            if self._is_active(task_id):
                return self._active_task
            if self._active_task or not self._queued_tasks or self._queued_tasks[0].task_id != task_id:
                return None
            task = replace(self._queued_tasks.popleft(), state=TaskState.RUNNING)
            self._active_task = task
        self._notify(task)
        return task

    def update_progress(self, task_id, done, total, current_item="", *,
                        succeeded=None, skipped=None, failed=None):
        with self._lock:
            if not self._is_active(task_id):
                return None
            task = self._active_task
            task = replace(task, done=done, total=total, current_item=current_item,
                           succeeded=task.succeeded if succeeded is None else succeeded,
                           skipped=task.skipped if skipped is None else skipped,
                           failed=task.failed if failed is None else failed)
            self._active_task = task
        self._notify(task)
        return task

    def request_stop(self, task_id: str) -> bool:
        with self._lock:
            if not self._is_active(task_id) or self._active_task.state != TaskState.RUNNING:
                return False
            task = replace(self._active_task, state=TaskState.STOPPING)
            self._active_task = task
        self._notify(task)
        return True

    def complete_task(self, task_id: str, summary: dict) -> TaskRecord | None:
        with self._lock:
            if not self._is_active(task_id):
                return self._finished_by_id.get(task_id)
            task = self._active_task
            total = summary.get("total", task.total)
            succeeded = summary.get("succeeded", summary.get("added", summary.get("done", task.succeeded)))
            skipped = summary.get("skipped", task.skipped)
            failed = summary.get("failed", task.failed)
            succeeded = succeeded if isinstance(succeeded, int) else len(succeeded)
            skipped = skipped if isinstance(skipped, int) else len(skipped)
            failures = summary.get("failures", task.failures if isinstance(failed, int) else failed)
            failures = tuple((entry, "") if isinstance(entry, str) else tuple(entry) for entry in failures)
            failed = failed if isinstance(failed, int) else len(failed)
            done = summary.get("done", succeeded + skipped + failed)
            remaining = tuple(summary.get("remaining", ()))
            error = summary.get("error", "")
            rate_limited = bool(summary.get("rate_limited", False))
            processed = max(done, succeeded + skipped + failed, task.done)
            partial = bool(summary.get("stopped") and (remaining or processed < total))
            if partial and "remaining" not in summary:
                remaining = task.remaining_paths[processed:]
            if partial:
                state = TaskState.PARTIAL
            elif error or rate_limited or (failed and not (succeeded or skipped)):
                state = TaskState.FAILED
            else:
                state = TaskState.COMPLETED
            task = replace(task, state=state, total=total, done=done, succeeded=succeeded, skipped=skipped,
                           failed=failed, failures=failures, remaining_paths=remaining, error=error,
                           rate_limited=rate_limited, can_resume=partial or (rate_limited and bool(remaining)),
                           current_item="", finished_at=time())
            self._active_task = None
            self._history.append(task)
            self._finished_by_id[task_id] = task
        self._notify(task)
        return task

    def build_resume_payload(self, task_id: str) -> dict | None:
        with self._lock:
            task = self._finished_by_id.get(task_id)
            if task is None or not task.can_resume:
                return None
            return {"kind": task.kind, "paths": task.remaining_paths}

    def append_log(self, line: str) -> None:
        with self._lock:
            self._logs.append(line)
        self._notify(line)

    def make_library_callbacks(self, task_id: str) -> dict[str, Callable]:
        def on_start(paths):
            task = self.start_task(task_id)
            if task is not None and paths:
                self.update_progress(task_id, task.done, task.total, paths[0])

        def on_progress(done, total, _batch, _batches):
            task = self.start_task(task_id)
            if task is not None:
                self.update_progress(task_id, done, total, task.current_item)

        def on_complete(summary):
            if self.start_task(task_id) is not None:
                self.complete_task(task_id, summary)

        return {"on_start": on_start, "on_progress": on_progress,
                "on_log": self.append_log, "on_complete": on_complete}


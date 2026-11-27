"""Local aggregate counts for AI jobs. No prompts, paths or credentials are stored."""

import json
import math
import os
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime
from pathlib import Path
from threading import Lock

from .config import get_data_dir

_current = ContextVar("docfinder_ai_task", default=None)
_KINDS = {"coarse", "fine", "direct", "inventory", "search"}


def current_task():
    return _current.get()


def _number(value):
    if type(value) in (int, float) and abs(value) <= 10**18 and math.isfinite(value):
        return value
    return None


def _envelope(raw):
    try:
        rows = [json.loads(raw)]
    except ValueError:
        rows = []
        for line in raw.splitlines():
            if line.lstrip().startswith("{"):
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    return next((row for row in reversed(rows) if isinstance(row, dict)
                 and row.get("type") == "result"), {})


class _Task:
    def __init__(self, kind, allowed):
        self.kind = kind
        self.allowed = allowed
        self.calls = self.files = self.input_chars = 0
        self.usage = {}
        self.last_balance = {}
        self.balance_change = {}

    def record_call(self, input_chars):
        self.calls += 1
        self.input_chars += input_chars

    def record_output(self, raw):
        envelope = _envelope(raw)
        for name in ("credits", "quota", "usage"):
            value = envelope.get(name)
            if isinstance(value, dict):
                before = _number(value.get("before"))
                after = _number(value.get("after"))
                if name != "usage" and after is None:
                    after = _number(value.get("remaining"))
            else:
                before = _number(envelope.get(f"{name}_before"))
                after = _number(envelope.get(f"{name}_after"))
            if name != "usage":
                if after is None:
                    after = _number(value)
                if before is None:
                    before = self.last_balance.get(name)
                if after is not None:
                    self.last_balance[name] = after
                if before is not None and after is not None:
                    self.balance_change[name] = self.balance_change.get(name, 0) + before - after
            else:
                usage = after - before if before is not None and after is not None else _number(value)
                if usage is not None:
                    self.usage[name] = self.usage.get(name, 0) + usage

    def snapshot(self):
        return dict(kind=self.kind, calls=self.calls, files=self.files, input_chars=self.input_chars,
                    balance_change=self.balance_change.copy(), usage=self.usage.copy())


@contextmanager
def _stats_lock(path):
    """Serialize the JSON read/merge/replace across processes."""
    with path.open("a+b") as lock:
        if os.name == "nt":
            import msvcrt

            deadline = time.monotonic() + 5
            while True:
                try:
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            deadline = time.monotonic() + 5
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
            yield


class QuotaTracker:
    def __init__(self, stats_path=None):
        self.path = Path(stats_path) if stats_path is not None else Path(get_data_dir()) / "ai_stats.json"
        self._lock = Lock()
        self.last_error = ""
        try:
            self._state = self._read_state()
        except OSError as exc:
            self._state = {}
            self.last_error = str(exc)

    def _read_state(self):
        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                raise ValueError("Invalid statistics file")
            if not all(isinstance(state.get(key, {}), dict) for key in ("today", "last")):
                raise ValueError("Invalid statistics counters")
            if not isinstance(state.get("tasks", []), list):
                raise ValueError("Invalid task history")
            return state
        except (FileNotFoundError, ValueError):
            return {}

    @contextmanager
    def task(self, kind, *, allowed=lambda: True):
        if kind not in _KINDS:
            raise ValueError(f"Unknown AI task: {kind}")
        task = _Task(kind, allowed)
        token = _current.set(task)
        try:
            yield task
        finally:
            _current.reset(token)
            if task.calls:
                self._record(task.snapshot())

    def today(self):
        with self._lock:
            if self._state.get("day") != date.today().isoformat():
                return dict(calls=0, files=0, input_chars=0, last=dict(self._state.get("last", {})))
            return dict(self._state.get("today", {}), last=dict(self._state.get("last", {})))

    def _record(self, last):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Acquire the file lock without blocking the UI's in-process reader.
            with _stats_lock(self.path.with_suffix(self.path.suffix + ".lock")), self._lock:
                self._state = self._read_state()
                self._merge_and_save(last)
        except OSError as exc:
            self.last_error = str(exc)

    def _merge_and_save(self, last):
        day = date.today().isoformat()
        if self._state.get("day") != day:
            self._state.update(day=day, today={})
        today = self._state.setdefault("today", {})
        for field in ("calls", "files", "input_chars"):
            previous = today.get(field, 0)
            today[field] = (previous if type(previous) is int and previous >= 0 else 0) + last[field]
        last["finished_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        self._state["last"] = last
        history = self._state.setdefault("tasks", [])
        history.append(last)
        del history[:-500]
        pending = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".quota-", delete=False) as output:
                pending = output.name
                json.dump(self._state, output, ensure_ascii=False, allow_nan=False)
            os.replace(pending, self.path)
            pending = None
            self.last_error = ""
        except OSError as exc:
            self.last_error = str(exc)
        finally:
            if pending is not None:
                try:
                    os.unlink(pending)
                except OSError:
                    pass

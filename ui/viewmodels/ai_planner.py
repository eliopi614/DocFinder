"""Route selected documents into an AI plan without performing any work."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace

from ui import copy_text as copy

FINE_THRESHOLD = 500
AUTO_CONFIRM_LIMIT = 50
_THRESHOLD_WARNING = f"待{copy.AI_FINE_NAME}超过 {FINE_THRESHOLD} 个文件。"


@dataclass(frozen=True)
class PlanItem:
    path: str
    name: str
    status: str
    last_failed_mode: str = ""
    duplicate_count: int = 0


@dataclass(frozen=True)
class AIPlan:
    requested_mode: str
    coarse_items: tuple[str, ...]
    fine_items: tuple[str, ...]
    direct_items: tuple[str, ...]
    retry_coarse_items: tuple[str, ...]
    retry_fine_items: tuple[str, ...]
    skipped_empty: tuple[str, ...]
    skipped_already_fine: tuple[str, ...]
    skipped_reading: tuple[str, ...]
    pending_deep_read: tuple[str, ...]
    exceeds_fine_threshold: bool
    total_to_send: int
    confirm_required: bool
    allow_remember_skip_confirm: bool
    duplicate_group_count: int
    warning_lines: tuple[str, ...]
    _fine_order: tuple[bool, ...] = field(default=(), repr=False, compare=False)


def _from_record(record):
    level = record.get("ai_level", "none")
    if level == "empty" or record.get("is_empty"):
        status = "empty"
    elif record.get("is_reading"):
        status = "reading"
    elif level == "read_failed":
        status = level
    elif record.get("rate_limited"):
        status = "rate_limited"
    elif record.get("ai_failed"):
        status = "ai_failed"
    elif level == "none" and record.get("manual_tags"):
        status = "manual"
    else:
        status = level
    return PlanItem(record["path"], record["name"], status,
                    record.get("last_failed_mode", ""), record.get("duplicate_count", 0))


def build_ai_plan(
    items: Iterable[PlanItem | Mapping],
    *,
    mode="smart",
    force_reread=False,
    skip_confirm_under_50=False,
    ai_enabled=True,
    today_ai_calls=0,
) -> AIPlan:
    destinations = {"coarse": "coarse_items", "fine": "fine_items", "direct": "direct_items"}
    if mode != "smart" and mode not in destinations:
        raise ValueError(f"Unknown AI mode: {mode}")
    send_buckets = (*destinations.values(), "retry_coarse_items", "retry_fine_items")
    buckets = {name: [] for name in (*send_buckets, "skipped_empty", "skipped_already_fine",
                                    "skipped_reading", "pending_deep_read")}
    fine_order = []
    duplicates = 0
    for item in items:
        if not isinstance(item, PlanItem):
            item = _from_record(item)
        duplicates += item.duplicate_count > 0
        status = item.status
        if status == "empty":
            bucket = "skipped_empty"
        elif status == "reading":
            bucket = "skipped_reading"
        elif status == "read_failed" and mode != "direct":
            bucket = "pending_deep_read"
        elif mode != "smart":
            bucket = destinations[mode]
        elif status in ("ai_failed", "rate_limited"):
            bucket = "retry_coarse_items" if item.last_failed_mode == "coarse" else "retry_fine_items"
        elif status == "fine" and not force_reread:
            bucket = "skipped_already_fine"
        else:
            bucket = "fine_items"
        if ai_enabled or bucket not in send_buckets:
            buckets[bucket].append(item.path)
            if bucket in ("fine_items", "retry_fine_items"):
                fine_order.append(bucket == "retry_fine_items")

    total = sum(len(buckets[name]) for name in send_buckets)
    exceeds = len(fine_order) > FINE_THRESHOLD
    direct = mode == "direct"
    warnings = []
    if not ai_enabled:
        warnings.append(copy.AI_DISABLED_SETTINGS_HINT)
    if today_ai_calls:
        warnings.append(copy.STATUSBAR_QUOTA_FMT.format(count=today_ai_calls))
    if duplicates:
        warnings.append(copy.BATCH_DUPLICATE_HINT_FMT.format(count=duplicates))
    if buckets["pending_deep_read"] or direct:
        warnings.append(copy.DEEP_ACTION_HINT)
    if exceeds:
        warnings.append(_THRESHOLD_WARNING)
    return AIPlan(
        requested_mode=mode,
        **{name: tuple(paths) for name, paths in buckets.items()},
        exceeds_fine_threshold=exceeds,
        total_to_send=total,
        confirm_required=direct or (total > 0 and (
            total > AUTO_CONFIRM_LIMIT or exceeds or not skip_confirm_under_50
        )),
        allow_remember_skip_confirm=not direct,
        duplicate_group_count=duplicates,
        warning_lines=tuple(warnings),
        _fine_order=tuple(fine_order),
    )


def apply_threshold_choice(plan: AIPlan, choice: str) -> AIPlan:
    """Apply the threshold decision while preserving the input order within each mode."""
    if choice not in ("top_500", "all_coarse"):
        raise ValueError(f"Unknown threshold choice: {choice}")
    if not plan.exceeds_fine_threshold:
        return plan

    order = plan._fine_order or ((False,) * len(plan.fine_items) + (True,) * len(plan.retry_fine_items))
    warnings = tuple(line for line in plan.warning_lines if line != _THRESHOLD_WARNING)
    if choice == "top_500":
        retries = sum(order[:FINE_THRESHOLD])
        return replace(
            plan, fine_items=plan.fine_items[:FINE_THRESHOLD - retries],
            retry_fine_items=plan.retry_fine_items[:retries],
            exceeds_fine_threshold=False,
            total_to_send=plan.total_to_send - len(order) + FINE_THRESHOLD,
            warning_lines=warnings, _fine_order=order[:FINE_THRESHOLD],
        )

    fine = iter(plan.fine_items)
    retries = iter(plan.retry_fine_items)
    all_fine = tuple(next(retries if retry else fine) for retry in order)
    return replace(
        plan, coarse_items=plan.coarse_items + all_fine,
        fine_items=(), retry_fine_items=(), exceeds_fine_threshold=False,
        warning_lines=warnings, _fine_order=(),
    )


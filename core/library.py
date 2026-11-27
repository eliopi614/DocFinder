"""Workspace discovery, explicit import and document tagging."""

import os
import sqlite3
import stat
import time
from dataclasses import replace

from .ads_meta import read_meta
from .ai_client import (DocumentReadError, DoubaoError, RATE_LIMIT_MESSAGE, SessionExpiredError, direct_read_document,
                        summarize_documents_batch)
from .db import _identity, _path_key, compute_content_hash, is_busy_error
from .dedup import group_similar_documents
from .full_scan import classify_candidates_with_ai
from .extractor import extract_comparison_text, extract_text, is_empty_document
from .models import ItemMeta, classify_path, is_work_document, normalize_tags
from .scanner import _entries, _is_reparse, _roots


def _work_entries(roots, cancelled):
    for root in _roots(roots):
        if cancelled and cancelled():
            return
        for path, info in _entries(root, cancelled):
            if is_work_document(path, info):
                yield path, info


def iter_work_documents(roots, cancelled=None):
    for path, _ in _work_entries(roots, cancelled):
        yield path


def scan_new_documents(db, roots, cancelled=None):
    indexed = db.indexed_keys()
    seen = set()
    new = []
    skipped = 0
    for path, info in _work_entries(roots, cancelled):
        key = _path_key(path)
        if key in seen:
            continue
        seen.add(key)
        if key in indexed:
            skipped += 1
            continue
        new.append(dict(path=path, name=os.path.basename(path), size=info.st_size,
                        mtime=info.st_mtime, category=classify_path(path)))
    return new, skipped


def import_documents(db, items, cancelled=None, on_progress=None, *, on_complete=None):
    result = dict(added=0, skipped=0, failed=[])
    seen = db.indexed_keys()
    pending = iter(items)
    stopped = False
    remaining = []
    for position, item in enumerate(pending, 1):
        if cancelled and cancelled():
            stopped = True
            if on_complete is not None:
                remaining = [os.path.abspath(item["path"])]
                remaining.extend(os.path.abspath(entry["path"]) for entry in pending)
            break
        path = os.path.abspath(item["path"])
        key = _path_key(path)
        try:
            if key in seen:
                result["skipped"] += 1
                continue
            info = os.lstat(path)
            if not stat.S_ISREG(info.st_mode) or _is_reparse(info):
                raise OSError("只能入库普通文件")
            meta = read_meta(path) or ItemMeta()
            digest = compute_content_hash(path)
            imported = False
            with db._transaction(wait=0.5):
                if db.get_item(path) is not None:
                    result["skipped"] += 1
                else:
                    current = os.lstat(path)
                    if (_is_reparse(current) or (_identity(current), current.st_size, current.st_mtime_ns)
                            != (_identity(info), info.st_size, info.st_mtime_ns)):
                        raise OSError("文件在入库期间发生变化")
                    if "suggested_tags" in item:
                        meta = replace(meta, ai_tags=normalize_tags(item["suggested_tags"]))
                    if "summary" in item:
                        meta = replace(meta, summary=item["summary"])
                    level = "coarse" if "suggested_tags" in item or "summary" in item else None
                    db._upsert(path, meta, info.st_size, info.st_mtime, False, _identity(info), level,
                               digest)
                    imported = True
            seen.add(key)
            if imported:
                result["added"] += 1
        except sqlite3.OperationalError as exc:
            if not is_busy_error(exc):
                raise
            result["failed"].append(path)
        except OSError:
            result["failed"].append(path)
        finally:
            if on_progress:
                on_progress(position, path)
    if on_complete is not None:
        on_complete(dict(result, failed=list(result["failed"]), remaining=remaining, stopped=stopped))
    return result


def _pack_batches(prepared):
    batches = []
    batch = []
    size = 0
    for item in prepared:
        length = len(item["text"])
        if batch and (len(batch) == 8 or size + length > 10_000):
            batches.append(batch)
            batch, size = [], 0
        batch.append(item)
        size += length
    if batch:
        batches.append(batch)
    # Avoid a small final batch when the preceding one can spare members.
    if len(batches) > 1:
        previous, tail = batches[-2:]
        while len(tail) < 4 and len(previous) > 4:
            if sum(len(item["text"]) for item in tail) + len(previous[-1]["text"]) > 10_000:
                break
            tail.insert(0, previous.pop())
    return batches


def _verified_read_groups(paths):
    for candidates in group_similar_documents(paths):
        if len(candidates) == 1:
            yield candidates
            continue
        # Filename grouping chooses the representative order only. Identical bytes
        # or equivalent complete extracted text can establish a conversion copy.
        by_hash = {}
        for path in candidates:
            digest = compute_content_hash(path)
            by_hash.setdefault(digest or path, []).append(path)
        if len(by_hash) == 1:
            yield from by_hash.values()
            continue
        groups = []
        conversions = {}
        for group in by_hash.values():
            path = group[0]
            extension = os.path.splitext(path)[1].lower()
            content = " ".join(extract_comparison_text(path).split())
            counterpart = ".pdf" if extension == ".docx" else ".docx"
            matched = conversions.pop((counterpart, content), None) if content else None
            if matched is not None:
                matched.extend(group)
            else:
                groups.append(group)
                if content:
                    conversions.setdefault((extension, content), group)
        yield from groups


def _verified_classification_groups(items):
    by_path = {item["path"]: item for item in items}
    for group in _verified_read_groups(by_path):
        yield [by_path[path] for path in group]


def ai_tag_documents(db, paths, doubao_exe, force=False, cancelled=None, on_item=None,
                     *, ai_level="fine", on_start=None, on_progress=None, on_log=None, on_grouped=None,
                     failure_limit=None, on_complete=None):
    """Read one representative per group and publish each indexed file's result."""
    if ai_level not in ("coarse", "fine", "direct"):
        raise ValueError("ai_level must be coarse, fine or direct")
    result = dict(done=0, failed=[])
    eligible = []
    seen = set()
    processed = set()
    succeeded = []
    skipped = []
    stopped = False

    def stop_requested():
        nonlocal stopped
        if cancelled and cancelled():
            stopped = True
            return True
        return False

    def finish(rate_limited=False):
        if on_complete is not None:
            on_complete(dict(
                ai_level=ai_level, total=len(eligible), done=result["done"],
                succeeded=succeeded, skipped=skipped, failed=list(result["failed"]),
                remaining=[path for path in eligible if path not in processed],
                stopped=stopped, rate_limited=rate_limited,
            ))
        return result

    def report(path, meta=None, error=None, *, is_empty=False):
        if on_complete is not None and (meta is not None or error is not None):
            processed.add(path)
            if error is None:
                (skipped if is_empty else succeeded).append(path)
        if error is not None:
            if failure_limit is None or len(result["failed"]) < failure_limit:
                result["failed"].append((path, error))
        elif meta is not None:
            result["done"] += 1
        if on_item:
            on_item(path, meta, error)

    def save(path, data):
        try:
            meta = db.update_ai_meta(
                path, **data, ai_level="fine" if ai_level == "direct" else ai_level,
                on_ads_failure=(lambda p: on_log(f"{os.path.basename(p)}：摘要仅保存到索引。")) if on_log else None,
            )
        except (OSError, KeyError) as exc:
            report(path, error=str(exc))
        else:
            report(path, meta)

    if stop_requested() and on_complete is None:
        return result
    # With a completion listener, finish collecting eligible resume paths
    # after an early stop without reporting new errors or starting AI work.
    for path in paths:
        if not stopped and stop_requested() and on_complete is None:
            return result
        key = _path_key(path)
        if key in seen:
            continue
        seen.add(key)
        item = db.get_item(path)
        if item is None or not os.path.isfile(path):
            if not stopped:
                report(path, error=f"找不到已入库的文件：{path}")
        elif not item["is_dir"] and (force or (item["ai_level"] == "none" and is_work_document(path))):
            eligible.append(os.fspath(path))

    if stopped:
        return finish()

    if ai_level == "coarse":
        def apply_batch(batch, _completed):
            for item in batch["work_confirmed"]:
                save(item["path"], dict(summary=item["summary"], ai_tags=item["suggested_tags"],
                                        doc_date="", doc_type="", entities=[]))
            for item in (*batch["need_review"], *batch["ignored"]):
                report(item["path"], error=item.get("reason") or "AI 未返回该文件的粗读结果")

        try:
            classify_candidates_with_ai(
                [{"path": path, "name": os.path.basename(path)} for path in eligible], doubao_exe,
                cancelled=stop_requested if cancelled else None, on_batch=apply_batch,
                on_progress=on_progress, on_log=on_log, coarse=True, on_grouped=on_grouped,
                group_documents=_verified_classification_groups,
            )
        except DoubaoError as exc:
            finish(rate_limited=exc.is_rate_limited)
            raise
        return finish()

    direct = ai_level == "direct"
    candidates = []
    completed = 0
    for path in eligible:
        if stop_requested():
            return finish()
        if not is_empty_document(path):
            candidates.append(path)
            continue
        try:
            report(path, db.mark_empty(path), is_empty=True)
        except KeyError as exc:
            report(path, error=str(exc))
        else:
            if on_log:
                on_log(f"空文档，已跳过豆包：{os.path.basename(path)}")
        completed += 1

    groups = [[path] for path in candidates] if direct else list(_verified_read_groups(candidates))
    if on_grouped:
        on_grouped(len(candidates) - len(groups))
    if on_log:
        on_log(f"相似分组已合并 {len(candidates) - len(groups)} 个副本。")

    prepared = []
    failed_since_progress = 0
    for group in groups:
        if stop_requested():
            return finish()
        path = group[0]
        text = "" if direct else extract_text(path, max_chars=1800).strip()[:1800]
        if not direct and not text:
            for member in group:
                db.mark_read_failed(member)
                report(member, error="本地未提取到正文，可选择 AI 直读。")
            completed += len(group)
            failed_since_progress += len(group)
            if on_progress and failed_since_progress >= 10:
                failed_since_progress = 0
                on_progress(completed, len(eligible), 0, 0)
        else:
            prepared.append(dict(path=path, text=text, members=group))

    batches = [[item] for item in prepared] if direct else _pack_batches(prepared)
    if on_progress:
        on_progress(completed, len(eligible), 0, len(batches))
    session_id = None
    session_files = session_chars = 0
    max_session_files = 20 if direct else 80
    for number, batch in enumerate(batches, 1):
        if stop_requested():
            break
        if number > 1:
            time.sleep(1.5)
            if stop_requested():
                break
        chars = sum(len(item["text"]) for item in batch)
        if session_files + len(batch) > max_session_files or session_chars + chars > 120_000:
            session_id = None
            session_files = session_chars = 0
        members = [path for item in batch for path in item["members"]]
        if on_start:
            on_start(members)
        prefix = f"第 {number}/{len(batches)} 批"
        if on_log:
            on_log(f"{prefix} · 发送 {len(batch)} 个代表文件，覆盖 {len(members)} 项，正文 {chars} 字。")
        session_files += len(batch)
        session_chars += chars
        try:
            if direct:
                try:
                    entry = direct_read_document(batch[0]["path"], doubao_exe, session_id=session_id)
                except SessionExpiredError:
                    if not session_id or stop_requested():
                        raise
                    session_id = None
                    session_files = 1
                    entry = direct_read_document(batch[0]["path"], doubao_exe)
                response = {"items": [dict(entry, index=0)], "session_id": entry.get("session_id")}
            else:
                response = summarize_documents_batch(batch, doubao_exe, session_id=session_id)
        except (DoubaoError, OSError) as exc:
            if isinstance(exc, DoubaoError) and exc.is_rate_limited:
                if on_log:
                    on_log(RATE_LIMIT_MESSAGE)
                finish(rate_limited=True)
                raise DoubaoError(RATE_LIMIT_MESSAGE, exc.raw, exc.log_path,
                                  is_rate_limited=True) from exc
            if not isinstance(exc, DocumentReadError):
                session_id = None
                session_files = session_chars = 0
            if on_log:
                on_log(f"{prefix} · {exc}")
            for member in members:
                if isinstance(exc, DocumentReadError):
                    db.mark_read_failed(member)
                report(member, error=str(exc))
        else:
            session_id = response.get("session_id") or session_id
            by_index = {item["index"]: item for item in response["items"]}
            if on_log:
                on_log(f"{prefix} · 已收到 {len(by_index)} 项 AI 结果。")
            for index, item in enumerate(batch):
                entry = by_index.get(index)
                for member in item["members"]:
                    if entry is None:
                        preview = response.get("preview")
                        detail = f"\n原始输出预览：{preview}" if preview else ""
                        report(member, error="AI 未返回该文件的精读结果。" + detail)
                    else:
                        save(member, {key: entry[key] for key in
                                      ("summary", "ai_tags", "doc_date", "doc_type", "entities")})
        completed += len(members)
        if on_progress:
            on_progress(completed, len(eligible), number, len(batches))
    return finish()

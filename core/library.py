"""Workspace discovery, explicit import and document tagging."""

import os
import stat
import time
from dataclasses import replace

from .ads_meta import read_meta
from .ai_client import (DocumentReadError, DoubaoError, RATE_LIMIT_MESSAGE, direct_read_document,
                        summarize_documents_batch)
from .db import _identity, _path_key, compute_content_hash
from .dedup import group_similar_documents
from .full_scan import classify_candidates_with_ai
from .extractor import extract_text, is_empty_document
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


def import_documents(db, items, cancelled=None, on_progress=None):
    result = dict(added=0, skipped=0, failed=[])
    seen = db.indexed_keys()
    for position, item in enumerate(items, 1):
        if cancelled and cancelled():
            break
        path = os.path.abspath(item["path"])
        key = _path_key(path)
        try:
            if key in seen:
                result["skipped"] += 1
                continue
            imported = False
            with db._transaction():
                if db.get_item(path) is not None:
                    result["skipped"] += 1
                else:
                    info = os.lstat(path)
                    if not stat.S_ISREG(info.st_mode) or _is_reparse(info):
                        raise OSError("只能入库普通文件")
                    meta = read_meta(path) or ItemMeta()
                    if "suggested_tags" in item:
                        meta = replace(meta, ai_tags=normalize_tags(item["suggested_tags"]))
                    if "summary" in item:
                        meta = replace(meta, summary=item["summary"])
                    level = "coarse" if "suggested_tags" in item or "summary" in item else None
                    db._upsert(path, meta, info.st_size, info.st_mtime, False, _identity(info), level,
                               compute_content_hash(path))
                    imported = True
            seen.add(key)
            if imported:
                result["added"] += 1
        except OSError:
            result["failed"].append(path)
        finally:
            if on_progress:
                on_progress(position, path)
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


def ai_tag_documents(db, paths, doubao_exe, force=False, cancelled=None, on_item=None,
                     *, ai_level="fine", on_start=None, on_progress=None, on_log=None, on_grouped=None):
    """Read one representative per group and publish each indexed file's result."""
    if ai_level not in ("coarse", "fine", "direct"):
        raise ValueError("ai_level must be coarse, fine or direct")
    result = dict(done=0, failed=[])
    if cancelled and cancelled():
        return result
    eligible = []
    seen = set()

    def report(path, meta=None, error=None):
        if error is not None:
            result["failed"].append((path, error))
        elif meta is not None:
            result["done"] += 1
        if on_item:
            on_item(path, meta, error)

    def save(path, data):
        try:
            meta = db.update_ai_meta(path, **data, ai_level="fine" if ai_level == "direct" else ai_level)
        except (OSError, KeyError) as exc:
            report(path, error=str(exc))
        else:
            report(path, meta)

    for path in paths:
        if cancelled and cancelled():
            return result
        key = _path_key(path)
        if key in seen:
            continue
        seen.add(key)
        item = db.get_item(path)
        if item is None or not os.path.isfile(path):
            report(path, error=f"找不到已入库的文件：{path}")
        elif not item["is_dir"] and (force or (item["ai_level"] == "none" and is_work_document(path))):
            eligible.append(os.fspath(path))

    if ai_level == "coarse":
        def apply_batch(batch, _completed):
            for item in batch["work_confirmed"]:
                save(item["path"], dict(summary=item["summary"], ai_tags=item["suggested_tags"],
                                        doc_date="", doc_type="", entities=[]))
            for item in (*batch["need_review"], *batch["ignored"]):
                report(item["path"], error=item.get("reason") or "AI 未返回该文件的粗读结果")

        classify_candidates_with_ai(
            [{"path": path, "name": os.path.basename(path)} for path in eligible], doubao_exe,
            cancelled=cancelled, on_batch=apply_batch, on_progress=on_progress, on_log=on_log,
            coarse=True, on_grouped=on_grouped,
        )
        return result

    direct = ai_level == "direct"
    candidates = []
    completed = 0
    for path in eligible:
        if cancelled and cancelled():
            return result
        if not is_empty_document(path):
            candidates.append(path)
            continue
        try:
            report(path, db.mark_empty(path))
        except KeyError as exc:
            report(path, error=str(exc))
        else:
            if on_log:
                on_log(f"空文档，已跳过豆包：{os.path.basename(path)}")
        completed += 1

    groups = [[path] for path in candidates] if direct else group_similar_documents(candidates)
    if on_grouped:
        on_grouped(len(candidates) - len(groups))
    if on_log:
        on_log(f"相似分组已合并 {len(candidates) - len(groups)} 个副本。")

    prepared = []
    for group in groups:
        if cancelled and cancelled():
            return result
        path = group[0]
        text = "" if direct else extract_text(path, max_chars=1800).strip()[:1800]
        if not direct and not text:
            for member in group:
                db.mark_read_failed(member)
                report(member, error="本地未提取到正文，可选择 AI 直读。")
            completed += len(group)
        else:
            prepared.append(dict(path=path, text=text, members=group))

    batches = [[item] for item in prepared] if direct else _pack_batches(prepared)
    if on_progress:
        on_progress(completed, len(eligible), 0, len(batches))
    session_id = None
    session_files = session_chars = 0
    for number, batch in enumerate(batches, 1):
        if cancelled and cancelled():
            break
        if number > 1:
            time.sleep(1.5)
            if cancelled and cancelled():
                break
        chars = sum(len(item["text"]) for item in batch)
        if session_files + len(batch) > 80 or session_chars + chars > 120_000:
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
                # Keep each direct-read sandbox and its context isolated.
                entry = direct_read_document(batch[0]["path"], doubao_exe)
                response = {"items": [dict(entry, index=0)], "session_id": None}
            else:
                response = summarize_documents_batch(batch, doubao_exe, session_id=session_id)
        except (DoubaoError, OSError) as exc:
            if isinstance(exc, DoubaoError) and exc.is_rate_limited:
                if on_log:
                    on_log(RATE_LIMIT_MESSAGE)
                raise DoubaoError(RATE_LIMIT_MESSAGE, exc.raw, exc.log_path,
                                  is_rate_limited=True) from exc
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
    return result

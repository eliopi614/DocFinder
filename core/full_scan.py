"""Classify workspace candidates in bounded batches using Doubao."""

import os
import time

from .ai_client import (DoubaoError, JSON_VALUE_RULES, RATE_LIMIT_MESSAGE, _run_doubao, extract_json_object,
                        output_preview, response_session_id,
                        salvage_classification, save_raw_output)
from .dedup import group_similar_documents
from .models import normalize_tags

_SECTIONS = ("work_confirmed", "need_review", "ignored")


def _classify_batch(batch, doubao_exe, *, coarse=False, session_id=None):
    lines = [f"{idx}: {item.get('name') or os.path.basename(item['path'])}"
             for idx, item in enumerate(batch)]
    instructions = (
        "这是已入库文件的粗读。仅凭文件名为每个编号给出标签和摘要，"
        "把全部编号放入 work_confirmed，其余两个数组留空。无法判断内容时只写文件名能确认的信息。"
        if coarse else
        "根据文件名分类。工作文档放入 work_confirmed，不能推断的放入 need_review，"
        "非工作文档放入 ignored。"
    )
    prompt = (
        instructions + "只输出 JSON。标签最多3个，每个编号只出现一次。" + JSON_VALUE_RULES + "格式：\n"
        '{"work_confirmed":[{"index":0,"suggested_tags":["合同"],"summary":"采购合同"}],'
        '"need_review":[{"index":1}],"ignored":[2]}\n\n'
        + "\n".join(lines)
    )
    raw = _run_doubao(prompt, doubao_exe=doubao_exe, **({"session_id": session_id} if session_id else {}))
    parsed = extract_json_object(raw, _SECTIONS)
    if not any(isinstance(parsed.get(key), list) for key in _SECTIONS):
        parsed = salvage_classification(raw)

    result = {key: [] for key in _SECTIONS}
    seen = set()
    for key in _SECTIONS:
        entries = parsed.get(key)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            idx = entry.get("index") if isinstance(entry, dict) else entry
            if isinstance(idx, str) and idx.strip().isascii() and idx.strip().isdecimal():
                try:
                    idx = int(idx)
                except ValueError:
                    continue
            if type(idx) is not int or not 0 <= idx < len(batch) or idx in seen:
                continue
            seen.add(idx)
            item = dict(batch[idx])
            if key == "work_confirmed":
                fields = entry if isinstance(entry, dict) else {}
                tags = fields.get("suggested_tags")
                item["suggested_tags"] = normalize_tags(tags)[:3] if isinstance(tags, list) else []
                item["summary"] = str(fields.get("summary") or "").strip()[:80]
            elif key == "need_review":
                item["reason"] = str(entry.get("reason") or "") if isinstance(entry, dict) else ""
            result[key].append(item)

    if not seen:
        preview = output_preview(raw)
        raise DoubaoError(f"无法从豆包回复中解析出有效分类。回复开头：{preview or '（空）'}",
                          raw, save_raw_output(raw, "parse_fail"))
    result["need_review"].extend(dict(item, reason="AI未明确归类")
                                 for idx, item in enumerate(batch) if idx not in seen)
    return result, response_session_id(raw)


def classify_candidates_with_ai(candidates, doubao_exe=None, batch_size=15,
                                cancelled=None, on_batch=None, *, on_progress=None,
                                on_log=None, on_grouped=None, coarse=False,
                                group_documents=group_similar_documents):
    if batch_size < 1:
        raise ValueError("batch_size 必须为正数")
    batch_size = min(batch_size, 15)
    result = {key: [] for key in (*_SECTIONS, "errors")}
    groups = list(group_documents(candidates))
    total = sum(map(len, groups))
    batch_count = (len(groups) + batch_size - 1) // batch_size
    completed = successes = session_files = 0
    session_id = None
    if on_grouped:
        on_grouped(total - len(groups))
    if on_log:
        on_log(f"已通过相似分组跳过 {total - len(groups)} 个重复/副本文件。"
               f"将发送 {len(groups)} 个代表文件名，共 {batch_count} 批。")
    if on_progress:
        on_progress(0, total, 0, batch_count)
    for offset in range(0, len(groups), batch_size):
        if cancelled and cancelled():
            break
        if offset:
            time.sleep(1)
            if cancelled and cancelled():
                break
        portion = groups[offset:offset + batch_size]
        batch = [group[0] for group in portion]
        number = offset // batch_size + 1
        prefix = f"第 {number}/{batch_count} 批"
        members = {representative["path"]: group for representative, group in zip(batch, portion)}
        if on_log:
            names = "、".join(item.get("name") or os.path.basename(item["path"]) for item in batch)
            on_log(f"{prefix} · 发送 {len(batch)} 个代表文件名：{names}")
        batch_result = {key: [] for key in (*_SECTIONS, "errors")}
        try:
            if session_files + len(batch) > 300:
                session_id = None
                session_files = 0
            session_files += len(batch)
            classified, returned_id = _classify_batch(batch, doubao_exe, coarse=coarse, session_id=session_id)
            session_id = returned_id or session_id
            for key, entries in classified.items():
                for entry in entries:
                    fields = {field: entry[field] for field in ("suggested_tags", "summary", "reason")
                              if field in entry}
                    batch_result[key].extend(dict(item, **fields) for item in members[entry["path"]])
            successes += 1
            if on_log:
                summary = "；".join(
                    f"{entry.get('name') or os.path.basename(entry['path'])}：{entry.get('summary', '')}"
                    for entry in classified["work_confirmed"][:3]
                )
                on_log(f"{prefix} · 返回确认 {len(batch_result['work_confirmed'])} 项、"
                       f"待确认 {len(batch_result['need_review'])} 项、忽略 {len(batch_result['ignored'])} 项"
                       + (f"。摘要：{summary}" if summary else "。"))
        except DoubaoError as exc:
            session_id = None
            session_files = 0
            if exc.is_rate_limited:
                if on_log:
                    on_log(RATE_LIMIT_MESSAGE)
                raise DoubaoError(RATE_LIMIT_MESSAGE, exc.raw, exc.log_path,
                                  is_rate_limited=True) from exc
            if not exc.log_path:
                exc.log_path = save_raw_output(exc.raw or str(exc), "classify_fail")
            error = f"{prefix}：{exc}"
            batch_result["errors"].append(error)
            batch_result["need_review"] = [dict(item, reason=f"AI 分类失败：{error}")
                                           for group in portion for item in group]
            if on_log:
                on_log(error)
        for key, items in batch_result.items():
            result[key].extend(items)
        completed += sum(map(len, portion))
        if on_batch:
            on_batch(batch_result, completed)
        if on_progress:
            on_progress(completed, total, number, batch_count)
    if result["errors"] and not successes:
        raise DoubaoError("所有已执行的豆包分类批次均失败：\n" + "\n".join(result["errors"]))
    return result

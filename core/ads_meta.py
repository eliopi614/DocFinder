"""Read and write metadata that travels with files and directories."""

import ctypes
import json
import os
from dataclasses import asdict, fields, replace
from datetime import datetime, timezone
from threading import RLock

from .models import ItemMeta, normalize_tags

ADS_STREAM_NAME = "docfinder_meta"
FOLDER_META_FILE = ".docfinder_meta.json"
FILE_ATTRIBUTE_HIDDEN = 0x2
_LOCK = RLock()
_LIST_FIELDS = {"manual_tags", "ai_tags", "entities"}


def _read_json(path: str) -> ItemMeta | None:
    try:
        with open(path, encoding="utf-8") as source:
            data = json.load(source)
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    values = {}
    for field in fields(ItemMeta):
        if field.name not in data:
            continue
        value = data[field.name]
        if field.name in _LIST_FIELDS:
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                return None
        elif not isinstance(value, str):
            return None
        values[field.name] = value
    return ItemMeta(**values)


def _ads_path(path: str) -> str:
    # A directory path with a trailing separator must still address its own stream.
    return f"{os.path.normpath(path)}:{ADS_STREAM_NAME}"


def read_meta(path: str) -> ItemMeta | None:
    with _LOCK:
        if os.name == "nt":
            meta = _read_json(_ads_path(path))
            if meta is not None:
                return meta
        if os.path.isdir(path):
            return _read_json(os.path.join(path, FOLDER_META_FILE))
        return None


def _write_json(path: str, payload: str) -> bool:
    try:
        with open(path, "w", encoding="utf-8") as destination:
            destination.write(payload)
    except OSError:
        return False
    return True


def _write_sidecar(path: str, payload: str) -> bool:
    try:
        # Windows refuses to recreate an existing hidden file in "w" mode.
        with open(path, "r+", encoding="utf-8") as destination:
            destination.write(payload)
            destination.truncate()
    except FileNotFoundError:
        return _write_json(path, payload)
    except OSError:
        return False
    return True


def write_meta(path: str, meta: ItemMeta) -> bool:
    payload = json.dumps(asdict(meta), ensure_ascii=False)
    with _LOCK:
        if not os.path.exists(path):
            return False
        stream_written = os.name == "nt" and _write_json(_ads_path(path), payload)
        if not os.path.isdir(path):
            return stream_written

        sidecar = os.path.join(path, FOLDER_META_FILE)
        sidecar_written = _write_sidecar(sidecar, payload)
        if sidecar_written and os.name == "nt":
            kernel32 = ctypes.windll.kernel32
            attrs = kernel32.GetFileAttributesW(ctypes.c_wchar_p(sidecar))
            if attrs != -1:
                kernel32.SetFileAttributesW(ctypes.c_wchar_p(sidecar), attrs | FILE_ATTRIBUTE_HIDDEN)

        # If the stream is readable, it takes precedence over the sidecar.
        return stream_written or (sidecar_written and read_meta(path) == meta)


def merge_tag_values(meta: ItemMeta, add_tags: list[str],
                     remove_tags: list[str] | None = None) -> ItemMeta:
    removed = {tag.casefold() for tag in normalize_tags(remove_tags or [])}
    tags = normalize_tags([*meta.manual_tags, *add_tags])
    return replace(meta, manual_tags=[tag for tag in tags if tag.casefold() not in removed],
                   updated_at=datetime.now(timezone.utc).isoformat())


def merge_manual_tags(path: str, add_tags: list[str], remove_tags: list[str] | None = None) -> ItemMeta:
    with _LOCK:
        meta = merge_tag_values(read_meta(path) or ItemMeta(), add_tags, remove_tags)
        write_meta(path, meta)
        return meta

"""Synchronize indexed locations inside explicitly selected workspaces."""

import os
import stat
from collections import Counter, defaultdict

from .db import DocFinderDB, _identity, _meta, _path_key, compute_content_hash
from .models import is_work_document


EXCLUDED_DIR_NAMES = {
    "windows", "program files", "program files (x86)", "programdata", "appdata",
    "$recycle.bin", "system volume information", "recovery", "perflogs",
    "node_modules", ".git", "__pycache__", ".venv", "venv", ".cache", "temp", "tmp",
}


def _is_reparse(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _hidden(path, info):
    return os.path.basename(path).startswith(".") or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN
    )


def _roots(roots):
    for root in {_path_key(path): os.path.abspath(path) for path in roots}.values():
        try:
            info = os.lstat(root)
        except OSError:
            continue
        if (stat.S_ISDIR(info.st_mode) and not _is_reparse(info)
                and not _hidden(root, info)
                and os.path.basename(root).casefold() not in EXCLUDED_DIR_NAMES):
            yield root


def _entries(root, cancelled=None):
    pending = [root]
    while pending:
        if cancelled and cancelled():
            return
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    if cancelled and cancelled():
                        return
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if _is_reparse(info) or _hidden(entry.path, info):
                        continue
                    if stat.S_ISDIR(info.st_mode):
                        if entry.name.casefold() not in EXCLUDED_DIR_NAMES:
                            pending.append(entry.path)
                    elif stat.S_ISREG(info.st_mode):
                        yield entry.path, info
        except OSError:
            continue


def _in_roots(path, roots):
    for root in roots:
        try:
            if os.path.commonpath((root, path)) == root:
                return True
        except ValueError:
            continue
    return False


def sync_directories(db: DocFinderDB, roots: list[str], remove_missing: bool = True) -> dict:
    roots = list(_roots(roots))
    paths = {_path_key(path): (path, info)
             for root in roots for path, info in _entries(root)}
    work_keys = {key for key, (path, info) in paths.items() if is_work_document(path, info)}
    counts = dict(scanned=len(work_keys), added=0, updated=0, removed=0, new_documents=0)
    with db._transaction():
        locations = db._indexed_locations()
        indexed = {row["path_key"] for row in locations}
        identities = Counter(row["file_identity"] for row in locations)
        available_roots = [_path_key(root) for root in _roots(roots)]
        missing = []
        for location in locations:
            key, path, identity = location["path_key"], location["path"], location["file_identity"]
            if not _in_roots(key, available_roots):
                continue
            try:
                info = os.lstat(path)
            except (FileNotFoundError, NotADirectoryError):
                missing.append((path, identity))
            except OSError:
                continue
            else:
                current_identity = _identity(info)
                if key in paths and stat.S_ISREG(info.st_mode) and not _is_reparse(info):
                    if (not location["content_hash"] or current_identity != identity or
                            info.st_size != location["size"] or info.st_mtime != location["mtime"]):
                        db._set_file_snapshot(key, current_identity, info.st_size, info.st_mtime,
                                              compute_content_hash(path))

        # Match stable file IDs on the same volume. Copies and ambiguous hard links
        # cannot claim a missing item's metadata.
        wanted = {identity for _, identity in missing if identity and identities[identity] == 1}
        targets = defaultdict(list)
        if wanted:
            for key, (path, _) in paths.items():
                if key in indexed or not _in_roots(key, available_roots):
                    continue
                try:
                    info = os.lstat(path)
                except OSError:
                    continue
                identity = _identity(info)
                if identity in wanted and not _is_reparse(info) and stat.S_ISREG(info.st_mode):
                    targets[identity].append((key, path, info))

        for path, identity in missing:
            matches = targets.get(identity, ())
            if identity and identities[identity] == 1 and len(matches) == 1:
                key, target, info = matches[0]
                item = db.get_item(path)
                db._upsert(target, _meta(item), info.st_size, info.st_mtime, False, identity, item["ai_level"],
                           compute_content_hash(target))
                db._delete(path)
                indexed.add(key)
                counts["updated"] += 1
            elif remove_missing:
                counts["removed"] += db._delete(path)
        counts["new_documents"] = len(work_keys - indexed)
    return counts

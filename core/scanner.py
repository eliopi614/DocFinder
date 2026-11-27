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
    locations = db._indexed_locations()
    indexed = {row["path_key"] for row in locations}
    identities = Counter(row["file_identity"] for row in locations)
    available_roots = [_path_key(root) for root in _roots(roots)]
    missing = []
    snapshots = {}

    def sample(path, info):
        try:
            digest = compute_content_hash(path)
            current = os.lstat(path)
        except OSError:
            return None
        if digest and (_identity(current), current.st_size, current.st_mtime_ns) == (
            _identity(info), info.st_size, info.st_mtime_ns
        ):
            return current, digest
        return None

    for location in locations:
        key, path, identity = location["path_key"], location["path"], location["file_identity"]
        if not _in_roots(key, available_roots):
            continue
        try:
            info = os.lstat(path)
        except (FileNotFoundError, NotADirectoryError):
            missing.append(location)
            continue
        except OSError:
            continue
        if key not in paths or not stat.S_ISREG(info.st_mode) or _is_reparse(info):
            continue
        changed = (_identity(info), info.st_size, info.st_mtime) != (identity, location["size"], location["mtime"])
        previous = location["content_hash"]
        if changed or not previous.startswith("sha256:"):
            snapshot = sample(path, info)
            if snapshot:
                info, digest = snapshot
                snapshots[key] = (path, info, digest, changed or (previous.startswith("sha256:") and previous != digest))

    wanted = {row["file_identity"] for row in missing
              if row["file_identity"] and identities[row["file_identity"]] == 1}
    targets = defaultdict(list)
    if wanted:
        for key, (path, _) in paths.items():
            if key in indexed:
                continue
            try:
                # DirEntry.stat may omit Windows file identity fields.
                info = os.lstat(path)
            except OSError:
                continue
            identity = _identity(info)
            if identity in wanted and not _is_reparse(info) and stat.S_ISREG(info.st_mode):
                targets[identity].append((key, path, info))

    moves = {}
    for identity, matches in targets.items():
        if len(matches) == 1:
            key, target, info = matches[0]
            snapshot = sample(target, info)
            if snapshot:
                moves[identity] = (key, target, *snapshot)

    def unchanged(path, previous):
        try:
            info = os.lstat(path)
        except OSError:
            return False
        return (not _is_reparse(info) and
                (_identity(info), info.st_size, info.st_mtime_ns) ==
                (_identity(previous), previous.st_size, previous.st_mtime_ns))

    with db._transaction():
        available_roots = [_path_key(root) for root in _roots(available_roots)]
        current = {row["path_key"]: row for row in db._indexed_locations()}
        indexed = set(current)
        for old in locations:
            key = old["path_key"]
            if key in snapshots and current.get(key) == old and _in_roots(key, available_roots):
                path, info, digest, changed = snapshots[key]
                if unchanged(path, info):
                    db._set_file_snapshot(key, _identity(info), info.st_size, info.st_mtime, digest, changed)
        current_identities = Counter(row["file_identity"] for row in current.values())
        for old in missing:
            key, path, identity = old["path_key"], old["path"], old["file_identity"]
            if current.get(key) != old or not _in_roots(key, available_roots):
                continue
            try:
                os.lstat(path)
            except (FileNotFoundError, NotADirectoryError):
                pass
            except OSError:
                continue
            else:
                continue
            move = moves.get(identity)
            if move and current_identities[identity] == 1:
                target_key, target, info, digest = move
                if target_key not in indexed and unchanged(target, info):
                    item = db.get_item(path)
                    db._upsert(target, _meta(item), info.st_size, info.st_mtime, False, identity,
                               item["ai_level"], digest)
                    db._delete(path)
                    indexed.add(target_key)
                    counts["updated"] += 1
                    continue
            if not move and remove_missing:
                counts["removed"] += db._delete(path)
        counts["new_documents"] = len(work_keys - indexed)
    return counts

"""SQLite index for metadata stored on disk."""

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing, contextmanager
from dataclasses import asdict, fields
from datetime import datetime, timezone
from threading import RLock

from .ads_meta import merge_tag_values, read_meta, write_meta
from .models import CATEGORY_ALL, ItemMeta, classify_path, is_work_document, normalize_tags

_JSON_FIELDS = ("manual_tags", "ai_tags", "entities")
_META_FIELDS = tuple(field.name for field in fields(ItemMeta))


def _path_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def compute_content_hash(path: str) -> str:
    """Fingerprint a stable regular file by size and the first/last 4 KiB."""
    try:
        with open(path, "rb") as source:
            start = os.fstat(source.fileno())
            if not stat.S_ISREG(start.st_mode):
                return ""
            head = source.read(4096)
            if start.st_size > 4096:
                source.seek(max(0, start.st_size - 4096))
                tail = source.read(4096)
            else:
                tail = head
            end = os.fstat(source.fileno())
            if (start.st_size, start.st_mtime_ns) != (end.st_size, end.st_mtime_ns):
                return ""
    except OSError:
        return ""
    return f"{start.st_size}:{hashlib.sha1(head).hexdigest()}:{hashlib.sha1(tail).hexdigest()}"


def _weighted_fields(name, path, meta):
    return tuple(value.casefold() for value in (
        name, "\n".join(meta.manual_tags), "\n".join(meta.ai_tags), meta.summary,
        "\n".join((path, *meta.entities, meta.doc_type)),
    ))


def _identity(info: os.stat_result | None) -> str:
    return f"{info.st_dev}:{info.st_ino}" if info and info.st_ino else ""


def _meta(item: dict) -> ItemMeta:
    return ItemMeta(**{field: item[field] for field in _META_FIELDS})


def _item(row: sqlite3.Row) -> dict:
    result = dict(row)
    for field in _JSON_FIELDS:
        result[field] = json.loads(result[field])
    result["is_dir"] = bool(result["is_dir"])
    if result.pop("is_empty", 0):
        result["ai_level"] = "empty"
    del result["path_key"]
    del result["search_text"]
    del result["file_identity"]
    return result


class DocFinderDB:
    def __init__(self, db_path: str):
        self._lock = RLock()
        self._connection = sqlite3.connect(db_path, timeout=10, check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        try:
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.executescript("""
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY,
                    path_key TEXT NOT NULL UNIQUE,
                    path TEXT NOT NULL,
                    name TEXT NOT NULL,
                    category TEXT NOT NULL,
                    size INTEGER NOT NULL,
                    mtime REAL NOT NULL,
                    is_dir INTEGER NOT NULL,
                    manual_tags TEXT NOT NULL,
                    ai_tags TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    doc_date TEXT NOT NULL,
                    doc_type TEXT NOT NULL,
                    entities TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    search_text TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS last_sync (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    finished_at TEXT NOT NULL,
                    succeeded INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS items_category_date ON items(category, doc_date);
                CREATE INDEX IF NOT EXISTS items_date ON items(doc_date);
                CREATE VIRTUAL TABLE IF NOT EXISTS item_search USING fts5(
                    search_text, content='items', content_rowid='id',
                    tokenize='trigram case_sensitive 1'
                );
                CREATE TRIGGER IF NOT EXISTS items_insert AFTER INSERT ON items BEGIN
                    INSERT INTO item_search(rowid, search_text)
                    VALUES (new.id, new.search_text);
                END;
                CREATE TRIGGER IF NOT EXISTS items_delete AFTER DELETE ON items BEGIN
                    INSERT INTO item_search(item_search, rowid, search_text)
                    VALUES ('delete', old.id, old.search_text);
                END;
                CREATE TRIGGER IF NOT EXISTS items_update AFTER UPDATE OF search_text ON items
                WHEN old.search_text <> new.search_text BEGIN
                    INSERT INTO item_search(item_search, rowid, search_text)
                    VALUES ('delete', old.id, old.search_text);
                    INSERT INTO item_search(rowid, search_text)
                    VALUES (new.id, new.search_text);
                END;
            """)
            self._migrate()
        except Exception:
            self._connection.close()
            raise

    def _migrate(self):
        with self._transaction():
            version = self._connection.execute("PRAGMA user_version").fetchone()[0]
            if version < 2:
                self._connection.execute(
                    "ALTER TABLE items ADD COLUMN file_identity TEXT NOT NULL DEFAULT ''"
                )
                rows = self._connection.execute(
                    "SELECT id, path, is_dir, manual_tags, summary FROM items"
                ).fetchall()
                for row in rows:
                    path = row["path"]
                    if ((row["is_dir"] or not is_work_document(path))
                            and not json.loads(row["manual_tags"]) and not row["summary"].strip()):
                        self._connection.execute("DELETE FROM items WHERE id = ?", (row["id"],))
                        continue
                    try:
                        info = os.stat(path)
                    except OSError:
                        info = None
                    self._connection.execute(
                        "UPDATE items SET category = ?, file_identity = ? WHERE id = ?",
                        (classify_path(path, row["is_dir"]), _identity(info), row["id"]),
                    )
            if version < 3:
                self._connection.execute("""
                    ALTER TABLE items ADD COLUMN ai_level TEXT NOT NULL DEFAULT 'none'
                    CHECK(ai_level IN ('none', 'coarse', 'fine', 'read_failed'))
                """)
                self._connection.execute("""
                    UPDATE items SET ai_level = 'coarse'
                    WHERE trim(summary) <> '' OR json_array_length(ai_tags) > 0
                """)
            elif version == 3:
                # Preserve primary keys and the existing FTS table and triggers.
                self._connection.execute("CREATE TEMP TABLE saved_ai_levels AS SELECT id, ai_level FROM items")
                self._connection.execute("CREATE UNIQUE INDEX temp.saved_ai_level_id ON saved_ai_levels(id)")
                self._connection.execute("ALTER TABLE items DROP COLUMN ai_level")
                self._connection.execute("""
                    ALTER TABLE items ADD COLUMN ai_level TEXT NOT NULL DEFAULT 'none'
                    CHECK(ai_level IN ('none', 'coarse', 'fine', 'read_failed'))
                """)
                self._connection.execute("""
                    UPDATE items SET ai_level = (SELECT ai_level FROM saved_ai_levels WHERE id = items.id)
                """)
                self._connection.execute("DROP TABLE saved_ai_levels")
            if version < 4:
                self._connection.execute("PRAGMA user_version = 4")
            if version < 5:
                columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(items)")}
                if "content_hash" not in columns:
                    self._connection.execute("ALTER TABLE items ADD COLUMN content_hash TEXT NOT NULL DEFAULT ''")
                self._connection.execute("""
                    CREATE INDEX IF NOT EXISTS items_content_hash ON items(content_hash)
                    WHERE content_hash <> ''
                """)
                self._connection.execute("""
                    CREATE VIRTUAL TABLE IF NOT EXISTS item_search_v5 USING fts5(
                        name, manual, ai, summary, context, tokenize='trigram case_sensitive 1'
                    )
                """)
                self._connection.execute("""
                    CREATE TRIGGER IF NOT EXISTS items_delete_v5 AFTER DELETE ON items
                    BEGIN DELETE FROM item_search_v5 WHERE rowid = old.id; END
                """)
                self._connection.execute("""
                    CREATE TRIGGER IF NOT EXISTS items_update_v5 AFTER UPDATE OF
                        name, path, manual_tags, ai_tags, summary, entities, doc_type ON items
                    WHEN old.name <> new.name OR old.path <> new.path OR
                         old.manual_tags <> new.manual_tags OR old.ai_tags <> new.ai_tags OR
                         old.summary <> new.summary OR old.entities <> new.entities OR old.doc_type <> new.doc_type
                    BEGIN
                        UPDATE item_search_v5 SET
                            name = CASE WHEN old.name = new.name THEN name ELSE lower(new.name) END,
                            manual = CASE WHEN old.manual_tags = new.manual_tags THEN manual ELSE lower(
                                coalesce((SELECT group_concat(value, char(10))
                                          FROM json_each(new.manual_tags)), '')) END,
                            ai = CASE WHEN old.ai_tags = new.ai_tags THEN ai ELSE lower(
                                coalesce((SELECT group_concat(value, char(10))
                                          FROM json_each(new.ai_tags)), '')) END,
                            summary = CASE WHEN old.summary = new.summary THEN summary ELSE lower(new.summary) END,
                            context = lower(new.path || char(10) || coalesce(
                                (SELECT group_concat(value, char(10)) FROM json_each(new.entities)), '')
                                || char(10) || new.doc_type)
                        WHERE rowid = new.id;
                    END
                """)
                self._connection.execute("DELETE FROM item_search_v5")
                self._connection.executemany(
                    "INSERT INTO item_search_v5(rowid, name, manual, ai, summary, context) VALUES (?, ?, ?, ?, ?, ?)",
                    ((row["id"], *_weighted_fields(row["name"], row["path"], _meta(_item(row))))
                     for row in self._connection.execute("SELECT * FROM items")),
                )
                self._connection.execute("PRAGMA user_version = 5")
            if version < 6:
                # Extend the public AI state without rebuilding the constrained items table.
                columns = {row["name"] for row in self._connection.execute("PRAGMA table_info(items)")}
                if "is_empty" not in columns:
                    self._connection.execute(
                        "ALTER TABLE items ADD COLUMN is_empty INTEGER NOT NULL DEFAULT 0 CHECK(is_empty IN (0, 1))"
                    )
                self._connection.execute("PRAGMA user_version = 6")

    @contextmanager
    def _transaction(self):
        with self._lock, self._connection:
            self._connection.execute("BEGIN IMMEDIATE")
            yield

    def close(self):
        with self._lock:
            self._connection.close()

    def _upsert(self, path: str, meta: ItemMeta, size: int, mtime: float, is_dir: bool, file_identity: str = "",
                ai_level: str | None = None, content_hash: str | None = None):
        path = os.path.abspath(path)
        name = os.path.basename(path) or path
        values = asdict(meta)
        search_text = "\n".join((
            name, path, *meta.manual_tags, *meta.ai_tags, meta.summary,
            *meta.entities, meta.doc_type,
        )).casefold()
        for field in _JSON_FIELDS:
            values[field] = json.dumps(values[field], ensure_ascii=False)
        stored_level = "none" if ai_level == "empty" else ai_level
        self._connection.execute("""
            INSERT INTO items (
                path_key, path, name, category, size, mtime, is_dir, manual_tags,
                ai_tags, summary, doc_date, doc_type, entities, updated_at, search_text,
                file_identity, ai_level, content_hash, is_empty
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(path_key) DO UPDATE SET
                path = excluded.path, name = excluded.name, category = excluded.category,
                size = excluded.size, mtime = excluded.mtime, is_dir = excluded.is_dir,
                manual_tags = excluded.manual_tags, ai_tags = excluded.ai_tags,
                summary = excluded.summary, doc_date = excluded.doc_date,
                doc_type = excluded.doc_type, entities = excluded.entities,
                updated_at = excluded.updated_at, search_text = excluded.search_text,
                file_identity = COALESCE(NULLIF(excluded.file_identity, ''), items.file_identity),
                ai_level = COALESCE(?, NULLIF(items.ai_level, 'none'), excluded.ai_level),
                content_hash = COALESCE(?, items.content_hash),
                is_empty = CASE WHEN ? IS NULL THEN items.is_empty ELSE excluded.is_empty END
        """, (
            _path_key(path), path, name, classify_path(path, is_dir), size, mtime,
            is_dir, *(values[field] for field in _META_FIELDS), search_text, file_identity,
            stored_level or ("coarse" if meta.summary or meta.ai_tags else "none"), content_hash or "",
            int(ai_level == "empty"), stored_level, content_hash, ai_level,
        ))
        self._connection.execute("""
            INSERT OR REPLACE INTO item_search_v5(rowid, name, manual, ai, summary, context)
            VALUES ((SELECT id FROM items WHERE path_key = ?), ?, ?, ?, ?, ?)
        """, (_path_key(path), *_weighted_fields(name, path, meta)))

    def upsert_item(self, path: str, meta: ItemMeta, size: int | None = None, mtime: float | None = None,
                    is_dir: bool = False, *, ai_level: str | None = None):
        try:
            info = os.stat(path)
        except OSError:
            info = None
        if size is None:
            size = info.st_size if info is not None else 0
        if mtime is None:
            mtime = info.st_mtime if info is not None else 0.0
        content_hash = compute_content_hash(path) if info is not None and not is_dir else ""
        with self._lock, self._connection:
            self._upsert(path, meta, size, mtime, is_dir, _identity(info), ai_level, content_hash)

    def get_item(self, path: str) -> dict | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM items WHERE path_key = ?", (_path_key(path),)
            ).fetchone()
        return _item(row) if row is not None else None

    def _delete(self, path: str):
        return self._connection.execute(
            "DELETE FROM items WHERE path_key = ?", (_path_key(path),)
        ).rowcount

    def delete_item(self, path: str):
        with self._lock, self._connection:
            self._delete(path)

    def search(self, query: str = "", category: str = "all", date_from: str = "",
               date_to: str = "", limit: int | None = 200, *, ai_level: str | None = None,
               pending_only: bool = False, tags_and_name_only: bool = False,
               fold_duplicates: bool = False) -> list[dict]:
        conditions = []
        parameters = []
        if category != CATEGORY_ALL:
            conditions.append("i.category = ?")
            parameters.append(category)
        if ai_level == "manual":
            conditions.append("json_array_length(i.manual_tags) > 0")
        elif ai_level == "empty":
            conditions.append("i.is_empty = 1")
        elif ai_level in ("none", "coarse", "fine", "read_failed"):
            conditions.append("i.is_empty = 0 AND i.ai_level = ?")
            parameters.append(ai_level)
        if pending_only:
            conditions.append("i.is_empty = 0 AND i.ai_level = 'none'")
        if date_from:
            conditions.append("i.doc_date >= ?")
            parameters.append(date_from)
        if date_to:
            conditions.append("i.doc_date <> '' AND i.doc_date <= ?")
            parameters.append(date_to)

        terms = list(dict.fromkeys(query.casefold().split()))
        long_terms = ['"' + term.replace('"', '""') + '"' for term in terms if len(term) >= 3 and "\0" not in term]
        short_terms = [term for term in terms if len(term) < 3 or "\0" in term]
        columns = [("name", 10.0), ("manual", 8.0), ("ai", 5.0)]
        if not tags_and_name_only:
            columns += [("summary", 1.0), ("context", 0.0)]
        cte = []
        cte_parameters = []
        joins = ""
        relevance = "0.0"
        score_parameters = []
        if long_terms:
            match = " AND ".join(long_terms)
            if tags_and_name_only:
                match = "{name manual ai} : (" + match + ")"
            cte.append("""long_matches AS MATERIALIZED (
                SELECT rowid, -bm25(item_search_v5, 10.0, 8.0, 5.0, 1.0, 0.0) AS score
                FROM item_search_v5 WHERE item_search_v5 MATCH ?
            )""")
            cte_parameters.append(match)
            joins += " JOIN long_matches m ON m.rowid = i.id"
            relevance = "m.score"
        if short_terms:
            joins += " JOIN item_search_v5 f ON f.rowid = i.id"
            predicates = [f"instr(f.{column}, ?) > 0" for column, _ in columns]
            for term in short_terms:
                conditions.append("(" + " OR ".join(predicates) + ")")
                parameters.extend([term] * len(columns))
                for (column, weight), predicate in zip(columns, predicates):
                    if weight:
                        relevance += f" + CASE WHEN {predicate} THEN {weight}e-6 ELSE 0 END"
                        score_parameters.append(term)
        if terms and not any(word in query for word in ("目录", "规划", "培训", "大纲", "清单")):
            relevance = f"""({relevance}) * CASE WHEN EXISTS (
                SELECT 1 FROM json_each(i.ai_tags)
                WHERE value IN ('汇总目录', '工作规划', '培训课件')
            ) THEN 0.2 ELSE 1.0 END"""
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        cte.append(f"hits AS (SELECT i.*, {relevance} AS relevance FROM items i{joins}{where})")
        if fold_duplicates:
            group = "CASE WHEN content_hash <> '' THEN content_hash ELSE path_key END"
            cte.append(f"""ranked AS (
                SELECT *, row_number() OVER (PARTITION BY {group} ORDER BY mtime DESC, path_key) AS position,
                       max(relevance) OVER (PARTITION BY {group}) AS group_score
                FROM hits
            )""")
            source, filter_, order = "ranked", " WHERE position = 1", "group_score"
            projection = """ranked.*, CASE WHEN ranked.content_hash <> '' THEN (
                SELECT count(*) - 1 FROM items copies
                WHERE copies.content_hash = ranked.content_hash AND copies.content_hash <> ''
            ) ELSE 0 END AS duplicate_count"""
        else:
            source, filter_, order = "hits", "", "relevance"
            projection = "*"
        with self._lock:
            rows = self._connection.execute(
                f"WITH {', '.join(cte)} SELECT {projection} FROM {source}{filter_} "
                f"ORDER BY {order} DESC, updated_at DESC, path_key LIMIT ?",
                (*cte_parameters, *score_parameters, *parameters, -1 if limit is None else max(0, limit)),
            ).fetchall()
        results = []
        for row in rows:
            item = _item(row)
            item.pop("position", None)
            item.pop("group_score", None)
            item.pop("relevance", None)
            results.append(item)
        return results

    def duplicate_paths(self, content_hash, path):
        if not content_hash:
            return []
        with self._lock:
            return [row[0] for row in self._connection.execute("""
                SELECT path FROM items WHERE content_hash = ? AND content_hash <> '' AND path_key <> ?
                ORDER BY mtime DESC, path_key
            """, (content_hash, _path_key(path)))]

    def index_counts(self) -> tuple[int, int, int]:
        with self._lock:
            return tuple(self._connection.execute("""
                SELECT COUNT(*), COUNT(CASE WHEN TRIM(summary) <> '' THEN 1 END),
                       COUNT(CASE WHEN json_array_length(manual_tags) > 0 THEN 1 END)
                FROM items
            """).fetchone())

    def get_last_sync(self) -> tuple[str, bool] | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT finished_at, succeeded FROM last_sync WHERE id = 1"
            ).fetchone()
        return (row[0], bool(row[1])) if row else None

    def record_sync(self, finished_at: str, succeeded: bool):
        with self._lock, self._connection:
            self._connection.execute("""
                INSERT INTO last_sync VALUES (1, ?, ?)
                ON CONFLICT(id) DO UPDATE SET finished_at = excluded.finished_at,
                                              succeeded = excluded.succeeded
            """, (finished_at, succeeded))

    def get_all_tags(self, limit: int = 50) -> list[tuple[str, int]]:
        counts = {}
        spellings = {}
        with self._lock, closing(self._connection.execute(
            "SELECT manual_tags, ai_tags FROM items ORDER BY path_key"
        )) as rows:
            for row in rows:
                tags = normalize_tags([*json.loads(row[0]), *json.loads(row[1])])
                for tag in tags:
                    key = tag.casefold()
                    spellings.setdefault(key, tag)
                    counts[key] = counts.get(key, 0) + 1
        ranked = sorted(counts, key=lambda key: (-counts[key], key))
        return [(spellings[key], counts[key]) for key in ranked[:max(0, limit)]]

    def batch_update_tags(self, paths: list[str], add_tags: list[str],
                          remove_tags: list[str] | None = None) -> dict:
        result = dict(updated=0, ads_failed=[])
        unique_paths = {_path_key(path): os.path.abspath(path) for path in paths}
        for path in unique_paths.values():
            with self._transaction():
                try:
                    info = os.stat(path)
                except (FileNotFoundError, NotADirectoryError):
                    continue
                existing = self.get_item(path)
                meta = _meta(existing) if existing else read_meta(path) or ItemMeta()
                meta = merge_tag_values(meta, add_tags, remove_tags)
                self._upsert(path, meta, info.st_size, info.st_mtime,
                             stat.S_ISDIR(info.st_mode), _identity(info),
                             content_hash=compute_content_hash(path) if stat.S_ISREG(info.st_mode) else "")
                if not write_meta(path, meta):
                    result["ads_failed"].append(path)
            result["updated"] += 1
        return result

    def get_tags_for(self, paths) -> dict:
        result = {}
        with self._lock:
            for path in paths:
                row = self._connection.execute(
                    "SELECT manual_tags, ai_tags FROM items WHERE path_key = ?", (_path_key(path),)
                ).fetchone()
                result[path] = dict(manual=json.loads(row[0]) if row else [],
                                    ai=json.loads(row[1]) if row else [])
        return result

    def indexed_keys(self) -> set[str]:
        with self._lock:
            return {row[0] for row in self._connection.execute("SELECT path_key FROM items")}

    def pending_ai_paths(self, limit=None) -> list[str]:
        with self._lock:
            rows = self._connection.execute("""
                SELECT path FROM items
                WHERE is_dir = 0 AND is_empty = 0 AND ai_level = 'none'
                  AND category IN ('word', 'excel', 'ppt', 'pdf')
                ORDER BY path_key
            """)
            paths = []
            for row in rows:
                if limit is not None and len(paths) >= limit:
                    break
                if is_work_document(row[0]):
                    paths.append(row[0])
            return paths

    def update_ai_meta(self, path, summary, ai_tags, doc_date, doc_type, entities,
                       ai_level="fine") -> ItemMeta:
        with self._transaction():
            item = self.get_item(path)
            if item is None:
                raise KeyError(f"文件尚未入库：{path}")
            meta = _meta(item)
            meta.summary = summary
            meta.ai_tags = normalize_tags(ai_tags)
            meta.doc_date = doc_date
            meta.doc_type = doc_type
            meta.entities = list(entities)
            meta.updated_at = datetime.now(timezone.utc).isoformat()
            self._upsert(item["path"], meta, item["size"], item["mtime"], item["is_dir"],
                         ai_level=ai_level)
            write_meta(item["path"], meta)
        return meta

    def mark_read_failed(self, path: str) -> bool:
        with self._transaction():
            changed = self._connection.execute(
                "UPDATE items SET ai_level = 'read_failed', is_empty = 0 WHERE path_key = ?", (_path_key(path),)
            )
            return bool(changed.rowcount)

    def mark_empty(self, path: str) -> ItemMeta:
        with self._transaction():
            item = self.get_item(path)
            if item is None:
                raise KeyError(f"文件尚未入库：{path}")
            meta = _meta(item)
            meta.summary = ""
            self._upsert(item["path"], meta, item["size"], item["mtime"], item["is_dir"],
                         ai_level="empty")
            write_meta(item["path"], meta)
        return meta

    def update_manual_summary(self, path: str, summary: str) -> bool:
        with self._transaction():
            item = self.get_item(path)
            if item is None:
                return False
            meta = _meta(item)
            meta.summary = summary
            self._upsert(item["path"], meta, item["size"], item["mtime"], item["is_dir"],
                         ai_level=item["ai_level"])
            write_meta(item["path"], meta)
        return True

    def data_version(self) -> int:
        with self._lock:
            return self._connection.execute("PRAGMA data_version").fetchone()[0]

    def _indexed_locations(self):
        with self._lock:
            return self._connection.execute(
                "SELECT path_key, path, file_identity, content_hash, size, mtime FROM items"
            ).fetchall()

    def _set_file_snapshot(self, key, identity, size, mtime, content_hash):
        self._connection.execute(
            "UPDATE items SET file_identity = ?, size = ?, mtime = ?, content_hash = ? WHERE path_key = ?",
            (identity, size, mtime, content_hash, key),
        )

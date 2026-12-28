from __future__ import annotations

import gc
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from typing import Any, Iterable, Iterator

from .paths import DB_PATH

_local = threading.local()
_init_lock = threading.Lock()
_initialized = False

SCHEMA = """
CREATE TABLE IF NOT EXISTS files (
  fs_id INTEGER PRIMARY KEY,
  path TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  parent TEXT NOT NULL,
  isdir INTEGER NOT NULL,
  size INTEGER NOT NULL DEFAULT 0,
  category INTEGER NOT NULL DEFAULT 6,
  md5 TEXT,
  ext TEXT,
  ctime INTEGER,
  mtime INTEGER
);
CREATE INDEX IF NOT EXISTS idx_files_parent ON files(parent);
CREATE INDEX IF NOT EXISTS idx_files_parent_isdir_size ON files(parent, isdir, size DESC);
CREATE INDEX IF NOT EXISTS idx_files_isdir_size ON files(isdir, size DESC);
CREATE INDEX IF NOT EXISTS idx_files_category ON files(category);
CREATE INDEX IF NOT EXISTS idx_files_ext ON files(ext);
CREATE INDEX IF NOT EXISTS idx_files_md5 ON files(md5);
CREATE INDEX IF NOT EXISTS idx_files_mtime ON files(mtime);
CREATE INDEX IF NOT EXISTS idx_files_name ON files(name);
CREATE INDEX IF NOT EXISTS idx_files_isdir_mtime ON files(isdir, mtime);
CREATE INDEX IF NOT EXISTS idx_files_isdir_category_size ON files(isdir, category, size);
CREATE INDEX IF NOT EXISTS idx_files_photo_mtime ON files(isdir, category, mtime DESC);
CREATE INDEX IF NOT EXISTS idx_files_isdir_ext_size ON files(isdir, ext, size);
CREATE INDEX IF NOT EXISTS idx_files_md5_size ON files(md5, size);
CREATE INDEX IF NOT EXISTS idx_files_name_size ON files(name, size);

CREATE TABLE IF NOT EXISTS dir_stats (
  path TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  parent TEXT NOT NULL,
  size INTEGER NOT NULL DEFAULT 0,
  file_count INTEGER NOT NULL DEFAULT 0,
  dir_count INTEGER NOT NULL DEFAULT 0,
  mtime INTEGER
);
CREATE INDEX IF NOT EXISTS idx_dir_parent ON dir_stats(parent);
CREATE INDEX IF NOT EXISTS idx_dir_size ON dir_stats(size DESC);

CREATE TABLE IF NOT EXISTS scan_queue (
  path TEXT PRIMARY KEY,
  status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kv (
  k TEXT PRIMARY KEY,
  v TEXT
);

CREATE TABLE IF NOT EXISTS favorites (
  path TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  isdir INTEGER NOT NULL,
  added_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS recents (
  path TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  isdir INTEGER NOT NULL,
  visited_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS oplog (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  kind TEXT NOT NULL,
  action TEXT NOT NULL,
  path TEXT,
  detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_oplog_ts ON oplog(ts DESC);

CREATE TABLE IF NOT EXISTS syslog (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts INTEGER NOT NULL,
  kind TEXT NOT NULL,
  action TEXT NOT NULL,
  path TEXT,
  detail TEXT,
  duration_ms INTEGER
);
CREATE INDEX IF NOT EXISTS idx_syslog_ts ON syslog(ts DESC);

CREATE TABLE IF NOT EXISTS photo_meta (
  fs_id INTEGER PRIMARY KEY,
  date_taken INTEGER
);
"""

_search_ready = False
_search_lock = threading.Lock()


def connect() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA wal_autocheckpoint=1000")
        conn.execute("PRAGMA journal_size_limit=33554432")
        conn.execute("PRAGMA temp_store=FILE")
        conn.execute("PRAGMA cache_size=-1000")
        conn.execute("PRAGMA mmap_size=0")
        _local.conn = conn
    return conn


def _ensure_oplog_columns(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(oplog)").fetchall()}
    extras = {
        "ip": "TEXT",
        "request_id": "TEXT",
        "duration_ms": "INTEGER",
    }
    for name, decl in extras.items():
        if name not in cols:
            conn.execute(f"ALTER TABLE oplog ADD COLUMN {name} {decl}")


def init() -> None:
    global _initialized
    with _init_lock:
        conn = connect()
        conn.executescript(SCHEMA)
        _ensure_oplog_columns(conn)
        conn.commit()
        for suffix in ("", "-wal", "-shm"):
            path = DB_PATH.with_name(DB_PATH.name + suffix)
            if path.exists():
                try:
                    os.chmod(path, 0o600)
                except OSError:
                    pass
        _initialized = True


@contextmanager
def tx() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def kv_get(key: str, default: Any = None) -> Any:
    row = connect().execute("SELECT v FROM kv WHERE k=?", (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row["v"])
    except json.JSONDecodeError:
        return row["v"]


def kv_set(key: str, value: Any) -> None:
    with tx() as conn:
        conn.execute(
            "INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v",
            (key, json.dumps(value, ensure_ascii=False)),
        )


def search_index_ready() -> bool:
    return _search_ready


def _ensure_fts_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS files_fts USING fts5(name, path, tokenize='trigram')"
    )


def _fts_replace(conn: sqlite3.Connection, fs_id: int, name: str, path: str) -> None:
    try:
        conn.execute("DELETE FROM files_fts WHERE rowid=?", (fs_id,))
        conn.execute(
            "INSERT INTO files_fts(rowid, name, path) VALUES (?, ?, ?)",
            (fs_id, name, path),
        )
    except sqlite3.OperationalError:
        return


def rebuild_search_index() -> None:
    global _search_ready
    with _search_lock:
        conn = connect()
        _ensure_fts_table(conn)
        file_count = conn.execute("SELECT COUNT(*) AS n FROM files").fetchone()["n"]
        fts_count = conn.execute("SELECT COUNT(*) AS n FROM files_fts").fetchone()["n"]
        if int(file_count or 0) == int(fts_count or 0):
            conn.commit()
            _search_ready = True
            return
        _search_ready = False
        conn.execute("DELETE FROM files_fts")
        conn.commit()
        last_id = -1
        batch = 20_000
        while True:
            rows = conn.execute(
                "SELECT fs_id, name, path FROM files WHERE fs_id > ? ORDER BY fs_id ASC LIMIT ?",
                (last_id, batch),
            ).fetchall()
            if not rows:
                break
            conn.executemany(
                "INSERT INTO files_fts(rowid, name, path) VALUES (?, ?, ?)",
                [(r["fs_id"], r["name"], r["path"]) for r in rows],
            )
            conn.commit()
            last_id = int(rows[-1]["fs_id"])
        gc.collect()
        _search_ready = True


def start_search_index() -> None:
    threading.Thread(target=rebuild_search_index, name="pan-search-index", daemon=True).start()


def reset_index() -> None:
    with tx() as conn:
        conn.execute("DELETE FROM files")
        conn.execute("DELETE FROM dir_stats")
        conn.execute("DELETE FROM scan_queue")
        conn.execute("DELETE FROM kv WHERE k LIKE 'scan.%' OR k LIKE 'cache.%'")
        try:
            conn.execute("DELETE FROM files_fts")
        except sqlite3.OperationalError:
            pass


def upsert_entries(entries: Iterable[dict[str, Any]]) -> int:
    rows = list(entries)
    if not rows:
        return 0
    with tx() as conn:
        for row in rows:
            # 同一路径可能先被补成占位目录，随后又拿到真实 fs_id。
            stale = conn.execute(
                "SELECT fs_id FROM files WHERE path=? AND fs_id!=?",
                (row["path"], row["fs_id"]),
            ).fetchall()
            for old in stale:
                try:
                    conn.execute("DELETE FROM files_fts WHERE rowid=?", (old["fs_id"],))
                except sqlite3.OperationalError:
                    pass
            conn.execute(
                "DELETE FROM files WHERE path=? AND fs_id!=?",
                (row["path"], row["fs_id"]),
            )
            conn.execute(
                """
                INSERT INTO files(fs_id, path, name, parent, isdir, size, category, md5, ext, ctime, mtime)
                VALUES(:fs_id, :path, :name, :parent, :isdir, :size, :category, :md5, :ext, :ctime, :mtime)
                ON CONFLICT(fs_id) DO UPDATE SET
                  path=excluded.path,
                  name=excluded.name,
                  parent=excluded.parent,
                  isdir=excluded.isdir,
                  size=excluded.size,
                  category=excluded.category,
                  md5=excluded.md5,
                  ext=excluded.ext,
                  ctime=excluded.ctime,
                  mtime=excluded.mtime
                """,
                row,
            )
            _fts_replace(conn, int(row["fs_id"]), row["name"], row["path"])
    return len(rows)


def insert_missing_dirs(entries: Iterable[dict[str, Any]]) -> int:
    rows = list(entries)
    inserted = 0
    if not rows:
        return 0
    with tx() as conn:
        for row in rows:
            exists = conn.execute("SELECT 1 FROM files WHERE path=?", (row["path"],)).fetchone()
            if exists:
                continue
            conn.execute(
                """
                INSERT OR IGNORE INTO files(fs_id, path, name, parent, isdir, size, category, md5, ext, ctime, mtime)
                VALUES(:fs_id, :path, :name, :parent, :isdir, :size, :category, :md5, :ext, :ctime, :mtime)
                """,
                row,
            )
            _fts_replace(conn, int(row["fs_id"]), row["name"], row["path"])
            inserted += 1
    return inserted


def parent_of(path: str) -> str:
    if path in ("", "/"):
        return ""
    trimmed = path.rstrip("/")
    idx = trimmed.rfind("/")
    if idx <= 0:
        return "/"
    return trimmed[:idx]


def name_of(path: str) -> str:
    if path in ("", "/"):
        return "/"
    return path.rstrip("/").rsplit("/", 1)[-1]


def ext_of(name: str, isdir: bool) -> str:
    if isdir or "." not in name or name.startswith("."):
        if name.startswith(".") and name.count(".") == 1:
            return ""
        if isdir:
            return ""
    if "." not in name:
        return ""
    ext = name.rsplit(".", 1)[-1].lower()
    if len(ext) > 12 or "/" in ext:
        return ""
    return ext


def rebuild_dir_stats() -> None:
    conn = connect()
    stats: dict[str, dict[str, Any]] = {
        "/": {
            "path": "/",
            "name": "/",
            "parent": "",
            "size": 0,
            "file_count": 0,
            "dir_count": 0,
            "mtime": 0,
        }
    }

    def ensure(path: str) -> dict[str, Any]:
        if path not in stats:
            stats[path] = {
                "path": path,
                "name": name_of(path),
                "parent": parent_of(path),
                "size": 0,
                "file_count": 0,
                "dir_count": 0,
                "mtime": 0,
            }
            parent = parent_of(path)
            if parent:
                ensure(parent)
        return stats[path]

    for row in conn.execute("SELECT path, parent, isdir, size, mtime FROM files"):
        path = row["path"]
        mtime = row["mtime"] or 0
        if row["isdir"]:
            node = ensure(path)
            node["mtime"] = max(node["mtime"], mtime)
            parent = parent_of(path)
            if parent:
                ensure(parent)["dir_count"] += 1
            continue
        parent = row["parent"] or "/"
        ensure(parent)
        size = int(row["size"] or 0)
        current = parent
        while current:
            node = ensure(current)
            node["size"] += size
            node["file_count"] += 1
            node["mtime"] = max(node["mtime"], mtime)
            if current == "/":
                break
            current = parent_of(current)

    with tx() as c:
        c.execute("DELETE FROM dir_stats")
        c.executemany(
            """
            INSERT INTO dir_stats(path, name, parent, size, file_count, dir_count, mtime)
            VALUES(:path, :name, :parent, :size, :file_count, :dir_count, :mtime)
            """,
            list(stats.values()),
        )
    gc.collect()


def delete_paths(paths: list[str], rebuild: bool = True) -> int:
    if not paths:
        return 0
    conn = connect()
    removed = 0
    with tx() as c:
        for path in paths:
            like = path.rstrip("/") + "/%"
            stale = c.execute("SELECT fs_id FROM files WHERE path=? OR path LIKE ?", (path, like)).fetchall()
            for old in stale:
                try:
                    c.execute("DELETE FROM files_fts WHERE rowid=?", (old["fs_id"],))
                except sqlite3.OperationalError:
                    pass
            cur = c.execute("DELETE FROM files WHERE path=? OR path LIKE ?", (path, like))
            removed += cur.rowcount
            c.execute("DELETE FROM dir_stats WHERE path=? OR path LIKE ?", (path, like))
    if rebuild:
        rebuild_dir_stats()
        invalidate_analysis_cache()
    return removed


def invalidate_analysis_cache() -> None:
    with tx() as conn:
        conn.execute("DELETE FROM kv WHERE k LIKE 'cache.%'")


def rewrite_path(old: str, new: str) -> int:
    if not old or not new or old == new:
        return 0
    like = old.rstrip("/") + "/%"
    rows = connect().execute(
        "SELECT fs_id, path FROM files WHERE path=? OR path LIKE ?",
        (old, like),
    ).fetchall()
    changed = 0
    with tx() as c:
        for row in rows:
            path = row["path"]
            updated = new + path[len(old):]
            c.execute(
                "UPDATE files SET path=?, name=?, parent=? WHERE fs_id=?",
                (updated, name_of(updated), parent_of(updated), row["fs_id"]),
            )
            _fts_replace(c, int(row["fs_id"]), name_of(updated), updated)
            changed += 1
        c.execute("UPDATE favorites SET path=?, name=? WHERE path=?", (new, name_of(new), old))
        c.execute("UPDATE recents SET path=?, name=? WHERE path=?", (new, name_of(new), old))
    rebuild_dir_stats()
    invalidate_analysis_cache()
    return changed

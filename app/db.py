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

CREATE TABLE IF NOT EXISTS dir_sync_state (
  path TEXT PRIMARY KEY,
  fs_id INTEGER NOT NULL DEFAULT 0,
  remote_mtime INTEGER NOT NULL DEFAULT 0,
  dir_empty INTEGER NOT NULL DEFAULT 0,
  last_synced_at INTEGER NOT NULL DEFAULT 0,
  dirty INTEGER NOT NULL DEFAULT 0,
  priority INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_dir_sync_dirty ON dir_sync_state(dirty DESC, priority DESC, last_synced_at ASC);
CREATE INDEX IF NOT EXISTS idx_dir_sync_last ON dir_sync_state(last_synced_at ASC);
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
        conn.execute("DELETE FROM dir_sync_state")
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


def normalize_dir_path(path: str) -> str:
    text = (path or "/").strip()
    if not text or text == "/":
        return "/"
    return "/" + text.strip("/")


def delete_paths(paths: list[str], rebuild: bool = True) -> int:
    if not paths:
        return 0
    removed = 0
    with tx() as c:
        for raw_path in paths:
            path = normalize_dir_path(raw_path)
            if path == "/":
                continue
            like = path + "/%"
            stale = c.execute("SELECT fs_id FROM files WHERE path=? OR path LIKE ?", (path, like)).fetchall()
            for old in stale:
                try:
                    c.execute("DELETE FROM files_fts WHERE rowid=?", (old["fs_id"],))
                except sqlite3.OperationalError:
                    pass
            cur = c.execute("DELETE FROM files WHERE path=? OR path LIKE ?", (path, like))
            removed += cur.rowcount
            c.execute("DELETE FROM dir_stats WHERE path=? OR path LIKE ?", (path, like))
            c.execute("DELETE FROM dir_sync_state WHERE path=? OR path LIKE ?", (path, like))
    if rebuild:
        rebuild_dir_stats()
        invalidate_analysis_cache()
    return removed


def invalidate_analysis_cache() -> None:
    with tx() as conn:
        conn.execute("DELETE FROM kv WHERE k LIKE 'cache.%'")


def rewrite_path(old: str, new: str, rebuild: bool = True) -> int:
    old = normalize_dir_path(old)
    new = normalize_dir_path(new)
    if not old or not new or old == new or old == "/" or new == "/":
        return 0
    if new.startswith(old + "/"):
        return 0
    old_like = old + "/%"
    new_like = new + "/%"
    changed = 0
    with tx() as c:
        rows = c.execute(
            "SELECT fs_id, path FROM files WHERE path=? OR path LIKE ?",
            (old, old_like),
        ).fetchall()
        moving_ids = {int(r["fs_id"]) for r in rows}
        conflicts = c.execute(
            "SELECT fs_id FROM files WHERE path=? OR path LIKE ?",
            (new, new_like),
        ).fetchall()
        for conflict in conflicts:
            cid = int(conflict["fs_id"])
            if cid in moving_ids:
                continue
            try:
                c.execute("DELETE FROM files_fts WHERE rowid=?", (cid,))
            except sqlite3.OperationalError:
                pass
            c.execute("DELETE FROM files WHERE fs_id=?", (cid,))

        for row in rows:
            path = row["path"]
            updated = new + path[len(old):]
            uname = name_of(updated)
            uparent = parent_of(updated)
            c.execute(
                "UPDATE files SET path=?, name=?, parent=? WHERE fs_id=?",
                (updated, uname, uparent, row["fs_id"]),
            )
            _fts_replace(c, int(row["fs_id"]), uname, updated)
            changed += 1

        # 同步迁移 dir_stats 子树（保留已统计的大小/文件数）
        old_stats = c.execute(
            "SELECT path, size, file_count, dir_count, mtime FROM dir_stats WHERE path=? OR path LIKE ?",
            (old, old_like),
        ).fetchall()
        c.execute("DELETE FROM dir_stats WHERE path=? OR path LIKE ?", (new, new_like))
        c.execute("DELETE FROM dir_stats WHERE path=? OR path LIKE ?", (old, old_like))
        for st in old_stats:
            updated = new + st["path"][len(old):]
            c.execute(
                """
                INSERT OR REPLACE INTO dir_stats(path, name, parent, size, file_count, dir_count, mtime)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                """,
                (updated, name_of(updated), parent_of(updated), st["size"], st["file_count"], st["dir_count"], st["mtime"]),
            )

        # 同步迁移 dir_sync_state 子树
        old_sync = c.execute(
            """
            SELECT path, fs_id, remote_mtime, dir_empty, last_synced_at, dirty, priority
            FROM dir_sync_state WHERE path=? OR path LIKE ?
            """,
            (old, old_like),
        ).fetchall()
        c.execute("DELETE FROM dir_sync_state WHERE path=? OR path LIKE ?", (new, new_like))
        c.execute("DELETE FROM dir_sync_state WHERE path=? OR path LIKE ?", (old, old_like))
        for ds in old_sync:
            updated = new + ds["path"][len(old):]
            c.execute(
                """
                INSERT OR REPLACE INTO dir_sync_state(path, fs_id, remote_mtime, dir_empty, last_synced_at, dirty, priority)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    updated,
                    ds["fs_id"],
                    ds["remote_mtime"],
                    ds["dir_empty"],
                    ds["last_synced_at"],
                    ds["dirty"],
                    ds["priority"],
                ),
            )

        # 同步迁移收藏夹和最近访问（含子路径）
        for table, ts_col in (("favorites", "added_at"), ("recents", "visited_at")):
            matched = c.execute(
                f"SELECT path, isdir, {ts_col} FROM {table} WHERE path=? OR path LIKE ?",
                (old, old_like),
            ).fetchall()
            if matched:
                c.execute(f"DELETE FROM {table} WHERE path=? OR path LIKE ?", (old, old_like))
                for m in matched:
                    updated = new + m["path"][len(old):]
                    c.execute(
                        f"INSERT OR REPLACE INTO {table}(path, name, isdir, {ts_col}) VALUES(?, ?, ?, ?)",
                        (updated, name_of(updated), m["isdir"], m[ts_col]),
                    )
    if rebuild:
        rebuild_dir_stats()
        invalidate_analysis_cache()
    return changed


def ensure_dir_stats_rows(entries: Iterable[dict[str, Any]]) -> None:
    rows = [e for e in entries if int(e.get("isdir") or 0) == 1 and e.get("path")]
    if not rows:
        return
    with tx() as c:
        for row in rows:
            path = normalize_dir_path(row["path"])
            c.execute(
                """
                INSERT OR IGNORE INTO dir_stats(path, name, parent, size, file_count, dir_count, mtime)
                VALUES(?, ?, ?, 0, 0, 0, ?)
                """,
                (path, name_of(path), parent_of(path), int(row.get("mtime") or 0)),
            )


def refresh_dir_stats_ancestors(paths: Iterable[str]) -> None:
    """增量刷新指定目录及其所有祖先目录到根目录的 dir_stats，避免全表扫描。"""
    targets: set[str] = set()
    for raw in paths:
        cur = normalize_dir_path(raw)
        while cur:
            targets.add(cur)
            if cur == "/":
                break
            cur = parent_of(cur)
    if not targets:
        return
    ordered = sorted(targets, key=lambda p: (0 if p == "/" else p.count("/"), p), reverse=True)
    with tx() as c:
        for cur in ordered:
            file_row = c.execute(
                "SELECT mtime FROM files WHERE path=? AND isdir=1",
                (cur,),
            ).fetchone()
            df = c.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(size),0) AS s, COALESCE(MAX(mtime),0) AS m FROM files WHERE parent=? AND isdir=0",
                (cur,),
            ).fetchone()
            dd = c.execute(
                "SELECT COUNT(*) AS dc, COALESCE(SUM(file_count),0) AS fc, COALESCE(SUM(size),0) AS s, COALESCE(MAX(mtime),0) AS m FROM dir_stats WHERE parent=?",
                (cur,),
            ).fetchone()
            f_cnt = int(df["n"] or 0)
            d_cnt = int(dd["dc"] or 0)
            if cur != "/" and file_row is None and f_cnt == 0 and d_cnt == 0:
                c.execute("DELETE FROM dir_stats WHERE path=?", (cur,))
                continue
            own_mtime = int(file_row["mtime"] or 0) if file_row else 0
            total_size = int(df["s"] or 0) + int(dd["s"] or 0)
            total_files = f_cnt + int(dd["fc"] or 0)
            max_mtime = max(own_mtime, int(df["m"] or 0), int(dd["m"] or 0))
            c.execute(
                """
                INSERT INTO dir_stats(path, name, parent, size, file_count, dir_count, mtime)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                  name=excluded.name,
                  parent=excluded.parent,
                  size=excluded.size,
                  file_count=excluded.file_count,
                  dir_count=excluded.dir_count,
                  mtime=excluded.mtime
                """,
                (cur, name_of(cur), parent_of(cur), total_size, total_files, d_cnt, max_mtime),
            )


def mark_dir_dirty(path: str, priority: int = 10) -> None:
    norm = normalize_dir_path(path)
    with tx() as c:
        c.execute(
            """
            INSERT INTO dir_sync_state(path, dirty, priority)
            VALUES(?, 1, ?)
            ON CONFLICT(path) DO UPDATE SET
              dirty=1,
              priority=MAX(dir_sync_state.priority, excluded.priority)
            """,
            (norm, int(priority)),
        )


def mark_dirs_dirty(paths: Iterable[str], priority: int = 10) -> None:
    unique = {normalize_dir_path(p) for p in paths if p}
    if not unique:
        return
    with tx() as c:
        c.executemany(
            """
            INSERT INTO dir_sync_state(path, dirty, priority)
            VALUES(?, 1, ?)
            ON CONFLICT(path) DO UPDATE SET
              dirty=1,
              priority=MAX(dir_sync_state.priority, excluded.priority)
            """,
            [(p, int(priority)) for p in unique],
        )


def touch_dir_sync(
    path: str,
    *,
    synced_at: int,
    fs_id: int | None = None,
    remote_mtime: int | None = None,
    dir_empty: int | None = None,
    clear_dirty: bool = True,
) -> None:
    norm = normalize_dir_path(path)
    with tx() as c:
        existing = c.execute(
            "SELECT fs_id, remote_mtime, dir_empty, dirty, priority FROM dir_sync_state WHERE path=?",
            (norm,),
        ).fetchone()
        new_fs_id = int(fs_id) if fs_id is not None else (int(existing["fs_id"]) if existing else 0)
        new_mtime = int(remote_mtime) if remote_mtime is not None else (int(existing["remote_mtime"]) if existing else 0)
        new_empty = int(dir_empty) if dir_empty is not None else (int(existing["dir_empty"]) if existing else 0)
        new_dirty = 0 if clear_dirty else (int(existing["dirty"]) if existing else 0)
        new_prio = 0 if clear_dirty else (int(existing["priority"]) if existing else 0)
        c.execute(
            """
            INSERT INTO dir_sync_state(path, fs_id, remote_mtime, dir_empty, last_synced_at, dirty, priority)
            VALUES(?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(path) DO UPDATE SET
              fs_id=excluded.fs_id,
              remote_mtime=excluded.remote_mtime,
              dir_empty=excluded.dir_empty,
              last_synced_at=excluded.last_synced_at,
              dirty=excluded.dirty,
              priority=excluded.priority
            """,
            (norm, new_fs_id, new_mtime, new_empty, int(synced_at), new_dirty, new_prio),
        )


def update_child_dir_sync_meta(rows: Iterable[dict[str, Any]], now: int) -> dict[str, int]:
    """父目录对账时更新直接子目录的远端元数据；若远端 mtime 推进或变为非空/空状态变化，自动标脏。"""
    summary = {"pruned_empty": 0, "marked_dirty_empty": 0, "marked_dirty_mtime": 0}
    items = list(rows)
    if not items:
        return summary
    with tx() as c:
        for item in items:
            path = normalize_dir_path(item["path"])
            fs_id = int(item.get("fs_id") or 0)
            remote_mtime = int(item.get("remote_mtime") or 0)
            dir_empty = int(item.get("dir_empty") or 0)
            has_local_children = bool(item.get("has_local_children"))
            existing = c.execute(
                "SELECT fs_id, remote_mtime, dir_empty, last_synced_at, dirty, priority FROM dir_sync_state WHERE path=?",
                (path,),
            ).fetchone()
            last_synced = int(existing["last_synced_at"]) if existing else 0
            dirty = int(existing["dirty"]) if existing else 0
            priority = int(existing["priority"]) if existing else 0
            prev_mtime = int(existing["remote_mtime"]) if existing else 0
            if dir_empty == 1 and not has_local_children:
                # 远端和本地都确认是空目录，直接剪枝免一次 list_dir
                last_synced = max(last_synced, int(now))
                dirty = 0
                priority = 0
                summary["pruned_empty"] += 1
            elif dir_empty == 1 and has_local_children:
                # 远端已变空但本地仍有残留子项，高优标脏清理
                dirty = 1
                priority = max(priority, 35)
                summary["marked_dirty_empty"] += 1
            elif prev_mtime > 0 and remote_mtime > prev_mtime:
                # 远端目录修改时间推进，高优标脏对账
                dirty = 1
                priority = max(priority, 35)
                summary["marked_dirty_mtime"] += 1
            c.execute(
                """
                INSERT INTO dir_sync_state(path, fs_id, remote_mtime, dir_empty, last_synced_at, dirty, priority)
                VALUES(?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                  fs_id=excluded.fs_id,
                  remote_mtime=excluded.remote_mtime,
                  dir_empty=excluded.dir_empty,
                  last_synced_at=excluded.last_synced_at,
                  dirty=excluded.dirty,
                  priority=excluded.priority
                """,
                (path, fs_id, remote_mtime, dir_empty, last_synced, dirty, priority),
            )
    return summary


def count_dirty_dirs() -> int:
    row = connect().execute("SELECT COUNT(*) AS n FROM dir_sync_state WHERE dirty = 1").fetchone()
    return int(row["n"] or 0)


def get_dir_sync_state(path: str) -> dict[str, Any] | None:
    norm = normalize_dir_path(path)
    row = connect().execute("SELECT * FROM dir_sync_state WHERE path=?", (norm,)).fetchone()
    return dict(row) if row else None


def seed_dir_sync_state() -> None:
    with tx() as c:
        c.execute("INSERT OR IGNORE INTO dir_sync_state(path) VALUES('/')")
        c.execute("INSERT OR IGNORE INTO dir_sync_state(path) SELECT path FROM dir_stats")
        c.execute(
            """
            DELETE FROM dir_sync_state
            WHERE path != '/'
              AND dirty = 0
              AND path NOT IN (SELECT path FROM dir_stats)
            """
        )


def pick_dirty_dirs(limit: int) -> list[str]:
    if limit <= 0:
        return []
    rows = connect().execute(
        """
        SELECT path FROM dir_sync_state
        WHERE dirty = 1
        ORDER BY priority DESC, last_synced_at ASC, path ASC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return [r["path"] for r in rows]


def pick_shallow_stale_dirs(stale_before: int, limit: int) -> list[str]:
    if limit <= 0:
        return []
    rows = connect().execute(
        """
        SELECT d.path
        FROM dir_stats d
        LEFT JOIN dir_sync_state s ON s.path = d.path
        WHERE d.parent = '/'
          AND COALESCE(s.last_synced_at, 0) < ?
        ORDER BY COALESCE(s.last_synced_at, 0) ASC, d.path ASC
        LIMIT ?
        """,
        (int(stale_before), int(limit)),
    ).fetchall()
    return [r["path"] for r in rows]


def pick_stale_dirs(limit: int) -> list[str]:
    if limit <= 0:
        return []
    rows = connect().execute(
        """
        SELECT path FROM dir_sync_state
        WHERE dirty = 0
        ORDER BY last_synced_at ASC, path ASC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    return [r["path"] for r in rows]

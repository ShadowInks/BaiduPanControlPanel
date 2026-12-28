from __future__ import annotations

import time
from typing import Any

from . import applog, db
from .browse import official_url
from .normalize import CATEGORY_NAMES

RECENT_LIMIT = 50


def log_op(
    kind: str,
    action: str,
    path: str = "",
    detail: str = "",
    duration_ms: int | None = None,
) -> None:
    ip = applog.client_ip()
    request_id = applog.request_id()
    with db.tx() as conn:
        conn.execute(
            """
            INSERT INTO oplog(ts, kind, action, path, detail, ip, request_id, duration_ms)
            VALUES(?,?,?,?,?,?,?,?)
            """,
            (int(time.time()), kind, action, path, detail, ip, request_id, duration_ms),
        )
    applog.op(kind, action, path=path, detail=detail, duration_ms=duration_ms)


def list_logs(limit: int = 200, kind: str = "") -> list[dict[str, Any]]:
    if kind == "sync":
        rows = db.connect().execute(
            "SELECT * FROM oplog WHERE kind=? AND action=? ORDER BY id DESC LIMIT ?",
            (kind, "manual", limit),
        ).fetchall()
    elif kind:
        rows = db.connect().execute(
            "SELECT * FROM oplog WHERE kind=? ORDER BY id DESC LIMIT ?",
            (kind, limit),
        ).fetchall()
    else:
        rows = db.connect().execute(
            """
            SELECT * FROM oplog
            WHERE NOT (kind='sync' AND action!='manual')
            ORDER BY id DESC LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def log_sys(
    kind: str,
    action: str,
    path: str = "",
    detail: str = "",
    duration_ms: int | None = None,
) -> None:
    with db.tx() as conn:
        conn.execute(
            """
            INSERT INTO syslog(ts, kind, action, path, detail, duration_ms)
            VALUES(?,?,?,?,?,?)
            """,
            (int(time.time()), kind, action, path, detail, duration_ms),
        )
    applog.sys(kind, action, path=path, detail=detail, duration_ms=duration_ms)


def list_sys_logs(limit: int = 200, action: str = "") -> list[dict[str, Any]]:
    clauses_new = []
    clauses_old = ["kind='sync'", "action!='manual'"]
    params_new: list[Any] = []
    params_old: list[Any] = []
    if action:
        clauses_new.append("action=?")
        params_new.append(action)
        clauses_old.append("action=?")
        params_old.append(action)
    where_new = f"WHERE {' AND '.join(clauses_new)}" if clauses_new else ""
    rows = db.connect().execute(
        f"""
        SELECT ts, kind, action, path, detail, duration_ms FROM syslog
        {where_new}
        UNION ALL
        SELECT ts, kind, action, path, detail, duration_ms FROM oplog
        WHERE {' AND '.join(clauses_old)}
        ORDER BY ts DESC
        LIMIT ?
        """,
        [*params_new, *params_old, limit],
    ).fetchall()
    return [dict(r) for r in rows]


def _prune_recents(conn) -> None:
    conn.execute(
        """
        DELETE FROM recents WHERE path NOT IN (
            SELECT path FROM recents ORDER BY visited_at DESC, rowid DESC LIMIT ?
        )
        """,
        (RECENT_LIMIT,),
    )


def touch_recent(path: str, name: str, isdir: bool) -> None:
    with db.tx() as conn:
        conn.execute(
            """
            INSERT INTO recents(path, name, isdir, visited_at) VALUES(?,?,?,?)
            ON CONFLICT(path) DO UPDATE SET name=excluded.name, isdir=excluded.isdir, visited_at=excluded.visited_at
            """,
            (path, name, 1 if isdir else 0, int(time.time() * 1000)),
        )
        _prune_recents(conn)


def list_recents() -> list[dict[str, Any]]:
    with db.tx() as conn:
        _prune_recents(conn)
        rows = conn.execute(
            "SELECT * FROM recents ORDER BY visited_at DESC, rowid DESC LIMIT ?",
            (RECENT_LIMIT,),
        ).fetchall()
    return [_decorate(dict(r)) for r in rows]


def delete_recent(path: str) -> None:
    with db.tx() as conn:
        conn.execute("DELETE FROM recents WHERE path=?", (path,))
    log_op("recent", "delete", path)


def clear_recents() -> int:
    with db.tx() as conn:
        count = int(conn.execute("SELECT COUNT(*) FROM recents").fetchone()[0])
        conn.execute("DELETE FROM recents")
    log_op("recent", "clear", "", f"count={count}")
    return count


def toggle_favorite(path: str, name: str, isdir: bool) -> dict[str, Any]:
    conn = db.connect()
    exists = conn.execute("SELECT 1 FROM favorites WHERE path=?", (path,)).fetchone()
    with db.tx() as c:
        if exists:
            c.execute("DELETE FROM favorites WHERE path=?", (path,))
            starred = False
        else:
            c.execute(
                "INSERT INTO favorites(path, name, isdir, added_at) VALUES(?,?,?,?)",
                (path, name, 1 if isdir else 0, int(time.time())),
            )
            starred = True
    log_op("favorite", "add" if starred else "remove", path)
    return {"path": path, "starred": starred}


def list_favorites() -> list[dict[str, Any]]:
    rows = db.connect().execute("SELECT * FROM favorites ORDER BY added_at DESC").fetchall()
    return [_decorate(dict(r)) for r in rows]


def favorite_set() -> set[str]:
    return {r["path"] for r in db.connect().execute("SELECT path FROM favorites").fetchall()}


def _decorate(item: dict[str, Any]) -> dict[str, Any]:
    item["isdir"] = int(item.get("isdir") or 0)
    item["official_url"] = official_url(item["path"], bool(item["isdir"]))
    return item


def list_photos(
    group: str = "date",
    offset: int = 0,
    limit: int = 100,
    path: str = "/",
) -> dict[str, Any]:
    clauses = ["isdir=0", "category=3"]
    params: list[Any] = []
    if path and path != "/":
        clauses.append("(path = ? OR path LIKE ?)")
        params.extend([path, path.rstrip("/") + "/%"])
    where = " AND ".join(clauses)
    conn = db.connect()
    total = conn.execute(f"SELECT COUNT(*) AS n FROM files WHERE {where}", params).fetchone()["n"]
    has_taken = conn.execute("SELECT 1 FROM photo_meta WHERE date_taken>0 LIMIT 1").fetchone()
    if has_taken:
        rows = conn.execute(
            f"""
            SELECT f.fs_id, f.path, f.name, f.parent, f.size, f.mtime, f.ctime, f.ext,
                   COALESCE(p.date_taken, 0) AS date_taken
            FROM files f
            LEFT JOIN photo_meta p ON p.fs_id = f.fs_id
            WHERE {where}
            ORDER BY COALESCE(NULLIF(p.date_taken, 0), f.mtime) DESC, f.path ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()
    else:
        rows = conn.execute(
            f"""
            SELECT fs_id, path, name, parent, size, mtime, ctime, ext, 0 AS date_taken
            FROM files
            WHERE {where}
            ORDER BY mtime DESC, path ASC
            LIMIT ? OFFSET ?
            """,
            [*params, limit, offset],
        ).fetchall()
    items = []
    for row in rows:
        item = dict(row)
        ts = int(item.get("date_taken") or item.get("mtime") or 0)
        item["group_key"] = item["parent"] if group == "dir" else time.strftime("%Y-%m-%d", time.localtime(ts or 0))
        item["official_url"] = official_url(item["path"], False)
        item["category_name"] = CATEGORY_NAMES.get(3, "图片")
        item["isdir"] = 0
        item["category"] = 3
        items.append(item)
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        groups.setdefault(item["group_key"], []).append(item)
    return {
        "total": int(total or 0),
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(items) < int(total or 0),
        "groups": [{"key": k, "items": v} for k, v in groups.items()],
        "items": items,
    }


def save_photo_dates(pairs: list[tuple[int, int]]) -> None:
    if not pairs:
        return
    with db.tx() as conn:
        conn.executemany(
            "INSERT INTO photo_meta(fs_id, date_taken) VALUES(?,?) ON CONFLICT(fs_id) DO UPDATE SET date_taken=excluded.date_taken",
            pairs,
        )

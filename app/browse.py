from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote

from . import db
from .normalize import CATEGORY_NAMES

SORT_FIELDS = {
    "name": "name",
    "size": "size",
    "mtime": "mtime",
    "ctime": "ctime",
    "category": "category",
}
VIDEO_EXTS = {
    "mp4", "mkv", "mov", "avi", "wmv", "flv", "f4v", "webm", "ts", "mts", "m2ts", "m4v", "3gp", "insv", "lrv",
}
IMAGE_EXTS = {
    "jpg", "jpeg", "png", "gif", "webp", "bmp", "jfif", "ico",
    "heic", "heif", "hif", "livp", "avif", "tif", "tiff", "svg",
    "arw", "nef", "cr2", "cr3", "dng", "raf", "orf", "rw2", "raw",
}
AUDIO_EXTS = {"mp3", "flac", "wav", "aac", "m4a", "ogg", "wma"}


def effective_category(ext: str, category: int) -> int:
    low = (ext or "").lower()
    if low in VIDEO_EXTS:
        return 1
    if low in AUDIO_EXTS:
        return 2
    if low in IMAGE_EXTS:
        return 3
    return int(category or 6)


def _effective_category_sql(prefix: str = "") -> str:
    ext_col = f"{prefix}ext"
    cat_col = f"{prefix}category"
    videos = ",".join(f"'{ext}'" for ext in sorted(VIDEO_EXTS))
    audios = ",".join(f"'{ext}'" for ext in sorted(AUDIO_EXTS))
    images = ",".join(f"'{ext}'" for ext in sorted(IMAGE_EXTS))
    return (
        f"CASE WHEN lower({ext_col}) IN ({videos}) THEN 1 "
        f"WHEN lower({ext_col}) IN ({audios}) THEN 2 "
        f"WHEN lower({ext_col}) IN ({images}) THEN 3 "
        f"ELSE {cat_col} END"
    )


def official_url(path: str, isdir: bool = True) -> str:
    target = path or "/"
    if not isdir:
        target = db.parent_of(target) or "/"
    return "https://pan.baidu.com/disk/main#/index?category=all&path=" + quote(target)


def _row_item(row: Any, isdir: int | None = None) -> dict[str, Any]:
    item = dict(row)
    flag = int(item.get("isdir") if isdir is None else isdir)
    item["isdir"] = flag
    if not flag:
        item["category"] = effective_category(str(item.get("ext") or ""), int(item.get("category") or 6))
    item["category_name"] = "文件夹" if flag else CATEGORY_NAMES.get(int(item.get("category") or 6), "其他")
    item["official_url"] = official_url(item["path"], bool(flag))
    if flag:
        if "file_count" in item and "dir_count" in item:
            item["size"] = int(item.get("size") or 0)
            item["file_count"] = int(item.get("file_count") or 0)
            item["dir_count"] = int(item.get("dir_count") or 0)
            item["mtime"] = int(item.get("mtime") or 0)
        else:
            stats = db.connect().execute(
                "SELECT size, file_count, dir_count, mtime FROM dir_stats WHERE path=?",
                (item["path"],),
            ).fetchone()
            if stats:
                item["size"] = int(stats["size"] or 0)
                item["file_count"] = int(stats["file_count"] or 0)
                item["dir_count"] = int(stats["dir_count"] or 0)
                item["mtime"] = int(item.get("mtime") or stats["mtime"] or 0)
            else:
                item.setdefault("file_count", 0)
                item.setdefault("dir_count", 0)
    return item


def get_item(path: str) -> dict[str, Any] | None:
    path = path or "/"
    conn = db.connect()
    row = conn.execute(
        """
        SELECT fs_id, path, name, parent, isdir, size, category, ext, ctime, mtime, md5
        FROM files WHERE path=?
        """,
        (path,),
    ).fetchone()
    if row:
        return _row_item(row)
    stats = conn.execute(
        "SELECT path, name, parent, size, file_count, dir_count, mtime FROM dir_stats WHERE path=?",
        (path,),
    ).fetchone()
    if not stats:
        return None
    return _row_item(
        {
            "fs_id": 0,
            "path": stats["path"],
            "name": stats["name"],
            "parent": stats["parent"],
            "isdir": 1,
            "size": stats["size"],
            "category": 6,
            "ext": "",
            "ctime": 0,
            "mtime": stats["mtime"],
            "md5": "",
        },
        1,
    )


def _order_sql(sort_col: str, direction: str) -> str:
    if sort_col == "name":
        return f"name COLLATE NOCASE {direction}, name ASC"
    if sort_col == "category":
        return f"{_effective_category_sql()} {direction}, lower(ext) ASC, name COLLATE NOCASE ASC"
    return f"{sort_col} {direction}, name COLLATE NOCASE ASC"


def _focus_offset(conn: Any, path: str, focus: str, page_size: int, dir_sort: str, file_sort: str, direction: str, dir_total: int) -> int | None:
    row = conn.execute(
        "SELECT path, name, parent, isdir, size, category, ext, ctime, mtime FROM files WHERE path=?",
        (focus,),
    ).fetchone()
    if not row or row["parent"] != path:
        stats = conn.execute("SELECT path, name, parent, size, mtime FROM dir_stats WHERE path=?", (focus,)).fetchone()
        if not stats or stats["parent"] != path:
            return None
        row = {"isdir": 1, "name": stats["name"], "size": stats["size"], "mtime": stats["mtime"], "category": 6, "ctime": 0}
    isdir = int(row["isdir"] or 0)
    sort_col = dir_sort if isdir else file_sort
    if sort_col == "name":
        value = row["name"] or ""
    elif sort_col == "category" and not isdir:
        value = effective_category(str(row["ext"] or ""), int(row["category"] or 6))
    else:
        value = int(row[sort_col] or 0)
    cmp = ">" if direction == "DESC" else "<"
    if isdir:
        if sort_col == "name":
            before = conn.execute(
                f"SELECT COUNT(*) AS n FROM dir_stats WHERE parent=? AND name COLLATE NOCASE {cmp} ? COLLATE NOCASE",
                (path, value),
            ).fetchone()["n"]
        else:
            before = conn.execute(
                f"SELECT COUNT(*) AS n FROM dir_stats WHERE parent=? AND {sort_col} {cmp} ?",
                (path, value),
            ).fetchone()["n"]
        index = int(before or 0)
    else:
        if sort_col == "name":
            before = conn.execute(
                f"SELECT COUNT(*) AS n FROM files WHERE parent=? AND isdir=0 AND name COLLATE NOCASE {cmp} ? COLLATE NOCASE",
                (path, value),
            ).fetchone()["n"]
        else:
            sort_expr = _effective_category_sql() if sort_col == "category" else sort_col
            before = conn.execute(
                f"SELECT COUNT(*) AS n FROM files WHERE parent=? AND isdir=0 AND {sort_expr} {cmp} ?",
                (path, value),
            ).fetchone()["n"]
        index = dir_total + int(before or 0)
    return (index // page_size) * page_size


def list_dir(
    path: str = "/",
    offset: int = 0,
    limit: int = 100,
    sort: str = "name",
    order: str = "asc",
    dirs_only: bool = False,
    focus: str = "",
) -> dict[str, Any]:
    path = path or "/"
    sort_col = SORT_FIELDS.get(sort, "name")
    direction = "DESC" if str(order).lower() == "desc" else "ASC"
    dir_sort = sort_col if sort_col in {"name", "size", "mtime"} else "name"
    conn = db.connect()
    dir_total = conn.execute("SELECT COUNT(*) AS n FROM dir_stats WHERE parent=?", (path,)).fetchone()["n"]
    file_total = 0 if dirs_only else conn.execute(
        "SELECT COUNT(*) AS n FROM files WHERE parent=? AND isdir=0",
        (path,),
    ).fetchone()["n"]
    total = int(dir_total or 0) + int(file_total or 0)
    page_size = max(1, limit)
    if focus:
        focused = _focus_offset(conn, path, focus, page_size, dir_sort, sort_col, direction, int(dir_total or 0))
        if focused is not None:
            offset = focused
    offset = max(0, int(offset or 0))
    page: list[dict[str, Any]] = []
    if offset < dir_total:
        dir_limit = min(page_size, int(dir_total) - offset)
        dirs = conn.execute(
            f"""
            SELECT path, name, parent, 1 AS isdir, size, 6 AS category, '' AS ext,
                   0 AS ctime, mtime, 0 AS fs_id, file_count, dir_count
            FROM dir_stats WHERE parent=?
            ORDER BY {_order_sql(dir_sort, direction)}
            LIMIT ? OFFSET ?
            """,
            (path, dir_limit, offset),
        ).fetchall()
        page.extend(_row_item(r, 1) for r in dirs)
    remain = page_size - len(page)
    if remain > 0 and not dirs_only:
        file_offset = max(0, offset - int(dir_total or 0))
        files = conn.execute(
            f"""
            SELECT fs_id, path, name, parent, isdir, size, category, ext, ctime, mtime, md5
            FROM files WHERE parent=? AND isdir=0
            ORDER BY {_order_sql(sort_col, direction)}
            LIMIT ? OFFSET ?
            """,
            (path, remain, file_offset),
        ).fetchall()
        page.extend(_row_item(r, 0) for r in files)
    current = conn.execute("SELECT * FROM dir_stats WHERE path=?", (path,)).fetchone()
    return {
        "path": path,
        "offset": offset,
        "limit": page_size,
        "total": total,
        "focus": focus or "",
        "dir_total": int(dir_total or 0),
        "file_total": int(file_total or 0),
        "has_more": offset + len(page) < total,
        "official_url": official_url(path, True),
        "dir": dict(current) if current else {"path": path, "name": db.name_of(path), "size": 0},
        "items": page,
    }


def child_dirs(path: str = "/") -> list[dict[str, Any]]:
    rows = db.connect().execute(
        """
        SELECT path, name, parent, size, file_count, dir_count, mtime
        FROM dir_stats WHERE parent=?
        ORDER BY name ASC
        """,
        (path or "/",),
    ).fetchall()
    return [
        {
            **dict(r),
            "isdir": 1,
            "official_url": official_url(r["path"], True),
        }
        for r in rows
    ]


def search_local(
    q: str = "",
    mode: str = "fuzzy",
    path: str = "/",
    category: int | None = None,
    ext: str = "",
    min_size: int | None = None,
    max_size: int | None = None,
    mtime_from: int | None = None,
    mtime_to: int | None = None,
    isdir: int | None = None,
    sort: str = "mtime",
    order: str = "desc",
    offset: int = 0,
    limit: int = 100,
) -> dict[str, Any]:
    clauses = ["1=1"]
    params: list[Any] = []
    q = (q or "").strip()
    path = path or "/"
    if path != "/":
        clauses.append("(path = ? OR path LIKE ?)")
        params.extend([path, path.rstrip("/") + "/%"])
    if q:
        if mode == "exact":
            clauses.append("name = ?")
            params.append(q)
        elif mode == "prefix":
            clauses.append("name LIKE ?")
            params.append(q + "%")
        elif mode == "regex":
            try:
                re.compile(q)
            except re.error as exc:
                raise ValueError(f"正则无效: {exc}") from exc
            clauses.append("name REGEXP ?")
            params.append(q)
        elif mode == "ext":
            clauses.append("ext = ?")
            params.append(q.lower().lstrip("."))
        elif mode == "path":
            clauses.append("path LIKE ?")
            params.append("%" + q + "%")
        else:
            clauses.append("(name LIKE ? OR path LIKE ?)")
            params.extend(["%" + q + "%", "%" + q + "%"])
    if category:
        clauses.append("category = ?")
        params.append(int(category))
        clauses.append("isdir = 0")
    if ext:
        clauses.append("ext = ?")
        params.append(ext.lower().lstrip("."))
    if min_size is not None:
        clauses.append("size >= ?")
        params.append(int(min_size))
    if max_size is not None:
        clauses.append("size <= ?")
        params.append(int(max_size))
    if mtime_from:
        clauses.append("mtime >= ?")
        params.append(int(mtime_from))
    if mtime_to:
        clauses.append("mtime <= ?")
        params.append(int(mtime_to))
    if isdir is not None:
        clauses.append("isdir = ?")
        params.append(int(isdir))
    sort_col = SORT_FIELDS.get(sort, "mtime")
    direction = "ASC" if str(order).lower() == "asc" else "DESC"
    use_fts = bool(q) and mode in {"fuzzy", "path"} and len(q) >= 3 and db.search_index_ready()
    table = "files"
    if use_fts:
        phrase = '"' + q.replace('"', '""') + '"'
        match = f"path : {phrase}" if mode == "path" else phrase
        clauses = ["files_fts MATCH ?"]
        params = [match]
        if path != "/":
            clauses.append("(files.path = ? OR files.path LIKE ?)")
            params.extend([path, path.rstrip("/") + "/%"])
        if category:
            clauses.append("files.category = ?")
            params.append(int(category))
            clauses.append("files.isdir = 0")
        if ext:
            clauses.append("files.ext = ?")
            params.append(ext.lower().lstrip("."))
        if min_size is not None:
            clauses.append("files.size >= ?")
            params.append(int(min_size))
        if max_size is not None:
            clauses.append("files.size <= ?")
            params.append(int(max_size))
        if mtime_from:
            clauses.append("files.mtime >= ?")
            params.append(int(mtime_from))
        if mtime_to:
            clauses.append("files.mtime <= ?")
            params.append(int(mtime_to))
        if isdir is not None:
            clauses.append("files.isdir = ?")
            params.append(int(isdir))
        table = "files_fts JOIN files ON files.fs_id = files_fts.rowid"
        sort_col = f"files.{sort_col}"
        name_col = "files.name"
        select_cols = "files.fs_id, files.path, files.name, files.parent, files.isdir, files.size, files.category, files.ext, files.ctime, files.mtime, files.md5"
    else:
        name_col = "name"
        select_cols = "fs_id, path, name, parent, isdir, size, category, ext, ctime, mtime, md5"
    where = " AND ".join(clauses)
    conn = db.connect()
    if mode == "regex":
        conn.create_function("regexp", 2, lambda pattern, value: 1 if value and re.search(pattern, value) else 0)
        where = where.replace("name REGEXP ?", "regexp(?, name)")
    total = conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE {where}", params).fetchone()["n"]
    rows = conn.execute(
        f"""
        SELECT {select_cols}
        FROM {table} WHERE {where}
        ORDER BY {(_effective_category_sql("files.") if sort == "category" and use_fts else (_effective_category_sql() if sort == "category" else sort_col))} {direction}, {("lower(files.ext)" if sort == "category" and use_fts else ("lower(ext)" if sort == "category" else name_col))} ASC, {name_col} ASC
        LIMIT ? OFFSET ?
        """,
        [*params, max(1, limit), max(0, offset)],
    ).fetchall()
    items = [_row_item(r) for r in rows]
    return {
        "total": int(total or 0),
        "offset": offset,
        "limit": limit,
        "has_more": offset + len(items) < int(total or 0),
        "items": items,
    }

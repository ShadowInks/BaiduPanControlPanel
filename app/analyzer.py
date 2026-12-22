from __future__ import annotations

import csv
import gc
import io
import re
import time
from typing import Any

from . import db
from .normalize import CATEGORY_NAMES

HEX_MD5 = re.compile(r"^[0-9a-fA-F]{32}$")
INSTALLER_EXT = {"iso", "img", "exe", "msi", "dmg", "apk", "ipa", "pkg"}
ARCHIVE_EXT = {"zip", "rar", "7z", "tar", "gz", "tgz", "bz2", "xz"}
TEMP_EXT = {"tmp", "temp", "bak", "crdownload", "part", "download"}
VIDEO_EXT = {"mp4", "mkv", "avi", "mov", "ts", "wmv", "flv", "m4v"}


def _conn():
    return db.connect()


def overview() -> dict[str, Any]:
    conn = _conn()
    quota = db.kv_get("quota", {}) or {}
    files = conn.execute(
        "SELECT COUNT(*) AS n FROM files WHERE isdir=0"
    ).fetchone()["n"]
    dirs = conn.execute(
        "SELECT COUNT(*) AS n FROM files WHERE isdir=1"
    ).fetchone()["n"]
    indexed = conn.execute(
        "SELECT COALESCE(SUM(size),0) AS s FROM files WHERE isdir=0"
    ).fetchone()["s"]
    root = conn.execute("SELECT * FROM dir_stats WHERE path='/'").fetchone()
    scan = db.kv_get("scan.status", {}) or {}
    used = int(quota.get("used") or 0)
    return {
        "quota": quota,
        "file_count": int(files or 0),
        "dir_count": int(dirs or 0),
        "indexed_bytes": int(indexed or 0),
        "root_bytes": int(root["size"]) if root else int(indexed or 0),
        "gap_bytes": max(0, used - int(indexed or 0)) if used else 0,
        "scan": scan,
        "top_dirs": children("/")["items"],
    }


def children(path: str, file_limit: int | None = None) -> dict[str, Any]:
    path = path or "/"
    conn = _conn()
    rows = conn.execute(
        """
        SELECT path, name, size, file_count, dir_count, mtime
        FROM dir_stats WHERE parent=?
        ORDER BY size DESC
        """,
        (path,),
    ).fetchall()
    result = [dict(r) | {"isdir": 1} for r in rows]
    file_total = conn.execute(
        "SELECT COUNT(*) AS n FROM files WHERE parent=? AND isdir=0",
        (path,),
    ).fetchone()["n"]
    sql = """
        SELECT path, name, size, category, ext, mtime, md5
        FROM files WHERE parent=? AND isdir=0
        ORDER BY size DESC
    """
    params: tuple[Any, ...] = (path,)
    if file_limit is not None:
        sql += " LIMIT ?"
        params = (path, int(file_limit))
    files = conn.execute(sql, params).fetchall()
    result.extend(dict(r) | {"isdir": 0, "file_count": 1, "dir_count": 0} for r in files)
    result.sort(key=lambda x: int(x.get("size") or 0), reverse=True)
    return {
        "items": result,
        "file_total": int(file_total or 0),
        "file_shown": len(files),
        "truncated": bool(file_limit is not None and file_total > file_limit),
    }


def treemap(path: str = "/", depth: int = 2, limit: int = 40) -> dict[str, Any]:
    path = path or "/"
    node = _conn().execute("SELECT * FROM dir_stats WHERE path=?", (path,)).fetchone()
    if not node:
        return {"path": path, "name": db.name_of(path), "size": 0, "children": []}

    def build(current: str, remain: int) -> dict[str, Any]:
        row = _conn().execute("SELECT * FROM dir_stats WHERE path=?", (current,)).fetchone()
        item = {
            "path": current,
            "name": db.name_of(current),
            "size": int(row["size"]) if row else 0,
            "file_count": int(row["file_count"]) if row else 0,
            "children": [],
        }
        if remain <= 0:
            return item
        kids = children(current, file_limit=limit)["items"][:limit]
        for kid in kids:
            if kid["isdir"] and remain > 1:
                item["children"].append(build(kid["path"], remain - 1))
            else:
                item["children"].append(
                    {
                        "path": kid["path"],
                        "name": kid["name"],
                        "size": int(kid["size"] or 0),
                        "isdir": kid["isdir"],
                        "children": [],
                    }
                )
        return item

    return build(path, depth)


def _cache_get(key: str) -> Any:
    return db.kv_get(key)


def _cache_set(key: str, value: Any) -> Any:
    db.kv_set(key, value)
    return value


def types_payload() -> dict[str, Any]:
    cached = _cache_get("cache.types")
    if cached:
        return cached
    return _cache_set(
        "cache.types",
        {
            "categories": categories(),
            "extensions": extensions(),
            "sizes": size_buckets(),
            "ages": age_buckets(),
        },
    )


def rebuild_analysis_cache() -> None:
    db.invalidate_analysis_cache()
    types_payload()
    duplicates()
    gc.collect()


def categories() -> list[dict[str, Any]]:
    rows = _conn().execute(
        """
        SELECT category, COUNT(*) AS n, COALESCE(SUM(size),0) AS size
        FROM files WHERE isdir=0
        GROUP BY category ORDER BY size DESC
        """
    ).fetchall()
    return [
        {
            "category": int(r["category"]),
            "name": CATEGORY_NAMES.get(int(r["category"]), "其他"),
            "count": int(r["n"]),
            "size": int(r["size"]),
        }
        for r in rows
    ]


def extensions(limit: int = 30) -> list[dict[str, Any]]:
    rows = _conn().execute(
        """
        SELECT CASE WHEN ext='' OR ext IS NULL THEN '(无扩展名)' ELSE ext END AS ext,
               COUNT(*) AS n, COALESCE(SUM(size),0) AS size
        FROM files WHERE isdir=0
        GROUP BY 1 ORDER BY size DESC LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [{"ext": r["ext"], "count": int(r["n"]), "size": int(r["size"])} for r in rows]


def size_buckets() -> list[dict[str, Any]]:
    buckets = [
        ("< 10MB", 0, 10 * 1024**2),
        ("10-100MB", 10 * 1024**2, 100 * 1024**2),
        ("100MB-1GB", 100 * 1024**2, 1024**3),
        ("1-5GB", 1024**3, 5 * 1024**3),
        ("5-20GB", 5 * 1024**3, 20 * 1024**3),
        (">= 20GB", 20 * 1024**3, 10**18),
    ]
    result = []
    conn = _conn()
    for name, lo, hi in buckets:
        row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(size),0) AS size FROM files WHERE isdir=0 AND size>=? AND size<?",
            (lo, hi),
        ).fetchone()
        result.append({"name": name, "count": int(row["n"]), "size": int(row["size"])})
    return result


def age_buckets() -> list[dict[str, Any]]:
    now = int(time.time())
    d30 = now - 30 * 86400
    d180 = now - 180 * 86400
    d365 = now - 365 * 86400
    d730 = now - 730 * 86400
    row = _conn().execute(
        """
        SELECT
          SUM(CASE WHEN mtime >= ? THEN 1 ELSE 0 END) AS n30,
          SUM(CASE WHEN mtime >= ? THEN size ELSE 0 END) AS s30,
          SUM(CASE WHEN mtime >= ? AND mtime < ? THEN 1 ELSE 0 END) AS n180,
          SUM(CASE WHEN mtime >= ? AND mtime < ? THEN size ELSE 0 END) AS s180,
          SUM(CASE WHEN mtime >= ? AND mtime < ? THEN 1 ELSE 0 END) AS n365,
          SUM(CASE WHEN mtime >= ? AND mtime < ? THEN size ELSE 0 END) AS s365,
          SUM(CASE WHEN mtime >= ? AND mtime < ? THEN 1 ELSE 0 END) AS n730,
          SUM(CASE WHEN mtime >= ? AND mtime < ? THEN size ELSE 0 END) AS s730,
          SUM(CASE WHEN mtime > 0 AND mtime < ? THEN 1 ELSE 0 END) AS nold,
          SUM(CASE WHEN mtime > 0 AND mtime < ? THEN size ELSE 0 END) AS sold,
          SUM(CASE WHEN mtime IS NULL OR mtime = 0 THEN 1 ELSE 0 END) AS nunk,
          SUM(CASE WHEN mtime IS NULL OR mtime = 0 THEN size ELSE 0 END) AS sunk
        FROM files WHERE isdir=0
        """,
        (d30, d30, d180, d30, d180, d30, d365, d180, d365, d180, d730, d365, d730, d365, d730, d730),
    ).fetchone()
    result = [
        {"name": "30天内", "count": int(row["n30"] or 0), "size": int(row["s30"] or 0)},
        {"name": "30-180天", "count": int(row["n180"] or 0), "size": int(row["s180"] or 0)},
        {"name": "半年-1年", "count": int(row["n365"] or 0), "size": int(row["s365"] or 0)},
        {"name": "1-2年", "count": int(row["n730"] or 0), "size": int(row["s730"] or 0)},
        {"name": "2年以上", "count": int(row["nold"] or 0), "size": int(row["sold"] or 0)},
    ]
    if row["nunk"]:
        result.append({"name": "未知时间", "count": int(row["nunk"] or 0), "size": int(row["sunk"] or 0)})
    return result


def large_files(min_size: int = 1024**3, limit: int = 200, offset: int = 0) -> dict[str, Any]:
    conn = _conn()
    total = conn.execute(
        "SELECT COUNT(*) AS n, COALESCE(SUM(size),0) AS size FROM files WHERE isdir=0 AND size>=?",
        (min_size,),
    ).fetchone()
    rows = conn.execute(
        """
        SELECT path, name, size, category, ext, mtime, md5
        FROM files WHERE isdir=0 AND size>=?
        ORDER BY size DESC LIMIT ? OFFSET ?
        """,
        (min_size, limit, offset),
    ).fetchall()
    return {
        "total": int(total["n"]),
        "bytes": int(total["size"]),
        "items": [dict(r) for r in rows],
    }


def duplicates() -> dict[str, Any]:
    cached = _cache_get("cache.duplicates")
    if cached:
        return cached
    rows = _conn().execute(
        """
        SELECT md5, size, COUNT(*) AS n
        FROM files
        WHERE isdir=0 AND md5 IS NOT NULL AND md5 != ''
        GROUP BY md5, size
        HAVING n > 1
        ORDER BY size * (n-1) DESC
        """
    ).fetchall()
    groups = []
    confirmed_waste = 0
    suspected_waste = 0
    conn = _conn()
    for idx, row in enumerate(rows):
        confirmed = bool(HEX_MD5.match(row["md5"] or ""))
        waste = int(row["size"]) * (int(row["n"]) - 1)
        if confirmed:
            confirmed_waste += waste
        else:
            suspected_waste += waste
        if idx >= 200:
            continue
        files = conn.execute(
            "SELECT path, name, size, mtime, md5 FROM files WHERE md5=? AND size=?",
            (row["md5"], row["size"]),
        ).fetchall()
        files = sorted(files, key=lambda f: int(f["mtime"] or 0), reverse=True)
        groups.append(
            {
                "md5": row["md5"],
                "size": int(row["size"]),
                "count": int(row["n"]),
                "waste": waste,
                "confirmed": confirmed,
                "files": [dict(f) for f in files],
            }
        )
    # name+size suspected extras not already grouped
    name_rows = conn.execute(
        """
        SELECT name, size, COUNT(*) AS n
        FROM files WHERE isdir=0
        GROUP BY name, size HAVING n>1
        ORDER BY size*(n-1) DESC LIMIT 100
        """
    ).fetchall()
    suspected_name = []
    for row in name_rows:
        files = conn.execute(
            "SELECT path, name, size, mtime, md5 FROM files WHERE name=? AND size=?",
            (row["name"], row["size"]),
        ).fetchall()
        files = sorted(files, key=lambda f: int(f["mtime"] or 0), reverse=True)
        md5s = {f["md5"] for f in files}
        if len(md5s) == 1 and HEX_MD5.match(next(iter(md5s)) or ""):
            continue
        suspected_name.append(
            {
                "name": row["name"],
                "size": int(row["size"]),
                "count": int(row["n"]),
                "waste": int(row["size"]) * (int(row["n"]) - 1),
                "files": [dict(f) for f in files],
            }
        )
    return _cache_set(
        "cache.duplicates",
        {
            "groups": groups,
            "confirmed_waste": confirmed_waste,
            "suspected_waste": suspected_waste,
            "name_size_suspects": suspected_name,
        },
    )


def search(q: str, limit: int = 100) -> list[dict[str, Any]]:
    q = (q or "").strip()
    if not q:
        return []
    rows = _conn().execute(
        """
        SELECT path, name, isdir, size, category, ext, mtime
        FROM files WHERE name LIKE ? OR path LIKE ?
        ORDER BY size DESC LIMIT ?
        """,
        (f"%{q}%", f"%{q}%", limit),
    ).fetchall()
    return [dict(r) for r in rows]


def suggestions() -> dict[str, Any]:
    conn = _conn()
    dups = duplicates()
    large = large_files(2 * 1024**3, limit=50)
    installers = conn.execute(
        f"""
        SELECT path, name, size, ext, mtime FROM files
        WHERE isdir=0 AND ext IN ({",".join("?" * len(INSTALLER_EXT))})
        ORDER BY size DESC LIMIT 80
        """,
        tuple(INSTALLER_EXT),
    ).fetchall()
    archives = conn.execute(
        f"""
        SELECT path, name, size, ext, mtime FROM files
        WHERE isdir=0 AND ext IN ({",".join("?" * len(ARCHIVE_EXT))})
        ORDER BY size DESC LIMIT 80
        """,
        tuple(ARCHIVE_EXT),
    ).fetchall()
    temps = conn.execute(
        f"""
        SELECT path, name, size, ext, mtime FROM files
        WHERE isdir=0 AND ext IN ({",".join("?" * len(TEMP_EXT))})
        ORDER BY size DESC LIMIT 80
        """,
        tuple(TEMP_EXT),
    ).fetchall()
    old_videos = conn.execute(
        f"""
        SELECT path, name, size, ext, mtime FROM files
        WHERE isdir=0 AND ext IN ({",".join("?" * len(VIDEO_EXT))})
          AND mtime > 0 AND mtime < ?
        ORDER BY size DESC LIMIT 80
        """,
        tuple(VIDEO_EXT) + (int(time.time()) - 730 * 86400,),
    ).fetchall()
    empty_dirs = conn.execute(
        """
        SELECT d.path, d.name, d.size, d.file_count, d.dir_count
        FROM dir_stats d
        WHERE d.path != '/' AND d.file_count=0
        ORDER BY d.path LIMIT 100
        """
    ).fetchall()

    def pack(rows):
        items = [dict(r) for r in rows]
        return {"count": len(items), "bytes": sum(int(i.get("size") or 0) for i in items), "items": items}

    installer_pack = pack(installers)
    archive_pack = pack(archives)
    temp_pack = pack(temps)
    old_pack = pack(old_videos)
    empty_pack = {"count": len(empty_dirs), "bytes": 0, "items": [dict(r) for r in empty_dirs]}
    reclaim = dups["confirmed_waste"] + temp_pack["bytes"]
    return {
        "reclaim_estimate": reclaim,
        "duplicates": {
            "confirmed_waste": dups["confirmed_waste"],
            "suspected_waste": dups["suspected_waste"],
            "groups": dups["groups"][:20],
        },
        "large_files": large,
        "installers": installer_pack,
        "archives": archive_pack,
        "temps": temp_pack,
        "old_videos": old_pack,
        "empty_dirs": empty_pack,
        "notes": [
            "删除后文件通常进入回收站，需清空回收站才会真正释放容量。",
            "重复文件仅在云端哈希为 32 位十六进制时视为确证重复；其余请人工核对。",
            "安装包、压缩包、旧视频只是清理候选，删除前请确认本地或其他位置仍有备份。",
        ],
    }


def export_csv_rows(kind: str):
    buf = io.StringIO()
    writer = csv.writer(buf)

    def flush() -> str:
        text = buf.getvalue()
        buf.seek(0)
        buf.truncate(0)
        return text

    if kind == "duplicates":
        writer.writerow(["group_md5", "confirmed", "path", "size", "mtime"])
        yield flush()
        for group in duplicates()["groups"]:
            for f in group["files"]:
                writer.writerow([group["md5"], int(group["confirmed"]), f["path"], f["size"], f["mtime"]])
                yield flush()
    elif kind == "large":
        writer.writerow(["path", "size", "ext", "mtime"])
        yield flush()
        for item in large_files(100 * 1024**2, limit=5000)["items"]:
            writer.writerow([item["path"], item["size"], item["ext"], item["mtime"]])
            yield flush()
    else:
        writer.writerow(["path", "isdir", "size", "category", "ext", "mtime", "md5"])
        yield flush()
        rows = _conn().execute(
            "SELECT path, isdir, size, category, ext, mtime, md5 FROM files ORDER BY path"
        )
        pending = 0
        for r in rows:
            writer.writerow([r["path"], r["isdir"], r["size"], r["category"], r["ext"], r["mtime"], r["md5"]])
            pending += 1
            if pending >= 500:
                yield flush()
                pending = 0
        if pending:
            yield flush()


def export_csv(kind: str) -> str:
    return "".join(export_csv_rows(kind))

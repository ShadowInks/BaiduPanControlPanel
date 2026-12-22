from __future__ import annotations

import hashlib
from typing import Any

from . import db

CATEGORY_NAMES = {
    1: "视频",
    2: "音频",
    3: "图片",
    4: "文档",
    5: "应用",
    6: "其他",
    7: "种子",
}


def normalize_item(item: dict[str, Any]) -> dict[str, Any] | None:
    path = item.get("path") or ""
    if not path:
        return None
    if not path.startswith("/"):
        path = "/" + path
    isdir = 1 if int(item.get("isdir") or 0) else 0
    name = item.get("server_filename") or db.name_of(path)
    fs_id = item.get("fs_id")
    if fs_id is None:
        fs_id = synthetic_fs_id(path)
    category = int(item.get("category") or (6 if not isdir else 6))
    size = 0 if isdir else int(item.get("size") or 0)
    return {
        "fs_id": int(fs_id),
        "path": path,
        "name": name,
        "parent": db.parent_of(path),
        "isdir": isdir,
        "size": size,
        "category": category,
        "md5": item.get("md5") or "",
        "ext": db.ext_of(name, bool(isdir)),
        "ctime": int(item.get("server_ctime") or item.get("local_ctime") or 0),
        "mtime": int(item.get("server_mtime") or item.get("local_mtime") or 0),
    }


def synthetic_fs_id(path: str) -> int:
    digest = hashlib.sha1(f"dir:{path}".encode("utf-8")).hexdigest()
    return int(digest[:15], 16)


def ensure_dir(path: str) -> dict[str, Any]:
    return {
        "fs_id": synthetic_fs_id(path),
        "path": path,
        "name": db.name_of(path),
        "parent": db.parent_of(path),
        "isdir": 1,
        "size": 0,
        "category": 6,
        "md5": "",
        "ext": "",
        "ctime": 0,
        "mtime": 0,
    }


def ancestors(path: str) -> list[str]:
    result = []
    current = db.parent_of(path)
    while current:
        result.append(current)
        if current == "/":
            break
        current = db.parent_of(current)
    return result

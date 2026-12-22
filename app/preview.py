from __future__ import annotations

import io
import re
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Iterator

from . import applog, baidu, config, db

NATIVE_IMAGE_EXTS = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "jfif", "ico"}
STILL_IMAGE_EXTS = {
    "heic", "heif", "hif", "livp", "avif", "tif", "tiff", "svg",
    "arw", "nef", "cr2", "cr3", "dng", "raf", "orf", "rw2", "raw",
}
IMAGE_EXTS = NATIVE_IMAGE_EXTS | STILL_IMAGE_EXTS
_THUMB_SIZE_RE = re.compile(r"size=c\d+_u\d+")
_THUMB_QUALITY_RE = re.compile(r"quality=\d+")
_LIVP_LIMIT = 80 * 1024 * 1024
_livp_lock = threading.Lock()
_livp_cache: dict[int, tuple[float, bytes]] = {}

_lock = threading.Lock()
_meta_cache: dict[int, tuple[float, dict[str, Any]]] = {}
_FS_LOCK_STRIPES = [threading.Lock() for _ in range(256)]
CACHE_TTL = 6 * 3600
CACHE_LIMIT = 2000


def _cached(fs_id: int) -> dict[str, Any] | None:
    with _lock:
        hit = _meta_cache.get(fs_id)
        if hit and time.time() - hit[0] < CACHE_TTL:
            return hit[1]
    return None


def _store(fs_id: int, meta: dict[str, Any]) -> None:
    with _lock:
        _meta_cache[fs_id] = (time.time(), meta)
        if len(_meta_cache) <= CACHE_LIMIT:
            return
        overflow = len(_meta_cache) - CACHE_LIMIT
        for old_id, _ in sorted(_meta_cache.items(), key=lambda item: item[1][0])[:overflow]:
            _meta_cache.pop(old_id, None)


def _fs_lock(fs_id: int) -> threading.Lock:
    return _FS_LOCK_STRIPES[int(fs_id) & 255]


def get_meta(fs_id: int, dlink: bool = False, thumb: bool = True) -> dict[str, Any]:
    cached = _cached(fs_id)
    if cached and (not dlink or cached.get("dlink")) and (not thumb or cached.get("thumbs") is not None):
        return cached
    with _fs_lock(fs_id):
        cached = _cached(fs_id)
        if cached and (not dlink or cached.get("dlink")) and (not thumb or cached.get("thumbs") is not None):
            return cached
        if config.load().get("demo"):
            row = db.connect().execute("SELECT * FROM files WHERE fs_id=?", (fs_id,)).fetchone()
            if not row:
                raise baidu.BaiduError("演示数据没有可预览的真实文件")
            meta = dict(row)
            meta["thumbs"] = {}
            return meta
        # 预览会同时要缩略图和原图，一次把两类地址都取回来，避免连打两次 filemetas。
        timer = applog.Timer()
        items = baidu.filemetas([fs_id], dlink=1, thumb=1)
        if not items:
            applog.app("preview.meta_miss", fs_id=fs_id, duration_ms=timer.ms(), level="warning")
            raise baidu.BaiduError("未找到文件信息")
        meta = items[0]
        _store(fs_id, meta)
        applog.app(
            "preview.meta",
            fs_id=fs_id,
            path=meta.get("path") or meta.get("filename") or "",
            dlink=bool(dlink),
            thumb=bool(thumb),
            duration_ms=timer.ms(),
        )
        return meta


def thumbs_for(fs_ids: list[int]) -> dict[str, Any]:
    result = {}
    missing = []
    for fs_id in fs_ids:
        cached = _cached(fs_id)
        if cached and cached.get("thumbs") is not None:
            result[str(fs_id)] = _thumb_urls(fs_id, cached)
        else:
            missing.append(fs_id)
    chunks = [missing[i : i + 100] for i in range(0, len(missing), 100)]
    if config.load().get("demo"):
        for chunk in chunks:
            for fs_id in chunk:
                result[str(fs_id)] = {}
        return result

    def fetch_chunk(chunk: list[int]) -> list[dict[str, Any]]:
        return baidu.filemetas(chunk, dlink=0, thumb=1)

    workers = min(12, len(chunks)) or 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for items in pool.map(fetch_chunk, chunks):
            for item in items:
                fs_id = int(item.get("fs_id") or 0)
                _store(fs_id, item)
                result[str(fs_id)] = _thumb_urls(fs_id, item)
    return result


def _thumb_urls(fs_id: int, meta: dict[str, Any]) -> dict[str, str]:
    thumbs = meta.get("thumbs") or {}
    if not isinstance(thumbs, dict) or not thumbs:
        return {}
    return {
        "icon": f"/api/preview/thumb?fs_id={fs_id}&size=icon",
        "small": f"/api/preview/thumb?fs_id={fs_id}&size=url1",
        "medium": f"/api/preview/thumb?fs_id={fs_id}&size=url2",
        "large": f"/api/preview/thumb?fs_id={fs_id}&size=url3",
    }


def _fetch_thumb_bytes(fs_id: int, size: str) -> tuple[int, str, bytes]:
    try:
        meta = get_meta(fs_id, dlink=False, thumb=True)
        url = pick_thumb(meta, size)
        if not url:
            return fs_id, "", b""
        remote = baidu.fetch_url(url, priority=False)
        try:
            data = remote.content or b""
            content_type = remote.headers.get("Content-Type") or "image/jpeg"
            if remote.status_code >= 400 or not data:
                return fs_id, "", b""
            return fs_id, content_type, data
        finally:
            baidu.release_response(remote)
    except Exception as exc:
        applog.app("preview.thumb_fail", fs_id=fs_id, size=size, error=str(exc), level="warning")
        return fs_id, "", b""


def stream_thumbs(fs_ids: list[int], size: str = "url1") -> Iterator[bytes]:
    ids = [int(fs_id) for fs_id in fs_ids if fs_id]
    if not ids:
        return
    thumbs_for(ids)
    workers = min(100, len(ids))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_fetch_thumb_bytes, fs_id, size) for fs_id in ids]
        for fut in as_completed(futures):
            fs_id, content_type, data = fut.result()
            type_bytes = content_type.encode("utf-8")
            status = 0 if data else 1
            yield (
                int(fs_id).to_bytes(8, "little")
                + int(status).to_bytes(4, "little")
                + len(type_bytes).to_bytes(4, "little")
                + type_bytes
                + len(data).to_bytes(4, "little")
                + data
            )


def pick_thumb(meta: dict[str, Any], size: str) -> str:
    thumbs = meta.get("thumbs") or {}
    if not isinstance(thumbs, dict):
        return ""
    wanted = "url3" if size == "preview" else size
    return (
        thumbs.get(wanted)
        or thumbs.get("url3")
        or thumbs.get("url4")
        or thumbs.get("url2")
        or thumbs.get("url1")
        or thumbs.get("icon")
        or ""
    )


def enlarge_thumb_url(url: str, size: str = "c1600_u1600") -> str:
    if not url:
        return ""
    rewritten = _THUMB_SIZE_RE.sub(f"size={size}", url)
    if "size=" not in rewritten:
        rewritten += ("&" if "?" in rewritten else "?") + f"size={size}"
    if "quality=" in rewritten:
        rewritten = _THUMB_QUALITY_RE.sub("quality=100", rewritten)
    else:
        rewritten += "&quality=100"
    return rewritten


def file_ext(fs_id: int, meta: dict[str, Any] | None = None) -> str:
    name = ""
    if meta:
        name = str(meta.get("filename") or meta.get("server_filename") or meta.get("path") or "")
    if not name:
        row = db.connect().execute("SELECT name, ext FROM files WHERE fs_id=?", (fs_id,)).fetchone()
        if row:
            if row["ext"]:
                return str(row["ext"]).lower()
            name = row["name"] or ""
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[-1].lower()


def livp_motion(fs_id: int) -> bytes:
    with _livp_lock:
        hit = _livp_cache.get(fs_id)
        if hit and time.time() - hit[0] < 600:
            return hit[1]
    meta = get_meta(fs_id, dlink=True, thumb=False)
    ext = file_ext(fs_id, meta)
    if ext != "livp":
        raise baidu.BaiduError("该文件不是实况照片")
    dlink = meta.get("dlink")
    if not dlink:
        raise baidu.BaiduError("无法获取文件地址")
    timer = applog.Timer()
    remote = baidu.open_dlink(dlink)
    try:
        data = remote.content or b""
    finally:
        baidu.release_response(remote)
    if not data:
        raise baidu.BaiduError("实况照片内容为空")
    if len(data) > _LIVP_LIMIT:
        raise baidu.BaiduError("实况照片过大，暂不支持在线播放")
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise baidu.BaiduError("实况照片格式无法解析") from exc
    motion = b""
    for name in archive.namelist():
        low = name.lower()
        if low.endswith((".mov", ".mp4", ".m4v")):
            motion = archive.read(name)
            break
    if not motion:
        raise baidu.BaiduError("实况照片里没有可播放的视频")
    with _livp_lock:
        _livp_cache[fs_id] = (time.time(), motion)
        if len(_livp_cache) > 32:
            oldest = sorted(_livp_cache.items(), key=lambda item: item[1][0])[:8]
            for key, _ in oldest:
                _livp_cache.pop(key, None)
    applog.app("preview.livp_motion", fs_id=fs_id, bytes=len(motion), duration_ms=timer.ms())
    return motion

from __future__ import annotations

import json
import re
import threading
import time
from collections import defaultdict, deque
from typing import Any
from urllib.parse import urlencode

import requests

from . import applog, config

_SECRET_QUERY_RE = re.compile(
    r"([?&](?:access_token|client_secret|refresh_token|code)=)([^&\s'\"]+)",
    re.IGNORECASE,
)


def _redact(text: str) -> str:
    return applog.redact_text(_SECRET_QUERY_RE.sub(r"\1***", text))

UA = {"User-Agent": "pan.baidu.com"}
TIMEOUT = 40

AUTH_ERRNOS = {-6, 111, 31045, 20016, 20017, 20040}
RATE_ERRNOS = {31034, 20012, 9013}


class BaiduError(Exception):
    def __init__(self, message: str, errno: int | None = None, payload: Any = None):
        super().__init__(message)
        self.errno = errno
        self.payload = payload


# 官方公开口径：
# - 未审核应用：10 次/小时；已上线后按需分配，文档没有给出统一 QPS 上限
# - listall 建议不超过 8–10 次/分钟，limit 上限 10000，建议不超过 1000
# - categorylist limit 最大 1000；命中 31034 后约 1 分钟再试
# - list 建议 limit 不超过 1000；filemetas 一次最多 100 个 fsid
# - 上传 1 天不超过 10 万次；下载文档未公布并发上限
# 工具当前限速：list 每秒 12 次，filemetas 每秒 12 次，search 每秒 3 次。
# categorylist 串行约 1 次/秒，并发容易触发 31034。
# 缩略图按一次 100 路使用，原图下载单独限流。
RATE_RULES = {
    "list": {"max_calls": 12, "window": 1.0, "min_interval": 0.0},
    "categorylist": {"max_calls": 1, "window": 0.9, "min_interval": 0.9},
    "listall": {"max_calls": 8, "window": 60.0, "min_interval": 6.5},
    "search": {"max_calls": 3, "window": 1.0, "min_interval": 0.2},
    "filemetas": {"max_calls": 12, "window": 1.0, "min_interval": 0.02},
    "default": {"max_calls": 5, "window": 1.0, "min_interval": 0.1},
}

# 缩略图和原图下载走 CDN/dlink，不占用 filemetas 接口配额。
# 列表缩略图和点击预览分池，避免互相堵住。
_thumb_list_sem = threading.BoundedSemaphore(100)
_thumb_preview_sem = threading.BoundedSemaphore(4)
_dlink_sem = threading.BoundedSemaphore(5)
_STREAM_SEM_TIMEOUT = 20.0


def _acquire_stream_sem(sem: threading.BoundedSemaphore, message: str) -> None:
    if not sem.acquire(timeout=_STREAM_SEM_TIMEOUT):
        raise BaiduError(message)


class RateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._last: dict[str, float] = defaultdict(float)
        self.stats: dict[str, Any] = {
            "bucket": "",
            "waits": 0,
            "calls": 0,
            "rate_hits": 0,
            "last_qps": 0.0,
        }
        self._recent_calls: deque[float] = deque()

    def wait(self, bucket: str = "default") -> float:
        rule = RATE_RULES.get(bucket) or RATE_RULES["default"]
        started = time.perf_counter()
        while True:
            sleep_for = 0.0
            with self._lock:
                now = time.time()
                hits = self._hits[bucket]
                window = float(rule["window"])
                while hits and now - hits[0] >= window:
                    hits.popleft()
                min_interval = float(rule["min_interval"])
                gap = min_interval - (now - self._last[bucket])
                if gap > 0:
                    sleep_for = gap
                elif len(hits) >= int(rule["max_calls"]):
                    sleep_for = max(0.01, window - (now - hits[0]))
                else:
                    hits.append(now)
                    self._last[bucket] = now
                    self.stats["bucket"] = bucket
                    self.stats["calls"] += 1
                    self._recent_calls.append(now)
                    while self._recent_calls and now - self._recent_calls[0] > 5:
                        self._recent_calls.popleft()
                    self.stats["last_qps"] = len(self._recent_calls) / 5.0
                    waited_ms = round((time.perf_counter() - started) * 1000, 2)
                    if waited_ms >= 20:
                        applog.baidu("rate_wait", api=bucket, wait_ms=waited_ms, ok=True)
                    return waited_ms
                self.stats["waits"] += 1
            time.sleep(sleep_for)

    def mark_rate_hit(self) -> None:
        with self._lock:
            self.stats["rate_hits"] += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self.stats)


limiter = RateLimiter()
_tls = threading.local()


def _session() -> requests.Session:
    sess = getattr(_tls, "session", None)
    if sess is None:
        sess = requests.Session()
        sess.headers.update(UA)
        _tls.session = sess
    return sess


def _bucket_of(params: dict[str, Any] | None) -> str:
    method = str((params or {}).get("method") or "")
    if method in RATE_RULES:
        return method
    return "default"


def _api_name(url: str, params: dict[str, Any] | None = None, json_body: dict[str, Any] | None = None) -> str:
    method = str((params or {}).get("method") or (json_body or {}).get("method") or "")
    path = url.split("?", 1)[0]
    if method:
        return f"{path}#{method}"
    if "oauth" in path or "token" in path:
        return path
    return path


def _response_brief(data: dict[str, Any]) -> dict[str, Any]:
    brief: dict[str, Any] = {
        "errno": _errno(data) if isinstance(data, dict) else None,
        "keys": sorted(str(k) for k in data.keys())[:40] if isinstance(data, dict) else [],
    }
    if not isinstance(data, dict):
        brief["type"] = type(data).__name__
        return brief
    for key in ("errmsg", "show_msg", "error", "error_msg", "error_description", "error_code"):
        if data.get(key) not in (None, ""):
            brief[key] = data.get(key)
    items = data.get("list")
    if items is None and isinstance(data.get("data"), dict):
        items = data["data"].get("list")
    if isinstance(items, list):
        brief["list_count"] = len(items)
        brief["list_sample"] = [
            {
                "path": item.get("path"),
                "server_filename": item.get("server_filename") or item.get("filename"),
                "fs_id": item.get("fs_id"),
                "isdir": item.get("isdir"),
                "size": item.get("size"),
            }
            for item in items[:8]
            if isinstance(item, dict)
        ]
    for key in ("has_more", "cursor", "total", "used", "free", "expires_in", "baidu_name"):
        if key in data:
            brief[key] = data.get(key)
    return brief


def _request(method: str, url: str, bucket: str = "default", **kwargs: Any) -> dict[str, Any]:
    wait_ms = limiter.wait(bucket)
    params = kwargs.get("params") if isinstance(kwargs.get("params"), dict) else None
    json_body = kwargs.get("json") if isinstance(kwargs.get("json"), dict) else None
    form = kwargs.get("data") if isinstance(kwargs.get("data"), dict) else None
    api = _api_name(url, params, json_body)
    timer = applog.Timer()
    status = None
    try:
        resp = _session().request(method, url, timeout=TIMEOUT, **kwargs)
        status = resp.status_code
        resp.raise_for_status()
        data = resp.json()
    except requests.RequestException as exc:
        applog.baidu(
            "request",
            api=api,
            method=method,
            url=applog.safe_url(url, params),
            bucket=bucket,
            wait_ms=wait_ms,
            duration_ms=timer.ms(),
            http_status=status,
            params=params or {},
            json=json_body or {},
            form=form or {},
            ok=False,
            error=_redact(str(exc)),
        )
        raise BaiduError(f"网络请求失败: {_redact(str(exc))}") from exc
    except ValueError as exc:
        applog.baidu(
            "request",
            api=api,
            method=method,
            url=applog.safe_url(url, params),
            bucket=bucket,
            wait_ms=wait_ms,
            duration_ms=timer.ms(),
            http_status=status,
            ok=False,
            error="接口返回了无法解析的内容",
        )
        raise BaiduError("接口返回了无法解析的内容") from exc
    errno = _errno(data) if isinstance(data, dict) else -1
    applog.baidu(
        "request",
        api=api,
        method=method,
        url=applog.safe_url(url, params),
        bucket=bucket,
        wait_ms=wait_ms,
        duration_ms=timer.ms(),
        http_status=status,
        errno=errno,
        params=params or {},
        json=json_body or {},
        form=form or {},
        response=_response_brief(data if isinstance(data, dict) else {"_value": data}),
        payload=data if isinstance(data, dict) else {"_value": data},
        ok=errno == 0,
    )
    return data


def _errno(data: dict[str, Any]) -> int:
    if "errno" in data:
        try:
            return int(data["errno"])
        except (TypeError, ValueError):
            return -1
    if "error_code" in data:
        try:
            return int(data["error_code"])
        except (TypeError, ValueError):
            return -1
    return 0


def refresh_token_if_needed(force: bool = False) -> str:
    cfg = config.load()
    token = cfg.get("access_token") or ""
    if cfg.get("demo"):
        return "demo"
    if not token:
        raise BaiduError("尚未授权百度网盘")
    expires_at = int(cfg.get("expires_at") or 0)
    need = force or (expires_at and expires_at - time.time() < 3600)
    refresh = cfg.get("refresh_token") or ""
    if not need or not refresh:
        return token
    applog.baidu("token_refresh", force=force, expires_at=expires_at, ok=True)
    app_key = cfg.get("app_key") or ""
    app_secret = cfg.get("app_secret") or ""
    if not app_key or not app_secret:
        return token

    # 目录授权刷新
    data = _request(
        "POST",
        "https://pan.baidu.com/xpan/oauth/refreshtoken",
        bucket="default",
        json={
            "client_id": app_key,
            "client_secret": app_secret,
            "refresh_token": refresh,
        },
    )
    if _errno(data) != 0 or not data.get("access_token"):
        data = _request(
            "GET",
            "https://openapi.baidu.com/oauth/2.0/token",
            bucket="default",
            params={
                "grant_type": "refresh_token",
                "refresh_token": refresh,
                "client_id": app_key,
                "client_secret": app_secret,
            },
        )
    if not data.get("access_token"):
        raise BaiduError("刷新 Access Token 失败，请重新授权", payload=data)
    expires_in = int(data.get("expires_in") or 2592000)
    config.update(
        access_token=data["access_token"],
        refresh_token=data.get("refresh_token") or refresh,
        expires_at=int(time.time()) + expires_in,
        scope=data.get("scope") or cfg.get("scope") or "",
        authorized_paths=data.get("authorized_paths") or cfg.get("authorized_paths") or [],
    )
    return data["access_token"]


def api_get(url: str, params: dict[str, Any], retry: int = 5) -> dict[str, Any]:
    last_error: BaiduError | None = None
    for attempt in range(retry):
        token = refresh_token_if_needed()
        query = dict(params)
        query["access_token"] = token
        data = _request("GET", url, bucket=_bucket_of(params), params=query)
        errno = _errno(data)
        if errno == 0:
            return data
        if errno in AUTH_ERRNOS and attempt == 0:
            applog.baidu("auth_retry", api=_api_name(url, params), errno=errno, attempt=attempt, ok=False)
            refresh_token_if_needed(force=True)
            continue
        if errno in RATE_ERRNOS:
            limiter.mark_rate_hit()
            sleep_for = 60 if errno == 31034 else min(60, 8 * (attempt + 1))
            applog.baidu("rate_retry", api=_api_name(url, params), errno=errno, attempt=attempt, sleep_s=sleep_for, ok=False)
            time.sleep(sleep_for)
            last_error = BaiduError(f"接口频控 errno={errno}", errno=errno, payload=data)
            continue
        raise BaiduError(
            data.get("errmsg") or data.get("show_msg") or data.get("error_msg") or f"接口错误 errno={errno}",
            errno=errno,
            payload=data,
        )
    raise last_error or BaiduError("接口重试失败")


def api_post(url: str, params: dict[str, Any], data: dict[str, Any], retry: int = 4) -> dict[str, Any]:
    last_error: BaiduError | None = None
    for attempt in range(retry):
        token = refresh_token_if_needed()
        query = dict(params)
        query["access_token"] = token
        payload = api_post_raw(url, query, data)
        errno = _errno(payload)
        if errno == 0:
            return payload
        if errno in AUTH_ERRNOS and attempt == 0:
            applog.baidu("auth_retry", api=_api_name(url, params), errno=errno, attempt=attempt, ok=False)
            refresh_token_if_needed(force=True)
            continue
        if errno in RATE_ERRNOS:
            limiter.mark_rate_hit()
            sleep_for = 60 if errno == 31034 else min(60, 8 * (attempt + 1))
            applog.baidu("rate_retry", api=_api_name(url, params), errno=errno, attempt=attempt, sleep_s=sleep_for, ok=False)
            time.sleep(sleep_for)
            last_error = BaiduError(f"接口频控 errno={errno}", errno=errno, payload=payload)
            continue
        raise BaiduError(
            payload.get("errmsg") or payload.get("show_msg") or f"接口错误 errno={errno}",
            errno=errno,
            payload=payload,
        )
    raise last_error or BaiduError("接口重试失败")


def api_post_raw(url: str, params: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    return _request("POST", url, bucket=_bucket_of(params), params=params, data=data)


def quota() -> dict[str, Any]:
    data = api_get(
        "https://pan.baidu.com/api/quota",
        {"checkfree": 1, "checkexpire": 1},
    )
    return {
        "total": int(data.get("total") or 0),
        "used": int(data.get("used") or 0),
        "free": int(data.get("free") or 0),
        "expire": bool(data.get("expire")),
    }


def uinfo() -> dict[str, Any]:
    data = api_get(
        "https://pan.baidu.com/rest/2.0/xpan/nas",
        {"method": "uinfo", "vip_version": "v2"},
    )
    return {
        "baidu_name": data.get("baidu_name") or "",
        "netdisk_name": data.get("netdisk_name") or "",
        "avatar_url": data.get("avatar_url") or "",
        "vip_type": data.get("vip_type"),
        "uk": data.get("uk"),
    }


def list_dir(path: str, start: int = 0, limit: int = 1000) -> dict[str, Any]:
    data = api_get(
        "https://pan.baidu.com/rest/2.0/xpan/file",
        {
            "method": "list",
            "dir": path or "/",
            "start": start,
            "limit": limit,
            "order": "name",
            "web": 0,
        },
    )
    items = data.get("list")
    if items is None and isinstance(data.get("data"), dict):
        items = data["data"].get("list")
    return {"list": items or [], "errno": 0}


def list_all(path: str, start: int = 0, limit: int = 1000, recursion: int = 1) -> dict[str, Any]:
    data = api_get(
        "https://pan.baidu.com/rest/2.0/xpan/multimedia",
        {
            "method": "listall",
            "path": path or "/",
            "recursion": recursion,
            "start": start,
            "limit": limit,
            "web": 0,
        },
    )
    return {
        "list": data.get("list") or [],
        "has_more": int(data.get("has_more") or 0),
        "cursor": int(data.get("cursor") or 0),
    }


def category_list(
    category: str,
    start: int = 0,
    limit: int = 1000,
    order: str = "size",
    desc: int = 1,
) -> dict[str, Any]:
    data = api_get(
        "https://pan.baidu.com/rest/2.0/xpan/multimedia",
        {
            "method": "categorylist",
            "category": category,
            "parent_path": "/",
            "recursion": 1,
            "start": start,
            "limit": limit,
            "order": order,
            "desc": desc,
        },
    )
    return {
        "list": data.get("list") or [],
        "has_more": int(data.get("has_more") or 0),
        "cursor": int(data.get("cursor") or 0),
    }


def filemetas(fs_ids: list[int], dlink: int = 0, thumb: int = 0) -> list[dict[str, Any]]:
    if not fs_ids:
        return []
    data = api_get(
        "https://pan.baidu.com/rest/2.0/xpan/multimedia",
        {
            "method": "filemetas",
            "fsids": json.dumps(fs_ids[:100]),
            "dlink": dlink,
            "thumb": thumb,
            "extra": 1,
        },
    )
    return data.get("list") or []


def search_remote(key: str, directory: str = "/", category: int | None = None) -> list[dict[str, Any]]:
    params: dict[str, Any] = {
        "method": "search",
        "key": key,
        "dir": directory or "/",
        "recursion": 1,
    }
    if category:
        params["category"] = category
    data = api_get("https://pan.baidu.com/rest/2.0/xpan/file", params)
    return data.get("list") or []


def open_dlink(dlink: str, range_header: str | None = None):
    token = refresh_token_if_needed()
    url = dlink + ("&" if "?" in dlink else "?") + "access_token=" + token
    headers = dict(UA)
    if range_header:
        headers["Range"] = range_header
    timer = applog.Timer()
    _acquire_stream_sem(_dlink_sem, "当前预览或下载任务过多，请稍后重试")
    try:
        resp = _session().get(url, headers=headers, timeout=60, stream=True, allow_redirects=True)
    except Exception as exc:
        _dlink_sem.release()
        applog.baidu(
            "dlink",
            api="dlink",
            url=applog.safe_url(dlink),
            range=range_header or "",
            duration_ms=timer.ms(),
            ok=False,
            error=_redact(str(exc)),
        )
        raise
    applog.baidu(
        "dlink",
        api="dlink",
        url=applog.safe_url(dlink),
        range=range_header or "",
        duration_ms=timer.ms(),
        http_status=resp.status_code,
        content_type=resp.headers.get("Content-Type") or "",
        content_length=resp.headers.get("Content-Length") or "",
        content_range=resp.headers.get("Content-Range") or "",
        ok=resp.status_code < 400,
    )
    resp._pan_release = _dlink_sem.release  # type: ignore[attr-defined]
    return resp


def fetch_url(url: str, priority: bool = False):
    sem = _thumb_preview_sem if priority else _thumb_list_sem
    timer = applog.Timer()
    wait_started = time.perf_counter()
    _acquire_stream_sem(sem, "当前缩略图请求过多，请稍后重试")
    wait_ms = round((time.perf_counter() - wait_started) * 1000, 2)
    try:
        resp = _session().get(url, headers=UA, timeout=40, stream=True, allow_redirects=True)
    except Exception as exc:
        sem.release()
        applog.baidu(
            "cdn",
            api="thumb" if "thumb" in (url or "") else "cdn",
            url=applog.safe_url(url),
            priority=priority,
            wait_ms=wait_ms,
            duration_ms=timer.ms(),
            ok=False,
            error=_redact(str(exc)),
        )
        raise
    applog.baidu(
        "cdn",
        api="thumb" if "thumb" in (url or "") else "cdn",
        url=applog.safe_url(url),
        priority=priority,
        wait_ms=wait_ms,
        duration_ms=timer.ms(),
        http_status=resp.status_code,
        content_type=resp.headers.get("Content-Type") or "",
        content_length=resp.headers.get("Content-Length") or "",
        ok=resp.status_code < 400,
    )
    resp._pan_release = sem.release  # type: ignore[attr-defined]
    return resp


def release_response(resp: Any) -> None:
    release = getattr(resp, "_pan_release", None)
    if release:
        resp._pan_release = None
        release()
    try:
        resp.close()
    except Exception:
        pass


def filemanager(opera: str, filelist: list[Any], ondup: str = "fail") -> dict[str, Any]:
    data = {"async": 0, "filelist": json.dumps(filelist, ensure_ascii=False)}
    if opera != "delete":
        data["ondup"] = ondup
    return api_post(
        "https://pan.baidu.com/rest/2.0/xpan/file",
        {"method": "filemanager", "opera": opera},
        data,
    )


def recycle_list(start: int = 0, limit: int = 100) -> dict[str, Any]:
    data = api_get(
        "https://pcs.baidu.com/rest/2.0/pcs/file",
        {"method": "listrecycle", "start": start, "limit": limit},
    )
    return {"list": data.get("list") or [], "errno": 0}


def recycle_restore(fs_ids: list[int]) -> dict[str, Any]:
    if len(fs_ids) == 1:
        return api_post(
            "https://pcs.baidu.com/rest/2.0/pcs/file",
            {"method": "restore", "fs_id": str(fs_ids[0])},
            {},
        )
    return api_post(
        "https://pcs.baidu.com/rest/2.0/pcs/file",
        {"method": "restore"},
        {"param": json.dumps({"list": [{"fs_id": str(x)} for x in fs_ids]}, ensure_ascii=False)},
    )


def delete_paths(paths: list[str]) -> dict[str, Any]:
    return api_post(
        "https://pan.baidu.com/rest/2.0/xpan/file",
        {"method": "filemanager", "opera": "delete"},
        {"async": 1, "filelist": json.dumps(paths, ensure_ascii=False)},
    )


def device_code(app_key: str) -> dict[str, Any]:
    return _request(
        "GET",
        "https://openapi.baidu.com/oauth/2.0/device/code",
        bucket="default",
        params={
            "response_type": "device_code",
            "client_id": app_key,
            "scope": "basic,netdisk",
        },
    )


def device_token(app_key: str, app_secret: str, device_code_value: str) -> dict[str, Any]:
    return _request(
        "GET",
        "https://openapi.baidu.com/oauth/2.0/token",
        bucket="default",
        params={
            "grant_type": "device_token",
            "code": device_code_value,
            "client_id": app_key,
            "client_secret": app_secret,
        },
    )


def code_to_token_classic(app_key: str, app_secret: str, code: str, redirect_uri: str) -> dict[str, Any]:
    return _request(
        "GET",
        "https://openapi.baidu.com/oauth/2.0/token",
        bucket="default",
        params={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": app_key,
            "client_secret": app_secret,
            "redirect_uri": redirect_uri,
        },
    )


def code_to_token_dir(app_key: str, app_secret: str, code: str, redirect_uri: str) -> dict[str, Any]:
    return _request(
        "POST",
        "https://pan.baidu.com/xpan/oauth/code2token",
        bucket="default",
        json={
            "client_id": app_key,
            "client_secret": app_secret,
            "code": code,
            "redirect_uri": redirect_uri,
        },
    )


def authorize_links(app_key: str, redirect_uri: str) -> dict[str, str]:
    redirect = redirect_uri or "oob"
    classic_oob = "https://openapi.baidu.com/oauth/2.0/authorize?" + urlencode(
        {
            "response_type": "token",
            "client_id": app_key,
            "redirect_uri": "oob",
            "scope": "basic,netdisk",
            "display": "page",
        }
    )
    classic_code = "https://openapi.baidu.com/oauth/2.0/authorize?" + urlencode(
        {
            "response_type": "code",
            "client_id": app_key,
            "redirect_uri": redirect,
            "scope": "basic,netdisk",
            "display": "page",
        }
    )
    dir_auth = "https://pan.baidu.com/union/oauth/authorize?" + urlencode(
        {
            "client_id": app_key,
            "redirect_uri": redirect,
            "show_dir": 1,
        }
    )
    return {
        "implicit_oob": classic_oob,
        "classic_code": classic_code,
        "directory": dir_auth,
        "console": "https://pan.baidu.com/union/console/applist",
        "docs": "https://pan.baidu.com/union/doc/",
    }

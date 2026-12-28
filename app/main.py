from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import analyzer, applog, baidu, browse, config, db, library, preview
from .paths import DATA_DIR, STATIC_DIR
from .scanner import scanner
from .syncer import syncer

app = FastAPI(title="百度网盘容量分析", docs_url=None, redoc_url=None, openapi_url=None)
applog.setup()
app.add_middleware(applog.AccessLogMiddleware)
db.init()


def _env_int(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


_LOGIN_WINDOW = _env_int("BAIDU_PAN_LOGIN_WINDOW", 3 * 60)
_LOGIN_MAX_FAILS = _env_int("BAIDU_PAN_LOGIN_MAX_FAILS", 5)
_LOGIN_BAN_STEPS = (
    _env_int("BAIDU_PAN_BAN_BASE", 15 * 60),
    60 * 60,
    24 * 60 * 60,
)
_LOGIN_STRIKE_RESET = 24 * 60 * 60
_LOGIN_MAX_IPS = 4096
_SESSION_TTL = 7 * 24 * 3600
_login_fails: dict[str, deque[float]] = defaultdict(deque)
_ip_bans: dict[str, float] = {}
_ip_strikes: dict[str, tuple[int, float]] = {}
_login_lock = threading.Lock()
_login_sem = threading.BoundedSemaphore(4)
_ip_login_locks = [threading.Lock() for _ in range(64)]
_session_lock = threading.Lock()

_EXPORT_KINDS = {"files", "large", "duplicates"}
_UNSAFE_INLINE_TYPES = {
    "text/html",
    "application/xhtml+xml",
    "image/svg+xml",
    "text/xml",
    "application/xml",
    "text/javascript",
    "application/javascript",
    "application/x-javascript",
    "text/ecmascript",
    "application/x-shockwave-flash",
}
_UNSAFE_INLINE_EXTS = {
    ".html", ".htm", ".xhtml", ".svg", ".svgz", ".xml", ".xsl", ".xslt",
    ".mhtml", ".mht", ".js", ".mjs", ".swf",
}
_PLAIN_TEXT_PREVIEW_EXTS = {".txt", ".md", ".json", ".csv", ".log"}
_VIDEO_HEAD_LIMIT = 2 * 1024 * 1024
_VIDEO_HEAD_TTL = 600
_VIDEO_HEAD_MAX = 16
_video_head_lock = threading.Lock()
_video_head_cache: dict[int, tuple[float, bytes, str]] = {}
_video_tail_cache: dict[int, tuple[float, int, bytes, str]] = {}
_VIDEO_PREVIEW_EXTS = {
    ".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi", ".wmv", ".flv", ".f4v",
    ".ts", ".mts", ".m2ts", ".3gp", ".insv", ".lrv",
}
_PREVIEW_MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".insv": "video/mp4",
    ".lrv": "video/mp4",
    ".f4v": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".wmv": "video/x-ms-wmv",
    ".flv": "video/x-flv",
    ".ts": "video/mp2t",
    ".mts": "video/mp2t",
    ".m2ts": "video/mp2t",
    ".3gp": "video/3gpp",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".aac": "audio/aac",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
}
_HTML_NO_STORE = {"/", "/static/login.html", "/static/index.html", "/static/setup.html", "/static/locked.html"}
_HASHED_ASSETS = {"/static/app.js": "app.js", "/static/style.css": "style.css"}
_asset_hash_cache: dict[str, tuple[int, int, str]] = {}
_asset_hash_lock = threading.Lock()
_APP_JS_SRC_RE = re.compile(r'src="/static/app\.js(?:\?v=[^"]*)?"')


def _apply_security_headers(response) -> None:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")


def static_asset_hash(name: str) -> str:
    path = STATIC_DIR / name
    stat = path.stat()
    with _asset_hash_lock:
        hit = _asset_hash_cache.get(name)
        if hit and hit[0] == stat.st_mtime_ns and hit[1] == stat.st_size:
            return hit[2]
    digest = hashlib.md5(path.read_bytes()).hexdigest()
    with _asset_hash_lock:
        _asset_hash_cache[name] = (stat.st_mtime_ns, stat.st_size, digest)
    return digest


def current_theme() -> str:
    try:
        return config.normalize_theme(config.load().get("theme"))
    except config.ConfigError:
        return config.DEFAULT_THEME


def render_page_html(name: str) -> str:
    html = (STATIC_DIR / name).read_text(encoding="utf-8")
    theme = current_theme()
    html = html.replace('data-theme="qianning"', f'data-theme="{theme}"', 1)
    html = html.replace('var fallback = "qianning";', f'var fallback = "{theme}";', 1)
    if name == "index.html":
        css_hash = static_asset_hash("style.css")
        js_hash = static_asset_hash("app.js")
        html = html.replace('href="/static/style.css"', f'href="/static/style.css?v={css_hash}"')
        html = _APP_JS_SRC_RE.sub(f'src="/static/app.js?v={js_hash}"', html)
    elif 'href="/static/style.css"' in html:
        css_hash = static_asset_hash("style.css")
        html = html.replace('href="/static/style.css"', f'href="/static/style.css?v={css_hash}"')
    return html


def render_index_html() -> str:
    return render_page_html("index.html")


def _apply_cache_headers(request: Request, response) -> None:
    path = request.url.path
    if path in _HTML_NO_STORE:
        response.headers["Cache-Control"] = "no-store"
        return
    asset = _HASHED_ASSETS.get(path)
    if not asset:
        return
    requested = request.query_params.get("v") or ""
    if requested and requested == static_asset_hash(asset):
        response.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    else:
        response.headers["Cache-Control"] = "no-cache"


def _access_mode() -> str:
    try:
        cfg = config.load()
    except config.ConfigError:
        return "locked"
    if not config.password_ready(cfg) or not config.auth_config_ready(cfg):
        return "setup"
    return "auth"


@app.middleware("http")
async def gate(request: Request, call_next):
    ip = _client_ip(request)
    ban_left = _ip_ban_remaining(ip)
    if ban_left > 0:
        response = JSONResponse(
            {"detail": f"密码错误次数过多，当前 IP 已被拒绝访问，请 {ban_left} 秒后再试", "retry_after": ban_left},
            status_code=403,
            headers={"Retry-After": str(ban_left), "Cache-Control": "no-store"},
        )
        _apply_security_headers(response)
        return response
    path = request.url.path
    mode = _access_mode()
    if mode == "locked":
        open_paths = {"/", "/api/session", "/api/client-log", "/static/locked.html", "/static/style.css"}
        if path in open_paths:
            response = await call_next(request)
            _apply_cache_headers(request, response)
            _apply_security_headers(response)
            return response
        response = JSONResponse({"detail": "配置读取失败，系统已锁定"}, status_code=503)
        _apply_security_headers(response)
        return response
    if mode == "setup":
        open_paths = {"/", "/api/session", "/api/setup", "/api/client-log", "/static/setup.html", "/static/style.css"}
        if path in open_paths:
            response = await call_next(request)
            _apply_cache_headers(request, response)
            _apply_security_headers(response)
            return response
        response = JSONResponse({"detail": "请先同时设置访问密码和授权配置"}, status_code=401)
        _apply_security_headers(response)
        return response
    open_paths = {"/", "/api/login", "/api/session", "/api/client-log", "/static/login.html", "/static/style.css"}
    if path in open_paths or _authed(request):
        response = await call_next(request)
        _apply_cache_headers(request, response)
        _apply_security_headers(response)
        return response
    response = JSONResponse({"detail": "需要访问密码"}, status_code=401)
    _apply_security_headers(response)
    return response


@app.on_event("startup")
def _startup() -> None:
    applog.setup()
    applog.app("startup", data_dir=str(DATA_DIR), log_dir=str(applog.LOG_DIR), jsonl=str(applog.JSONL_PATH), text=str(applog.TEXT_PATH))
    syncer.start_scheduler()
    db.start_search_index()


@app.on_event("shutdown")
def _shutdown() -> None:
    syncer.stop_scheduler()
    applog.app("shutdown")


class ConfigIn(BaseModel):
    app_key: str = ""
    app_secret: str = ""
    redirect_uri: str = "oob"
    password: str = ""


class SetupIn(BaseModel):
    password: str = ""
    app_key: str = ""
    app_secret: str = ""
    redirect_uri: str = "oob"


class PasswordIn(BaseModel):
    password: str = ""


class TokenIn(BaseModel):
    access_token: str = ""
    refresh_token: str = ""
    raw: str = ""


class CodeIn(BaseModel):
    code: str = ""
    raw: str = ""
    redirect_uri: str = ""
    mode: str = "directory"


class ScanIn(BaseModel):
    root: str = "/"
    resume: bool = False


class DeleteIn(BaseModel):
    paths: list[str] = Field(default_factory=list)
    confirm: str = ""


class SettingsIn(BaseModel):
    page_size: int | None = None
    preview_enabled: bool | None = None
    list_preview_enabled: bool | None = None
    click_preview_enabled: bool | None = None
    list_mode: str | None = None
    browse_mode: str | None = None
    photo_group: str | None = None
    photo_size: str | None = None
    sync_enabled: bool | None = None
    sync_interval_min: int | None = None
    browse_silent_sync: bool | None = None
    api_log_enabled: bool | None = None
    site_password: str | None = None
    theme: str | None = None


class LoginIn(BaseModel):
    password: str = ""


class ThumbIn(BaseModel):
    fs_ids: list[int] = Field(default_factory=list)


class ThumbBatchIn(BaseModel):
    fs_ids: list[int] = Field(default_factory=list)
    size: str = "url1"


class PathsIn(BaseModel):
    paths: list[str] = Field(default_factory=list)
    dest: str = ""
    newname: str = ""
    prefix: str = ""
    suffix: str = ""


class FavoriteIn(BaseModel):
    path: str
    name: str = ""
    isdir: bool = True


class RecentIn(BaseModel):
    path: str
    name: str = ""
    isdir: bool = True


class RecycleIn(BaseModel):
    fs_ids: list[int] = Field(default_factory=list)


class SyncDirIn(BaseModel):
    path: str = "/"
    recursive: bool = False


class ClientLogIn(BaseModel):
    events: list[dict[str, Any]] = Field(default_factory=list)


def _session_secret() -> str:
    with _session_lock:
        cfg = config.load()
        secret = cfg.get("session_secret")
        if not secret:
            secret = secrets.token_hex(16)
            config.update(session_secret=secret)
        return secret


def _hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()
    return f"pbkdf2$200000${salt}${digest}"


def _verify_password(password: str, stored: str) -> bool:
    if not stored:
        return False
    if stored.startswith("pbkdf2$"):
        try:
            _, rounds, salt, digest = stored.split("$", 3)
            check = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(rounds)).hex()
        except (TypeError, ValueError):
            return False
        return hmac.compare_digest(check, digest)
    return hmac.compare_digest(password, stored)


def _session_sig(secret: str, password: str, exp: int) -> str:
    return hmac.new(secret.encode(), f"ok:{exp}:{password}".encode(), hashlib.sha256).hexdigest()


def _sign_session(exp: int | None = None) -> str:
    password = config.load().get("site_password") or ""
    deadline = int(time.time()) + _SESSION_TTL if exp is None else int(exp)
    return f"{deadline}.{_session_sig(_session_secret(), password, deadline)}"


def _cookie_secure(request: Request) -> bool:
    return request.url.scheme == "https"


def _set_session_cookie(response: JSONResponse, request: Request) -> None:
    response.set_cookie(
        "pan_session",
        _sign_session(),
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(request),
        max_age=_SESSION_TTL,
    )


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _prune_login_state(now: float) -> None:
    expired_fails = []
    for key, fails in _login_fails.items():
        while fails and now - fails[0] > _LOGIN_WINDOW:
            fails.popleft()
        if not fails:
            expired_fails.append(key)
    for key in expired_fails:
        _login_fails.pop(key, None)
    if len(_login_fails) > _LOGIN_MAX_IPS:
        overflow = len(_login_fails) - _LOGIN_MAX_IPS
        for key, _ in sorted(_login_fails.items(), key=lambda item: item[1][-1])[:overflow]:
            _login_fails.pop(key, None)

    for key in [k for k, until in _ip_bans.items() if until <= now]:
        _ip_bans.pop(key, None)
    if len(_ip_bans) > _LOGIN_MAX_IPS:
        overflow = len(_ip_bans) - _LOGIN_MAX_IPS
        for key, _ in sorted(_ip_bans.items(), key=lambda item: item[1])[:overflow]:
            _ip_bans.pop(key, None)

    for key in [k for k, (_, ts) in _ip_strikes.items() if now - ts > _LOGIN_STRIKE_RESET]:
        _ip_strikes.pop(key, None)
    if len(_ip_strikes) > _LOGIN_MAX_IPS:
        overflow = len(_ip_strikes) - _LOGIN_MAX_IPS
        for key, _ in sorted(_ip_strikes.items(), key=lambda item: item[1][1])[:overflow]:
            _ip_strikes.pop(key, None)


def _ip_ban_remaining(ip: str, now: float | None = None) -> int:
    ts = time.time() if now is None else now
    with _login_lock:
        until = _ip_bans.get(ip)
        if not until:
            return 0
        if until <= ts:
            _ip_bans.pop(ip, None)
            return 0
        return max(1, int(until - ts))


def _record_login_fail(ip: str, now: float | None = None) -> tuple[int, int, int]:
    ts = time.time() if now is None else now
    with _login_lock:
        fails = _login_fails[ip]
        while fails and ts - fails[0] > _LOGIN_WINDOW:
            fails.popleft()
        fails.append(ts)
        count = len(fails)
        ban_sec = 0
        level = 0
        if count >= _LOGIN_MAX_FAILS:
            prev_level, last_at = _ip_strikes.get(ip, (0, 0.0))
            level = prev_level + 1 if (prev_level and ts - last_at <= _LOGIN_STRIKE_RESET) else 1
            ban_sec = _LOGIN_BAN_STEPS[min(level - 1, len(_LOGIN_BAN_STEPS) - 1)]
            _ip_bans[ip] = ts + ban_sec
            _ip_strikes[ip] = (level, ts)
            _login_fails.pop(ip, None)
        if (
            len(_login_fails) > _LOGIN_MAX_IPS
            or len(_ip_bans) > _LOGIN_MAX_IPS
            or len(_ip_strikes) > _LOGIN_MAX_IPS
        ):
            _prune_login_state(ts)
        return count, ban_sec, level


def _clear_login_fail(ip: str) -> None:
    with _login_lock:
        _login_fails.pop(ip, None)
        _ip_bans.pop(ip, None)
        _ip_strikes.pop(ip, None)


def _authed(request: Request) -> bool:
    try:
        cfg = config.load()
    except config.ConfigError:
        return False
    password = cfg.get("site_password") or ""
    if not password or not config.auth_config_ready(cfg):
        return False
    cookie = request.cookies.get("pan_session") or ""
    if "." not in cookie:
        return False
    exp_str, sig = cookie.split(".", 1)
    try:
        exp = int(exp_str)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    expected = _session_sig(_session_secret(), password, exp)
    if len(sig) != len(expected):
        return False
    return hmac.compare_digest(sig, expected)


def _extract_token(raw: str) -> dict[str, str]:
    text = (raw or "").strip()
    if not text:
        return {}
    if "access_token=" in text:
        fragment = text.split("#", 1)[-1]
        if "access_token=" not in fragment:
            parsed = urlparse(text)
            fragment = parsed.fragment or parsed.query
        qs = parse_qs(fragment)
        token = (qs.get("access_token") or [""])[0]
        expires = (qs.get("expires_in") or ["2592000"])[0]
        return {"access_token": token, "expires_in": expires}
    if text.startswith("http"):
        parsed = urlparse(text)
        qs = parse_qs(parsed.query)
        if qs.get("code"):
            return {"code": qs["code"][0]}
    return {"access_token": text}


def _extract_code(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    if text.startswith("http") or "code=" in text:
        parsed = urlparse(text if "://" in text else "http://local/?" + text)
        qs = parse_qs(parsed.query)
        if qs.get("code"):
            return qs["code"][0]
    return text


def _save_token_payload(data: dict[str, Any], mode: str) -> dict[str, Any]:
    token = data.get("access_token")
    if not token:
        raise HTTPException(400, data.get("error_description") or data.get("errmsg") or "未拿到 access_token")
    expires_in = int(data.get("expires_in") or 2592000)
    config.update(
        access_token=token,
        refresh_token=data.get("refresh_token") or "",
        expires_at=int(time.time()) + expires_in,
        scope=data.get("scope") or "",
        authorized_paths=data.get("authorized_paths") or [],
        auth_mode=mode,
        demo=False,
    )
    try:
        user = baidu.uinfo()
        config.update(user=user)
    except baidu.BaiduError:
        user = {}
    try:
        db.kv_set("quota", baidu.quota())
    except baidu.BaiduError:
        pass
    library.log_op("auth", "authorized", "", f"mode={mode}")
    return {"ok": True, "user": user, "auth": config.public_view()}


@app.get("/api/status")
def api_status() -> dict[str, Any]:
    cfg = config.public_view()
    quota = db.kv_get("quota", {}) or {}
    if cfg["authorized"] and not cfg["demo"] and not quota:
        try:
            quota = baidu.quota()
            db.kv_set("quota", quota)
        except baidu.BaiduError:
            quota = {}
    return {
        "auth": cfg,
        "quota": quota,
        "scan": scanner.status(),
        "overview": analyzer.overview() if (db.kv_get("scan.status") or {}).get("state") == "done" else None,
    }


def _require_password_value(password: str) -> str:
    password = (password or "").strip()
    if len(password) < 8:
        raise HTTPException(400, "访问密码至少 8 位")
    return password


@app.post("/api/setup")
def api_setup(body: SetupIn, request: Request) -> JSONResponse:
    try:
        current = config.load()
    except config.ConfigError as exc:
        raise HTTPException(503, "配置读取失败，系统已锁定") from exc
    if config.password_ready(current) and config.auth_config_ready(current):
        raise HTTPException(400, "访问密码和授权配置已设置")
    password = _require_password_value(body.password)
    app_key = body.app_key.strip()
    app_secret = body.app_secret.strip()
    if not app_key or not app_secret:
        raise HTTPException(400, "访问密码和 AppKey、SecretKey 必须一起设置")
    config.update(
        site_password=_hash_password(password),
        app_key=app_key,
        app_secret=app_secret,
        redirect_uri=(body.redirect_uri or "oob").strip() or "oob",
    )
    library.log_op("auth", "setup", "", "完成初始设置")
    resp = JSONResponse({"ok": True, "auth": config.public_view()})
    _set_session_cookie(resp, request)
    return resp


@app.post("/api/config")
def api_config(body: ConfigIn) -> dict[str, Any]:
    current = config.load()
    if not config.password_ready(current):
        raise HTTPException(400, "请先同时设置访问密码和授权配置")
    app_key = body.app_key.strip() or current.get("app_key") or ""
    app_secret = body.app_secret.strip() or current.get("app_secret") or ""
    if not app_key or not app_secret:
        raise HTTPException(400, "AppKey 和 SecretKey 必须一起保存")
    payload = {
        "app_key": app_key,
        "app_secret": app_secret,
        "redirect_uri": (body.redirect_uri or "oob").strip() or "oob",
    }
    config.update(**payload)
    library.log_op("auth", "config", "", "保存应用配置")
    return {"ok": True, "auth": config.public_view()}


@app.get("/api/auth/links")
def api_links() -> dict[str, Any]:
    cfg = config.load()
    if not cfg.get("app_key"):
        raise HTTPException(400, "请先填写 AppKey")
    return baidu.authorize_links(cfg["app_key"], cfg.get("redirect_uri") or "oob")


@app.post("/api/auth/token")
def api_token(body: TokenIn) -> dict[str, Any]:
    parsed = _extract_token(body.raw or body.access_token)
    token = parsed.get("access_token") or body.access_token.strip()
    if not token:
        raise HTTPException(400, "请粘贴 Access Token 或授权成功后的完整回调地址")
    expires_in = int(parsed.get("expires_in") or 2592000)
    config.update(
        access_token=token,
        refresh_token=body.refresh_token.strip(),
        expires_at=int(time.time()) + expires_in,
        auth_mode="token",
        demo=False,
    )
    try:
        user = baidu.uinfo()
        config.update(user=user)
        db.kv_set("quota", baidu.quota())
    except baidu.BaiduError as exc:
        config.clear_auth()
        library.log_op("auth", "token_fail", "", str(exc))
        raise HTTPException(400, f"Token 无效或权限不足: {exc}") from exc
    library.log_op("auth", "token", "", "保存 Access Token")
    return {"ok": True, "user": user, "auth": config.public_view()}


@app.post("/api/auth/device/start")
def api_device_start() -> dict[str, Any]:
    cfg = config.load()
    if not cfg.get("app_key") or not cfg.get("app_secret"):
        raise HTTPException(400, "设备码登录需要 AppKey 和 SecretKey")
    data = baidu.device_code(cfg["app_key"])
    if not data.get("device_code"):
        library.log_op("auth", "device_fail", "", data.get("error_description") or "获取设备码失败")
        raise HTTPException(400, data.get("error_description") or "获取设备码失败")
    library.log_op("auth", "device_start", "", f"user_code={data.get('user_code') or ''}")
    db.kv_set(
        "auth.device",
        {
            "device_code": data["device_code"],
            "interval": int(data.get("interval") or 5),
            "expires_at": int(time.time()) + int(data.get("expires_in") or 300),
        },
    )
    return {
        "user_code": data.get("user_code"),
        "verification_url": data.get("verification_url"),
        "qrcode_url": data.get("qrcode_url"),
        "expires_in": data.get("expires_in"),
        "interval": data.get("interval") or 5,
    }


@app.post("/api/auth/device/poll")
def api_device_poll() -> dict[str, Any]:
    cfg = config.load()
    device = db.kv_get("auth.device") or {}
    if not device.get("device_code"):
        raise HTTPException(400, "请先发起设备码登录")
    if int(device.get("expires_at") or 0) < time.time():
        raise HTTPException(400, "设备码已过期，请重新获取")
    data = baidu.device_token(cfg.get("app_key") or "", cfg.get("app_secret") or "", device["device_code"])
    if data.get("access_token"):
        db.kv_set("auth.device", {})
        library.log_op("auth", "device_ok", "", "设备码授权成功")
        return _save_token_payload(data, "device")
    err = data.get("error") or ""
    if err in {"authorization_pending", "slow_down"}:
        return {"ok": False, "pending": True, "error": err}
    raise HTTPException(400, data.get("error_description") or err or "授权尚未完成")


@app.post("/api/auth/code")
def api_code(body: CodeIn) -> dict[str, Any]:
    cfg = config.load()
    if not cfg.get("app_key") or not cfg.get("app_secret"):
        raise HTTPException(400, "授权码换 Token 需要 AppKey 和 SecretKey")
    code = body.code.strip() or _extract_code(body.raw)
    if not code:
        raise HTTPException(400, "请填写授权码或回调地址")
    redirect_uri = (body.redirect_uri or cfg.get("redirect_uri") or "oob").strip()
    if body.mode == "classic":
        data = baidu.code_to_token_classic(cfg["app_key"], cfg["app_secret"], code, redirect_uri)
    else:
        data = baidu.code_to_token_dir(cfg["app_key"], cfg["app_secret"], code, redirect_uri)
        if not data.get("access_token"):
            data = baidu.code_to_token_classic(cfg["app_key"], cfg["app_secret"], code, redirect_uri)
    library.log_op("auth", "code", "", f"mode={body.mode or 'directory'}")
    return _save_token_payload(data, body.mode or "directory")


@app.post("/api/auth/logout")
def api_logout() -> dict[str, Any]:
    config.clear_auth()
    library.log_op("auth", "logout", "", "退出网盘授权")
    return {"ok": True}


@app.post("/api/demo")
def api_demo() -> dict[str, Any]:
    from .demo import load_demo_index

    config.update(demo=True, auth_mode="demo", user={"baidu_name": "演示账号", "netdisk_name": "demo"})
    load_demo_index()
    db.rebuild_dir_stats()
    analyzer.rebuild_analysis_cache()
    # 演示配额按样例文件合计，避免和真实网盘占用混淆
    indexed = db.connect().execute("SELECT COALESCE(SUM(size),0) AS s FROM files WHERE isdir=0").fetchone()["s"]
    db.kv_set(
        "quota",
        {
            "total": 18 * 1024**4,
            "used": int(indexed),
            "free": 18 * 1024**4 - int(indexed),
            "expire": False,
            "demo": True,
        },
    )
    library.log_op("auth", "demo", "", "加载演示数据")
    return {"ok": True, "overview": analyzer.overview()}


@app.post("/api/scan/start")
def api_scan_start(body: ScanIn) -> dict[str, Any]:
    cfg = config.load()
    if not cfg.get("demo") and not cfg.get("access_token"):
        raise HTTPException(400, "请先完成授权")
    library.log_op("scan", "start", body.root or "/", f"resume={body.resume}")
    return scanner.start(root=body.root or "/", resume=body.resume)


@app.post("/api/scan/pause")
def api_scan_pause() -> dict[str, Any]:
    library.log_op("scan", "pause")
    return scanner.pause()


@app.post("/api/scan/resume")
def api_scan_resume() -> dict[str, Any]:
    library.log_op("scan", "resume")
    return scanner.resume_scan()


@app.post("/api/scan/stop")
def api_scan_stop() -> dict[str, Any]:
    library.log_op("scan", "stop")
    return scanner.stop()


@app.get("/api/scan/status")
def api_scan_status() -> dict[str, Any]:
    return scanner.status()


@app.get("/api/overview")
def api_overview() -> dict[str, Any]:
    return analyzer.overview()


@app.get("/api/tree")
def api_tree(path: str = "/", limit: int = 400) -> dict[str, Any]:
    data = analyzer.children(path or "/", file_limit=max(1, min(limit, 2000)))
    return {"path": path or "/", **data}


@app.get("/api/treemap")
def api_treemap(path: str = "/", depth: int = 2) -> dict[str, Any]:
    return analyzer.treemap(path or "/", depth=depth)


@app.get("/api/types")
def api_types() -> dict[str, Any]:
    return analyzer.types_payload()


@app.get("/api/categories")
def api_categories() -> dict[str, Any]:
    return {"items": analyzer.types_payload()["categories"]}


@app.get("/api/extensions")
def api_extensions() -> dict[str, Any]:
    return {"items": analyzer.types_payload()["extensions"]}


@app.get("/api/sizes")
def api_sizes() -> dict[str, Any]:
    return {"items": analyzer.types_payload()["sizes"]}


@app.get("/api/ages")
def api_ages() -> dict[str, Any]:
    return {"items": analyzer.types_payload()["ages"]}


@app.get("/api/large")
def api_large(min_gb: float = 1, limit: int = 200, offset: int = 0) -> dict[str, Any]:
    return analyzer.large_files(int(min_gb * 1024**3), limit=limit, offset=offset)


@app.get("/api/duplicates")
def api_duplicates() -> dict[str, Any]:
    return analyzer.duplicates()


@app.get("/api/suggestions")
def api_suggestions() -> dict[str, Any]:
    return analyzer.suggestions()


@app.get("/api/search")
def api_search(q: str = Query(default="")) -> dict[str, Any]:
    return {"items": analyzer.search(q)}


@app.post("/api/delete")
def api_delete(body: DeleteIn) -> dict[str, Any]:
    if body.confirm != "DELETE":
        raise HTTPException(400, "请在确认框输入 DELETE")
    paths = [p for p in body.paths if p and p != "/"]
    if not paths:
        raise HTTPException(400, "未选择文件")
    cfg = config.load()
    remote = None
    if not cfg.get("demo"):
        try:
            remote = baidu.delete_paths(paths)
        except baidu.BaiduError as exc:
            raise HTTPException(400, f"网盘删除失败: {exc}") from exc
    removed = db.delete_paths(paths)
    analyzer.rebuild_analysis_cache()
    for path in paths:
        library.log_op("file", "delete", path)
    try:
        if not cfg.get("demo"):
            db.kv_set("quota", baidu.quota())
    except baidu.BaiduError:
        pass
    return {"ok": True, "removed": removed, "remote": remote}


@app.get("/api/export.csv")
def api_export(kind: str = "files") -> StreamingResponse:
    if kind not in _EXPORT_KINDS:
        raise HTTPException(400, "导出类型无效")
    filename = f"baidu-pan-{kind}.csv"
    library.log_op("file", "export", "", f"kind={kind}")
    return StreamingResponse(
        analyzer.export_csv_rows(kind),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/session")
def api_session(request: Request) -> dict[str, Any]:
    mode = _access_mode()
    return {
        "ok": _authed(request),
        "password_required": mode != "setup",
        "setup_required": mode == "setup",
        "locked": mode == "locked",
    }


@app.post("/api/login")
def api_login(body: LoginIn, request: Request) -> JSONResponse:
    ip = _client_ip(request)
    ban_left = _ip_ban_remaining(ip)
    if ban_left > 0:
        library.log_op("auth", "login_blocked", "", f"ip={ip} retry_after={ban_left}")
        raise HTTPException(403, f"密码错误次数过多，当前 IP 已被拒绝访问，请 {ban_left} 秒后再试")
    ip_lock = _ip_login_locks[hash(ip) & 63]
    if not ip_lock.acquire(timeout=3):
        library.log_op("auth", "login_busy", "", f"ip={ip}")
        raise HTTPException(429, "当前登录请求过多，请稍后再试")
    try:
        ban_left = _ip_ban_remaining(ip)
        if ban_left > 0:
            library.log_op("auth", "login_blocked", "", f"ip={ip} retry_after={ban_left}")
            raise HTTPException(403, f"密码错误次数过多，当前 IP 已被拒绝访问，请 {ban_left} 秒后再试")
        if not _login_sem.acquire(timeout=3):
            library.log_op("auth", "login_busy", "", f"ip={ip}")
            raise HTTPException(429, "当前登录请求过多，请稍后再试")
        try:
            try:
                cfg = config.load()
            except config.ConfigError as exc:
                raise HTTPException(503, "配置读取失败，系统已锁定") from exc
            stored = cfg.get("site_password") or ""
            if not stored or not config.auth_config_ready(cfg):
                raise HTTPException(400, "请先同时设置访问密码和授权配置")
            if not _verify_password(body.password, stored):
                fails, ban_sec, level = _record_login_fail(ip)
                library.log_op("auth", "login_fail", "", f"ip={ip} fails={fails}")
                if ban_sec > 0:
                    library.log_op("auth", "ip_banned", "", f"ip={ip} fails={fails} ban_sec={ban_sec} level={level}")
                    applog.app("auth.ip_banned", level="warning", ip=ip, fails=fails, ban_sec=ban_sec, ban_level=level)
                    raise HTTPException(
                        403,
                        f"密码连续错误 {fails} 次，当前 IP 已被拒绝访问 {ban_sec // 60} 分钟",
                    )
                time.sleep(0.3)
                raise HTTPException(401, "访问密码不正确")
            if not stored.startswith("pbkdf2$"):
                config.update(site_password=_hash_password(body.password))
            _clear_login_fail(ip)
            library.log_op("auth", "login_ok", "", f"ip={ip}")
            resp = JSONResponse({"ok": True})
            _set_session_cookie(resp, request)
            return resp
        finally:
            _login_sem.release()
    finally:
        ip_lock.release()


@app.post("/api/password")
def api_password(body: PasswordIn, request: Request) -> JSONResponse:
    password = _require_password_value(body.password)
    config.update(site_password=_hash_password(password))
    library.log_op("auth", "password", "", "修改访问密码")
    resp = JSONResponse({"ok": True})
    _set_session_cookie(resp, request)
    return resp


@app.post("/api/password/clear")
def api_password_clear() -> JSONResponse:
    config.clear_password_and_auth()
    library.log_op("auth", "password_clear", "", "清除访问密码和授权")
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("pan_session")
    return resp


@app.post("/api/settings")
def api_settings(body: SettingsIn, request: Request) -> JSONResponse:
    payload = {k: v for k, v in body.model_dump().items() if v is not None}
    if "preview_enabled" in payload and "list_preview_enabled" not in payload:
        payload["list_preview_enabled"] = bool(payload["preview_enabled"])
    if "list_preview_enabled" in payload:
        payload["preview_enabled"] = bool(payload["list_preview_enabled"])
    if "page_size" in payload:
        payload["page_size"] = max(20, min(int(payload["page_size"]), 500))
    if "sync_interval_min" in payload:
        payload["sync_interval_min"] = max(5, min(int(payload["sync_interval_min"]), 24 * 60))
    if payload.get("list_mode") not in {None, "list", "thumb", "large"}:
        raise HTTPException(400, "显示模式无效")
    if payload.get("browse_mode") not in {None, "folder", "tree"}:
        raise HTTPException(400, "浏览模式无效")
    if payload.get("photo_group") not in {None, "date", "dir"}:
        raise HTTPException(400, "图片墙分组无效")
    if payload.get("photo_size") not in {None, "small", "medium", "large"}:
        raise HTTPException(400, "图片墙大小无效")
    if "theme" in payload:
        if payload["theme"] not in config.THEMES:
            raise HTTPException(400, "主题无效")
        payload["theme"] = config.normalize_theme(payload["theme"])
    if "site_password" in payload:
        raise HTTPException(400, "访问密码需要和授权配置一起管理，不能在普通设置里单独修改")
    config.update(**payload)
    library.log_op("settings", "update", "", ",".join(f"{k}={v}" for k, v in payload.items()))
    resp = JSONResponse({"ok": True, "settings": config.public_view()})
    if "site_password" in payload and payload["site_password"]:
        _set_session_cookie(resp, request)
    return resp


@app.get("/api/browse")
def api_browse(
    path: str = "/",
    offset: int = 0,
    limit: int = 100,
    sort: str = "name",
    order: str = "asc",
    focus: str = "",
    no_sync: int = 0,
) -> dict[str, Any]:
    target = path or "/"
    data = browse.list_dir(
        target,
        offset=max(0, offset),
        limit=max(1, min(limit, 500)),
        sort=sort,
        order=order,
        focus=focus or "",
    )
    data["silent_check"] = (
        syncer.maybe_reconcile_async(target)
        if offset == 0 and not no_sync
        else False
    )
    library.log_op(
        "browse",
        "open",
        target,
        f"offset={offset} limit={limit} sort={sort} order={order} total={data.get('total')}",
    )
    return data


@app.get("/api/item")
def api_item(path: str = "/") -> dict[str, Any]:
    item = browse.get_item(path or "/")
    if not item:
        raise HTTPException(404, "未找到该路径")
    return item


@app.get("/api/browse/dirs")
def api_browse_dirs(path: str = "/") -> dict[str, Any]:
    return {"path": path or "/", "items": browse.child_dirs(path or "/")}


@app.get("/api/search/advanced")
def api_search_advanced(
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
    try:
        data = browse.search_local(
            q=q,
            mode=mode,
            path=path,
            category=category,
            ext=ext,
            min_size=min_size,
            max_size=max_size,
            mtime_from=mtime_from,
            mtime_to=mtime_to,
            isdir=isdir,
            sort=sort,
            order=order,
            offset=offset,
            limit=max(1, min(limit, 500)),
        )
    except ValueError as exc:
        library.log_op("search", "fail", path or "/", str(exc))
        raise HTTPException(400, str(exc)) from exc
    library.log_op(
        "search",
        "query",
        path or "/",
        f"q={q} mode={mode} ext={ext} total={data.get('total')}",
    )
    return data


@app.post("/api/preview/thumbs")
def api_thumbs(body: ThumbIn) -> dict[str, Any]:
    try:
        return {"items": preview.thumbs_for(body.fs_ids[:500])}
    except baidu.BaiduError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/preview/thumb-batch")
def api_thumb_batch(body: ThumbBatchIn) -> StreamingResponse:
    size = body.size if body.size in {"icon", "url1", "url2", "url3", "url4", "preview"} else "url1"
    return StreamingResponse(
        preview.stream_thumbs(body.fs_ids[:500], size),
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )


class CleanupStreamingResponse(StreamingResponse):
    """Starlette 在客户端断开时不会关闭同步流，必须在响应结束时主动释放远端连接。"""

    def __init__(self, content, *, cleanup, **kwargs):
        super().__init__(content, **kwargs)
        self._cleanup = cleanup
        self._cleaned = False
        self._cleanup_lock = threading.Lock()

    def _run_cleanup(self) -> None:
        with self._cleanup_lock:
            if self._cleaned:
                return
            self._cleaned = True
        try:
            self._cleanup()
        except Exception:
            pass

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._run_cleanup()


def _stream_remote(remote, media_type: str, headers: dict[str, str] | None = None, status_code: int = 200, on_chunk=None):
    def chunks():
        try:
            for chunk in remote.iter_content(64 * 1024):
                if on_chunk:
                    on_chunk(chunk)
                yield chunk
        finally:
            baidu.release_response(remote)

    return CleanupStreamingResponse(
        chunks(),
        cleanup=lambda: baidu.release_response(remote),
        status_code=status_code,
        media_type=media_type,
        headers=headers or {},
    )


def _video_head_get(fs_id: int) -> tuple[bytes, str] | None:
    now = time.time()
    with _video_head_lock:
        hit = _video_head_cache.get(fs_id)
        if not hit:
            return None
        ts, data, media_type = hit
        if now - ts > _VIDEO_HEAD_TTL or not data:
            _video_head_cache.pop(fs_id, None)
            return None
        return data, media_type


def _video_head_store(fs_id: int, data: bytes, media_type: str) -> None:
    if not data:
        return
    with _video_head_lock:
        _video_head_cache[fs_id] = (time.time(), data[:_VIDEO_HEAD_LIMIT], media_type or "video/mp4")
        if len(_video_head_cache) <= _VIDEO_HEAD_MAX:
            return
        overflow = len(_video_head_cache) - _VIDEO_HEAD_MAX
        for old_id, _ in sorted(_video_head_cache.items(), key=lambda item: item[1][0])[:overflow]:
            _video_head_cache.pop(old_id, None)


def _video_tail_get(fs_id: int) -> tuple[int, bytes, str] | None:
    now = time.time()
    with _video_head_lock:
        hit = _video_tail_cache.get(fs_id)
        if not hit:
            return None
        ts, start, data, media_type = hit
        if now - ts > _VIDEO_HEAD_TTL or not data:
            _video_tail_cache.pop(fs_id, None)
            return None
        return start, data, media_type


def _video_tail_store(fs_id: int, start: int, data: bytes, media_type: str) -> None:
    if not data:
        return
    with _video_head_lock:
        _video_tail_cache[fs_id] = (time.time(), start, data[-_VIDEO_HEAD_LIMIT:], media_type or "video/mp4")
        if len(_video_tail_cache) <= _VIDEO_HEAD_MAX:
            return
        overflow = len(_video_tail_cache) - _VIDEO_HEAD_MAX
        for old_id, _ in sorted(_video_tail_cache.items(), key=lambda item: item[1][0])[:overflow]:
            _video_tail_cache.pop(old_id, None)


def _parse_bytes_range(header: str | None, total: int) -> tuple[int, int, bool]:
    if total <= 0:
        return 0, 0, False
    if not header or not header.startswith("bytes="):
        return 0, total - 1, False
    spec = header.split("=", 1)[1]
    left, _, right = spec.partition("-")
    try:
        if not left and right:
            suffix = int(right)
            start = max(0, total - suffix)
            end = total - 1
        else:
            start = int(left) if left else 0
            end = int(right) if right else total - 1
    except ValueError:
        return 0, total - 1, False
    start = max(0, min(start, total - 1))
    end = max(start, min(end, total - 1))
    return start, end, True


def _stream_cached_bytes(
    *,
    data: bytes,
    data_start: int,
    media_type: str,
    start: int,
    end: int,
    total: int,
    ranged: bool,
    headers: dict[str, str],
):
    rel_start = start - data_start
    rel_end = end - data_start

    def chunks():
        yield data[rel_start : rel_end + 1]

    out = dict(headers)
    out["Accept-Ranges"] = "bytes"
    out["Content-Length"] = str(end - start + 1)
    if ranged:
        out["Content-Range"] = f"bytes {start}-{end}/{total}"
    return CleanupStreamingResponse(
        chunks(),
        cleanup=lambda: None,
        status_code=206 if ranged else 200,
        media_type=media_type,
        headers=out,
    )


def _stream_video_head_then_tail(
    *,
    fs_id: int,
    dlink: str,
    head: bytes,
    media_type: str,
    start: int,
    end: int,
    total: int,
    ranged: bool,
    headers: dict[str, str],
):
    need_tail = end >= len(head)
    remote_box: dict[str, Any] = {"remote": None}

    def chunks():
        remote = None
        try:
            if start < len(head):
                yield head[start : min(len(head), end + 1)]
            if need_tail:
                tail_start = max(len(head), start)
                remote = baidu.open_dlink(dlink, f"bytes={tail_start}-{end}")
                remote_box["remote"] = remote
                yield from remote.iter_content(64 * 1024)
        finally:
            if remote is not None:
                baidu.release_response(remote)
                remote_box["remote"] = None

    out = dict(headers)
    out["Accept-Ranges"] = "bytes"
    out["Content-Length"] = str(end - start + 1)
    if ranged:
        out["Content-Range"] = f"bytes {start}-{end}/{total}"
    return CleanupStreamingResponse(
        chunks(),
        cleanup=lambda: baidu.release_response(remote_box["remote"]) if remote_box["remote"] is not None else None,
        status_code=206 if ranged else 200,
        media_type=media_type,
        headers=out,
    )


@app.get("/api/preview/thumb")
def api_thumb(fs_id: int, size: str = "icon", priority: int = 0):
    try:
        if size not in {"icon", "url1", "url2", "url3", "url4", "preview"}:
            size = "icon"
        meta = preview.get_meta(fs_id, dlink=False, thumb=True)
        url = preview.pick_thumb(meta, size)
        if size == "preview":
            url = preview.enlarge_thumb_url(url)
        if not url:
            raise HTTPException(404, "没有缩略图")
        remote = baidu.fetch_url(url, priority=bool(priority))
        return _stream_remote(
            remote,
            remote.headers.get("Content-Type") or "image/jpeg",
            {"Cache-Control": "private, max-age=3600"},
        )
    except baidu.BaiduError as exc:
        raise HTTPException(400, str(exc)) from exc


def _ranged_bytes(data: bytes, request: Request, media_type: str) -> Response:
    total = len(data)
    headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "private, max-age=600",
        "X-Content-Type-Options": "nosniff",
        "Content-Length": str(total),
    }
    range_header = request.headers.get("range") or ""
    if range_header.startswith("bytes=") and total:
        spec = range_header.split("=", 1)[1]
        left, _, right = spec.partition("-")
        try:
            start = int(left) if left else 0
            end = int(right) if right else total - 1
        except ValueError:
            start, end = 0, total - 1
        start = max(0, min(start, total - 1))
        end = max(start, min(end, total - 1))
        chunk = data[start : end + 1]
        headers["Content-Range"] = f"bytes {start}-{end}/{total}"
        headers["Content-Length"] = str(len(chunk))
        return Response(chunk, status_code=206, media_type=media_type, headers=headers)
    return Response(data, media_type=media_type, headers=headers)


@app.get("/api/preview/livp-motion")
def api_livp_motion(fs_id: int, request: Request):
    try:
        data = preview.livp_motion(fs_id)
    except baidu.BaiduError as exc:
        raise HTTPException(400, str(exc)) from exc
    library.log_op("file", "preview_live", "", f"fs_id={fs_id}")
    return _ranged_bytes(data, request, "video/quicktime")


def _stream_remote_file(fs_id: int, request: Request, download: bool):
    if config.load().get("demo"):
        raise HTTPException(400, "演示数据没有可下载的真实文件")
    meta = preview.get_meta(fs_id, dlink=True, thumb=False)
    dlink = meta.get("dlink")
    if not dlink:
        raise HTTPException(400, "无法获取文件地址")
    filename = meta.get("filename") or meta.get("server_filename") or "file"
    lower_name = filename.lower()
    ext = ("." + lower_name.rsplit(".", 1)[-1]) if "." in lower_name else ""
    total = int(meta.get("size") or 0)
    is_video = (not download) and ext in _VIDEO_PREVIEW_EXTS
    start, end, ranged = _parse_bytes_range(request.headers.get("range"), total)
    cached_head = _video_head_get(fs_id) if is_video and total > 0 else None
    cached_tail = _video_tail_get(fs_id) if is_video and total > 0 else None
    if cached_tail and start >= cached_tail[0] and end < cached_tail[0] + len(cached_tail[1]):
        media_type = cached_tail[2] or _PREVIEW_MEDIA_TYPES.get(ext) or "video/mp4"
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=600",
            "Content-Disposition": f"inline; filename=\"download\"; filename*=UTF-8''{quote(filename)}",
            "Content-Type": media_type,
        }
        return _stream_cached_bytes(
            data=cached_tail[1],
            data_start=cached_tail[0],
            media_type=media_type,
            start=start,
            end=end,
            total=total,
            ranged=ranged or bool(request.headers.get("range")),
            headers=headers,
        )
    if cached_head and start < len(cached_head[0]):
        media_type = cached_head[1] or _PREVIEW_MEDIA_TYPES.get(ext) or "video/mp4"
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Accept-Ranges": "bytes",
            "Cache-Control": "private, max-age=600",
            "Content-Disposition": f"inline; filename=\"download\"; filename*=UTF-8''{quote(filename)}",
            "Content-Type": media_type,
        }
        return _stream_video_head_then_tail(
            fs_id=fs_id,
            dlink=dlink,
            head=cached_head[0],
            media_type=media_type,
            start=start,
            end=end,
            total=total,
            ranged=ranged or bool(request.headers.get("range")),
            headers=headers,
        )
    remote = baidu.open_dlink(dlink, request.headers.get("range"))
    headers = {"X-Content-Type-Options": "nosniff", "Accept-Ranges": "bytes"}
    for key in ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges"):
        if remote.headers.get(key):
            headers[key] = remote.headers[key]
    raw_ct = (remote.headers.get("Content-Type") or "application/octet-stream").split(";", 1)[0].strip().lower()
    media_type = remote.headers.get("Content-Type") or "application/octet-stream"
    disposition = "attachment" if download else "inline"
    if not download:
        if raw_ct in _UNSAFE_INLINE_TYPES or ext in _UNSAFE_INLINE_EXTS:
            disposition = "attachment"
            media_type = "application/octet-stream"
            headers["Content-Type"] = media_type
        elif ext in _PLAIN_TEXT_PREVIEW_EXTS:
            media_type = "text/plain; charset=utf-8"
            headers["Content-Type"] = media_type
        elif ext in _PREVIEW_MEDIA_TYPES and (
            raw_ct in {"", "application/octet-stream", "binary/octet-stream"} or ext in _VIDEO_PREVIEW_EXTS
        ):
            media_type = _PREVIEW_MEDIA_TYPES[ext]
            headers["Content-Type"] = media_type
    headers["Accept-Ranges"] = "bytes"
    if not download:
        headers["Cache-Control"] = "private, max-age=600"
    headers["Content-Disposition"] = f"{disposition}; filename=\"download\"; filename*=UTF-8''{quote(filename)}"
    head_buf = bytearray()
    tail_buf = bytearray()
    range_header = request.headers.get("range") or ""
    cache_head = is_video and (not range_header or range_header.startswith("bytes=0-"))
    cache_tail = is_video and total > 0 and end >= total - 1 and start >= max(0, total - _VIDEO_HEAD_LIMIT)

    def remember_head(chunk: bytes) -> None:
        if cache_head and len(head_buf) < _VIDEO_HEAD_LIMIT:
            need = _VIDEO_HEAD_LIMIT - len(head_buf)
            head_buf.extend(chunk[:need])
            if len(head_buf) >= _VIDEO_HEAD_LIMIT:
                _video_head_store(fs_id, bytes(head_buf), media_type)
        if cache_tail:
            tail_buf.extend(chunk)
            if len(tail_buf) > _VIDEO_HEAD_LIMIT:
                del tail_buf[:-_VIDEO_HEAD_LIMIT]

    response = _stream_remote(
        remote,
        media_type,
        headers,
        remote.status_code,
        on_chunk=remember_head if (cache_head or cache_tail) else None,
    )
    if cache_head or cache_tail:
        original_cleanup = response._cleanup

        def cleanup_and_store() -> None:
            original_cleanup()
            if head_buf:
                _video_head_store(fs_id, bytes(head_buf), media_type)
            if tail_buf:
                _video_tail_store(fs_id, start, bytes(tail_buf), media_type)

        response._cleanup = cleanup_and_store
    return response


@app.get("/api/download")
def api_download(fs_id: int, request: Request):
    try:
        library.log_op("file", "download", "", f"fs_id={fs_id}")
        return _stream_remote_file(fs_id, request, download=True)
    except baidu.BaiduError as exc:
        library.log_op("file", "download_fail", "", f"fs_id={fs_id} error={exc}")
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/preview/file")
def api_preview_file(fs_id: int, request: Request, prefetch: int = 0):
    try:
        library.log_op("file", "preview_prefetch" if prefetch else "preview", "", f"fs_id={fs_id}")
        return _stream_remote_file(fs_id, request, download=False)
    except baidu.BaiduError as exc:
        library.log_op("file", "preview_fail", "", f"fs_id={fs_id} error={exc}")
        raise HTTPException(400, str(exc)) from exc


@app.get("/api/sync/status")
def api_sync_status() -> dict[str, Any]:
    return syncer.status()


@app.post("/api/sync/now")
def api_sync_now() -> dict[str, Any]:
    cfg = config.load()
    if cfg.get("demo") or not cfg.get("access_token"):
        raise HTTPException(400, "请先完成真实授权并完成首次扫描")
    library.log_op("sync", "manual", "/", "手动触发增量更新")
    return syncer.run_once()


@app.post("/api/sync/dir")
def api_sync_dir(body: SyncDirIn) -> dict[str, Any]:
    cfg = config.load()
    if cfg.get("demo") or not cfg.get("access_token"):
        raise HTTPException(400, "请先完成真实授权并完成首次扫描")
    target = db.normalize_dir_path(body.path or "/")
    library.log_op("sync", "dir", target, f"recursive={int(bool(body.recursive))}")
    try:
        return syncer.sync_dir(target, recursive=bool(body.recursive))
    except baidu.BaiduError as exc:
        raise HTTPException(400, f"目录刷新失败: {exc}") from exc


@app.get("/api/sync/dir-status")
def api_sync_dir_status(path: str = "/") -> dict[str, Any]:
    return syncer.dir_check_status(path or "/")


def _require_remote() -> None:
    cfg = config.load()
    if cfg.get("demo") or not cfg.get("access_token"):
        raise HTTPException(400, "请先完成真实授权")


def _refresh_parent(path: str) -> None:
    parent = db.parent_of(path) or "/"
    try:
        start = 0
        while True:
            data = baidu.list_dir(parent, start=start, limit=1000)
            items = data.get("list") or []
            from .normalize import normalize_item
            entries = [normalize_item(x) for x in items]
            db.upsert_entries([x for x in entries if x])
            if len(items) < 1000:
                break
            start += len(items)
        db.rebuild_dir_stats()
        analyzer.rebuild_analysis_cache()
    except baidu.BaiduError:
        pass


@app.get("/api/favorites")
def api_favorites() -> dict[str, Any]:
    return {"items": library.list_favorites()}


@app.post("/api/favorites/toggle")
def api_favorite_toggle(body: FavoriteIn) -> dict[str, Any]:
    name = body.name or db.name_of(body.path)
    return library.toggle_favorite(body.path, name, body.isdir)


@app.get("/api/recents")
def api_recents() -> dict[str, Any]:
    return {"items": library.list_recents()}


@app.post("/api/recents")
def api_recent_touch(body: RecentIn) -> dict[str, Any]:
    library.touch_recent(body.path, body.name or db.name_of(body.path), body.isdir)
    return {"ok": True}


@app.post("/api/recents/delete")
def api_recent_delete(body: RecentIn) -> dict[str, Any]:
    library.delete_recent(body.path)
    return {"ok": True}


@app.post("/api/recents/clear")
def api_recents_clear() -> dict[str, Any]:
    removed = library.clear_recents()
    return {"ok": True, "removed": removed}


@app.post("/api/files/move")
def api_files_move(body: PathsIn) -> dict[str, Any]:
    _require_remote()
    dest = body.dest or "/"
    paths = [p for p in body.paths if p and p != "/"]
    if not paths:
        raise HTTPException(400, "未选择文件")
    filelist = [{"path": p, "dest": dest, "newname": db.name_of(p)} for p in paths]
    try:
        remote = baidu.filemanager("move", filelist)
    except baidu.BaiduError as exc:
        raise HTTPException(400, f"移动失败: {exc}") from exc
    for path in paths:
        new_path = dest.rstrip("/") + "/" + db.name_of(path) if dest != "/" else "/" + db.name_of(path)
        db.rewrite_path(path, new_path)
        library.log_op("file", "move", path, f"-> {new_path}")
    return {"ok": True, "remote": remote}


@app.post("/api/files/rename")
def api_files_rename(body: PathsIn) -> dict[str, Any]:
    _require_remote()
    paths = [p for p in body.paths if p and p != "/"]
    if not paths:
        raise HTTPException(400, "未选择文件")
    filelist = []
    mapping = []
    for path in paths:
        old = db.name_of(path)
        if body.newname and len(paths) == 1:
            newname = body.newname
        else:
            newname = f"{body.prefix}{old}{body.suffix}"
        if not newname or newname == old:
            continue
        filelist.append({"path": path, "newname": newname})
        parent = db.parent_of(path)
        new_path = f"{parent.rstrip('/')}/{newname}" if parent != "/" else f"/{newname}"
        mapping.append((path, new_path, newname))
    if not filelist:
        raise HTTPException(400, "没有可重命名的项目")
    try:
        remote = baidu.filemanager("rename", filelist)
    except baidu.BaiduError as exc:
        raise HTTPException(400, f"重命名失败: {exc}") from exc
    for old, new, _name in mapping:
        db.rewrite_path(old, new)
        library.log_op("file", "rename", old, f"-> {new}")
    return {"ok": True, "remote": remote}


@app.get("/api/photos")
def api_photos(group: str = "date", offset: int = 0, limit: int = 100, path: str = "/", taken: int = 0) -> dict[str, Any]:
    data = library.list_photos(group=group, offset=offset, limit=max(1, min(limit, 300)), path=path or "/")
    if taken and not config.load().get("demo"):
        ids = [int(x["fs_id"]) for x in data["items"] if x.get("fs_id")]
        pairs = []
        for i in range(0, len(ids), 100):
            try:
                for meta in baidu.filemetas(ids[i : i + 100], dlink=0, thumb=0):
                    taken_at = int(meta.get("date_taken") or 0)
                    if taken_at:
                        pairs.append((int(meta["fs_id"]), taken_at))
            except baidu.BaiduError:
                break
        library.save_photo_dates(pairs)
        data = library.list_photos(group=group, offset=offset, limit=max(1, min(limit, 300)), path=path or "/")
    return data


@app.get("/api/recycle")
def api_recycle(start: int = 0, limit: int = 100) -> dict[str, Any]:
    _require_remote()
    try:
        data = baidu.recycle_list(start=start, limit=limit)
    except baidu.BaiduError as exc:
        raise HTTPException(400, f"读取回收站失败: {exc}") from exc
    items = []
    for raw in data.get("list") or []:
        path = raw.get("path") or ""
        items.append(
            {
                "fs_id": raw.get("fs_id"),
                "path": path,
                "name": db.name_of(path) if path else "",
                "isdir": int(raw.get("isdir") or 0),
                "size": int(raw.get("size") or 0),
                "mtime": int(raw.get("mtime") or 0),
            }
        )
    return {"items": items, "start": start, "limit": limit}


@app.post("/api/recycle/restore")
def api_recycle_restore(body: RecycleIn) -> dict[str, Any]:
    _require_remote()
    if not body.fs_ids:
        raise HTTPException(400, "未选择回收站文件")
    try:
        remote = baidu.recycle_restore(body.fs_ids)
    except baidu.BaiduError as exc:
        raise HTTPException(400, f"恢复失败: {exc}") from exc
    library.log_op("recycle", "restore", "", f"fs_ids={body.fs_ids}")
    try:
        syncer.run_once()
    except Exception as exc:
        applog.error("recycle.restore_sync_fail", exc)
    return {"ok": True, "remote": remote}


@app.post("/api/client-log")
def api_client_log(body: ClientLogIn, request: Request) -> dict[str, Any]:
    ip = _client_ip(request)
    events = body.events[:50]
    for item in events:
        if not isinstance(item, dict):
            continue
        event = str(item.get("event") or "event")[:80]
        payload = {k: v for k, v in item.items() if k != "event"}
        applog.client(event, ip=ip, detail=payload)
    return {"ok": True, "accepted": len(events)}


@app.get("/api/logs")
def api_logs(limit: int = 500, kind: str = "") -> dict[str, Any]:
    return {"items": library.list_logs(limit=max(1, min(limit, 500)), kind=kind)}


@app.get("/api/sys-logs")
def api_sys_logs(limit: int = 500, action: str = "") -> dict[str, Any]:
    if action not in {"", "start", "done", "upsert", "remove", "error", "skip"}:
        raise HTTPException(400, "系统日志类型无效")
    return {"items": library.list_sys_logs(limit=max(1, min(limit, 500)), action=action)}


@app.get("/api/api-logs")
def api_api_logs(
    limit: int = 200,
    source: str = "",
    q: str = "",
    status: str = "",
    min_ms: float = 0,
) -> dict[str, Any]:
    if source not in {"", "local", "baidu"}:
        raise HTTPException(400, "日志来源无效")
    if status not in {"", "ok", "fail"}:
        raise HTTPException(400, "状态筛选无效")
    return applog.list_api_logs(
        limit=max(1, min(limit, 500)),
        source=source,
        query=q,
        status=status,
        min_ms=max(0, float(min_ms or 0)),
    )


@app.get("/")
def index(request: Request):
    mode = _access_mode()
    if mode == "locked":
        return HTMLResponse(render_page_html("locked.html"))
    if mode == "setup":
        return HTMLResponse(render_page_html("setup.html"))
    if not _authed(request):
        return HTMLResponse(render_page_html("login.html"))
    return HTMLResponse(render_index_html())


@app.get("/static/index.html")
def static_index() -> HTMLResponse:
    return HTMLResponse(render_index_html())


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def _listen_socket(port: int = 8765):
    import socket

    try:
        sock = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        sock.bind(("::", port))
    except OSError:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", port))
    sock.listen(2048)
    sock.set_inheritable(True)
    return sock


def run() -> None:
    import uvicorn

    applog.setup()
    listen_sock = _listen_socket(8765)
    uvicorn.run(
        "app.main:app",
        fd=listen_sock.fileno(),
        reload=False,
        log_config={
            "version": 1,
            "disable_existing_loggers": False,
            "formatters": {
                "default": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
                "access": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
            },
            "handlers": {
                "default": {"class": "logging.StreamHandler", "formatter": "default"},
                "access": {"class": "logging.StreamHandler", "formatter": "access"},
            },
            "loggers": {
                "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
                "uvicorn.error": {"handlers": ["default"], "level": "INFO", "propagate": False},
                "uvicorn.access": {"handlers": ["access"], "level": "INFO", "propagate": False},
            },
        },
    )


if __name__ == "__main__":
    run()

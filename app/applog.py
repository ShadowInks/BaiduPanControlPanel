from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import traceback
import uuid
from contextvars import ContextVar
from datetime import datetime
from logging.handlers import RotatingFileHandler
from typing import Any
from urllib.parse import parse_qsl, urlencode

from .paths import DATA_DIR

LOG_DIR = DATA_DIR / "logs"
JSONL_PATH = LOG_DIR / "pan.jsonl"
TEXT_PATH = LOG_DIR / "app.log"

request_id_var: ContextVar[str] = ContextVar("request_id", default="")
client_ip_var: ContextVar[str] = ContextVar("client_ip", default="")
job_id_var: ContextVar[str] = ContextVar("job_id", default="")
baidu_stats_var: ContextVar[list[dict[str, Any]] | None] = ContextVar("baidu_stats", default=None)

_SECRET_KEYS = {
    "password",
    "site_password",
    "app_secret",
    "client_secret",
    "access_token",
    "refresh_token",
    "token",
    "code",
    "device_code",
    "raw",
    "authorization",
    "cookie",
    "set-cookie",
    "pan_session",
    "session_secret",
}
_SECRET_QUERY_RE = re.compile(
    r"([?&](?:access_token|client_secret|refresh_token|code|password)=)([^&\s'\"]+)",
    re.IGNORECASE,
)
_MAX_STR = 2000
_MAX_LIST = 30
_MAX_DEPTH = 6
_MAX_JSON = 64 * 1024
_setup_lock = threading.Lock()
_write_lock = threading.Lock()
_ready = False
_logger = logging.getLogger("pan")


def setup() -> None:
    global _ready
    with _setup_lock:
        if _ready:
            return
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(LOG_DIR, 0o700)
        except OSError:
            pass
        _logger.setLevel(logging.INFO)
        _logger.propagate = False
        if not _logger.handlers:
            handler = RotatingFileHandler(
                TEXT_PATH,
                maxBytes=32 * 1024 * 1024,
                backupCount=20,
                encoding="utf-8",
            )
            handler.setFormatter(logging.Formatter("%(message)s"))
            _logger.addHandler(handler)
        for path in (JSONL_PATH, TEXT_PATH):
            if path.exists():
                try:
                    os.chmod(path, 0o600)
                except OSError:
                    pass
        _ready = True


def request_id() -> str:
    return request_id_var.get() or ""


def client_ip() -> str:
    return client_ip_var.get() or ""


def job_id() -> str:
    return job_id_var.get() or ""


def redact_text(text: str) -> str:
    return _SECRET_QUERY_RE.sub(r"\1***", text or "")


def redact(value: Any, depth: int = 0) -> Any:
    if depth > _MAX_DEPTH:
        return "…"
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            name = str(key)
            if name.lower() in _SECRET_KEYS or name.lower().endswith("_token") or name.lower().endswith("_secret"):
                out[name] = "***" if item else ""
            else:
                out[name] = redact(item, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        items = [redact(item, depth + 1) for item in list(value)[:_MAX_LIST]]
        if len(value) > _MAX_LIST:
            items.append({"_truncated": len(value) - _MAX_LIST, "_total": len(value)})
        return items
    if isinstance(value, bytes):
        return {"_bytes": len(value)}
    if isinstance(value, str):
        text = redact_text(value)
        if len(text) > _MAX_STR:
            return text[:_MAX_STR] + f"…(+{len(text) - _MAX_STR})"
        return text
    return value


def summarize_payload(raw: bytes | str | None, content_type: str = "") -> Any:
    if raw is None:
        return None
    if isinstance(raw, str):
        data = raw.encode("utf-8", errors="replace")
        text = raw
    else:
        data = raw
        text = ""
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if not data:
        return None
    if ctype in {"application/json", "text/json"} or (data[:1] in {b"{", b"["}):
        try:
            parsed = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            parsed = None
        if parsed is not None:
            summary = redact(parsed)
            encoded = json.dumps(summary, ensure_ascii=False, default=str)
            if len(encoded) > _MAX_JSON:
                return {
                    "_truncated": True,
                    "_bytes": len(data),
                    "_preview": encoded[:_MAX_JSON],
                }
            return summary
    if ctype.startswith("text/") or ctype in {"application/javascript", "application/x-www-form-urlencoded"}:
        if not text:
            text = data.decode("utf-8", errors="replace")
        return redact_text(text[:_MAX_STR] + (f"…(+{len(text) - _MAX_STR})" if len(text) > _MAX_STR else ""))
    return {"_binary": True, "_bytes": len(data), "content_type": ctype or "application/octet-stream"}


def parse_body(raw: bytes, content_type: str = "") -> Any:
    if not raw:
        return None
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if ctype == "application/x-www-form-urlencoded":
        try:
            pairs = parse_qsl(raw.decode("utf-8"), keep_blank_values=True)
            return redact(dict(pairs))
        except UnicodeDecodeError:
            return {"_bytes": len(raw)}
    return summarize_payload(raw, content_type or "application/json")


def query_dict(query: str) -> dict[str, Any]:
    if not query:
        return {}
    try:
        return redact(dict(parse_qsl(query, keep_blank_values=True)))
    except Exception:
        return {"_raw": redact_text(query)}


def headers_dict(headers: list[tuple[bytes, bytes]] | dict[str, str]) -> dict[str, str]:
    items: list[tuple[str, str]]
    if isinstance(headers, dict):
        items = [(str(k), str(v)) for k, v in headers.items()]
    else:
        items = [(k.decode("latin1"), v.decode("latin1")) for k, v in headers]
    out = {}
    for key, value in items:
        low = key.lower()
        if low in _SECRET_KEYS or low in {"cookie", "set-cookie", "authorization"}:
            out[low] = "***" if value else ""
        else:
            out[low] = redact_text(value)[:500]
    return out


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


_RECORD_KEYS = {"ts", "level", "category", "event", "request_id", "ip", "job_id"}


def emit(category: str, event: str, /, *, level: str = "info", **fields: Any) -> None:
    setup()
    record = {
        "ts": _now(),
        "level": level,
        "category": category,
        "event": event,
        "request_id": fields.pop("request_id", None) or request_id(),
        "ip": fields.pop("ip", None) or client_ip(),
        "job_id": fields.pop("job_id", None) or job_id(),
    }
    safe_fields: dict[str, Any] = {}
    for key, value in fields.items():
        safe_fields[f"field_{key}" if key in _RECORD_KEYS else key] = value
    record.update(redact(safe_fields))
    line = json.dumps(record, ensure_ascii=False, default=str)
    text = (
        f"{record['ts']} {level.upper()} [{category}] {event}"
        f" rid={record['request_id'] or '-'} ip={record['ip'] or '-'}"
        f" {json.dumps({k: v for k, v in record.items() if k not in {'ts', 'level', 'category', 'event', 'request_id', 'ip'}}, ensure_ascii=False, default=str)}"
    )
    with _write_lock:
        try:
            with JSONL_PATH.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            _rotate_jsonl()
        except OSError:
            pass
        log_fn = getattr(_logger, level if level in {"debug", "info", "warning", "error"} else "info")
        log_fn(text)
        try:
            os.chmod(JSONL_PATH, 0o600)
            os.chmod(TEXT_PATH, 0o600)
        except OSError:
            pass


def _rotate_jsonl() -> None:
    try:
        if JSONL_PATH.stat().st_size < 32 * 1024 * 1024:
            return
    except OSError:
        return
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    rotated = LOG_DIR / f"pan.{stamp}.jsonl"
    try:
        JSONL_PATH.replace(rotated)
        os.chmod(rotated, 0o600)
    except OSError:
        pass
    backups = sorted(LOG_DIR.glob("pan.*.jsonl"), reverse=True)
    for old in backups[20:]:
        try:
            old.unlink()
        except OSError:
            pass


def access(**fields: Any) -> None:
    emit("access", fields.pop("event", "http"), **fields)


def api_log_enabled() -> bool:
    try:
        from . import config

        return bool(config.load().get("api_log_enabled", True))
    except Exception:
        return True


def baidu(event: str = "request", **fields: Any) -> None:
    stats = baidu_stats_var.get()
    if stats is not None:
        stats.append(
            {
                "event": event,
                "api": fields.get("api") or fields.get("url") or "",
                "duration_ms": fields.get("duration_ms"),
                "errno": fields.get("errno"),
                "ok": fields.get("ok"),
            }
        )
    if not api_log_enabled():
        return
    level = "error" if fields.get("ok") is False else "info"
    emit("baidu", event, level=level, **fields)


def op(kind: str, action: str, **fields: Any) -> None:
    emit("op", f"{kind}.{action}", kind=kind, action=action, **fields)


def sys(kind: str, action: str, **fields: Any) -> None:
    emit("sys", f"{kind}.{action}", kind=kind, action=action, **fields)


def app(event: str, level: str = "info", **fields: Any) -> None:
    emit("app", event, level=level, **fields)


def client(event: str, **fields: Any) -> None:
    emit("client", event, **fields)


def error(event: str, exc: BaseException | None = None, **fields: Any) -> None:
    if exc is not None:
        fields["error"] = str(exc)
        fields["traceback"] = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    emit("app", event, level="error", **fields)


def baidu_request_summary() -> dict[str, Any]:
    stats = baidu_stats_var.get() or []
    total = 0.0
    for item in stats:
        try:
            total += float(item.get("duration_ms") or 0)
        except (TypeError, ValueError):
            pass
    return {
        "baidu_calls": len(stats),
        "baidu_ms": round(total, 2),
        "baidu": stats[:50],
    }


def safe_url(url: str, params: dict[str, Any] | None = None) -> str:
    clean = redact_text(url or "")
    if not params:
        return clean
    query = urlencode({k: ("***" if str(k).lower() in _SECRET_KEYS else v) for k, v in params.items()}, doseq=True)
    sep = "&" if "?" in clean else "?"
    return redact_text(f"{clean}{sep}{query}")


class Timer:
    def __init__(self) -> None:
        self.started = time.perf_counter()

    def ms(self) -> float:
        return round((time.perf_counter() - self.started) * 1000, 2)


_SKIP_RESPONSE_PREFIXES = ("/static/",)
_JSON_TYPES = {"application/json", "text/json", "application/problem+json"}
_TEXT_TYPES = {"text/plain", "text/csv", "application/javascript", "text/javascript"}


class AccessLogMiddleware:
    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        setup()
        rid = uuid.uuid4().hex[:16]
        client = scope.get("client") or ("unknown", 0)
        ip = client[0] if client else "unknown"
        rid_token = request_id_var.set(rid)
        ip_token = client_ip_var.set(ip)
        stats_token = baidu_stats_var.set([])
        timer = Timer()
        method = scope.get("method") or ""
        path = scope.get("path") or ""
        query = (scope.get("query_string") or b"").decode("latin1")
        req_headers_raw = scope.get("headers") or []
        req_headers = headers_dict(req_headers_raw)
        req_ctype = req_headers.get("content-type", "")
        body_chunks: list[bytes] = []
        body_bytes = 0

        async def receive_wrapper() -> dict[str, Any]:
            nonlocal body_bytes
            message = await receive()
            if message.get("type") == "http.request":
                chunk = message.get("body") or b""
                body_bytes += len(chunk)
                if sum(len(x) for x in body_chunks) < 256 * 1024:
                    body_chunks.append(chunk)
            return message

        status = 0
        resp_headers: dict[str, str] = {}
        resp_chunks: list[bytes] = []
        resp_bytes = 0
        capture_resp = True
        failed: BaseException | None = None

        async def send_wrapper(message: dict[str, Any]) -> None:
            nonlocal status, resp_headers, resp_bytes, capture_resp
            if message.get("type") == "http.response.start":
                status = int(message.get("status") or 0)
                raw_headers = list(message.get("headers") or [])
                raw_headers.append((b"x-request-id", rid.encode("ascii")))
                message = {**message, "headers": raw_headers}
                resp_headers = headers_dict(raw_headers)
                ctype = resp_headers.get("content-type", "")
                capture_resp = _should_capture_response(path, ctype)
            elif message.get("type") == "http.response.body":
                chunk = message.get("body") or b""
                resp_bytes += len(chunk)
                if capture_resp and sum(len(x) for x in resp_chunks) < _MAX_JSON:
                    resp_chunks.append(chunk)
            await send(message)

        try:
            await self.app(scope, receive_wrapper, send_wrapper)
        except Exception as exc:
            failed = exc
            error("http.unhandled", exc, method=method, path=path, query=query_dict(query))
            raise
        finally:
            duration_ms = timer.ms()
            req_body = b"".join(body_chunks)
            resp_body = b"".join(resp_chunks)
            level = "error" if failed or status >= 500 else ("warning" if status >= 400 else "info")
            if api_log_enabled() and path != "/api/api-logs":
                emit(
                    "access",
                    "http",
                    level=level,
                    request_id=rid,
                    ip=ip,
                    method=method,
                    path=path,
                    query=query_dict(query),
                    request_headers=req_headers,
                    request_body=parse_body(req_body, req_ctype) if req_body else None,
                    request_bytes=body_bytes,
                    status=status,
                    response_headers=resp_headers,
                    response_body=summarize_payload(resp_body, resp_headers.get("content-type", "")) if capture_resp else {
                        "_captured": False,
                        "_bytes": resp_bytes,
                        "content_type": resp_headers.get("content-type", ""),
                    },
                    response_bytes=resp_bytes,
                    duration_ms=duration_ms,
                    error=str(failed) if failed else "",
                    **baidu_request_summary(),
                )
            baidu_stats_var.reset(stats_token)
            client_ip_var.reset(ip_token)
            request_id_var.reset(rid_token)


def _should_capture_response(path: str, content_type: str) -> bool:
    if path.startswith(_SKIP_RESPONSE_PREFIXES):
        return False
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    if not ctype:
        return True
    if ctype in {"text/html", "application/xhtml+xml"}:
        return False
    if ctype in _JSON_TYPES or ctype in _TEXT_TYPES or ctype.startswith("text/"):
        return True
    if ctype in {"application/octet-stream"} and path.startswith("/api/"):
        return False
    return False


def _iter_jsonl_reverse(path) -> Any:
    if not path.exists():
        return
    with path.open("rb") as fh:
        fh.seek(0, 2)
        pos = fh.tell()
        buf = b""
        while pos > 0:
            read_size = min(65536, pos)
            pos -= read_size
            fh.seek(pos)
            buf = fh.read(read_size) + buf
            lines = buf.split(b"\n")
            buf = lines[0]
            for line in reversed(lines[1:]):
                if line.strip():
                    yield line
        if buf.strip():
            yield buf


def _api_log_match(row: dict[str, Any], source: str, query: str, status: str, min_ms: float) -> bool:
    category = row.get("category")
    if category not in {"access", "baidu"}:
        return False
    path = str(row.get("path") or "")
    if category == "access" and (path.startswith("/static/") or path in {"/", "/api/api-logs"}):
        return False
    if source == "local" and category != "access":
        return False
    if source == "baidu" and category != "baidu":
        return False
    duration = float(row.get("duration_ms") or 0)
    if duration < min_ms:
        return False
    ok = True
    if category == "access":
        code = int(row.get("status") or 0)
        ok = 200 <= code < 400
    else:
        ok = row.get("ok") is not False and int(row.get("errno") or 0) == 0
    if status == "ok" and not ok:
        return False
    if status == "fail" and ok:
        return False
    if query:
        blob = " ".join(
            str(row.get(key) or "")
            for key in ("path", "api", "url", "method", "request_id", "event")
        ).lower()
        if query.lower() not in blob:
            return False
    return True


def _api_log_item(row: dict[str, Any]) -> dict[str, Any]:
    category = row.get("category")
    if category == "baidu":
        return {
            "id": f"{row.get('ts')}-{row.get('request_id')}-{row.get('api')}",
            "ts": row.get("ts") or "",
            "source": "baidu",
            "method": row.get("method") or "GET",
            "name": row.get("api") or row.get("url") or "",
            "status": row.get("http_status") or row.get("errno") or "",
            "ok": row.get("ok") is not False and int(row.get("errno") or 0) == 0,
            "duration_ms": row.get("duration_ms") or 0,
            "wait_ms": row.get("wait_ms") or 0,
            "request_id": row.get("request_id") or "",
            "bytes": 0,
            "request": {
                "url": row.get("url") or "",
                "params": row.get("params") or {},
                "json": row.get("json") or {},
                "form": row.get("form") or {},
            },
            "response": row.get("payload") or row.get("response") or {"error": row.get("error") or ""},
            "error": row.get("error") or "",
        }
    code = int(row.get("status") or 0)
    return {
        "id": f"{row.get('ts')}-{row.get('request_id')}-{row.get('path')}",
        "ts": row.get("ts") or "",
        "source": "local",
        "method": row.get("method") or "",
        "name": row.get("path") or "",
        "status": code,
        "ok": 200 <= code < 400,
        "duration_ms": row.get("duration_ms") or 0,
        "wait_ms": 0,
        "request_id": row.get("request_id") or "",
        "bytes": row.get("response_bytes") or 0,
        "baidu_calls": row.get("baidu_calls") or 0,
        "baidu_ms": row.get("baidu_ms") or 0,
        "request": {
            "query": row.get("query") or {},
            "body": row.get("request_body"),
            "headers": row.get("request_headers") or {},
        },
        "response": row.get("response_body"),
        "error": row.get("error") or "",
    }


def list_api_logs(
    limit: int = 200,
    source: str = "",
    query: str = "",
    status: str = "",
    min_ms: float = 0,
) -> dict[str, Any]:
    setup()
    items: list[dict[str, Any]] = []
    scanned = 0
    for raw in _iter_jsonl_reverse(JSONL_PATH):
        scanned += 1
        if scanned > 20000:
            break
        try:
            row = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(row, dict) or not _api_log_match(row, source, query, status, min_ms):
            continue
        items.append(_api_log_item(row))
        if len(items) >= limit:
            break
    durations = [float(item.get("duration_ms") or 0) for item in items]
    fails = sum(1 for item in items if not item.get("ok"))
    slowest = max(items, key=lambda item: float(item.get("duration_ms") or 0), default=None)
    return {
        "enabled": api_log_enabled(),
        "items": items,
        "summary": {
            "count": len(items),
            "fail": fails,
            "avg_ms": round(sum(durations) / len(durations), 1) if durations else 0,
            "max_ms": round(max(durations), 1) if durations else 0,
            "slowest": (slowest or {}).get("name") or "",
        },
    }

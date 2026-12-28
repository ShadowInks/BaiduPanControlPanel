import json
from pathlib import Path

from fastapi.testclient import TestClient

from app import applog, db
from app.main import app
from app.paths import DATA_DIR


def _unlock(client: TestClient) -> None:
    setup = client.post("/api/setup", json={"password": "password1", "app_key": "demo-key", "app_secret": "demo-secret"})
    if setup.status_code == 200:
        return
    login = client.post("/api/login", json={"password": "password1"})
    assert login.status_code == 200, setup.text


def _read_jsonl() -> list[dict]:
    path = Path(DATA_DIR) / "logs" / "pan.jsonl"
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def test_redact_hides_secrets():
    payload = applog.redact(
        {
            "password": "secret-pass",
            "access_token": "tok-123",
            "app_secret": "abc",
            "nested": {"refresh_token": "rrr", "path": "/电影"},
            "raw": "https://x/?access_token=zzz",
        }
    )
    dumped = json.dumps(payload, ensure_ascii=False)
    assert "secret-pass" not in dumped
    assert "tok-123" not in dumped
    assert "abc" not in dumped
    assert "rrr" not in dumped
    assert "zzz" not in dumped
    assert payload["nested"]["path"] == "/电影"
    assert "access_token=***" in applog.redact_text("https://pan.baidu.com/api?access_token=secret123")


def test_access_log_records_request_response_and_duration():
    db.init()
    client = TestClient(app)
    _unlock(client)
    before = len(_read_jsonl())
    resp = client.post("/api/demo")
    assert resp.status_code == 200
    assert resp.headers.get("x-request-id")
    browse = client.get("/api/browse", params={"path": "/"})
    assert browse.status_code == 200
    rows = _read_jsonl()[before:]
    access = [row for row in rows if row.get("category") == "access" and row.get("path") == "/api/browse"]
    assert access
    item = access[-1]
    assert item["method"] == "GET"
    assert item["status"] == 200
    assert item["duration_ms"] >= 0
    assert item["query"]["path"] == "/"
    assert item["response_body"]["total"] >= 0
    assert "items" in item["response_body"]
    ops = [row for row in rows if row.get("category") == "op" and row.get("kind") == "browse"]
    assert ops


def test_login_password_is_not_written_to_logs():
    client = TestClient(app)
    _unlock(client)
    client.cookies.clear()
    denied = client.post("/api/login", json={"password": "wrong-password-xyz"})
    assert denied.status_code == 401
    text = (Path(DATA_DIR) / "logs" / "pan.jsonl").read_text(encoding="utf-8")
    assert "wrong-password-xyz" not in text
    assert "password1" not in text
    rows = _read_jsonl()
    login_access = [row for row in rows if row.get("category") == "access" and row.get("path") == "/api/login"]
    assert login_access
    body = login_access[-1].get("request_body") or {}
    assert body.get("password") == "***"


def test_api_logs_page_reads_request_response_and_duration():
    client = TestClient(app)
    _unlock(client)
    browse = client.get("/api/browse", params={"path": "/"})
    assert browse.status_code == 200
    data = client.get("/api/api-logs", params={"source": "local", "q": "/api/browse"}).json()
    assert data["enabled"] is True
    assert data["items"]
    item = data["items"][0]
    assert item["name"] == "/api/browse"
    assert item["duration_ms"] >= 0
    assert item["request"]["query"]["path"] == "/"
    assert "items" in (item["response"] or {})
    assert data["summary"]["count"] >= 1


def test_api_log_switch_stops_new_access_records():
    from app import config

    client = TestClient(app)
    _unlock(client)
    config.update(api_log_enabled=False)
    before = len(_read_jsonl())
    resp = client.get("/api/browse", params={"path": "/电影"})
    assert resp.status_code == 200
    after = _read_jsonl()[before:]
    assert not any(row.get("category") == "access" and row.get("path") == "/api/browse" for row in after)
    config.update(api_log_enabled=True)


def test_app_log_accepts_category_field_without_crashing():
    applog.setup()
    before = len(_read_jsonl())
    applog.app("sync.page", category="1", start=0, count=3, duration_ms=1.2)
    applog.app("scan.page", strategy="category", file_category="3", start=0, count=2)
    rows = _read_jsonl()[before:]
    sync = [row for row in rows if row.get("event") == "sync.page"][-1]
    scan = [row for row in rows if row.get("event") == "scan.page"][-1]
    assert sync["category"] == "app"
    assert sync["field_category"] == "1"
    assert sync["count"] == 3
    assert scan["category"] == "app"
    assert scan["file_category"] == "3"


def test_auto_sync_logs_stay_out_of_operation_log():
    from app import library

    db.init()
    library.log_op("sync", "manual", "/", "手动触发增量更新")
    library.log_op("file", "preview", "", "fs_id=1")
    library.log_sys("sync", "done", "/", "更新 2，清理 0")
    db.connect().execute(
        "INSERT INTO oplog(ts, kind, action, path, detail) VALUES(?,?,?,?,?)",
        (1, "sync", "done", "/", "更新 0，清理 0"),
    )
    db.connect().commit()

    client = TestClient(app)
    _unlock(client)
    ops = client.get("/api/logs", params={"limit": 50}).json()["items"]
    assert any(item.get("kind") == "sync" and item.get("action") == "manual" for item in ops)
    assert not any(item.get("kind") == "sync" and item.get("action") != "manual" for item in ops)
    sys_items = client.get("/api/sys-logs", params={"limit": 50}).json()["items"]
    assert any(item.get("action") == "done" and "更新 2" in (item.get("detail") or "") for item in sys_items)
    assert any(item.get("action") == "done" and "更新 0" in (item.get("detail") or "") for item in sys_items)
    filtered = client.get("/api/logs", params={"kind": "sync"}).json()["items"]
    assert filtered
    assert all(item.get("action") == "manual" for item in filtered)


def test_client_log_accepts_frontend_events():
    client = TestClient(app)
    _unlock(client)
    resp = client.post(
        "/api/client-log",
        json={"events": [{"event": "click", "id": "btnScan", "text": "开始扫描"}]},
    )
    assert resp.status_code == 200
    rows = _read_jsonl()
    assert any(row.get("category") == "client" and row.get("event") == "click" for row in rows)

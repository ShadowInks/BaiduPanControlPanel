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

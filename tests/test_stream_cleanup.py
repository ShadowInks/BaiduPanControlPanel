import socket
import threading
import time
from http.client import HTTPConnection

import pytest
import uvicorn
from fastapi.testclient import TestClient

from app import baidu, config, preview
from app.main import app


def _unlock(client: TestClient) -> None:
    setup = client.post("/api/setup", json={"password": "password1", "app_key": "demo-key", "app_secret": "demo-secret"})
    if setup.status_code == 200:
        return
    login = client.post("/api/login", json={"password": "password1"})
    assert login.status_code == 200, setup.text


class _FakeRemote:
    def __init__(self) -> None:
        self.status_code = 206
        self.headers = {"Content-Type": "video/mp4", "Content-Length": "1000000"}
        self.closed = False

    def iter_content(self, size: int):
        for _ in range(200):
            if self.closed:
                break
            time.sleep(0.02)
            yield b"x" * size

    def close(self) -> None:
        self.closed = True


def _held_dlink_slots() -> int:
    return 5 - baidu._dlink_sem._value  # type: ignore[attr-defined]


@pytest.fixture
def preview_server(monkeypatch):
    held = {"n": 0}

    def fake_open(dlink, range_header=None):
        baidu._acquire_stream_sem(baidu._dlink_sem, "当前预览或下载任务过多，请稍后重试")
        held["n"] += 1
        remote = _FakeRemote()

        def release() -> None:
            held["n"] -= 1
            baidu._dlink_sem.release()

        remote._pan_release = release
        return remote

    monkeypatch.setattr(baidu, "open_dlink", fake_open)
    monkeypatch.setattr(
        preview,
        "get_meta",
        lambda fs_id, dlink=False, thumb=False: {"dlink": "http://example/d", "filename": "a.mp4", "path": "/a.mp4"},
    )

    client = TestClient(app)
    _unlock(client)
    config.update(demo=False, access_token="token", expires_at=int(time.time()) + 3600)

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 5
    while time.time() < deadline:
        try:
            conn = HTTPConnection("127.0.0.1", port, timeout=0.2)
            conn.request("GET", "/api/session")
            conn.getresponse().read()
            conn.close()
            break
        except Exception:
            time.sleep(0.05)
    else:
        server.should_exit = True
        raise RuntimeError("preview server failed to start")

    cookie = client.cookies.get("pan_session")
    try:
        yield port, cookie, held
    finally:
        server.should_exit = True
        thread.join(timeout=3)


def _login_cookie(port: int) -> str:
    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    conn.request("POST", "/api/login", body='{"password":"password1"}', headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    resp.read()
    cookie = resp.getheader("Set-Cookie") or ""
    conn.close()
    assert resp.status == 200
    return cookie.split(";", 1)[0]


def _abort_preview(port: int, cookie: str) -> None:
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    conn.request("GET", "/api/preview/file?fs_id=1", headers={"Cookie": cookie, "Range": "bytes=0-"})
    resp = conn.getresponse()
    resp.read(1024)
    conn.close()
    assert resp.status == 206


def test_aborted_preview_releases_dlink_slot(preview_server):
    port, _cookie, held = preview_server
    cookie = _login_cookie(port)
    for _ in range(8):
        _abort_preview(port, cookie)
        deadline = time.time() + 2
        while time.time() < deadline and (held["n"] > 0 or _held_dlink_slots() > 0):
            time.sleep(0.05)
        assert held["n"] == 0
        assert _held_dlink_slots() == 0

    conn = HTTPConnection("127.0.0.1", port, timeout=3)
    conn.request("GET", "/api/preview/file?fs_id=1", headers={"Cookie": cookie, "Range": "bytes=0-"})
    resp = conn.getresponse()
    chunk = resp.read(1024)
    conn.close()
    assert resp.status == 206
    assert chunk

    home = HTTPConnection("127.0.0.1", port, timeout=3)
    home.request("GET", "/")
    home_resp = home.getresponse()
    home_resp.read()
    home.close()
    assert home_resp.status == 200


def test_dlink_slot_timeout_does_not_block_forever(monkeypatch):
    monkeypatch.setattr(baidu, "_STREAM_SEM_TIMEOUT", 0.2)
    acquired = 0
    try:
        for _ in range(5):
            baidu._acquire_stream_sem(baidu._dlink_sem, "busy")
            acquired += 1
        started = time.time()
        with pytest.raises(baidu.BaiduError, match="busy"):
            baidu._acquire_stream_sem(baidu._dlink_sem, "busy")
        assert time.time() - started < 1.5
    finally:
        for _ in range(acquired):
            baidu._dlink_sem.release()

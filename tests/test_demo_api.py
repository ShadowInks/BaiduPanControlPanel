from fastapi.testclient import TestClient

from app import db
from app.main import app
from app.normalize import ensure_dir


def _unlock(client: TestClient) -> None:
    setup = client.post("/api/setup", json={"password": "password1", "app_key": "demo-key", "app_secret": "demo-secret"})
    if setup.status_code == 400:
        login = client.post("/api/login", json={"password": "password1"})
        assert login.status_code == 200
    else:
        assert setup.status_code == 200


def test_demo_analysis_flow():
    client = TestClient(app)
    home = client.get("/")
    assert home.status_code == 200
    assert "访问密码和百度网盘 AppKey、SecretKey 必须一起设置" in home.text
    _unlock(client)
    opened = client.get("/")
    assert "百度网盘控制台" in opened.text

    demo = client.post("/api/demo")
    assert demo.status_code == 200
    overview = client.get("/api/overview").json()
    assert overview["file_count"] > 100
    assert overview["indexed_bytes"] > 0
    assert overview["top_dirs"]

    tree = client.get("/api/tree", params={"path": "/"}).json()
    names = {item["name"] for item in tree["items"]}
    assert "电影" in names
    assert "虚拟机" in names

    cats = client.get("/api/categories").json()["items"]
    assert any(item["name"] == "视频" and item["size"] > 0 for item in cats)

    large = client.get("/api/large", params={"min_gb": 1}).json()
    assert large["total"] > 0

    dups = client.get("/api/duplicates").json()
    assert dups["confirmed_waste"] > 0

    clean = client.get("/api/suggestions").json()
    assert clean["installers"]["count"] > 0
    assert clean["temps"]["count"] > 0

    search = client.get("/api/search", params={"q": "流浪地球"}).json()
    assert len(search["items"]) >= 2

    item = client.get("/api/item", params={"path": "/电影/流浪地球.mkv"}).json()
    assert item["name"] == "流浪地球.mkv"
    assert item["isdir"] == 0

    focused = client.get("/api/browse", params={"path": "/电影", "limit": 2, "focus": "/电影/奥本海默.mp4"}).json()
    assert any(row["path"] == "/电影/奥本海默.mp4" for row in focused["items"])

    settings = client.post("/api/settings", json={"list_preview_enabled": True, "click_preview_enabled": False}).json()
    assert settings["settings"]["list_preview_enabled"] is True
    assert settings["settings"]["click_preview_enabled"] is False
    assert settings["settings"]["theme"] == "qianning"
    themed = client.post("/api/settings", json={"theme": "bowu"}).json()
    assert themed["settings"]["theme"] == "bowu"
    muted = client.post("/api/settings", json={"theme": "mufen"}).json()
    assert muted["settings"]["theme"] == "mufen"
    added = client.post("/api/settings", json={"theme": "songyan"}).json()
    assert added["settings"]["theme"] == "songyan"
    prefs = client.post("/api/settings", json={"list_mode": "large", "browse_mode": "folder", "page_size": 50, "photo_group": "dir", "photo_size": "medium"}).json()
    assert prefs["settings"]["list_mode"] == "large"
    assert prefs["settings"]["browse_mode"] == "folder"
    assert prefs["settings"]["page_size"] == 50
    assert prefs["settings"]["photo_group"] == "dir"
    assert prefs["settings"]["photo_size"] == "medium"
    client.post("/api/settings", json={"list_mode": "list", "browse_mode": "tree", "page_size": 100, "photo_group": "date", "photo_size": "small"})
    bad = client.post("/api/settings", json={"theme": "not-a-theme"})
    assert bad.status_code == 400
    client.post("/api/settings", json={"theme": "qianning"})

    download = client.get("/api/download", params={"fs_id": item["fs_id"]})
    assert download.status_code == 400


def test_password_gate_hides_app_until_login():
    from app import config

    client = TestClient(app)
    config.update(site_password="password1", app_key="demo-key", app_secret="demo-secret")
    home = client.get("/")
    assert home.status_code == 200
    assert "请输入访问密码后继续" in home.text
    assert "开始扫描" not in home.text
    assert client.get("/static/index.html").status_code == 401
    assert client.get("/static/app.js").status_code == 401
    assert client.get("/api/browse", params={"path": "/"}).status_code == 401
    denied = client.post("/api/login", json={"password": "wrong-password"})
    assert denied.status_code == 401
    ok = client.post("/api/login", json={"password": "password1"})
    assert ok.status_code == 200
    opened = client.get("/")
    assert "百度网盘控制台" in opened.text
    assert client.get("/api/browse", params={"path": "/"}).status_code == 200
    config.clear_password_and_auth()


def test_config_read_failure_locks_site_and_password_clear_wipes_auth():
    from app import config
    from app.paths import CONFIG_PATH

    client = TestClient(app)
    _unlock(client)
    CONFIG_PATH.write_text("{not-json", encoding="utf-8")
    locked = client.get("/")
    assert locked.status_code == 200
    assert "配置文件读取失败" in locked.text
    assert client.get("/api/browse", params={"path": "/"}).status_code == 503
    assert client.post("/api/login", json={"password": "password1"}).status_code == 503

    CONFIG_PATH.write_text(
        '{"site_password":"password1","app_key":"demo-key","app_secret":"demo-secret"}',
        encoding="utf-8",
    )
    login = client.post("/api/login", json={"password": "password1"})
    assert login.status_code == 200
    cleared = client.post("/api/password/clear")
    assert cleared.status_code == 200
    cfg = config.load()
    assert not cfg.get("site_password")
    assert not cfg.get("app_key")
    assert not cfg.get("app_secret")
    assert not cfg.get("access_token")
    setup = client.get("/")
    assert "必须一起设置" in setup.text
    denied = client.post("/api/config", json={"app_key": "only-key", "app_secret": "only-secret"})
    assert denied.status_code == 401


def test_dir_placeholder_does_not_break_real_path():
    db.init()
    db.reset_index()
    real = {
        "fs_id": 803700742717315,
        "path": "/2026北海",
        "name": "2026北海",
        "parent": "/",
        "isdir": 1,
        "size": 0,
        "category": 6,
        "md5": "",
        "ext": "",
        "ctime": 0,
        "mtime": 0,
    }
    db.upsert_entries([real])
    db.insert_missing_dirs([ensure_dir("/2026北海"), ensure_dir("/")])
    rows = db.connect().execute("SELECT fs_id, path FROM files WHERE path=?", ("/2026北海",)).fetchall()
    assert len(rows) == 1
    assert rows[0]["fs_id"] == 803700742717315


def test_security_hardening_and_redaction(monkeypatch):
    import time
    from app import baidu, config, main, preview

    client = TestClient(app)
    _unlock(client)

    home = client.get("/")
    assert home.headers.get("x-content-type-options") == "nosniff"
    assert home.headers.get("referrer-policy") == "no-referrer"
    assert home.headers.get("x-frame-options") == "SAMEORIGIN"
    assert client.get("/openapi.json").status_code == 404

    bad_export = client.get("/api/export.csv", params={"kind": 'bad"injection'})
    assert bad_export.status_code == 400

    # 过期 session 应被服务端拒绝
    expired = main._sign_session(exp=int(time.time()) - 10)
    client.cookies.set("pan_session", expired)
    assert client.get("/api/browse", params={"path": "/"}).status_code == 401

    # 脱敏敏感 query 参数
    raw_err = "401 Client Error for url: https://pan.baidu.com/api?access_token=secret123&client_secret=abc&code=xyz"
    redacted = baidu._redact(raw_err)
    assert "secret123" not in redacted
    assert "abc" not in redacted
    assert "xyz" not in redacted
    assert "access_token=***" in redacted

    # HTML / SVG 预览强制降级为 attachment 防止同源 XSS
    client.cookies.clear()
    assert client.post("/api/login", json={"password": "password1"}).status_code == 200
    config.update(demo=False)

    class _FakeResp:
        def __init__(self, ct: str):
            self.status_code = 200
            self.headers = {"Content-Type": ct}

        def iter_content(self, _size: int):
            yield b"<script>alert(1)</script>"

        def close(self):
            pass

    monkeypatch.setattr(preview, "get_meta", lambda fs_id, dlink=False, thumb=True: {
        "dlink": "https://d.pcs.baidu.com/file/x",
        "filename": "evil.html" if fs_id == 1 else "pic.jpg",
    })
    monkeypatch.setattr(baidu, "open_dlink", lambda dlink, rng=None: _FakeResp(
        "text/html; charset=utf-8" if dlink else "image/jpeg"
    ))

    html_resp = client.get("/api/preview/file", params={"fs_id": 1})
    assert html_resp.status_code == 200
    assert html_resp.headers.get("content-disposition", "").startswith("attachment;")
    assert html_resp.headers.get("content-type", "").startswith("application/octet-stream")
    assert html_resp.headers.get("x-content-type-options") == "nosniff"

    monkeypatch.setattr(baidu, "open_dlink", lambda dlink, rng=None: _FakeResp("image/jpeg"))
    img_resp = client.get("/api/preview/file", params={"fs_id": 2})
    assert img_resp.status_code == 200
    assert img_resp.headers.get("content-disposition", "").startswith("inline;")
    assert img_resp.headers.get("content-type", "").startswith("image/jpeg")
    assert img_resp.headers.get("cache-control") == "private, max-age=600"

    prefetch_resp = client.get("/api/preview/file", params={"fs_id": 2, "prefetch": 1})
    assert prefetch_resp.status_code == 200
    assert prefetch_resp.headers.get("content-type", "").startswith("image/jpeg")


def test_ip_ban_blocks_whole_site_and_escalates(monkeypatch):
    from app import config, main

    client = TestClient(app)
    config.update(site_password="password1", app_key="demo-key", app_secret="demo-secret")
    client.cookies.clear()

    # 跳过错误时的 0.3s 延时以加速测试
    monkeypatch.setattr(main.time, "sleep", lambda _s: None)
    main._clear_login_fail("testclient")

    # 前 4 次密码错误返回 401，第 5 次触发封禁返回 403
    for _ in range(4):
        resp = client.post("/api/login", json={"password": "wrong-password"})
        assert resp.status_code == 401
    banned = client.post("/api/login", json={"password": "wrong-password"})
    assert banned.status_code == 403

    # 被封禁后整站所有路径直接返回 403（含首页、登录页、session、静态页）
    for target in ("/", "/api/session", "/static/login.html", "/api/browse"):
        blocked = client.get(target)
        assert blocked.status_code == 403
        assert int(blocked.headers.get("retry-after", "0")) > 0
    assert client.post("/api/login", json={"password": "password1"}).status_code == 403

    # 模拟第 1 档封禁到期后，再次 3 分钟内错 5 次 -> 封禁升级到第 2 档（1 小时）
    base = 10_000_000.0
    main._clear_login_fail("1.2.3.4")
    for i in range(5):
        _cnt, ban_sec, level = main._record_login_fail("1.2.3.4", now=base + i)
    assert ban_sec == main._LOGIN_BAN_STEPS[0]
    assert level == 1
    assert main._ip_ban_remaining("1.2.3.4", now=base + 10) > 0

    after_first = base + main._LOGIN_BAN_STEPS[0] + 10
    assert main._ip_ban_remaining("1.2.3.4", now=after_first) == 0
    for i in range(5):
        _cnt, ban_sec, level = main._record_login_fail("1.2.3.4", now=after_first + i)
    assert ban_sec == main._LOGIN_BAN_STEPS[1]
    assert level == 2

    # 超过 3 分钟窗口的旧失败不累计触发封禁
    main._clear_login_fail("5.6.7.8")
    for i in range(4):
        main._record_login_fail("5.6.7.8", now=base + i)
    cnt, ban_sec, level = main._record_login_fail("5.6.7.8", now=base + main._LOGIN_WINDOW + 10)
    assert cnt == 1
    assert ban_sec == 0
    assert level == 0

    # 清理测试状态，确保不污染后续用例
    main._clear_login_fail("testclient")
    main._clear_login_fail("1.2.3.4")
    main._clear_login_fail("5.6.7.8")

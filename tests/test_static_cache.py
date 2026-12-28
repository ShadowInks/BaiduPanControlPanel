from fastapi.testclient import TestClient

from app.main import app, static_asset_hash


def _unlock(client: TestClient) -> None:
    setup = client.post("/api/setup", json={"password": "password1", "app_key": "demo-key", "app_secret": "demo-secret"})
    if setup.status_code == 200:
        return
    login = client.post("/api/login", json={"password": "password1"})
    assert login.status_code == 200, setup.text


def test_html_entry_is_not_stored_and_assets_use_content_hash():
    client = TestClient(app)
    login_page = client.get("/")
    assert login_page.status_code == 200
    assert login_page.headers.get("cache-control") == "no-store"

    _unlock(client)
    home = client.get("/")
    assert home.status_code == 200
    assert home.headers.get("cache-control") == "no-store"
    js_hash = static_asset_hash("app.js")
    css_hash = static_asset_hash("style.css")
    assert f"/static/app.js?v={js_hash}" in home.text
    assert f"/static/style.css?v={css_hash}" in home.text
    assert "20261222" not in home.text
    assert 'id="btnPrevPreviewSide"' in home.text
    assert 'id="btnNextPreviewSide"' in home.text
    assert "上一张" in home.text
    assert "下一张" in home.text
    assert 'data-view="sysLogs"' in home.text
    assert "系统日志" in home.text

    hashed_js = client.get("/static/app.js", params={"v": js_hash})
    assert hashed_js.status_code == 200
    assert hashed_js.headers.get("cache-control") == "private, max-age=31536000, immutable"

    hashed_css = client.get("/static/style.css", params={"v": css_hash})
    assert hashed_css.status_code == 200
    assert hashed_css.headers.get("cache-control") == "private, max-age=31536000, immutable"

    stale_js = client.get("/static/app.js", params={"v": "old-hash"})
    assert stale_js.status_code == 200
    assert stale_js.headers.get("cache-control") == "no-cache"

    bare_js = client.get("/static/app.js")
    assert bare_js.status_code == 200
    assert bare_js.headers.get("cache-control") == "no-cache"

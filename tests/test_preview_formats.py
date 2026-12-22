import io
import zipfile

from fastapi.testclient import TestClient

from app import baidu, preview
from app.main import app


def _unlock(client: TestClient) -> None:
    setup = client.post("/api/setup", json={"password": "password1", "app_key": "demo-key", "app_secret": "demo-secret"})
    if setup.status_code == 200:
        return
    login = client.post("/api/login", json={"password": "password1"})
    assert login.status_code == 200, setup.text


def test_enlarge_thumb_url_requests_larger_preview():
    raw = "https://thumbnail0.baidupcs.com/thumbnail/x?size=c850_u580&quality=80&vuk=1"
    out = preview.enlarge_thumb_url(raw)
    assert "size=c1600_u1600" in out
    assert "quality=100" in out
    assert "size=c850_u580" not in out


def test_pick_thumb_preview_prefers_url3():
    meta = {"thumbs": {"icon": "i", "url1": "a", "url2": "b", "url3": "c", "url4": "d"}}
    assert preview.pick_thumb(meta, "preview") == "c"
    assert preview.pick_thumb({"thumbs": {"url2": "b"}}, "preview") == "b"


def test_livp_motion_extracts_embedded_video(monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.writestr("IMG_0001.HEIC", b"heic-bytes")
        archive.writestr("IMG_0001.MOV", b"\x00\x00\x00\x14ftypqt  motion")
    payload = buf.getvalue()

    class _FakeResp:
        content = payload
        status_code = 200
        headers = {"Content-Type": "application/zip"}

        def close(self):
            pass

    monkeypatch.setattr(preview, "get_meta", lambda fs_id, dlink=False, thumb=True: {
        "dlink": "https://d.pcs.baidu.com/file/livp",
        "filename": "live.livp",
    })
    monkeypatch.setattr(preview, "file_ext", lambda fs_id, meta=None: "livp")
    monkeypatch.setattr(baidu, "open_dlink", lambda dlink, rng=None: _FakeResp())
    monkeypatch.setattr(baidu, "release_response", lambda resp: None)

    data = preview.livp_motion(99)
    assert data.startswith(b"\x00\x00\x00\x14ftypqt")

    client = TestClient(app)
    _unlock(client)
    resp = client.get("/api/preview/livp-motion", params={"fs_id": 99})
    assert resp.status_code == 200
    assert resp.headers.get("content-type", "").startswith("video/quicktime")
    assert resp.content.startswith(b"\x00\x00\x00\x14ftypqt")

    ranged = client.get("/api/preview/livp-motion", params={"fs_id": 99}, headers={"Range": "bytes=0-3"})
    assert ranged.status_code == 206
    assert ranged.content == data[:4]

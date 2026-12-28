import io
import zipfile

from fastapi.testclient import TestClient

from app import baidu, config, preview
from app.main import _video_head_cache, _video_tail_cache, app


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


def test_video_preview_reuses_cached_head(monkeypatch):
    payload = b"A" * 64 + b"B" * 64
    opens = {"n": 0}

    class _FakeResp:
        def __init__(self, rng=None):
            self.status_code = 206 if rng else 200
            start, end = 0, len(payload) - 1
            if rng and rng.startswith("bytes="):
                left, _, right = rng.split("=", 1)[1].partition("-")
                if not left and right:
                    start = max(0, len(payload) - int(right))
                    end = len(payload) - 1
                else:
                    start = int(left or 0)
                    end = int(right) if right else len(payload) - 1
            self._body = payload[start : end + 1]
            self.headers = {
                "Content-Type": "video/mp4",
                "Content-Length": str(len(self._body)),
                "Content-Range": f"bytes {start}-{end}/{len(payload)}",
            }

        def iter_content(self, _size: int):
            yield self._body

        def close(self):
            pass

    def fake_open(dlink, rng=None):
        opens["n"] += 1
        return _FakeResp(rng)

    monkeypatch.setattr(preview, "get_meta", lambda fs_id, dlink=False, thumb=True: {
        "dlink": "https://d.pcs.baidu.com/file/v",
        "filename": "clip.mp4",
        "size": len(payload),
    })
    monkeypatch.setattr(baidu, "open_dlink", fake_open)
    monkeypatch.setattr(baidu, "release_response", lambda resp: None)
    _video_head_cache.clear()
    _video_tail_cache.clear()

    client = TestClient(app)
    _unlock(client)
    config.update(demo=False)

    first = client.get(
        "/api/preview/file",
        params={"fs_id": 7, "prefetch": 1},
        headers={"Range": "bytes=0-31"},
    )
    assert first.status_code == 206
    assert first.content == payload[:32]
    assert opens["n"] == 1

    second = client.get("/api/preview/file", params={"fs_id": 7}, headers={"Range": "bytes=0-15"})
    assert second.status_code == 206
    assert second.content == payload[:16]
    assert opens["n"] == 1

    tail = client.get(
        "/api/preview/file",
        params={"fs_id": 7, "prefetch": 1},
        headers={"Range": "bytes=-16"},
    )
    assert tail.status_code == 206
    assert tail.content == payload[-16:]
    assert opens["n"] == 2

    cached_tail = client.get("/api/preview/file", params={"fs_id": 7}, headers={"Range": "bytes=-8"})
    assert cached_tail.status_code == 206
    assert cached_tail.content == payload[-8:]
    assert opens["n"] == 2


def test_insv_preview_uses_mp4_content_type(monkeypatch):
    payload = b"\x00\x00\x00 ftypavc1" + b"\x00" * 24

    class _FakeResp:
        status_code = 206
        headers = {"Content-Type": "application/octet-stream", "Content-Length": str(len(payload))}

        def iter_content(self, _size: int):
            yield payload

        def close(self):
            pass

    monkeypatch.setattr(preview, "get_meta", lambda fs_id, dlink=False, thumb=True: {
        "dlink": "https://d.pcs.baidu.com/file/insv",
        "filename": "VID_360.insv",
        "size": len(payload),
    })
    monkeypatch.setattr(baidu, "open_dlink", lambda dlink, rng=None: _FakeResp())
    monkeypatch.setattr(baidu, "release_response", lambda resp: None)

    client = TestClient(app)
    _unlock(client)
    config.update(demo=False)
    resp = client.get("/api/preview/file", params={"fs_id": 8}, headers={"Range": "bytes=0-15"})
    assert resp.status_code == 206
    assert resp.headers.get("content-type", "").startswith("video/mp4")
    assert resp.content.startswith(b"\x00\x00\x00 ftyp")

from app import baidu, db
from app.syncer import syncer


def test_incremental_sync_logs_category_pages_and_finishes(monkeypatch):
    db.init()
    db.kv_set("scan.status", {"state": "done"})
    db.kv_set("sync.watermark", 1_700_000_000)

    def fake_category_list(category, start=0, limit=1000, order="time", desc=1):
        if str(category) != "1" or start:
            return {"list": [], "has_more": 0, "cursor": 0}
        return {
            "list": [
                {
                    "fs_id": 101,
                    "path": "/clip.mp4",
                    "server_filename": "clip.mp4",
                    "isdir": 0,
                    "size": 12,
                    "category": 1,
                    "server_mtime": 1_800_000_000,
                    "server_ctime": 1_800_000_000,
                }
            ],
            "has_more": 0,
            "cursor": 0,
        }

    monkeypatch.setattr(baidu, "category_list", fake_category_list)
    monkeypatch.setattr(baidu, "list_dir", lambda path, start=0, limit=1000: {"list": [], "errno": 0})

    status = syncer.run_once()
    assert status["state"] == "done"
    assert status["changed"] == 1
    row = db.connect().execute("SELECT path, size FROM files WHERE path=?", ("/clip.mp4",)).fetchone()
    assert row is not None
    assert int(row["size"]) == 12

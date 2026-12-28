import time

from app import baidu, config, db, library
from app.normalize import ensure_dir, normalize_item
from app.syncer import syncer


def _reset_sync_state():
    syncer.stop_scheduler()
    db.init()
    for _ in range(50):
        if not syncer.status().get("job_running"):
            break
        time.sleep(0.05)
    db.reset_index()
    with db.tx() as c:
        c.execute("DELETE FROM favorites")
        c.execute("DELETE FROM recents")
        c.execute("DELETE FROM syslog")
    db.kv_set("scan.status", {"state": "done"})
    db.kv_set("sync.watermark", 1_700_000_000)
    db.kv_set("sync.recycle_disabled_until", 0)


def _seed_entries(raw_items):
    entries = [normalize_item(x) for x in raw_items]
    entries = [x for x in entries if x]
    db.upsert_entries(entries)
    db.rebuild_dir_stats()


def _empty_category_list(category, start=0, limit=1000, order="time", desc=1):
    return {"list": [], "has_more": 0, "cursor": 0}


def _empty_recycle_list(start=0, limit=100):
    return {"list": [], "errno": 0}


def test_incremental_sync_logs_category_pages_and_finishes(monkeypatch):
    _reset_sync_state()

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
    monkeypatch.setattr(baidu, "recycle_list", _empty_recycle_list)
    monkeypatch.setattr(baidu, "list_dir", lambda path, start=0, limit=1000: {"list": [], "errno": 0})

    status = syncer.run_once()
    assert status["state"] == "done"
    assert status["changed"] == 1
    row = db.connect().execute("SELECT path, size FROM files WHERE path=?", ("/clip.mp4",)).fetchone()
    assert row is not None
    assert int(row["size"]) == 12
    op_upsert = db.connect().execute(
        "SELECT action FROM oplog WHERE kind='sync' AND path=?",
        ("/clip.mp4",),
    ).fetchall()
    assert op_upsert == []
    sys_upsert = db.connect().execute(
        "SELECT action FROM syslog WHERE kind='sync' AND path=?",
        ("/clip.mp4",),
    ).fetchone()
    assert sys_upsert is not None
    assert sys_upsert["action"] == "upsert"
    latest_done = db.connect().execute(
        "SELECT detail FROM syslog WHERE kind='sync' AND action='done' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert latest_done is not None
    assert "更新 1" in (latest_done["detail"] or "")


def test_external_folder_rename_migrates_subtree_without_orphans(monkeypatch):
    _reset_sync_state()
    _seed_entries(
        [
            {"fs_id": 1000, "path": "/Photos", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 1001, "path": "/Photos/2025", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 1002, "path": "/Photos/2025/a.jpg", "isdir": 0, "size": 500, "category": 3, "server_mtime": 1_700_000_100},
        ]
    )
    library.toggle_favorite("/Photos/2025", "2025", True)

    remote_tree = {
        "/": [{"fs_id": 1000, "path": "/Albums", "server_filename": "Albums", "isdir": 1, "server_mtime": 1_800_000_000, "dir_empty": 0}],
        "/Albums": [{"fs_id": 1001, "path": "/Albums/2025", "server_filename": "2025", "isdir": 1, "server_mtime": 1_700_000_100, "dir_empty": 0}],
        "/Albums/2025": [{"fs_id": 1002, "path": "/Albums/2025/a.jpg", "server_filename": "a.jpg", "isdir": 0, "size": 500, "category": 3, "server_mtime": 1_700_000_100}],
    }

    def fake_list_dir(path, start=0, limit=1000):
        if start:
            return {"list": [], "errno": 0}
        if path not in remote_tree:
            raise baidu.BaiduError("file not exist", errno=-9)
        return {"list": remote_tree[path], "errno": 0}

    monkeypatch.setattr(baidu, "category_list", _empty_category_list)
    monkeypatch.setattr(baidu, "recycle_list", _empty_recycle_list)
    monkeypatch.setattr(baidu, "list_dir", fake_list_dir)
    monkeypatch.setattr(baidu, "filemetas", lambda fs_ids, dlink=0, thumb=0: [])

    res = syncer.sync_dir("/")
    assert res["moved"] == 1
    conn = db.connect()
    assert conn.execute("SELECT path FROM files WHERE path LIKE '/Photos%'").fetchall() == []
    moved_file = conn.execute("SELECT path, parent, size FROM files WHERE fs_id=1002").fetchone()
    assert moved_file is not None
    assert moved_file["path"] == "/Albums/2025/a.jpg"
    assert moved_file["parent"] == "/Albums/2025"
    album_stat = conn.execute("SELECT size, file_count FROM dir_stats WHERE path='/Albums'").fetchone()
    assert album_stat is not None
    assert int(album_stat["size"]) == 500
    assert int(album_stat["file_count"]) == 1
    assert conn.execute("SELECT 1 FROM dir_stats WHERE path='/Photos'").fetchone() is None
    fav = conn.execute("SELECT path FROM favorites WHERE path='/Albums/2025'").fetchone()
    assert fav is not None


def test_external_folder_move_detected_from_source_via_filemetas(monkeypatch):
    _reset_sync_state()
    _seed_entries(
        [
            {"fs_id": 2000, "path": "/Src", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 2001, "path": "/Src/Project", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 2002, "path": "/Src/Project/doc.pdf", "isdir": 0, "size": 300, "category": 4, "server_mtime": 1_700_000_100},
            {"fs_id": 2003, "path": "/Dst", "isdir": 1, "server_mtime": 1_700_000_100},
        ]
    )

    monkeypatch.setattr(baidu, "list_dir", lambda path, start=0, limit=1000: {"list": [], "errno": 0})
    monkeypatch.setattr(
        baidu,
        "filemetas",
        lambda fs_ids, dlink=0, thumb=0: [
            {"fs_id": 2001, "path": "/Dst/Project", "filename": "Project", "isdir": 1}
        ]
        if 2001 in fs_ids
        else [],
    )

    res = syncer.sync_dir("/Src")
    assert res["moved"] == 1
    assert res["removed"] == 0
    conn = db.connect()
    doc = conn.execute("SELECT path, parent FROM files WHERE fs_id=2002").fetchone()
    assert doc is not None
    assert doc["path"] == "/Dst/Project/doc.pdf"
    assert doc["parent"] == "/Dst/Project"
    src_stat = conn.execute("SELECT size, file_count, dir_count FROM dir_stats WHERE path='/Src'").fetchone()
    dst_stat = conn.execute("SELECT size, file_count, dir_count FROM dir_stats WHERE path='/Dst'").fetchone()
    assert int(src_stat["size"]) == 0 and int(src_stat["file_count"]) == 0 and int(src_stat["dir_count"]) == 0
    assert int(dst_stat["size"]) == 300 and int(dst_stat["file_count"]) == 1 and int(dst_stat["dir_count"]) == 1


def test_external_delete_emptying_dir_confirmed_and_guarded(monkeypatch):
    _reset_sync_state()
    _seed_entries(
        [
            {"fs_id": 3000, "path": "/Temp", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 3001, "path": "/Temp/a.txt", "isdir": 0, "size": 10, "category": 4, "server_mtime": 1_700_000_100},
            {"fs_id": 3010, "path": "/Keep", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 3011, "path": "/Keep/b.txt", "isdir": 0, "size": 20, "category": 4, "server_mtime": 1_700_000_100},
        ]
    )

    monkeypatch.setattr(baidu, "list_dir", lambda path, start=0, limit=1000: {"list": [], "errno": 0})
    monkeypatch.setattr(
        baidu,
        "filemetas",
        lambda fs_ids, dlink=0, thumb=0: (
            [{"fs_id": 3011, "path": "/Keep/b.txt", "isdir": 0}] if 3011 in fs_ids else []
        ),
    )

    # /Temp 真清空 -> 确认后清理
    res_temp = syncer.sync_dir("/Temp")
    assert res_temp["removed"] == 1
    assert db.connect().execute("SELECT 1 FROM files WHERE path='/Temp/a.txt'").fetchone() is None
    temp_stat = db.connect().execute("SELECT size, file_count FROM dir_stats WHERE path='/Temp'").fetchone()
    assert int(temp_stat["size"]) == 0 and int(temp_stat["file_count"]) == 0

    # /Keep 接口异常返回空但 filemetas 证明文件仍在 -> 防误删不清理
    res_keep = syncer.sync_dir("/Keep")
    assert res_keep["removed"] == 0
    assert db.connect().execute("SELECT 1 FROM files WHERE path='/Keep/b.txt'").fetchone() is not None


def test_external_deleted_and_renamed_subdir_bubbles_up_to_parent(monkeypatch):
    _reset_sync_state()
    _seed_entries(
        [
            {"fs_id": 4000, "path": "/Work", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 4001, "path": "/Work/OldDir", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 4002, "path": "/Work/OldDir/file.txt", "isdir": 0, "size": 50, "server_mtime": 1_700_000_100},
            {"fs_id": 4100, "path": "/Work/V1", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 4101, "path": "/Work/V1/note.md", "isdir": 0, "size": 80, "server_mtime": 1_700_000_100},
        ]
    )

    def fake_list_dir(path, start=0, limit=1000):
        if start:
            return {"list": [], "errno": 0}
        if path in {"/Work/OldDir", "/Work/V1"}:
            raise baidu.BaiduError("file does not exist", errno=-9)
        if path == "/Work":
            return {
                "list": [
                    {"fs_id": 4100, "path": "/Work/V2", "server_filename": "V2", "isdir": 1, "server_mtime": 1_800_000_000, "dir_empty": 0}
                ],
                "errno": 0,
            }
        return {"list": [], "errno": 0}

    monkeypatch.setattr(baidu, "list_dir", fake_list_dir)
    monkeypatch.setattr(baidu, "filemetas", lambda fs_ids, dlink=0, thumb=0: [])

    # 刷新已改名的 /Work/V1 -> 冒泡到 /Work，自动识别迁移并重定向到 /Work/V2
    res_renamed = syncer.sync_dir("/Work/V1")
    assert res_renamed["dir_missing"] is True
    assert res_renamed["redirect_path"] == "/Work/V2"
    assert db.connect().execute("SELECT path FROM files WHERE fs_id=4101").fetchone()["path"] == "/Work/V2/note.md"
    # 同时 /Work 对账也顺手删掉了已不存在的 /Work/OldDir
    assert db.connect().execute("SELECT 1 FROM files WHERE path LIKE '/Work/OldDir%'").fetchone() is None

    # 再次直接刷新已删除目录 -> 返回最近存活祖先 /Work
    res_deleted = syncer.sync_dir("/Work/OldDir")
    assert res_deleted["dir_missing"] is True
    assert res_deleted["redirect_path"] == "/Work"


def test_recycle_bin_fast_path_cleans_deep_deleted_file(monkeypatch):
    _reset_sync_state()
    _seed_entries(
        [
            {"fs_id": 5000, "path": "/D1", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 5001, "path": "/D1/D2", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 5002, "path": "/D1/D2/D3", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 5003, "path": "/D1/D2/D3/secret.zip", "isdir": 0, "size": 999, "server_mtime": 1_700_000_100},
        ]
    )

    remote_tree = {
        "/": [{"fs_id": 5000, "path": "/D1", "isdir": 1, "server_mtime": 1_700_000_100, "dir_empty": 0}],
        "/D1": [{"fs_id": 5001, "path": "/D1/D2", "isdir": 1, "server_mtime": 1_700_000_100, "dir_empty": 0}],
        "/D1/D2": [{"fs_id": 5002, "path": "/D1/D2/D3", "isdir": 1, "server_mtime": 1_700_000_100, "dir_empty": 1}],
        "/D1/D2/D3": [],
    }
    monkeypatch.setattr(baidu, "category_list", _empty_category_list)
    monkeypatch.setattr(
        baidu,
        "recycle_list",
        lambda start=0, limit=100: {"list": [{"fs_id": 5003, "path": "/D1/D2/D3/secret.zip", "isdir": 0}], "errno": 0},
    )
    monkeypatch.setattr(baidu, "list_dir", lambda path, start=0, limit=1000: {"list": remote_tree.get(path, []), "errno": 0})
    monkeypatch.setattr(baidu, "filemetas", lambda fs_ids, dlink=0, thumb=0: [])

    status = syncer.run_once()
    assert status["state"] == "done"
    assert status["removed"] == 1
    assert db.connect().execute("SELECT 1 FROM files WHERE fs_id=5003").fetchone() is None


def test_synthetic_dir_renamed_externally_populates_new_dir_same_run(monkeypatch):
    _reset_sync_state()
    syn = ensure_dir("/SynOld")
    db.insert_missing_dirs([syn])
    _seed_entries(
        [
            {"fs_id": 7001, "path": "/SynOld/a.txt", "isdir": 0, "size": 42, "category": 4, "server_mtime": 1_700_000_100},
        ]
    )

    remote_tree = {
        "/": [{"fs_id": 7000, "path": "/SynNew", "server_filename": "SynNew", "isdir": 1, "server_mtime": 1_800_000_000, "dir_empty": 0}],
        "/SynNew": [{"fs_id": 7001, "path": "/SynNew/a.txt", "server_filename": "a.txt", "isdir": 0, "size": 42, "category": 4, "server_mtime": 1_700_000_100}],
    }
    monkeypatch.setattr(baidu, "category_list", _empty_category_list)
    monkeypatch.setattr(baidu, "recycle_list", _empty_recycle_list)
    monkeypatch.setattr(baidu, "list_dir", lambda path, start=0, limit=1000: {"list": remote_tree.get(path, []), "errno": 0})
    monkeypatch.setattr(baidu, "filemetas", lambda fs_ids, dlink=0, thumb=0: [])

    status = syncer.run_once()
    assert status["state"] == "done"
    conn = db.connect()
    assert conn.execute("SELECT 1 FROM files WHERE path LIKE '/SynOld%'").fetchone() is None
    row = conn.execute("SELECT path, size FROM files WHERE fs_id=7001").fetchone()
    assert row is not None and row["path"] == "/SynNew/a.txt"
    stat = conn.execute("SELECT size, file_count FROM dir_stats WHERE path='/SynNew'").fetchone()
    assert stat is not None and int(stat["size"]) == 42 and int(stat["file_count"]) == 1


def test_silent_browse_revalidation_cooldown_and_update(monkeypatch):
    _reset_sync_state()
    config.update(demo=False, access_token="fake-token", browse_silent_sync=True)
    _seed_entries(
        [
            {"fs_id": 6000, "path": "/Live", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 6001, "path": "/Live/old.txt", "isdir": 0, "size": 10, "server_mtime": 1_700_000_100},
        ]
    )

    calls = {"count": 0}

    def fake_list_dir(path, start=0, limit=1000):
        if start:
            return {"list": [], "errno": 0}
        calls["count"] += 1
        return {
            "list": [
                {"fs_id": 6002, "path": "/Live/new.txt", "server_filename": "new.txt", "isdir": 0, "size": 99, "server_mtime": 1_800_000_000}
            ],
            "errno": 0,
        }

    monkeypatch.setattr(baidu, "list_dir", fake_list_dir)
    monkeypatch.setattr(baidu, "filemetas", lambda fs_ids, dlink=0, thumb=0: [])

    syncer._stop.clear()
    try:
        assert syncer.maybe_reconcile_async("/Live") is True
        deadline = time.monotonic() + 5.0
        st = {}
        while time.monotonic() < deadline:
            st = syncer.dir_check_status("/Live")
            if st.get("status") == "done":
                break
            time.sleep(0.05)
        assert st.get("status") == "done"
        assert st.get("updated") is True
        assert st.get("changed") == 1
        assert st.get("removed") == 1
        assert db.connect().execute("SELECT 1 FROM files WHERE path='/Live/old.txt'").fetchone() is None
        assert db.connect().execute("SELECT 1 FROM files WHERE path='/Live/new.txt'").fetchone() is not None
        assert calls["count"] == 1

        # 冷却时间内不会重复触发
        assert syncer.maybe_reconcile_async("/Live") is False
        assert calls["count"] == 1
    finally:
        syncer.stop_scheduler()
        config.update(access_token="")


def test_sync_dir_and_browse_silent_check_api(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app

    _reset_sync_state()
    client = TestClient(app)
    setup = client.post("/api/setup", json={"password": "password1", "app_key": "k", "app_secret": "s"})
    if setup.status_code != 200:
        assert client.post("/api/login", json={"password": "password1"}).status_code == 200

    config.update(demo=False, access_token="fake-token", browse_silent_sync=True)
    _seed_entries(
        [
            {"fs_id": 8000, "path": "/ApiDir", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 8001, "path": "/ApiDir/before.txt", "isdir": 0, "size": 11, "server_mtime": 1_700_000_100},
        ]
    )

    monkeypatch.setattr(
        baidu,
        "list_dir",
        lambda path, start=0, limit=1000: {
            "list": [
                {"fs_id": 8002, "path": "/ApiDir/after.txt", "server_filename": "after.txt", "isdir": 0, "size": 22, "server_mtime": 1_800_000_000}
            ]
            if not start and path == "/ApiDir"
            else [],
            "errno": 0,
        },
    )
    monkeypatch.setattr(baidu, "filemetas", lambda fs_ids, dlink=0, thumb=0: [])

    syncer._stop.clear()
    try:
        # 1. /api/browse 首次进入触发静默校验
        browse_res = client.get("/api/browse", params={"path": "/ApiDir"})
        assert browse_res.status_code == 200
        assert browse_res.json()["silent_check"] is True

        deadline = time.monotonic() + 5.0
        status_json = {}
        while time.monotonic() < deadline:
            r = client.get("/api/sync/dir-status", params={"path": "/ApiDir"})
            assert r.status_code == 200
            status_json = r.json()
            if status_json.get("status") == "done":
                break
            time.sleep(0.05)
        assert status_json["updated"] is True
        assert status_json["changed"] == 1
        assert status_json["removed"] == 1

        # 2. 冷却期内再次浏览不再触发静默校验
        browse_again = client.get("/api/browse", params={"path": "/ApiDir"})
        assert browse_again.status_code == 200
        assert browse_again.json()["silent_check"] is False
        names = [x["name"] for x in browse_again.json()["items"]]
        assert names == ["after.txt"]

        # 3. 手动 /api/sync/dir 接口可立即返回最新状态
        manual = client.post("/api/sync/dir", json={"path": "/ApiDir"})
        assert manual.status_code == 200
        assert manual.json()["ok"] is True
        assert manual.json()["changed"] == 0 and manual.json()["removed"] == 0

        # 4. 设置开关可以关闭静默校验
        upd = client.post("/api/settings", json={"browse_silent_sync": False})
        assert upd.status_code == 200
        assert upd.json()["settings"]["browse_silent_sync"] is False
    finally:
        syncer.stop_scheduler()
        config.update(access_token="", browse_silent_sync=True)


def test_sync_diagnostic_logs_cover_attr_diff_empty_reason_and_migration_count(monkeypatch):
    _reset_sync_state()
    _seed_entries(
        [
            {"fs_id": 9000, "path": "/Diag", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 9001, "path": "/Diag/f.bin", "isdir": 0, "size": 100, "server_mtime": 1_700_000_100},
            {"fs_id": 9010, "path": "/Diag/Sub", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 9011, "path": "/Diag/Sub/x.txt", "isdir": 0, "size": 5, "server_mtime": 1_700_000_100},
            {"fs_id": 9020, "path": "/EmptyOK", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 9021, "path": "/EmptyOK/z.txt", "isdir": 0, "size": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 9030, "path": "/EmptyGuard", "isdir": 1, "server_mtime": 1_700_000_100},
            {"fs_id": 9031, "path": "/EmptyGuard/k.txt", "isdir": 0, "size": 1, "server_mtime": 1_700_000_100},
        ]
    )

    remote_tree = {
        "/Diag": [
            {"fs_id": 9001, "path": "/Diag/f.bin", "isdir": 0, "size": 250, "server_mtime": 1_800_000_000},
            {"fs_id": 9010, "path": "/Diag/Sub2", "isdir": 1, "server_mtime": 1_800_000_000, "dir_empty": 0},
        ],
        "/EmptyOK": [],
        "/EmptyGuard": [],
    }
    monkeypatch.setattr(baidu, "list_dir", lambda path, start=0, limit=1000: {"list": remote_tree.get(path, []), "errno": 0})
    monkeypatch.setattr(
        baidu,
        "filemetas",
        lambda fs_ids, dlink=0, thumb=0: (
            [{"fs_id": 9031, "path": "/EmptyGuard/k.txt", "isdir": 0}] if 9031 in fs_ids else []
        ),
    )

    syncer.sync_dir("/Diag")
    syncer.sync_dir("/EmptyOK")
    syncer.sync_dir("/EmptyGuard")

    conn = db.connect()
    attr_log = conn.execute("SELECT detail FROM syslog WHERE action='upsert' AND path='/Diag/f.bin'").fetchone()
    assert attr_log is not None and "size:100->250" in attr_log["detail"]
    mig_log = conn.execute("SELECT detail FROM syslog WHERE action='upsert' AND path='/Diag/Sub2'").fetchone()
    assert mig_log is not None and "子树 2 项" in mig_log["detail"]
    rm_log = conn.execute("SELECT detail FROM syslog WHERE action='remove' AND path='/EmptyOK/z.txt'").fetchone()
    assert rm_log is not None and "filemetas_all_absent" in rm_log["detail"]
    guard_log = conn.execute("SELECT detail FROM syslog WHERE action='skip' AND path='/EmptyGuard'").fetchone()
    assert guard_log is not None and "空目录防误删拦截" in guard_log["detail"]

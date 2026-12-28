from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from . import analyzer, applog, baidu, config, db, library
from .normalize import ancestors, ensure_dir, normalize_item, synthetic_fs_id

OVERLAP_SEC = 2 * 3600
SWEEP_BUDGET_DIRS = 250
SWEEP_BUDGET_SEC = 40.0
SHALLOW_REFRESH_SEC = 60 * 60
SHALLOW_PER_RUN = 32
BROWSE_STALE_SEC = 10 * 60
BROWSE_QUEUE_MAX = 8
BROWSE_RESULT_MAX = 64
RECYCLE_BACKOFF_SEC = 24 * 3600
RECURSIVE_SYNC_LIMIT = 100
RECURSIVE_SYNC_SEC = 25.0
DIR_NOT_FOUND_ERRNOS = {-9, 31066}
DIR_MISSING_HINTS = ("不存在", "not exist", "no such")


@dataclass
class ReconcileResult:
    path: str
    changed: int = 0
    removed: int = 0
    moved: int = 0
    new_dirs: list[str] = field(default_factory=list)
    affected_parents: set[str] = field(default_factory=set)
    dir_missing: bool = False
    redirect_path: str = ""


def _is_dir_not_found(exc: baidu.BaiduError) -> bool:
    if exc.errno in DIR_NOT_FOUND_ERRNOS:
        return True
    msg = str(exc).lower()
    if exc.errno == -7 and any(hint in msg for hint in DIR_MISSING_HINTS):
        return True
    return any(hint in msg for hint in DIR_MISSING_HINTS)


def _is_real_fs_id(path: str, fs_id: int) -> bool:
    return bool(fs_id) and int(fs_id) != synthetic_fs_id(path)


class Syncer:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._browse_thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._browse_wakeup = threading.Event()
        self._lock = threading.Lock()
        self._db_lock = threading.Lock()
        self._browse_lock = threading.Lock()
        self._browse_queue: deque[str] = deque()
        self._browse_queued: set[str] = set()
        self._browse_inflight: set[str] = set()
        self._browse_results: dict[str, dict[str, Any]] = {}
        self._running_job = False

    def status(self) -> dict[str, Any]:
        st = db.kv_get("sync.status", {}) or {}
        cfg = config.public_view()
        st["enabled"] = cfg["sync_enabled"]
        st["interval_min"] = cfg["sync_interval_min"]
        st["browse_silent_sync"] = cfg["browse_silent_sync"]
        st["job_running"] = self._running_job
        return st

    def start_scheduler(self) -> None:
        self._stop.clear()
        if not (self._thread and self._thread.is_alive()):
            self._thread = threading.Thread(target=self._loop, name="pan-sync-loop", daemon=True)
            self._thread.start()
        self._ensure_browse_worker()

    def _ensure_browse_worker(self) -> None:
        if self._stop.is_set():
            return
        if not (self._browse_thread and self._browse_thread.is_alive()):
            self._browse_thread = threading.Thread(target=self._browse_loop, name="pan-browse-sync", daemon=True)
            self._browse_thread.start()

    def stop_scheduler(self) -> None:
        self._stop.set()
        self._browse_wakeup.set()
        for attr in ("_thread", "_browse_thread"):
            thread = getattr(self, attr)
            if thread and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=25)
            setattr(self, attr, None)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                cfg = config.load()
            except config.ConfigError:
                self._stop.wait(20)
                continue
            scan = db.kv_get("scan.status", {}) or {}
            if (
                cfg.get("sync_enabled", True)
                and not cfg.get("demo")
                and cfg.get("access_token")
                and scan.get("state") == "done"
                and not self._running_job
            ):
                last = int((db.kv_get("sync.status", {}) or {}).get("finished_at") or 0)
                interval = max(5, int(cfg.get("sync_interval_min") or 30)) * 60
                if time.time() - last >= interval:
                    try:
                        self.run_once(check_stop=True)
                    except Exception as exc:
                        applog.error("sync.scheduler_error", exc)
                        db.kv_set(
                            "sync.status",
                            {
                                **(db.kv_get("sync.status", {}) or {}),
                                "state": "error",
                                "message": str(exc),
                                "finished_at": int(time.time()),
                            },
                        )
            self._stop.wait(20)

    def _browse_loop(self) -> None:
        while not self._stop.is_set():
            self._browse_wakeup.wait(timeout=5.0)
            self._browse_wakeup.clear()
            while not self._stop.is_set():
                with self._browse_lock:
                    if not self._browse_queue:
                        break
                    path = self._browse_queue.popleft()
                    self._browse_queued.discard(path)
                    self._browse_inflight.add(path)
                try:
                    self._run_silent_check(path)
                except Exception as exc:
                    applog.error("sync.browse_silent_error", exc, path=path)
                    self._store_browse_result(
                        path,
                        {
                            "status": "error",
                            "changed": 0,
                            "removed": 0,
                            "moved": 0,
                            "dir_missing": False,
                            "redirect_path": "",
                            "error": str(exc),
                            "checked_at": int(time.time()),
                        },
                    )
                finally:
                    with self._browse_lock:
                        self._browse_inflight.discard(path)

    def _store_browse_result(self, path: str, payload: dict[str, Any]) -> None:
        with self._browse_lock:
            self._browse_results[path] = payload
            if len(self._browse_results) > BROWSE_RESULT_MAX:
                overflow = len(self._browse_results) - BROWSE_RESULT_MAX
                for old_key, _ in sorted(
                    self._browse_results.items(),
                    key=lambda item: int(item[1].get("checked_at") or 0),
                )[:overflow]:
                    self._browse_results.pop(old_key, None)

    def maybe_reconcile_async(self, path: str) -> bool:
        """浏览目录时触发低开销后台静默校验（带冷却与队列上限）。返回 True 表示已入队或正在校验。"""
        if self._stop.is_set() or self._running_job:
            return False
        try:
            cfg = config.load()
        except config.ConfigError:
            return False
        if (
            cfg.get("demo")
            or not cfg.get("access_token")
            or not cfg.get("browse_silent_sync", True)
        ):
            return False
        scan = db.kv_get("scan.status", {}) or {}
        if scan.get("state") != "done":
            return False

        norm = db.normalize_dir_path(path)
        state = db.get_dir_sync_state(norm)
        now = int(time.time())
        if state and not int(state.get("dirty") or 0):
            if now - int(state.get("last_synced_at") or 0) < BROWSE_STALE_SEC:
                return False

        dropped = ""
        with self._browse_lock:
            if norm in self._browse_queued or norm in self._browse_inflight:
                return True
            if len(self._browse_queue) >= BROWSE_QUEUE_MAX:
                dropped = self._browse_queue.popleft()
                self._browse_queued.discard(dropped)
            self._browse_queue.append(norm)
            self._browse_queued.add(norm)
            self._browse_results.pop(norm, None)
            qlen = len(self._browse_queue)
        if dropped:
            applog.app("sync.browse_silent_drop", dropped=dropped, queued=norm, level="warning")
        applog.app("sync.browse_silent_enqueue", path=norm, queue_len=qlen)
        self._ensure_browse_worker()
        self._browse_wakeup.set()
        return True

    def dir_check_status(self, path: str) -> dict[str, Any]:
        norm = db.normalize_dir_path(path)
        with self._browse_lock:
            if norm in self._browse_queued or norm in self._browse_inflight:
                return {"status": "running", "path": norm, "updated": False}
            info = self._browse_results.get(norm)
        if not info:
            return {"status": "idle", "path": norm, "updated": False}
        updated = bool(
            info.get("changed")
            or info.get("removed")
            or info.get("moved")
            or info.get("dir_missing")
        )
        return {**info, "path": norm, "updated": updated}

    def _run_silent_check(self, path: str) -> None:
        if self._running_job:
            applog.app("sync.browse_silent_skip", path=path, reason="sync_job_running")
            return
        state = db.get_dir_sync_state(path)
        now = int(time.time())
        if state and not int(state.get("dirty") or 0):
            if now - int(state.get("last_synced_at") or 0) < BROWSE_STALE_SEC:
                self._store_browse_result(
                    path,
                    {
                        "status": "done",
                        "changed": 0,
                        "removed": 0,
                        "moved": 0,
                        "dir_missing": False,
                        "redirect_path": "",
                        "checked_at": now,
                    },
                )
                return

        job_token = applog.job_id_var.set(f"silent-{now}")
        timer = applog.Timer()
        try:
            try:
                res = self._reconcile_dir(path)
            except baidu.BaiduError as exc:
                applog.app("sync.browse_silent_skip", path=path, error=str(exc), level="warning")
                self._store_browse_result(
                    path,
                    {
                        "status": "error",
                        "changed": 0,
                        "removed": 0,
                        "moved": 0,
                        "dir_missing": False,
                        "redirect_path": "",
                        "error": str(exc),
                        "checked_at": int(time.time()),
                    },
                )
                return

            changed = res.changed
            removed = res.removed
            moved = res.moved
            affected = set(res.affected_parents)
            redirect_path = ""
            if res.dir_missing:
                redirect_path, b_changed, b_removed, b_moved, b_affected = self._bubble_missing_dir(path)
                changed += b_changed
                removed += b_removed
                moved += b_moved
                affected |= b_affected

            if changed or removed or moved or res.dir_missing:
                affected.add(path if not res.dir_missing else (db.parent_of(path) or "/"))
                with self._db_lock:
                    db.refresh_dir_stats_ancestors(affected)
                    db.invalidate_analysis_cache()
                detail = f"静默校验：更新 {changed}，迁移 {moved}，清理 {removed}"
                if res.dir_missing and redirect_path:
                    detail += f"，跳转 {redirect_path}"
                library.log_sys("sync", "done", path, detail, duration_ms=int(timer.ms()))
            applog.app(
                "sync.browse_silent_done",
                path=path,
                changed=changed,
                removed=removed,
                moved=moved,
                dir_missing=res.dir_missing,
                redirect_path=redirect_path,
                duration_ms=timer.ms(),
            )
            self._store_browse_result(
                path,
                {
                    "status": "done",
                    "changed": changed,
                    "removed": removed,
                    "moved": moved,
                    "dir_missing": res.dir_missing,
                    "redirect_path": redirect_path,
                    "checked_at": int(time.time()),
                },
            )
        finally:
            applog.job_id_var.reset(job_token)

    def sync_dir(self, path: str, recursive: bool = False) -> dict[str, Any]:
        """按需即时对账指定目录（可选递归），并增量刷新祖先 dir_stats。"""
        norm = db.normalize_dir_path(path)
        started = int(time.time())
        job_token = applog.job_id_var.set(f"syncdir-{started}")
        timer = applog.Timer()
        total_changed = 0
        total_removed = 0
        total_moved = 0
        synced_dirs = 0
        affected: set[str] = set()
        dir_missing = False
        redirect_path = ""
        try:
            res = self._reconcile_dir(norm)
            synced_dirs += 1
            total_changed += res.changed
            total_removed += res.removed
            total_moved += res.moved
            affected |= res.affected_parents
            if res.dir_missing:
                dir_missing = True
                redirect_path, b_changed, b_removed, b_moved, b_affected = self._bubble_missing_dir(norm)
                total_changed += b_changed
                total_removed += b_removed
                total_moved += b_moved
                affected |= b_affected
            elif recursive:
                deadline = time.monotonic() + RECURSIVE_SYNC_SEC
                seen = {norm}
                queue: deque[str] = deque()
                for row in db.connect().execute(
                    "SELECT path FROM files WHERE parent=? AND isdir=1 ORDER BY path",
                    (norm,),
                ).fetchall():
                    if row["path"] not in seen:
                        queue.append(row["path"])
                        seen.add(row["path"])
                while queue and synced_dirs < RECURSIVE_SYNC_LIMIT and time.monotonic() < deadline:
                    sub = queue.popleft()
                    try:
                        sub_res = self._reconcile_dir(sub)
                    except baidu.BaiduError as exc:
                        applog.app("sync.reconcile_skip", path=sub, error=str(exc), level="warning")
                        continue
                    synced_dirs += 1
                    total_changed += sub_res.changed
                    total_removed += sub_res.removed
                    total_moved += sub_res.moved
                    affected |= sub_res.affected_parents
                    if not sub_res.dir_missing:
                        for row in db.connect().execute(
                            "SELECT path FROM files WHERE parent=? AND isdir=1 ORDER BY path",
                            (sub,),
                        ).fetchall():
                            if row["path"] not in seen:
                                queue.append(row["path"])
                                seen.add(row["path"])
                if queue:
                    db.mark_dirs_dirty(list(queue), priority=25)

            if total_changed or total_removed or total_moved:
                affected.add(redirect_path or (db.parent_of(norm) if dir_missing else norm))
                with self._db_lock:
                    db.refresh_dir_stats_ancestors(affected)
                    db.invalidate_analysis_cache()
                library.log_sys(
                    "sync",
                    "done",
                    norm,
                    f"目录刷新：更新 {total_changed}，迁移 {total_moved}，清理 {total_removed}",
                    duration_ms=int(timer.ms()),
                )

            if dir_missing:
                message = f"当前目录在网盘已变更，已定位到 {redirect_path or '/'}"
            elif total_changed or total_removed or total_moved:
                parts = []
                if total_changed:
                    parts.append(f"更新 {total_changed}")
                if total_moved:
                    parts.append(f"迁移 {total_moved}")
                if total_removed:
                    parts.append(f"清理 {total_removed}")
                message = "已刷新：" + "，".join(parts)
            else:
                message = "当前目录已是最新"

            self._store_browse_result(
                norm,
                {
                    "status": "done",
                    "changed": total_changed,
                    "removed": total_removed,
                    "moved": total_moved,
                    "dir_missing": dir_missing,
                    "redirect_path": redirect_path,
                    "checked_at": int(time.time()),
                },
            )
            applog.app(
                "sync.dir_done",
                path=norm,
                recursive=recursive,
                synced_dirs=synced_dirs,
                changed=total_changed,
                removed=total_removed,
                moved=total_moved,
                dir_missing=dir_missing,
                duration_ms=timer.ms(),
            )
            return {
                "ok": True,
                "path": norm,
                "changed": total_changed,
                "removed": total_removed,
                "moved": total_moved,
                "dir_missing": dir_missing,
                "redirect_path": redirect_path,
                "synced_dirs": synced_dirs,
                "message": message,
            }
        finally:
            applog.job_id_var.reset(job_token)

    def _bubble_missing_dir(self, missing_path: str) -> tuple[str, int, int, int, set[str]]:
        """当目录在远端已不存在时，向上冒泡对账最近存活祖先目录，以识别是删除还是改名/移动。"""
        old_row = db.connect().execute(
            "SELECT fs_id FROM files WHERE path=? AND isdir=1",
            (missing_path,),
        ).fetchone()
        old_fs_id = int(old_row["fs_id"]) if old_row and _is_real_fs_id(missing_path, int(old_row["fs_id"])) else 0

        changed = 0
        removed = 0
        moved = 0
        affected: set[str] = set()
        surviving = "/"
        cur = db.parent_of(missing_path) or "/"
        visited: set[str] = set()
        while cur and cur not in visited:
            visited.add(cur)
            try:
                res = self._reconcile_dir(cur)
            except baidu.BaiduError as exc:
                applog.app("sync.reconcile_skip", path=cur, error=str(exc), level="warning")
                break
            changed += res.changed
            removed += res.removed
            moved += res.moved
            affected |= res.affected_parents
            if not res.dir_missing:
                surviving = cur
                affected.add(cur)
                break
            if cur == "/":
                break
            cur = db.parent_of(cur) or "/"

        redirect_path = surviving
        if old_fs_id:
            relocated = db.connect().execute("SELECT path FROM files WHERE fs_id=?", (old_fs_id,)).fetchone()
            if relocated and relocated["path"]:
                redirect_path = relocated["path"]
        return redirect_path, changed, removed, moved, affected

    def run_once(self, *, check_stop: bool = False) -> dict[str, Any]:
        with self._lock:
            if self._running_job:
                return self.status()
            self._running_job = True
        started = int(time.time())
        job_token = applog.job_id_var.set(f"sync-{started}")
        timer = applog.Timer()
        applog.app("sync.start", started_at=started)
        library.log_sys("sync", "start", "/", "开始增量更新")
        previous = db.kv_get("sync.status", {}) or {}
        db.kv_set(
            "sync.status",
            {
                "state": "running",
                "message": "正在增量更新",
                "started_at": started,
                "watermark": previous.get("watermark") or db.kv_get("sync.watermark") or 0,
            },
        )
        try:
            pull_changed, parents = self._pull_recent()
            recycle_parents = self._pull_recycle()
            parents |= recycle_parents
            rec_changed, removed, moved, synced_dirs, rec_meta = self._reconcile(parents, check_stop=check_stop)
            changed = pull_changed + rec_changed
            if changed or removed or moved:
                with self._db_lock:
                    db.rebuild_dir_stats()
                    analyzer.rebuild_analysis_cache()
            extras = [f"对账 {synced_dirs} 个目录"]
            if recycle_parents:
                extras.append(f"回收站命中 {len(recycle_parents)}")
            if rec_meta["remaining_dirty"]:
                extras.append(f"待续脏目录 {rec_meta['remaining_dirty']}")
            if rec_meta["stop_reason"] != "completed":
                extras.append(f"中止={rec_meta['stop_reason']}")
            summary = f"更新 {changed}，迁移 {moved}，清理 {removed}（{'，'.join(extras)}）"
            library.log_sys("sync", "done", "/", summary, duration_ms=int(timer.ms()))
            db.kv_set(
                "sync.status",
                {
                    "state": "done",
                    "message": f"增量完成：{summary}",
                    "changed": changed,
                    "moved": moved,
                    "removed": removed,
                    "synced_dirs": synced_dirs,
                    "remaining_dirty": rec_meta["remaining_dirty"],
                    "stop_reason": rec_meta["stop_reason"],
                    "started_at": started,
                    "finished_at": int(time.time()),
                    "watermark": started,
                },
            )
            db.kv_set("sync.watermark", started)
            applog.app(
                "sync.done",
                changed=changed,
                moved=moved,
                removed=removed,
                synced_dirs=synced_dirs,
                recycle_hits=len(recycle_parents),
                remaining_dirty=rec_meta["remaining_dirty"],
                stop_reason=rec_meta["stop_reason"],
                duration_ms=timer.ms(),
            )
        except Exception as exc:
            library.log_sys("sync", "error", "/", str(exc), duration_ms=int(timer.ms()))
            applog.error("sync.error", exc, duration_ms=timer.ms())
            raise
        finally:
            self._running_job = False
            applog.job_id_var.reset(job_token)
        return self.status()

    def _watermark(self) -> int:
        saved = db.kv_get("sync.watermark")
        if saved:
            return int(saved)
        st = db.kv_get("sync.status", {}) or {}
        if st.get("watermark"):
            return int(st["watermark"])
        row = db.connect().execute("SELECT MAX(mtime) AS m FROM files WHERE isdir=0").fetchone()
        return int(row["m"] or (time.time() - 86400))

    def _is_changed(self, item: dict[str, Any]) -> bool:
        path = item.get("path") or ""
        if path and not path.startswith("/"):
            path = "/" + path
        if not path:
            return False
        row = db.connect().execute(
            "SELECT fs_id, size, mtime FROM files WHERE path=?",
            (path,),
        ).fetchone()
        if not row:
            return True
        return (
            int(row["fs_id"] or 0) != int(item.get("fs_id") or 0)
            or int(row["size"] or 0) != int(item.get("size") or 0)
            or int(row["mtime"] or 0) != int(item.get("server_mtime") or 0)
        )

    def _existing_by_fsids(self, fs_ids: list[int]) -> dict[int, dict[str, Any]]:
        result: dict[int, dict[str, Any]] = {}
        ids = [int(x) for x in fs_ids if x]
        if not ids:
            return result
        conn = db.connect()
        for i in range(0, len(ids), 500):
            chunk = ids[i : i + 500]
            placeholders = ",".join("?" * len(chunk))
            rows = conn.execute(
                f"SELECT fs_id, path, parent, isdir, size, mtime FROM files WHERE fs_id IN ({placeholders})",
                chunk,
            ).fetchall()
            for r in rows:
                result[int(r["fs_id"])] = dict(r)
        return result

    def _ensure_ancestors_present(self, path: str) -> None:
        anc_paths = ancestors(path)
        if not anc_paths:
            return
        extra = [ensure_dir(a) for a in anc_paths]
        db.insert_missing_dirs(extra)
        db.ensure_dir_stats_rows(extra)

    def _ingest(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        entries = []
        extra = []
        seen = set()
        for raw in items:
            item = normalize_item(raw)
            if not item:
                continue
            entries.append(item)
            for anc in ancestors(item["path"]):
                if anc not in seen:
                    extra.append(ensure_dir(anc))
                    seen.add(anc)
        real = {x["path"] for x in entries}
        missing_dirs = [x for x in extra if x["path"] not in real]
        db.upsert_entries(entries)
        db.insert_missing_dirs(missing_dirs)
        db.ensure_dir_stats_rows(entries)
        db.ensure_dir_stats_rows(missing_dirs)
        return entries

    def _pull_recent(self) -> tuple[int, set[str]]:
        threshold = self._watermark() - OVERLAP_SEC
        changed = 0
        parents: set[str] = {"/"}
        for cat in ["1", "2", "3", "4", "5", "6", "7"]:
            start = 0
            while True:
                page_timer = applog.Timer()
                page = baidu.category_list(cat, start=start, limit=1000, order="time", desc=1)
                items = page.get("list") or []
                applog.app(
                    "sync.page",
                    file_category=cat,
                    start=start,
                    count=len(items),
                    duration_ms=page_timer.ms(),
                )
                fresh = []
                stop = False
                for item in items:
                    item.setdefault("isdir", 0)
                    item.setdefault("category", int(cat))
                    mtime = int(item.get("server_mtime") or 0)
                    if mtime and mtime < threshold:
                        stop = True
                        break
                    fresh.append(item)
                    if item.get("path"):
                        parents.add(db.parent_of(db.normalize_dir_path(item["path"])) or "/")
                if fresh:
                    with self._db_lock:
                        existing = self._existing_by_fsids([int(x.get("fs_id") or 0) for x in fresh])
                        for item in fresh:
                            fid = int(item.get("fs_id") or 0)
                            old = existing.get(fid)
                            if old and old.get("parent"):
                                new_parent = db.parent_of(db.normalize_dir_path(item.get("path") or "")) or "/"
                                if old["parent"] != new_parent:
                                    parents.add(old["parent"])
                        really_changed = [item for item in fresh if self._is_changed(item)]
                        self._ingest(fresh)
                    changed += len(really_changed)
                    for item in really_changed[:50]:
                        library.log_sys("sync", "upsert", item.get("path") or "", f"mtime={item.get('server_mtime')}")
                if stop or not int(page.get("has_more") or 0):
                    break
                start = int(page.get("cursor") or 0)
                db.kv_set("sync.status", {**(db.kv_get("sync.status", {}) or {}), "message": f"增量扫描分类 {cat}"})
        return changed, parents

    def _pull_recycle(self) -> set[str]:
        """可选回收站快路径：发现本地仍存在的已删文件/目录时，把其父目录标脏交由对账确认清理。"""
        now = int(time.time())
        disabled_until = int(db.kv_get("sync.recycle_disabled_until", 0) or 0)
        if disabled_until and now < disabled_until:
            return set()
        try:
            data = baidu.recycle_list(start=0, limit=100)
        except baidu.BaiduError as exc:
            if exc.errno not in baidu.RATE_ERRNOS:
                db.kv_set("sync.recycle_disabled_until", now + RECYCLE_BACKOFF_SEC)
                library.log_sys("sync", "skip", "/", f"回收站快路径暂不可用，退避 24h: {exc}")
            applog.app("sync.recycle_skip", error=str(exc), errno=exc.errno, level="warning")
            return set()

        items = data.get("list") or []
        if not items:
            return set()
        parents: set[str] = set()
        conn = db.connect()
        for raw in items:
            rpath = raw.get("path") or ""
            if rpath:
                rpath = db.normalize_dir_path(rpath)
            rfsid = int(raw.get("fs_id") or 0)
            row = None
            if rfsid:
                row = conn.execute("SELECT path, parent FROM files WHERE fs_id=?", (rfsid,)).fetchone()
            if row is None and rpath and rpath != "/":
                row = conn.execute("SELECT path, parent FROM files WHERE path=?", (rpath,)).fetchone()
            if row:
                parents.add(row["parent"] or "/")
        if parents:
            db.mark_dirs_dirty(parents, priority=45)
            applog.app("sync.recycle_hits", count=len(parents))
        return parents

    def _reconcile(self, parents: set[str], *, check_stop: bool = False) -> tuple[int, int, int, int, dict[str, Any]]:
        rec_timer = applog.Timer()
        db.seed_dir_sync_state()
        if parents:
            db.mark_dirs_dirty(parents, priority=40)

        deadline = time.monotonic() + SWEEP_BUDGET_SEC
        now = int(time.time())
        total_changed = 0
        total_removed = 0
        total_moved = 0
        synced_dirs = 0
        stage_counts = {"dirty": 0, "shallow": 0, "stale": 0}
        stop_reason = "completed"
        visited: set[str] = set()

        def stopped() -> bool:
            return check_stop and self._stop.is_set()

        def check_budget() -> bool:
            nonlocal stop_reason
            if stopped():
                stop_reason = "stopped"
                return False
            if synced_dirs >= SWEEP_BUDGET_DIRS:
                stop_reason = "budget_dirs"
                return False
            if time.monotonic() >= deadline:
                stop_reason = "budget_time"
                return False
            return True

        def run_batch(paths: list[str], stage: str) -> None:
            nonlocal total_changed, total_removed, total_moved, synced_dirs
            for raw in paths:
                if not check_budget():
                    break
                p = db.normalize_dir_path(raw)
                if p in visited:
                    continue
                visited.add(p)
                try:
                    res = self._reconcile_dir(p)
                except baidu.BaiduError as exc:
                    library.log_sys("sync", "skip", p, str(exc))
                    applog.app("sync.reconcile_skip", path=p, error=str(exc), level="warning")
                    continue
                synced_dirs += 1
                stage_counts[stage] += 1
                total_changed += res.changed
                total_removed += res.removed
                total_moved += res.moved

        # 1. 优先消化高优脏目录（包含 parents、回收站命中、新发现的非空子目录、冒泡父目录）
        #    允许在预算内连续消化本轮新标脏的子目录（如外部新建/移动的嵌套文件夹）
        while check_budget():
            remain = SWEEP_BUDGET_DIRS - synced_dirs
            dirty = [p for p in db.pick_dirty_dirs(min(remain, 64)) if p not in visited]
            if not dirty:
                break
            run_batch(dirty, "dirty")

        # 2. 浅层目录高频刷新（一级目录至少每小时覆核一次）
        if check_budget():
            shallow = db.pick_shallow_stale_dirs(now - SHALLOW_REFRESH_SEC, min(SHALLOW_PER_RUN, SWEEP_BUDGET_DIRS - synced_dirs))
            run_batch(shallow, "shallow")

        # 3. 按最久未同步顺序做常规全盘轮巡
        if check_budget():
            stale = db.pick_stale_dirs(SWEEP_BUDGET_DIRS - synced_dirs)
            run_batch(stale, "stale")

        remaining_dirty = db.count_dirty_dirs()
        meta = {
            "dirty_done": stage_counts["dirty"],
            "shallow_done": stage_counts["shallow"],
            "stale_done": stage_counts["stale"],
            "remaining_dirty": remaining_dirty,
            "stop_reason": stop_reason,
        }
        applog.app(
            "sync.reconcile_summary",
            synced_dirs=synced_dirs,
            changed=total_changed,
            moved=total_moved,
            removed=total_removed,
            duration_ms=rec_timer.ms(),
            **meta,
        )
        return total_changed, total_removed, total_moved, synced_dirs, meta

    def _detect_moved_missing_dirs(
        self,
        parent_path: str,
        missing: list[str],
        local_by_path: dict[str, dict[str, Any]],
        result: ReconcileResult,
    ) -> tuple[list[str], set[int]]:
        """对从父目录消失且具有真实 fs_id 的文件夹做一次 filemetas 查询，识别外部跨目录移动。"""
        missing_real_dirs: dict[int, str] = {}
        for p in missing:
            info = local_by_path.get(p)
            if info and int(info.get("isdir") or 0) == 1:
                fid = int(info.get("fs_id") or 0)
                if _is_real_fs_id(p, fid):
                    missing_real_dirs[fid] = p
        if not missing_real_dirs:
            return missing, set()

        found_ids: set[int] = set()
        moved_old_paths: set[str] = set()
        fs_ids = list(missing_real_dirs.keys())
        for i in range(0, len(fs_ids), 100):
            chunk = fs_ids[i : i + 100]
            try:
                metas = baidu.filemetas(chunk, dlink=0, thumb=0)
            except baidu.BaiduError as exc:
                applog.app("sync.filemetas_move_skip", path=parent_path, error=str(exc), level="warning")
                library.log_sys("sync", "skip", parent_path, f"目录移动探测失败: {exc}")
                return missing, set()
            for meta in metas:
                fid = int(meta.get("fs_id") or 0)
                if fid not in missing_real_dirs:
                    continue
                found_ids.add(fid)
                old_path = missing_real_dirs[fid]
                raw_new = meta.get("path") or ""
                if not raw_new:
                    continue
                new_path = db.normalize_dir_path(raw_new)
                if new_path == "/" or new_path == old_path:
                    continue
                self._ensure_ancestors_present(new_path)
                rewritten = db.rewrite_path(old_path, new_path, rebuild=False)
                new_parent = db.parent_of(new_path) or "/"
                db.mark_dir_dirty(new_path, priority=30)
                db.mark_dir_dirty(new_parent, priority=25)
                moved_old_paths.add(old_path)
                result.moved += 1
                result.changed += 1
                result.affected_parents.add(parent_path)
                result.affected_parents.add(new_parent)
                applog.app(
                    "sync.dir_migrated",
                    source="filemetas_missing",
                    fs_id=fid,
                    old_path=old_path,
                    new_path=new_path,
                    rewritten=rewritten,
                )
                library.log_sys("sync", "upsert", new_path, f"目录移动 <- {old_path}（子树 {rewritten} 项）")
        remaining = [p for p in missing if p not in moved_old_paths]
        return remaining, set(missing_real_dirs.keys()) - found_ids

    def _confirm_empty_dir(
        self,
        path: str,
        local_by_path: dict[str, dict[str, Any]],
        confirmed_absent_ids: set[int],
    ) -> tuple[bool, str]:
        """远端 list_dir 返回空但本地非空时，做低成本二次确认，兼顾清空同步与防接口异常误删。"""
        local_count = len(local_by_path)
        if path == "/":
            applog.app("sync.empty_confirm", path=path, allowed=False, reason="root_protected", local_count=local_count, level="warning")
            return False, "root_protected"
        state = db.get_dir_sync_state(path)
        if state and int(state.get("dir_empty") or 0) == 1:
            applog.app("sync.empty_confirm", path=path, allowed=True, reason="parent_dir_empty", local_count=local_count)
            return True, "parent_dir_empty"

        sample_ids: list[int] = []
        # 优先抽检有真实 fs_id 的文件，再抽检有真实 fs_id 的子目录
        for isdir_target in (0, 1):
            for p, info in local_by_path.items():
                if int(info.get("isdir") or 0) != isdir_target:
                    continue
                fid = int(info.get("fs_id") or 0)
                if fid in confirmed_absent_ids:
                    continue
                if _is_real_fs_id(p, fid):
                    sample_ids.append(fid)
                    if len(sample_ids) >= 5:
                        break
            if len(sample_ids) >= 5:
                break

        if not sample_ids and confirmed_absent_ids:
            # 抽检的真实目录已经通过 filemetas 确认不存在
            applog.app(
                "sync.empty_confirm",
                path=path,
                allowed=True,
                reason="missing_dirs_confirmed_absent",
                sample_ids=sorted(confirmed_absent_ids)[:5],
                local_count=local_count,
            )
            return True, "missing_dirs_confirmed_absent"

        if not sample_ids:
            # 全部是占位目录时，往子树里抽样最多 5 个真实文件验证
            like = path + "/%"
            rows = db.connect().execute(
                "SELECT fs_id FROM files WHERE path LIKE ? AND isdir=0 LIMIT 5",
                (like,),
            ).fetchall()
            sample_ids = [int(r["fs_id"]) for r in rows if int(r["fs_id"] or 0)]
            if not sample_ids:
                # 子树下连一个真实文件都没有，纯空占位目录可直接清理
                applog.app("sync.empty_confirm", path=path, allowed=True, reason="synthetic_only_no_files", local_count=local_count)
                return True, "synthetic_only_no_files"

        try:
            metas = baidu.filemetas(sample_ids, dlink=0, thumb=0)
        except baidu.BaiduError as exc:
            applog.app("sync.empty_confirm_error", path=path, sample_ids=sample_ids, error=str(exc), level="warning")
            return False, "filemetas_error"

        prefix = path + "/"
        for meta in metas:
            mpath = meta.get("path") or ""
            if not mpath:
                continue
            norm_mpath = db.normalize_dir_path(mpath)
            if norm_mpath.startswith(prefix):
                applog.app(
                    "sync.empty_guard_skip",
                    path=path,
                    still_present=norm_mpath,
                    sample_ids=sample_ids,
                    local_count=local_count,
                    level="warning",
                )
                return False, f"filemetas_still_present:{norm_mpath}"
        applog.app(
            "sync.empty_confirm",
            path=path,
            allowed=True,
            reason="filemetas_all_absent",
            sample_ids=sample_ids,
            local_count=local_count,
        )
        return True, "filemetas_all_absent"

    def _reconcile_dir(self, path: str) -> ReconcileResult:
        norm = db.normalize_dir_path(path)
        result = ReconcileResult(path=norm)
        remote_raw: list[dict[str, Any]] = []
        start = 0
        try:
            while True:
                page_timer = applog.Timer()
                data = baidu.list_dir(norm, start=start, limit=1000)
                items = data.get("list") or []
                applog.app(
                    "sync.reconcile_page",
                    path=norm,
                    start=start,
                    count=len(items),
                    duration_ms=page_timer.ms(),
                )
                remote_raw.extend(items)
                if len(items) < 1000:
                    break
                start += len(items)
        except baidu.BaiduError as exc:
            if norm != "/" and _is_dir_not_found(exc):
                parent = db.parent_of(norm) or "/"
                db.mark_dir_dirty(parent, priority=50)
                result.dir_missing = True
                applog.app("sync.dir_missing_bubble", path=norm, parent=parent, errno=exc.errno, level="warning")
                library.log_sys("sync", "skip", norm, f"目录远端不存在(errno={exc.errno})，已标脏父目录 {parent}")
                return result
            raise

        now = int(time.time())
        normalized_remote: list[dict[str, Any]] = []
        dir_empty_map: dict[str, int] = {}
        for raw in remote_raw:
            item = normalize_item(raw)
            if not item:
                continue
            normalized_remote.append(item)
            if item["isdir"]:
                dir_empty_map[item["path"]] = int(raw.get("dir_empty") or 0)

        remote_paths = {item["path"] for item in normalized_remote}
        log_budget = 50
        child_dir_meta: list[dict[str, Any]] = []

        with self._db_lock:
            conn = db.connect()
            local_rows = conn.execute(
                "SELECT fs_id, path, isdir, size, mtime FROM files WHERE parent=?",
                (norm,),
            ).fetchall()
            local_by_path: dict[str, dict[str, Any]] = {r["path"]: dict(r) for r in local_rows}
            existing_by_fsid = self._existing_by_fsids([item["fs_id"] for item in normalized_remote])

            # 1. 先检测外部重命名/移动（尤其是文件夹，必须先做子树前缀改写，避免孤儿残留）
            for item in normalized_remote:
                fid = int(item["fs_id"])
                ipath = item["path"]
                old = existing_by_fsid.get(fid)
                if item["isdir"]:
                    if old and int(old.get("isdir") or 0) == 1 and old["path"] != ipath:
                        old_path = old["path"]
                        old_parent = old.get("parent") or "/"
                        self._ensure_ancestors_present(ipath)
                        rewritten = db.rewrite_path(old_path, ipath, rebuild=False)
                        local_by_path.pop(old_path, None)
                        local_by_path[ipath] = {
                            "fs_id": fid,
                            "path": ipath,
                            "isdir": 1,
                            "size": 0,
                            "mtime": item["mtime"],
                        }
                        db.mark_dir_dirty(ipath, priority=30)
                        if old_parent != norm:
                            db.mark_dir_dirty(old_parent, priority=25)
                        result.moved += 1
                        result.changed += 1
                        result.affected_parents.add(old_parent)
                        result.affected_parents.add(norm)
                        applog.app(
                            "sync.dir_migrated",
                            source="list_dir",
                            fs_id=fid,
                            old_path=old_path,
                            new_path=ipath,
                            rewritten=rewritten,
                        )
                        if log_budget > 0:
                            library.log_sys("sync", "upsert", ipath, f"目录迁移 <- {old_path}（子树 {rewritten} 项）")
                            log_budget -= 1
                    elif ipath not in local_by_path:
                        result.changed += 1
                        if dir_empty_map.get(ipath, 0) == 0:
                            result.new_dirs.append(ipath)
                            db.mark_dir_dirty(ipath, priority=40)
                        if log_budget > 0:
                            library.log_sys("sync", "upsert", ipath, "发现新目录")
                            log_budget -= 1
                else:
                    if old and old["path"] != ipath:
                        old_path = old["path"]
                        old_parent = old.get("parent") or "/"
                        local_by_path.pop(old_path, None)
                        if old_parent != norm:
                            db.mark_dir_dirty(old_parent, priority=20)
                        result.moved += 1
                        result.changed += 1
                        result.affected_parents.add(old_parent)
                        result.affected_parents.add(norm)
                        if log_budget > 0:
                            library.log_sys("sync", "upsert", ipath, f"文件迁移 <- {old_path}")
                            log_budget -= 1
                    else:
                        local_item = local_by_path.get(ipath)
                        if not local_item:
                            result.changed += 1
                            if log_budget > 0:
                                library.log_sys("sync", "upsert", ipath, f"size={item['size']}")
                                log_budget -= 1
                        else:
                            diffs: list[str] = []
                            old_fid = int(local_item["fs_id"] or 0)
                            old_size = int(local_item["size"] or 0)
                            old_mtime = int(local_item["mtime"] or 0)
                            if old_fid != fid:
                                diffs.append(f"fs_id:{old_fid}->{fid}")
                            if old_size != int(item["size"] or 0):
                                diffs.append(f"size:{old_size}->{int(item['size'] or 0)}")
                            if old_mtime != int(item["mtime"] or 0):
                                diffs.append(f"mtime:{old_mtime}->{int(item['mtime'] or 0)}")
                            if diffs:
                                result.changed += 1
                                applog.app("sync.file_attr_changed", path=ipath, diffs=diffs)
                                if log_budget > 0:
                                    library.log_sys("sync", "upsert", ipath, "属性更新 " + " ".join(diffs))
                                    log_budget -= 1

            # 2. 写入远端直接子项，并把占位目录转正为真实 fs_id
            if normalized_remote:
                self._ingest(remote_raw)

            # 3. 收集子目录远端元数据（支持空目录剪枝和 remote_mtime 推进标脏）
            for item in normalized_remote:
                if not item["isdir"]:
                    continue
                ipath = item["path"]
                has_local_children = bool(
                    conn.execute("SELECT 1 FROM files WHERE parent=? LIMIT 1", (ipath,)).fetchone()
                )
                child_dir_meta.append(
                    {
                        "path": ipath,
                        "fs_id": item["fs_id"],
                        "remote_mtime": item["mtime"],
                        "dir_empty": dir_empty_map.get(ipath, 0),
                        "has_local_children": has_local_children,
                    }
                )
            if child_dir_meta:
                meta_summary = db.update_child_dir_sync_meta(child_dir_meta, now)
                if any(meta_summary.values()):
                    applog.app("sync.child_meta", path=norm, **meta_summary)

            # 4. 识别消失项：先探测消失的真实目录是否被跨目录移动，再安全删除真正缺失项
            missing = [p for p in local_by_path if p not in remote_paths]
            confirmed_absent_ids: set[int] = set()
            if missing:
                missing, confirmed_absent_ids = self._detect_moved_missing_dirs(
                    norm, missing, local_by_path, result
                )

            if missing:
                can_delete = True
                delete_reason = "增量对账发现远端已不存在"
                if not remote_paths and local_by_path:
                    can_delete, empty_reason = self._confirm_empty_dir(norm, local_by_path, confirmed_absent_ids)
                    if can_delete:
                        delete_reason = f"增量对账确认目录已清空 ({empty_reason})"
                    elif norm != "/":
                        library.log_sys("sync", "skip", norm, f"空目录防误删拦截 ({empty_reason})")
                if can_delete:
                    removed = db.delete_paths(missing, rebuild=False)
                    result.removed += removed
                    result.affected_parents.add(norm)
                    for mpath in missing[:50]:
                        library.log_sys("sync", "remove", mpath, delete_reason)

            # 5. 更新当前目录的对账时间戳与空状态
            db.touch_dir_sync(
                norm,
                synced_at=now,
                dir_empty=1 if not remote_paths else 0,
                clear_dirty=True,
            )

        if result.changed or result.removed or result.moved:
            result.affected_parents.add(norm)
        return result


syncer = Syncer()

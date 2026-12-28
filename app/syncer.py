from __future__ import annotations

import threading
import time
from typing import Any

from . import analyzer, applog, baidu, config, db, library
from .normalize import ancestors, ensure_dir, normalize_item

OVERLAP_SEC = 2 * 3600
SWEEP_DIRS = 20


class Syncer:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._running_job = False

    def status(self) -> dict[str, Any]:
        st = db.kv_get("sync.status", {}) or {}
        cfg = config.public_view()
        st["enabled"] = cfg["sync_enabled"]
        st["interval_min"] = cfg["sync_interval_min"]
        st["job_running"] = self._running_job
        return st

    def start_scheduler(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop_scheduler(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=25)
        self._thread = None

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
                        self.run_once()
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

    def run_once(self) -> dict[str, Any]:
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
            changed, parents = self._pull_recent()
            removed = self._reconcile(parents)
            if changed or removed:
                db.rebuild_dir_stats()
                analyzer.rebuild_analysis_cache()
            library.log_sys("sync", "done", "/", f"更新 {changed}，清理 {removed}", duration_ms=int(timer.ms()))
            db.kv_set(
                "sync.status",
                {
                    "state": "done",
                    "message": f"增量完成：更新 {changed}，清理 {removed}",
                    "changed": changed,
                    "removed": removed,
                    "started_at": started,
                    "finished_at": int(time.time()),
                    "watermark": started,
                },
            )
            db.kv_set("sync.watermark", started)
            applog.app(
                "sync.done",
                changed=changed,
                removed=removed,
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

    def _ingest(self, items: list[dict[str, Any]]) -> None:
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
        db.upsert_entries(entries)
        db.insert_missing_dirs([x for x in extra if x["path"] not in real])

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
                        parents.add(db.parent_of(item["path"]) or "/")
                if fresh:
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

    def _reconcile(self, parents: set[str]) -> int:
        sweep = list(parents)
        conn = db.connect()
        total_dirs = int(conn.execute("SELECT COUNT(*) AS n FROM dir_stats").fetchone()["n"] or 0)
        cursor = int(db.kv_get("sync.sweep_cursor", 0) or 0)
        if total_dirs:
            start = cursor % total_dirs
            take = min(SWEEP_DIRS, total_dirs)
            rows = conn.execute(
                "SELECT path FROM dir_stats ORDER BY path LIMIT ? OFFSET ?",
                (take, start),
            ).fetchall()
            sweep.extend(r["path"] for r in rows)
            remain = take - len(rows)
            if remain > 0:
                wrap = conn.execute(
                    "SELECT path FROM dir_stats ORDER BY path LIMIT ?",
                    (remain,),
                ).fetchall()
                sweep.extend(r["path"] for r in wrap)
            db.kv_set("sync.sweep_cursor", (start + take) % total_dirs)
        removed = 0
        seen = set()
        for path in sweep:
            if path in seen:
                continue
            seen.add(path)
            try:
                removed += self._reconcile_dir(path)
            except baidu.BaiduError as exc:
                library.log_sys("sync", "skip", path, str(exc))
                applog.app("sync.reconcile_skip", path=path, error=str(exc), level="warning")
                continue
        return removed

    def _reconcile_dir(self, path: str) -> int:
        remote_paths = set()
        start = 0
        while True:
            page_timer = applog.Timer()
            data = baidu.list_dir(path, start=start, limit=1000)
            items = data.get("list") or []
            applog.app(
                "sync.reconcile_page",
                path=path,
                start=start,
                count=len(items),
                duration_ms=page_timer.ms(),
            )
            self._ingest(items)
            for item in items:
                if item.get("path"):
                    remote_paths.add(item["path"])
            if len(items) < 1000:
                break
            start += len(items)
        local = db.connect().execute("SELECT path FROM files WHERE parent=?", (path,)).fetchall()
        missing = [r["path"] for r in local if r["path"] not in remote_paths]
        if not missing:
            return 0
        # 远端列表异常为空时，避免把整个目录误删。
        if not remote_paths and local:
            return 0
        removed = db.delete_paths(missing, rebuild=False)
        for path in missing[:50]:
            library.log_sys("sync", "remove", path, "增量对账发现远端已不存在")
        return removed


syncer = Syncer()

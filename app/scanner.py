from __future__ import annotations

import threading
import time
import traceback
from collections import deque
from typing import Any

from . import analyzer, applog, baidu, config, db
from .normalize import CATEGORY_NAMES, ancestors, ensure_dir, normalize_item

LISTALL_BLOCKED = {20020, 31064, 42213, -7, 31066, 9019}
LIST_WORKERS = 10
RECENT_LIMIT = 100


class Scanner:
    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._pause = threading.Event()
        self._pause.set()
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._db_lock = threading.Lock()
        self._recent: deque[dict[str, Any]] = deque(maxlen=RECENT_LIMIT)
        self._recent_lock = threading.Lock()
        self._pages = 0

    def status(self) -> dict[str, Any]:
        st = db.kv_get("scan.status", {}) or {}
        running = bool(self._thread and self._thread.is_alive())
        st["running"] = running
        st["paused"] = running and not self._pause.is_set()
        files = db.connect().execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN isdir=0 THEN size ELSE 0 END),0) AS bytes FROM files"
        ).fetchone()
        st["indexed_files"] = int(files["n"] or 0)
        st["indexed_bytes"] = int(files["bytes"] or 0)
        with self._recent_lock:
            st["recent"] = list(self._recent)
        st["rate"] = baidu.limiter.snapshot()
        st["rate_rules"] = baidu.RATE_RULES
        return st

    def start(self, root: str = "/", resume: bool = False) -> dict[str, Any]:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return self.status()
            self._stop.clear()
            self._pause.set()
            if not resume:
                db.reset_index()
                with self._recent_lock:
                    self._recent.clear()
                self._pages = 0
            db.kv_set(
                "scan.status",
                {
                    "state": "running",
                    "root": root or "/",
                    "strategy": db.kv_get("scan.strategy") if resume else "",
                    "message": "准备扫描",
                    "current": root or "/",
                    "started_at": int(time.time()) if not resume else (db.kv_get("scan.status", {}) or {}).get("started_at") or int(time.time()),
                    "updated_at": int(time.time()),
                    "pages": int((db.kv_get("scan.status", {}) or {}).get("pages") or 0) if resume else 0,
                    "errors": list((db.kv_get("scan.status", {}) or {}).get("errors") or []) if resume else [],
                },
            )
            applog.app("scan.start", root=root or "/", resume=resume)
            self._thread = threading.Thread(target=self._run, args=(root or "/", resume), daemon=True)
            self._thread.start()
            return self.status()

    def pause(self) -> dict[str, Any]:
        self._pause.clear()
        self._update(state="paused", message="已暂停")
        applog.app("scan.pause")
        return self.status()

    def resume_scan(self) -> dict[str, Any]:
        if self._thread and self._thread.is_alive():
            self._pause.set()
            self._update(state="running", message="继续扫描")
            return self.status()
        root = (db.kv_get("scan.status", {}) or {}).get("root") or "/"
        return self.start(root=root, resume=True)

    def stop(self) -> dict[str, Any]:
        self._stop.set()
        self._pause.set()
        self._update(state="stopped", message="已停止")
        applog.app("scan.stop")
        return self.status()

    def _wait_if_paused(self) -> bool:
        while not self._pause.is_set():
            if self._stop.is_set():
                return False
            time.sleep(0.2)
        return not self._stop.is_set()

    def _update(self, **kwargs: Any) -> None:
        st = db.kv_get("scan.status", {}) or {}
        st.update(kwargs)
        st["updated_at"] = int(time.time())
        db.kv_set("scan.status", st)

    def _remember(self, items: list[dict[str, Any]]) -> None:
        now = int(time.time())
        rows = []
        for raw in items:
            item = normalize_item(raw)
            if not item:
                continue
            rows.append(
                {
                    "path": item["path"],
                    "name": item["name"],
                    "isdir": item["isdir"],
                    "size": item["size"],
                    "category": item["category"],
                    "ts": now,
                }
            )
        if not rows:
            return
        with self._recent_lock:
            self._recent.extend(rows)

    def _ingest(self, items: list[dict[str, Any]]) -> int:
        entries = []
        extra_dirs = []
        seen_dirs = set()
        for raw in items:
            item = normalize_item(raw)
            if not item:
                continue
            entries.append(item)
            for anc in ancestors(item["path"]):
                if anc not in seen_dirs:
                    extra_dirs.append(ensure_dir(anc))
                    seen_dirs.add(anc)
        real_paths = {item["path"] for item in entries}
        with self._db_lock:
            db.upsert_entries(entries)
            db.insert_missing_dirs([item for item in extra_dirs if item["path"] not in real_paths])
        self._remember(items)
        return len(entries)

    def _bump_pages(self, current: str, message: str) -> None:
        with self._lock:
            self._pages += 1
            pages = self._pages
        self._update(pages=pages, current=current, message=message)

    def _run(self, root: str, resume: bool) -> None:
        job_token = applog.job_id_var.set(f"scan-{int(time.time())}")
        timer = applog.Timer()
        try:
            if config.load().get("demo"):
                from .demo import load_demo_index

                load_demo_index()
                db.rebuild_dir_stats()
                analyzer.rebuild_analysis_cache()
                self._update(state="done", message="演示数据已加载", strategy="demo")
                applog.app("scan.done", strategy="demo", duration_ms=timer.ms())
                return

            if not resume:
                try:
                    info = baidu.uinfo()
                    config.update(user=info)
                except baidu.BaiduError:
                    pass
                try:
                    q = baidu.quota()
                    db.kv_set("quota", q)
                except baidu.BaiduError as exc:
                    self._append_error(str(exc))

            strategy = db.kv_get("scan.strategy") if resume else None
            if not strategy:
                strategy = self._choose_strategy(root)
                db.kv_set("scan.strategy", strategy)
            self._pages = int((db.kv_get("scan.status", {}) or {}).get("pages") or 0)
            self._update(strategy=strategy, message=f"使用 {strategy} 扫描")
            applog.app("scan.strategy", strategy=strategy, root=root, resume=resume)

            if strategy == "listall":
                self._scan_listall(root, resume)
            elif strategy == "listdir":
                self._scan_listdir(root, resume)
            else:
                self._scan_category(resume)

            if self._stop.is_set():
                self._update(state="stopped", message="扫描已停止，可稍后继续")
                applog.app("scan.stopped", duration_ms=timer.ms(), pages=self._pages)
                return
            self._update(message="正在汇总目录占用")
            rebuild_timer = applog.Timer()
            db.rebuild_dir_stats()
            applog.app("scan.rebuild_dir_stats", duration_ms=rebuild_timer.ms())
            self._update(message="正在生成类型和重复文件统计")
            cache_timer = applog.Timer()
            analyzer.rebuild_analysis_cache()
            applog.app("scan.rebuild_analysis_cache", duration_ms=cache_timer.ms())
            self._update(state="done", message="扫描完成", current="")
            applog.app("scan.done", strategy=strategy, pages=self._pages, duration_ms=timer.ms())
        except Exception as exc:
            self._append_error(str(exc))
            self._update(state="error", message=f"扫描失败: {exc}")
            applog.error("scan.error", exc, duration_ms=timer.ms(), pages=self._pages)
            traceback.print_exc()
        finally:
            applog.job_id_var.reset(job_token)

    def _append_error(self, message: str) -> None:
        st = db.kv_get("scan.status", {}) or {}
        errors = list(st.get("errors") or [])
        errors.append(message)
        self._update(errors=errors[-20:])

    def _choose_strategy(self, root: str) -> str:
        try:
            page = baidu.list_all(root, start=0, limit=10, recursion=1)
            if page.get("list") is not None:
                db.kv_set("scan.listall_probe", True)
                return "listall"
        except baidu.BaiduError as exc:
            self._append_error(f"listall 不可用: {exc}")
            applog.app("scan.strategy_fallback", strategy="listall", error=str(exc), level="warning")
        try:
            baidu.category_list("1", start=0, limit=5)
            return "category"
        except baidu.BaiduError as exc:
            self._append_error(f"分类扫描不可用: {exc}")
            applog.app("scan.strategy_fallback", strategy="category", error=str(exc), level="warning")
        try:
            baidu.list_dir(root, start=0, limit=10)
            return "listdir"
        except baidu.BaiduError as exc:
            raise baidu.BaiduError(
                "无法列出网盘文件。请确认已完成全盘授权，或应用具备访问根目录的权限。"
            ) from exc

    def _scan_listall(self, root: str, resume: bool) -> None:
        start = int(db.kv_get("scan.cursor", 0) or 0) if resume else 0
        while self._wait_if_paused():
            page_timer = applog.Timer()
            page = baidu.list_all(root, start=start, limit=1000, recursion=1)
            items = page.get("list") or []
            self._ingest(items)
            applog.app(
                "scan.page",
                strategy="listall",
                start=start,
                count=len(items),
                has_more=int(page.get("has_more") or 0),
                duration_ms=page_timer.ms(),
            )
            has_more = int(page.get("has_more") or 0)
            cursor = int(page.get("cursor") or 0)
            self._bump_pages(items[-1]["path"] if items else root, f"递归扫描中，已处理 {self._pages} 页")
            db.kv_set("scan.cursor", cursor if has_more else 0)
            if not has_more:
                break
            start = cursor

    def _claim_dir(self) -> str | None:
        with self._db_lock:
            with db.tx() as c:
                row = c.execute(
                    "SELECT path FROM scan_queue WHERE status='pending' ORDER BY path LIMIT 1"
                ).fetchone()
                if not row:
                    return None
                c.execute("UPDATE scan_queue SET status='running' WHERE path=?", (row["path"],))
                return row["path"]

    def _queue_counts(self) -> tuple[int, int]:
        row = db.connect().execute(
            """
            SELECT
              SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) AS pending,
              SUM(CASE WHEN status='running' THEN 1 ELSE 0 END) AS running
            FROM scan_queue
            """
        ).fetchone()
        return int(row["pending"] or 0), int(row["running"] or 0)

    def _scan_one_dir(self, path: str) -> None:
        start = 0
        self._update(current=path, message=f"正在扫描 {path}")
        while self._wait_if_paused():
            page_timer = applog.Timer()
            data = baidu.list_dir(path, start=start, limit=1000)
            items = data.get("list") or []
            self._ingest(items)
            applog.app(
                "scan.page",
                strategy="listdir",
                path=path,
                start=start,
                count=len(items),
                duration_ms=page_timer.ms(),
            )
            children = []
            for item in items:
                if int(item.get("isdir") or 0) and item.get("path"):
                    children.append(item["path"])
            if children:
                with self._db_lock:
                    with db.tx() as c:
                        c.executemany(
                            "INSERT OR IGNORE INTO scan_queue(path, status) VALUES(?, 'pending')",
                            [(child,) for child in children],
                        )
            self._bump_pages(path, f"并发目录扫描中，已处理 {self._pages} 页")
            if len(items) < 1000:
                break
            start += len(items)
        with self._db_lock:
            with db.tx() as c:
                c.execute("UPDATE scan_queue SET status='done' WHERE path=?", (path,))

    def _scan_listdir(self, root: str, resume: bool) -> None:
        if not resume:
            with self._db_lock:
                with db.tx() as c:
                    c.execute("DELETE FROM scan_queue")
                    c.execute("INSERT INTO scan_queue(path, status) VALUES(?, 'pending')", (root,))
        else:
            with self._db_lock:
                with db.tx() as c:
                    c.execute("UPDATE scan_queue SET status='pending' WHERE status='running'")

        def worker() -> None:
            while self._wait_if_paused():
                path = self._claim_dir()
                if path is None:
                    pending, running = self._queue_counts()
                    if pending == 0 and running == 0:
                        return
                    time.sleep(0.05)
                    continue
                try:
                    self._scan_one_dir(path)
                except Exception:
                    with self._db_lock:
                        with db.tx() as c:
                            c.execute("UPDATE scan_queue SET status='pending' WHERE path=?", (path,))
                    raise

        threads = [threading.Thread(target=worker, daemon=True) for _ in range(LIST_WORKERS)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

    def _scan_category(self, resume: bool) -> None:
        categories = ["1", "2", "3", "4", "5", "6", "7"]
        done = set(db.kv_get("scan.category_done", []) or []) if resume else set()
        for cat in categories:
            if cat in done:
                continue
            start = int(db.kv_get(f"scan.category_cursor.{cat}", 0) or 0) if resume else 0
            cat_name = CATEGORY_NAMES.get(int(cat), cat)
            while self._wait_if_paused():
                page_timer = applog.Timer()
                page = baidu.category_list(cat, start=start, limit=1000)
                items = page.get("list") or []
                applog.app(
                    "scan.page",
                    strategy="category",
                    file_category=cat,
                    start=start,
                    count=len(items),
                    has_more=int(page.get("has_more") or 0),
                    duration_ms=page_timer.ms(),
                )
                for item in items:
                    item.setdefault("isdir", 0)
                    item.setdefault("category", int(cat))
                self._ingest(items)
                has_more = int(page.get("has_more") or 0)
                cursor = int(page.get("cursor") or 0)
                current = items[-1].get("path") if items else f"分类 {cat_name}"
                self._bump_pages(
                    current,
                    f"按类型扫描 {cat_name}，第 {self._pages} 页，本页 {len(items)} 条",
                )
                db.kv_set(f"scan.category_cursor.{cat}", cursor if has_more else 0)
                if not has_more:
                    break
                start = cursor if cursor else start + max(len(items), 1)
            done.add(cat)
            db.kv_set("scan.category_done", sorted(done))


scanner = Scanner()

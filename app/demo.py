from __future__ import annotations

import random
import time

from . import db
from .normalize import ensure_dir

TREE = [
    ("/电影", [("流浪地球.mkv", 18.6), ("沙丘2.mkv", 22.4), ("奥本海默.mp4", 12.1), ("备份/流浪地球.mkv", 18.6)]),
    ("/剧集/三体", [(f"E{i:02d}.mp4", 1.8) for i in range(1, 31)]),
    ("/剧集/下载未看", [(f"raw_{i:02d}.ts", 3.4) for i in range(1, 16)]),
    ("/手机备份/相册/2022", [(f"IMG_{i:04d}.jpg", 0.008) for i in range(1, 401)]),
    ("/手机备份/相册/2023", [(f"IMG_{i:04d}.jpg", 0.009) for i in range(1, 501)]),
    ("/手机备份/相册/2024", [(f"IMG_{i:04d}.heic", 0.006) for i in range(1, 351)]),
    ("/手机备份/视频", [(f"VID_{i:03d}.mp4", 0.45) for i in range(1, 81)]),
    ("/工作资料/项目归档", [("设计稿.zip", 6.2), ("设计稿_副本.zip", 6.2), ("会议录像.mp4", 4.8), ("需求文档.pdf", 0.04)]),
    ("/工作资料/安装包", [("windows.iso", 5.7), ("office.iso", 3.1), ("driver.exe", 0.8), ("旧版本安装包.zip", 2.4)]),
    ("/下载", [("ubuntu-24.04.iso", 6.1), ("game-setup.exe", 12.8), ("dataset.tar.gz", 9.5), ("tmp_download.crdownload", 1.2)]),
    ("/游戏", [("steam_backup_part1.rar", 28.0), ("steam_backup_part2.rar", 27.4), ("mods.zip", 3.3)]),
    ("/音乐", [(f"track_{i:03d}.flac", 0.06) for i in range(1, 121)]),
    ("/文档", [("论文.pdf", 0.02), ("合同扫描件.pdf", 0.15), ("笔记.md", 0.001), ("发票.zip", 0.4)]),
    ("/虚拟机", [("win10.vmdk", 64.0), ("ubuntu.qcow2", 22.5), ("snapshot.vmsn", 3.2)]),
    ("/监控录像/2023", [(f"cam_{i:03d}.mp4", 2.2) for i in range(1, 41)]),
    ("/监控录像/2024", [(f"cam_{i:03d}.mp4", 2.4) for i in range(1, 51)]),
    ("/我的应用数据/示例应用", [("cache.bin", 1.1), ("log.txt", 0.02)]),
    ("/空文件夹/待清理", []),
]


def _fsid(path: str) -> int:
    return abs(hash(path)) % (10**12) + 10**8


def load_demo_index() -> None:
    random.seed(18)
    db.reset_index()
    now = int(time.time())
    entries = [ensure_dir("/")]
    total_gb = 0.0
    for folder, files in TREE:
        parts = folder.strip("/").split("/")
        acc = ""
        for part in parts:
            acc += "/" + part
            entries.append(ensure_dir(acc))
        for name, size_gb in files:
            rel = name
            parent = folder
            if "/" in name:
                sub, fname = name.split("/", 1)
                parent = folder + "/" + sub
                entries.append(ensure_dir(parent))
                rel = fname
            path = parent + "/" + rel
            size = int(size_gb * 1024**3)
            total_gb += size_gb
            ext = rel.rsplit(".", 1)[-1].lower() if "." in rel else ""
            category = 6
            if ext in {"mkv", "mp4", "ts", "mov"}:
                category = 1
            elif ext in {"flac", "mp3", "wav"}:
                category = 2
            elif ext in {"jpg", "jpeg", "png", "heic"}:
                category = 3
            elif ext in {"pdf", "md", "txt", "doc", "docx"}:
                category = 4
            elif ext in {"exe", "apk", "iso"}:
                category = 5
            age_days = random.randint(20, 1400)
            md5 = f"{abs(hash(path + str(size))):032x}"[:32]
            if "副本" in rel or rel in {"流浪地球.mkv", "设计稿.zip"}:
                md5 = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" if "流浪地球" in rel else "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
            entries.append(
                {
                    "fs_id": _fsid(path),
                    "path": path,
                    "name": rel,
                    "parent": parent,
                    "isdir": 0,
                    "size": size,
                    "category": category,
                    "md5": md5,
                    "ext": ext,
                    "ctime": now - age_days * 86400,
                    "mtime": now - age_days * 86400,
                }
            )
    db.upsert_entries(entries)
    used = int(total_gb * 1024**3)
    db.kv_set(
        "quota",
        {
            "total": 18 * 1024**4,
            "used": max(used, int(17 * 1024**4 * 0.12)),
            "free": 18 * 1024**4 - used,
            "expire": False,
            "demo_note": "演示数据按样例文件估算，用于预览界面；真实扫描后会显示账号实际容量。",
        },
    )
    db.kv_set(
        "scan.status",
        {
            "state": "done",
            "strategy": "demo",
            "message": "演示数据已加载",
            "root": "/",
            "pages": 1,
            "errors": [],
        },
    )

from __future__ import annotations

import json
import os
import threading
import time
from typing import Any

from .paths import CONFIG_PATH, DATA_DIR

_lock = threading.Lock()


class ConfigError(RuntimeError):
    pass


AUTH_FIELDS = {
    "app_key": "",
    "app_secret": "",
    "redirect_uri": "oob",
    "access_token": "",
    "refresh_token": "",
    "expires_at": 0,
    "scope": "",
    "authorized_paths": [],
    "auth_mode": "",
    "demo": False,
    "user": {},
}

THEMES = (
    "sumo",
    "qingkong",
    "yehang",
    "shatao",
    "qingci",
    "shimo",
    "xinhao",
    "huining",
    "maofan",
    "maoye",
    "taotu",
    "taoye",
    "wulan",
    "muzi",
    "shibai",
    "shiye",
    "qianning",
    "bowu",
    "muhui",
    "qiantai",
    "mulv",
    "mufen",
    "mulan",
    "muxing",
    "muou",
    "muqing",
    "songyan",
    "mucha",
    "zhihui",
    "yanlan",
)
DEFAULT_THEME = "qianning"


def normalize_theme(value: Any) -> str:
    theme = str(value or DEFAULT_THEME).strip()
    return theme if theme in THEMES else DEFAULT_THEME


DEFAULTS: dict[str, Any] = {
    "app_key": "",
    "app_secret": "",
    "redirect_uri": "oob",
    "access_token": "",
    "refresh_token": "",
    "expires_at": 0,
    "scope": "",
    "authorized_paths": [],
    "auth_mode": "",
    "demo": False,
    "user": {},
    "page_size": 100,
    "preview_enabled": False,
    "list_preview_enabled": False,
    "click_preview_enabled": True,
    "list_mode": "list",
    "browse_mode": "tree",
    "photo_group": "date",
    "photo_size": "small",
    "sync_enabled": True,
    "sync_interval_min": 30,
    "browse_silent_sync": True,
    "api_log_enabled": True,
    "site_password": "",
    "theme": DEFAULT_THEME,
}


def _ensure_private() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(DATA_DIR, 0o700)
    except OSError:
        pass


def load() -> dict[str, Any]:
    _ensure_private()
    if not CONFIG_PATH.exists():
        return dict(DEFAULTS)
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError("配置读取失败") from exc
    if not isinstance(data, dict):
        raise ConfigError("配置格式无效")
    merged = dict(DEFAULTS)
    merged.update(data)
    if "list_preview_enabled" not in data and "preview_enabled" in data:
        merged["list_preview_enabled"] = bool(data.get("preview_enabled"))
    if "click_preview_enabled" not in data:
        merged["click_preview_enabled"] = True
    merged["preview_enabled"] = bool(merged.get("list_preview_enabled"))
    merged["theme"] = normalize_theme(merged.get("theme"))
    return merged


def save(cfg: dict[str, Any]) -> None:
    _ensure_private()
    tmp = CONFIG_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass


def update(**kwargs: Any) -> dict[str, Any]:
    with _lock:
        cfg = load()
        cfg.update(kwargs)
        save(cfg)
        return cfg


def public_view(cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = cfg or load()
    token = cfg.get("access_token") or ""
    secret = cfg.get("app_secret") or ""
    return {
        "app_key": cfg.get("app_key") or "",
        "has_secret": bool(secret),
        "redirect_uri": cfg.get("redirect_uri") or "oob",
        "authorized": bool(token) or bool(cfg.get("demo")),
        "demo": bool(cfg.get("demo")),
        "auth_mode": cfg.get("auth_mode") or "",
        "expires_at": cfg.get("expires_at") or 0,
        "expires_in": max(0, int(cfg.get("expires_at") or 0) - int(time.time())),
        "scope": cfg.get("scope") or "",
        "authorized_paths": cfg.get("authorized_paths") or [],
        "token_preview": (token[:6] + "…" + token[-4:]) if len(token) > 12 else ("已保存" if token else ""),
        "user": cfg.get("user") or {},
        "page_size": int(cfg.get("page_size") or 100),
        "preview_enabled": bool(cfg.get("list_preview_enabled", cfg.get("preview_enabled"))),
        "list_preview_enabled": bool(cfg.get("list_preview_enabled", cfg.get("preview_enabled"))),
        "click_preview_enabled": bool(cfg.get("click_preview_enabled", True)),
        "list_mode": cfg.get("list_mode") or "list",
        "browse_mode": cfg.get("browse_mode") or "tree",
        "photo_group": cfg.get("photo_group") if cfg.get("photo_group") in {"date", "dir"} else "date",
        "photo_size": cfg.get("photo_size") if cfg.get("photo_size") in {"small", "medium", "large"} else "small",
        "sync_enabled": bool(cfg.get("sync_enabled", True)),
        "sync_interval_min": int(cfg.get("sync_interval_min") or 30),
        "browse_silent_sync": bool(cfg.get("browse_silent_sync", True)),
        "api_log_enabled": bool(cfg.get("api_log_enabled", True)),
        "site_password_set": bool(cfg.get("site_password")),
        "theme": normalize_theme(cfg.get("theme")),
    }


def clear_auth() -> dict[str, Any]:
    return update(
        access_token="",
        refresh_token="",
        expires_at=0,
        scope="",
        authorized_paths=[],
        auth_mode="",
        demo=False,
        user={},
    )


def clear_password_and_auth() -> dict[str, Any]:
    payload = dict(AUTH_FIELDS)
    payload["site_password"] = ""
    return update(**payload)


def password_ready(cfg: dict[str, Any] | None = None) -> bool:
    cfg = cfg or load()
    return bool(cfg.get("site_password"))


def auth_config_ready(cfg: dict[str, Any] | None = None) -> bool:
    cfg = cfg or load()
    return bool(cfg.get("app_key") and cfg.get("app_secret"))

"""配置读写：下载目录、浏览器选择、并发数。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = APP_DIR / "config.json"
DB_FILE = APP_DIR / "history.db"
LOG_DIR = APP_DIR / "logs"

DEFAULTS: dict[str, Any] = {
    "download_dir": str(Path.home() / "Downloads" / "视频解析"),
    "browser": "edge",
    "max_concurrent": 2,
    "filename_with_author": True,
    "save_cover": False,
}

BROWSER_CHOICES = [
    {"value": "edge", "label": "Edge"},
    {"value": "chrome", "label": "Chrome"},
    {"value": "firefox", "label": "Firefox"},
    {"value": "", "label": "不读取浏览器登录状态"},
]


def load() -> dict[str, Any]:
    cfg = dict(DEFAULTS)
    if CONFIG_FILE.exists():
        try:
            saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                cfg.update({k: v for k, v in saved.items() if k in DEFAULTS})
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def save(patch: dict[str, Any]) -> dict[str, Any]:
    cfg = load()
    cfg.update({k: v for k, v in patch.items() if k in DEFAULTS})
    CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return cfg


def reset() -> dict[str, Any]:
    """删掉配置文件，回到默认设置。"""
    try:
        CONFIG_FILE.unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass
    return dict(DEFAULTS)

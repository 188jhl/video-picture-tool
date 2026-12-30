"""配置读写：下载目录、浏览器选择、并发数。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

# 工具根目录按本文件位置推算，换电脑、换盘符都不用改路径
APP_DIR = Path(__file__).resolve().parent.parent
CONFIG_FILE = APP_DIR / "config.json"
DB_FILE = APP_DIR / "history.db"
LOG_DIR = APP_DIR / "logs"

# 默认下载目录落在当前用户的下载文件夹下，不写死某个盘
DEFAULTS: dict[str, Any] = {
    "download_dir": str(Path.home() / "Downloads" / "视频解析"),
    "browser": "edge",
    "max_concurrent": 2,
    "filename_with_author": True,
    "save_cover": False,
}

# value 为空串表示不读取任何浏览器登录状态，对应最后一项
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
            # 只认 DEFAULTS 里已有的键，配置文件里的多余字段直接忽略
                cfg.update({k: v for k, v in saved.items() if k in DEFAULTS})
        # 配置文件损坏或读不到时静默回默认，保证服务还能起来
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def save(patch: dict[str, Any]) -> dict[str, Any]:
    cfg = load()
    cfg.update({k: v for k, v in patch.items() if k in DEFAULTS})
    # ensure_ascii=False 保留中文目录名，便于用户直接看懂配置文件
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

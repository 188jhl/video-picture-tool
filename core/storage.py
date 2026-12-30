"""下载记录：本地 SQLite，记录每条任务从解析到下载的状态。"""
from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from typing import Any

from .config import DB_FILE

# 读写共用一把锁串行化：sqlite3 连接不能跨线程复用，这里每次现开现关
_LOCK = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id          TEXT PRIMARY KEY,
    url         TEXT NOT NULL,
    platform    TEXT,
    title       TEXT,
    author      TEXT,
    cover       TEXT,
    quality     TEXT,
    status      TEXT NOT NULL,
    progress    REAL DEFAULT 0,
    speed       TEXT,
    file_path   TEXT,
    error       TEXT,
    created_at  TEXT,
    finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at DESC);
CREATE TABLE IF NOT EXISTS favorites (
    key         TEXT PRIMARY KEY,
    platform    TEXT NOT NULL,
    uid         TEXT NOT NULL,
    name        TEXT,
    avatar      TEXT,
    url         TEXT NOT NULL,
    created_at  TEXT
);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    DB_FILE.parent.mkdir(parents=True, exist_ok=True)
    with _LOCK, _connect() as conn:
        conn.executescript(_SCHEMA)


def create(task: dict[str, Any]) -> None:
    with _LOCK, _connect() as conn:
        conn.execute(
            """INSERT INTO tasks
               (id, url, platform, title, author, cover, quality, status,
                progress, speed, file_path, error, created_at, finished_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                task["id"], task["url"], task.get("platform"), task.get("title"),
                task.get("author"), task.get("cover"), task.get("quality"),
                task.get("status", "queued"), task.get("progress", 0),
                task.get("speed"), task.get("file_path"), task.get("error"),
                task.get("created_at") or datetime.now().isoformat(timespec="seconds"),
                task.get("finished_at"),
            ),
        )


# 列名由调用方的关键字参数拼进 SQL，值仍走占位符；调用方只传表里已有的列
def update(task_id: str, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k}=?" for k in fields)
    with _LOCK, _connect() as conn:
        conn.execute(f"UPDATE tasks SET {cols} WHERE id=?", (*fields.values(), task_id))


def list_tasks(limit: int = 200) -> list[dict[str, Any]]:
    with _LOCK, _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def get(task_id: str) -> dict[str, Any] | None:
    with _LOCK, _connect() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return dict(row) if row else None


def delete(task_id: str) -> None:
    with _LOCK, _connect() as conn:
        conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))


# 只清终态记录，queued/downloading 保留，免得把正在下的任务从界面抹掉
def clear_finished() -> int:
    with _LOCK, _connect() as conn:
        cur = conn.execute("DELETE FROM tasks WHERE status IN ('done','failed','cancelled')")
        return cur.rowcount


def clear_all() -> int:
    """清空全部记录，交给别人使用前调用。"""
    with _LOCK:
        conn = _connect()
        try:
            cur = conn.execute("DELETE FROM tasks")
            conn.execute("DELETE FROM favorites")
            # 这里没用 with conn 管理事务，必须自己 commit，否则删除不落盘
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()


def vacuum() -> None:
    """重建数据库文件，把删除后留下的空页真正丢掉。

    DELETE 只是把页标记为可用，旧内容还留在文件里；VACUUM 会按现有数据
    重写整个文件，交给别人之前才不会从文件里翻出旧记录。
    """
    with _LOCK:
        conn = _connect()
        conn.isolation_level = None      # VACUUM 不能在事务里执行
        try:
            conn.execute("VACUUM")
        finally:
            conn.close()


# ---------- 收藏的博主 ----------

# 主键是「平台:uid」，同一个人重复收藏走 upsert，只更新名称、头像和链接
def add_favorite(item: dict[str, Any]) -> None:
    key = f"{item['platform']}:{item['uid']}"
    with _LOCK, _connect() as conn:
        conn.execute(
            """INSERT INTO favorites (key, platform, uid, name, avatar, url, created_at)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(key) DO UPDATE SET
                 name=excluded.name, avatar=excluded.avatar, url=excluded.url""",
            (
                key, item["platform"], item["uid"], item.get("name"),
                item.get("avatar"), item["url"],
                datetime.now().isoformat(timespec="seconds"),
            ),
        )


def list_favorites() -> list[dict[str, Any]]:
    with _LOCK, _connect() as conn:
        rows = conn.execute("SELECT * FROM favorites ORDER BY created_at DESC").fetchall()
    return [dict(r) for r in rows]


def remove_favorite(key: str) -> None:
    with _LOCK, _connect() as conn:
        conn.execute("DELETE FROM favorites WHERE key=?", (key,))

"""任务队列：每条下载任务独立线程，状态随时可查。"""
from __future__ import annotations

import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from . import config, downloader, storage
from .downloader import ParseError

log = logging.getLogger("video_tool.tasks")


class TaskRunner:
    def __init__(self) -> None:
        # 并发上限在建池时定死，运行中改设置要重启服务才生效
        self._pool = ThreadPoolExecutor(max_workers=config.load()["max_concurrent"])
        self._cancel: set[str] = set()
        self._lock = threading.Lock()

    def submit(self, meta: dict[str, Any], quality: str) -> str:
        task_id = uuid.uuid4().hex[:12]
        # 先落库再入队：界面轮询任务列表时能立刻看到这条 queued 记录
        storage.create({
            "id": task_id,
            "url": meta["url"],
            "platform": meta.get("platform"),
            "title": meta.get("title"),
            "author": meta.get("author"),
            "cover": meta.get("cover"),
            "quality": quality,
            "status": "queued",
        })
        self._pool.submit(self._run, task_id, meta["url"], quality, meta.get("author") or "")
        return task_id

    def _run(self, task_id: str, url: str, quality: str, author: str = "") -> None:
        # 每条任务开始时重新读配置，下载目录改了不必重启服务
        cfg = config.load()
        storage.update(task_id, status="downloading", progress=0.0)
        try:
            if task_id in self._cancel:
                storage.update(task_id, status="cancelled", error="已取消")
                return

            # 取消在这里生效：进度回调抛 ParseError，打断解析库的下载循环
            def on_progress(pct: float, speed: str) -> None:
                if task_id in self._cancel:
                    raise ParseError("已取消")
                storage.update(task_id, progress=round(pct, 1), speed=speed)

            path = downloader.download(
                url,
                quality=quality,
                out_dir=cfg["download_dir"],
                browser=cfg.get("browser") or None,
                cookiefile=downloader.cookiefile_for(url),
                with_author=cfg.get("filename_with_author", True),
                author=author,
                on_progress=on_progress,
            )
            storage.update(
                task_id,
                status="done",
                progress=100.0,
                speed=None,
                file_path=path,
                finished_at=datetime.now().isoformat(timespec="seconds"),
            )
            log.info("任务 %s 下载完成｜文件=%s", task_id, path)
        # 约定：message 恰好是「已取消」记为 cancelled，其余解析失败记 failed
        except ParseError as exc:
            status = "cancelled" if exc.message == "已取消" else "failed"
            storage.update(task_id, status=status, error=exc.message)
            log.warning("任务 %s 结束｜状态=%s｜原因=%s", task_id, status, exc.message)
        except Exception as exc:  # 未预期异常也要落到用户可见的状态
            log.exception("任务 %s 异常", task_id)
            storage.update(task_id, status="failed", error=f"下载中断：{exc}")

    # 只登记取消意图并立刻改状态；正在跑的线程要到下次进度回调才真正停下
    def cancel(self, task_id: str) -> None:
        with self._lock:
            self._cancel.add(task_id)
        storage.update(task_id, status="cancelled", error="已取消")

    # 重试是用原元信息新建一条任务（新 id），旧记录保留，便于对照失败原因
    def retry(self, task_id: str) -> str | None:
        task = storage.get(task_id)
        if not task:
            return None
        return self.submit(
            {
                "url": task["url"],
                "platform": task.get("platform"),
                "title": task.get("title"),
                "author": task.get("author"),
                "cover": task.get("cover"),
            },
            task.get("quality") or "best",
        )

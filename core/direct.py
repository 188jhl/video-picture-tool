"""直链下载的公共部分：断点续传、重试、进度上报。

抖音、微博、快手都是拿到一个直链后直接下载，逻辑一样，抽出来共用。
"""
from __future__ import annotations

import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable

from .errors import ParseError

CHUNK = 256 * 1024


def fmt_speed(speed: float) -> str:
    units = ["B/s", "KB/s", "MB/s", "GB/s"]
    value = float(speed)
    for unit in units:
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB/s"


def fetch_to_file(
    urls: str | list[str],
    target: Path,
    *,
    headers: dict[str, str] | None = None,
    on_progress: Callable[[float, str], None] | None = None,
    attempts: int = 3,
) -> int:
    """把直链下载到 target。多个地址时依次换源重试。

    平台的 CDN 偶尔会直接断连，所以失败后接着已收到的字节续传，
    而不是从头再来。
    """
    candidates = [urls] if isinstance(urls, str) else list(urls)
    if not candidates:
        raise ParseError("没有可用的下载地址。")
    base = dict(headers or {})
    last_error: Exception | None = None

    for index, url in enumerate(candidates):
        for attempt in range(attempts):
            existing = target.stat().st_size if target.exists() else 0
            sent = dict(base)
            if existing:
                sent["Range"] = f"bytes={existing}-"
            try:
                req = urllib.request.Request(url, headers=sent)
                with urllib.request.urlopen(req, timeout=60) as resp:
                    mode = "ab" if (existing and resp.status == 206) else "wb"
                    if mode == "wb":
                        existing = 0
                    length = resp.headers.get("Content-Length")
                    total = int(length) + existing if length else 0
                    done = existing
                    started = time.time()
                    with open(target, mode) as fh:
                        while True:
                            chunk = resp.read(CHUNK)
                            if not chunk:
                                break
                            fh.write(chunk)
                            done += len(chunk)
                            if on_progress:
                                elapsed = max(time.time() - started, 0.1)
                                pct = (done / total * 100) if total else 99.0
                                on_progress(min(pct, 99.0), fmt_speed((done - existing) / elapsed))
                if total and done < total:
                    last_error = OSError(f"只收到 {done}/{total} 字节")
                else:
                    return done
            except urllib.error.HTTPError as exc:
                if exc.code == 416 and existing:
                    return existing
                last_error = exc
                if exc.code in (403, 404, 410):
                    break  # 这个源不行，换下一个
            except Exception as exc:  # 连接重置、超时等
                last_error = exc
            if attempt < attempts - 1:
                time.sleep(1.5 * (attempt + 1))
        if index < len(candidates) - 1:
            # 换源前把半截文件清掉，避免两个源的内容混在一起
            target.unlink(missing_ok=True)

    raise ParseError(f"视频下载没有完成：{last_error}")

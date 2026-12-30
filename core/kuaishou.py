"""快手：读手机分享页里的数据，不需要登录。

快手的网页版要登录才给播放地址，但手机分享页会把视频信息直接写在页面里，
其中 mainMvUrls 就是原始上传文件的直链，没有水印，也不需要任何凭证。

分享短链要先跟着跳转拿到作品编号，再取手机页。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .direct import fetch_to_file
from .errors import ParseError

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
PAGE = "https://m.gifshow.com/fw/photo/{pid}"
HEADERS = {"User-Agent": MOBILE_UA, "Referer": "https://m.gifshow.com/"}

_ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')
# 作品编号是 11 位左右的字母数字混合串
_PHOTO_RE = re.compile(r"(?:short-video|photo|fw/photo)/([A-Za-z0-9_\-]{6,})")
_ID_IN_TEXT = re.compile(r'"photoId"\s*:\s*"([A-Za-z0-9_\-]{6,})"')


def safe_name(text: str, limit: int = 80) -> str:
    cleaned = _ILLEGAL.sub("_", (text or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return cleaned[:limit] or "未命名"


def _clean_title(desc: str) -> str:
    text = (desc or "").strip()
    if not text:
        return "未命名"
    first = text.splitlines()[0].strip()
    first = re.sub(r"(?:\s*#[^\s#]{1,30})+\s*$", "", first).strip()
    return first or text


def _open(url: str, *, timeout: int = 30):
    req = urllib.request.Request(url, headers=HEADERS)
    return urllib.request.urlopen(req, timeout=timeout)


def resolve_id(url: str) -> str:
    """从各种形式的快手链接里取出作品编号。"""
    found = _PHOTO_RE.search(url)
    if found:
        return found.group(1)

    # 短链（v.kuaishou.com/xxx、www.kuaishou.com/f/xxx）要跟着跳转
    try:
        with _open(url, timeout=25) as resp:
            final = resp.geturl()
            body = resp.read(600000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        raise ParseError(f"快手链接打不开（{exc.code}），请确认链接是否完整。") from exc
    except Exception as exc:
        raise ParseError(f"快手链接打不开：{exc}") from exc

    for text in (final, body):
        found = _PHOTO_RE.search(text)
        if found:
            return found.group(1)
    found = _ID_IN_TEXT.search(body)
    if found:
        return found.group(1)
    raise ParseError("没有从链接里取到快手作品编号，请复制完整的分享链接再试。")


def _find_photo(node: Any) -> dict[str, Any] | None:
    """页面数据的外层键名会变化，直接找带视频地址的那一层。"""
    if isinstance(node, dict):
        # 认标志字段而不是固定键路径：页面外层结构改版时这里不用跟着改
        if node.get("mainMvUrls"):
            return node
        for value in node.values():
            found = _find_photo(value)
            if found:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _find_photo(value)
            if found:
                return found
    return None


def fetch_photo(url: str) -> dict[str, Any]:
    pid = resolve_id(url)
    try:
        with _open(PAGE.format(pid=pid)) as resp:
            html = resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        raise ParseError(f"快手分享页打不开（{exc.code}），请稍后重试。") from exc
    except Exception as exc:
        raise ParseError(f"快手分享页打不开：{exc}") from exc

    marker = html.find("window.INIT_STATE")
    if marker < 0:
        raise ParseError("快手分享页的数据结构变了，暂时取不到视频信息。")
    start = html.find("{", marker)
    if start < 0:
        raise ParseError("快手分享页的数据结构变了，暂时取不到视频信息。")
    try:
        # JSON 后面还跟着别的脚本，raw_decode 只取第一个完整对象
        state, _ = json.JSONDecoder().raw_decode(html[start:])
    except ValueError as exc:
        raise ParseError("快手分享页的数据读不出来，请稍后重试。") from exc

    photo = _find_photo(state)
    if not photo:
        raise ParseError("这条快手内容里没有视频，可能是图集、已删除或设为私密。")
    return photo


def probe(url: str) -> dict[str, Any]:
    photo = fetch_photo(url)
    # mainMvUrls 是同一条原片的多个 CDN 地址，下载时第一个失败可换下一个
    urls = [item.get("url") for item in (photo.get("mainMvUrls") or []) if item.get("url")]
    if not urls:
        raise ParseError("没有取到视频地址，这条内容可能不支持下载。")

    covers = [item.get("url") for item in (photo.get("coverUrls") or []) if item.get("url")]
    duration = int((photo.get("duration") or 0) / 1000)
    # 竖屏视频的高度会大于宽度，清晰度按短边说才符合习惯（720×1280 记作 720P）
    sides = [int(photo.get("width") or 0), int(photo.get("height") or 0)]
    height = min(s for s in sides if s) if any(sides) else 0

    return {
        "url": url,
        "platform": "kuaishou",
        "platform_label": "快手",
        "title": _clean_title(photo.get("caption") or ""),
        "author": photo.get("userName") or "",
        "cover": covers[0] if covers else "",
        "duration": duration,
        "max_height": height,
        # 快手只给原片直链，没有清晰度阶梯，所以清晰度列表只有一档
        "qualities": [{"id": "best", "label": "无水印原片"}],
        "direct_urls": urls,
    }


def download(
    url: str,
    *,
    out_dir: str,
    quality: str = "best",
    with_author: bool = True,
    on_progress: Callable[[float, str], None] | None = None,
) -> str:
    meta = probe(url)
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    parts = ["快手"]
    if with_author and meta.get("author"):
        parts.append(meta["author"])
    parts.append(meta["title"])
    target = Path(out_dir) / (safe_name("_".join(parts)) + ".mp4")
    tmp = Path(str(target) + ".part")

    try:
        size = fetch_to_file(
            meta["direct_urls"], tmp, headers=HEADERS, on_progress=on_progress
        )
        if size == 0:
            raise ParseError("下载完成但没有拿到文件内容，请稍后重试。")
        # 重复下载同一条时覆盖旧文件，不产生「xxx(1).mp4」这种副本
        target.unlink(missing_ok=True)
        tmp.replace(target)
    # 失败就清掉 .part，免得下次续传接在半截坏文件后面
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

    if on_progress:
        on_progress(100.0, "")
    return str(target)

"""微信视频号：从本机微信取地址，下载后在本机还原。

视频号的分享页只给标题、作者、封面，不给视频地址。真正的地址和解密密钥
在电脑版微信播放视频时会留在播放进程的内存里，所以这里的做法是：

    在电脑版微信里播放视频 → 工具读取内存拿到地址和密钥 → 下载 → 还原

视频文件只有开头 128KB 被处理过，其余是正常数据，还原后即可正常播放。
整个过程只读取本机内存，不修改微信、不装证书、不改系统代理。
"""
from __future__ import annotations

import json
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .errors import ParseError
from .textsafe import safe_obj, safe_text
from .wx_isaac import ENCRYPTED_SIZE, decrypt_data

WINDOWS_ONLY = (
    "视频号取回只能在 Windows 上用：它要读电脑版微信播放进程的内存，"
    "Mac 版微信没有这套接口。其余平台在 Mac 上照常使用。"
)

# 读内存的模块只有 Windows 能导入，其他平台留空，界面照常打开
if sys.platform == "win32":
    from . import wx_memory
else:  # pragma: no cover - 非 Windows
    wx_memory = None

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)
PAGE = "https://channels.weixin.qq.com/finder-preview/pages/sph"
API = "https://channels.weixin.qq.com/finder-preview/api/feed/get_feed_info"

_SHORT_RE = re.compile(r"sph/([A-Za-z0-9_\-]+)")
_ID_RE = re.compile(r"[?&]id=([A-Za-z0-9_\-]+)")

# 扫一遍内存要十几秒，短时间内重复请求直接用上一次的结果
_CACHE: dict[str, Any] = {"ts": 0.0, "items": []}
# 缓存 180 秒；界面点「刷新列表」会带 refresh=True 跳过缓存重扫
_CACHE_TTL = 180.0


# 接口要求带随机请求号，格式是两段 8 位十六进制
def _rid() -> str:
    return f"{random.randint(0, 0xFFFFFFFF):08x}-{random.randint(0, 0xFFFFFFFF):08x}"


def resolve_short(url: str) -> str:
    """从分享链接里取出短码。"""
    for pattern in (_SHORT_RE, _ID_RE):
        found = pattern.search(url)
        if found:
            return found.group(1)
    raise ParseError("没有从链接里取到视频号内容编号，请复制完整的分享链接再试。")


def fetch_meta(short: str) -> dict[str, Any]:
    """预览接口，不需要登录，只给文字信息和封面。"""
    # generalToken 留空即可，预览接口不校验登录
    payload = json.dumps({"baseReq": {"generalToken": ""}, "shortUri": short}).encode()
    url = f"{API}?_rid={_rid()}&_pageUrl={urllib.parse.quote(PAGE, safe='')}"
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "User-Agent": UA,
            "Referer": f"{PAGE}?id={short}",
            "Origin": "https://channels.weixin.qq.com",
            "Content-Type": "application/json",
            "Accept": "application/json, text/plain, */*",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        raise ParseError(f"视频号接口拒绝了请求（{exc.code}），请稍后重试。") from exc
    except Exception as exc:
        raise ParseError(f"视频号接口没有响应：{exc}") from exc

    try:
        data = json.loads(body)
        feed = data["data"]["feedInfo"]
        author = data["data"].get("authorInfo") or {}
    except (ValueError, KeyError) as exc:
        raise ParseError("视频号没有返回这条内容的信息，可能已删除或设为私密。") from exc

    return {
        "title": _clean_text(feed.get("description") or ""),
        "author": author.get("nickname") or "",
        "cover": feed.get("coverUrl") or "",
        "create_time": feed.get("createtime") or 0,
    }


def _clean_text(text: str) -> str:
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return lines[0] if lines else "未命名"


# 去掉空白和标点再比标题：内存里的标题常带转义或被截断
def _norm(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text or "").lower()


def played(refresh: bool = False) -> list[wx_memory.WxVideo]:
    """列出本机微信里播放过、且还能取到地址的视频。"""
    if wx_memory is None:
        raise ParseError(WINDOWS_ONLY)
    now = time.time()
    # 非强制刷新时先用缓存，避免每次点卡片都重扫一遍内存
    if not refresh and _CACHE["items"] and now - _CACHE["ts"] < _CACHE_TTL:
        return _CACHE["items"]
    try:
        items = wx_memory.collect()
    except RuntimeError as exc:
        raise ParseError(str(exc)) from exc
    _CACHE.update(ts=now, items=items)
    return items


def list_played(refresh: bool = False) -> list[dict[str, Any]]:
    return safe_obj([v.to_dict() for v in played(refresh=refresh)])


def find_by_ident(ident: str, refresh: bool = False) -> wx_memory.WxVideo:
    for video in played(refresh=refresh):
        if video.ident == ident:
            return video
    # 缓存可能过期，强制重扫一次再找
    for video in played(refresh=True):
        if video.ident == ident:
            return video
    raise ParseError("这条视频的地址已经失效。请在电脑版微信里重新播放一次，再点刷新列表。")


def _match(meta: dict[str, Any], items: list[wx_memory.WxVideo]) -> wx_memory.WxVideo | None:
    """用标题把分享链接和内存里的视频对上。"""
    want = _norm(meta.get("title") or "")
    author = _norm(meta.get("author") or "")
    if not want:
        return None
    best = None
    for video in items:
        got = _norm(video.title)
        if not got:
            continue
        # 作者已知时必须一致，避免不同作者的同名视频串台
        if author and _norm(video.author) != author:
            continue
        # 只比前 24 个字符、至少 8 个：内存里的标题可能被截断
        head = min(len(want), len(got), 24)
        if head >= 8 and want[:head] == got[:head]:
            # 同标题命中多条时取文件最大的那条
            if best is None or video.file_size > best.file_size:
                best = video
    return best


def probe(url: str) -> dict[str, Any]:
    short = resolve_short(url)
    meta = fetch_meta(short)
    video = _match(meta, played())
    if video is None:
        raise ParseError(
            "这条视频还没在电脑版微信里播放过，取不到视频地址。"
            "请在电脑版微信里打开这条视频并播放几秒，然后回来重新解析；"
            "也可以直接用下方「微信视频号」列表下载。"
        )
    return {
        "url": url,
        "platform": "wechat",
        "platform_label": "微信视频号",
        "title": meta["title"] or video.title,
        "author": meta["author"] or video.author,
        "cover": meta["cover"] or video.cover,
        "duration": video.duration,
        "max_height": video.height,
        "qualities": [{"id": "best", "label": f"最高画质 {video.width}×{video.height}"}],
        "short": short,
        "ident": video.ident,
    }


def _stream(url: str, target: Path, on_progress=None) -> int:
    """下载文件。中断后按已收到的字节续传，避免从头再来。

    视频号的 CDN 偶尔会直接断开连接，重试一次通常就好，
    所以这里做三次尝试，每次接着上次的位置继续。
    """
    total = 0
    done = 0
    last_error: Exception | None = None
    for attempt in range(3):
        headers = {
            "User-Agent": UA,
            "Referer": "https://channels.weixin.qq.com/",
            "Accept": "*/*",
            # 明确不接受压缩，按原始字节续传和计算长度
            "Accept-Encoding": "identity",
        }
        mode = "wb"
        if done:
            headers["Range"] = f"bytes={done}-"
            mode = "ab"
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=60
            ) as resp:
                # 服务端没接受续传时会重发整个文件，这时要从头写
                if done and resp.status != 206:
                    done = 0
                    mode = "wb"
                length = resp.headers.get("Content-Length")
                if length:
                    total = done + int(length)
                with open(target, mode) as fh:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        if on_progress:
                            pct = (done / total * 100) if total else 99.0
                            on_progress(min(pct, 99.0), "")
            if total and done < total:
                last_error = OSError(f"只收到 {done}/{total} 字节")
            else:
                return done
        except urllib.error.HTTPError as exc:
            # 地址失效类错误直接抛出，由上层提示去微信里重新播放
            if exc.code in (403, 404, 410):
                raise
            last_error = exc
        except Exception as exc:  # 连接被重置、超时等
            last_error = exc
        if attempt < 2:
            time.sleep(1.5 * (attempt + 1))
    raise ParseError(f"视频下载没有完成：{last_error}")


def fetch_cover(url: str) -> bytes:
    """取封面图。视频号的图片要带来源标识，浏览器直接加载会被拒绝。"""
    # 内存里扫出来的地址偶尔是残片（例如 "https-"），构造请求本身就会抛错，
    # 所以连构造一起放进 try，取不到就返回空，让上层按"没有封面"处理。
    try:
        if not url.startswith(("http://", "https://")) or len(url) < 12:
            return b""
        req = urllib.request.Request(
            url, headers={"User-Agent": UA, "Referer": "https://channels.weixin.qq.com/"}
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read()
    except Exception:  # noqa: BLE001
        return b""


def _pick_format(video: wx_memory.WxVideo, quality: str) -> str:
    """按用户选的清晰度挑一档；best 就用最高画质。"""
    if not video.qualities:
        return video.file_format
    if quality in ("", "best"):
        return video.file_format
    # 界面也可能直接传某一档的编号
    for item in video.qualities:
        if item["file_format"] == quality:
            return quality
    try:
        limit = int(quality)
    except ValueError:
        return video.file_format
    # 数字清晰度按「不超过所选高度」筛，再按像素数、码率取最高的一档
    usable = [q for q in video.qualities if q["height"] and q["height"] <= limit]
    if not usable:
        return video.file_format
    best = max(usable, key=lambda q: (q["height"] * q["width"], q["bitrate"]))
    return best["file_format"]


def download_video(
    video: wx_memory.WxVideo,
    *,
    out_dir: str,
    quality: str = "best",
    with_author: bool = True,
    on_progress: Callable[[float, str], None] | None = None,
) -> str:
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    parts = ["微信视频号"]
    if with_author and video.author:
        parts.append(video.author)
    parts.append(video.title or "未命名")
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", safe_text("_".join(parts)))
    name = re.sub(r"\s+", " ", name).strip(" ._")[:90] or "未命名"
    target = Path(out_dir) / f"{name}.mp4"
    tmp = Path(str(target) + ".part")

    fmt = _pick_format(video, quality)
    url = video.download_url(fmt)
    if on_progress:
        on_progress(1.0, "正在连接视频服务器…")
    try:
        size = _stream(url, tmp, on_progress=on_progress)
        if size == 0:
            raise ParseError("视频号没有返回文件内容，请在微信里重新播放后再试。")
        if on_progress:
            on_progress(99.5, "正在还原视频…")
        # 读回整个临时文件，还原开头被处理过的那段后再写回
        data = tmp.read_bytes()
        plain = decrypt_data(data, video.decode_key, ENCRYPTED_SIZE)
        # MP4 第 5–8 字节固定是 ftyp，用它判断地址和密钥有没有对上
        if plain[4:8] != b"ftyp":
            raise ParseError(
                "还原后的文件不是可播放的视频，可能是地址和密钥没有对上。"
                "请在微信里重新播放这条视频，再点刷新列表重试。"
            )
        tmp.write_bytes(plain)
        target.unlink(missing_ok=True)
        tmp.replace(target)
    # 任何失败都清掉 .part，不留半截或没还原的文件
    except ParseError:
        tmp.unlink(missing_ok=True)
        raise
    except urllib.error.HTTPError as exc:
        tmp.unlink(missing_ok=True)
        raise ParseError(
            f"视频地址已过期（{exc.code}）。请在电脑版微信里重新播放这条视频，再点刷新列表。"
        ) from exc
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise ParseError(f"视频号下载中断：{exc}") from exc

    if on_progress:
        on_progress(100.0, "")
    return str(target)


def download_by_ident(
    ident: str,
    *,
    out_dir: str,
    quality: str = "best",
    with_author: bool = True,
    on_progress: Callable[[float, str], None] | None = None,
) -> str:
    """按列表里的编号下载，供「微信视频号」卡片直接调用。"""
    if on_progress:
        on_progress(1.0, "正在从本机微信取视频地址…")
    video = find_by_ident(ident)
    return download_video(
        video,
        out_dir=out_dir,
        quality=quality,
        with_author=with_author,
        on_progress=on_progress,
    )


def download(
    url: str,
    *,
    out_dir: str,
    quality: str = "best",
    with_author: bool = True,
    on_progress: Callable[[float, str], None] | None = None,
) -> str:
    if on_progress:
        on_progress(1.0, "正在从本机微信取视频地址…")
    short = resolve_short(url)
    meta = fetch_meta(short)
    video = _match(meta, played())
    if video is None:
        video = _match(meta, played(refresh=True))
    if video is None:
        raise ParseError(
            "取不到这条视频的地址。请先在电脑版微信里播放它，再回来重试。"
        )
    return download_video(
        video,
        out_dir=out_dir,
        quality=quality,
        with_author=with_author,
        on_progress=on_progress,
    )

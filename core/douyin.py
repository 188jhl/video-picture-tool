"""抖音：直接读分享页里的数据，不经过解析库。

为什么单独写：抖音的网页接口要求请求带上由页面脚本生成的签名，
纯请求拿不到，解析库在这里会报"需要新鲜 Cookie"。但抖音的手机分享页
会把视频信息直接写在页面里，取这个页面就绕开了签名校验，也不需要登录。

分享页给的地址默认带水印（playwm），把地址里的 playwm 换成 play
就是无水印版本。
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .errors import ParseError

# 分享页和播放地址共用这套手机 UA + 站内 Referer
UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
HEADERS = {"User-Agent": UA, "Referer": "https://www.douyin.com/"}

_ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')
# 视频编号是 15–25 位纯数字，路径里的 video/ 和 aweme_id 两种写法都要认
_ID_RE = re.compile(r"(?:video|aweme_id)[/=]?(\d{15,25})")
_TIME_RE = re.compile(r"(\d{15,25})")
# 分享页只给 720p，但把清晰度参数提高后同一个视频能取到更高码率
_RATIOS = ("1080p", "720p")
_PLAY_URL = "https://aweme.snssdk.com/aweme/v1/play/?video_id={vid}&ratio={ratio}&line=0"


def safe_name(text: str, limit: int = 80) -> str:
    cleaned = _ILLEGAL.sub("_", (text or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return cleaned[:limit] or "未命名"


def _clean_title(desc: str) -> str:
    """抖音的文案常是「正文 + 一串 #话题」，取第一行正文当标题。"""
    text = (desc or "").strip()
    if not text:
        return "未命名"
    first = text.splitlines()[0].strip()
    first = re.sub(r"(?:\s*#\S+)+\s*$", "", first).strip()
    return first or text


def _get(url: str, *, headers: dict[str, str] | None = None, timeout: int = 30):
    merged = dict(HEADERS)
    if headers:
        merged.update(headers)
    req = urllib.request.Request(url, headers=merged)
    return urllib.request.urlopen(req, timeout=timeout)


def resolve_id(url: str) -> str:
    """短链接里没有视频编号，跟着跳转拿到真实地址再取编号。"""
    text = url
    try:
        with _get(url, timeout=20) as resp:
            final = resp.geturl()
            # 跳转后的地址和页面前 40 万字节一起搜：短链有时把编号写在页面里
            text = f"{final} {resp.read(400000).decode('utf-8', 'ignore')}"
    except urllib.error.HTTPError as exc:
        raise ParseError(f"抖音链接打不开（{exc.code}），请确认链接是否完整。") from exc
    except Exception as exc:
        raise ParseError(f"抖音链接打不开：{exc}") from exc

    found = _ID_RE.search(text)
    if found:
        return found.group(1)
    # 兜底：从页面数据里找
    found = re.search(r'"aweme_id"\s*:\s*"?(\d{15,25})', text)
    if found:
        return found.group(1)
    # 最后一档兜底只抓长数字串，可能抓到别的编号，所以放在所有规则之后
    found = _TIME_RE.search(text)
    if found:
        return found.group(1)
    raise ParseError("没有从链接里取到视频编号，请复制完整的分享链接再试。")


def fetch_item(url: str) -> dict[str, Any]:
    video_id = resolve_id(url)
    try:
        with _get(f"https://www.iesdouyin.com/share/video/{video_id}/") as resp:
            html = resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        raise ParseError(f"抖音分享页打不开（{exc.code}），请稍后重试。") from exc
    except Exception as exc:
        raise ParseError(f"抖音分享页打不开：{exc}") from exc

    # 整包数据写在 window._ROUTER_DATA 里，从第一个大括号截到 </script>
    marker = html.find("window._ROUTER_DATA")
    if marker < 0:
        raise ParseError("抖音分享页的数据结构变了，暂时取不到视频信息。")
    start = html.find("{", marker)
    end = html.find("</script>", start)
    if start < 0 or end < 0:
        raise ParseError("抖音分享页的数据结构变了，暂时取不到视频信息。")

    try:
        # 截出来的片段末尾可能带分号；键路径固定 loaderData → video_(id)/page
        data = json.loads(html[start:end].strip().rstrip(";"))
        page = data["loaderData"]["video_(id)/page"]
        items = page["videoInfoRes"]["item_list"]
    except (ValueError, KeyError) as exc:
        raise ParseError("抖音分享页没有返回视频信息，这个视频可能已删除或设为私密。") from exc

    # item_list 里可能混着 null，先滤掉再判断是不是空
    items = [i for i in (items or []) if i]
    if not items:
        raise ParseError("这个视频可能已删除或设为私密，无法取回。")
    return items[0]


def _video_id(play_url: str) -> str:
    if "video_id=" not in play_url:
        return ""
    return play_url.split("video_id=")[1].split("&")[0]


def _variants(play_url: str) -> dict[str, str]:
    vid = _video_id(play_url)
    if not vid:
        return {}
    return {ratio: _PLAY_URL.format(vid=vid, ratio=ratio) for ratio in _RATIOS}


def _available(urls: dict[str, str]) -> dict[str, int]:
    """逐个问一下大小，确认哪种清晰度真的存在。"""
    sizes: dict[str, int] = {}
    for ratio, url in urls.items():
        try:
            # 用 HEAD 只问大小不取内容；问不到大小的档位视为不存在
            req = urllib.request.Request(url, headers=dict(HEADERS), method="HEAD")
            with urllib.request.urlopen(req, timeout=15) as resp:
                size = int(resp.headers.get("Content-Length") or 0)
            if size > 0:
                sizes[ratio] = size
        except Exception:
            continue
    return sizes


def probe(url: str) -> dict[str, Any]:
    item = fetch_item(url)

    # 有 images 又没有 play_addr 就是图集，本版本只处理视频
    if item.get("images") and not (item.get("video") or {}).get("play_addr"):
        raise ParseError("这是一条图集，当前版本只支持视频，图片保存还在后续版本里。")

    video = item.get("video") or {}
    play = (video.get("play_addr") or {}).get("url_list") or []
    if not play:
        raise ParseError("没有取到视频地址，这个视频可能不支持下载。")

    # 分享页给的是带水印地址，换成 play 就是无水印版本
    fallback = play[0].replace("playwm", "play")
    title = _clean_title(item.get("desc") or "")
    author = (item.get("author") or {}).get("nickname") or ""
    # 接口给的时长是毫秒，界面按秒显示
    duration = int((video.get("duration") or 0) / 1000)
    height = int(video.get("height") or 0)
    cover = ""
    cover_obj = video.get("cover") or video.get("origin_cover") or {}
    if isinstance(cover_obj, dict):
        covers = cover_obj.get("url_list") or []
        cover = covers[0] if covers else ""

    urls = _variants(play[0])
    sizes = _available(urls) or {}
    # 所有档位都问不到大小时，退回分享页那条无水印地址，标成 720p
    if not sizes:
        urls = {"720p": fallback}
        sizes = {"720p": 0}

    # best 取实际存在的最高档，不用接口声称的分辨率
    best = max(sizes, key=lambda r: int(r.replace("p", "")))
    qualities = [{"id": "best", "label": "无水印原片"}]
    for ratio in sorted(sizes, key=lambda r: int(r.replace("p", "")), reverse=True):
        qualities.append({"id": ratio.replace("p", ""), "label": ratio.upper()})

    return {
        "url": url,
        "platform": "douyin",
        "platform_label": "抖音",
        "title": title,
        "author": author,
        "cover": cover,
        "duration": duration,
        "max_height": int(best.replace("p", "")) if sizes else height,
        "qualities": qualities,
        "direct_url": urls[best],
        "urls": urls,
    }


def _fmt_speed(speed: float) -> str:
    units = ["B/s", "KB/s", "MB/s", "GB/s"]
    value = float(speed)
    for unit in units:
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB/s"


def download(
    url: str,
    *,
    out_dir: str,
    quality: str = "best",
    with_author: bool = True,
    on_progress: Callable[[float, str], None] | None = None,
) -> str:
    meta = probe(url)
    urls = meta.get("urls") or {}
    direct = meta["direct_url"]
    if quality and quality != "best":
        ratio = f"{quality}p"
        if ratio in urls:
            direct = urls[ratio]

    Path(out_dir).mkdir(parents=True, exist_ok=True)
    parts = ["抖音"]
    if with_author and meta.get("author"):
        parts.append(meta["author"])
    parts.append(meta["title"])
    name = safe_name("_".join(parts)) + ".mp4"
    target = Path(out_dir) / name
    # 先写 .part，下完整才改名，避免半截文件被当成成品
    tmp = Path(str(target) + ".part")

    total = 0
    for attempt in range(3):
        existing = tmp.stat().st_size if tmp.exists() else 0
        headers = dict(HEADERS)
        if existing:
            headers["Range"] = f"bytes={existing}-"

        try:
            with _get(direct, headers=headers, timeout=60) as resp:
                mode = "ab" if (existing and resp.status == 206) else "wb"
                if mode == "wb":
                    existing = 0
                length = resp.headers.get("Content-Length")
                total = int(length) + existing if length else 0
                done = existing
                started = time.time()

                with open(tmp, mode) as fh:
                    while True:
                        chunk = resp.read(256 * 1024)
                        if not chunk:
                            break
                        fh.write(chunk)
                        done += len(chunk)
                        if on_progress:
                            elapsed = max(time.time() - started, 0.1)
                            pct = (done / total * 100) if total else 99.0
                            on_progress(min(pct, 99.0), _fmt_speed(done / elapsed))
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 416 and existing:
                break
            raise ParseError(f"视频下载被拒绝（{exc.code}），请稍后重试。") from exc
        except Exception as exc:
            if attempt == 2:
                raise ParseError(f"视频下载中断：{exc}") from exc
            time.sleep(1.5)

    if not tmp.exists() or tmp.stat().st_size == 0:
        raise ParseError("下载完成但没有拿到文件内容，请稍后重试。")
    # 按 Content-Length 校验完整性，短了就报错让用户重下，不留残缺文件
    if total and tmp.stat().st_size < total:
        raise ParseError(f"文件没有下完（{tmp.stat().st_size // 1024}KB / {total // 1024}KB），可以重新下载。")

    if target.exists():
        target.unlink()
    tmp.replace(target)
    if on_progress:
        on_progress(100.0, "")
    return str(target)

"""微博：分两种链接走两条路。

一种是微博正文（m.weibo.cn/status/xxx、weibo.com/用户号/正文号）。
手机版的详情接口不需要登录就能拿到标题、作者和各清晰度直链，直接用它。

另一种是视频页（weibo.com/tv/show/xxx、video.weibo.com/show?fid=xxx）。
这类页面交给开源解析库处理，它已经支持。

两种都不需要登录。
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .direct import fetch_to_file
from .errors import ParseError
from .textsafe import safe_text

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
DETAIL_API = "https://m.weibo.cn/statuses/show?id={sid}"

_ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')
_STATUS_RE = re.compile(r"m\.weibo\.cn/(?:status|detail)/([A-Za-z0-9]+)")
_UID_BID_RE = re.compile(r"weibo\.c(?:om|n)/(?:\d{5,})/([A-Za-z0-9]{6,})")
_TV_RE = re.compile(r"weibo\.com/tv/show/([0-9]+:[A-Za-z0-9]+)")
_FID_RE = re.compile(r"[?&]fid=([0-9]+:[A-Za-z0-9]+)")
_SHORT_RE = re.compile(r"https?://t\.cn/[A-Za-z0-9]+")
_TEMPLATE_RE = re.compile(r"template=(\d+)x(\d+)")


def safe_name(text: str, limit: int = 80) -> str:
    cleaned = _ILLEGAL.sub("_", safe_text(text or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return cleaned[:limit] or "未命名"


def _strip_html(text: str) -> str:
    text = re.sub(r"<br\s*/?>", " ", text or "")
    text = re.sub(r"<[^>]+>", "", text)
    text = text.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
    return " ".join(text.split())


def _clean_title(text: str) -> str:
    plain = _strip_html(text)
    if not plain:
        return "未命名"
    # 新闻号习惯把话题裹在【】里，先拆掉这层壳
    plain = re.sub(r"^【\s*(#[^】]{1,60}#)\s*】\s*", r"\1 ", plain).strip()
    # 开头是话题时：后面那句太短（比如「近日，广州」）就用话题当标题，
    # 否则用正文第一句，避免标题只剩一个地名
    lead = re.match(r"^#([^#]{1,60})#\s*(.*)$", plain, re.S)
    if lead:
        topic, rest = lead.group(1).strip(), lead.group(2).strip()
        first_rest = rest.split("。")[0].strip()
        if len(first_rest) < 12:
            return (topic or first_rest or plain)[:80]
        plain = rest
    # 微博的话题标签是成对的 #话题#，只按成对形式去掉，避免误删正文
    plain = re.sub(r"^(?:#[^#]{1,30}#\s*)+", "", plain).strip()
    first = plain.split("。")[0].strip()
    first = re.sub(r"(?:\s*#[^#]{1,30}#)+\s*$", "", first).strip()
    first = first.rstrip("，,、；;：: ")
    return (first or plain)[:80]


# 访客凭证在进程内缓存，领一次复用；重启工具后会重新领
_visitor_cookie = ""


def _open(url: str, *, referer: str = "https://m.weibo.cn/", timeout: int = 30):
    # 按手机版网页的请求头构造；已领到访客凭证时一并带上
    headers = {
        "User-Agent": MOBILE_UA,
        "Referer": referer,
        "Accept-Language": "zh-CN,zh;q=0.9",
        "X-Requested-With": "XMLHttpRequest",
        "MWeibo-Pwa": "1",
    }
    if _visitor_cookie:
        headers["Cookie"] = _visitor_cookie
    req = urllib.request.Request(url, headers=headers)
    return urllib.request.urlopen(req, timeout=timeout)


def _get_visitor_cookie() -> str:
    """微博有时把接口请求当成陌生访客，回一个登录跳转页而不是数据。

    这里按它自己的访客流程领一张临时通行证，不需要用户登录微博账号，
    领到后本次运行内复用。
    """
    global _visitor_cookie
    if _visitor_cookie:
        return _visitor_cookie
    pc_ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
             "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
    try:
        body = urllib.request.urlopen(
            urllib.request.Request(
                "https://passport.weibo.com/visitor/genvisitor",
                data=urllib.parse.urlencode({"cb": "gen_callback", "fp": "{}"}).encode(),
                headers={"User-Agent": pc_ua,
                         "Content-Type": "application/x-www-form-urlencoded"},
            ),
            timeout=25,
        ).read().decode("utf-8", "ignore")
        # 两个访客接口都返回 JSONP，先剥掉回调函数名再解析
        info = json.loads(re.search(r"gen_callback\((.*)\);?$", body.strip(), re.S).group(1))["data"]
        query = urllib.parse.urlencode({
            "a": "incarnate", "t": info["tid"], "w": 3 if info.get("new_tid") else 2,
            "c": "095", "gc": "", "cb": "cross_domain", "from": "weibo", "_rand": "0.5",
        })
        again = urllib.request.urlopen(
            urllib.request.Request("https://passport.weibo.com/visitor/visitor?" + query,
                                   headers={"User-Agent": pc_ua}),
            timeout=25,
        ).read().decode("utf-8", "ignore")
        got = json.loads(re.search(r"cross_domain\((.*)\);?$", again.strip(), re.S).group(1))["data"]
        if got.get("sub"):
            _visitor_cookie = f"SUB={got['sub']}; SUBP={got.get('subp', '')}"
    except Exception:  # noqa: BLE001  领不到就按原样重试，不影响主流程
        return ""
    return _visitor_cookie


def expand_short(url: str) -> str:
    """微博分享里常见 t.cn 短链，跟着跳转拿到真实地址。"""
    if not _SHORT_RE.search(url):
        return url
    try:
        with _open(url, timeout=25) as resp:
            final = resp.geturl()
            if "t.cn/" not in final:
                return final
            body = resp.read(200000).decode("utf-8", "ignore")
    except Exception:
        return url
    found = re.search(r'https?://[^\s"\'<>]+', body)
    return found.group(0) if found else url


# 判定顺序有意义：先认手机版正文号，再认视频页，最后认「用户号/正文号」形式
def _classify(url: str) -> tuple[str, str]:
    for pattern, kind in ((_STATUS_RE, "status"), (_TV_RE, "video"), (_FID_RE, "video"), (_UID_BID_RE, "status")):
        found = pattern.search(url)
        if found:
            return kind, found.group(1)
    raise ParseError("没有从链接里认出微博内容，请复制完整的分享链接再试。")


def _qualities(urls: dict[str, str]) -> tuple[list[dict[str, str]], dict[str, str], int]:
    """把接口给的各档地址整理成清晰度列表，按短边像素排序。"""
    tiers: list[tuple[int, str, str]] = []
    for key, link in urls.items():
        if not isinstance(link, str) or not link.startswith("http"):
            continue
        # 地址里的 template=宽x高 最准，取短边；没有就按档位名查表估
        found = _TEMPLATE_RE.search(link)
        if found:
            side = min(int(found.group(1)), int(found.group(2)))
        else:
            side = {"mp4_1080p": 1080, "mp4_720p": 720, "mp4_hd": 480, "mp4_sd": 360, "mp4_ld": 360}.get(
                key.replace("_mp4", ""), 0
            )
        tiers.append((side, key, link))
    tiers.sort(key=lambda t: t[0], reverse=True)

    qualities = [{"id": "best", "label": "最高画质"}]
    mapping: dict[str, str] = {}
    for side, key, link in tiers:
        qid = str(side) if side else key
        # 同一短边可能对应多个地址，排序后只保留第一个
        if qid in mapping:
            continue
        mapping[qid] = link
        qualities.append({"id": qid, "label": f"{side}P" if side else key})
    return qualities, mapping, (tiers[0][0] if tiers else 0)


def _probe_status(sid: str, url: str) -> dict[str, Any]:
    referer = f"https://m.weibo.cn/status/{sid}"
    try:
        with _open(DETAIL_API.format(sid=sid), referer=referer) as resp:
            body = resp.read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as exc:
        raise ParseError(f"微博接口拒绝了请求（{exc.code}），请稍后重试。") from exc
    except Exception as exc:
        raise ParseError(f"微博接口没有响应：{exc}") from exc

    # 回的是访客跳转页而不是数据：领一张临时通行证再要一次
    if body.lstrip().startswith("<"):
        if _get_visitor_cookie():
            try:
                with _open(DETAIL_API.format(sid=sid), referer=referer) as resp:
                    body = resp.read().decode("utf-8", "ignore")
            except Exception:  # noqa: BLE001
                pass

    try:
        data = json.loads(body)
    except ValueError as exc:
        raise ParseError("微博没有返回内容信息，可能是这条内容需要登录才能看。") from exc
    if data.get("ok") != 1:
        # 微博自己会说明原因（比如博主设置了可见范围），照实转述更好排查
        reason = (data.get("msg") or "").strip()
        raise ParseError(f"微博没有返回这条内容：{reason}" if reason
                         else "微博没有返回这条内容，可能已删除或设为私密。")

    mb = data.get("data") or {}
    page = mb.get("page_info") or {}
    if page.get("type") != "video":
        raise ParseError("这条微博里没有视频，可能是图文或转发内容。")

    urls = page.get("urls") or {}
    if not urls:
        # 老结构把地址放在 media_info 里，urls 为空时按这几个键兜底
        media = page.get("media_info") or {}
        urls = {k: media[k] for k in ("mp4_hd_url", "mp4_sd_url", "stream_url_hd", "stream_url") if media.get(k)}
    if not urls:
        raise ParseError("没有取到视频地址，这条微博的视频可能不支持下载。")

    qualities, mapping, top = _qualities(urls)
    pic = page.get("page_pic") or {}
    cover = pic.get("url") if isinstance(pic, dict) else ""
    media = page.get("media_info") or {}

    return {
        "url": url,
        "platform": "weibo",
        "platform_label": "微博",
        "title": _clean_title(mb.get("text") or ""),
        "author": (mb.get("user") or {}).get("screen_name") or "",
        "cover": cover or "",
        # 注意：duration 缺失时这里取的是 play_count（播放次数），单位并不是秒
        "duration": int(float(media.get("duration") or page.get("play_count") or 0)),
        "max_height": top,
        "qualities": qualities,
        "quality_urls": mapping,
        "direct_urls": [next(iter(mapping.values()))] if mapping else [],
    }


def probe(url: str) -> dict[str, Any]:
    url = expand_short(url)
    kind, ident = _classify(url)
    if kind == "status":
        return _probe_status(ident, url)

    # 视频页交给解析库，它已经支持这两种地址
    from . import downloader

    return downloader.probe_generic(url, platform=("weibo", "微博"))


def _tidy_filename(path: str) -> str:
    """视频页的标题就是整条微博正文，落到文件名前先收拾干净。"""
    src = Path(path)
    stem = src.stem
    prefix = "微博_"
    body = stem[len(prefix):] if stem.startswith(prefix) else stem
    cleaned = safe_name(_clean_title(body))
    if not cleaned or cleaned == body:
        return path
    dst = src.with_name(prefix + cleaned + src.suffix)
    # 目标名已存在就保留原文件名，不覆盖已有文件
    if dst.exists():
        return path
    try:
        src.replace(dst)
        return str(dst)
    except OSError:
        return path


def download(
    url: str,
    *,
    out_dir: str,
    quality: str = "best",
    with_author: bool = True,
    on_progress: Callable[[float, str], None] | None = None,
) -> str:
    url = expand_short(url)
    kind, ident = _classify(url)
    if kind == "video":
        from . import downloader

        path = downloader.download_generic(
            url,
            out_dir=out_dir,
            quality=quality,
            with_author=with_author,
            on_progress=on_progress,
            platform=("weibo", "微博"),
        )
        return _tidy_filename(path)

    meta = _probe_status(ident, url)
    mapping = meta.get("quality_urls") or {}
    # 选的档位不存在时退回最高档，而不是直接判失败
    direct = mapping.get(quality) or (next(iter(mapping.values())) if mapping else "")
    if not direct:
        raise ParseError("没有取到视频地址，这条微博的视频可能不支持下载。")

    Path(out_dir).mkdir(parents=True, exist_ok=True)
    parts = ["微博"]
    if with_author and meta.get("author"):
        parts.append(meta["author"])
    parts.append(meta["title"])
    target = Path(out_dir) / (safe_name("_".join(parts)) + ".mp4")
    tmp = Path(str(target) + ".part")

    try:
        size = fetch_to_file(
            direct,
            tmp,
            headers={"User-Agent": MOBILE_UA, "Referer": "https://weibo.com/"},
            on_progress=on_progress,
        )
        if size == 0:
            raise ParseError("下载完成但没有拿到文件内容，请稍后重试。")
        target.unlink(missing_ok=True)
        tmp.replace(target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise

    if on_progress:
        on_progress(100.0, "")
    return str(target)

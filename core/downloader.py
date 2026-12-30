"""解析与下载：把开源解析库包成两个动作——先探测，再下载。

探测只取元信息，不产生流量；下载按进度回调上报，供界面显示。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

import yt_dlp

from . import config, douyin, kuaishou, wechat, weibo
from .errors import ParseError
from .links import PLATFORMS, detect_platform, extract_url
from .textsafe import safe_obj, safe_text

# 「微信视频号」列表里的条目没有分享链接，用这个内部地址代表一条本机视频
LOCAL_PREFIX = "wxlocal://"

# 通用档位表；探测时按实际最高分辨率过滤，不列出平台没有的档
QUALITY_PRESETS = [
    {"id": "best", "label": "最高画质"},
    {"id": "1080", "label": "1080P"},
    {"id": "720", "label": "720P"},
    {"id": "480", "label": "480P"},
]

_ILLEGAL = re.compile(r'[\\/:*?"<>|\r\n\t]')


def cookiefile_for(url: str) -> str | None:
    """优先用该平台扫码登录存下来的凭证，没有再退回通用文件。

    抖音、B站、小红书各存各的，谁过期了重新扫那一个就行，
    不会因为一个平台失效拖累其它平台。
    """
    platform = detect_platform(url)
    if platform:
        specific = config.APP_DIR / f"cookies_{platform[0]}.txt"
        if specific.exists():
            return str(specific)
    generic = config.APP_DIR / "cookies.txt"
    return str(generic) if generic.exists() else None


def safe_name(text: str, limit: int = 80) -> str:
    # 标题里可能带着从页面截断留下的半个表情，先丢掉，否则建文件会失败
    cleaned = _ILLEGAL.sub("_", safe_text(text or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return cleaned[:limit] or "未命名"


# noplaylist 让合集链接只处理单条；quiet/noprogress 把输出交给本工具自己管
def _base_opts(cookiefile: str | None, browser: str | None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 3,
        "extractor_retries": 2,
        "ignoreerrors": False,
        "noprogress": True,
        "outtmpl": "%(title)s.%(ext)s",
        "restrictfilenames": False,
    }
    # 扫码存下的凭证优先，没有才去读本机浏览器的登录状态
    if cookiefile:
        opts["cookiefile"] = cookiefile
    elif browser:
        opts["cookiesfrombrowser"] = (browser,)
    return opts


def _cookie_read_failed(raw: str) -> bool:
    """浏览器正在运行时会锁住登录凭证文件，导致读取失败。"""
    low = raw.lower()
    return "could not copy" in low and "cookie" in low


def probe(
    url: str,
    *,
    browser: str | None = None,
    cookiefile: str | None = None,
) -> dict[str, Any]:
    """只取元信息，不下载。"""
    url = extract_url(url)
    if not url:
        raise ParseError("没有在粘贴的内容里找到链接，请确认已复制完整的分享信息。")
    platform = detect_platform(url)
    if not platform:
        # 不认识的站点直接说清楚，别让解析库的通用报错被翻成「需要登录」
        labels = "、".join(label for _key, label, _hosts in PLATFORMS)
        raise ParseError(f"暂不支持这个网站的链接。目前支持{labels}，请复制这些平台的分享链接。")
    # 各平台的标题、昵称都可能带着被截断的半个表情，统一在出口清一次，
    # 否则返回 JSON 时会编码失败，界面只看到一句 Internal Server Error
    return safe_obj(_probe_dispatch(url, platform, browser=browser, cookiefile=cookiefile))


def _probe_dispatch(
    url: str,
    platform: tuple[str, str] | None,
    *,
    browser: str | None = None,
    cookiefile: str | None = None,
) -> dict[str, Any]:
    # 抖音单独处理：分享页里就带着视频地址，不需要签名也不需要登录
    douyin_error: ParseError | None = None
    if platform and platform[0] == "douyin":
        try:
            return douyin.probe(url)
        except ParseError as exc:
            douyin_error = exc  # 分享页取不到时，退回解析库再试一次

    # 视频号单独处理：地址和密钥从本机微信里取
    if platform and platform[0] == "wechat":
        return wechat.probe(url)

    # 微博、快手也各有自己的通道，不需要登录
    if platform and platform[0] == "weibo":
        return weibo.probe(url)
    if platform and platform[0] == "kuaishou":
        return kuaishou.probe(url)

    return probe_generic(
        url,
        platform=platform,
        browser=browser,
        cookiefile=cookiefile,
        fallback_error=douyin_error,
    )


def probe_generic(
    url: str,
    *,
    platform: tuple[str, str] | None = None,
    browser: str | None = None,
    cookiefile: str | None = None,
    fallback_error: ParseError | None = None,
) -> dict[str, Any]:
    """交给开源解析库处理的通用路径。"""
    douyin_error = fallback_error
    opts = _base_opts(cookiefile, browser)
    try:
        info = _probe_once(url, opts)
    except yt_dlp.utils.DownloadError as exc:
        if douyin_error:
            raise douyin_error from exc
        raw = str(exc)
        # 浏览器占用登录凭证文件时，自动改用未登录方式再试一次
        if (browser or cookiefile) and _cookie_read_failed(raw):
            try:
                info = _probe_once(url, _base_opts(None, None))
            except yt_dlp.utils.DownloadError as exc2:
                raise ParseError(_translate_error(str(exc2))) from exc2
        else:
            raise ParseError(_translate_error(raw)) from exc
    except Exception as exc:  # 网络中断、解析库内部异常等
        if douyin_error:
            raise douyin_error from exc
        raise ParseError(f"解析过程中出现问题：{exc}") from exc

    if not info:
        raise ParseError("没有取到视频信息，请确认链接是否完整。")

    entries = info.get("entries")
    if entries:
        # 主页或合集链接：只取第一条，批量解析留给后续版本
        entries = [e for e in entries if e]
        if not entries:
            raise ParseError("这个链接里没有可用的视频。")
        info = entries[0]

    key, label = platform or ("", "未知平台")
    # 只统计带 height 的档，纯音频流不参与清晰度判断
    formats = [f for f in (info.get("formats") or []) if f.get("height")]
    max_height = max((f["height"] for f in formats), default=0)
    duration = info.get("duration") or 0

    return safe_obj({
        "url": url,
        "platform": key,
        "platform_label": label,
        "title": info.get("title") or "未命名",
        "author": info.get("uploader") or info.get("creator") or "",
        "cover": info.get("thumbnail") or "",
        "duration": duration,
        "max_height": max_height,
        "qualities": [
            q for q in QUALITY_PRESETS
            if q["id"] == "best" or max_height >= int(q["id"])
        ],
    })


# download=False 只取元信息，不产生下载流量
def _probe_once(url: str, opts: dict[str, Any]) -> dict[str, Any] | None:
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)


def _format_selector(quality: str) -> str:
    """挑清晰度。

    很多平台把画面和声音分成两条流，只写 best 会挑不到东西；
    选的档位低于平台最低档时（比如只有 640 起，却选了 480），
    也不能直接失败，退回最接近的一档。
    """
    if quality == "best":
        return "bestvideo*+bestaudio/best"
    return (
        f"bestvideo[height<={quality}]+bestaudio/best[height<={quality}]"
        "/worstvideo*+bestaudio/best"
    )


def download(
    url: str,
    *,
    quality: str,
    out_dir: str,
    browser: str | None = None,
    cookiefile: str | None = None,
    with_author: bool = True,
    author: str = "",
    on_progress: Callable[[float, str], None] | None = None,
) -> str:
    """下载并返回最终文件路径。"""
    url = extract_url(url)
    if not url:
        raise ParseError("没有在粘贴的内容里找到链接。")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    platform, label = detect_platform(url) or ("", "")
    # 抖音走自己的通道，解析库在这里拿不到签名，重试也没有意义
    if platform == "douyin":
        return douyin.download(
            url,
            out_dir=out_dir,
            quality=quality,
            with_author=with_author,
            on_progress=on_progress,
        )
    # 视频号同样单独处理：地址和密钥从本机微信里取，文件还要还原
    if platform == "wechat":
        if url.startswith(LOCAL_PREFIX):
            return wechat.download_by_ident(
                url[len(LOCAL_PREFIX):],
                out_dir=out_dir,
                quality=quality,
                with_author=with_author,
                on_progress=on_progress,
            )
        return wechat.download(
            url,
            out_dir=out_dir,
            quality=quality,
            with_author=with_author,
            on_progress=on_progress,
        )
    # 微博、快手各有自己的通道
    if platform == "weibo":
        return weibo.download(
            url, out_dir=out_dir, quality=quality,
            with_author=with_author, on_progress=on_progress,
        )
    if platform == "kuaishou":
        return kuaishou.download(
            url, out_dir=out_dir, quality=quality,
            with_author=with_author, on_progress=on_progress,
        )
    return download_generic(
        url,
        out_dir=out_dir,
        quality=quality,
        browser=browser,
        cookiefile=cookiefile,
        with_author=with_author,
        author=author,
        on_progress=on_progress,
        platform=(platform, label) if platform else None,
    )


def download_generic(
    url: str,
    *,
    out_dir: str,
    quality: str = "best",
    browser: str | None = None,
    cookiefile: str | None = None,
    with_author: bool = True,
    author: str = "",
    on_progress: Callable[[float, str], None] | None = None,
    platform: tuple[str, str] | None = None,
) -> str:
    """通用路径：交给开源解析库下载。"""
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    platform, label = platform or ("", "")
    # 已知平台在文件名前加平台名，便于区分来源；直链不加前缀
    prefix = f"{label}_" if platform else ""
    if with_author and author:
        prefix += f"{safe_name(author, 30)}_"
    # 记下下载前的文件名和修改时间，下载后据此认出成品（同名重下靠时间判断）
    before = {p.name: p.stat().st_mtime for p in Path(out_dir).iterdir() if p.is_file()}

    opts = _base_opts(cookiefile, browser)
    opts.update({
        "format": _format_selector(quality),
        "outtmpl": str(Path(out_dir) / (prefix + "%(title)s.%(ext)s")),
        # 画面和声音分成两条流时要合并成 mp4，这一步依赖 ffmpeg
        "merge_output_format": "mp4",
        "progress_hooks": [_make_hook(on_progress)],
        "writethumbnail": False,
        "noprogress": True,
        # 同名文件默认会被跳过，重下时就拿不到成品；这里明确覆盖
        "overwrites": True,
    })

    try:
        _download_once(url, opts)
    except yt_dlp.utils.DownloadError as exc:
        raw = str(exc)
        # 浏览器占用登录凭证文件时，自动改用未登录方式再试一次
        if (browser or cookiefile) and _cookie_read_failed(raw):
            try:
                retry_opts = _base_opts(None, None)
                retry_opts.update({
                    "format": _format_selector(quality),
                    "outtmpl": str(Path(out_dir) / (prefix + "%(title)s.%(ext)s")),
                    "merge_output_format": "mp4",
                    "progress_hooks": [_make_hook(on_progress)],
                    "noprogress": True,
                    "overwrites": True,
                })
                _download_once(url, retry_opts)
            except yt_dlp.utils.DownloadError as exc2:
                raise ParseError(_translate_error(str(exc2))) from exc2
        else:
            raise ParseError(_translate_error(raw)) from exc
    except Exception as exc:
        raise ParseError(f"下载过程中出现问题：{exc}") from exc

    return _find_new_file(out_dir, before)


def _download_once(url: str, opts: dict[str, Any]) -> None:
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])


# 把解析库的进度事件换算成百分比；finished 只表示分片下完，后面还要合并
def _make_hook(callback: Callable[[float, str], None] | None):
    def hook(d: dict[str, Any]) -> None:
        if callback is None:
            return
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            pct = (done / total * 100) if total else 0
            speed = d.get("speed") or 0
            # 封顶 99.9%，真正的 100% 由任务完成时写入
            callback(min(pct, 99.9), _fmt_speed(speed))
        elif status == "finished":
            callback(99.0, "合并中")
    return hook


def _find_new_file(out_dir: str, before: dict[str, float]) -> str:
    """找出本次的成品文件。

    只比文件名不够：同一条视频再下一次，文件名没变，
    以前会误报「没有找到输出文件」。所以名字新增或修改时间变新都算。
    """
    root = Path(out_dir)
    fresh = [
        p for p in root.iterdir()
        if p.is_file()
        # .part/.ytdl/.temp 是中间文件，不算成品
        and not p.name.endswith((".part", ".ytdl", ".temp"))
        and (p.name not in before or p.stat().st_mtime > before[p.name] + 0.5)
    ]
    if not fresh:
        raise ParseError("下载完成但没有找到输出文件，请检查下载目录是否可写。")
    # 有多个新文件时取最新的那个：合并后的成品最后落地
    return str(max(fresh, key=lambda p: p.stat().st_mtime))


def _fmt_speed(speed: float) -> str:
    if not speed:
        return ""
    units = ["B/s", "KB/s", "MB/s", "GB/s"]
    value = float(speed)
    for unit in units:
        if value < 1024:
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TB/s"


def _translate_error(raw: str) -> str:
    """把解析库的英文报错翻译成能直接看懂的中文。"""
    # 按特征词逐条匹配，顺序即优先级：越具体的原因排在越前面
    low = raw.lower()
    if "failed to decrypt with dpapi" in low:
        return "浏览器新版本加密了登录信息，工具读不到。请按说明导出 cookies.txt 放到工具目录，或在设置里换一个浏览器。"
    if "could not copy" in low and "cookie" in low:
        return "浏览器正在运行，登录信息被占用。请关闭浏览器后重试；不方便关闭的话，按说明导出 cookies.txt 放到工具目录。"
    if "could not find" in low and "cookies database" in low:
        return "没有读到浏览器的登录信息。请先在浏览器打开对应平台；如果仍然失败，关闭浏览器后重试，或按说明导出 cookies.txt。"
    if "fresh cookies" in low:
        return "抖音需要浏览器里的最新访问凭证（不一定要登录）。请按说明导出 cookies.txt 放到工具目录，这是目前最稳的办法。"
    if "no video formats found" in low:
        if "xiaohongshu" in low:
            return ("小红书这条笔记没取到视频。可能是图文笔记；如果是视频，"
                    "请从 App 的分享里复制完整链接（要带 xsec_token），或先在「账号登录」里扫码。")
        return "这条内容里没有可下载的视频，可能是图文、图集或已下架。"
    # 这条命中面很宽，必须排在具体原因之后，否则别的问题都会被说成要登录
    if "login" in low or "cookie" in low:
        return "这个视频需要登录后才能解析。请先在浏览器登录对应平台，确认能正常播放；如果仍然失败，按说明导出 cookies.txt。"
    if "requested format is not available" in low:
        return "这个清晰度平台没有提供。换成「最高画质」或别的档位再试一次。"
    if "private" in low or "removed" in low or "not available" in low or "deleted" in low:
        return "作品不存在、已删除或被设为私密，无法取回。"
    if "unsupported url" in low or "is not a valid url" in low:
        return "无法识别这个链接。请复制完整的分享链接，或确认平台是否在支持范围内。"
    if "timed out" in low or "timeout" in low or "connection" in low or "network" in low:
        return "网络连接中断或超时。请检查网络后重试，已下载的部分可以继续。"
    if "403" in low or "429" in low or "rate" in low or "412" in low:
        return "平台暂时限制了这次请求。通常是网络环境或登录状态的问题：请先在浏览器打开对应平台，确认能正常播放后再重试。"
    if "sign in" in low or "age" in low:
        return "这个视频需要登录后才能解析。请先在浏览器登录对应平台，再回到这里重试。"
    if "ffmpeg" in low or "postprocessing" in low:
        return "音视频合并失败。请确认ffmpeg已正确安装。"
    return "解析没有成功。平台接口可能已变更，建议稍后重试或更新工具。"

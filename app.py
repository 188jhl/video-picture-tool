"""本地服务入口。启动后在本机开一个地址，浏览器打开即可使用。"""
from __future__ import annotations

import logging
import mimetypes
import os
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from core import accounts, config, downloader, env, links, profile, storage, wechat
from core.downloader import ParseError
from core.tasks import TaskRunner
from core.textsafe import safe_obj

STATIC_DIR = Path(__file__).resolve().parent / "static"

# Windows 控制台默认用系统代码页输出，中文会乱码，这里统一改成 UTF-8
if sys.platform == "win32":
    os.environ.setdefault("PYTHONUTF8", "1")
    for _stream in (sys.stdout, sys.stderr):
        try:
            _stream.reconfigure(encoding="utf-8")
        except (AttributeError, OSError):
            pass

from logging.handlers import RotatingFileHandler

LOG_FMT = "%(asctime)s %(levelname)-7s %(name)s %(message)s"
DATE_FMT = "%Y-%m-%d %H:%M:%S"


def _attach_file_handler(logger: logging.Logger) -> None:
    """给日志接上文件输出。恢复默认状态时也要重新接一次。"""
    try:
        config.LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            config.LOG_DIR / "app.log",
            maxBytes=2 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setFormatter(logging.Formatter(LOG_FMT, datefmt=DATE_FMT))
        logger.addHandler(file_handler)
    except OSError as exc:  # 目录写不进去时，至少窗口里还能看
        logger.warning("日志文件没能创建，只在窗口里输出：%s", exc)


def _setup_logging() -> None:
    """日志同时输出到窗口和文件。

    只打在窗口里，关掉窗口就查不到了；出错时往往需要回头翻记录，
    所以再落一份到 logs 目录，按大小滚动，不会一直涨下去。
    """
    logger = logging.getLogger("video_tool")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    logger.handlers.clear()

    stream = logging.StreamHandler()
    stream.setFormatter(logging.Formatter(LOG_FMT, datefmt=DATE_FMT))
    logger.addHandler(stream)

    _attach_file_handler(logger)


def _clear_log_files() -> int:
    """删掉全部日志文件，再重新开一份干净的。

    日志里会有账号昵称、视频标题和本机路径，交给别人之前必须清掉。
    Windows 上文件被日志句柄占着删不动，所以先摘掉句柄再删。
    """
    logger = logging.getLogger("video_tool")
    for handler in list(logger.handlers):
        if isinstance(handler, RotatingFileHandler):
            logger.removeHandler(handler)
            handler.close()

    removed = 0
    if config.LOG_DIR.exists():
        for item in config.LOG_DIR.iterdir():
            try:
                if item.is_file():
                    item.unlink()
                    removed += 1
            except OSError:
                pass

    _attach_file_handler(logger)
    return removed


_setup_logging()
log = logging.getLogger("video_tool")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    storage.init()
    log.info("数据库已就绪：%s", config.DB_FILE)
    log.info(env.setup_ffmpeg())
    yield


# 关掉自带的接口文档页，界面只有 static 里的那一套
app = FastAPI(title="视频解析工具箱", docs_url=None, redoc_url=None, lifespan=lifespan)
runner = TaskRunner()


# ---------- 模型 ----------

# 请求体模型：字段在这里声明，FastAPI 自动校验，缺字段会直接返回 422
class ParseIn(BaseModel):
    url: str


class TextIn(BaseModel):
    text: str


# meta 用解析结果原样回传，下载时不再重新解析一次
class DownloadIn(BaseModel):
    meta: dict[str, Any]
    quality: str = "best"


# 全部可选：只提交要改的项，没提交的保持原值
class ConfigIn(BaseModel):
    download_dir: str | None = None
    browser: str | None = None
    max_concurrent: int | None = None
    filename_with_author: bool | None = None
    save_cover: bool | None = None


# ---------- 页面与静态资源 ----------

# 有些 Windows 机器的注册表把 .js 登记成 text/plain，浏览器会拒绝加载 ES 模块，
# 导致去水印的后台线程起不来。这里显式纠正，保证换机器也一样。
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.exception_handler(Exception)
def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    """没预料到的错误也要返回 JSON。

    默认会返回纯文本 Internal Server Error，界面按 JSON 解析就报
    「Unexpected token 'I'」，真正的原因反而看不到。这里统一成中文提示，
    堆栈写进日志，方便回头查。
    """
    log.exception("接口异常｜%s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "服务处理这条请求时出错，详细信息已写入 logs/app.log，可以把它发给维护者。"},
    )


# ---------- 配置 ----------

@app.get("/api/config")
def get_config() -> dict[str, Any]:
    cfg = config.load()
    cfg["browser_choices"] = config.BROWSER_CHOICES
    cfg["cookie_file_ready"] = _has_any_cookie()
    return cfg


@app.post("/api/config")
def set_config(body: ConfigIn) -> dict[str, Any]:
    patch = body.model_dump(exclude_none=True)
    if "max_concurrent" in patch:
        # 并发数限制在 1–5，超出范围的输入按边界取值
        patch["max_concurrent"] = max(1, min(5, int(patch["max_concurrent"])))
    cfg = config.save(patch)
    cfg["browser_choices"] = config.BROWSER_CHOICES
    cfg["cookie_file_ready"] = _has_any_cookie()
    return cfg


def _has_any_cookie() -> bool:
    """任意一个平台的凭证文件存在，就算准备就绪。"""
    if (config.APP_DIR / "cookies.txt").exists():
        return True
    return any(accounts.is_logged_in(key) for key in accounts.PLATFORMS)


# ---------- 解析与下载 ----------

@app.post("/api/identify")
def identify(body: TextIn) -> dict[str, Any]:
    """只做识别，不联网：把整段文字里的链接挑出来并判断归属。

    先把清单交给界面，再逐条解析，用户不用对着空白等。
    """
    urls = links.extract_all(body.text)
    if not urls:
        raise HTTPException(400, "没有在粘贴的内容里找到链接，请重新复制完整的分享信息。")

    # 一次贴太多会被平台限流，也容易看不过来，超出部分先不处理
    limit = 50
    truncated = max(0, len(urls) - limit)
    if truncated:
        urls = urls[:limit]
        log.warning("批量识别｜链接过多，本次只取前 %d 条，忽略 %d 条", limit, truncated)

    items: list[dict[str, Any]] = []
    # 按「平台+作品编号」判重：同一条视频换个分享文案也能认出来
    seen: dict[tuple[str, str], int] = {}
    counts: dict[str, int] = {}
    for url in urls:
        platform = links.detect_platform(url)
        key = platform[0] if platform else "other"
        label = platform[1] if platform else "未识别平台"
        ident = links.identity(url)
        duplicate_of = seen.get(ident)
        if duplicate_of is None:
            seen[ident] = len(items)
        counts[label] = counts.get(label, 0) + 1
        items.append({
            "url": url,
            "platform": key,
            "platform_label": label,
            "known": platform is not None,
            "duplicate_of": duplicate_of,
        })
    log.info("批量识别｜共 %d 条｜%s", len(items), counts)
    return {"items": items, "counts": counts, "total": len(items), "truncated": truncated}


@app.post("/api/parse")
def parse(body: ParseIn) -> dict[str, Any]:
    # 粘贴进来的通常是整段分享文本，先取出真正的链接
    url = downloader.extract_url(body.url)
    if not url:
        raise HTTPException(400, "没有在粘贴的内容里找到链接，请重新复制完整的分享信息。")

    platform, _ = downloader.detect_platform(url) or ("", "")
    cfg = config.load()
    log.info("解析开始｜平台=%s｜链接=%s", platform or "未知", url)
    try:
        meta = downloader.probe(
            url,
            browser=cfg.get("browser") or None,
            cookiefile=downloader.cookiefile_for(url),
        )
        log.info("解析成功｜平台=%s｜标题=%s", platform or "?", meta.get("title", ""))
        return meta
    except ParseError as exc:
        log.warning("解析失败｜平台=%s｜原因=%s", platform or "?", exc.message)
        raise HTTPException(400, exc.message) from exc
    except Exception as exc:  # 没预料到的错误，把堆栈留下来才好排查
        log.exception("解析异常｜平台=%s｜链接=%s", platform or "?", url)
        raise HTTPException(500, "解析时出现没有预料到的问题，详细信息已写入日志。") from exc


@app.post("/api/download")
def download(body: DownloadIn) -> dict[str, Any]:
    url = downloader.extract_url(body.meta.get("url") or "")
    if not url:
        raise HTTPException(400, "没有在粘贴的内容里找到链接。")
    meta = safe_obj(dict(body.meta))
    meta["url"] = url  # 记录里存干净的链接，方便重试和查看
    log.info(
        "加入下载｜平台=%s｜清晰度=%s｜标题=%s",
        meta.get("platform_label") or meta.get("platform") or "?",
        body.quality,
        meta.get("title", ""),
    )
    task_id = runner.submit(meta, body.quality)
    return {"task_id": task_id}


# ---------- 主页解析 ----------

class ProfileIn(BaseModel):
    url: str
    want: int = 24


class FavoriteIn(BaseModel):
    platform: str
    uid: str
    url: str
    name: str = ""
    avatar: str = ""


@app.post("/api/profile")
def profile_fetch(body: ProfileIn) -> dict[str, Any]:
    url = links.extract_url(body.url)
    hit = profile.detect(url)
    if not hit:
        raise HTTPException(400, f"主页解析目前支持{profile.supported_labels()}，请粘贴账号主页链接。")
    log.info("主页解析开始｜平台=%s｜链接=%s", hit[0], url)
    try:
        return profile.fetch(url, want=body.want)
    except ParseError as exc:
        log.warning("主页解析失败｜%s", exc.message)
        raise HTTPException(400, exc.message) from exc
    except Exception as exc:
        log.exception("主页解析异常｜链接=%s", url)
        raise HTTPException(500, "读主页时出现没有预料到的问题，详细信息已写入日志。") from exc


@app.get("/api/favorites")
def favorites_list() -> dict[str, Any]:
    return {"items": storage.list_favorites()}


@app.post("/api/favorites")
def favorites_add(body: FavoriteIn) -> dict[str, Any]:
    storage.add_favorite(safe_obj(body.model_dump()))
    log.info("收藏博主｜平台=%s｜名称=%s", body.platform, body.name)
    return {"ok": True}


@app.delete("/api/favorites/{key}")
def favorites_remove(key: str) -> dict[str, Any]:
    storage.remove_favorite(key)
    return {"ok": True}


# ---------- 微信视频号 ----------

@app.get("/api/wechat/played")
def wechat_played(refresh: int = 0) -> dict[str, Any]:
    """列出本机微信里播放过、还能取到地址的视频。"""
    log.info("视频号列表｜刷新=%s", bool(refresh))
    try:
        items = wechat.list_played(refresh=bool(refresh))
    except ParseError as exc:
        log.warning("视频号列表失败｜%s", exc.message)
        raise HTTPException(400, exc.message) from exc
    except Exception as exc:
        log.exception("视频号列表异常")
        raise HTTPException(500, "读取本机微信时出现问题，详细信息已写入日志。") from exc
    return {"items": items}


class WechatDownloadIn(BaseModel):
    ident: str
    quality: str = "best"


# 封面缓存在内存里，列表反复刷新时不用重复去取图
_wx_cover_cache: dict[str, bytes] = {}
_cover_cache: dict[str, tuple[bytes, str]] = {}


@app.get("/api/wechat/cover")
def wechat_cover(ident: str):
    """封面图要带来源标识才取得到，由后端代取，避免界面上图片空白。"""
    from fastapi import Response

    if ident in _wx_cover_cache:
        return Response(_wx_cover_cache[ident], media_type="image/jpeg")
    try:
        video = wechat.find_by_ident(ident)
    except ParseError as exc:
        raise HTTPException(404, exc.message) from exc
    except Exception as exc:  # noqa: BLE001
        # 封面只是装饰，微信没开、内存读不到等情况一律当取不到，不要抛 500
        log.warning("视频号封面取不到｜ident=%s｜%s", ident[:12], exc)
        raise HTTPException(404, "封面取不到，刷新视频号列表后重试") from exc
    if not video.cover:
        raise HTTPException(404, "没有封面")
    data = wechat.fetch_cover(video.cover)
    if not data:
        raise HTTPException(404, "封面取不到")
    _wx_cover_cache[ident] = data
    return Response(data, media_type="image/jpeg")


@app.get("/api/cover")
def cover(url: str):
    """微博等平台的封面图要带来源标识才取得到，由后端代取。"""
    import urllib.request
    from urllib.parse import urlparse

    from fastapi import Response

    host = (urlparse(url).hostname or "").lower()
    # 只代取这些图片域名，避免这个接口变成任意地址的转发器
    allowed = (
        "sinaimg.cn", "weibo.com", "weibo.cn", "yximgs.com", "kwimgs.com", "gifshow.com",
        "douyinpic.com", "douyinstatic.com", "byteimg.com", "zjcdn.com", "hdslb.com",
        "xhscdn.com",
    )
    if not any(host == h or host.endswith("." + h) for h in allowed):
        raise HTTPException(400, "不支持的封面地址")
    if url in _cover_cache:
        cached, cached_kind = _cover_cache[url]
        return Response(cached, media_type=cached_kind)
    if "sinaimg" in host or "weibo" in host:
        referer = "https://weibo.com/"
    elif "douyinpic" in host or "byteimg" in host or "douyinstatic" in host:
        referer = "https://www.douyin.com/"
    elif "hdslb" in host:
        referer = "https://www.bilibili.com/"
    elif "xhscdn" in host:
        referer = "https://www.xiaohongshu.com/"
    else:
        referer = "https://www.kuaishou.com/"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": referer})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            # 最多读 4MB，防止异常地址返回超大内容
            data = resp.read(4 * 1024 * 1024)
            kind = resp.headers.get("Content-Type", "image/jpeg")
    except Exception as exc:
        raise HTTPException(404, "封面取不到") from exc
    if not data:
        raise HTTPException(404, "封面取不到")
    _cover_cache[url] = (data, kind)
    return Response(data, media_type=kind)


@app.post("/api/wechat/download")
def wechat_download(body: WechatDownloadIn) -> dict[str, Any]:
    try:
        video = wechat.find_by_ident(body.ident)
    except ParseError as exc:
        raise HTTPException(400, exc.message) from exc
    meta = {
        # 列表条目没有分享链接，用内部地址占位，下载时按编号取
        "url": downloader.LOCAL_PREFIX + video.ident,
        "platform": "wechat",
        "platform_label": "微信视频号",
        "title": video.title or "视频号视频",
        "author": video.author,
        "cover": video.cover,
    }
    log.info("加入下载｜平台=微信视频号｜清晰度=%s｜标题=%s", body.quality, meta["title"])
    task_id = runner.submit(meta, body.quality)
    return {"task_id": task_id}


# ---------- 任务记录 ----------

@app.get("/api/tasks")
def tasks() -> dict[str, Any]:
    return {"tasks": storage.list_tasks()}


@app.post("/api/tasks/{task_id}/cancel")
def cancel(task_id: str) -> dict[str, Any]:
    runner.cancel(task_id)
    return {"ok": True}


# 重试是按原参数新建一条任务，旧记录保留，方便对照失败原因
@app.post("/api/tasks/{task_id}/retry")
def retry(task_id: str) -> dict[str, Any]:
    new_id = runner.retry(task_id)
    if not new_id:
        raise HTTPException(404, "没有找到这条记录。")
    return {"task_id": new_id}


@app.delete("/api/tasks/{task_id}")
def remove(task_id: str) -> dict[str, Any]:
    storage.delete(task_id)
    return {"ok": True}


# 只清完成、失败、已取消的记录，排队和下载中的保留
@app.post("/api/tasks/clear")
def clear() -> dict[str, Any]:
    return {"removed": storage.clear_finished()}


# ---------- 账号登录 ----------

@app.get("/api/accounts")
def accounts_list() -> dict[str, Any]:
    return {"accounts": accounts.manager.snapshot()}


@app.post("/api/accounts/{key}/login")
def account_login(key: str) -> dict[str, Any]:
    if key not in accounts.PLATFORMS:
        raise HTTPException(404, "没有这个平台。")
    log.info("扫码登录｜平台=%s｜开始", key)
    accounts.manager.start(key)
    return {"ok": True}


@app.post("/api/accounts/{key}/cancel")
def account_cancel(key: str) -> dict[str, Any]:
    accounts.manager.cancel(key)
    return {"ok": True}


@app.post("/api/accounts/{key}/confirm")
def account_confirm(key: str) -> dict[str, Any]:
    """用户手动确认已经扫完码，把当前窗口里的凭证存下来。"""
    accounts.manager.confirm(key)
    return {"ok": True}


@app.post("/api/accounts/{key}/logout")
def account_logout(key: str) -> dict[str, Any]:
    if key not in accounts.PLATFORMS:
        raise HTTPException(404, "没有这个平台。")
    accounts.manager.logout(key)
    log.info("退出登录｜平台=%s", key)
    return {"ok": True}


@app.post("/api/reset")
def reset_all() -> dict[str, Any]:
    """恢复默认状态：本机留下的账号信息、记录、日志、设置全部回到刚拿到工具的样子。

    给别人用之前点一次，本机不会留下任何账号信息和使用痕迹。
    已经下载到硬盘上的视频不会动，那些是你要交给别人的成果。
    """
    for key in accounts.PLATFORMS:
        accounts.manager.logout(key)

    removed_records = storage.clear_all()
    # 早期版本存过其它平台的凭证文件，这里一并扫掉，避免留下残留
    for leftover in config.APP_DIR.glob("cookies*"):
        try:
            leftover.unlink()
        except OSError:
            log.warning("没能删除 %s", leftover)
    # 早期版本会把扫码窗口的浏览器配置留在 browser/，现在的扫码用临时窗口，
    # 不再产生这个目录；这里保留清理，方便旧版本升级上来的机器一起扫干净
    browser_root = config.APP_DIR / "browser"
    if browser_root.exists():
        shutil.rmtree(browser_root, ignore_errors=True)

    cfg = config.reset()

    # 记录删掉后，旧内容还留在数据库文件的空页里，先 VACUUM 重写文件；
    # 能删掉文件更彻底，删不掉（被占用）也已经没有旧内容了
    try:
        storage.vacuum()
    except Exception as exc:  # noqa: BLE001
        log.warning("数据库整理没做成：%s", exc)
    db_removed = False
    try:
        if config.DB_FILE.exists():
            config.DB_FILE.unlink()
            db_removed = True
    except OSError as exc:
        log.info("数据库文件正被占用，已整理并清空，不影响交付：%s", exc)
    storage.init()

    # 安装脚本记下的本机解释器路径，换台机器就没意义了
    note = config.APP_DIR / ".env-python.txt"
    if note.exists():
        try:
            note.unlink()
        except OSError:
            pass

    # 编译缓存里带着本机绝对路径，一并扫掉（运行时会自动重建）
    for cache in config.APP_DIR.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)

    removed_logs = _clear_log_files()
    log.info(
        "恢复默认状态｜记录=%s 条｜日志文件=%s 个｜数据库文件已删除=%s｜设置已恢复默认",
        removed_records, removed_logs, db_removed,
    )
    return {
        "removed": removed_records,
        "removed_logs": removed_logs,
        "db_removed": db_removed,
        "config": cfg,
    }


# ---------- 图片去水印 ----------

class ImageSaveIn(BaseModel):
    data_url: str
    filename: str = ""
    subfolder: str = ""


@app.post("/api/image/save")
def image_save(body: ImageSaveIn) -> dict[str, Any]:
    """界面在本机算完的图片传回来落盘，仍然只写到用户自己的下载目录。"""
    import base64
    import binascii

    head, _, payload = body.data_url.partition(",")
    if not payload or "base64" not in head:
        raise HTTPException(400, "图片数据格式不对")
    try:
        data = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(400, "图片数据读不出来") from exc
    if not data:
        raise HTTPException(400, "图片是空的")
    # 单张上限 60MB；base64 传回来还会比原文件大约三分之一
    if len(data) > 60 * 1024 * 1024:
        raise HTTPException(400, "图片超过 60MB，先缩小尺寸再保存")

    kind = "png" if "png" in head else "jpg"
    cfg = config.load()
    out_dir = Path(cfg["download_dir"])
    if body.subfolder:
        out_dir = out_dir / downloader.safe_name(body.subfolder, 60)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = downloader.safe_name(Path(body.filename or "图片").stem, 80)
    target = out_dir / f"{stem}.{kind}"
    # 同名不覆盖，按 _1、_2 递增另存，避免把已有文件顶掉
    index = 1
    while target.exists():
        target = out_dir / f"{stem}_{index}.{kind}"
        index += 1
    target.write_bytes(data)
    log.info("图片已保存｜文件=%s｜大小=%.1fKB", target, len(data) / 1024)
    return {"path": str(target), "size": len(data)}


# ---------- 批量图片：读本机文件夹 ----------

# 一次最多列 300 张，超出的计入 skipped 交给界面提示
_IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
_IMG_MAX = 300
# 编号到真实路径的映射只存在内存里，重启服务后要重新选文件夹
_img_sources: dict[str, Path] = {}
_img_seq = 0


class ImageScanIn(BaseModel):
    folder: str


@app.post("/api/image/pick-folder")
def image_pick_folder() -> dict[str, Any]:
    """给批量图片用的文件夹选择框，和下载目录选择互不影响。"""
    if not _folder_dialog_available():
        return {"path": "", "unsupported": True}
    return {"path": _ask_folder("选择要处理的图片文件夹", config.load()["download_dir"])}


@app.post("/api/image/scan")
def image_scan(body: ImageScanIn) -> dict[str, Any]:
    """列出文件夹里的图片。只登记本次列出的文件，界面按编号取图，不接受任意路径。"""
    global _img_seq
    folder = Path(body.folder.strip().strip('"'))
    if not folder.is_dir():
        raise HTTPException(400, "这个文件夹读不到，重新选一次")

    # 只读图片头拿宽高，不解码整张图；打不开的计入 skipped
    from PIL import Image

    items: list[dict[str, Any]] = []
    skipped = 0
    for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file() or path.suffix.lower() not in _IMG_EXT:
            continue
        if len(items) >= _IMG_MAX:
            skipped += 1
            continue
        try:
            with Image.open(path) as im:
                width, height = im.size
        except Exception:
            skipped += 1
            continue
        _img_seq += 1
        key = f"img{_img_seq}"
        _img_sources[key] = path
        items.append({
            "id": key,
            "name": path.name,
            "size": path.stat().st_size,
            "width": width,
            "height": height,
        })
    log.info("批量图片｜文件夹=%s｜图片=%d｜跳过=%d", folder, len(items), skipped)
    return {"folder": str(folder), "items": items, "skipped": skipped, "limit": _IMG_MAX}


# 按编号回原图给前端处理，路径不由前端传入
@app.get("/api/image/local")
def image_local(id: str) -> FileResponse:
    path = _img_sources.get(id)
    if not path or not path.is_file():
        raise HTTPException(404, "这张图已经不在了，重新选一次文件夹")
    return FileResponse(path)


# ---------- 辅助 ----------

# tkinter 是可选依赖：有些 Python 发行版没带，这时界面改为手动填路径
def _tk_available() -> bool:
    try:
        import tkinter  # noqa: F401
        from tkinter import filedialog  # noqa: F401
    except ImportError:
        return False
    return True


def _folder_dialog_available() -> bool:
    # Mac 自带系统对话框命令，不依赖 tkinter（Homebrew 的 Python 常常没带 tk）
    return sys.platform == "darwin" or _tk_available()


def _ask_folder_mac(title: str, initial: str) -> str:
    """用 macOS 自带的选文件夹对话框，返回 POSIX 路径。"""
    script = f'POSIX path of (choose folder with prompt "{title}")'
    try:
        out = subprocess.run(
            ["osascript", "-e", script],
            capture_output=True, text=True, timeout=600,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if out.returncode != 0:      # 用户点了取消
        return ""
    return out.stdout.strip()


def _ask_folder(title: str, initial: str) -> str:
    """系统文件夹选择框。弹窗放独立线程，避免卡住服务。"""
    if sys.platform == "darwin":
        result: dict[str, str] = {}
        thread = threading.Thread(
            target=lambda: result.update(path=_ask_folder_mac(title, initial)), daemon=True
        )
        thread.start()
        thread.join(timeout=600)
        return result.get("path") or ""
    if not _tk_available():
        return ""
    import tkinter as tk
    from tkinter import filedialog

    # 隐藏 tk 主窗口、对话框置顶；用完销毁，不留残余窗口
    def _ask() -> str:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            return filedialog.askdirectory(
                title=title,
                initialdir=initial if Path(initial).exists() else None,
            )
        finally:
            root.destroy()

    result: dict[str, str] = {}
    thread = threading.Thread(target=lambda: result.update(path=_ask()), daemon=True)
    thread.start()
    thread.join(timeout=600)
    return result.get("path") or ""


@app.post("/api/pick-folder")
def pick_folder() -> dict[str, Any]:
    """弹出系统文件夹选择框，避免用户手填路径出错。"""
    if not _folder_dialog_available():
        return {"path": "", "unsupported": True}
    return {"path": _ask_folder("选择视频保存目录", config.load()["download_dir"])}


@app.post("/api/open-folder")
def open_folder() -> dict[str, Any]:
    path = Path(config.load()["download_dir"])
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        subprocess.Popen(["explorer", str(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])
    return {"path": str(path)}


# 8765 被占用就往后顺延，最多试 20 个端口
def _free_port(start: int = 8765) -> int:
    for port in range(start, start + 20):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    return start


def main() -> None:
    port = _free_port()
    url = f"http://127.0.0.1:{port}"

    print(flush=True)
    print("=" * 46, flush=True)
    print("  视频解析工具箱", flush=True)
    print("=" * 46, flush=True)
    print(f"  地址：{url}", flush=True)
    print("  关闭这个窗口即可停止服务", flush=True)
    print("=" * 46, flush=True)
    print(flush=True)
    print("正在启动，浏览器会自动打开…", flush=True)
    print(flush=True)

    def _open() -> None:
        webbrowser.open(url)

    # 延迟 1.2 秒再开浏览器，等服务真正起来，避免打开时连接被拒
    threading.Timer(1.2, _open).start()

    import uvicorn

    # 只绑 127.0.0.1，同一局域网里的其它机器访问不到
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()

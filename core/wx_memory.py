"""从微信播放进程的内存里取出视频号的视频地址与解密密钥。

微信客户端播放视频号时，会把视频信息（地址、清晰度列表、解密密钥）放在
播放进程的内存里。这里只读取、不修改，也不注入任何东西。

前提：需要先在电脑版微信里播放过该视频。

这套读内存的接口只有 Windows 有，所以本模块只在 Windows 上被导入，
非 Windows 由上层 wechat 模块给出明确的不支持说明。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("video_tool")

# 只申请「查询信息 + 读内存」两种权限，不申请写内存
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
# 只读这几种页保护属性，守护页和不可读页一律跳过
READABLE = {0x02, 0x04, 0x20, 0x40}
# 单块超过 64MB 就跳过，避免一次分配过大的缓冲区
MAX_REGION = 64 * 1024 * 1024

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)


class _MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wt.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
    ]


@dataclass
class WxVideo:
    """一条可下载的视频号视频。"""

    url: str
    token: str
    decode_key: int
    title: str = ""
    author: str = ""
    cover: str = ""
    duration: int = 0
    width: int = 0
    height: int = 0
    file_size: int = 0
    file_format: str = ""
    codec: str = ""
    qualities: list[dict[str, Any]] = field(default_factory=list)

    # 用地址里的 encfilekey 当稳定编号：同一条视频换了 token 也认得出
    @property
    def ident(self) -> str:
        m = re.search(r"encfilekey=([^&]+)", self.url)
        return m.group(1)[:60] if m else self.url[:60]

    def download_url(self, file_format: str = "") -> str:
        """拼出完整下载地址。指定 file_format 可切换清晰度。"""
        url = self.url + self.token
        # 先去掉原有的清晰度标记再拼新的，避免同名参数出现两次
        url = re.sub(r"&X-snsvideoflag=[^&]*", "", url)
        fmt = file_format or self.file_format
        if fmt:
            url += f"&X-snsvideoflag={fmt}"
        return url

    def to_dict(self) -> dict[str, Any]:
        return {
            "ident": self.ident,
            "title": self.title or "视频号视频",
            "author": self.author,
            "cover": self.cover,
            "duration": self.duration,
            "width": self.width,
            "height": self.height,
            "file_size": self.file_size,
            "file_format": self.file_format,
            "codec": self.codec,
            "qualities": self.qualities,
        }


def find_wechat_pids() -> list[int]:
    """找出微信的播放进程。"""
    count = 4096
    arr = (wt.DWORD * count)()
    needed = wt.DWORD()
    if not _psapi.EnumProcesses(ctypes.byref(arr), ctypes.sizeof(arr), ctypes.byref(needed)):
        return []
    pids: list[int] = []
    buf = ctypes.create_unicode_buffer(1024)
    for i in range(needed.value // ctypes.sizeof(wt.DWORD)):
        pid = arr[i]
        if not pid:
            continue
        # 打不开的进程（系统进程、权限不足）直接跳过，不影响其它进程
        handle = _kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if not handle:
            continue
        size = wt.DWORD(1024)
        ok = _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        _kernel32.CloseHandle(handle)
        if not ok:
            continue
        name = buf.value.rsplit("\\", 1)[-1].lower()
        # 新旧版微信的播放进程名不同，三种都认
        if name in ("wechatappex.exe", "weixin.exe", "wechat.exe"):
            pids.append(pid)
    return pids


# 以 decode_key 为锚点：它紧挨着视频地址，先找密钥再回溯取地址
_KEY_RE = re.compile(rb'"decode_key"\s*:\s*"(\d+)"')
_URL_RE = re.compile(rb'"url"\s*:\s*"(https://finder\.video\.qq\.com/251/20302/stodownload\?[^"]+)"')
_TOKEN_RE = re.compile(rb'"url_token"\s*:\s*"([^"]*)"')
_COVER_RE = re.compile(rb'"cover_url"\s*:\s*"(https[^"]+)"')
_LEN_RE = re.compile(rb'"video_play_len"\s*:\s*(\d+)')

# 完整的内容对象长这样：
#   {"id":"...","nickname":"作者","username":"...","object_desc":{"description":"标题","media":[{...}]}}
# 播放日志里也有一份视频信息，但那份没有作者和标题，所以两种副本要分开处理再合并。
_FEED_RE = re.compile(
    rb'"id"\s*:\s*"(\d{10,25})"\s*,\s*"nickname"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*'
    rb'"username"\s*:\s*"(?:[^"\\]|\\.)*"\s*,\s*"object_desc"\s*:\s*\{\s*'
    rb'"description"\s*:\s*"((?:[^"\\]|\\.)*)"'
)
_STR = rb'(?:[^"\\]|\\.)*'


def _decode_text(raw: bytes) -> str:
    text = raw.decode("utf-8", "ignore")
    text = text.replace("\\n", " ").replace("\\r", " ").replace('\\"', '"').replace("\\/", "/")
    if "\\u" in text:
        try:
            text = re.sub(
                r"\\u([0-9a-fA-F]{4})",
                lambda m: chr(int(m.group(1), 16)),
                text,
            )
        except Exception:  # noqa: BLE001
            pass
    return " ".join(text.split())


def _find_owner(data: bytes) -> dict[str, dict[str, str]]:
    """从完整内容对象里取作者和标题，并顺带取出它对应的视频地址。"""
    result: dict[str, dict[str, str]] = {}
    for match in _FEED_RE.finditer(data):
        # 标题对象后面 400 字节内应出现视频地址，用它把作者标题和地址对上
        tail = data[match.end(): match.end() + 400]
        url = _URL_RE.search(tail)
        if not url:
            continue
        ident = _ident_of(url.group(1).decode("utf-8", "ignore"))
        result[ident] = {
            "author": _decode_text(match.group(2)),
            "title": _decode_text(match.group(3)),
        }
    return result


def _ident_of(url: str) -> str:
    found = re.search(r"encfilekey=([^&]+)", url)
    return found.group(1)[:60] if found else url[:60]


def _best_spec(specs: list[dict[str, Any]]) -> dict[str, Any]:
    """挑清晰度最高的一档：先比分辨率，再比码率。"""
    usable = [s for s in specs if s.get("file_format")]
    if not usable:
        return {}
    return max(
        usable,
        key=lambda s: (
            float(s.get("width") or 0) * float(s.get("height") or 0),
            int(s.get("video_bitrate") or 0),
            int(s.get("file_size") or 0),
        ),
    )


# 密钥前 4 万字节内找最近的 url，后 6000 字节内找 url_token；缺 token 就丢弃
def _parse_at(data: bytes, pos: int, key: int) -> WxVideo | None:
    left = data[max(0, pos - 40000): pos]
    right = data[pos: pos + 6000]

    urls = list(_URL_RE.finditer(left))
    if not urls:
        return None
    # 取离密钥最近的那条地址：同一块内存里可能留着多条历史地址
    url = urls[-1].group(1).decode("utf-8", "ignore")

    token_match = _TOKEN_RE.search(right)
    token = token_match.group(1).decode("utf-8", "ignore") if token_match else ""
    if not token:
        return None

    video = WxVideo(url=url, token=token, decode_key=key)

    # 封面和时长同样取最近一次出现的值
    cover = _COVER_RE.findall(left)
    if cover:
        video.cover = cover[-1].decode("utf-8", "ignore")

    length = _LEN_RE.findall(left)
    if length:
        video.duration = int(length[-1])

    # 清晰度列表：用 JSON 解析器精确取出数组
    spec_pos = left.rfind(b'"spec":')
    if spec_pos >= 0:
        bracket = left.find(b"[", spec_pos)
        if bracket >= 0:
            try:
                text = left[bracket:].decode("utf-8", "ignore")
                specs, _ = json.JSONDecoder().raw_decode(text)
                if isinstance(specs, list) and specs:
                    video.qualities = [
                        {
                            "file_format": s.get("file_format", ""),
                            "width": int(s.get("width") or 0),
                            "height": int(s.get("height") or 0),
                            "codec": s.get("coding_format", ""),
                            "file_size": int(s.get("file_size") or 0),
                            "bitrate": int(s.get("video_bitrate") or 0),
                        }
                        for s in specs
                        if isinstance(s, dict)
                    ]
                    best = _best_spec(specs)
                    video.file_format = best.get("file_format", "")
                    video.width = int(best.get("width") or 0)
                    video.height = int(best.get("height") or 0)
                    video.file_size = int(best.get("file_size") or 0)
                    video.codec = best.get("coding_format", "")
            except Exception:  # noqa: BLE001
                pass

    return video


def scan_process(pid: int) -> tuple[dict[str, WxVideo], dict[str, dict[str, str]]]:
    """返回 {编号: 视频信息} 和 {编号: 作者标题}。"""
    handle = _kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
    if not handle:
        return {}, {}
    found: dict[str, WxVideo] = {}
    meta: dict[str, dict[str, str]] = {}
    address = 0
    info = _MEMORY_BASIC_INFORMATION()
    scanned = 0
    try:
        while _kernel32.VirtualQueryEx(
            handle, ctypes.c_void_p(address), ctypes.byref(info), ctypes.sizeof(info)
        ):
            size = info.RegionSize
            # 只扫已提交、可读、且不超过上限的内存块
            if (
                info.State == MEM_COMMIT
                and info.Protect in READABLE
                and 0 < size <= MAX_REGION
            ):
                buf = ctypes.create_string_buffer(size)
                read = ctypes.c_size_t(0)
                if _kernel32.ReadProcessMemory(
                    handle, ctypes.c_void_p(info.BaseAddress), buf, size, ctypes.byref(read)
                ):
                    data = buf.raw[: read.value]
                    scanned += read.value
                    meta.update(_find_owner(data))
                    for match in _KEY_RE.finditer(data):
                        try:
                            key = int(match.group(1))
                        except ValueError:
                            continue
                        video = _parse_at(data, match.start(), key)
                        if video is None:
                            continue
                        # 同一编号保留文件更大的那份
                        old = found.get(video.ident)
                        if old is None or video.file_size > old.file_size:
                            found[video.ident] = video
            # 按块步进继续查询；超过用户态地址上限就停
            address = (info.BaseAddress or 0) + size
            if address > 0x7FFFFFFFFFFF:
                break
    finally:
        _kernel32.CloseHandle(handle)
    logger.info(
        "视频号内存扫描 pid=%s 读取 %.0fMB 视频 %d 条 文字信息 %d 条",
        pid, scanned / 1048576, len(found), len(meta),
    )
    return found, meta


def collect() -> list[WxVideo]:
    """扫描所有微信进程，返回去重后的视频列表。"""
    pids = find_wechat_pids()
    if not pids:
        raise RuntimeError("没有找到正在运行的微信。请先打开电脑版微信并登录。")
    merged: dict[str, WxVideo] = {}
    meta: dict[str, dict[str, str]] = {}
    for pid in pids:
        videos, info = scan_process(pid)
        meta.update(info)
        for ident, video in videos.items():
            old = merged.get(ident)
            if old is None or video.file_size > old.file_size:
                merged[ident] = video
    # 地址和作者标题来自两种副本，最后按编号合并到一起
    for ident, video in merged.items():
        info = meta.get(ident)
        if info:
            video.title = info.get("title") or ""
            video.author = info.get("author") or ""
    items = sorted(merged.values(), key=lambda v: (v.duration, v.file_size), reverse=True)
    logger.info("视频号共取到 %d 条视频，其中 %d 条带标题", len(items), sum(1 for v in items if v.title))
    return items

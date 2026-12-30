"""换一台新电脑也能跑起来所需的环境适配。

两件事：
1. ffmpeg 优先用工具目录里 bin 文件夹的那份。他人机器上大多没有 ffmpeg，
   安装脚本会把它下到 bin 里，不动系统 PATH，删掉工具目录就一起没了。
2. 浏览器优先用本机已装的 Edge；Mac 上一般没有 Edge，退回 Playwright 自带的
   Chromium。两个都没有时给一句能照做的提示，而不是抛英文报错。
"""
from __future__ import annotations

import logging
import os
import shutil
import sys
from pathlib import Path

from . import config

log = logging.getLogger("video_tool.env")

BIN_DIR = config.APP_DIR / "bin"


def ffmpeg_dir() -> Path | None:
    """返回工具自带的 ffmpeg 所在目录，没有就返回 None。"""
    exe = "ffmpeg.exe" if sys.platform == "win32" else "ffmpeg"
    if (BIN_DIR / exe).exists():
        return BIN_DIR
    return None


def setup_ffmpeg() -> str:
    """让解析库能找到 ffmpeg，返回一句给日志看的状态说明。"""
    local = ffmpeg_dir()
    if local:
        # 放在最前面，优先于系统里可能存在的旧版本
        # 只改本进程的环境变量，不写系统 PATH，关掉工具就没有影响
        os.environ["PATH"] = str(local) + os.pathsep + os.environ.get("PATH", "")
        return f"ffmpeg 用工具自带的：{local}"
    found = shutil.which("ffmpeg")
    if found:
        return f"ffmpeg 用系统里的：{found}"
    return "没有找到 ffmpeg，哔哩哔哩高画质合并会失败，请先运行安装环境脚本"


def launch_browser(pw, headless: bool):
    """开一个受控浏览器。Edge 不在就退回 Chromium。"""
    # 关掉 Blink 的自动化标记，减少页面把受控浏览器当成机器人
    args = ["--disable-blink-features=AutomationControlled"]
    try:
        return pw.chromium.launch(channel="msedge", headless=headless, args=args)
    except Exception as exc:  # noqa: BLE001
        first = exc
        log.info("本机 Edge 不可用，改用自带 Chromium：%s", str(exc)[:160])

    try:
        return pw.chromium.launch(headless=headless, args=args)
    except Exception as exc:  # noqa: BLE001
        log.warning("Chromium 也打不开：%s｜Edge 报错：%s", str(exc)[:200], str(first)[:200])
        # 两条路都失败：给一句能照做的中文提示，不把英文异常抛给界面
        raise RuntimeError(
            "没能打开浏览器。请先双击运行「安装环境」脚本，它会装好浏览器组件；"
            "电脑上装了 Edge 的话也可以直接用 Edge。"
        ) from exc

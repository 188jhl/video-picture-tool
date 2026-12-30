"""账号登录：弹出一个独立的浏览器窗口，扫码后把登录凭证存成本平台专属文件。

为什么要单独开一个窗口：工具直接去读本机 Edge 或 Chrome 的登录信息时，
会撞上文件占用和新版加密，读不出来。让登录发生在一个由工具自己控制的
浏览器里，凭证是这个窗口刚生成的，可以直接导出，不需要破解任何东西。

每个平台存一个文件（cookies_douyin.txt 这类），因为各家凭证的过期时间
不一样，分开存能一眼看出是哪个平台过期了。
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config, env

log = logging.getLogger("video_tool.accounts")

# 扫码成功后浏览器里会出现的 Cookie 名字，出现任意一个即视为登录成功
PLATFORMS: dict[str, dict[str, Any]] = {
    "douyin": {
        "label": "抖音",
        "url": "https://www.douyin.com/",
        "tip": "通常不用登录。只有个别视频取不到时，再扫码试试。",
        "login_cookies": ["sessionid_ss", "sessionid", "sid_tt"],
    },
    "bilibili": {
        "label": "哔哩哔哩",
        "url": "https://passport.bilibili.com/login",
        "tip": "在弹出的窗口里选择「扫码登录」。不登录也能解析，登录后可取更高清晰度。",
        "login_cookies": ["SESSDATA"],
    },
    "xiaohongshu": {
        "label": "小红书",
        "url": "https://www.xiaohongshu.com/explore",
        "tip": "在弹出的窗口里扫码，扫完点右边的「我已扫码」。主页作品列表要登录后才显示。",
        # 小红书匿名访问时也会种一个 web_session，光看名字判断不出是否登录，
        # 所以这个平台靠用户点一下「我已扫码」来确认
        "login_cookies": [],
    },
    "kuaishou": {
        "label": "快手",
        "url": "https://www.kuaishou.com/",
        "tip": "在弹出的窗口里扫左下角「二维码登录」的码。要扫快手首页这个码，通行证站的码网页版不认。",
        # 快手有两套服务票据：通行证站发 web.api_st，网页版认 webday7_st。
        # 必须直接扫快手首页发的码，扫通行证站的码只会拿到前者，主页仍是未登录。
        "login_cookies": ["kuaishou.server.webday7_st", "kuaishou.server.web_st"],
    },
}

WAIT_TIMEOUT = 300  # 最长等待扫码的秒数
POLL_INTERVAL = 1.2


# 凭证文件放在工具目录、按平台分开，删掉工具目录就一起没了
def cookie_file(key: str) -> Path:
    return config.APP_DIR / f"cookies_{key}.txt"


def _meta_file(key: str) -> Path:
    return config.APP_DIR / f"cookies_{key}.json"


def is_logged_in(key: str) -> bool:
    """凭证文件在、且里面确实有这个平台认的会话票据，才算登录。

    只看文件在不在会误判：扫码中途存下的凭证可能只有通行证票据，
    界面显示"已登录"，实际访问主页仍是未登录。
    """
    path = cookie_file(key)
    if not path.exists():
        return False
    required = PLATFORMS.get(key, {}).get("login_cookies") or []
    if not required:
        # 小红书匿名也会种同名 cookie，靠用户确认，这里只能看文件
        return True
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    names = set()
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        # Netscape 格式每行 7 列：第 6 列是名字、第 7 列是值，值为空的行不算数
        parts = line.split("\t")
        if len(parts) >= 7 and parts[6]:
            names.add(parts[5])
    return any(n in names for n in required)


def login_time(key: str) -> str:
    try:
        return json.loads(_meta_file(key).read_text(encoding="utf-8")).get("at", "")
    except (OSError, json.JSONDecodeError):
        return ""


def _write_cookies(path: Path, cookies: list[dict[str, Any]]) -> int:
    """按 Netscape 格式写文件，解析库能直接读。"""
    lines = ["# Netscape HTTP Cookie File"]
    count = 0
    for c in cookies:
        domain = c.get("domain") or ""
        name = c.get("name") or ""
        if not domain or not name:
            continue
        # 域名以点开头表示包含子域，这一列要写 TRUE
        include_sub = "TRUE" if domain.startswith(".") else "FALSE"
        secure = "TRUE" if c.get("secure") else "FALSE"
        expires = c.get("expires") or 0
        try:
            expires = int(expires)
        except (TypeError, ValueError):
            expires = 0
        # 会话 Cookie 的 expires 是 -1，写文件时统一记 0
        if expires < 0:
            expires = 0
        lines.append(
            "\t".join([
                domain,
                include_sub,
                c.get("path") or "/",
                secure,
                str(expires),
                name,
                c.get("value") or "",
            ])
        )
        count += 1
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return count


# 把浏览器组件的英文报错按特征翻成能照做的中文，未命中给通用兜底
def _translate(raw: str) -> str:
    low = raw.lower()
    if "executable doesn't exist" in low or "msedge" in low and "not found" in low:
        return "没有在本机找到 Edge 浏览器。扫码登录需要 Edge，请先安装后再试。"
    if "user data directory is already in use" in low or "singletonlock" in low:
        return "上一次的登录窗口还没完全退出，等几秒再点一次「扫码登录」。"
    if "target page, context or browser has been closed" in low or "target closed" in low:
        return "登录窗口已被关闭，没有完成扫码。再点一次「扫码登录」可以重新打开。"
    if "timeout" in low or "err_name_not_resolved" in low or "err_internet_disconnected" in low:
        return "打开登录页超时，请检查网络后重试。"
    if "browser" in low and ("launch" in low or "executable" in low):
        return "浏览器窗口没有启动成功。请确认本机已安装 Edge。"
    return "登录过程中出现问题，请重试一次。"


class AccountManager:
    """每个平台一个登录线程，状态随时可查。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._states: dict[str, dict[str, Any]] = {
            key: {"state": "idle", "message": ""} for key in PLATFORMS
        }
        self._stop: set[str] = set()
        self._confirm: set[str] = set()
        self._threads: dict[str, threading.Thread] = {}
        # 每重新扫一次码递增编号，旧线程晚到的结果按编号丢弃
        self._gen: dict[str, int] = {}

    # ---------- 状态 ----------

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            states = {k: dict(v) for k, v in self._states.items()}

        out = []
        for key, meta in PLATFORMS.items():
            state = states.get(key, {})
            state_name = state.get("state", "idle")
            logged_in = is_logged_in(key)
            # 凭证文件被清掉后，残留的"登录成功"状态不再显示
            if state_name == "success" and not logged_in:
                state_name = "idle"
            out.append({
                "key": key,
                "label": meta["label"],
                "tip": meta["tip"],
                "state": state_name,
                "message": state.get("message", ""),
                "logged_in": logged_in,
                "login_time": login_time(key),
            })
        return out

    def _set(self, key: str, state: str, message: str = "", gen: int | None = None) -> None:
        """更新某个平台的状态。带上编号时，只接受最新那一次扫码的结果。"""
        with self._lock:
            if key not in self._states:
                return
            if gen is not None and self._gen.get(key, 0) != gen:
                return  # 这是上一次扫码留下的结果，别覆盖现在这一次
            self._states[key] = {"state": state, "message": message}
            if state in ("success", "failed") and message:
                log.info("扫码登录｜平台=%s｜结果=%s｜%s", key, state, message)

    # ---------- 动作 ----------

    def start(self, key: str) -> bool:
        if key not in PLATFORMS:
            return False
        with self._lock:
            thread = self._threads.get(key)
            # 只有确实还在等扫码时才不重复开窗口；
            # 窗口被关掉后线程已经结束，这时要允许重新打开
            if thread is not None and thread.is_alive() and self._states[key]["state"] == "waiting":
                return True
            self._states[key] = {"state": "waiting", "message": "正在打开登录窗口…"}
            self._stop.discard(key)
            self._confirm.discard(key)
            self._gen[key] = self._gen.get(key, 0) + 1
            gen = self._gen[key]
            thread = threading.Thread(target=self._login, args=(key, gen), daemon=True)
            self._threads[key] = thread
            thread.start()
        return True

    def confirm(self, key: str) -> bool:
        """用户说"我已经扫完了"，把窗口里当前的凭证存下来。"""
        if key not in PLATFORMS:
            return False
        with self._lock:
            self._confirm.add(key)
        return True

    # 只登记取消意图，登录线程在下一次轮询时看到才退出
    def cancel(self, key: str) -> bool:
        with self._lock:
            self._stop.add(key)
            if key in self._states and self._states[key]["state"] == "waiting":
                self._states[key] = {"state": "idle", "message": "已取消扫码"}
        return True

    # 只删本机凭证文件，不去平台注销，也不动浏览器里原有的登录
    def logout(self, key: str) -> bool:
        if key not in PLATFORMS:
            return False
        removed = False
        for path in (cookie_file(key), _meta_file(key)):
            if path.exists():
                try:
                    path.unlink()
                    removed = True
                except OSError:
                    pass
        self._set(key, "idle", "")
        return removed

    # ---------- 登录流程 ----------

    def _open_window(self, pw, meta: dict[str, Any]):
        """打开登录窗口。

        窗口被关掉后，浏览器进程有时要过几秒才完全退出，这期间再开新的会失败，
        表现就是"点了扫码却没反应"。所以这里失败会稍等再试，试不成才报错。
        """
        last: Exception | None = None
        ctx = None
        browser = None
        for attempt in range(3):
            try:
                # 优先用本机已装的 Edge，没有就用自带 Chromium；
                # 每次扫码用干净的临时窗口，不在磁盘上留下浏览器缓存
                browser = env.launch_browser(pw, headless=False)  # 必须可见，用户要扫码
                ctx = browser.new_context(viewport={"width": 1100, "height": 780})
                page = ctx.pages[0] if ctx.pages else ctx.new_page()

                page.goto(meta["url"], wait_until="domcontentloaded", timeout=60000)
                return page, browser, ctx
            except Exception as exc:
                # 刚关掉的窗口会让浏览器进程晚几秒退出，等一下再来
                last = exc
                if ctx is not None:
                    try:
                        ctx.close()
                    except Exception:
                        pass
                if browser is not None:
                    try:
                        browser.close()
                    except Exception:
                        pass
                ctx = None
                browser = None
                time.sleep(1.5 * (attempt + 1))
        raise last if last else RuntimeError("登录窗口没有打开")

    def _login(self, key: str, gen: int | None = None) -> None:
        meta = PLATFORMS[key]
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self._set(key, "failed", "缺少浏览器组件，请重新运行一次启动脚本。", gen)
            return

        ctx = None
        browser = None
        pw = None
        try:
            pw = sync_playwright().start()
            page, browser, ctx = self._open_window(pw, meta)
            self._set(key, "waiting", "请在弹出的窗口里完成扫码", gen)

            deadline = time.time() + WAIT_TIMEOUT
            handed = False
            # 最长等 5 分钟，每 1.2 秒查一次 Cookie；用户也可手动确认
            while time.time() < deadline:
                if key in self._stop:
                    self._set(key, "idle", "已取消扫码", gen)
                    return
                if page.is_closed():
                    self._set(key, "idle", "窗口已关闭，没有完成扫码，点「扫码登录」可以重新打开", gen)
                    return

                # 只取这个临时窗口的 Cookie，不读本机浏览器的登录数据
                cookies = ctx.cookies()
                values = {c.get("name"): c.get("value") or "" for c in cookies}
                manual = key in self._confirm

                # 有的平台扫码只拿到通行证票据，要在同一个窗口里再跳一次主站，
                # 才会换成网页版认的会话票据。换完了再存，否则存下来也是未登录。
                if meta.get("handoff_url") and not handed:
                    ready = any(values.get(n) for n in meta.get("handoff_cookies", []))
                    if ready or manual:
                        self._confirm.discard(key)
                        handed = True
                        self._set(key, "waiting", "扫码成功，正在换取网页版登录状态…", gen)
                        try:
                            page.goto(meta["handoff_url"], wait_until="domcontentloaded", timeout=60000)
                        except Exception:  # noqa: BLE001
                            pass
                        time.sleep(POLL_INTERVAL)
                        continue

                auto = any(values.get(name) for name in meta["login_cookies"])
                if auto or manual:
                    if manual and not auto:
                        # 没有自动识别出登录态，按用户确认的来
                        self._confirm.discard(key)
                    # 存成 Netscape 格式，解析库和主页解析都直接读这个文件
                    count = _write_cookies(cookie_file(key), cookies)
                    _meta_file(key).write_text(
                        json.dumps(
                            {"at": datetime.now().isoformat(timespec="seconds"),
                             "count": count},
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                    self._set(key, "success", "登录成功，凭证已保存到本机", gen)
                    # 刚扫码完，页面还要几秒才把登录状态写进本机，
                    # 立刻关窗口会丢掉这段状态，下次打开又变成"登录已过期"
                    time.sleep(8 if manual and not auto else 3)
                    return

                time.sleep(POLL_INTERVAL)

            self._set(key, "idle", "等待扫码超时，需要时可以重新开始", gen)

        except Exception as exc:  # 浏览器被关掉、网络异常等
            self._set(key, "failed", _translate(str(exc)), gen)
        finally:
            if ctx is not None:
                try:
                    ctx.close()
                except Exception:
                    pass
            if browser is not None:
                try:
                    browser.close()
                except Exception:
                    pass
            if pw is not None:
                try:
                    pw.stop()
                except Exception:
                    pass


# 全局单例：状态在进程内共享，重启工具后都回到 idle
manager = AccountManager()

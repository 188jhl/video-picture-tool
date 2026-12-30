"""主页解析：列出某个账号发过的作品，勾选后批量下载。

各平台主页的作品列表都要靠页面脚本现算签名才拿得到，直接请求接口会被挡。
这里的做法是开一个由工具控制的浏览器去访问公开主页，让页面自己把列表加载出来，
再从页面里读作品编号、标题和封面。拿到编号之后，取地址和下载仍然走各平台
已经跑通的通道，所以这条链路不需要碰任何签名算法。

翻页有两种形态，按平台配置：
- scroll：抖音是无限加载，要滚页面内层的作品容器，滚外层窗口不会触发加载。
  小红书也是无限加载，但它是虚拟列表，滚过去的卡片会从页面里撤掉，
  所以要用真实滚轮事件、并按作品编号累积。快手同样滚内层容器。
- pager：哔哩哔哩是分页，要点「下一页」，且每页内容会替换掉上一页，得自己累积。

取列表也有两种来源：默认读页面卡片；快手的卡片是纯 div、页面里没有作品编号，
改为监听它自己请求的列表接口（配置 feed_api），从返回里取编号和元信息。

新增一个平台只要往 SITES 里加一条：地址规则、取列表和取账号信息的页面脚本、
翻页方式。取数之外的流程都是公用的。
"""
from __future__ import annotations

import logging
import re
import time
from typing import Any

from . import accounts, env
from .errors import ParseError
from .textsafe import safe_obj

log = logging.getLogger("video_tool.profile")

# 主页统一用桌面 UA，下面的卡片选择器都是按桌面版页面写的
UA_DESKTOP = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

# ---------- 抖音 ----------

# 抖音列表脚本：从 /video/ 链接取编号，标题优先用无障碍标签，
# 卡片文字只用来读播放量和置顶；标题按码点截断，避免留下半个表情
_DY_LIST = """
() => {
  const out = []; const seen = new Set();
  document.querySelectorAll('a[href*="/video/"]').forEach(a => {
    const m = (a.getAttribute('href') || '').match(/\\/video\\/(\\d+)/);
    if (!m || seen.has(m[1])) return;
    seen.add(m[1]);
    const img = a.querySelector('img');
    const card = a.closest('li') || a.parentElement;
    const note = card ? card.innerText.replace(/\\s+/g, ' ').trim() : '';
    const plays = note.match(/^(?:置顶\\s*)?([\\d.]+\\s*[万亿]?)\\s/);
    out.push({
      id: m[1],
      title: Array.from((a.getAttribute('aria-label') || a.getAttribute('title')
              || (img && img.alt) || a.innerText || '').trim()).slice(0, 160).join(''),
      cover: img ? (img.src || img.getAttribute('data-src') || '') : '',
      plays: plays ? plays[1] : '',
      pinned: note.startsWith('置顶'),
      note: Array.from(note).slice(0, 60).join('')
    });
  });
  return out;
}
"""

_DY_AUTHOR = """
() => {
  const box = document.querySelector('[data-e2e="user-info"]')
           || document.querySelector('[data-e2e="user-detail"]');
  let name = '';
  if (box) { const h = box.querySelector('h1'); if (h) name = h.innerText.trim(); }
  if (!name) { const h = document.querySelector('h1'); if (h) name = h.innerText.trim(); }
  const cand = document.querySelector('img[src*="avatar"]')
            || (box ? box.querySelector('img') : null);
  const tab = document.querySelector('[data-e2e="user-work-tab"]');
  const total = tab ? (tab.innerText.match(/\\d+/) || [''])[0] : '';
  return {
    name,
    avatar: cand ? (cand.src || '') : '',
    text: box ? Array.from(box.innerText.replace(/\\s+/g, ' ').trim()).slice(0, 300).join('') : '',
    total: total
  };
}
"""

# 抖音的作品列表在内层容器里，这里同时滚指定容器、窗口和其它可滚元素
_SCROLL_JS = """
(sel) => {
  const c = document.querySelector(sel);
  if (c) { c.scrollTop = c.scrollHeight; }
  window.scrollTo(0, document.body.scrollHeight);
  document.querySelectorAll('div, ul').forEach(e => {
    if (e.scrollHeight > e.clientHeight + 120) e.scrollTop = e.scrollHeight;
  });
}
"""

# ---------- 哔哩哔哩 ----------

# B站列表脚本：编号取 BV 号，播放量和时长来自封面右下角的统计文字
_BILI_LIST = """
() => {
  const out = []; const seen = new Set();
  document.querySelectorAll('.bili-video-card').forEach(card => {
    const a = card.querySelector('a[href*="/video/BV"]');
    if (!a) return;
    const m = (a.getAttribute('href') || '').match(/BV[0-9A-Za-z]+/);
    if (!m || seen.has(m[0])) return;
    seen.add(m[0]);
    const tit = card.querySelector('.bili-video-card__title');
    const img = card.querySelector('.bili-cover-card__thumbnail img') || card.querySelector('img');
    const stats = Array.from(card.querySelectorAll('.bili-cover-card__stat span')).map(e => e.innerText.trim());
    const sub = card.querySelector('.bili-video-card__subtitle');
    out.push({
      id: m[0],
      title: Array.from(((tit && (tit.getAttribute('title') || tit.innerText)) || (img && img.alt) || '').trim()).slice(0, 160).join(''),
      cover: img ? (img.getAttribute('src') || '') : '',
      plays: stats[0] || '',
      duration_text: stats[2] || '',
      date: sub ? sub.innerText.trim() : '',
      pinned: false,
      note: ''
    });
  });
  return out;
}
"""

_BILI_AUTHOR = """
() => {
  const nm = document.querySelector('.nickname') || document.querySelector('#h-name');
  // 头像和昵称在同一个头部卡片里，从昵称往上找容器再取头像，
  // 免得抓到导航栏里自己的头像
  let avatar = '';
  let box = nm;
  for (let i = 0; i < 6 && box; i++) {
    box = box.parentElement;
    if (!box) break;
    const im = box.querySelector('img[src*="/bfs/face/"]');
    if (im && im.getAttribute('src')) { avatar = im.getAttribute('src'); break; }
  }
  if (!avatar) {
    const im = document.querySelector('.v-img img[src*="/bfs/face/"]');
    if (im) avatar = im.getAttribute('src') || '';
  }
  const stat = document.querySelector('.nav-statistics') || document.querySelector('.n-statistics');
  const pager = document.querySelector('.vui_pagenation');
  const total = pager ? (pager.innerText.match(/\\/\\s*(\\d+)\\s*个/) || ['', ''])[1] : '';
  return {
    name: nm ? nm.innerText.trim() : '',
    avatar: avatar,
    text: stat ? Array.from(stat.innerText.replace(/\\s+/g, ' ').trim()).slice(0, 300).join('') : '',
    total: total
  };
}
"""

# 分页里「上一页」「下一页」用的是同一个类名，只能按文字挑
_BILI_NEXT = """
() => {
  const btns = Array.from(document.querySelectorAll('button.vui_pagenation--btn-side'));
  const b = btns.find(e => e.innerText.trim() === '下一页');
  if (!b) return 'missing';
  if (b.disabled || /disabled/.test(b.className)) return 'end';
  b.click();
  return 'clicked';
}
"""

# ---------- 小红书 ----------

# 小红书的笔记列表是虚拟列表：滚过去的卡片会从页面里撤掉，
# 所以只能按笔记编号累积，不能每轮拿当前页面上的卡片当全量。
# 卡片上有播放角标的是视频笔记，没有的是图文，取地址时要分开。
_XHS_LIST = """
() => {
  const out = [];
  document.querySelectorAll('section.note-item').forEach(c => {
    const id = c.getAttribute('data-note-id');
    if (!id) return;
    const a = c.querySelector('a.cover') || c.querySelector('a.title');
    const href = a ? (a.getAttribute('href') || '') : '';
    const tok = (href.match(/xsec_token=([^&]+)/) || ['', ''])[1];
    const img = c.querySelector('img');
    const tit = c.querySelector('a.title');
    const like = c.querySelector('.like-wrapper .count');
    out.push({
      id: id,
      title: tit ? Array.from(tit.innerText.replace(/\\s+/g, ' ').trim()).slice(0, 160).join('') : '',
      cover: img ? (img.getAttribute('src') || '') : '',
      likes: like ? like.innerText.trim() : '',
      is_video: !!c.querySelector('.play-icon'),
      url: tok ? ('https://www.xiaohongshu.com/explore/' + id
                  + '?xsec_token=' + tok + '&xsec_source=pc_user') : '',
      note: ''
    });
  });
  return out;
}
"""

_XHS_AUTHOR = """
() => {
  const nm = document.querySelector('.user-name');
  const box = document.querySelector('.user-info');
  const im = (box ? box.querySelector('.user-image') : null)
          || document.querySelector('.user-image');
  const inter = document.querySelector('.user-interactions');
  return {
    name: nm ? nm.innerText.trim() : '',
    avatar: im ? (im.getAttribute('src') || '') : '',
    text: inter ? Array.from(inter.innerText.replace(/\\s+/g, ' ').trim()).slice(0, 300).join('') : '',
    total: ''
  };
}
"""

# ---------- 快手 ----------

# 快手的作品卡片是纯 div，点击靠脚本跳转，页面里根本没有作品编号，
# 所以不读卡片，改读页面自己请求的作品列表接口，编号、封面、时长、播放量都在里面。
_KS_AUTHOR = """
() => {
  const nm = document.querySelector('.user-info h1 .name')
          || document.querySelector('.user-info .name');
  const stat = document.querySelector('.user-info .count')
            || document.querySelector('.text-count');
  return {
    name: nm ? nm.innerText.trim() : '',
    avatar: '',
    text: stat ? Array.from(stat.innerText.replace(/\\s+/g, ' ').trim()).slice(0, 300).join('') : '',
    total: ''
  };
}
"""


def _ks_feed_item(feed: dict[str, Any]) -> dict[str, Any] | None:
    """把快手列表接口里的一条作品转成通用条目。"""
    photo = feed.get("photo") or {}
    pid = photo.get("id")
    if not pid:
        return None
    caption = (photo.get("caption") or "").strip()
    title = caption.splitlines()[0].strip() if caption else ""
    title = re.sub(r"(?:\s*#[^\s#]{1,30})+\s*$", "", title).strip() or caption

    views = int(photo.get("viewCount") or 0)
    plays = f"{views / 10000:.1f}万" if views >= 10000 else (str(views) if views else "")

    ms = int(photo.get("duration") or 0)
    secs = ms // 1000
    duration_text = f"{secs // 60}:{secs % 60:02d}" if secs else ""

    ts = int(photo.get("timestamp") or 0)
    date = time.strftime("%Y-%m-%d", time.localtime(ts / 1000)) if ts else ""

    return {
        "id": pid,
        "title": title,
        "cover": photo.get("coverUrl") or "",
        "plays": plays,
        "likes": str(photo.get("likeCount") or "") if photo.get("likeCount") else "",
        "duration_text": duration_text,
        "date": date,
        "pinned": False,
        "note": "",
    }

# 每个平台一条配置：地址规则、翻页方式、页面脚本和等待时长
# 新增平台只要在这里加一条，取数之外的流程都是公用的
SITES: dict[str, dict[str, Any]] = {
    "douyin": {
        "label": "抖音",
        "url_re": re.compile(r"douyin\.com/user/([A-Za-z0-9_\-]+)"),
        "canonical": "https://www.douyin.com/user/{uid}",
        "video_url": "https://www.douyin.com/video/{id}",
        # 实测未登录也能读到作品列表，登录只是更稳，不做硬门槛
        "needs_login": False,
        "mode": "scroll",
        "scroll_selector": '[data-e2e="scroll-list"]',
        "list_js": _DY_LIST,
        "author_js": _DY_AUTHOR,
        "strip_author_prefix": True,
        "wait_for": 'a[href*="/video/"]',
        # settle 是首屏等待毫秒数，step_wait 是每次翻页后的等待，max_steps 是翻页上限
        "settle": 6500,
        "step_wait": 2000,
        "max_steps": 40,
    },
    "bilibili": {
        "label": "哔哩哔哩",
        "url_re": re.compile(r"space\.bilibili\.com/(\d+)"),
        "canonical": "https://space.bilibili.com/{uid}/upload/video",
        "video_url": "https://www.bilibili.com/video/{id}",
        # 投稿列表未登录也显示，之前一律要求扫码是多余的门槛
        "needs_login": False,
        "mode": "pager",
        "next_js": _BILI_NEXT,
        "list_js": _BILI_LIST,
        "author_js": _BILI_AUTHOR,
        "strip_author_prefix": False,
        "wait_for": ".bili-video-card",
        "settle": 7000,
        "step_wait": 2600,
        "max_steps": 15,
    },
    "xiaohongshu": {
        "label": "小红书",
        "url_re": re.compile(r"xiaohongshu\.com/user/profile/([0-9a-f]{16,32})"),
        "canonical": "https://www.xiaohongshu.com/user/profile/{uid}",
        # 笔记地址带 xsec_token 才打得开，由页面脚本直接给出，不用模板拼
        "video_url": "https://www.xiaohongshu.com/explore/{id}",
        "needs_login": True,
        "mode": "scroll",
        "wheel": True,
        "wheel_step": 1600,
        "list_js": _XHS_LIST,
        "author_js": _XHS_AUTHOR,
        "strip_author_prefix": False,
        "keep_item_url": True,
        "only_field": "is_video",
        "only_label": "图文笔记",
        "settle": 6500,
        "step_wait": 1400,
        "max_steps": 40,
    },
    "kuaishou": {
        "label": "快手",
        "url_re": re.compile(r"kuaishou\.com/profile/([A-Za-z0-9_\-]+)"),
        "canonical": "https://www.kuaishou.com/profile/{uid}",
        "video_url": "https://www.kuaishou.com/short-video/{id}",
        "needs_login": True,
        "mode": "scroll",
        # 和抖音一样是内层容器在滚，滚外层窗口不会加载下一页
        "scroll_selector": ".wb-content",
        "feed_api": "/rest/v/profile/feed",
        "author_js": _KS_AUTHOR,
        "strip_author_prefix": False,
        "settle": 8000,
        "step_wait": 2500,
        "max_steps": 30,
    },
}


def detect(url: str) -> tuple[str, str] | None:
    """认出这是哪个平台的主页链接，返回平台键和账号编号。"""
    for key, site in SITES.items():
        found = site["url_re"].search(url or "")
        if found:
            return key, found.group(1)
    return None


def supported_labels() -> str:
    return "、".join(s["label"] for s in SITES.values())


def _load_cookies(key: str) -> list[dict[str, Any]]:
    """把扫码存下来的凭证读成浏览器能用的格式。"""
    path = accounts.cookie_file(key)
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        domain, _flag, cpath, secure, expires, name, value = parts[:7]
        # 形如 .www.kuaishou.com 的三级域名带前导点时，浏览器会整条丢掉，
        # 去掉点按主机存，产品标识这类 cookie 才送得出去
        if domain.startswith(".") and domain.count(".") >= 3:
            domain = domain[1:]
        try:
            exp = int(expires)
        except ValueError:
            exp = 0
        out.append({
            "name": name, "value": value, "domain": domain, "path": cpath or "/",
            "secure": secure.upper() == "TRUE",
            # 过期时间小于等于 0 的统一写 -1，浏览器按会话 Cookie 处理
            "expires": exp if exp > 0 else -1,
            "httpOnly": False,
        })
    return out


def _abs(url: str) -> str:
    """B站图片地址是 //i0.hdslb.com/... 这种省略协议的写法，补全后才能代取。"""
    if url.startswith("//"):
        return "https:" + url
    return url


def _collect(page, site: dict[str, Any], want: int, api: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """按平台形态翻页，直到够 want 条或者翻不动了。

    两种形态都按编号累积：小红书是虚拟列表，滚过去的卡片会从页面里撤掉，
    只拿当前页面上的卡片会越滚越少。
    快手不读页面卡片，读它自己请求的列表接口，结果放在 api 缓冲里。
    """
    def read() -> list[dict[str, Any]]:
        return list(api["items"]) if api is not None else page.evaluate(site["list_js"])

    items: list[dict[str, Any]] = read()
    seen = {it["id"] for it in items}
    only = site.get("only_field")
    stalled = 0

    # 配了 only_field 的平台按「视频条数」判够不够，图文不计数
    def enough() -> bool:
        if api is not None and (api["done"] or api["error"]):
            return True
        if not only:
            return len(items) >= want
        return sum(1 for it in items if it.get(only)) >= want

    # 最多翻 max_steps 轮；连续 3 轮没有新编号就认为已经到底
    for _ in range(site["max_steps"]):
        if enough():
            break

        if site["mode"] == "pager":
            state = page.evaluate(site["next_js"])
            if state != "clicked":
                break
            page.wait_for_timeout(site["step_wait"])
        elif site.get("wheel"):
            # 虚拟列表要真的滚动事件才会补下一批，直接改 scrollTop 有时不触发
            page.mouse.wheel(0, site.get("wheel_step", 1600))
            page.wait_for_timeout(site["step_wait"])
        else:
            page.evaluate(_SCROLL_JS, site["scroll_selector"])
            page.wait_for_timeout(site["step_wait"])

        grown = read()
        fresh = [it for it in grown if it["id"] not in seen]
        if fresh:
            seen.update(it["id"] for it in fresh)
            items.extend(fresh)
            stalled = 0
        else:
            stalled += 1
            if stalled >= 3:
                break

    return items


def _wait_list(page, site: dict[str, Any]) -> None:
    """等列表真的出现再读。

    固定等几秒有时不够：卡片在首屏以下，要滚一下才挂载，
    未登录访问时渲染更慢。读早了就会得到 0 条，看起来像「这个账号没有作品」。
    """
    selector = site.get("wait_for")
    if not selector:
        return
    for attempt in range(2):
        try:
            page.wait_for_selector(selector, timeout=20000 if attempt == 0 else 12000)
            return
        except Exception:  # noqa: BLE001  没出现就滚一下再等一轮
            try:
                page.mouse.wheel(0, 900)
                page.evaluate("() => window.scrollTo(0, 400)")
            except Exception:  # noqa: BLE001
                pass


def fetch(url: str, want: int = 24) -> dict[str, Any]:
    """打开主页并翻页到至少 want 条作品，返回账号信息和作品列表。"""
    hit = detect(url)
    if not hit:
        raise ParseError(f"主页解析目前支持{supported_labels()}，请粘贴这些平台的账号主页链接。")
    key, uid = hit
    site = SITES[key]

    if site["needs_login"] and not accounts.is_logged_in(key):
        raise ParseError(f"{site['label']}主页要先在「账号登录」里扫码，列表才对登录用户显示。")

    cookies = _load_cookies(key)
    # 目标条数夹在 6–300：太少翻页没意义，太多会让浏览器滚很久
    want = max(6, min(int(want or 24), 300))
    target = site["canonical"].format(uid=uid)

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ParseError("缺少浏览器组件，请重新运行一次启动脚本。") from exc

    started = time.time()
    with sync_playwright() as pw:
        # 主页解析用无头浏览器，用户不需要看到窗口
        browser = env.launch_browser(pw, headless=True)
        try:
            ctx = browser.new_context(
                viewport={"width": 1400, "height": 950},
                locale="zh-CN",
                user_agent=UA_DESKTOP,
            )
            # 把扫码存下的凭证注入这个临时窗口，页面才会按登录用户渲染
            if cookies:
                ctx.add_cookies(cookies)
            page = ctx.new_page()

            # 有的平台页面上没有作品编号，只能听它自己请求的列表接口
            api: dict[str, Any] | None = None
            if site.get("feed_api"):
                api = {"items": [], "ids": set(), "done": False, "author": {}, "error": ""}

                # 用默认参数绑定当前 api/site：回调在翻页过程中异步触发
                def on_response(resp, _api=api, _site=site):
                    if _site["feed_api"] not in resp.url:
                        return
                    try:
                        data = resp.json()
                    except Exception:  # noqa: BLE001
                        return
                    if not isinstance(data, dict):
                        return
                    # 只认成功的列表返回。失败的返回没有 pcursor，
                    # 当成「到底了」会让翻页在第一屏就停下。
                    if data.get("result") != 1:
                        _api["error"] = str(data.get("error_msg") or "").strip()
                        return
                    if data.get("pcursor") == "no_more":
                        _api["done"] = True
                    for feed in data.get("feeds") or []:
                        item = _ks_feed_item(feed)
                        if item and item["id"] not in _api["ids"]:
                            _api["ids"].add(item["id"])
                            _api["items"].append(item)
                        au = feed.get("author") or {}
                        if au.get("name") and not _api["author"]:
                            _api["author"] = {
                                "name": au.get("name") or "",
                                "avatar": au.get("headerUrl") or "",
                            }

                page.on("response", on_response)

            page.goto(target, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(site["settle"])
            _wait_list(page, site)
            items = _collect(page, site, want, api)
            # 页面偶尔渲染慢或被风控挡一下，空手而归时重载一次再读
            if not items and api is None:
                log.info("主页解析｜%s第一次没读到列表，重载一次再试", site["label"])
                page.reload(wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(site["settle"])
                _wait_list(page, site)
                items = _collect(page, site, want, api)
            # 免登录的站点（抖音、B站）匿名访问时渲染更慢，再多给一轮机会，
            # 免得用户看到「没有作品」以为账号是空的
            if not items and api is None and not site["needs_login"]:
                log.info("主页解析｜%s还是空的，再重载一次并多等一会儿", site["label"])
                page.reload(wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(site["settle"] + 5000)
                _wait_list(page, site)
                items = _collect(page, site, want, api)
            # 短时间连着解析同一个平台会被限流，歇一会儿重来一次通常就好
            if api is not None and not items and api["error"]:
                log.info("主页解析｜%s接口暂时不给数据：%s，等 25 秒重试一次", site["label"], api["error"])
                page.wait_for_timeout(25000)
                api["error"] = ""
                page.reload(wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(site["settle"])
                items = _collect(page, site, want, api)
            # 账号信息放到翻页之后再读，避免首屏还没渲染出昵称
            author = page.evaluate(site["author_js"])
        finally:
            browser.close()

    if api:
        # 头像在页面上是懒加载的图标堆里，接口给的更准
        if not author.get("avatar"):
            author["avatar"] = api["author"].get("avatar", "")
        if not author.get("name"):
            author["name"] = api["author"].get("name", "")

    if not items:
        if api is not None and api["error"]:
            raise ParseError(
                f"{site['label']}那边回了「{api['error']}」，是访问太频繁被临时挡了一下。"
                "等一两分钟再点一次「解析主页」就行，不用重新扫码。"
            )
        if not site["needs_login"]:
            tip = (
                "这个平台不用登录也能读，多半是页面这次加载太慢或被临时挡了一下。"
                "等十几秒再点一次「解析主页」通常就有了。"
            )
        elif accounts.is_logged_in(key):
            tip = "登录可能过期了，在「账号登录」里重新扫一次码再试。"
        else:
            tip = "先在「账号登录」里扫码，再点一次通常就好。"
        raise ParseError(f"没有读到{site['label']}主页的作品。" + tip)

    # 简介常以昵称开头，去掉重复的那段只留后面的说明
    name = (author.get("name") or "").strip()
    brief = author.get("text") or ""
    if name and brief.startswith(name):
        brief = brief[len(name):].strip()

    # 图文笔记没有视频可下，单独计数后从列表里去掉，免得下载时才报错
    only = site.get("only_field")
    skipped = 0
    if only:
        kept = [it for it in items if it.get(only)]
        skipped = len(items) - len(kept)
        items = kept
        if not items:
            raise ParseError(
                f"这个{site['label']}账号读到的都是{site.get('only_label', '图文')}，没有视频作品。"
            )

    for it in items:
        title = it.get("title") or ""
        # 抖音卡片的无障碍标签会带上作者名，去掉后才是干净标题
        if site["strip_author_prefix"] and name and title.startswith(name):
            title = title[len(name):].lstrip("：: ").strip()
        it["title"] = re.sub(r"\s+", " ", title).strip() or it.get("note") or "未命名"
        it["cover"] = _abs(it.get("cover") or "")
        # 小红书要用页面给出的带 token 地址，其余平台按模板拼编号
        if not (site.get("keep_item_url") and it.get("url")):
            it["url"] = site["video_url"].format(id=it["id"])
        it["platform"] = key
        it["platform_label"] = site["label"]

    try:
        total_hint = int(author.get("total") or 0)
    except (TypeError, ValueError):
        total_hint = 0

    log.info(
        "主页解析｜平台=%s｜账号=%s｜作品=%d｜跳过=%d｜总数=%s｜耗时=%.1fs",
        site["label"], name or uid, len(items), skipped, total_hint or "未知", time.time() - started,
    )
    # 是否还有更多：走接口的看 pcursor，读页面的比已取条数和主页显示的总数
    if api is not None:
        maybe_more = not api["done"] and (len(items) >= want or bool(api["error"]))
    else:
        maybe_more = len(items) >= want and (not total_hint or len(items) < total_hint)
    return safe_obj({
        "platform": key,
        "platform_label": site["label"],
        "uid": uid,
        "url": target,
        "author": {
            "name": name,
            "avatar": _abs(author.get("avatar") or ""),
            "brief": brief,
        },
        "items": items,
        "total": len(items),
        "total_hint": total_hint,
        "skipped": skipped,
        "skipped_label": site.get("only_label", ""),
        "maybe_more": maybe_more,
    })

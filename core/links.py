"""从整段分享文字里挑出全部链接，并判断每条属于哪个平台。

批量粘贴时，一段文字里往往混着好几种平台的分享内容，还夹着口令、
话题标签和说明文字。这里只做两件事：把链接一条不落地挑出来，
再按域名和各平台自己的编号规则判断归属，不猜、不模糊匹配。
"""
from __future__ import annotations

import re

# 域名归属表：短链域名和正式域名都列进来，短链本身就足以判断平台
PLATFORMS: list[tuple[str, str, list[str]]] = [
    ("douyin", "抖音", ["douyin.com", "iesdouyin.com"]),
    ("bilibili", "哔哩哔哩", ["bilibili.com", "b23.tv"]),
    ("xiaohongshu", "小红书", ["xiaohongshu.com", "xhslink.com"]),
    ("kuaishou", "快手", ["kuaishou.com", "gifshow.com", "chenzhongtech.com"]),
    ("weibo", "微博", ["weibo.com", "weibo.cn", "//t.cn/"]),
    ("wechat", "微信视频号", ["channels.weixin.qq.com", "weixin.qq.com/sph", "wxlocal://"]),
]

# 链接里允许出现的字符。遇到中文、空格就自然断开，
# 所以「https://v.douyin.com/xxx/ 复制此链接」能干净地切出来
_URL_CHARS = r"[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+"
_SCHEME_RE = re.compile(r"https?://" + _URL_CHARS)

# 有些分享文字不带 http 前缀，按已知域名再补捞一遍
# 开头的 (?<![\w.@/-]) 防止从邮箱或更长路径中间截出半截域名
_BARE_RE = re.compile(
    r"(?<![\w.@/-])(?:[a-z0-9-]+\.)*"
    r"(?:douyin\.com|iesdouyin\.com|bilibili\.com|b23\.tv|xiaohongshu\.com|xhslink\.com"
    r"|kuaishou\.com|gifshow\.com|chenzhongtech\.com|weibo\.com|weibo\.cn|t\.cn"
    r"|weixin\.qq\.com|channels\.weixin\.qq\.com)"
    r"/" + _URL_CHARS,
    re.IGNORECASE,
)

# 复制链接时常把句号、引号、括号一起带上
_TRAILING = ".,;:!?'\"()[]{}<>、。，；：！？“”‘’（）【】《》"

# 各平台的作品编号规则，用来判断两条链接是不是同一条内容
_ID_PATTERNS: dict[str, list[re.Pattern[str]]] = {
    "douyin": [
        re.compile(r"/(?:video|note|share/video)/(\d{6,})"),
        re.compile(r"modal_id=(\d{6,})"),
        re.compile(r"v\.douyin\.com/([A-Za-z0-9_-]+)"),
        re.compile(r"iesdouyin\.com/share/video/(\d{6,})"),
    ],
    "bilibili": [
        re.compile(r"(BV[0-9A-Za-z]{10})"),
        re.compile(r"av(\d{4,})", re.IGNORECASE),
        re.compile(r"b23\.tv/([A-Za-z0-9]+)"),
    ],
    "xiaohongshu": [
        re.compile(r"/(?:explore|discovery/item|item)/([0-9a-f]{16,32})"),
        re.compile(r"xhslink\.com/(?:[a-z]/)?([A-Za-z0-9]+)", re.IGNORECASE),
    ],
    "kuaishou": [
        re.compile(r"(?:short-video|fw/photo|photo)/([A-Za-z0-9_-]{6,})"),
        re.compile(r"kuaishou\.com/f/([A-Za-z0-9_-]+)"),
        re.compile(r"v\.kuaishou\.com/([A-Za-z0-9]+)"),
    ],
    "weibo": [
        re.compile(r"(?:fid=|tv/show/)(?:1034:)?(\d{8,})"),
        re.compile(r"m\.weibo\.cn/(?:detail|status)/([A-Za-z0-9]+)"),
        re.compile(r"weibo\.c(?:om|n)/\d+/([A-Za-z0-9]+)"),
        re.compile(r"t\.cn/([A-Za-z0-9]+)"),
    ],
    "wechat": [
        re.compile(r"/sph/([A-Za-z0-9]+)"),
        re.compile(r"wxlocal://(.+)$"),
    ],
}


def _clean(raw: str) -> str:
    return raw.rstrip(_TRAILING)


# 按域名子串匹配，命中顺序就是 PLATFORMS 的排列顺序；都不中返回 None
def detect_platform(url: str) -> tuple[str, str] | None:
    low = (url or "").lower()
    for key, label, hosts in PLATFORMS:
        if any(h in low for h in hosts):
            return key, label
    return None


def extract_all(text: str) -> list[str]:
    """按出现顺序取出全部链接，重复的只留第一条。"""
    if not text:
        return []
    found: list[tuple[int, str]] = []
    for match in _SCHEME_RE.finditer(text):
        cleaned = _clean(match.group(0))
        if cleaned:
            found.append((match.start(), cleaned))

    # 补捞不带前缀的链接，跳过已被带前缀结果覆盖的位置
    taken = [(start, start + len(url)) for start, url in found]
    for match in _BARE_RE.finditer(text):
        start = match.start()
        if any(a <= start < b for a, b in taken):
            continue
        cleaned = _clean(match.group(0))
        if cleaned:
            found.append((start, "https://" + cleaned))

    # 两轮扫描的结果按原文出现位置排序，列表顺序与用户粘贴的顺序一致
    found.sort(key=lambda item: item[0])
    seen: set[str] = set()
    ordered: list[str] = []
    for _, url in found:
        # 去重只忽略末尾斜杠；query 不同算两条，小红书笔记的 xsec_token 就在 query 里
        key = url.rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        ordered.append(url)
    return ordered


def extract_url(text: str) -> str:
    """单条场景：取第一条链接。"""
    urls = extract_all(text)
    if urls:
        return urls[0]
    return (text or "").strip()


def identity(url: str) -> tuple[str, str]:
    """给出「平台 + 作品编号」，用来识别同一条内容的不同链接形式。

    取不到编号时退回链接本身，宁可不去重，也不误合并两条不同的内容。
    """
    platform = detect_platform(url)
    key = platform[0] if platform else "other"
    for pattern in _ID_PATTERNS.get(key, []):
        found = pattern.search(url)
        if found:
            return key, found.group(1)
    return key, url.rstrip("/")

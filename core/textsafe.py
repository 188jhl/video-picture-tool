"""文本兜底：把浏览器里带出来的半个表情符号丢掉。

页面上的标题、昵称经常带表情。表情在 JavaScript 里是两个字符（一对代理项），
按长度截断时可能正好从中间切开，只剩前半截。这种"半个字符"传到 Python 后
不能编码成 UTF-8，接口在返回 JSON 的那一步会直接 500，
界面看到的就是「Unexpected token 'I', "Internal S"... is not valid JSON」。

所以凡是从浏览器或平台接口拿到的文字，进业务前都过一遍这里。
"""
from __future__ import annotations


def safe_text(value):
    """丢掉不成对的代理项，其余内容原样保留。非字符串原样返回。"""
    if not isinstance(value, str):
        return value
    # UTF-8 编码器遇到不成对的代理项会报错，ignore 表示直接跳过这些字符
    return value.encode("utf-8", "ignore").decode("utf-8")


def safe_obj(value):
    """递归清理字典和列表里的所有字符串。"""
    if isinstance(value, str):
        return safe_text(value)
    if isinstance(value, dict):
        return {k: safe_obj(v) for k, v in value.items()}
    if isinstance(value, list):
        return [safe_obj(v) for v in value]
    return value
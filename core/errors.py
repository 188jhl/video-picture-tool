"""通用异常，避免解析模块之间互相引用出错。"""
from __future__ import annotations


class ParseError(Exception):
    """解析失败，message 是给用户看的中文说明。"""

    def __init__(self, message: str, kind: str = "parse") -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind

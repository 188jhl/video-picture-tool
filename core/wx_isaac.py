"""视频号解密用的伪随机数发生器（ISAAC-64）。

视频号不是用常见的摘要算法生成密钥流，而是用一个以解密密钥为种子的
伪随机数发生器，每 8 个字节取一个随机数，按大端序逐字节异或。
这里按同样的步骤实现，保证和播放器算出来的结果一致。
"""
from __future__ import annotations

# 64 位掩码：Python 整数不会自动溢出，每步运算后都要按位与截回 64 位
MASK = (1 << 64) - 1
# ISAAC 规定的初始常量，8 个状态字都从它起步
GOLDEN = 0x9E3779B97F4A7C13
ENCRYPTED_SIZE = 131072  # 视频号只处理文件开头这么多字节


def _mix(a: int, b: int, c: int, d: int, e: int, f: int, g: int, h: int):
    a = (a - e) & MASK
    f ^= h >> 9
    h = (h + a) & MASK
    b = (b - f) & MASK
    g ^= (a << 9) & MASK
    a = (a + b) & MASK
    c = (c - g) & MASK
    h ^= b >> 23
    b = (b + c) & MASK
    d = (d - h) & MASK
    a ^= (c << 15) & MASK
    c = (c + d) & MASK
    e = (e - a) & MASK
    b ^= d >> 14
    d = (d + e) & MASK
    f = (f - b) & MASK
    c ^= (e << 20) & MASK
    e = (e + f) & MASK
    g = (g - c) & MASK
    d ^= f >> 17
    f = (f + g) & MASK
    h = (h - d) & MASK
    e ^= (g << 14) & MASK
    g = (g + h) & MASK
    return a, b, c, d, e, f, g, h


class Isaac64:
    """以解密密钥为种子的随机数发生器。"""

    def __init__(self, enc_key: int) -> None:
        self.rand_cnt = 255
        self.aa = 0
        self.bb = 0
        self.cc = 0
        self.seed = [0] * 256
        self.mm = [0] * 256
        self._init(enc_key)

    # 标准 ISAAC 初始化：先空转 4 轮混淆，再用种子做两遍填充，最后生成第一批随机数
    def _init(self, enc_key: int) -> None:
        a = b = c = d = e = f = g = h = GOLDEN
        self.seed[0] = enc_key & MASK

        for _ in range(4):
            a, b, c, d, e, f, g, h = _mix(a, b, c, d, e, f, g, h)

        for i in range(0, 256, 8):
            a = (a + self.seed[i]) & MASK
            b = (b + self.seed[i + 1]) & MASK
            c = (c + self.seed[i + 2]) & MASK
            d = (d + self.seed[i + 3]) & MASK
            e = (e + self.seed[i + 4]) & MASK
            f = (f + self.seed[i + 5]) & MASK
            g = (g + self.seed[i + 6]) & MASK
            h = (h + self.seed[i + 7]) & MASK
            a, b, c, d, e, f, g, h = _mix(a, b, c, d, e, f, g, h)
            self.mm[i:i + 8] = [a, b, c, d, e, f, g, h]

        for i in range(0, 256, 8):
            a = (a + self.mm[i]) & MASK
            b = (b + self.mm[i + 1]) & MASK
            c = (c + self.mm[i + 2]) & MASK
            d = (d + self.mm[i + 3]) & MASK
            e = (e + self.mm[i + 4]) & MASK
            f = (f + self.mm[i + 5]) & MASK
            g = (g + self.mm[i + 6]) & MASK
            h = (h + self.mm[i + 7]) & MASK
            a, b, c, d, e, f, g, h = _mix(a, b, c, d, e, f, g, h)
            self.mm[i:i + 8] = [a, b, c, d, e, f, g, h]

        self._shuffle()

    # 每消费完 256 个数重洗一次；i%4 决定这一轮对 aa 用哪种位移变换
    def _shuffle(self) -> None:
        self.cc = (self.cc + 1) & MASK
        self.bb = (self.bb + self.cc) & MASK
        for i in range(256):
            mode = i % 4
            if mode == 0:
                self.aa = (~(self.aa ^ ((self.aa << 21) & MASK))) & MASK
            elif mode == 1:
                self.aa ^= self.aa >> 5
            elif mode == 2:
                self.aa ^= (self.aa << 12) & MASK
            else:
                self.aa ^= self.aa >> 33
            self.aa = (self.aa + self.mm[(i + 128) % 256]) & MASK
            x = self.mm[i]
            y = (self.mm[(x >> 3) % 256] + self.aa + self.bb) & MASK
            self.mm[i] = y
            self.bb = (self.mm[(y >> 11) % 256] + x) & MASK
            self.seed[i] = self.bb

    # 从 seed[255] 倒着取到 seed[0]，取空再洗牌，消费顺序与播放器一致
    def next_u64(self) -> int:
        result = self.seed[self.rand_cnt]
        if self.rand_cnt == 0:
            self._shuffle()
            self.rand_cnt = 255
        else:
            self.rand_cnt -= 1
        return result


def decrypt_data(data: bytes, decode_key: str | int, enc_len: int = ENCRYPTED_SIZE) -> bytes:
    """把文件开头被加密的一段还原，其余原样保留。"""
    if not data:
        return data
    enc_len = min(enc_len, len(data))
    ctx = Isaac64(int(decode_key))
    # 密钥流按 8 字节一组生成后截到 enc_len，整段按大端整数异或还原
    blocks = (enc_len + 7) // 8
    stream = b"".join(ctx.next_u64().to_bytes(8, "big") for _ in range(blocks))[:enc_len]
    head = int.from_bytes(data[:enc_len], "big") ^ int.from_bytes(stream, "big")
    return head.to_bytes(enc_len, "big") + data[enc_len:]

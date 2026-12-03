"""输出比对（checker 第一版）：全等比较。

special judge（出题人自定义 checker 程序）后续再设计。
"""

import re

# 行尾空白 + 末尾多余换行
_TRAILING_WS = re.compile(rb"[ \t]+\r?(?=\n)")
_TRAILING_NEWLINES = re.compile(rb"\n+\Z")


def normalize(data: bytes) -> bytes:
    """去行尾空白与末尾换行，用于宽松全等比较。"""
    data = _TRAILING_WS.sub(b"", data)
    return _TRAILING_NEWLINES.sub(b"\n", data)


def compare(output: bytes, expected: bytes, *, strict: bool = False) -> bool:
    """全等比较。strict=True 时逐字节比较，否则先做行尾空白归一。"""
    if strict:
        return output == expected
    return normalize(output) == normalize(expected)

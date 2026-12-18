"""共用文字工具：正規化（norm-v1）。"""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")

NORMALIZATION_VERSION = "norm-v1"


def normalize(text: str | None) -> str:
    """NFKC → 小寫 → 標點與控制字元轉空白 → 收斂空白。

    只供索引與比對使用，不得覆蓋顯示原文。
    """
    if not text:
        return ""
    t = unicodedata.normalize("NFKC", text).lower()
    out = []
    for ch in t:
        category = unicodedata.category(ch)
        out.append(" " if category[0] in ("P", "C") else ch)
    return _WS.sub(" ", "".join(out)).strip()

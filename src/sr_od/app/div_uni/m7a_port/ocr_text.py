# -*- coding: utf-8 -*-
"""OCR 文本归一化（**唯一实现**）。

为什么有这个模块（2026-12-10）：
    一天里同一个 OCR 把「-」读成过 `-` / `-`(尾) / `|` / `=` / `＝`，
    把「（」读成全角或半角，于是同一行文字在**不同调用点**各有各的匹配规则 ⇒
    有的地方能认、有的地方认不出，事故一起接一起。

    所以：**所有拿 OCR 文本做匹配的地方，先过 `normalize()`**，再判断。

规则（只做"字形等价"，**不做语义修补**）：
    全角括号/逗号/冒号/分号/感叹/问号 → 半角
    分隔符家族（- － — – ― = ＝ ~ ～ 〜 ﹦）→ 统一成 "-"
    各种空白（含全角空格、\\u3000）→ 压成单个半角空格，首尾去空白

⚠ 不做的事：不去猜"战"是不是"战斗"（那是语义，交给各业务自己的 canon 逻辑），
   也不改数字（进度数字是判过区的唯一依据，绝不能被"修"）。
"""
from __future__ import annotations

import re

#: 全角标点 → 半角（只列我们真见过的）
_PUNCT = {
    "（": "(", "）": ")", "，": ",", "：": ":", "；": ";", "！": "!", "？": "?",
    "【": "[", "】": "]", "　": " ",
}

#: 分隔符家族 → "-"
_SEP = set("-－—–―=＝~～〜﹦")

#: 装饰前缀（列表/条目符号），只在**行首**出现时去掉
_DECOR = "·•●○◆◇■□▪▫▶►▸»※*#|.。、,  "

_WS = re.compile(r"\s+")


def normalize(text: str | None) -> str:
    """把 OCR 文本归一成"可匹配"的形态（见模块文档；幂等）。"""
    if not text:
        return ""
    out = []
    for ch in str(text):
        if ch in _PUNCT:
            out.append(_PUNCT[ch])
        elif ch in _SEP:
            out.append("-")
        else:
            out.append(ch)
    s = "".join(out)
    s = s.lstrip(_DECOR)          # 行首装饰（列表符号/点号）去掉
    s = _WS.sub(" ", s).strip()
    return s


def normalize_lines(texts) -> list[str]:
    """批量归一（给"整屏 OCR 结果列表"用），保留顺序。"""
    return [n for n in (normalize(t) for t in texts) if n]

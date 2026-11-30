"""事件名**词典吸附**：把 OCR 读出的乱码吸到真实事件名上，序号(其一/其二)不混。

为什么这么做（作者 2026-11-27 18:4x 建议）
----------------------------------------
OCR 一定会有微小错读（`门关月的焚烧` / `作弊代码`→`作代码` / `优奋八W告终师`…），
用"名字"当去重键就会把同一事件算成好几个。而事件名是**有限集合**（图鉴 94~128 项），
所以拿一份权威清单当**词典**，每个 OCR 结果都吸附到最近的真实名字上：

* 乱码吸不到任何名字（相似度 < 阈值）⇒ **直接丢弃**，不会污染表；
* 同一事件的不同错读 ⇒ 吸到同一个名字，自然去重；
* **序号必须一致才允许吸附**：`作弊代码（其一）` 不会吸到 `作弊代码（其二）`。

词表文件
--------
``assets/du/event_names.txt``（每行一个名字；``#`` 开头为注释）。
当前录自米游社 V3.1 全事件图鉴（94 项）的前 60 项，后续可继续补。

用法::

    python tools\\dbg\\du_dict.py --snap "优奋八W告终师"      # 看单个吸附结果
    python tools\\dbg\\du_dict.py --check assets\\du\\events\\clean\\index.json
    python tools\\dbg\\du_dict.py --list
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
DEFAULT_DICT = PROJECT / "assets" / "du" / "event_names.txt"

_PUNCT = re.compile(r"[\s·・\-—–_（）()\[\]【】「」《》<>:：;；,，.。!！?？'\"“”]+")
_ORD = re.compile(r"[（(]其([一二三四五六]?)[)）]|其([一二三四五六])$")


def norm(s: str) -> str:
    return _PUNCT.sub("", (s or "").strip())


def ordinal(s: str) -> str:
    """序号：'其' + 数字（空串表示无序号）。**参与匹配，不允许跨序号吸附**。"""
    m = _ORD.search(s or "")
    if not m:
        return ""
    return "其" + (m.group(1) or m.group(2) or "")


def strip_ordinal(s: str) -> str:
    s = _ORD.sub("", s or "")
    return s


#: 第二份词典：由 hsr-knowledge-base 事件索引自动提取（385 条，含全赛季）
WEB_DICT = PROJECT / "assets" / "du" / "event_names_web.txt"


def load_dicts(paths: list[Path]) -> list[str]:
    """按顺序合并多份词典（先出现的优先），去重。"""
    out, seen = [], set()
    for p in paths:
        for n in load_dict(p):
            k = norm(n)
            if k and k not in seen:
                seen.add(k)
                out.append(n)
    return out


def default_dicts() -> list[Path]:
    ps = [DEFAULT_DICT]
    if WEB_DICT.is_file():
        ps.append(WEB_DICT)
    return [p for p in ps if p.is_file()]


def load_dict(path: Path = DEFAULT_DICT) -> list[str]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


#: 采集产物文件名里的目录前缀（eventsc__/eventsv7__/eventsall__…），吸附前先剥掉
_PREFIX = re.compile(r"^events?(c|v\d+|all)*", re.I)


def snap(text: str, names: list[str], min_ratio: float = 0.55) -> tuple[str | None, float]:
    """把 OCR 文本吸到最近的真实事件名；吸不到返回 (None, 分数)。"""
    t = norm(_PREFIX.sub("", (text or "").strip()))
    if not t or not names:
        return None, 0.0
    to = ordinal(t)
    ts = strip_ordinal(t)
    best, best_r = None, 0.0
    for n in names:
        no = ordinal(n)
        if no != to:                      # 序号不同 ⇒ 不许互相吸附
            continue
        ns = strip_ordinal(norm(n))
        r = difflib.SequenceMatcher(None, ts, ns).ratio()
        # 前缀/后缀完全一致额外加分：OCR 常只错中间一两个字
        if ts and ns and (ts[:2] == ns[:2] or ts[-2:] == ns[-2:]):
            r = min(1.0, r + 0.08)
        if r > best_r:
            best, best_r = n, r
    if best_r < min_ratio:
        return None, best_r
    return best, best_r


def main() -> int:
    ap = argparse.ArgumentParser(description="事件名词典吸附")
    ap.add_argument("--dict", default="auto", help="auto=内置两份；也可给逗号分隔的路径")
    ap.add_argument("--snap", default="", help="吸附单个字符串")
    ap.add_argument("--check", default="", help="对 index.json 里的名字批量吸附并统计")
    ap.add_argument("--list", action="store_true", help="列出词典")
    ap.add_argument("--min-ratio", type=float, default=0.55)
    args = ap.parse_args()

    if args.dict == "auto":
        paths = default_dicts()
    else:
        paths = [Path(x) for x in args.dict.split(",") if x.strip()]
    names = load_dicts(paths)
    print(f"  词典：{len(names)} 个名字（{', '.join(p.name for p in paths)}）")

    if args.list:
        for i, n in enumerate(names, 1):
            print(f"    {i:3d}. {n}")
        return 0

    if args.snap:
        got, r = snap(args.snap, names, args.min_ratio)
        print(f"    {args.snap!r} → {got!r}  (相似度 {r:.2f})")
        return 0

    if args.check:
        p = Path(args.check)
        if not p.is_absolute():
            p = PROJECT / p
        doc = json.loads(p.read_text(encoding="utf-8"))
        texts: set[str] = set()
        for it in (doc.get("items") or []):
            if isinstance(it, dict):
                for k in ("title", "row", "name"):
                    v = it.get(k)
                    if isinstance(v, str) and v.strip():
                        texts.add(v.strip())
                for a in (it.get("aliases") or []):
                    if isinstance(a, str) and a.strip():
                        texts.add(a.strip())
        hit, miss, _amb = 0, [], 0
        snapped: dict[str, set[str]] = {}
        for t in sorted(texts):
            got, r = snap(t, names, args.min_ratio)
            if got:
                hit += 1
                snapped.setdefault(got, set()).add(t)
            else:
                miss.append((t, round(r, 2)))
        print(f"  记录到的名字 {len(texts)} 个 → 吸附成功 {hit}，失败 {len(miss)}")
        print(f"  吸附后覆盖到的真实事件 {len(snapped)} 个")
        if miss:
            print("  吸不上的（多半是 OCR 乱码，按设计应当丢弃）：")
            for t, r in miss[:12]:
                print(f"    {t!r}  (最高相似度 {r})")
        if snapped:
            print("  多个 OCR 写法吸到同一事件（= 去重生效）：")
            for k, v in sorted(snapped.items(), key=lambda kv: -len(kv[1]))[:8]:
                if len(v) > 1:
                    print(f"    {k}  ←  {sorted(v)[:4]}")
        return 0

    print("  需要 --snap / --check / --list 之一")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())

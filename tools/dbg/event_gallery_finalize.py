"""事件图鉴**定稿**：占位图识别 → 真实画面去重 → ASCII 重命名 + 索引。

为什么需要（2026-11-27 10:5x）
------------------------------
`gallery_harvest.py` 只负责"逐条抓图"，抓完会得到三类杂音：

1. **未解锁事件的占位图**（画框里是锁图标 + 「尚未遭遇该事件…」）—— 图鉴里 128 条中
   有 27 条是这种，`事件 [101/128]` 说的就是 101 已解锁 / 128 总数；
2. **同一画面被 OCR 名字变体存了多份**（`阮·梅` / `阮•梅` / `阮･梅`；`时间银行(其一)` / `时间银行_(其一)`）；
3. 少数**误读成乱码**的文件名（`一冲`、`W何（共一`）。

定稿产物
--------
```
assets/du/events/clean/
    ev_0001.png ...      # 只含**真实画面**，文件名纯 ASCII（cv2.imread 能直接读）
    index.json           # [{id, name, aliases, locked}] + 统计
```

用法::

    python tools\\dbg\\event_gallery_finalize.py            # 干跑，只报告
    python tools\\dbg\\event_gallery_finalize.py --apply    # 落盘 clean/
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]
EVENTS = PROJECT / "assets" / "du" / "events"
CLEAN = EVENTS / "clean"

#: 真实画面聚类阈值（内区直方图相关 / 结构相关）
HIST_MIN = 0.995
STRUCT_MIN = 0.995
#: 占位图判定：与占位参考图的结构相关
PLACEHOLDER_MIN = 0.995


def imread_any(p: Path):
    import cv2
    import numpy as np

    try:
        return cv2.imdecode(np.frombuffer(p.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    except Exception:                        # noqa: BLE001
        return None


def inner(img):
    """取画面中部（去画框）：返回 (HSV 直方图, 归一化灰度结构)。"""
    h, w = img.shape[:2]
    core = img[int(h * 0.20):int(h * 0.80), int(w * 0.22):int(w * 0.78)]
    return core


def feat(core):
    """**像素级对齐**特征：32x32 RGB，全通道去均值后归一化。

    ★ 2026-11-27 11:0x：原来用 HSV 直方图 + 灰度结构，结果把"作弊代码 / 天外大合唱 /
      异种收容"这些完全不同的画判成同一张（画框和底纹占比太大）。图鉴里每张画的
      **构图位置是固定的**，所以直接做像素级相关最可靠。
    """
    import cv2
    import numpy as np

    rgb = cv2.resize(core, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    v = rgb.reshape(-1)
    v -= v.mean()
    n = float(np.linalg.norm(v)) or 1.0
    return (v / n).flatten()


def corr(a, b) -> tuple[float, float]:
    """返回 (像素相关, 像素相关)——保留二元签名，兼容调用方。"""
    import numpy as np

    c = float(np.dot(a, b))
    return c, c


def clean_name(stem: str) -> str:
    """把 OCR 变体规整成一个"最好看"的名字（去首尾杂符、统一括注）。"""
    s = stem.strip(" _-—")
    s = re.sub(r"^[^\u4e00-\u9fffA-Za-z]+", "", s)
    s = s.replace("（", "(").replace("）", ")").replace("(", "(").replace(")", ")")
    s = s.replace("_", "").replace(" ", "")
    return s


def pick_best(names: list[str]) -> str:
    """一组别名里挑最可信的名字：优先"含中文且长度适中、不带奇怪符号"的。"""
    def score(n: str) -> tuple:
        zh = len(re.findall(r"[\u4e00-\u9fff]", n))
        weird = len(re.findall(r"[^\u4e00-\u9fffA-Za-z0-9()·•･!！?？\-]", n))
        return (weird, -zh, -len(n))

    return sorted(names, key=score)[0]


def main() -> int:
    ap = argparse.ArgumentParser(description="事件图鉴定稿（占位识别 + 去重 + 重命名）")
    ap.add_argument("--apply", action="store_true", help="落盘 clean/")
    ap.add_argument("--src", default=str(EVENTS), help="源目录")
    args = ap.parse_args()

    src = Path(args.src)
    files = sorted(p for p in src.glob("*.png"))
    if not files:
        print(f"  ✗ {src} 里没有 png")
        return 2
    print(f"  源文件 {len(files)}")

    items = []
    for p in files:
        img = imread_any(p)
        if img is None:
            print(f"    ✗ 读不了 {p.name}")
            continue
        core = inner(img)
        items.append({"p": p, "core": core, "f": feat(core), "shape": img.shape})
    print(f"  可读 {len(items)}")

    # ---- ① 占位图参考：找"最像占位图"的那张（出现次数最多的画面就是它） ----
    groups: list[list[dict]] = []
    for it in items:
        for g in groups:
            c1, c2 = corr(it["f"], g[0]["f"])
            if c1 >= HIST_MIN and c2 >= STRUCT_MIN:
                g.append(it)
                break
        else:
            groups.append([it])
    groups.sort(key=len, reverse=True)
    ref = groups[0][0]["f"]                    # 最大组 = 占位图
    ph, real = [], []
    for it in items:
        c1, c2 = corr(it["f"], ref)
        (ph if (c1 >= PLACEHOLDER_MIN and c2 >= PLACEHOLDER_MIN) else real).append(it)
    print(f"  占位图（未解锁）{len(ph)} 张   候选真实画面 {len(real)} 张")

    # ---- ② 真实画面聚类 ----
    rgroups: list[list[dict]] = []
    for it in real:
        for g in rgroups:
            c1, c2 = corr(it["f"], g[0]["f"])
            if c1 >= HIST_MIN and c2 >= STRUCT_MIN:
                g.append(it)
                break
        else:
            rgroups.append([it])
    print(f"  **真实画面唯一数 {len(rgroups)}**（占位 {len(ph)} 张已剔除）")

    dups = sorted((g for g in rgroups if len(g) > 1), key=len, reverse=True)
    print(f"  其中 {len(dups)} 组是同一画面的多份（OCR 名字变体）")
    for g in dups[:6]:
        print(f"    ×{len(g)}  {[x['p'].stem for x in g][:4]}")

    # ---- ③ 落盘 ----
    index = []
    if args.apply:
        if CLEAN.is_dir():
            shutil.rmtree(CLEAN)
        CLEAN.mkdir(parents=True, exist_ok=True)
        for i, g in enumerate(sorted(rgroups, key=lambda g: len(g), reverse=True), start=1):
            names = [clean_name(x["p"].stem) for x in g]
            best = pick_best(names)
            eid = f"ev_{i:04d}"
            (CLEAN / f"{eid}.png").write_bytes(g[0]["p"].read_bytes())
            index.append({"id": eid, "name": best, "aliases": sorted(set(names)),
                          "locked": False})
        (CLEAN / "index.json").write_text(json.dumps({
            "count": len(index),
            "note": "每张 = 一个真实事件画面；aliases 是 OCR 采到的各种写法（同一画面）",
            "items": index,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  ✓ 已输出 {len(index)} 张 → {CLEAN}")

    print("\n  ---- 汇总 ----")
    print(f"  源 {len(items)} 张 → 未解锁占位 {len(ph)} 张 / 真实画面 {len(rgroups)} 张")
    print(f"  图鉴显示：事件 [101/128] ⇒ 应有 101 张真实画面 + 27 张占位")
    print(f"  差异：{len(rgroups) - 101:+d}（正数=有重复没合并，负数=漏采）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

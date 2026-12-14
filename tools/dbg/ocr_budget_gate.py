# -*- coding: utf-8 -*-
"""闸门 ㉞：**判定的 OCR 预算**（2026-12-15 失效分析 F2）。

事故：接入 `adventure_exit` 后，`_screen_kind` 每次调用都多做一次整屏 OCR，
测试套件 37s → 431s（12×）。真机上=每帧多 1~2 秒 ⇒ 会丢 F 提示/走位迟钝。

⚠️ 数字**不是拍脑袋** —— 是实测的现状，再拿它当棘轮基线：
    实测（2026-12-15，tests/fixtures/ui 的帧）：
      `_screen_kind(bgr=帧)`：全屏 OCR **2 次**、抓帧 1~2 次
      `_unsupported_area_exit_needed(rows=…, frame=…)`（rows 里没有表内区域，即**便宜路径**）：**0 次 OCR**
    基线上限 = 实测值。**只许降，不许升**；补了优化可 `--update` 收紧。

用法：
    python tools/dbg/ocr_budget_gate.py
    python tools/dbg/ocr_budget_gate.py --update
    python tools/dbg/ocr_budget_gate.py --selftest
"""
from __future__ import annotations

import argparse
import json
import os
import sys

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASELINE = os.path.join(REPO, "tools", "dev", "ocr_budget_baseline.json")
FIXTURE = os.path.join(REPO, "tests", "fixtures", "ui", "event_panel__正文页.png")


def _py() -> str:
    venv = os.path.join(REPO, ".venv", "Scripts", "python.exe")
    return venv if os.path.isfile(venv) else sys.executable


def _measure() -> dict:
    """在子进程里测量（避免污染本进程的 monkeypatch 状态）。"""
    code = r'''
import json, os, sys
import cv2, numpy as np
REPO = %r
sys.path.insert(0, os.path.join(REPO, "src"))
sys.path.insert(0, os.path.join(REPO, "src", "sr_od", "app", "div_uni"))
from sr_od.app.div_uni.m7a_port import runner as R
img = cv2.imdecode(np.fromfile(%r, dtype=np.uint8), cv2.IMREAD_COLOR)
cnt = {"ocr": 0, "grab": 0}
_o, _g = R._ocr_frame_norm, R._frame_grab
def w_ocr(*a, **k):
    cnt["ocr"] += 1
    return _o(*a, **k)
def w_grab(*a, **k):
    cnt["grab"] += 1
    return _g(*a, **k)
R._ocr_frame_norm, R._frame_grab = w_ocr, w_grab
R._screen_kind(bgr=img)
out = {"screen_kind_ocr": cnt["ocr"], "screen_kind_grab": cnt["grab"]}
cnt["ocr"] = 0
try:
    R._unsupported_area_exit_needed(rows=[("差分宇宙", 0.07, 0.04)], frame=img)
except Exception:
    pass
out["gate_cheap_ocr"] = cnt["ocr"]
print(json.dumps(out))
''' % (REPO, FIXTURE)
    import subprocess

    p = subprocess.run([_py(), "-c", code], cwd=REPO, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    for line in reversed((p.stdout or "").splitlines()):
        line = line.strip()
        if line.startswith("{") and "screen_kind_ocr" in line:
            try:
                return json.loads(line)
            except Exception:  # noqa: BLE001
                return {}
    return {}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--update", action="store_true", help="把基线收紧到当前实测")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        base = {"screen_kind_ocr": 2}
        cur = {"screen_kind_ocr": 3}
        bad = [k for k, v in cur.items() if v > base[k]]
        print("自测：超预算被识别 =", bad)
        return 0 if bad == ["screen_kind_ocr"] else 1

    if not os.path.isfile(FIXTURE):
        print("❌ 闸门 ㉞：缺测量用的 fixture %s" % FIXTURE)
        return 1
    cur = _measure()
    if not cur:
        print("❌ 闸门 ㉞：测量失败（拿不到 OCR 计数）")
        return 1

    base = {}
    if os.path.isfile(BASELINE):
        try:
            with open(BASELINE, encoding="utf-8") as fh:
                base = json.load(fh).get("values") or {}
        except Exception:  # noqa: BLE001
            base = {}

    if args.update:
        new = dict(base)
        for k, v in cur.items():
            # 只许收紧：取 min(旧, 当前)
            old = new.get(k)
            new[k] = min(int(old), int(v)) if old is not None else int(v)
        os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
        with open(BASELINE, "w", encoding="utf-8", newline="\n") as fh:
            json.dump({"note": "闸门 ㉞ OCR 预算基线（只许降，见 --update）", "values": new},
                      fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("✅ 基线已收紧：%s" % json.dumps(new, ensure_ascii=False))
        return 0

    bad = [k for k, v in cur.items() if k in base and int(v) > int(base[k])]
    for k in sorted(cur):
        print("   %-18s 当前 %d（基线 %s）%s" % (k, cur[k], base.get(k, "—"),
                                              "  ← 超了" if k in bad else ""))
    if bad:
        print("❌ 闸门 ㉞：OCR 预算超了：%s" % ", ".join(bad))
        print("   修法：回到'便宜路径优先'（复用 rows / 提前 return），别让判定多跑整屏 OCR。")
        return 1
    print("✅ 闸门 ㉞：OCR 预算未超基线")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

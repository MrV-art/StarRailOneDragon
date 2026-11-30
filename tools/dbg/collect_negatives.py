# -*- coding: utf-8 -*-
"""**负样本采集**：把误检的东西连同原图一起存下来（作者 2026-11-30 要求）。

产物：
    assets/du/negatives/frames/   原图（4K，JPEG 质量 92）
    assets/du/negatives/crops/    误检框的裁图（PNG）
    assets/du/negatives/manifest.json   每条：id / 来源帧 / 框 / 尺寸 / 均值 / 被哪条判据拒 / 备注

用法（默认采集"当前帧里的所有候选 + 标题牌"，人工只保留误检的）：
    python tools/dbg/collect_negatives.py --label "左上角灯泡UI" --box 272,200,56,102
    python tools/dbg/collect_negatives.py --auto        # 自动把"闸门拒掉的候选"全存下来
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

OUT = ROOT / "assets" / "du" / "negatives"
MANIFEST = OUT / "manifest.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="误检", help="这条负样本是什么（中文说明）")
    ap.add_argument("--box", default="", help="x,y,w,h（1920 坐标）；留空则自动用闸门拒掉的候选")
    ap.add_argument("--auto", action="store_true", help="自动采集：所有被 _ev_plausible 拒掉的候选")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    import cv2
    import numpy as np

    from one_dragon.base.controller.pc_controller_base import PcControllerBase
    from sr_od.app.div_uni.m7a_compat import one_dragon_bridge as bridge
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import runner as R

    for sub in ("frames", "crops"):
        (OUT / sub).mkdir(parents=True, exist_ok=True)
    items = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else []

    ctl = PcControllerBase(screenshot_method="mss")
    ctl.game_win.win_title = "崩坏：星穹铁道"
    ctl.init_game_win()
    bridge.install_bridge(ctl)
    try:
        frame = R._frame_grab()
        if frame is None:
            print("  抓帧失败")
            return 1
        h, w = frame.shape[:2]
        sc = w / 1920.0

        targets: list[tuple[str, tuple]] = []
        if args.box:
            x, y, bw, bh = (float(v) for v in args.box.split(","))
            targets.append((args.label, (x, y, x + bw, y + bh)))
        else:
            boxes = ET.find_event_boxes(frame)
            print(f"  候选={len(boxes)} 个", flush=True)
            for b in boxes:
                fp = R._box_fingerprint(frame, b)
                if not R._ev_plausible(b, fp):
                    targets.append((args.label, (b[0][0], b[0][1], b[1][0], b[1][1])))
            if not targets:
                print("  没有被闸门拒掉的候选（如需手动采集请用 --box x,y,w,h）")
                return 0

        stamp = time.strftime("%Y%m%d-%H%M%S")
        frame_name = f"frame_{stamp}.jpg"
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        if ok:
            buf.tofile(str(OUT / "frames" / frame_name))

        added = 0
        for label, (x1, y1, x2, y2) in targets:
            X1, Y1 = max(0, int(x1 * sc)), max(0, int(y1 * sc))
            X2, Y2 = min(w, int(x2 * sc)), min(h, int(y2 * sc))
            crop = frame[Y1:Y2, X1:X2]
            if crop.size == 0:
                continue
            bw1920, bh1920 = x2 - x1, y2 - y1
            mean = crop.reshape(-1, crop.shape[-1]).mean(axis=0)
            cid = f"neg_{len(items) + 1:03d}"
            crop_name = f"{cid}_{stamp}.png"
            ok2, buf2 = cv2.imencode(".png", crop)
            if ok2:
                buf2.tofile(str(OUT / "crops" / crop_name))
            items.append({
                "id": cid,
                "label": label,
                "frame": frame_name,
                "crop": crop_name,
                "box_1920": [round(x1, 1), round(y1, 1), round(bw1920, 1), round(bh1920, 1)],
                "aspect": round(bw1920 / max(1.0, bh1920), 3),
                "mean_bgr": [round(float(v), 1) for v in mean],
                "rejected_by": "width/position/color",
            })
            added += 1
            print(f"  已存负样本 {cid}: {label} {bw1920:.0f}x{bh1920:.0f} 均值={mean.round(1)}", flush=True)

        MANIFEST.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"  manifest 共 {len(items)} 条（本次 +{added}）→ {MANIFEST}", flush=True)
    finally:
        bridge.uninstall_bridge()
    return 0


if __name__ == "__main__":
    sys.exit(main())

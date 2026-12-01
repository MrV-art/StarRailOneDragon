# -*- coding: utf-8 -*-
"""`plan`：**预演一步**（只判断、不动作）—— 作者 2026-12-01 要求。

为什么需要：
    `flow_step_once()` 是"判断 + 执行"一体的，跑完才知道它干了什么。
    作者问：「你能看到脚本的下一步意图吗，还是说要跑下一步才会出来」
    ⇒ 加一个只读预演：把**同样的判据**跑一遍，输出"如果下一步会做什么"。

做法（关键：**不复制 flow 的判据**，只调它已有的只读函数）：
    · `_screen_kind`（界面）
    · `_prompt_label` + `_should_press_f`（F 提示）
    · `_door_eye_state`（门睁眼/闭眼）
    · `event_templates.find_event_boxes`（事件框）
    · `move_policy.turn_allowed`（转视角会不会被策略拒）

明确不做的事：不按键、不点击、不转向、不调 `_handle_event_ui`、不写跟踪器状态。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def plan_once() -> str:
    """返回"下一步会做什么"的人话描述（**不产生任何动作**）。"""
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    from sr_od.app.div_uni.m7a_port import event_templates as ET
    from sr_od.app.div_uni.m7a_port import move_policy as MP
    from sr_od.app.div_uni.m7a_port import runner as R

    frame = R._frame_grab()
    if frame is None:
        return "抓帧失败：没拿到画面"

    kind = R._screen_kind(frame)
    out = [f"界面={kind}"]

    # F 提示（只读）
    try:
        lab = R._prompt_label() or ""
    except Exception:                                  # noqa: BLE001
        lab = ""
    will_press_f = bool(lab and R._should_press_f(lab))
    out.append(f"F 提示={lab!r}（白名单={will_press_f}）")

    if kind != "in_run":
        if kind == "reward_popup":
            out.append("拟：点空白处关闭（奖励弹窗）")
        elif kind == "event_panel":
            out.append("拟：调 _handle_event_ui 收尾（翻页/选择/领奖）")
        elif kind == "choice_page":
            out.append("拟：调 _handle_choice_page（黄标=图鉴未收集优先 → 选卡 → OCR 找确认）")
        elif kind == "station_select":
            out.append("拟：调 _handle_station_select（首领/休整必选 → 按定稿优先级选站 → OCR 找确定）")
        elif kind == "supply_popup":
            out.append("拟：点下方 (0.50,0.88) 领补给")
        elif kind == "item_desc":
            out.append("拟：点右上角 X 关闭道具说明")
        elif kind == "kicked":
            out.append("拟：点「确认」（被顶下线）")
        elif kind == "pause":
            out.append("拟：点「暂离」")
        elif kind == "du_confirm":
            out.append("拟：点「确认」")
        elif kind == "reward_panel":
            out.append("拟：点右上角 X")
        elif kind == "unknown":
            out.append("拟：不动作（fail-closed）")
        else:
            out.append("拟：单步不处理（只记录）")
        return "｜".join(out)

    if will_press_f:
        out.append("拟：**按 F**（白名单内）")
        return "｜".join(out)

    # 战斗（只读）—— 与 flow 的最高优先分支对齐
    try:
        if R._in_battle_now():
            out.append("拟：战斗中，只观察（等战斗结束）")
            return "｜".join(out)
        _engage = R._area_needs_engage_first()
        if not _engage:
            try:
                _rows = R._ocr_frame_norm(frame)
                _engage = any("等级" in (t or "") for (t, _x, _y) in _rows) or bool(R._see_enemy_fast())
            except Exception:                      # noqa: BLE001
                _engage = False
        if _engage:
            out.append("拟：调 _battle_step()（一轮开怪：走 3s + 按 Z 探 + 平 A 一次）")
            return "｜".join(out)
    except Exception as _e:                            # noqa: BLE001
        out.append(f"战斗判定异常 {type(_e).__name__}")

    # 门（只读）
    try:
        state, box = R._door_lock_state(bgr=frame)
    except Exception:                                  # noqa: BLE001
        state, box = None, None
    if box is not None:
        cx = int((box[0][0] + box[1][0]) / 2)
        w = int(box[1][0] - box[0][0])
        err = cx - R.REF_CX
        dead = int(R.REF_DEAD_RATIO * R.REF_W)
        out.append(f"门={state} cx={cx} 宽={w} err={err:+d}（死区±{dead}）")
        if abs(err) <= dead:
            out.append("拟：走一步 W 0.5s（门已居中）")
        else:
            allowed = MP.turn_allowed("door_in_view_center", MP.TURN_FINE)
            out.append(f"拟：转向 dx={R._dx_for_want(-err):+.4f}"
                       f"（策略允许={allowed}）")
        return "｜".join(out)
    out.append("门：没检出")

    # 事件（只读）
    try:
        boxes = ET.find_event_boxes(frame)
    except Exception:                                  # noqa: BLE001
        boxes = []
    good = [b for b in boxes if R._ev_plausible(b, R._box_fingerprint(frame, b), frame)]
    out.append(f"事件框={len(boxes)}（过闸门={len(good)}）")
    if good:
        out.append("拟：走向事件（转向/走近，由 flow 决定）")
    else:
        out.append("拟：小步搜索（≤4 步）或报告无目标")
    return "｜".join(out)


if __name__ == "__main__":
    print(f"  >>> 预演：{plan_once()}", flush=True)

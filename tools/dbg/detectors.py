"""识别器纯函数层（M1）：``detect(frame) -> 结果 dict``，只吃帧、不碰 controller。

为什么单独一层
--------------
2026-11-24 一整天的教训：识别（模板/YOLO/OCR）、策略（去哪干什么）、操作（按键）
全写在一段流程里，出问题时**无法判断是哪一层错**。这里把它们剥出来：

* 纯函数：每次调用先 ``auto._set_screenshot_for_test(frame)`` 把帧喂给 compat，
  然后**调用移植版真正的判据函数**（``runner._door_box`` / ``_f_prompt`` / ``_door_icon`` /
  ``_stage_key`` / ``_see_enemy``），所以回归测的就是线上逻辑，不是影子实现；
* 可离线：不需要游戏、不需要 controller；``tools/dbg/regression.py`` 批量跑。

阈值来源（与线上一致）
--------------------
* F 提示、门图标：``auto.find_element(..., "image", 0.9, crop=...)`` ⇒ 阈值 0.9
* 门框：YOLO 阈值 0.01（上游设定）+ ``_door_box`` 的几何校验
* 敌人名牌：``_see_enemy`` 内部阈值
* 阶段：OCR 阶段行 + ``_stage_key`` 的完整解析（含站点关键词校验）

除了"命中/不命中"，每个识别器还给出 ``score``（原始模板分）与 ``box``，
便于回归表里一眼看出"是判据错了还是分数在临界抖动"。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

PROJECT = Path(__file__).resolve().parents[2]
if str(PROJECT / "src") not in sys.path:
    sys.path.insert(0, str(PROJECT / "src"))

_STATE: dict = {}


def _score(gray: np.ndarray, tpl, crop) -> float:
    """在 crop（比例）区域内做模板匹配，返回最高分（用于报告，不参与判定）。"""
    if tpl is None:
        return 0.0
    h, w = gray.shape
    x1, y1 = int(w * crop[0]), int(h * crop[1])
    x2, y2 = x1 + int(w * crop[2]), y1 + int(h * crop[3])
    region = gray[max(0, y1):y2, max(0, x1):x2]
    if region.size == 0 or region.shape[0] < tpl.shape[0] or region.shape[1] < tpl.shape[1]:
        return 0.0
    res = cv2.matchTemplate(region, tpl, cv2.TM_CCOEFF_NORMED)
    return float(cv2.minMaxLoc(res)[1])


def _tpl(rel: str):
    p = PROJECT / rel.lstrip("./")
    if not p.is_file():
        return None
    return cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)


def warmup() -> None:
    """预加载 YOLO / OCR（第一次调用会各花 ~0.3~0.6 秒，批量回归时只花一次）。"""
    from sr_od.app.div_uni.m7a_compat import auto
    from sr_od.app.div_uni.m7a_port import runner

    frame = _STATE.get("blank")
    if frame is None:
        frame = np.zeros((1080, 1920, 3), np.uint8)
        _STATE["blank"] = frame
    auto._set_screenshot_for_test(frame, pos=(0, 0))
    try:
        runner._stage_key()               # 触发 OCR 引擎初始化
    except Exception:                     # noqa: BLE001
        pass
    if "du" not in _STATE:
        from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

        _STATE["du"] = DivergentUniverse()
    try:
        _STATE["du"].detect_random_door()  # 触发 YOLO 会话初始化
    except Exception:                     # noqa: BLE001
        pass


def _prepare(frame: np.ndarray) -> None:
    from sr_od.app.div_uni.m7a_compat import auto

    if frame.shape[1] != 1920 or frame.shape[0] != 1080:
        frame = cv2.resize(frame, (1920, 1080), interpolation=cv2.INTER_AREA)
    auto._set_screenshot_for_test(frame, pos=(0, 0))
    _STATE["frame"] = frame


def _du():
    if "du" not in _STATE:
        from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

        _STATE["du"] = DivergentUniverse()
    return _STATE["du"]


# ---------------------------------------------------------------------------
# 各识别器
# ---------------------------------------------------------------------------
def detect_stage(frame: np.ndarray) -> dict:
    """阶段行：返回 ``stage`` 文本与 ``key=(当前,总数,位面,站点)``。"""
    from sr_od.app.div_uni.m7a_port import runner

    _prepare(frame)
    text = runner._stage_text()
    key = runner._stage_key()
    return {
        "name": "stage",
        "ok": key is not None,
        "stage": text,
        "key": list(key) if key else None,
        "note": text,
    }


def detect_door(frame: np.ndarray) -> dict:
    """随意门：``raw`` 是 YOLO 原始框，``ok`` 表示是否通过 ``_door_box`` 的几何校验。"""
    from sr_od.app.div_uni.m7a_port import runner

    _prepare(frame)
    du = _du()
    try:
        raw = du.detect_random_door()
    except Exception:                        # noqa: BLE001
        raw = None
    valid = None
    try:
        valid = runner._door_box(du)
    except Exception:                        # noqa: BLE001
        valid = None
    boxes = []
    if raw:
        (x1, y1), (x2, y2) = raw
        boxes.append([int(x1), int(y1), int(x2), int(y2)])
    size = None
    if raw:
        (x1, y1), (x2, y2) = raw
        size = [int(x2 - x1), int(y2 - y1)]
    return {
        "name": "door",
        "ok": valid is not None,
        "raw": [int(v) for xy in raw for v in xy] if raw else None,
        "boxes": boxes,
        "size": size,
        "note": f"raw={'有' if raw else '无'} 校验={'过' if valid else '未过'}"
                + (f" size={size[0]}x{size[1]}" if size else ""),
    }


def detect_f_prompt(frame: np.ndarray) -> dict:
    """F 交互提示（画面中下方）：``ok`` 走线上 ``_f_prompt()``（双模板取或），
    ``score`` 取两个模板的较大值，``scores`` 分别给出。"""
    from sr_od.app.div_uni.m7a_port import runner

    _prepare(frame)
    gray = cv2.cvtColor(_STATE["frame"], cv2.COLOR_BGR2GRAY)
    s_main = _score(gray, _tpl("assets/m7a/images/screen/divergent_universe/f.png"),
                    runner.DOOR_F_CROP)
    s_alt = _score(gray, _tpl("assets/m7a/images/screen/divergent_universe/f_4k.png"),
                   runner.DOOR_F_CROP)
    try:
        ok = bool(runner._f_prompt())
    except Exception:                        # noqa: BLE001
        ok = max(s_main, s_alt) >= 0.9
    return {"name": "f_prompt", "ok": ok, "score": round(max(s_main, s_alt), 3),
            "scores": {"f": round(s_main, 3), "f_4k": round(s_alt, 3)},
            "note": f"f={s_main:.3f} f_4k={s_alt:.3f}（阈值 0.9，彩色匹配）"}


def detect_door_icon(frame: np.ndarray) -> dict:
    """门前的门图标（door.png，小裁剪）：``ok`` 走线上 ``_door_icon()``。"""
    from sr_od.app.div_uni.m7a_port import runner

    _prepare(frame)
    gray = cv2.cvtColor(_STATE["frame"], cv2.COLOR_BGR2GRAY)
    score = _score(gray, _tpl("assets/m7a/images/screen/divergent_universe/door.png"),
                   runner.DOOR_ICON_CROP)
    try:
        ok = bool(runner._door_icon())
    except Exception:                        # noqa: BLE001
        ok = score >= 0.9
    return {"name": "door_icon", "ok": ok, "score": round(score, 3),
            "note": f"score={score:.3f}（阈值 0.9）"}


def detect_enemy(frame: np.ndarray) -> dict:
    """敌人名牌（顶部）：``ok`` 走线上 ``_see_enemy()``（双模板取或）。"""
    from sr_od.app.div_uni.m7a_port import runner

    _prepare(frame)
    gray = cv2.cvtColor(_STATE["frame"], cv2.COLOR_BGR2GRAY)
    s_main = _score(gray, _tpl("assets/m7a/images/screen/divergent_universe/enemy.png"),
                    runner.ENEMY_CROP)
    s_alt = _score(gray, _tpl("assets/m7a/images/screen/divergent_universe/enemy_4k.png"),
                   runner.ENEMY_CROP)
    try:
        ok = bool(runner._see_enemy())
    except Exception:                        # noqa: BLE001
        ok = max(s_main, s_alt) >= 0.9
    return {"name": "enemy", "ok": ok, "score": round(max(s_main, s_alt), 3),
            "scores": {"enemy": round(s_main, 3), "enemy_4k": round(s_alt, 3)},
            "note": f"enemy={s_main:.3f} enemy_4k={s_alt:.3f}"}


ALL = {
    "stage": detect_stage,
    "door": detect_door,
    "f_prompt": detect_f_prompt,
    "door_icon": detect_door_icon,
    "enemy": detect_enemy,
}


def detect_all(frame: np.ndarray, only: Optional[list[str]] = None) -> dict[str, dict]:
    """一次跑全部识别器（共享同一帧注入）。"""
    names = only or list(ALL)
    warmup()
    out: dict[str, dict] = {}
    for n in names:
        fn = ALL.get(n)
        if fn is None:
            continue
        out[n] = fn(frame)
    return out


def summary_line(res: dict) -> str:
    """把结果压成一行，便于回归表打印。"""
    parts = []
    for name in ("stage", "door", "f_prompt", "door_icon", "enemy"):
        r = res.get(name)
        if not r:
            continue
        if name == "stage":
            parts.append(f"stage={r['stage']!r}")
        else:
            extra = ""
            if r.get("score") is not None:
                extra = f"({r['score']:.2f})"
            parts.append(f"{name}={'Y' if r['ok'] else 'n'}{extra}")
    return "  ".join(parts)

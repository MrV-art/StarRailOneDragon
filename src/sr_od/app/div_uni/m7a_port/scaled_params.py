"""M7A 像素参数 → 4K 换算表（作者 2026-11-28 20:5x 指定的做法）。

**原则（作者原话）**
------------------
> 「M7A 判断像素是 20，那就放大到 4k 变成 40；某个东西的位置是左上角 (100,100)、
>   右下角 (300,200)，放大到 4K 就是 (200,200)-(600,400)。」

也就是：

| 量 | 换算 |
|---|---|
| 点 / 框坐标 / 长宽 / 半径 / 直径 | **×scale**（4K ⇒ ×2） |
| 裁剪框（M7A 用 `(x/1920, y/1080, w/1920, h/1080)` 比例式） | **不变**（比例天然自适应） |
| 模板匹配阈值（0.9 / 0.96 …） | **不变**（分数与分辨率无关，但模板要重切） |
| 角度（0.1828 * 360° 这类）、比例 | **不变** |

⚠️ 铁律：**裁剪框用比例、像素量用 `px()`**。混用两条就会"看着对、位置偏一半"。

本模块的价值：把所有"离散在 M7A 源码里的像素参数"集中成一张表，
出处（文件:行）写在注释里，便于逐条核对与回归。

用法::

    from sr_od.app.div_uni.m7a_port.scaled_params import P, crop_of, click_of

    crop = crop_of("stage_line")            # 比例式，原样返回
    box = P("f_icon_box", frame)            # (2156, 1190, 74, 74) @4K / (1078,595,37,37) @1080
    xy = P("click_option_top", frame)       # (3270, 1476) @4K
"""

from __future__ import annotations

from typing import Dict, Sequence, Tuple

#: 原生/1080 基准宽
BASE_W = 1920

#: M7A 的 **1080p 像素参数**（点/框/尺寸），出处写在注释里
#: 值形式： (x, y) 点 | (x, y, w, h) 框 | (w, h) 尺寸 | 标量
PIXEL_1080: Dict[str, Sequence[int]] = {
    # ---------- 一、阶段行 / 区域行 / 关卡 ----------
    # tasks/weekly/divergent_universe.py:880 stage_text = get_single_line_text(crop=(57/1920, 15/1080, 260/1920, 27/1080))
    "stage_line_box": (57, 15, 260, 27),
    # tasks/weekly/divergent_universe.py:283 stage.png crop=(33, 52, 68, 68)
    "stage_icon_box": (33, 52, 68, 68),
    # 3rdparty/Auto_Simulated_Universe/diver.py:159 ocr_one_row(self.screen, [50, 350, 3, 35])
    "area_line_box": (50, 350, 3, 35),

    # ---------- 二、F 提示（图标 + 文本标签 + 大框） ----------
    # tasks/weekly/divergent_universe.py:455 f_crop = (1078/1920, 595/1080, 37/1920, 37/1080)
    "f_icon_box": (1078, 595, 37, 37),
    # tasks/weekly/divergent_universe.py:551 事件标签 crop=(1205, 589, 193, 49)
    "f_label_box": (1205, 589, 193, 49),
    # tasks/weekly/divergent_universe.py:667 F.png crop=(998, 473, 392, 222)
    "f_wide_box": (998, 473, 392, 222),

    # ---------- 三、敌情 / 战斗 ----------
    # tasks/weekly/divergent_universe.py:695 enemy_crop = (675, 41, 274, 37)
    "enemy_strip_box": (675, 41, 274, 37),

    # ---------- 四、暂停 / 结算 / 暂离 ----------
    # tasks/weekly/divergent_universe.py:867 结束并结算 crop=(1238, 859, 562, 165)
    "pause_bottom_box": (1238, 859, 562, 165),
    # tasks/weekly/divergent_universe.py:392 关闭 crop=(926, 869, 65, 38)
    "close_btn_box": (926, 869, 65, 38),
    # tasks/weekly/divergent_universe.py:139 RedExclamationMark crop=(0, 877, 4?, ...)
    "red_mark_box": (0, 877, 40, 40),

    # ---------- 五、编队 / 预设 ----------
    # tasks/weekly/divergent_universe.py:223 team_slot_crop = (1098, 922, 375, 96)
    "team_slot_box": (1098, 922, 375, 96),
    # tasks/weekly/divergent_universe.py:227 预设编队 crop=(6, 8, 578, 168)
    "preset_box": (6, 8, 578, 168),
    # tasks/weekly/divergent_universe.py:228 点击偏移 +260/+175
    "preset_click_offset": (260, 175),

    # ---------- 六、事件 UI（ASU diver.py 的绝对坐标） ----------
    # diver.py:626 事件标题 ocr_one_row([185, 820, 945, 1005])
    "event_title_box": (185, 820, 760, 185),
    # diver.py:636 判断"事件"两字 [92, 195, 54, 88]
    "event_tag_box": (92, 195, 54, 88),
    # diver.py:642 选项一 OCR [1400, 1609, 709, 769]
    "option1_box": (1400, 1609, 209, 60),
    # diver.py:644 选项一确认点 (1635, 738)
    "click_option1": (1635, 738),
    # diver.py:646 选项二 OCR [1400, 1500, 799, 840]
    "option2_box": (1400, 1500, 100, 41),
    # diver.py:648 选项二确认点 (1635, 820)
    "click_option2": (1635, 820),
    # diver.py:671 事件正文 [1300, 1920, 100, 1080]
    "event_body_box": (1300, 100, 620, 980),
    # diver.py:732 事件选项文本 [300, 1920, 0, 350]
    "event_choice_strip_box": (300, 0, 1620, 350),
    # diver.py:344 四个事件选项框 [[1620,1790,289,335] ...]
    "event_choice_rows": (1620, 1790, 289, 335),

    # ---------- 七、常见点击点（diver.py click_position） ----------
    # diver.py:291 点击右下确认 (1204, 959)
    "click_confirm_lower": (1204, 959),
    # diver.py:294 返回/取消 (716, 959)
    "click_back_lower": (716, 959),
    # diver.py:318 祝福确认 (1530, 890)
    "click_bless_ok": (1530, 890),
    # diver.py:331 跳过 (1530, 990)
    "click_skip": (1530, 990),
    # diver.py:960 左上返回箭头 (413, 79)
    "click_back_arrow": (413, 79),
    # diver.py:870 一键收下 (1188, 813)
    "click_collect_all": (1188, 813),
}

#: M7A 的 **比例式** 裁剪（(x/1920, y/1080, w/1920, h/1080)）—— **不换算**
CROP_RATIO: Dict[str, Tuple[float, float, float, float]] = {
    # divergent_universe.py:107 奖励已由邮件发放
    "reward_mail": (33 / 1920, 911 / 1080, 397 / 1920, 103 / 1080),
    # divergent_universe.py:157 结束并结算
    "end_settle": (39 / 1920, 215 / 1080, 748 / 1920, 597 / 1080),
    # divergent_universe.py:214 阈值协议
    "threshold_protocol": (1616 / 1920, 822 / 1080, 92 / 1920, 32 / 1080),
    # divergent_universe.py:294 阶段行（比例版）
    "stage_line": (57 / 1920, 15 / 1080, 260 / 1920, 27 / 1080),
    # divergent_universe.py:455 F 图标（比例版）
    "f_icon": (1078 / 1920, 595 / 1080, 37 / 1920, 37 / 1080),
    # divergent_universe.py:551 事件标签（比例版）
    "f_label": (1205 / 1920, 589 / 1080, 193 / 1920, 49 / 1080),
}


def scale_of(frame) -> float:
    """这一帧的 原生/1080 比例（4K ⇒ 2.0，1080 ⇒ 1.0）。"""
    try:
        w = frame.shape[1]
    except Exception:                        # noqa: BLE001
        return 1.0
    return (w / BASE_W) if w else 1.0


def _mul(v: int, s: float) -> int:
    return int(round(v * s))


def P(name: str, frame=None, scale: float | None = None):
    """取 **换算到当前帧尺度** 的像素参数。

    :param name: `PIXEL_1080` 里的键
    :param frame: 任一带 ``shape`` 的帧（用它的宽度算比例）
    :param scale: 也可直接给比例（优先于 frame）
    """
    if name not in PIXEL_1080:
        raise KeyError(f"未知像素参数：{name}")
    s = scale if scale is not None else scale_of(frame)
    val = PIXEL_1080[name]
    if isinstance(val, int):
        return _mul(val, s)
    return tuple(_mul(v, s) for v in val)


def crop_of(name: str) -> Tuple[float, float, float, float]:
    """取 **比例式** 裁剪（不换算，直接喂 config 的 crop 参数）。"""
    if name not in CROP_RATIO:
        raise KeyError(f"未知比例裁剪：{name}")
    return CROP_RATIO[name]


def crop_px(name: str, frame=None, scale: float | None = None):
    """把 `PIXEL_1080` 的**框**转成 OneDragon `crop=` 需要的比例式。

    ★ 数学上"像素框 ×scale ÷ 帧宽"恒等于"像素框 ÷ 1920"（scale 与帧宽同时放大），
      所以**比例式与分辨率无关** —— 这也是为什么 M7A 到处写 `(x/1920, y/1080, w/1920, h/1080)`。
      保留 frame/scale 参数只为调用处可读（明确"我是从哪一档换算过来的"）。
    """
    x, y, w, h = PIXEL_1080[name]
    return (x / BASE_W, y / 1080, w / BASE_W, h / 1080)

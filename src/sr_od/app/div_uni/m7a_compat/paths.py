"""M7A 差分宇宙模块 · 资源路径解析与尺度常量。

为什么需要这一层
----------------
M7A（三月七助手）的模板/模型路径写死成项目根相对的形式：:

    ./assets/images/screen/divergent_universe/door.png
    ./assets/model/divergent.onnx

我们把**用得到的**那一小部分资源只读拷贝到了 ``<repo>/assets/m7a/``
（清单见 ``assets/m7a/NOTICE-m7a.md``），没有铺满整个 ``assets/images``
目录树。直接改 vendor 进来的 1800+ 行业务代码风险太大，所以统一在这个
模块里做一次映射，业务代码保持原样、日后能直接跟上游 diff。

硬性约束：**不许写死盘符**。仓库根一律由 ``__file__`` 向上推算。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# 仓库根推算
# ---------------------------------------------------------------------------
# 本文件位于 <repo>/src/sr_od/app/div_uni/m7a_compat/paths.py
#   parents[0] = m7a_compat
#   parents[1] = div_uni
#   parents[2] = app
#   parents[3] = sr_od
#   parents[4] = src
#   parents[5] = <repo>          ← 向上 5 层
REPO_ROOT = Path(__file__).resolve().parents[5]
SRC_ROOT = Path(__file__).resolve().parents[4]

#: M7A 资源被拷贝到的位置（只读，勿在此目录写文件）
M7A_ASSETS_ROOT = REPO_ROOT / "assets" / "m7a"
M7A_IMAGES_ROOT = M7A_ASSETS_ROOT / "images"
M7A_MODEL_ROOT = M7A_ASSETS_ROOT / "model"

# ---------------------------------------------------------------------------
# 尺度对齐常量
# ---------------------------------------------------------------------------
#: M7A 模板的原始捕捉宽度 = **1920（即 1080p，16:9）**。
#:
#: ★ 2026-11-22 关键结论（决定了移植的正确性）：
#:   我们工程（StarRail-OneDragon）**本来就用 1920x1080 标准坐标系**：
#:     - ``config/project.yml``: ``screen_standard_width: 1920`` / ``screen_standard_height: 1080``
#:     - ``MssScreencapper.capture()`` 的注释即「如果分辨率和默认不一样则进行缩放」
#:   所以**游戏哪怕跑在 4K（3840x2160），截图控制器也会先把画面归一化到 1920x1080**
#:   再交给识别层；点坐标则由 ``PcControllerBase`` 反向换算回真实屏幕。
#:   ⇒ 本适配层应当**只接收 1920x1080 标准帧**，此时 ``native_scale() == 1.0``，
#:     模板单尺度匹配即可（实测 ~56~64 ms/次，比 5 尺度扫描快约 5 倍）。
#:
#: 早先 0.85 那组数字来自「1600 宽的调试截图」（1600/1920 = 0.833），
#: 与 4K 无关，别再据此做尺度扫描。
M7A_NATIVE_WIDTH = 1920

#: 尺度扫描的半宽（相对中心值的比例）—— 仅在调试开关打开时使用
SCALE_SPAN = 0.08
#: 尺度候选个数（含中心值）；**默认 1 = 只测中心值**，即单尺度匹配
SCALE_STEPS = 1

#: 调试开关：设 ``SR_OD_M7A_SCALE_SWEEP=1`` 时恢复 ±8% 的 5 点扫描。
#: 用途：换分辨率/换模板集后做一次标定对比（会慢约 5 倍，别常开）。
SCALE_SWEEP_ENV = "SR_OD_M7A_SCALE_SWEEP"

#: 可选：如果你用一组已知截图标定出了各模板的最佳尺度，可以填在这里，
#: 键是 ``assets/images/...`` 形式的资源名。留空表示全部走默认扫描。
CALIBRATED_SCALES: dict[str, float] = {}


def resolve_asset(path) -> Path:
    """把 M7A 风格的资源路径解析成本机真实路径。

    映射规则::

        ./assets/images/X   ->  <repo>/assets/m7a/images/X
        ./assets/model/X    ->  <repo>/assets/m7a/model/X
        ./assets/<其它>/X   ->  <repo>/assets/m7a/<其它>/X
        绝对路径             ->  原样返回
        其它相对路径          ->  <repo>/<相对路径>

    兼容 ``/`` 与 ``\\`` 两种分隔符（M7A 源码里两种都出现过）。
    """
    if isinstance(path, Path):
        return path

    raw = str(path).replace("\\", "/")
    while raw.startswith("./"):
        raw = raw[2:]

    if raw.startswith("assets/"):
        # 统一收口到 assets/m7a/ 下面
        return M7A_ASSETS_ROOT / raw[len("assets/"):]

    candidate = Path(raw)
    if candidate.is_absolute():
        return candidate

    return REPO_ROOT / raw


def native_scale(capture_width: int) -> float:
    """由截图宽度推算 M7A 模板需要的中心缩放比。"""
    width = int(capture_width or 0)
    if width <= 0:
        return 1.0
    return width / float(M7A_NATIVE_WIDTH)


def scale_candidates(capture_width: int) -> list[float]:
    """给出一个中心 ±8% 的 5 点尺度候选（去掉 <=0 的非法值）。

    为什么要扫描而不是直接用中心值：
        UI 缩放不是严格的整数比；实测同一张 1600 宽截图里，
        door.png 在 0.817 最好（0.985），f/stage 在 0.851 最好（0.956/0.973）。
        只取中心值会把 f.png 的分数从 0.956 拉到 0.924，阈值 0.9 下余量已经很小。
    """
    center = native_scale(capture_width)
    if center <= 0:
        return [1.0]

    steps = SCALE_STEPS
    if str(os.environ.get(SCALE_SWEEP_ENV, "0")).lower() not in ("1", "true", "yes"):
        steps = 1                      # 默认：只测中心值（标准帧下即 1.0）
    if steps <= 1:
        return [center]

    half = steps // 2
    step = SCALE_SPAN / half if half else 0.0
    result = []
    for index in range(steps):
        scale = center * (1.0 + (index - half) * step)
        if scale > 0:
            result.append(round(scale, 6))
    return result


def ensure_src_on_path() -> None:
    """把 <repo>/src 放进 sys.path，供 ``import onnxocr`` 等仓库内包使用。

    我们自己工程的入口通常已经把 src 加进去了；但被单测/临时脚本直接
    import 时不一定，所以这里幂等地补一次。
    """
    src = str(SRC_ROOT)
    if src not in sys.path:
        sys.path.insert(0, src)

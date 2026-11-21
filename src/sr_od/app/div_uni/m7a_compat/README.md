# `m7a_compat` — M7A 差分宇宙模块适配层

把 **三月七助手（March7thAssistant，下称 M7A）** 的差分宇宙模块搬到我们工程里跑时，
业务代码（1834 行）一行不改，只把它的 `module.* / tasks.* / utils.*` 依赖换成这层适配。

- 移植后的业务文件：`src/sr_od/app/div_uni/m7a_port/divergent_universe.py`
- 本层：`src/sr_od/app/div_uni/m7a_compat/`
- 只读资源副本：`assets/m7a/`（来源与许可见 `assets/m7a/NOTICE-m7a.md`）

**本层只新建文件，不修改仓库其它任何文件；默认也不写任何磁盘文件。**

---

## 1. 导出面（移植代码只依赖这些）

```python
from sr_od.app.div_uni.m7a_compat import auto, cfg, log, screen
from sr_od.app.div_uni.m7a_compat.config import get_control_backend
from sr_od.app.div_uni.m7a_compat.screenshot import Screenshot
from sr_od.app.div_uni.m7a_compat.misc import (
    NotificationLevel, Base, Date, Power, wait_for_weekly_reward, game_option_enabled,
)
```

| 名字 | 文件 | 真 / 桩 | 说明 |
|---|---|---|---|
| `auto` | `automation.py` | **真实现** | 截图、模板匹配（含尺度扫描）、OCR、YOLO、HSV、输入 |
| `cfg` | `config.py` | **真实现**（内存态） | 11 个属性 + `get_value/set_value/save_timestamp` |
| `get_control_backend()` | `config.py` | 桩（固定 `"local"`） | 我们只有本地窗口驱动，云/ADB 分支走不到 |
| `log` | `log.py` | **真实现** | `info/warning/error/debug/exception/hr`，走标准 `logging` |
| `screen` | `screen.py` | **故意失败** | `change_to()` 抛 `NotImplementedError` |
| `Screenshot` | `screenshot.py` | **真实现** | 按窗口标题找窗 + 截图（win32 / Pillow） |
| `Date` | `misc.py` | **真实现** | 逻辑照抄 M7A `utils/date.py` |
| `NotificationLevel` | `misc.py` | **真实现** | 同值常量 |
| `game_option_enabled()` | `misc.py` | 桩（恒 `False`） | 按任务要求 |
| `Base` | `misc.py` | **半桩** | `send_notification_with_screenshot` **只写日志**，不推送 |
| `Power` | `misc.py` | 桩 | 抛 `NotImplementedError`（饰品提取不在主链路） |
| `wait_for_weekly_reward()` | `misc.py` | 桩 | 抛 `NotImplementedError`（依赖 M7A 界面状态机） |

### `log` 为什么是实例不是模块

M7A 的用法是 `log.info(...)`（实例），而这里同名文件是 `log.py`。
`__init__.py` 里 `from .log import log`，包属性最终被重绑成 **Logger 实例**，
所以 `from sr_od.app.div_uni.m7a_compat import log` 拿到的是实例。
`log.py` 里也有模块级 `log = Logger()`，两种取法等价。

---

## 2. 三条硬性技术决定

### 2.1 资源路径映射（`paths.py`）

M7A 写的是项目根相对路径，我们把**用得到的**资源拷到 `assets/m7a/`：

```
./assets/images/...  ->  <repo>/assets/m7a/images/...
./assets/model/...   ->  <repo>/assets/m7a/model/...
```

仓库根由 `__file__` 向上 5 层推算（`paths.py` 里是
`<repo>/src/sr_od/app/div_uni/m7a_compat/paths.py` → `parents[5]`），
**没有写死任何盘符**。

### 2.2 模板匹配的尺度对齐（最重要的一条）

M7A 的模板是按「游戏窗口内宽约 1880」这一档截的；我们截图是 **1600×900**。
不缩放直接匹配，`stage/f/door` 的分数只有 0.6~0.7，阈值 0.9 下必然误判。

实测（`Learn\debug_shots\at_door_prompt.png`，1600 宽，`TM_CCOEFF_NORMED`）：

| 模板 | ×0.783 | ×0.817 | **×0.851** | ×0.885 | ×0.919 |
|---|---|---|---|---|---|
| `door.png` | 0.950 | **0.985** | 0.978 | 0.963 | 0.926 |
| `f.png` | 0.951 | 0.924 | **0.956** | 0.927 | 0.881 |
| `stage.png` | 0.842 | 0.918 | **0.973** | 0.869 | 0.740 |

所以 `find_type="image"` 做 **5 点尺度扫描**：以 `截图整帧宽 / 1880` 为中心、
在 ±8% 内取 5 个候选，各自 `matchTemplate` 取最高分。

常量都在 `paths.py`：

```python
M7A_NATIVE_WIDTH = 1880   # 可用标定替换
SCALE_SPAN = 0.08         # ±8%
SCALE_STEPS = 5           # 5 点
CALIBRATED_SCALES = {}    # 已知标定结果可在这里按模板覆盖
```

**坑：缩放中心必须用「整帧宽度」而不是「裁剪后宽度」。**
业务代码经常 `crop=(33/1920, 52/1080, 68/1920, 60/1080)` 只截左上角 57×50 的小块；
用裁剪后宽度算会得到 `57/1880 = 0.03` 这种荒唐尺度。
所以 `take_screenshot` 额外记 `_frame_full_width`（真截图走
`Screenshot.last_full_size`，回放走注入帧的宽度）。

### 2.3 YOLO（`automation.py`）

完全照 M7A `_yolo_preprocess / _yolo_postprocess`：

- letterbox 到 **640×640**（等比缩放 + 灰 **114** 填充）；
- BGR → RGB、HWC → CHW、`/255`；
- 输出 `1×300×6`，每行 `x1,y1,x2,y2,score,cls`，坐标 **除以 scale** 还原；
- 类别 `{0: door, 1: event}`（由 target dict 的 `names` 传入）；
- 会话创建**优先 `DmlExecutionProvider`，失败自动回 CPU**
  （M7A 源码里把 DML 注释掉了，我们按本仓库环境实测 DML 可用，故改回优先 DML）。

---

## 3. 与 M7A 有意不同的行为（都请知情）

1. **`find_element` 找不到时返回 `None`，不是 `(None, None)`。**
   这是 M7A 的真实行为，也是移植代码的前提：
   到处是 `if auto.find_element(...)` 和 `if result := auto.find_element(...)`，
   返回二元组会被当成「找到了」，接着 `click_element_with_pos(None)` 直接崩。
   `find_yolo_element` 仍按 M7A 返回 `(None, None)`。
2. **带 alpha 的模板不做 mask 匹配。** M7A 对带 mask 的模板用的是
   `TM_SQDIFF`（分数**越低越好**），和业务代码里 `threshold=0.9`（越高越好）语义相反。
   本层统一丢弃 alpha 走 `TM_CCOEFF_NORMED`，阈值语义只有一种。
   已核对 `assets/m7a/images` 里 24 个模板**全部没有非 255 的 alpha**，所以不影响现有素材。
3. **多目标匹配（`image_with_multiple_targets`）先选峰值分最高的尺度，再取全部命中点**；
   M7A 是单尺度。多尺度下「取命中数最多」容易被噪声放大。
4. **`image_count` 也做尺度扫描**（M7A 单尺度），同样取峰值分最高的尺度对应的计数。
5. **框尺寸用缩放后模板尺寸**（M7A 用未缩放模板尺寸，尺度扫描时框会偏）。
6. **`Screen.get_window_region` 找不到窗口时明确抛 `RuntimeError`**，
   不返回 `(0,0,0,0)` 让上层静默算出一堆 0。

---

## 4. 测试 / 离线回放钩子

```python
from sr_od.app.div_uni.m7a_compat import auto
auto._set_screenshot_for_test("D:/shots/at_door_prompt.png", pos=(0, 0))  # PIL / ndarray(BGR) / 路径
auto.find_element("./assets/images/screen/divergent_universe/door.png", "image", 0.9)
auto.find_element({"model_path": "./assets/model/divergent.onnx",
                   "names": ["door", "event"], "target_class": "door"}, "yolo", 0.01)
auto.get_single_line_text(crop=(57/1920, 15/1080, 260/1920, 27/1080))
auto.clear_injected_screenshot()   # 退出回放，恢复真实截图
```

- 注入的帧被视为**整窗画面**，`crop` 会在它上面照常裁剪，
  `screenshot_pos` 会自动加上 `pos` 偏移，返回值与真截图路径完全一致。
- `auto.last_match`：最近一次模板匹配的 `score / scale / box`；
  `auto.last_yolo`：最近一次 YOLO 的 `[{class, score, box}, ...]`（画框核对用）。

---

## 5. `cfg` 的全部成员（就是这 11 + 3，没有别的）

| 成员 | 默认值 | M7A 语义 |
|---|---|---|
| `weekly_divergent_type` | `"cycle"` | 积分奖励用 `normal` / `cycle` |
| `weekly_divergent_level` | `5` | 难度 1–6（6 = 常规演算星阶） |
| `weekly_divergent_stable_mode` | `False` | 低性能兼容模式 |
| `weekly_divergent_bonus_enable` | `False` | 领奖后是否饰品提取 |
| `weekly_divergent_timestamp` | `0` | 上次领到积分奖励的时间戳 |
| `divergent_station_priority_enable` | `False` | 是否启用自定义站点优先级 |
| `divergent_station_priority` | M7A 默认 dict（战斗/精英=1 …） | 站点优先级，数值越小越优先 |
| `divergent_station_disabled` | `[]` | 禁用站点列表 |
| `refresh_hour` | `4` | 每日/每周刷新小时 |
| `game_title_name` | `"崩坏：星穹铁道"` | 游戏窗口标题 |
| `notify_template` | M7A 同名键 | 通知文案 |

方法：`get_value(key, default=None)` / `set_value(key, value)` / `save_timestamp(key)`。
另有 `get_timestamp(key)`、`as_dict()` 方便我们自己的代码取用。

**持久化默认关闭**（纯内存，不落盘）。需要跨进程保留时间戳时设置
`SR_OD_M7A_CFG=<json 路径>`，之后 `set_value/save_timestamp` 会原子写回。

---

## 6. 输入实现

`SendInput`（不是 `mouse_event`）—— 星铁会吞掉 `mouse_event` 合成的点击
（本仓库 `workbench/游戏自动化-转视角与输入注入.md` 有实测记录）。
键盘走**扫描码**（`KEYEVENTF_SCANCODE`），鼠标走绝对坐标 + 虚拟桌面。

所有按下的键都记在 `_held_keys`，`auto.release_all_keys()` 与 `atexit` 会兜底释放，
避免「强杀进程 → W 键卡住 → 角色自己一直往前走」那类事故。

> ⚠️ DPI：绝对坐标按 `GetSystemMetrics(SM_*VIRTUALSCREEN)` 归一化。
> 宿主进程若**不是** Per-Monitor DPI Aware，高 DPI 缩放下点击坐标会偏。
> 这一点没法在本层单方面修（改宿主 DPI 感知会影响它的 GUI），
> 接入时请确认宿主已声明 DPI 感知。

---

## 7. OCR

接的是**本仓库自带的** OCR，不下载任何模型：

```
<repo>/src/onnxocr/                     （ONNXPaddleOcr）
<repo>/assets/models/onnx_ocr/ppocrv5/  （det.onnx / rec.onnx / cls.onnx / ppocrv5_dict.txt）
```

- 懒加载，首次调用约 0.3–0.8 s；结果转换成 M7A 的
  `[[box4points, (text, score)], ...]` 形状，`auto.ocr_result` 直接可用。
- `get_single_line_text(crop, blacklist, max_retries, retry_delay)` 语义同 M7A：
  返回第一条文本，`blacklist` 是「不允许等于」的字符串列表。
- 只跑 det + rec（`cls=False`），不做方向分类：截的是游戏正常朝上的 UI。
- `<repo>/src` 必须可 import（`paths.ensure_src_on_path()` 会幂等补一次）。
- 若 `onnxocr` 或模型缺失：`auto.ocr_result` 置空、写一条 `error` 日志、
  `get_single_line_text` 返回 `None`（**不会**假装识别成功）。缺口原因在
  `auto._ocr.last_error` 里。

---

## 8. `screen` 为什么是「故意失败」

`screen.change_to()` 会驱动 M7A 的 `screens.json` 界面状态机
（上百个界面的识别 + 点击路径搜索）。那套东西默认「自己从主界面点进差分宇宙」，
和我们工程的进入流程会打架：两边各点一次，画面就废了。

所以 `change_to()` **直接抛** `NotImplementedError`：

```
进游戏/进差分宇宙由我们自己的流程负责，勿调用 M7A 状态机
```

`wait_for_screen_change()` 是例外：它只是「等界面切过去」，返回 `True`（视为已在目标界面），
让业务代码继续。`get_current_screen()` 返回固定值（默认 `"unknown"`，
可用 `screen.set_current_screen()` 由我们自己的流程写）。

---

## 9. 已实现的 `find_type`

`image` / `image_threshold` / `text`（别名 `ocr`）/ `hsv` / `yolo` /
`yolo_with_multiple_targets` / `image_with_multiple_targets` / `image_count` /
`crop` / `min_distance_text`。

未知类型抛 `NotImplementedError` 并写明类型名。

---

## 10. 已知缺口（诚实清单）

1. **`screen.change_to` 不可用**（按需故意如此）。移植模块里
   `check_divergent_universe_score()` / `enter_divergent_universe()` 一类的入口会立刻抛错，
   需要由我们自己的进入流程替换。
2. **`Power.process_immersifier_only`** 未移植 → `weekly_divergent_bonus_enable`
   必须保持 `False`，否则领奖后会抛 `NotImplementedError`。
3. **`wait_for_weekly_reward()`** 未移植（依赖 M7A 界面状态机）。
4. **`Base.send_notification_with_screenshot` 只写日志**，不推送通知；
   需要接通知就给 `Base.notifier` 赋一个 `(message, level, screenshot)` 回调。
5. **cfg 未接本仓库配置系统**：默认纯内存，进程退出即丢。
   （M7A 的时间戳靠 `cfg.save_timestamp` 落盘；需要持久化时用 `SR_OD_M7A_CFG` 环境变量。）
6. **输入只做过静态/接口验证，未在真实游戏里验证**（本次验收按要求不启动游戏）。
   DPI 感知问题见第 6 节。
7. **模板匹配只有 1600 宽这一档的标定**。换分辨率时请先用
   `auto.last_match` 复标，必要时写进 `paths.CALIBRATED_SCALES`。
8. **`image_count` 在二值图上的 `TM_CCOEFF_NORMED` 天生不稳**（M7A 也是这样）。
   我们加了 `NaN/Inf -> -1` 的兜底，但阈值 0.8 的命中数仍需实测核对。

---

## 11. 验收记录（2026-11-22）

用 `D:\_GAME_miHoYo_StarRail_OneDragon\.venv\Scripts\python.exe`（3.11.12，
onnxruntime 1.18.0 + DmlExecutionProvider / cv2 4.10 / numpy 1.26.4）实测。
截图均为 1600×900。括号里是「冷启动/预热后」两种耗时。

- **import**：`from sr_od.app.div_uni.m7a_compat import auto, cfg, log, screen`
  通过（冷 256.7 ms / 热 13.5 ms）；`log` 是 `Logger` 实例。
- **`at_door_prompt.png`**
  - `door.png @0.9` → 命中 score **0.985409**，scale **0.817021**，
    box `(964,496)-(997,528)`（292.6 ms，5 尺度全屏扫描）；
  - `stage.png @0.9 crop=(33/1920,52/1080,68/1920,60/1080)` → 命中 score **0.973268**，
    box `(38,54)-(69,85)`（**1.6 ms**，裁剪后只有 57×50）；
  - `f.png @0.9` → 命中 score **0.955928**，box `(908,501)-(922,521)`（293.6 ms）；
  - YOLO `door @0.01` → 命中 `door` score **0.995117**，
    box `(466,-8)-(999,695)`（冷 800.2 ms 含会话初始化 716 ms / 热 **21.0 ms**）；
  - `get_single_line_text((0, 0.01, 0.25, 0.05))` → **`"4/13"`**
    （冷 598.8 ms 含 OCR 初始化 288 ms / 热 **59.5 ms**）；
    阶段行 `crop=(57/1920,15/1080,260/1920,27/1080)` → `"（4/13）第一位面-首"`。
- **`events_both.png`**：`yolo_with_multiple_targets @0.2` → **3 命中**（48.7 ms）：
  `door 0.970703`、`event 0.931152`、`event 0.645020` ⇒ 同一帧同时命中 door 与 event。
- **未命中语义**：`start.png @0.99` → `None`（327.4 ms，5 尺度全屏扫描）。
- **vendor 模块**：`from ...m7a_port.divergent_universe import DivergentUniverse`
  + 实例化通过（2.0 ms）。
- **画框核对**（`auto.last_match` / `auto.last_yolo` 直接绘制后目视）：
  `stage` 框套在左上「返回/阶段」图标、`f` 框套在 F 键提示、`door` 框套在
  「→ 随意门」交互图标、YOLO 框套在粉色门本体上；`events_both` 上
  door 框在粉色门、两个 event 框在两张事件卡上。


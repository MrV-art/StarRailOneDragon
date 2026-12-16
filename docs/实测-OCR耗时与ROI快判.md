# 实测：OCR 耗时 & ROI 快判（2026-12-16）

> 作者：「每个区域的特征点所处的范围提取出来作为 ROI，这样子是不是可以大幅优化速度了」
> 本文记实测数据与最终取舍。代码在 `runner._screen_kind_roi` / `_ocr_crop_rows`；
> 理论调研（级联 / foveation / 两阶段解析 / GUI 选择性感知）见本文 §4。

## 1. 实测环境与方法

- 帧：`debug/frames/20261216/` 的 4K（3840×2160）实机帧；比较时 `_obs_begin/_obs_end` 包住
  （与 `flow_step_once` 同口径的 P1 快照缓存）。
- 同一帧、同一进程里跑两遍：**ROI 版**（`_screen_kind` 先走 `_screen_kind_roi`）vs
  **旧版**（把 `_ocr_frame_norm` 换成 wrapper，使身份检查失败 ⇒ 跳过 ROI，走原全屏链）。
- OCR：`auto._ocr.recognize`（onnxocr / ppocrv5）。

## 2. 单块成本

| 调用 | 实测 | 备注 |
|---|---|---|
| 全屏 OCR（4K→1920）| **1.8~2.0s**（11 行）| P1 记的 4.16s 是峰值帧（行多时），不是常态 |
| 裁剪 pause（右下 0.30×0.08）| 0.21s | 1 行「暂离」|
| 裁剪 左上 0.36×0.14 | 0.33s | 1 行 |
| 阶段行裁剪（+2× 放大）| 0.27s | 1 行 |
| `_rec_kind`（每次 `_screen_kind` 返回都调）| 0.45~0.81s | 含抓帧状态上下文/录制（没在本次优化范围）|

## 3. ROI 版 vs 旧版（4K 实机帧，`_screen_kind(bgr=frame)`）

| 帧 | 界面 | ROI | 旧 |
|---|---|---|---|
| `0072_151120.jpg`（行走/门）| in_run | **1.39s** | 1.84s |
| `0047_150514.jpg`（选站）| station_select | 2.37s | 2.06s |
| `0028_145913.jpg`（惊世奇迹）| choice_page | 3.85s | 3.68s |
| `0029_150040.jpg`（选站）| station_select | 2.74s | 2.56s |
| `0074_151158.jpg`（大厅）| du_home | 2.43s | 2.54s |

**结论**：
- 只把「pause + 阶段行（in_run/adventure_exit）」做成快判：**in_run（主循环里绝大多数步）省 ~0.45s（约 25%）**；
  其它界面只多 0.2~0.4s（先跑两块 crop 再回落全屏）。
- **级联很多块反而更慢**：一度试过 9 个状态的快判级联（crop 坐标从实机帧 OCR 出来：敌方信息 (0.08,0.06)、
  选择祝福 (0.08,0.07)、选择惊世奇迹 (0.50,0.13)、选择下一站 (0.07)、选择一张站点卡 (0.50,0.25)、
  乐园漫记 (0.11,0.11)、星际和平指南 (0.08,0.04)、暂离 (0.70,0.83)、点击空白处关闭 (0.50,0.93)、
  提示 (0.50,0.38)/取消 (0.40,0.62)/确认 (0.61,0.62)、继续进度 (0.875,0.89)/结束并结算 (0.67,0.89)），
  实测 **event_panel 2.8→4.9s、item_desc 1.4→3.8s**（非快判界面要把 6~7 块 crop 跑完才回落全屏）
  ⇒ 撤回，只保留两块最便宜的。
- 所以「ROI 大幅提速」在我们这套 OCR 上**不是想象中那样**：每次 OCR 调用的固定开销（模型前处理/推理）
  不小，裁小了并不按面积成比例变快。真正的大头不在这里 —— 见 `_screen_kind` 之外，
  P1 记的 `_door_lock_state` 3.52s / `_in_battle_now` 5.96s / `_see_enemy` 2.96s（本轮没重测）。
- 附带改动：`_rec_kind` 里读阶段改成 `_stage_text_from_frame`（crop 0.27s），不再调 `_stage_text()`
  （它在非局内画面会回落全屏 OCR 1.5~4s）。

## 4. 理论（调研：为什么这条路「有」但「受我们 OCR 的限制」）

| 理论 | 要点 | 我们的情况 |
|---|---|---|
| 级联 / coarse-to-fine（Viola–Jones）| 便宜前级先筛，贵后级只兜小部分 | 单块 crop 0.2~0.3s ≪ 全屏 1.8s ✓，但前级数量要少 |
| foveation / active vision（[arXiv:2609.04088](https://ar5iv.labs.arxiv.org/html/2609.04088)）| 只对 ROI 高分辨率处理；96×96 foveal 只用 4.7% 算力保住 95.9% Top-1 | 思路对，但前提是模型能「只看小图就够」；我们是 OCR，固定开销大 |
| 两阶段解析（[MinerU2.5, ACL 2026](https://aclanthology.org/2026.acl-industry.3.pdf)；[PaddleOCR #14269](https://github.com/PaddlePaddle/PaddleOCR/discussions/14269)）| 先缩图检测版式，再按 box 原分辨率识别；高分辨率下**检测**最贵 | 我们 `_ocr_frame_norm` 就是全屏检测；要省就得把「检测」也换成模板/颜色（`_see_enemy_fast` 0.13s 是模板，不是 OCR）|
| GUI 选择性感知（[arXiv:2609.02309](https://export.arxiv.org/pdf/2609.02309)、ScreenSpot-Pro、MVP、OmniParser top-50）| 高分辨率 GUI 低效主要是「分配问题」：只把 ROI 送进模型；裁出来再放大还能提准确率 | 同方向；但我们的 ROI 只是「省 OCR 面积」，没改模型输入尺寸 |
| 早退风险控制（[IEEE 11698706](https://ieeexplore.ieee.org/document/11698706)）| 何时早退要校准，先跑最便宜的不总最优 | 我们的顺序按状态机优先级，不按概率；若要再压，可「按命中概率排 crop」|

## 5. 下一步（若还要继续压）

1. 重测 P1 里真正的大头（`_door_lock_state` / `_in_battle_now` / `_see_enemy`）——它们若仍是全省，那 ROI
   在 `_screen_kind` 上省的 0.45s 只是小头。
2. 把模板/颜色/几何判据（不调 OCR）当「前级筛选」：便宜到 ms 级，命中率高再上 OCR。
3. `_rec_kind` 的固定 0.45~0.8s：确认录制开关默认值（录 jpg 的话可考虑只在调试时开）。

---

## 实测 3（2026-12-16 17:35，作者「做」）：A/B/C 三处少算（判据不变）

| 改动 | 改前 | 改后 | 备注 |
|---|---|---|---|
| A `_door_lock_state` 删掉第二次 `_find_door_by_eyes` | 无门帧 **11.0~12.3s** | **6.28~6.55s** | 同帧同函数结果已知（`_by_eyes is None`）；有门帧不变（1.44~1.50s）|
| B `_in_battle_now` 全屏 OCR → HUD crop（0.55~1.0 × 0.75~1.0）| **3.38~5.83s** | **0.66s**（战斗帧）/ 0.59s（走路帧）| 仍能读到「我方行动中」(0.93,0.92)；`_ocr_frame_norm` 被替换时照旧全屏 |
| C `_stage_text_from_frame` 按帧身份缓存 | 0.22~0.48s/次 | 同帧第 2 次 **0.00s** | P1 同款；`_obs_invalidate()` 时作废 |

测试 `tests/test_perf_abc.py` 6 条（A 静态守卫 / B crop+HUD 并集+fallback 行为 / C 身份缓存+invalidate 清缓存）；
相关 40 passed（perf_abc / roi_cascade / battle_hud_anchor / battle_predicate_frames / passed_by_interaction / ui_flow_no_effect / obs_snapshot）。

**没动**：`_find_door_by_eyes` 内部（D，模板/锚点搜索 5.7s，风险高）；`_see_enemy` 本来就 0.62~0.68s。
残余大头：无门帧的 `_find_door_by_eyes`（5.7s）仍在 `_door_lock_state` 里，下一步若要再压得动它（D）。

---

## 实测 4（2026-12-16 18:05，作者 D2）：给锚点兜底也加半分辨率预扫

- 改前：`_find_door_by_eye_anchor` 在 4K 上 27 档 `matchTemplate` 全扫（实测 4.2~4.6s/帧）。
- 改后（和主判据 `_find_eyes_by_template` 同一套）：1/2 分辨率 27 档预扫（~0.84s）→ 候选档回 4K 精扫。
  * ★ 候选档**不能**取「预扫第一名 ±1」：`turn_move_only.png` 的真门眼档 idx13 预扫 0.756 排**第 3**
    （第一名 0.772 是小档误峰）→ ±1 会漏掉、斜视角回归直接丢门。
  * 改成「预扫分 ≥ max(0.45×0.85, 0.95×最高)」的近并列档（最多 6 档）后：pi_result 锚点 0.768、
    turn_move_only 锚点 0.688 —— **与改前逐位一致**。
- 实测（4K）：无门帧 0029/0074 `_find_door_by_eyes` 5.49/5.78 → **2.41/2.76s**；
  `_door_lock_state` 5.53/6.67 → **2.44/3.62s**；有门帧 0028/0072 不变 1.44/1.50s（主判据先命中）。
- 精度：5 个 r68 负例全部仍 None；4K 无门帧仍 None；斜视角两帧命中且分数不变。
- 备注（D1）：`_find_door_by_eyes` 的「预扫分 < 0.45×0.85 ⇒ 跳过锚点」门槛保留（空白画面能跳过；
  真实无门帧预扫有 0.74，门槛不会触发——2026-12-16 17:57 实测过，不是救世主）。
- 测试 `tests/test_perf_abc.py` +2（源码守卫不许退化回 4K 全扫/只看第一名；斜视角两帧锚点仍命中且分 ≥0.6）；
  相关 73 passed（perf_abc/door_anchor/battle_stuck/decision_smoke/door_state_memory/wealth_blind_walk）。

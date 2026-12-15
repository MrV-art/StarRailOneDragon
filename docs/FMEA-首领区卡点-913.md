# 失效分析：9/13 首领区卡点（2026-12-15 19:56–21:19 两轮连续跑）

## 0. 现象

- run7（19:00–20:01）与 run8（20:17–21:19）都停在 **`(9/13)第二位面-首领`**，合计约 1 小时 20 分钟没有推进。
- 帧证据：`debug/frames/20261215/0114_203756.jpg` 显示 **boss 还在**（`等级92 吞神子嗣`），
  `0106_201751.jpg` 显示角色正对着**锁着的门**（红锁图标）。→ 正确动作是"开怪打 boss"，不是找门。
- 实际行为：`门态=unknown + 无事件 ⇒ 盲走 6 步` → `_search_two_rounds()` → 卡住诊断
  （`IN_RUN/HUNTING_DOOR 卡了 164s`）→ `卡住已持续 241s ⇒ 强制重置位置` → 回到同一阶段 → 循环；
  另有一次 `等待战斗结束超时 420s`（20:37:41）。

## 1. 根因（4 个 bug）

| # | Bug | 证据 | 状态 |
|---|---|---|---|
| 1 | **清场标记落盘成字面量 `None`**：`_stage_key()` 读不到阶段行时返回 None，`_mark_area_cleared(_cleared_key_of(None))` → `"None"` 写进 `debug/state/cleared_area.txt`；之后任何一帧读空阶段行都会 `_cleared_key_of("None")=="None"` ⇒ 误判「已清场」⇒ 不开怪 | 2026-12-14 08:58:27 `cont3_od.log`：`清场标记已落盘：None`；2026-12-15 20:26:26 `本区域已清场（首领已击败）⇒ 直接找门`（boss 活着）；`_cleared_key_of(None)=='None'`、`_is_area_cleared(_cleared_key_of(None))==True`（实测） | ✅ 已修（`1690b437`） |
| 2 | **`_first_entry` 只看内存**：`_ENGAGE_TRIED_AREAS` 新进程是空集，而 `_load_engage_tried()` 磁盘里有；于是"已尝试开怪"的区重启后又被当首次进区 ⇒ 直走 3 秒（正对锁门，怪在背后）⇒ 判「本区无敌人」并**落盘**到 `runtime_state.json` 的 `engage_no_target_areas` ⇒ 10104 行 `_engage_area=False` ⇒ 永不再开怪 | run8 20:17:51 flow#1：`首次进本区：已盲走一轮（3.0s）仍未见到敌人 ⇒ 判定本区无敌人…`（帧 0106）| ✅ 已修 |
| 3 | **`no_target` 永久粘住**：一旦落盘，即使后来看见名牌 / `等级…` / Z 探针命中也不撤销 | 同 #2 | ✅ 已修（`_revoke_no_target`：看见敌人 / 等级行 / 闪名牌 ⇒ 撤销，内存+盘）|
| 4 | **`_wait_battle_end` 观测缺口**：`_approach_and_attack` 用**一帧** `STAGE_TEMPLATE` 没匹配上就判「已进入战斗」（1667 行），随后空等 420 秒；**等待期间不存帧**（20:30–20:37 `debug/` 无任何帧）⇒ 事后无法核对当时到底是什么界面 | 20:30:40 `阶段图标消失 ⇒ 已进入战斗（第 1 步）`；20:37:41 `等待战斗结束超时 420s`；20:30–20:37 无帧 | ⏳ 未修（待作者定）|
| 5 | **`_battle_step` "无敌人 ⇒ 本轮不走位"** 是死路：走过 boss 站门前（0104_195758），视野内没名牌 ⇒ 不转身不挪步，重复该句 | run7 19:59–20:01 连续 3 次 | ⏳ 未修（行为改动，待作者定）|

## 2. 修复（`1690b437`）

- `_cleared_key_of(None / "" / "None")` → `""`；`_is_area_cleared("")` 恒 False；
  `_mark_area_cleared("")` 拒绝写（warning）。
- `_first_entry = key not in (_ENGAGE_TRIED_AREAS | _load_engage_tried())`（与顺序守卫同口径）。
- `_revoke_no_target(key)`：`_battle_step` 进攻击前 + `_flow_step_once_raw` 战斗分支（本帧有 `等级`/`示死祸源`/
  `_see_enemy_fast()`）都调它；`_load_no_target_areas` 过滤毒值（""、"None"、`?`/`|` 开头）。
- 数据：`runtime_state.json` 的 `engage_no_target_areas` 已清；`cleared_area.txt` 的毒值文件已删。
- 回归：`tests/test_battle_stuck_fixes.py`（8 条）。

## 3. 残留 / 预防建议

- 在 `_wait_battle_end` 等待期间每 N 秒存一帧 + 记一行日志；「已进战」判据改两帧确认（Bug 4）。
- "无敌人不走位"加转身/搜索，或放宽 `max_walk`（Bug 5，行为改动）。
- 教训：**持久化状态里的 key 必须校验**（None / "" / 字面量 "None" 都会变成"永久粘住"的误判）；
  两个"已尝试"集合的读取口径必须一致（内存 vs 盘）。

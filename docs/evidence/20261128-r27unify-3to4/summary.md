# 证据：3/13 → 4/13 过区成功（移植版自己完成）

- 运行：`debug/sessions/20261128-082808-r27unify`（47 帧 / 1 fps）
- 结论：**EXPECT_MET，用时 46 秒**，阶段 `(3/13)第一位面-奖励` → `(4/13)第一位面-首领`
- 决策统计：`{'dispatch': 1, 'steer': 2, 'press_f': 2}`（无盲扫、无空转）

## 关键帧

| 文件 | 帧 | 说明 |
|---|---|---|
| `01_entry_3of13.jpg` | 000003 | 进局：阶段 (3/13) 奖励 |
| `02_door_detected.jpg` | 000010 | 看到门候选 cx=907 101x141 |
| `03_f_prompt.jpg` | 000014 | F 提示出现（随意门） |
| `04_f_result.jpg` | 000016 | 按 F 后门消失（交互生效） |
| `05_stage_4of13.jpg` | 000046 | 阶段变为 (4/13) 首领 |

## 时刻 → 动作（日志时间轴，fps=1 故帧号≈秒数）

| 时刻 | 帧 | 类型 | 内容 |
|---|---|---|---|
| +3.5s | 帧≈00003 | `dispatch` | {'station': '奖励', 'handler': 'event', 'cur': '3', 'total': '13', 'rel': 3.5} |
| +4.0s | 帧≈00003 | `steer` | {'phase': 'start', 'max_seconds': 14.0, 'rel': 4.047} |
| +14.6s | 帧≈00014 | `press_f` | {'phase': 'press', 'label': '随意门', 'rel': 14.625} |
| +16.2s | 帧≈00016 | `press_f` | {'phase': 'result', 'label': '随意门', 'outcome': 'vanished', 'rel': 16.203} |
| +16.2s | 帧≈00016 | `steer` | {'result': 'pressed_f', 'turns': 2, 'walks': 2, 'rel': 16.203} |
| +46.2s | 帧≈00046 | state | 阶段 `(4/13)第一位面-首领` |

## 对应代码

- `_steer_until_f`：闭环绕向（偏差→按比例转视角→小步走→重测）
- `_any_door_box`：门检测链（视觉→颜色→门框）
- `_interact_candidates`：候选合并 event∪door
- `_handle_event_ui` / `_find_text_pos("确定")`：事件页按 OCR 文字点按钮

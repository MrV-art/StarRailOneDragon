# Agent 入口（2026-12-15 作者要求）

> 背景：被顶下线弹窗（实机 22:58）—— 脚本里**有**这套状态机，但 Agent 只能自己拼
> python 调函数；而且 `ensure_in_run()` 当时**没有生产调用方**。
> 现在：`tools/dbg/agent.py` 一条命令一个动作，Agent 可以直接用。

## 命令

```powershell
& .venv\Scripts\python.exe tools\dbg\agent.py status [--shot]   # 看当前界面（只读，--shot 存一帧）
& .venv\Scripts\python.exe tools\dbg\agent.py enter             # 回到局内（含 kicked/login 恢复链）
& .venv\Scripts\python.exe tools\dbg\agent.py leave             # 回主世界（表驱动，保留进度）
& .venv\Scripts\python.exe tools\dbg\agent.py settle            # 结束并结算（**会结算掉这局**）
```

单步仍然是 `tools\dbg\step.py`（唯一入口 `runner.STEP_ENTRY`）；连续跑是
`tools\dbg\run_continuous.py`。`agent.py` **不含 step**，也不会自己发输入。

## status 输出（字段）

```
screen_kind = 'kicked'          ← runner._screen_kind()（我们唯一的界面判定）
ui_flow_state = 'in_run'         ← ui_flow.detect_state()（状态机判据，注意可能被 is_in_run 短路）
stage = '(9/13)第二位面-首领'     ← runner._stage_label()
in_run = False                   ← screen.is_in_run()
shot = debug/shots/agent_235959.png (3840x2160)
```

## 规矩（硬，`tests/test_agent_entry.py` 会查）

- 只调用既有唯一实现：`ensure_ready` / `ensure_in_run` / `leave_to_world_via_zzz` /
  `settle_current_run` / `_screen_kind` / `detect_state` / `_stage_label` / `_frame_grab`；
- **不写自己的判定、不写坐标、不发任何输入**（不许出现 `_send_*` / `click_element` / `press_key` …）；
- 命令都是薄壳；要改行为请改被调用的那个唯一实现，别在这里加逻辑。

## 被顶下线 → 回局内的恢复链（2026-12-15 接回）

```
ensure_ready(ctl)             # 入口
  ├─ screen.is_in_run() True ⇒ 已在局内
  ├─ _screen_kind() in (kicked, login)
  │     ⇒ ensure_in_run(max_rounds=3)   # _reset_position_closed 往返：
  │         kicked → 点「确认」→ login → 点进入 → … → in_run
  └─ 其它界面 ⇒ entry.navigate_to_mode_select()（原路径）
entry.navigate_to_mode_select() 开头同样：_screen_kind() in (kicked, login) ⇒ 先 ensure_in_run()
entry._normalize_to_world()     见 kicked ⇒ **不再按 ESC**，返回 False 交回
```

实机证据：2026-12-15 22:58 被顶下线弹窗，`_screen_kind()` = `kicked`（`账号已经在其它设备登录，
此设备账号被强制下线` + `确认`），而 OneDragon 的 `screen.current_screen()` = `unknown`
⇒ 旧路径连按 6 次 ESC 退不出去。

## 待办（相关）

`docs/待办.md`：**两套界面判定共存** —— `screen.current_screen()`（OneDragon）与
`runner._screen_kind()`（我们）并存且互不知情，作者要求日后完全解决。

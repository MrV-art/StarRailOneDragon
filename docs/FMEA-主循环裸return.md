# 失效分析：主循环里一个裸 `return` 让连续跑自己结束了（2026-12-15）

作者问：「还是失效分析一下，这个 bug 怎么来的」。

## 1. 现象（2026-12-15 17:04–17:15 连续跑）

```
17:04:13  进入自研主循环 … 上限 60 分钟
17:04–17:15  1/13 战斗 → 走门 → 2/13 事件 → 事件页翻页/选项/奖励
17:15:39  事件页已处理完（阶段行恢复），共 4 次点击
17:15:40  [连续] 结束 ok=None 阶段=2/13·事件     ← 只跑了 11 分钟，自己退出了
```

没有异常、没有报错；`ok` 是 **None**（不是 True/False）。

## 2. 根因链（5-Why）

| # | 为什么 | 证据 |
|---|---|---|
| 1 | 为什么退出了？ | `_our_loop` 里「①.7 事件分页界面」分支最后一行是**裸 `return`**（应 `continue`）→ 函数返回 **None** → `run_continuous` 的 `ok = ` 拿到 None → 判失败结束 |
| 2 | 为什么是 `return`？ | 2026-11-28 的 `d3856717`「修 continue-not-in-loop 语法错误（**3 处改为 return**）」把 3 个 `continue` **一起**换成了 `return` |
| 3 | 为什么当时会错？ | 上一条提交在 `_our_battle_stage` 里写了 `continue`（那**不是循环**）⇒ 编译报 `'continue' not properly in loop`（复现：`git show d3856717~1` 的 runner.py 编译失败于 **L2980**）。修的时候**没有逐处判断是否在循环里**：2 处在 `_our_battle_stage` 改成 return 是对的；第 3 处在 `_our_loop` 的 `while` 内，`continue` 本来就是合法的（同文件 L4819 的 `continue` 也是合法的，没被改）|
| 4 | 为什么没被测出来？ | ① 事件页 gate 自 2026-11-26 `03f235fb` 引入后，**没有任何单测/仿真走过这条分支**（`tests` 里提到 `_our_loop` 的只有 2 条静态字符串断言）；② `return None` 不报错，`run_continuous` 只打印 `ok=None`（`return 0 if ok else 1`），**没人在意** |
| 5 | 为什么现在才暴露？ | 该 gate 的前提是 `not _stage_text() and _is_event_page()`（**事件页阶段行消失**）。历史日志里这条日志（`检测到「模拟宇宙 · 事件」页 ⇒ 翻页处理`）**只出现过这一次**（今天 `cont_mask6.log`）；以前事件页走的是 `_flow_step_once_raw`（L9884 的 `_handle_event_ui`）那条，没走到 ①.7 |

## 3. 关键时间线

| 时间 | 事件 |
|---|---|
| 2026-11-26 20:44 | `03f235fb` 事件分页自动翻完；①.7 gate 加入 `_our_loop`（`continue`，**合法**）|
| 2026-11-28 | `c30f9f0c`/`8036ac47` 往 `_our_battle_stage`（**非循环**）加了 `continue` ⇒ 语法错误（L2980）|
| 2026-11-28 22:28 | `d3856717` 把 3 处 `continue` **全改成 `return`** —— 其中 `_our_loop` L4830 那处本来合法 ⇒ **埋下 bug**（提交语:「编译通过、回归全绿」）|
| 2026-12-15 17:15 | 第一次真正走到 ①.7 ⇒ `_our_loop` 返回 None ⇒ 连续跑 11 分钟后静默结束 |

## 4. FMEA

| 失效模式 | 影响 | S | O | D | RPN |
|---|---|---|---|---|---|
| 主循环事件页分支裸 `return` | 连续跑 11 分钟后静默结束；**没误动作**，但整轮白跑 + 没有告警 | 7 | 3 | 10 | **210** |
| 同类：循环里的 `continue` 被改成 `return` | 同上 | 6 | 5 | 10 | 300 |
| `run_continuous` 拿 `ok=None` 只打一行 | 无人发现 | 5 | 6 | 9 | 270 |

## 5. 预防（机械闸门优先）

1. **闸门 ㊲「循环体内不许裸 return」**：AST 扫每个 `while`/`for` 循环体里的 `ast.Return`，
   `return` 必须**带值**（`return bool(...)` / `return True` 允许；**裸 `return` → 红**）。
   实测当前 `_our_loop` 的 while 内只有 2 条 return：L9203 `bool(self.result)`（合法）、
   L9247 裸 return（就是这次这个 bug）。
2. **`run_continuous` 加判断**：`ok is None` ⇒ 明确打印 `主循环返回 None（是不是循环里有裸 return？）`
   并在退出码上区分（现在 `0 if ok else 1` 把 None 当失败，看不出来是退出还是失败）。
3. **事件页 gate 的回归**：仿真里把状态拨到「事件页」→ 走一步 `_our_loop` → 断言**没退出**
   （继续循环）。
4. **纪律（写进 `docs/工作规矩.md`）**：批量替换控制流语句（`continue`↔`return`）必须**逐处确认**所在循环，
   不许 grep+replace 一把梭；提交信息里要列出每一处改动的控制流依据。
5. 当晚 `d3856717` 修的语法错误本身说明：**没有在提交前编译**（`py_compile`）。pre-commit 已有语法+ruff 闸门，
   但现在看那次是"改完编译通过就提交"——语法闸门是**之后才有**的；保留它即可。

---

## 6. 落实状态（2026-12-15 晚）

| 措施 | 状态 |
|---|---|
| 修 L9247 `return` → `continue` | ✅ |
| 闸门 ㊲ `loop_bare_return_gate.py`（bool 函数的循环体里不许裸 return）| ✅ 已进 pre-commit；实测 0 处 |
| `run_continuous`：`ok is None` ⇒ 告警 + 退出码 4 | ✅ |
| 回归 `tests/test_loop_bare_return.py`（4 条）| ✅ |
| `docs/工作规矩.md` 加「批量改控制流必须逐处确认」| ✅ |

> 注意：事件页 gate 的**动态**回归（仿真里真的走一步 `_our_loop`）还没做——
> 现在是静态断言（该分支必须 `continue`）+ 闸门 ㊲。要做动态的得在仿真里把
> `_stage_text()/` 事件页判据都打桩，成本较高，留作后续。
- 2026-12-16 G4-1：那条 ①.7 事件页 gate 已**删除**（事件页改由 `_flow_step_once_raw` 的 `event_panel` 分支处理；无阶段行也分发单步）。
  裸 return 的口径（AST ㊲ / `test_loop_bare_return.py`）保留。

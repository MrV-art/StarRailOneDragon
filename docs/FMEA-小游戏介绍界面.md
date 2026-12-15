# 失效分析：小游戏介绍界面挡住「模拟宇宙」退出（2026-12-15 04:06 / 06:12）

作者报的一条龙失败原因：
> 开启小游戏后弹出来这个小游戏介绍界面，点旁边空白关掉，加入状态机吧

## 1. 现场

* 一条龙当天两次（04:05 启动 / 05:43 启动）都在 **30 分钟超时（1800s）** 后被杀。
* `onedragon_daily.log` 在这两次里刷同一条：

```
指令[ 模拟宇宙 结束并结算 ] 节点 打开菜单 -> 点击结算 返回状态 返回菜单
指令[ 模拟宇宙 结束并结算 ] 节点 点击结算 -> 打开菜单 返回状态 成功
（… 04:06–04:13、06:12–06:13 不停循环）
```

* 游戏当时在 `(2/13) 第一位面-冒险`，屏幕上是「**抓扑满挑战**」小游戏介绍面板，
  底部写着「**点击空白处关闭**」（作者的电话截图 09:16 / 2560×1152 可证）。

## 2. 为什么会卡（代码链）

1. `自动宇宙` 抛异常 → `自动宇宙发生异常` → `异常退出` → `SimUniExit`。
2. `SimUniExit.check_screen` 调：

```python
state = sim_uni_screen_state.get_sim_uni_screen_state(
    self.ctx, screen, in_world=True, battle=True, battle_fail=True)
```

  **没传 `empty_to_close=True`**；
3. `get_sim_uni_screen_state` 里顺序是 `in_world` 在前、`empty_to_close` 在后 —— 而这块介绍面板
   **是盖在大世界 HUD 之上的**（`is_normal_in_world` 仍可能为 True）⇒ 被认成「大世界」。
4. `check_screen` 只要不是"大世界"，就会 `round_success` → 进 `打开菜单`（ESC）→ `点击结算`
   →（找不到按钮）`返回菜单` → 又 `打开菜单` … **无限循环**。

（实测用 4K 归一化截图验证：`get_sim_uni_screen_state(..., empty_to_close=True)` = 「点击空白处关闭」；
旧调用 = 「战斗」/ 落在错误分支。）

## 3. 修法（已落）

1. `sim_uni_screen_state.get_sim_uni_screen_state`：`empty_to_close` 判到 `in_world` **之前**；
2. `SimUniExit.check_screen` 传 `empty_to_close=True`；新增分支：

```python
elif state == EMPTY_TO_CLOSE:
    _blank_area = sim_uni_screen_state.get_empty_to_close_area(self.ctx, screen)
    self.round_by_click_area('模拟宇宙', _blank_area or '点击空白处关闭2')
    return self.round_wait(wait=1)
```

3. `SimUniEnterFight` 的 `EMPTY_TO_CLOSE` 分支同样改成"点命中的那个区域"。

## 4. 第二个坑：「点空白处」点错了框

`模拟宇宙` 里有两个「点击空白处关闭」区域：

| 区域 | rect(1920 标准) | 中心 | 本图 OCR |
|---|---|---|---|
| `点击空白处关闭` | (876,878)-(1048,1026) | (962,952) | ❌ 不命中 |
| `点击空白处关闭2` | (848,720)-(1065,857) | (956,788) | ✅ 命中（文字就在框里）|

`is_empty_to_close` 是「两个任一命中」—— 这图命中的是 **2**；
但旧点击写死点 **1** 的**中心**（`round_by_click_area` 点 rect 中心，不是文字）⇒
落在文字**下面**（作者看到的是"点黑条/人物"）。

修：新增 `get_empty_to_close_area(ctx, screen)` 返回命中的那个名字，**点击用它的返回值**。

## 5. 第三个坑（同一天）：4K 屏被抓成 1080p

我诊断时写 `ImageGrab.grab(bbox=(0,0,1920,1080))`（屏幕 3840×2160）⇒ 抓到左上 1/4，
于是误判"面板放大/没有提示字"。详见 `docs/FMEA-截图分辨率.md`。
**这行字一直在**（4K 帧里在底部中央）。

## 6. 测试

`tests/test_sim_uni_minigame_intro.py`：

* `is_empty_to_close(fixture_1080)` == True
* `get_empty_to_close_area(fixture_1080)` == `点击空白处关闭2`
* `get_sim_uni_screen_state(..., empty_to_close=True)` == 「点击空白处关闭」
  （不传时 == 「战斗」—— 证明旧调用落入了错误分支）
* 代码里 `EMPTY_TO_CLOSE` 分支必须用 `get_empty_to_close_area`（不许写死第一个）

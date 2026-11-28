# 差分宇宙：M7A 代码系统解读（2026-11-28）

> 目的：**先读懂整份实现，再谈移植**。本文按"M7A 源码行号"逐块解读，最后附
> 「我们移植版的差异清单」——那份清单就是我们所有踩坑的根因。
>
> 源码位置（本机）：
> `D:\_GAME_miHoYo_StarRail_March7thAssistant`
> - 任务层：`tasks\weekly\divergent_universe.py`（1834 行）
> - 世界内引擎：`3rdparty\Auto_Simulated_Universe\diver.py`（1359 行）
> - 工具层：`3rdparty\Auto_Simulated_Universe\utils\diver\utils.py`（1677 行）
> - OCR：`...\utils\diver\ocr.py`（约 300 行）

---

## 1. 架构：两层 + 一个工具层

```
┌──────────────────────────── 任务层（Unity 界面流）────────────────────────────┐
│ tasks/weekly/divergent_universe.py                                            │
│  loop() ──► check_stage() ──► process_battle_stage / process_event_stage …    │
│   ▲              │                                                            │
│   │              └─ 读左上角阶段行「（4/13）第一位面-首领」→ 决定处理器        │
│   └── 每 4 秒一轮；另有 check_title / check_auto_battle / check_click_close …  │
└───────────────────────────────────┬───────────────────────────────────────────┘
                                    │ 局内（3D 世界）由下面这层负责
┌───────────────────────────────────▼───────────────────────────────────────────┐
│ 世界内引擎 3rdparty/Auto_Simulated_Universe/diver.py                          │
│  DivergentUniverse(UniverseUtils)                                            │
│   area()  ← 读左上角「区域类型」→ 按类型分支（战斗/事件/奖励/财富/位面…）      │
│   portal_opening_days()  ← 过区主流程（战术退出 + 找标签 + 直走 + 按 F）       │
└───────────────────────────────────┬───────────────────────────────────────────┘
                                    │ 全部原语
┌───────────────────────────────────▼───────────────────────────────────────────┐
│ 工具层 utils/diver/utils.py  UniverseUtils                                    │
│  get_screen / check(模板匹配) / check_f(F提示) / mouse_move(转视角)           │
│  get_local(裁剪，**坐标从右下角量**) / 小地图导航(get_bw_map/get_loc/…)        │
└───────────────────────────────────────────────────────────────────────────────┘
```

**关键认知**：M7A 把「界面流」和「世界流」彻底分开。界面流只读**左上角一行文字**；
世界流只读**左上角的"区域类型"两个字**和**几个 20×20 的模板**。两者互不依赖。

---

## 2. 任务层：主循环与调度

### 2.1 主循环 `loop()`（236~280）

```python
while True:
    if 超时(120min): return False
    if (check_stage() or check_title() or check_auto_battle()
        or check_click_close() or check_click_return()):
        continue
    elif end_loop: … 记录次数、回首页 …
    time.sleep(4)          # ★ 每轮之间睡 4 秒
```

**要点**：主循环本身极短，全部逻辑塞进 5 个"检查器"里，任一命中就 `continue`。
`check_stage()` 是唯一关心"当前是第几个区域"的函数。

### 2.2 阶段识别 `check_stage()`（282~418）

1. 先用模板 `stage.png` 确认"阶段行在不在"（在=局内，不在=面板/加载中）；
2. 若 `show.png` 命中 ⇒ 按 `alt` 展开右侧信息面板（拿区域详情），再收起；
3. 读阶段行裁剪区 `(57,15,260,27)/1920×1080`，用正则解析：
   ```
   [（(](\d+)/(13|17|20)[)）]第([一二三])位面(?:[-—－](.+))?
   ```
4. **OCR 纠错**（很重要）：
   - 总数 13 时，按 `current` 反推位面（1-4 一、5-9 二、10-13 三），防止"第二位面"被读成"第三位面"；
   - 区域名做 `normalize_station()`：只要含关键词（战斗/精英/事件/…）的字就归一到关键词；
   - 若区域=未知且关卡号没变 ⇒ **沿用上一阶段区域**；再未知 ⇒ 重试 3 次（每次 1 秒）。
5. 阶段串变化 → 按区域分派：

| 区域 | 任务层处理器 | 说明 |
|---|---|---|
| 首领 / 战斗 / 精英 / 转化 | `process_battle_stage()` | 走 3 秒找敌对目标 → F → 平 A ×5 |
| 空白 / 休整 / 商店 / 财富 | 点鼠标 + 等弹窗 + `press('w', 2)` → `process_battle_stage_finish()` | 这些区域"直接走过去" |
| 事件 / 异常 / 奖励 / 铸造 | `process_event_stage()` | YOLO 事件框 + 对齐 + 交互 |
| 冒险（及其他） | 关教学弹窗 → `process_leave()` | 不支持，主动离开 |

6. `stage_finish=True` 但区域没变 ⇒ 判定"区域类型显示 bug"（财猫面具·破 / 火箭喷射信标会触发）
   ⇒ `process_re_enter()` 重置位置，并清空 `current_stage` 防止反复重进。

### 2.3 战场 `process_battle_stage()`（692~766）

```python
for _ in range(3):
    press_key_down('w'); 0.2s; press_key_down('shift')
    最多等 3 秒：若 enemy.png(0.9) 命中 ⇒ "检测到敌对目标" break
    0.8s 后松键
    若 base/F.png 命中（F 提示在 (998,473)）⇒ 按 f（是事件/门，不是怪）
    否则：press_mouse() ×5（每次 0.5s），若阶段行消失 ⇒ 进战成功
    若还在 ⇒ press('s') 退一步，再 press_mouse() ×5（再试）
    三次都失败 ⇒ process_stage = True（交给 process_battle_stage_finish）
```

**要点**：任务层的开怪判据是 **`enemy.png` 顶部敌人名牌**（0.9 阈值）；
F 提示优先于平 A（说明那里是交互物而不是怪）。

---

## 3. 世界内引擎：`area()` 全分支（diver.py 873~1172）

`area()` 是**世界流的唯一入口**，每轮由 `route()/loop()` 调用：

### 3.1 公共前置（873~976）

```python
area_now = get_now_area()            # OCR 左上角「XX 区域」
sleep 0.5; 再读一次，若变化或 None ⇒ return 0（界面在切）
if event_num == -1: 战术退出; return 1
若 休整/商店/空白/奇遇 ⇒ position_reloaded=max(1,…)（**不战术退出**）→ portal_opening_days
解析位面号（'113' 在 area_text 里 ⇒ floor=1）→ floor 变化时 init_floor / 5,10 层歇 3 秒
若 not state_inited：判断队伍(大黑塔/白厄/黄泉/远程) → 按数字键切换站场角色
check('divergent/arrow') 命中 ⇒ alt+点击(413,79)（打开/关闭某面板）
check_dead()                        # 死了点「快速回复」
若 portal_cnt > 1 ⇒ 战术退出（全局暂离次数上限 2）
```

### 3.2 类型分支

| `area_now` | 动作（行号） |
|---|---|
| **事件/奖励/遭遇/异常/铸造**（979~1058） | ① 有大黑塔先按秘技；② `state_inited` 时：**边走边找汉字**（`get_text_position()`，最多 20 次×0.2s，累计 0.6s 才停），确认事件个数；③ `align_event('d', …)` 对齐；④ `event_num = len-1`；⑤ 之后逐个事件：`press('a',1.3)` + 看 F + 处理，`event_num--`；⑥ 全处理完 → `portal_opening_days('事件房间处理事件完毕')` |
| **战斗/精英/转化/首领**（1107~1152） | 见 §4（Z 模板 + 平 A） |
| **财富**（1154~1161） | `forward_until(['战利品','药箱'], 3s)` → 命中就点击；否则直接过区 |
| **位面**（1163~1167） | 找不到东西 ⇒ 点一下 + 战术退出（不打冒险） |
| 其他（1168） | `press('F4')`（异常兜底） |

---

## 4. 开怪：**不识别怪物**（1107~1152）

```python
elif area_now in ['战斗','精英','转化','首领']:
    if 首领 and floor==13 and state_inited:  # 全部打完
        close_and_exit(); end_of_uni(); return 1
    if 大黑塔 and allow_e and 未生效: skill()      # 先按 E

    if not state_inited:
        keyDown('w'); 0.2s; keyDown('shift')
        while 3秒:
            get_screen()
            if check("divergent/z", 0.5771, 0.9546, mask="mask_z", 0.96): break
        sleep(1.5)                     # ★ 精英(画板孔雀)感应距离远，再贴近
        keyUp('w'); keyUp('shift')
        黄泉: skill(1)×4 + press('w') + 1.5s
        白厄: skill(1)×4 + 1.5s
        否则: pyautogui.click(); 1s; pyautogui.click()   # ★ 左键平 A 两次
        state_inited = True
    else:
        press('w', 0.25); portal_opening_days('战斗房间'); return
```

**结论**：怪物种类多根本不是问题——它只判断**底部中央的「Z」键提示**（`pressing z` 类 UI），
出现就"再走 1.5 秒 + 左键点两下"。**它从不识别怪物本体、属性、血量。**

涉及模板：
| 模板 | 尺寸 | 含义 |
|---|---|---|
| `imgs/divergent/z.jpg` + `mask_z.jpg` | 20×24 / 310×40 | 底部「Z」提示（=可以开战/可交互） |
| `imgs/divergent/sile.jpg` | 135×41 | 死亡后「快速回复」按钮 |
| `imgs/divergent/arrow.jpg` | 18×26 | 区域指引箭头 |

---

## 5. 过区：`portal_opening_days()`（501~611）+ 战术退出

### 5.1 战术退出（308~334 `close_and_exit`）

```python
close_and_exit(to_exit=False)   # ESC → 暂离 → 不结束对局；角色会**面向出口**
position_reloaded += 1
```

**每次进入一个新区域的第一次调用，它就立刻"战术退出"一次**（`position_reloaded==0` 分支），
目的就是让角色面向出口 —— 它自己注释写得很直白：
「通过暂离重进来重置角色站位，使角色面向下一层入口（懒得用 yolo 训练随意门的位置了）」。

### 5.2 主流程（565~611）

```python
while time.time()-tm < 5 + 2*(portal['score'] != 0):
    if aimed == 0:
        if portal['score'] == 0: portal = find_portal()      # 没标签就找标签
    else:
        # 有标签 ⇒ 朝该类型走；没标签 ⇒ 只认「随意门/结束/退出」
        if forward_until([portal['type']] if score else ['随意门','结束','退出'],
                         timeout=10, moving=moving):
            enter_next_room(); init_floor(); return           # ★ 成功过区
        else:
            keyUp('w'); moving=0
            press('d', 0.6)                                   # 右移一点
            portal_opening_days(name, aimed=0, static=1, deep+1)   # ★ 递归重试
            return
    if portal['score'] and not aimed:
        … aim_portal(portal) …（偏差>50px 就转，最多 10 次）
    elif portal['score'] == 0:
        if not moving: keyDown('w'); moving = 1               # ★ 没标签就直接往前走
```

### 5.3 找标签 `find_portal()`（388~416）

```python
text = ts.find_with_box([0, 1920, 0, 540], forward=1, mode=2)   # ★ 只 OCR 上半屏
prefer = {'奖励':3,'事件':3,'战斗':2,'遭遇':2,'商店':1,'财富':1}
prefer.update({'首领':4,'休整':4})
for i in text:
    if ('区' in raw or '域' in raw) and (box[0] > 400 or box[2] > 60):
        type = get_text_type(raw, prefer)
        若含「冒险」⇒ nums += 1（只计数）
        否则 score = prefer[type] + 10*(type==desired)
portal_bias = (box[0]+box[1])//2 - 950     # 框中心 - 屏幕中心
```

**要点**：box 约定是 `[x1, x2, y1, y2]`（不是 xyxy）；判定条件是文本含「区/域」。

### 5.4 直走 `forward_until()`（442~500）

```python
if not moving: keyDown('w')
while 未超时:
    get_screen()
    if check_f(check_text=0) is not None:      # ★ 不看文字，任何 F 提示都算
        keyUp('w')
        if chaos: …（混沌/战利品特判）
        if check_f(text_list) is not None:     # 命中目标文字
            press('f'); press('s',0.2); press('f'); sleep(1); return 1
        if check_f(['战利品','调试台','排排乐']):   # 特殊交互物
            战利品 ⇒ 按 f；否则「脱离卡死」：d 0.2s → w 0.5s → a 0.2s
        tm += 0.7; keyDown('w'); sleep(0.5)
keyUp('w'); return 0
```

**这是过区的核心动作**：一直走，任何 F 提示都尝试按一次；遇到"战利品/调试台"做特殊处理；
走不动就用 `d→w→a` 抖动脱困。

---

## 6. 事件处理

### 6.1 事件计数（982~1036）

```python
# 边走边找"汉字"（不是找事件框！）
win32api.mouse_event(MOUSEEVENTF_MOVE, 0, -100)      # 视角抬高一点
for i in range(20):
    get_screen(); keyUp('w')
    if get_text_position():                          # 屏幕中部出现文字
        sleep(0.5); get_screen()
        total_events = get_text_position(clean=1)
        if total_events[0][0] < 1600:                # 排除右侧状态效果文字
            计步 found += 0.2，> 0.6 即停
    keyDown('w'); sleep(0.2)
keyUp('w')
if total_events is None:      # 一个都识别不到 ⇒ 给一次战术退出重试
    close_and_exit(to_exit=False); retry_event = 1; return 1
align_event('d', event_text=total_events[-1][0], click=1)
event_num = len(total_events) - 1
```

### 6.2 多事件逐个处理（1038~1057）

```python
keys.fff = 1                     # 开"自动按 F"线程（KeyController）
press('a', 1.3); sleep(0.4); keys.fff = 0
get_screen()
if get_now_area() is not None:
    press('w', 0.3); sleep(0.6); get_screen()
    if check_f(check_text=0): press('f')
    else: press('s',0.5); align_event('d')
event_num -= 1
```

**要点**：它用 `keys.fff` 这个"自动连按 F"的线程来处理连续事件交互，
而不是逐个识别事件框再点击。

---

## 7. 其余关键机制

| 机制 | 函数 | 做法 |
|---|---|---|
| 死亡检测 | `check_dead()`（867） | `check('divergent/sile', 0.5010, 0.7519, 0.96)` 命中 ⇒ 点「快速回复」 |
| 秘技 | `skill()`（854） | 按 `e`，可选连按 |
| 一局结束 | `end_of_uni()`（1227） | 结算界面点一圈，回首页 |
| 祝福选择 | `bless()`（1196）、`bless_score`（1180） | 读三个卡面文字 → 按 `actions/bless.csv` 的偏好打分 → 点最高分 |
| 小地图导航 | `take_fine_minimap` / `get_bw_map` / `get_loc` / `move_to_interac` | 多帧取交集去掉角色箭头 → 黑白地图 → 匹配定位 → 逐点移动（**只在需要精确路径时用**） |
| 卡住兜底 | `nof()` / `keep_move()` / `move_to_interac()` | 见 §5.4 的 d→w→a 抖动 |

**关于 `get_local(x, y, size)` 的坐标约定**（很多坑都在这）：

```python
bx = self.xx - int(x * self.xx)      # 从**右下角**往左上量
by = self.yy - int(y * self.yy)
```

所以 `get_local(0.9333, 0.8657, …)` 指的是**左上角附近**（小地图），不是右下角。

---

## 8. 我们的移植版 vs M7A：差异清单

| 环节 | M7A | 我们的移植版 | 差异性质 |
|---|---|---|---|
| 界面流（站点/祝福/事件页/面具…） | `tasks/weekly/divergent_universe.py` | `m7a_port/divergent_universe.py` **原码移植**（86.8 KB ≈ 85.9 KB） | ✅ 一致 |
| 世界内导航 | `3rdparty/Auto_Simulated_Universe/*`（**约 130 KB**） | 先由我**重写** `runner.py`（134 KB），2026-11-28 才补上 `asud/` 原码包 | ⚠️ 曾长期缺失 |
| 开怪判据 | **底部「Z」模板**（`divergent/z`）+ 左键×2 | `enemy.png` **顶部名牌** + `_approach_and_attack` | ❌ 看错位置 → "看不到敌人" |
| 过区 | 战术退出 + `find_portal` + `forward_until` | 找粉门（颜色/YOLO）+ 闭环绕向 + 直走 | ⚠️ 能力更强但判据不同 |
| 事件计数 | 屏幕中部**汉字**检测（`get_text_position`） | YOLO 事件框（`detect_events`） | ❌ 该类区域 event 恒空（模型输出 door 类） |
| 转视角 | `mouse_move(x)`：`dx = 16.5*x*multi*scale` → `mouse_event` | SendInput 相对位移，标定 40 px/° | ⚠️ 增益不同（需重标定） |
| 截图 | `pyautogui.screenshot()` + BitBlt | OneDragon 归一化 1920×1080 | ✅ 已验证 2.000 线性 |
| 模板资产 | 1080p 原生截图切的 | 同一批模板用在 4K 降采样帧上 | ❌ 阈值退化（`enemy.png` 0.876<0.9） |
| 坐标常量 | 小数坐标**从右下角**量 | 我按左上角理解 | ❌ 镜像错误风险 |
| 战术退出 | 每次进区域**先退出一次** | 失败后才重进 | ❌ 少了"归位"这一步 |

### 8.1 由此产生的所有症状（可对照排查）

| 症状 | 真实原因 |
|---|---|
| "看不到敌人"，一直不 A | 查了顶部名牌，M7A 查的是**底部 Z** |
| "没看到事件框" | 只取 `event` 类，模型把粉框判成 `door` |
| 连点「确定」7 次无反应 | 按钮 y 高 117px（写死坐标 + 预览/1920 换算坑） |
| 重置位置后跑到「梦境护照」 | 重进走了手机菜单导航，应走 `F→开始游戏→继续进度` |
| 卡在区域出不去 | 少了"进区域先战术退出，让角色面向出口" |
| 门在侧方时从门边走过 | 开环直走，缺 `portal_bias → 转向` 的闭环 |

---

## 9. 结论：移植的正确姿势

1. **先搬原码，再谈优化**：M7A 的判定都是"小模板 + 固定坐标 + 简单循环"，
   看起来笨，但那是在 1080p 下校准过的**硬事实**；我重写的"更聪明"的判据（颜色/形状/闭环）
   反而在多个环节退化。
2. **三处必须改的只有"接缝"**：截图源、输入注入、资产路径；判定逻辑一行都不该改。
3. **改完必须用"真值录像"回归**：例如 `f_prompt_ref_test.py` 就是把 M7A 成功进门那 264 秒
   录像当标注集，锁住"远处不误报、贴脸必报"。
4. **凡是看着像"它没做的事"，先怀疑自己看错了地方**（顶部 vs 底部、左上 vs 右下）。

---

## 10. 下一步（照本文的结论执行）

1. 战斗/首领区：把判据换成 **`divergent/z` 底部模板 + 左键 ×2**（含"再走 1.5 秒"）；
2. 事件区：把 `detect_events` 的 YOLO 前置改成 **`get_text_position` 汉字计数**，
   `keys.fff` 自动按 F 线程可以直接复用 `asud.keyops.KeyController`；
3. 过区：把 `position_reloaded` 的"进区域先战术退出"接进我们的主循环；
4. 每改一项，用已有录像/帧回归，再实机验证一步。

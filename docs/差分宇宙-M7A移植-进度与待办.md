# 差分宇宙 · 三月七助手（M7A）移植 —— 进度与待办

> 建立：2026-11-23 01:0x（连续四轮实机调试之后）
> 仓库：`D:\_GAME_miHoYo_StarRail_OneDragon`（fork：`MrV-art/StarRailOneDragon`）
> 上游模块：March7thAssistant v2026.11.19 的 `divergent_universe`（GPL-3.0，已在
> `assets/m7a/NOTICE-m7a.md` 与各文件头部声明出处）

---

## 一、一句话现状

**能自动进局、能读局面、能选面具/选方程、能暂离续档；卡在「战斗区如何接敌」。**

也就是说：从冷启动 → 启动器 → 主世界 → 指南 → 差分宇宙 → 开始游戏 → 周期演算 →
续档/开新局 → 选面具 → 选方程 → 进入「(1/13) 第一位面-战斗」这条链路**全部实机跑通并留证**；
进入战斗区后因为**敌人名牌判据失效**，会在"扫场 → 攻击扫荡 → 重进关卡"之间循环。

---

## 二、模块结构

```
src/sr_od/app/div_uni/
├─ m7a_compat/                 ← 把 M7A 的依赖"喂"给移植代码（不侵入上游逻辑）
│   ├─ automation.py           ← auto.* API 门面（screenshot/ocr/click/key…）
│   ├─ screenshot.py           ← take_screenshot + set_frame_provider（帧来源注入点）
│   ├─ screen.py               ← 界面机（模板 + OCR 兜底 + current_screen 缓存）
│   ├─ one_dragon_bridge.py    ← 接本工程控制器：帧提供者 + 输入后端 + 键名映射
│   ├─ config.py / log.py / misc.py / paths.py
├─ m7a_port/
│   ├─ divergent_universe.py   ← M7A 原始流程（vendored，仅改 import；**别在里面对业务逻辑动手**）
│   ├─ entry.py                ← 我们自己的入口导航（指南→差分宇宙→开始游戏→周期演算→续档）
│   └─ runner.py               ← 对外入口 + 三处替换（见下）
└─ div_uni_auto.py             ← 旧的自研脚本（7118 行，仍在，别删）
```

`runner.py` 里对移植代码做了三处**方法级替换**（不改上游文件）：

| 替换 | 作用 |
|---|---|
| `du.process_re_enter` → `_our_re_enter` | 续档走我们验证过的入口，避开「必须站在终端旁按 F」的假设 |
| `du.process_battle_stage` → `_our_battle_stage` | 战斗区：四方向扫场 + 8 轮攻击扫荡（代替"直走 3 秒"） |
| `runner.ensure_ready()` | 就绪编排：等窗口 → 点「点击进入」→ 入口重试 → 连续 3 次确认局内 |

`screen.py` 对 `change_to()` 装了入口钩子：移植代码请求"去模式选择"时，由 `entry.py` 负责
（`enter_run=False` 时**只把续档屏摆出来**，点击留给移植代码自己）。

---

## 三、实机验证记录（可复查）

证据都在 `debug/`（已 gitignore）与各轮日志 `debug/m7a_*.log`：

| 环节 | 结果 | 证据 |
|---|---|---|
| 启动器「点击进入」 | 37~59 秒进入局内 | `m7a_c8.log` |
| 完整入口链路 | 27~59 秒（含续档） | `m7a_c8.log` / `m7a_r12.log` |
| 结算报告页 →「返回主界面」 | ✓ | `m7a_r8.log` |
| 结束并结算 | 点中 (1392,980) | `m7a_r8.log` |
| 开新局（选面具→选方程→第一位面） | ✓ | `m7a_r12.log` |
| 暂离 → 主世界 → 兜底完整入口 → 续档 | ✓（70 秒） | `m7a_r13.log` |
| 阶段识别 | 「(1/13) 第一位面-战斗」 | `m7a_r14.log` |
| 战斗区接敌 | ✗ **卡在这里** | `debug/r13_now.png`（角色在门边、右下有怪） |

界面判别的离线回归（注入历史帧）四类全对：局内 `True` / 周期演算详情页 `False` /
选面具 `True` / 主世界 `False`。

---

## 四、未解决：战斗区接敌（下次专门攻）

### 现象（真机取证）

`debug/r13_now.png`：角色站在**粉色随意门**前（HUD `(1/13) 第一位面-战斗`，门进度 `0/1`），
**右下角明显有发蓝光的幻造生物**，但画面顶部**没有敌人名牌**（「等级86 幻造生物」那种）。

### 为什么现有判据失效

- 移植代码的接敌判据是 `enemy.png` 匹配**顶部名牌区** `(675,41,274,37)/1920`。
- 实测：有怪但不锁定/不靠近时，**名牌根本不出现** ⇒ 判据恒为假。
- 已排除的可能：模板本身没坏（在有名牌的帧上 0.931 命中）；输入没坏
  （A/D/W/S 四个方向画面差 16~52）；不是分辨率/尺度问题。

### 已试过但不够的

1. **四方向扫场**（直走 12s → 右横移 8s → 左横移 12s → 后退 8s）：40 秒都没出现名牌。
   原因：角色贴着门，W 是"顶着门"，横移 1~2 秒也绕不开。
2. **8 轮攻击扫荡**（朝画面中心 `mouse_click(960,540)` + 前压 1.2s）：没触发战斗。

### 三条候选方案（按推荐顺序）

1. **换接敌判据**（最省事）：不依赖名牌，改用
   - HUD 门进度 `0/1` → `1/1`（OCR 左上角小数点区）表示已清怪；或
   - 战斗进入判据：`stage.png` 消失 + 底部出现战斗 UI；或
   - 直接检测敌人本体（视觉）：发光轮廓/颜色聚类 + 位置约束（画面下半部、非 UI 区）。
2. **给走位加"朝向"控制**：接敌失败时先 `drag_to` 右/左拖动屏幕把镜头转 90°，再直走。
   （注意 AGENTS：合成鼠标必须 `SendInput`；转视角增益时变，用爬山法）
3. **照抄人类顺序**：进战斗区后**沿门的方向直走到底**，路上不断点击攻击；
   到门前后如果门进度仍 `0/1`，再回头走一段继续点攻击。

### 验收标准（下次直接照这个判）

> 从冷启动跑 `runner.ensure_ready` + `du.loop()`，能自己打完
> **第一位面-战斗 → 门 → 下一个区域**，且 `m7a_*.log` 里出现「检测到敌对目标」/战斗结算记录。
> 只看这个，不看"看起来在动"。

---

## 四·补、M7A 本体基线（2026-11-23 上午实测，**已成功跑完一局**）

用 M7A 本体（`D:\_GAME_miHoYo_Star Rail_March7thAssistant`，v2026.11.20）跑
`m7a.exe divergent --after-finish None --detach`，配置为 `周期演算 / 难度5 / 队伍终结技`：

| 指标 | 数值 |
|---|---|
| 启动时刻 | 09:47:25（游戏由 M7A 自己拉起） |
| 开局前处理 | 09:48:53「检测到未结算的对局，放弃并结算中」 |
| 首次接敌 | 09:50:18「检测到敌对目标」→ 09:50:19「尝试进入战斗」 |
| 首战结束 | 09:50:56 出现「选择祝福」（约 37 秒） |
| 阶段推进 | 1/13 → 13/13，约 **1~1.5 分钟/区** |
| 最终首领 | 10:07:33 开打 |
| 通关 | 10:09:15「差分宇宙已完成」 |
| 总耗时 | **约 21 分 50 秒**（含拉游戏 + 结算旧局） |
| 积分 | 10:09:36「差分宇宙积分：18000 / 18000」「已达到最高积分 18000，记录时间」 |
| 配置计数 | `weekly_divergent_timestamp` 更新；`divergent_universe_daily/weekly_completed_count = 1` |

> run_id `20261123-094725-5641`，日志 `logs\runs\20261123-094725-5641.log`。
> 收尾报 `failed / EOFError` 是**调用方式**问题：`--detach` 没有 stdin，
> 而收尾要「按回车键关闭窗口」（`utils\console.py: pause_on_success`）。游戏层面是成功的。

### 关键的接敌观察（正是我们卡住的那一步）

留帧 `debug/m7a_run/f_0020.png`（09:50:18，检测到敌对目标那一刻）：

- 画面顶部出现「等级86 暮物军团」名牌 + 三个属性图标 —— 就是 `enemy.png` 匹配的那块；
- **两只敌人正站在角色正前方视野内**；
- 随后点击攻击 → 进入战斗。

⇒ M7A 的判据本身和我们的移植完全一致（它也只看名牌）；它能命中，是因为
**它进区后一直朝前走，敌人自然进入前方视野**。昨晚我们的角色是"顶着门、敌人在侧后方"，
名牌不出现，于是判据恒假。

**给移植版的结论**：不要改判据，先修"走位/朝向"——
进战斗区后应当**朝敌人所在方向移动**（而不是在门边横移），或者接敌失败时先转身再走。

---

## 四·补二、2026-11-23 晚（21:13~22:10）实机：**接敌已打通**

### 拿到的突破

| 能力 | 状态 | 证据 |
|---|---|---|
| 原地转身扫描找敌人名牌 | ✓ | 转镜头后名牌立刻出现（21:20 截图） |
| 边走边打进战斗 | ✓ **两次** | 21:30「第 2 步前压后」、22:02「第 3 步前压后」 |
| 战斗取胜 → 选择祝福 | ✓ | 21:31、22:03 |
| 找到随意门并按 W 走进去 | ✓（动作层面） | 22:03:31 看到门 → 22:03:35 阶段文本变化 |
| 结算页面链 | ✓ | `结束并结算 → 确认 → 确认结算 → 返回主界面 → divergent_main` |

### 为什么之前一直失败（三版演进，别再走回头路）

1. **v1 直走 3 秒找名牌**（M7A 原版）：撞墙/顶门时一步不动 ⇒ 永远"未检测到敌对目标"。
2. **v2 四方向扫场**：横移不改变朝向，敌人仍在侧后方 ⇒ 名牌不出现。
3. **v3 转身扫描 + 边走边打** ✓：名牌只在**敌人处于前方视野**时出现，
   所以"转镜头找名牌"等于"用名牌当罗盘"；找到后一路点攻击+前压即可进战斗。

### 顺带查明的三个隐蔽问题

1. **`entry.py` 里的函数被重复定义了两次**（resume/leave/normalize/navigate/install_hook），
   Python 用后面那份 ⇒ 当晚所有修复被旧版覆盖，症状是"改了没效果"。已删重复块并留备份 `.bak-dedupe`。
2. **`process_random_door()` 坐标系不匹配**：它把 `detect_random_door()` 的**标准帧坐标**（0~1920）
   与 `win_x + width//2`（**屏幕绝对中心**，我们窗口在 x=947 ⇒ 1907）比较，
   于是永远认为"门在很左边"，横移到撞墙。已换成自写 `_walk_into_door`（统一标准帧，对齐 960）。
3. **阶段推进判定不能比字符串**：过渡帧 OCR 会读到残串 `(1/13)第`，
   全角/半角括号 `（1/13）` vs `(1/13)` 也会变 ⇒ 都会误判"已推进"。
   现在只认**能完整解析**的 `(序号/总数)第X位面-区域`，解析不出就当没变。

### 仍然没完成的

1. **走门后的阶段推进没有稳定拿到**：22:03 那次"推进"是残读误判；
   有些时刻 YOLO 在这片区域**既看不到敌人也看不到门**（间歇性，`detect_random_door` 返回 None）。
   → 下一步：给"找不到门"也加转视角扫描（已写在 `_ours_advance_after_battle` 里，但
   `_walk_into_door` 拿到 None 时直接返回 False，应该继续转视角）；并在门找不到时
   改用"沿走廊直走 N 秒"的兜底。
2. **主循环的静默空转**已用 `current_stage = ""` 破局，但每次重进要多花 ~40 秒；
   理想做法是把 `check_stage` 的"仅新阶段才处理"改成"战斗区未完成就继续处理"。

---

## 四·补三、与 M7A「协同调试」的两件工具（2026-11-24 凌晨，作者要求）

作者的原话是：「遇到什么地方跑不动，就调用一下三月七助手的函数看看它是如何识别和处理的」。
落地成两个工具，都在 `tools/`：

### 1. `m7a_oracle.py` —— 把我们的画面喂给 M7A 自己的代码

机器上有一个**源码安装**（`D:\_GAME_miHoYo_StarRail_March7thAssistant`，`frozen=false`），
可以 import 它的模块；再把 `Screenshot.take_screenshot` 换成"返回我们传入的那张图"，
就能对同一帧拿到 M7A 的判断：

```powershell
D:\_GAME_miHoYo_StarRail_March7thAssistant\.venv\Scripts\python.exe `
  tools\m7a_oracle.py --frame debug\n15_now.png
```

输出：`stage/enemy/door/F` 的模板分数、阶段行 OCR、`screen.get_current_screen()`、
`DivergentUniverse.detect_random_door()/detect_events()`。

**第一次问诊就改变了判断**：对 01:14 那张卡住的帧，M7A 也说"没门"
（`door 0.53`、`YOLO door None`、界面分类 `False`）——
和移植版完全一致 ⇒ **问题不是识别，而是没走过去找到门**。
（此前我一直怀疑是判据/阈值不合，白花了不少时间。）

### 2. `div_uni_hybrid.py` —— 移植版优先、M7A 兜底的流水线

```
Phase A  移植版 loop：用「阶段号是否推进」当进度信号；超预算或连续无推进 ⇒ 停，并释放按键
Phase B  m7a.exe divergent：它自己会处理"未结算对局"，已知能完整跑完一局
```

实机验证（01:37~01:43 半量；**02:03~02:27 全量**）：

| 运行 | Phase A（移植版） | Phase B（M7A） |
|---|---|---|
| 01:37 半量 | 卡在走门，2 分钟无推进 → 停 | 01:42:04 接敌、01:43:08 取胜 |
| **02:03 全量** | **最高阶段 2**（02:05:03 进战斗 → 02:05:59 战斗结束） | **13/13，02:27:03「差分宇宙已完成」，退出码 0** |

⇒ **今天就能端到端自动跑完一局**（先我们的、卡住交给它），而 Phase A 的日志继续为移植版积累素材。

**踩到一个假失败**：`m7a.exe` 收尾会「按回车键关闭窗口」（`utils\console.pause_on_success`），
stdin 关着就 `EOFError`、退出码变 1 —— 游戏明明 13/13 完成却被记成失败。
现在 hybrid 用 `subprocess.run(input="\n\n")` 喂两行，并以
「最新运行日志里出现 `差分宇宙已完成`」作为唯一成功判据（退出码只作参考）。

### 顺带确认的两件事

1. **坏局状态连 M7A 都卡**：01:24 让 M7A 用 `divergenttemp`（中途接管）接手我们那个僵局，
   它 3 分钟里只反复读到「结束并结算」和 `stage 0.21`，同样没有进展 ⇒
   那不是移植版的锅，是局本身坏了（必须结算重开）。这条很重要：**先怀疑局，再怀疑代码**。
2. **测试协议必须是「先进局 → 再结算 → 再开新局」**：如果从主界面直接走入口，
   入口会用「继续进度」把**已清空的老局**续上 ⇒ 没敌人也没门，白跑几十分钟。
   （01:28 就这么踩过：日志里没有"结算"行，却以为开了新局。）

---

## 五、踩坑清单（都已修，别再犯）

### 1. M7A 的 crop 语义是 `(x, y, 宽, 高)`，**不是** `(x1,y1,x2,y2)`
按角点解释时高度会算成负数 ⇒ 只截到 1px ⇒ **loop 在选面具界面完全不动手**（最难查的一次）。

### 2. 帧提供者的 `pos` 必须带裁剪偏移 `(px1, py1)`
否则带 crop 的 OCR 坐标缺偏移（「指南」返回 (129,188) 而真值 (1318,782)）⇒ 点到标题上。

### 3. 必须登记 `Screenshot.last_full_size`
compat 用 `pos[2]/crop[2]` 反推整帧宽；我们 `pos[2]` 已是整帧宽 ⇒ 尺度算成 28 倍 ⇒
模板实际 0.986 却返回 `None`（"在局内却判不出局内"）。

### 4. 键名分两套
前台 pynput：`esc / enter / space`；后台 VK_CODE：`escape / return / spacebar`。混用直接失败。

### 5. 发键前必须确保游戏窗口在前台
`is_win_active` 是 **property（bool）不是方法**。不在前台时按键发给终端 ⇒ 角色一动不动，
而日志显示"正在按 W"。

### 6. `ESC` 是开关：面板开着时再按就是**关掉**
所有"按 ESC 找面板"的地方都必须**先判面板是否已开**（`entry._open_pause_panel()`）。
局内按 ESC 永远退不回主世界（只会开合面板）。

### 7. OCR 需要"上下文"，裁剪区**宁宽勿窄**
同一行字，三种裁剪三种结果：

| 场景 | 裁剪 | 结果 |
|---|---|---|
| 「点击进入」 | 全屏 | `点击进`（少一个字）❌ |
| 「点击进入」 | 底部整条 25% | `点击进入` 0.997 ✓ |
| 「点击进入」 | 紧框 (0.25,0.78,0.5,0.15) | 读不到 ❌ |
| 「返回主界面」 | (0.25,0.76,0.5,0.14) | 读不到（文字在 y961~990，裁到 972）❌ |
| 「返回主界面」 | (0.20,0.70,0.60,0.25) | ✓ |

另外 OCR 对**动态光效**文字会偶发读错（同一画面 00:11:53 能读、00:11:56 读不出）
⇒ 所有 `_seen()` 必须**带重试**。

### 8. `current_screen()` 很贵：单次实测 9 秒
（6 个模板 + 5 次 OCR 兜底；单片截图 63ms、模板 62ms、OCR 430ms，但调用次数多）
⇒ 已加缓存：已知界面 1.2 秒 / `unknown` 3 秒。想再快就得"一帧多用"（同一张图跑完所有判据）。

### 9. `job_kill` **只杀 PowerShell 外壳，不杀 python 子进程**
今晚有 **3 个孤儿 loop 进程**并发按键，制造了大量假象（角色不动、ESC 乱转、
明明在局内却判 unknown、凭空报"未找到继续进度按钮"）。
杀任务必须按命令行匹配杀 python，杀完用
`Get-CimInstance Win32_Process -Filter "Name='python.exe'"` 复核为 0。

### 10. 强杀正在按键的进程 = 按键永久卡住
杀之前先 `release_all_keys()`，且 keyUp 必须发给**游戏窗口**（先 `ensure_foreground()`）。

---

## 六、怎么跑

```powershell
$O = 'D:\_GAME_miHoYo_StarRail_OneDragon'
& "$O\.venv\Scripts\python.exe" -c @"
import sys, time, types
sys.path.insert(0, r'$O\src')
from one_dragon.base.controller.pc_controller_base import PcControllerBase
from sr_od.app.div_uni.m7a_compat import screen, one_dragon_bridge as bridge
from sr_od.app.div_uni.m7a_port import entry, runner
from sr_od.app.div_uni.m7a_port.divergent_universe import DivergentUniverse

ctl = PcControllerBase(screenshot_method='mss')
ctl.game_win.win_title = '崩坏：星穹铁道'
assert ctl.init_game_win()
bridge.install_bridge(ctl)
entry.install_entry_hook()
print(screen.current_screen(refresh=True), screen.is_in_run())

if runner.ensure_ready(ctl):
    du = DivergentUniverse()
    du.process_re_enter = types.MethodType(runner._our_re_enter, du)
    du.process_battle_stage = types.MethodType(runner._our_battle_stage, du)
    du.loop()
"@
```

日志默认 `debug/m7a_port.log`；用环境变量 `SR_OD_M7A_LOG_FILE` 指定别的文件。

**长跑纪律**：一律后台 job + 短轮询；每次启动前先清残留 python（见踩坑 9）；
接敌问题没解决前，别让它在战斗区无限重进（会一直循环花时间，战绩无进展）。

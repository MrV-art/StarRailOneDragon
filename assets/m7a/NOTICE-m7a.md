# 第三方资源出处（GPL-3.0）

本目录下的**模型与模板图片**来自 **March7thAssistant（三月七助手）**：
- 项目：https://github.com/moi-si/March7thAssistant
- 版本：v2026.11.19（源码安装副本 `D:\_GAME_miHoYo_StarRail_March7thAssistant`）
- 许可：**GNU General Public License v3.0**（见对方仓库 LICENSE）

移植用途：只用其「差分宇宙」任务所引用的识别资源（YOLO 检测模型 + 界面模板）。
本仓库（StarRail-OneDragon，同为 GPL-3.0）对其代码/资源的移植与修改，
按 GPL-3.0 保持开源，并按对方要求保留出处。

| 路径 | 说明 |
|---|---|
| `model/divergent.onnx` | YOLO26n 检测模型，输入 1x3x640x640，输出 1x300x6（x1,y1,x2,y2,score,cls），类别 `{0: door, 1: event}` |
| `images/screen/divergent_universe/*.png` | 差分宇宙界面模板（门/敌人/F提示/阶段图标/各类面板角标等 17 张）|
| `images/share/…`、`images/zh_CN/…` | 通用按钮模板（F/确认/关闭/一键领取等 7 张）|

**注意**：模板按对方游戏原始分辨率截取；我方截图分辨率不同，匹配前必须做**尺度对齐**
（实测 1600 宽截图 × 0.85 后，stage/f/door 命中 0.947~0.976，阈值 0.9）。

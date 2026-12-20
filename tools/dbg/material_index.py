# -*- coding: utf-8 -*-
"""素材库索引：声明式注册表 + 自动扫描生成 `docs/素材库索引.md`。

作者 2026-12-11：「这就是我们的全流程素材库，工程要不要做个索引，以后不管谁接手
项目都知道各种路径之类的」

设计原则：
    · **注册表在代码里**（本文件 MATERIALS），文档由脚本生成 ⇒ 不会跟现实脱节；
    · 每条登记：用途 / 谁写入 / 格式 / 保留策略 / 怎么用一条命令查；
    · 未登记的新目录：扫描时列到「未登记」区，提醒补登记（不阻塞，先看得见）。

用法：
    python tools/dbg/material_index.py            # 控制台表格
    python tools/dbg/material_index.py --write    # 重新生成 docs/素材库索引.md
"""
from __future__ import annotations

import argparse
import glob
import os
import sys
import time

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
AUTO = r"D:\_GAME_miHoYoAutomation\debug_shots"

# (显示名, 路径, 用途, 写入者, 格式, 保留策略, 查询方式)
MATERIALS = [
    ("每步动作帧", os.path.join(REPO, "debug", "frames"),
     "连续跑/单步每执行一个动作前存一帧（按日期分目录）",
     "`_our_loop()` / `evidence.record()`", "JPEG 4K，命名 `NNNN_HHMMSS.jpg`",
     "按日期目录保留，可随时清旧", "`debug/frames/<YYYYMMDD>/` 直接看；日志里 `[帧 0001_094930.jpg]` 可对号"),
    ("全流程逐帧录制", os.path.join(AUTO, "divuni_guided"),
     "12-06/07 一次人工走通全过程的逐帧录制（3234 帧）+ `screens.jsonl`（每帧 OCR 文本）",
     "`tools/dbg/record_guided.py`（一次性）", "PNG/JPEG + jsonl（ts/texts/frame）",
     "**长期保留**（唯一的全流程真值）", "`Select-String screens.jsonl` 按关键词找帧"),
    ("区域巡视帧", os.path.join(AUTO, "divuni_watch"),
     "12-07 定点巡视 131 帧（区域/门/战斗）", "`tools/dbg/watch_divuni.py`", "PNG 1920",
     "保留", "按文件名时间戳"),
    ("手动单步录制", os.path.join(AUTO, "path_record"),
     "**作者要求的单步调试**：每次 snap/click/clicktext 都存档 + `path.jsonl`",
     "`tools/dbg/path_recorder.py`", "4K JPEG + jsonl（含 state/texts）",
     "**必须转回归**（闸门 `path-record-consumed`）", "`path_record/<会话>/path.jsonl`"),
    ("按状态归档", os.path.join(AUTO, "state_samples"),
     "每遇到一个新界面状态，自动存该状态第一张 + `index.jsonl`",
     "`path_recorder._archive_by_state()`", "JPEG + jsonl（state/texts）",
     "长期（每种状态一张）", "`state_samples/<state>/`"),
    ("UI 步骤截图", os.path.join(AUTO, "ui_steps"),
     "进场/退场每个点击的截图（含中文文件名，注意编码）", "`div_uni_auto.click_text()` 等", "PNG 1920",
     "可清", "按时间戳"),
    ("失败取证", os.path.join(AUTO, "fail_capture"),
     "星铁一条龙失败时自动抓的 6 帧环形缓冲 + 现象", "`tools/sr_fail_capture.py`", "JPEG + jsonl",
     "保留最近若干次", "`fail_capture/<时间戳>/`"),
    ("回归素材", os.path.join(REPO, "tests", "data"),
     "**测试用的真机帧 + OCR 快照 + 语料库**（ocr_corpus.jsonl / cases/*.jsonl）",
     "人工采集 + `tools/dbg/cases.py harvest`", "JPEG/PNG + .txt/.jsonl",
     "**长期，禁止随意删**（删了断言就红）", "`tests/data/`；语料 `python tools/dbg/cases.py stats`"),
    ("门/宝箱模板", os.path.join(REPO, "assets", "m7a", "images", "du_templates"),
     "门（9 种）、宝箱、面具卡、badge_book 等模板 PNG", "人工裁 + 标定", "PNG（含透明通道的用 RGBA）",
     "长期", "启动日志打印 `[模板] 加载 N/M`，缺哪张都可见"),
    ("黄书圆标资产", os.path.join(REPO, "assets", "m7a", "badge_book"),
     "「未见图鉴」圆形掩码模板（抗卡片底色）", "人工采集 + `tools/dbg/badge_capture.py`",
     "PNG（RGBA + mask）", "长期", "`tests/test_badge_book.py`"),
    ("UI 字形图标", os.path.join(REPO, "src", "sr_od", "app", "div_uni", "m7a_port", "ui_icons"),
     "白字形图标模板（guide / planet_void），**与屏幕同尺度**", "人工从 4K 帧裁 + 二值化",
     "PNG（0/255 二值）", "长期；改分辨率要重裁", "`tests/test_guide_planet_icon.py`"),
    ("运行日志", os.path.join(REPO, ".log"),
     "`log.txt`（旧路径）/ `continuous_*.log`（连续跑）/ `step_*.log`（单步）",
     "各模块 `log()` / `logging`", "文本，GBK/UTF-8 混", "按天轮转",
     "`Select-String .log\\continuous_*.log -Pattern 'flow#'` 看每步结论"),
    ("旧事件录制", os.path.join(REPO, "debug", "sessions"),
     "11-25 起的 `events.jsonl`（每次决策的收据）", "`evidence/recorder`", "jsonl",
     "保留", "`python tools/dbg/decision_replay.py` 可回放"),
    ("标记截图", os.path.join(REPO, "debug", "marks"),
     "选卡时带标卡的截图（`save_reference` 自动存）", "`choice.save_reference()`", "PNG",
     "可清", "按标记类型/分辨率命名"),
    ("事件画面（41 类模板）", os.path.join(REPO, "assets", "du", "events", "clean"),
     "**41 个真实事件画面** + index.json（id/name/aliases）；识别集 `tests/data/sets/events` 的模板来源",
     "采集/整理（见 tools/dbg/ 的 gallery_* / event_* 脚本）", "PNG 605x648 + json",
     "**长期**（41 类 set 的模板）", "`tests/data/sets/events/`；别名表 `events/clean/index.json`"),
    ("事件立绘全库", os.path.join(REPO, "assets", "du", "events_all"),
     "事件立绘 208（`events__ev_*` 与 `events_v7__*` 两种命名）—— 事件回归正样本 + 41 类 set 的样本来源",
     "采集脚本（gallery_harvest* / event_gallery_finalize）", "PNG 605x648",
     "**长期**（test_event_verifier_regression 正样本）", "`git grep events_all`；映射见 tools/dbg/build_event_sets.py"),
    ("事件官方图", os.path.join(REPO, "assets", "du", "events_official"),
     "官方事件图 41 张（StarRailRes，PicRogueEvent_*）", "`tools/dbg/fetch_official_event_art.py`", "PNG",
     "长期", "同 events_all 的别名/编号对照"),
    ("事件语料（原始/旧版）", os.path.join(REPO, "assets", "du", "events_raw"),
     "原始采集 170 张 + `events_v7` 144 张 + `events_b/c/d` 等分批（含 index.json）", "采集脚本",
     "PNG", "长期", "`assets/du/events_*`"),
    ("事件识别负样本", os.path.join(REPO, "assets", "du", "negatives"),
     "误检负样本（crops 2 / frames 2）；41 类 set 的 none 样本来源之一",
     "误检时自动/人工存", "PNG/JPEG", "长期", "`tests/test_event_verifier_regression.py`"),
    ("差分宇宙 4K 模板", os.path.join(REPO, "assets", "m7a", "images", "du_4k"),
     "随意门（睁/闭/闭近）、眼球模板 `eye_4k.png`、站点卡等 14 张", "人工裁 + 标定（12-18 加 closed / closed_near）",
     "PNG", "长期（识别集第一组模板）", "`tests/test_closed_door.py`、`tests/data/sets/door_*.set.json`"),
    ("站点卡图标（识别集第二组）", os.path.join(REPO, "tests", "data", "station_icons"),
     "tiles 26 模板 + samples 77 大窗裁片（69 样本来源）", "采集（12-18）", "PNG/JPG",
     "长期", "`tests/data/sets/station/`"),
    ("识别集（set）", os.path.join(REPO, "tests", "data", "sets"),
     "一组图+参数=要认的东西；door / station / events / prompt_text / event_frame + samples", "人工/脚本（build_event_sets.py）",
     "json + 素材", "长期", "`python tools/dbg/confusion_report.py`；docs/识别集-可插识别.md"),
    ("F 提示标签裁剪", os.path.join(REPO, "tests", "data", "prompt_crops"),
     "F 提示标签竖带的裁剪（360x384，29 张）+ `samples.json` 里的 OCR 文本与真值",
     "`tools/dbg/build_prompt_text_sets.py`（harvest 日志 + OCR）", "PNG 360x384 + json",
     "长期（识别集回归素材）", "`tests/test_recog_text.py`"),
     ("选择页标题裁剪（识别集第六组）", os.path.join(REPO, "tests", "data", "choice_titles"),
     "标题带裁剪（0.00,0.03,0.72,0.17）88 张：5 类选择页 + none 8；`samples.json` 的 OCR 文本与页面真值（合并同页写法）",
     "`tools/dbg/build_choice_titles.py`（日志 选择页「X」+ 帧 + OCR）", "PNG 4K",
     "长期（识别集回归素材）", "`tests/test_recog_text_titles.py`"),
    ("敌人名牌样本（识别集第十一组）", os.path.join(REPO, "tests", "data", "enemy_plate"),
     "30 帧：15 张顶部有敌人名牌（等级80 公司演职员…）+ 15 张无（含 1 张 boss「确认有敌人」但画面无名牌）",
     "日志「确认有敌人」/「未见到敌人」帧（debug/frames）", "PNG 顶部带 + JPG 4K 整帧", "长期",
     "`tests/test_recog_sets_enemy_plate.py`"),
    ("自动战斗开关样本（识别集第十九组）", os.path.join(REPO, "tests", "data", "auto_battle"),
     "32 帧：14 张金黄 on（含红背景 on_redbg_00）/ 14 张白色 off（暗 6 + 雪 3 + 红 3 + speed_on_redbg_00 + 15:01 行动演出）/ 4 张非战斗 none",
     "battle_state 帧（debug/frames）复制 + fixture", "JPG 4K", "长期",
     "`tests/test_recog_sets_auto_battle.py`"),
    ("UI 字形图标样本（识别集第十八组）", os.path.join(REPO, "tests", "data", "sets", "ui_icon"),
     "19 帧（3 有图标：guide=手机菜单帧 / planet_void=指南页 2 帧 + 16 帧无图标）；引用 tests/data 现有帧",
     "tests/data/20261210-082458_menu.jpg / _guide.jpg / guide_page_4k.jpg + 16 个负帧", "JPG 4K", "长期",
     "`tests/test_recog_sets_ui_icon.py`"),
    ("周奖励文字判据样本（识别集第十七组）", os.path.join(REPO, "tests", "data", "weekly_text"),
     "8 帧：积分奖励页 5 / 一键领取按钮 3 / 获得物品弹窗 1 / 总览页 2 等",
     "tests/data/du_weekly_* / du_home_weekly_capped / weekly_claim 3 帧（复制）", "PNG", "长期",
     "`tests/test_recog_sets_weekly_text.py`"),
    ("战斗开关素材（2026-12-20 作者实机，二倍速+自动都关）", os.path.join(REPO, "tests", "data", "battle_ui"),
     "15 帧 4K 整帧：12 帧双关 off（暗 6 + 雪地 3 + 红色 boss 3）+ 2 帧作者点开截图（on_redbg_00=自动黄 / speed_on_redbg_00=二倍速黄，14:27/14:29 点开→截图→立刻点回）+ anim_1501（15:01 战斗中·我方行动中演出帧，双关）",
     "作者 2026-12-20 实机截图（frame_source.grab4k）", "JPG 4K（q92）", "长期",
     "`tests/test_battle_ui_states.py`"),

    ("战斗开关字形墨水模板（自动/二倍速 × off/on/slash）", os.path.join(REPO, "assets", "m7a", "images", "battle_ui"),
     "auto_off/on_ink.png、speed_off/on_ink.png、speed_slash_ink.png（1920 尺度二值字形）",
     "从 tests/data/battle_ui/off_00.jpg 与 auto_battle 帧的 off/on/slash 各一帧抽", "PNG 二值", "长期",
     "`battle_ui._ink_template`"),
    ("未见图鉴徽章样本（识别集第十六组）", os.path.join(REPO, "tests", "data", "badge_book"),
     "20 帧整帧 4K：6 张有黄书圆标（含三选一 fixture 2 枚）+ 14 张无",
     "选卡帧（debug/frames 20261216/20261217/20261218）+ tests/data/badge_book_frame.jpg", "JPG 4K", "长期",
     "`tests/test_recog_sets_badge_book.py`"),
    ("暂停面板淡入帧（暂离点空根因）", os.path.join(REPO, "tests", "data", "pause_panel"),
     "4 帧：3 张淡入中（暂离按钮发灰/半截字）+ 1 张完全显示；_pause_panel_ready 门槛的回归帧",
     "debug/shots/leave_target_* 拷入（run30 2026-12-18）", "JPG 4K", "长期",
     "`tests/test_pause_panel_ready.py`"),
    ("面具名样本（识别集第十五组）", os.path.join(REPO, "tests", "data", "mask_names"),
     "12 张面具页帧的列表区裁片（MASK_LIST_BOX）：敷衍面具/操盘面具/斗士面具 + 噪声行 1/1",
     "日志 界面=mask 配帧（debug/frames 20261217/20261218/20261219）", "PNG", "长期",
     "`tests/test_recog_text_mask_names.py`"),
    ("事件选项药丸样本（识别集第十四组）", os.path.join(REPO, "tests", "data", "event_pill"),
     "25 帧：17 张事件选项页（有白色确定药丸）+ 8 张无药丸（未选选项的选项页/文字页/其他页）",
     "日志「事件页是**选项页**」配帧 + tests/data 的 event_option_* fixture + debug/shots 旧探针帧", "JPG/PNG", "长期",
     "`tests/test_recog_sets_event_pill.py`"),
    ("选择页卡标记样本（识别集第十三组）", os.path.join(REPO, "tests", "data", "choice_marks"),
     "56 张卡裁片：badge 6（图鉴未收集圆书徽章）/ green 26（绿标）/ none 24",
     "选卡帧（debug/frames 20261217/20261218）的卡面裁片", "JPG", "长期",
     "`tests/test_recog_sets_choice_mark.py`"),
    ("事件标题牌样本（识别集第十二组）", os.path.join(REPO, "tests", "data", "event_title"),
     "46 帧（22 正 / 24 负）：顶部浮空标题牌（冥界航行/一抹色彩…）；其中 2 张生产漏检（深蓝背景）",
     "日志「标题牌=N」帧（debug/frames 20261217/20261218）", "JPG 4K 整帧", "长期",
     "`tests/test_recog_sets_event_title.py`"),
    ("周奖励红点样本（识别集第十组）", os.path.join(REPO, "tests", "data", "weekly_claim"),
     "积分奖励页 3 帧：全未领 / 部分(仅 1800 档未领) / 已全领", "人工存（12-17 19:18 实机 + fixture）",
     "PNG 4K/1080", "长期", "`tests/test_recog_sets_weekly.py`"),
    ("通用画框检测样本（识别集第五组）", os.path.join(REPO, "tests", "data", "event_frame_generic"),
      "8 正（铸造事件帧）+ 9 负 + 1 详情页注记", "采集（12-18）", "JPEG/PNG 4K",
      "长期", "`tests/test_recog_sets_generic_frame.py`"),
]


def _scan(path: str):
    if not os.path.isdir(path):
        return None
    files = []
    for pat in ("**/*.jpg", "**/*.jpeg", "**/*.png", "**/*.jsonl", "**/*.txt", "**/*.log", "**/*.mp4"):
        files += glob.glob(os.path.join(path, pat), recursive=True)
    if not files:
        return (0, 0, "")
    total = sum(os.path.getsize(f) for f in files)
    newest = max(os.path.getmtime(f) for f in files)
    return (len(files), total, time.strftime("%Y-%m-%d %H:%M", time.localtime(newest)))


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.1f}TB"


def render() -> str:
    rows = []
    for name, path, purpose, writer, fmt, keep, how in MATERIALS:
        st = _scan(path)
        if st is None:
            rows.append((name, path, purpose, writer, fmt, keep, how, "（目录不存在）"))
        else:
            cnt, size, newest = st
            rows.append((name, path, purpose, writer, fmt, keep, how,
                         f"{cnt} 个 / {_human(size)} / 最新 {newest}"))
    return rows


def _check(rows) -> int:
    """注册表 ↔ 文档 一致？只看 名称 / 路径 / 内容（现状列是动态统计，不比）。"""
    dst = os.path.join(REPO, "docs", "素材库索引.md")
    if not os.path.isfile(dst):
        print("  素材库索引缺失 ⇒ 请运行 python tools/dbg/material_index.py --write")
        return 1
    text = open(dst, encoding="utf-8").read()
    want = {(n, p, purpose) for (n, p, purpose, _w, _f, _k, _h, _s) in rows}
    have = set()
    for line in text.splitlines():
        if line.startswith("| **"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if len(cells) >= 3:
                have.add((cells[0].strip("*"), cells[1].strip("`"), cells[2]))
    if want != have:
        print("  素材库索引已过期 ⇒ 请运行 python tools/dbg/material_index.py --write")
        miss = sorted(want - have)[:3]
        extra = sorted(have - want)[:3]
        if miss:
            print("    缺登记:", miss)
        if extra:
            print("    文档里多出来:", extra)
        return 1
    print("  素材库索引是最新的（%d 条）" % len(rows))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="素材库索引（声明式注册表 + 扫描）")
    ap.add_argument("--write", action="store_true", help="重新生成 docs/素材库索引.md")
    ap.add_argument("--check", action="store_true", help="只校验文档与注册表是否一致（pre-commit 用）")
    args = ap.parse_args()
    rows = render()
    if args.check:
        return _check(rows)

    if not args.write:
        for name, path, purpose, writer, fmt, keep, how, stat in rows:
            print(f"■ {name}")
            print(f"   路径  {path}")
            print(f"   内容  {purpose}")
            print(f"   写入  {writer}｜格式 {fmt}")
            print(f"   保留  {keep}")
            print(f"   查询  {how}")
            print(f"   现状  {stat}")
        return 0

    out = ["# 素材库索引", "",
           "> 本文由 `tools/dbg/material_index.py --write` 生成，**不要手改**。",
           "> 新增素材目录时，在脚本的 `MATERIALS` 里加一条再重新生成。", "",
           "| 名称 | 路径 | 内容/用途 | 谁写入 | 格式 | 保留 | 怎么查 | 现状 |",
           "|---|---|---|---|---|---|---|---|"]
    for name, path, purpose, writer, fmt, keep, how, stat in rows:
        out.append(f"| **{name}** | `{path}` | {purpose} | {writer} | {fmt} | {keep} | {how} | {stat} |")
    out += ["", "## 常见找法", "",
            "| 想找什么 | 去哪 | 怎么找 |", "|---|---|---|",
            "| 某一步的动作帧 | `debug/frames/<日期>/` | 日志里 `[帧 NNNN_HHMMSS.jpg]` 直接对号 |",
            "| 某界面的样例图 | `debug_shots/state_samples/<state>/` | 目录名就是状态名 |",
            "| 门/F 提示证据 | `debug/frames` + `divuni_guided` | OCR 裁剪 `PROMPT_LABEL_CROP=(0.55,0.51,0.20,0.08)` 扫全库 |",
            "| 某一屏的 OCR 原文 | `divuni_guided/screens.jsonl` | `Select-String` 关键词 |",
            "| 回归用的帧 | `tests/data/` | 文件名带日期会话号；`ocr_corpus.jsonl` 是 OCR 语料 |",
            "| 一次失败的现场 | `debug_shots/fail_capture/<时间戳>/` | 星铁失败取证自动生成 |",
            "| 每步决策收据 | `.log/continuous_*.log` 或 `debug/sessions/*/events.jsonl` | `flow#N` 一行一条 |",
            ""]
    dst = os.path.join(REPO, "docs", "素材库索引.md")
    with open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out))
    print("已生成", dst, f"（{len(rows)} 条）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

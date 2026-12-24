# -*- coding: utf-8 -*-
"""回归：无名勋礼「开启无名勋礼」全屏页（2026-12-24 4.8 新赛季实跑卡死事故）。

事故：04:19 一条龙跑到 无名勋礼（新赛季红点）——
    [04:19:57] 点击无名勋礼 返回状态 红点          ← 点完菜单项
    [04:19:58] 点击任务 返回状态 无红点 ×4         ← 0.46s 后才查（4 次重试仅 ~1.5s）
    [04:19:59] 点击奖励 → 完成后返回
    [04:20:06~04:22:18] 返回普通大世界 点右上角返回/ESC 15 次都没离开
    （素材 tests/data/20261224_nameless_honor_open_page.png
      = .debug/images/BackToNormalWorldPlus_stuck_1798057338451.png）
之后 每日实训 / 差分宇宙 连锁失败（同一屏）。
根因：① 无名勋礼页加载 ~2s，点完「无名勋礼」0.46s 就查 tab ⇒ 没等到 ⇒ 漏掉
      「开启无名勋礼」按钮（该分支本来就有：`_click_tab_2`）；
      ② 兜底 ESC 写的 `btn_tap('escape')` —— pynput 只认 Key 成员名（'esc'）⇒
      `ValueError` 被 `except Exception: pass` 吞 ⇒ ESC 从没发出（11-13 的兜底一直空转）。

公开素材：
  · 20261224_nameless_honor_open_page.png    「开启无名勋礼」全屏页（卡住时的截图）
  · 20261224_nameless_honor_after_kaiqi.png  点「开启无名勋礼」后的 无名勋礼 主页（tab1/tab2 + 右上 X）

本文件钉住：
  · 素材上「开启无名勋礼」的 OCR 坐标落在区域矩形里（phone_menu.yml 与 _od_merged.yml）
  · `_honor_page_ready` 的判定（tab / 开启按钮 / 左上标题）
  · 状态机：点完「无名勋礼」→ 等无名勋礼页 →（有开启按钮就点）→ 点击任务；retry 带 wait
  · 返回普通大世界：看到开启按钮 ⇒ 点它；ESC 走 `controller.esc()` 而不是 'escape'
  · 键名守卫：AST 扫全仓 `btn_tap('字面量')`，字面量必须是单字符或 pynput Key 成员
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

ASSETS = _ROOT / "assets" / "game_data" / "screen_info"

#: 素材 20261224_nameless_honor_open_page.png 上 OCR 到的「开启无名勋礼」中心（1920x1080）
TEXT_XY_KAIQI = (1501, 778)
AREA = "无名勋礼-开启无名勋礼"


def _src(rel: str) -> str:
    return (_ROOT / rel).read_text(encoding="utf-8")


def _load(path: Path):
    yaml = pytest.importorskip("yaml")
    with open(path, encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def _find_rect(data, area_name=AREA):
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if node.get("area_name") == area_name:
                return node.get("pc_rect")
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return None


def test_fixtures_exist():
    d = _ROOT / "tests" / "data"
    for name in ("20261224_nameless_honor_open_page.png",
                 "20261224_nameless_honor_after_kaiqi.png"):
        f = d / name
        assert f.is_file(), "缺素材 %s" % name
        assert f.stat().st_size > 100_000, "素材 %s 太小" % name


@pytest.mark.parametrize("fname", ["phone_menu.yml", "_od_merged.yml"])
def test_rect_covers_kaiqi_text(fname):
    """素材上 OCR 到的「开启无名勋礼」中心必须落在区域矩形里（否则点了也没用）。"""
    rect = _find_rect(_load(ASSETS / fname))
    assert rect is not None, "%s 里找不到 %s" % (fname, AREA)
    x0, y0, x1, y1 = rect
    tx, ty = TEXT_XY_KAIQI
    assert x0 <= tx <= x1 and y0 <= ty <= y1, (
        "%s：素材 OCR 点 (%d,%d) 不在矩形 [%d,%d]-[%d,%d] 内" % (fname, tx, ty, x0, y0, x1, y1))


def test_honor_page_ready_checks(monkeypatch):
    from sr_od.application.nameless_honor import nameless_honor_app as nh
    from one_dragon.base.screen import screen_utils
    from one_dragon.base.screen.screen_utils import FindAreaResultEnum
    from sr_od.operations.menu import phone_menu_utils
    from sr_od.screen_state import common_screen_state

    state = {"tab1": None, "tab2": None, "title": False, "area": FindAreaResultEnum.FALSE}
    monkeypatch.setattr(phone_menu_utils, "get_nameless_honor_tab_pos",
                        lambda ctx, s, tab, alert=False: state["tab%d" % tab])
    monkeypatch.setattr(common_screen_state, "in_secondary_ui", lambda *a, **k: state["title"])
    monkeypatch.setattr(screen_utils, "find_area", lambda *a, **k: state["area"])
    ctx, scr = object(), object()

    assert nh._honor_page_ready(ctx, scr) is False, "什么都看不到 ⇒ 还没加载完"
    state["area"] = FindAreaResultEnum.TRUE
    assert nh._honor_page_ready(ctx, scr) is True, "「开启无名勋礼」页算到了"
    state["area"] = FindAreaResultEnum.FALSE
    state["tab2"] = object()
    assert nh._honor_page_ready(ctx, scr) is True, "主页 tab2 命中算到了"
    state["tab2"] = None
    state["tab1"] = object()
    assert nh._honor_page_ready(ctx, scr) is True, "主页 tab1 命中算到了"
    state["tab1"] = None
    state["title"] = True
    assert nh._honor_page_ready(ctx, scr) is True, "左上标题「无名勋礼」算到了"


def test_state_machine_waits_page_then_clicks_kaiqi():
    src = _src("src/sr_od/application/nameless_honor/nameless_honor_app.py")
    assert "def _wait_honor_page" in src and "node_max_retry_times=8" in src
    assert "@node_from(from_name='等无名勋礼页')" in src
    assert "round_retry('等无名勋礼页加载', wait=0.8)" in src
    assert "round_wait('已点「开启无名勋礼」，等无名勋礼页', wait=1.5)" in src
    assert "round_retry(NamelessHonorApp.STATUS_NO_ALERT, wait=0.8)" in src
    assert "_honor_page_ready(self.ctx, screen)" in src
    # 点完「开启无名勋礼」后不再 sleep+盲点一下（4.8 实测会落到奖励格子上）
    seg = src[src.index("def _click_tab_2"):src.index("def _claim_task")]
    assert "self.ctx.controller.click()" not in seg, "点完开启按钮后不许再盲点"


def test_back_to_normal_clicks_kaiqi_and_uses_controller_esc():
    src = _src("src/sr_od/operations/back_to_normal_world_plus.py")
    assert "btn_tap('escape')" not in src, "'escape' 不是 pynput 键名（ESC 发不出去）"
    assert "self.ctx.controller.esc()" in src
    assert "无名勋礼-开启无名勋礼" in src, "兜底要能识别并点「开启无名勋礼」"


def test_btn_tap_literal_names_are_pynput_keys():
    """全仓守卫：`btn_tap('字面量')` 的字面量必须是单字符或 pynput Key 成员名。

    2026-12-24 事故：`btn_tap('escape')`（pynput 只认 `esc`）⇒ ValueError 被吞 ⇒ ESC 空转。
    """
    from pynput.keyboard import Key
    from pynput.mouse import Button

    known = set(Key.__members__)
    mouse_buttons = set(Button.__members__)
    bad = []
    for p in (_ROOT / "src").rglob("*.py"):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except Exception:                       # noqa: BLE001
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Attribute) and f.attr == "btn_tap" and n.args:
                    a = n.args[0]
                    if isinstance(a, ast.Constant) and isinstance(a.value, str):
                        v = a.value
                        if (len(v) != 1 and v not in known
                                and not (v.startswith("mouse_") and v[6:] in mouse_buttons)):
                            bad.append("%s:%d btn_tap(%r)" % (p.relative_to(_ROOT), n.lineno, v))
    assert not bad, bad

# -*- coding: utf-8 -*-
"""一条龙条目上的 app 设置齿轮（作者 2026-12-26：「像绝区零那样，每个项目有设置按钮」）。

背景（研究结论）：
  · `AppRunCard` 本来就有 `setting_btn`（齿轮）；`OneDragonRunInterface._update_setting_btn_visibility()`
    按 `AppSettingManager.settable_app_ids` 显隐 —— 但本仓库此前没有任何 `*_app_setting.py`
    ⇒ `settable_app_ids` 为空 ⇒ 齿轮全被隐藏（所以星铁一条龙看不到齿轮，ZZZ 有）。
  · 框架按约定发现：app 目录（`plugin_dir = 工厂文件所在目录`）下 `*_app_setting.py` 里唯一的
    `AppSettingProvider` 子类；`app_id` + `setting_type`（INTERFACE=推二级页 / FLYOUT=弹窗）+ `get_setting_cls()`。
  · INTERFACE 路径 = `AppSettingManager._push_interface` → `PivotNavigatorInterface.push_setting_interface`
    → 要求当前子界面是 `PageStackWrapper`（`add_sub_interface(..., enable_page_stack=True)`）——
    否则**静默什么也不做**（第一次点齿轮只高亮、没反应就是这条）。

本次改动：
  · 新增 `src/sr_od/application/div_uni/div_uni_app_setting.py`（DivUniAppSettingProvider，INTERFACE）
  · 设置页复用 `DivUniSettingInterface`（标题「差分宇宙设置」；每周积分目标 / 跳过进场）
  · 删掉左侧导航「差分宇宙」整页（作者 A：只留 gear）
  · `SrOneDragonInterface` 的「一条龙运行」子界面加 `enable_page_stack=True`

素材（GUI 实测截图）：`D:\\_TOOL_DSH\\workbench\\choice_diag\\ui_shots\\gear_*.png`
"""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

APP_DIR = _ROOT / "src" / "sr_od" / "application" / "div_uni"
GUI_DIR = _ROOT / "src" / "sr_od" / "gui"


def test_provider_declared():
    from one_dragon_qt.services.app_setting.app_setting_provider import (
        AppSettingProvider,
        SettingType,
    )
    from sr_od.application.div_uni import div_uni_const
    from sr_od.application.div_uni import div_uni_app_setting as mod
    from sr_od.gui.interface.div_uni.div_uni_setting_interface import DivUniSettingInterface

    providers = [
        v for v in vars(mod).values()
        if isinstance(v, type) and issubclass(v, AppSettingProvider) and v is not AppSettingProvider
    ]
    assert len(providers) == 1, "一个 *_app_setting.py 里只能有一个 AppSettingProvider：%r" % providers
    p = providers[0]
    assert p.app_id == div_uni_const.APP_ID == "div_uni"
    assert p.setting_type == SettingType.INTERFACE
    assert p.get_setting_cls() is DivUniSettingInterface


def test_discovery_registers_div_uni():
    """模拟 factory_manager：plugin_infos 的 plugin_dir 指向 div_uni 目录 → discover 后 settable 含 div_uni。"""
    from one_dragon.base.operation.application.plugin_info import PluginInfo, PluginSource
    from one_dragon_qt.services.app_setting.app_setting_manager import AppSettingManager

    info = PluginInfo(app_id="div_uni", app_name="差分宇宙", default_group=True, plugin_dir=APP_DIR)
    fm = SimpleNamespace(plugin_dirs=[(APP_DIR.parent, PluginSource.BUILTIN)], plugin_infos=[info])
    mgr = AppSettingManager(SimpleNamespace(factory_manager=fm))
    mgr.discover()
    assert "div_uni" in mgr.settable_app_ids


def test_setting_interface_title_and_fields():
    """设置页：标题「差分宇宙设置」（推入的二级页不显示 push 标题 ⇒ 页内 SettingCardGroup 自己给）。"""
    src = (GUI_DIR / "interface" / "div_uni" / "div_uni_setting_interface.py").read_text(encoding="utf-8")
    assert "nav_text_cn='差分宇宙设置'" in src
    assert "SettingCardGroup(gt('差分宇宙设置'))" in src
    assert "weekly_score_target_adapter" in src
    assert "get_prop_adapter('skip_entry')" in src


def test_run_list_wrapped_for_pushed_setting():
    """「一条龙运行」子界面必须包 PageStackWrapper（enable_page_stack=True），否则齿轮 push 静默无效。"""
    src = (_ROOT / "src" / "sr_od" / "gui" / "interface" / "one_dragon" / "sr_one_dragon_interface.py").read_text(
        encoding="utf-8")
    assert "add_sub_interface(SrOneDragonRunInterface(self.ctx), enable_page_stack=True)" in src


def test_left_nav_div_uni_page_removed():
    """作者 A：删掉左侧导航「差分宇宙」整页，只留一条龙条目上的齿轮。"""
    assert not (GUI_DIR / "interface" / "div_uni" / "div_uni_interface.py").exists()
    assert not (GUI_DIR / "interface" / "div_uni" / "div_uni_run_interface.py").exists()
    full = (GUI_DIR / "sr_full_app.py").read_text(encoding="utf-8")
    assert "DivUniInterface" not in full
    assert "add_sub_interface(DivUniInterface" not in full

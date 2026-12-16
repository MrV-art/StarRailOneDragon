# -*- coding: utf-8 -*-
"""「点后复查」规范（2026-12-16 作者要求）—— `entry._click_text` 的离线回归.

实机事故（2026-12-16 12:44）：OCR 把「指南」框读偏到 (1229,796)（正确 (1341,795)），
`_click_text` 按框中心点空 ⇒ 界面没动 ⇒ 一路找「差分宇宙」白耗 10 秒才报错。
现在：点完必须复查；框漂就按新框重点；同一框还在（没生效）就再点；最多 max_clicks 次，
还不行 ⇒ warning + False（不许静默当成功）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))


def _env(monkeypatch, boxes):
    """boxes: 每次 find_element 依次返回的框（None = 找不到；序列耗尽后一直 None）。"""
    from sr_od.app.div_uni.m7a_port import entry as E

    seq = list(boxes)
    clicks = []

    def _find(*a, **k):
        return seq.pop(0) if seq else None

    class _In:
        def click_standard(self, x, y):
            clicks.append((x, y))

    monkeypatch.setattr(E.auto, "find_element", _find, raising=False)
    monkeypatch.setattr(E.auto, "_input", _In(), raising=False)
    return E, clicks


def _bx(cx, cy, w=40, h=20):
    return ((cx - w // 2, cy - h // 2), (cx + w // 2, cy + h // 2))


def test_click_then_text_gone(monkeypatch):
    E, clicks = _env(monkeypatch, [_bx(1341, 795), None])
    assert E._click_text("guide", timeout=3.0, interval=0.01, verify_wait=0.0) is True
    assert clicks == [(1341, 795)]


def test_click_box_moves_retries_with_new_box(monkeypatch):
    # 第一次框偏（1229）→ 点空；复查发现文字还在、但框移到了 1341 ⇒ 按新框重点 → 消失 ⇒ True
    E, clicks = _env(monkeypatch, [_bx(1229, 796), _bx(1341, 795), _bx(1341, 795), None])
    assert E._click_text("guide", timeout=3.0, interval=0.01, verify_wait=0.0) is True
    assert clicks == [(1229, 796), (1341, 795)]


def test_same_box_forever_fails_after_max_clicks(monkeypatch):
    b = _bx(1341, 795)
    E, clicks = _env(monkeypatch, [b, b, b, b, b, b, b])
    assert E._click_text("guide", timeout=3.0, interval=0.01, verify_wait=0.0, max_clicks=3) is False
    assert clicks == [(1341, 795)] * 3


def test_text_not_found_returns_false(monkeypatch):
    E, clicks = _env(monkeypatch, [])
    assert E._click_text("guide", timeout=0.2, interval=0.01, verify_wait=0.0) is False
    assert clicks == []


def test_source_has_verify_block():
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/entry.py").read_text(encoding="utf-8")
    assert "点后复查" in src
    assert "verify_wait" in src


def test_next_node_seen_counts_as_success_when_word_reappears(monkeypatch):
    """实机 22:14（作者 A）+ 22:46 修正（作者「先查」）：点「差分宇宙」成功换页 → 详情页**标题**里也有
    「差分宇宙」；旧逻辑判「框漂」→ 按标题再点 → 入口失败。预期下一个节点 = du_detail（「前往模拟宇宙」）；
    不能用「前往参与」——旷宇纷争页默认选中货币战争时，右下「前往参与」一直都在（探针 23:30 实拍）。"""
    from sr_od.app.div_uni.m7a_port import entry as E

    state = {"clicked": False}
    clicks = []

    def _find(text, kind="ocr", thr=0.85, **kw):
        if text == "差分宇宙":
            return _bx(211, 312) if state["clicked"] else _bx(364, 474)
        if text == "前往模拟宇宙":
            return _bx(790, 370) if state["clicked"] else None
        return None

    class _In:
        def click_standard(self, x, y):
            clicks.append((x, y))
            state["clicked"] = True

    monkeypatch.setattr(E.auto, "find_element", _find, raising=False)
    monkeypatch.setattr(E.auto, "_input", _In(), raising=False)
    assert E._click_text("divergent", timeout=3.0, interval=0.01, verify_wait=0.0) is True
    assert clicks == [(364, 474)], "成功换页后不该再按标题框点"


def test_next_seen_table_and_source():
    src = (ROOT / "src/sr_od/app/div_uni/m7a_port/entry.py").read_text(encoding="utf-8")
    assert "NEXT_SEEN" in src
    assert '"divergent": ("du_detail",)' in src
    assert '"du_detail": (("前往模拟宇宙",)' in src
    assert "NEXT_SEEN.get(key" in src, "点后复查必须先看预期下一个节点"


def test_out_of_range_box_rejected_without_click(monkeypatch):
    """★ 2026-12-16 实机 22:46：点「差分宇宙」的框中心竟是 (1323,1165)（y>1080，1920 屏外）。
    越界坐标不许点 —— 只 warning + 存帧 + 返回 False（不猜）。"""
    box = ((297, 456), (2349, 1874))          # 中心 = (1323, 1165)  ← 22:46 日志里的那对数
    E, clicks = _env(monkeypatch, [box] * 8)
    assert E._click_text("divergent", timeout=1.0, interval=0.01, verify_wait=0.0) is False
    assert clicks == [], "越界坐标绝不能点"

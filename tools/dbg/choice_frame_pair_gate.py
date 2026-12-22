# -*- coding: utf-8 -*-
"""静态闸门：选择页「选中 / 未选中」标定帧必须成对 + 被同一个测试引用（作者 2026-12-22 要求）。

由来（2026-12-22 run55 卡在选择页 13 分钟）：
    选中判据的正样本是**单帧** `tests/data/20261210-150926_choice_bless.jpg`，标签来自肉眼；
    它其实是「带青色高亮的**未选中**」状态（同一帧里「确认」按钮是灰的、禁用）。
    测试只断言「判据能复现我标的标签」→ 判据错了也全绿；实机里判成「已选中」→ 点卡 0 次 →
    确认按钮灰、点不动 → BLOCKED ×8。
    作者要求把「防止以后又单帧标定」做成**机械闸门**（本文件），而不只写规矩。

规则（只针对 `tests/data/` 下文件名里带 `choice` 的帧）：
    ① 名字（去扩展名）以 `_selected` 结尾的「选中标定帧」必须至少有 1 张以 `_unselected`
       结尾的对照帧，反之亦然（成对存在）；
    ② 引用这些帧的**每一个测试文件**里，必须同时引用 `_selected` 与 `_unselected`
       （成对进同一个测试 —— 同一页、同一次动作前后的前后帧）；
    ③ 每张带 `_selected` / `_unselected` 标签的 choice 帧都必须被至少一个测试引用。

    · 不以 `_selected` / `_unselected` 结尾的帧按「无标签」处理、不管：
      如 legacy `choice_selected_4k.png`（名字中段带 selected、stem 结尾是 _4k）与
      `20261222-182038_choice_bless_cyan_unselected_4k.jpg`（stem 结尾 _4k，是额外负样本）。
    · 真值纪律见 docs/工作规矩.md「视觉判据的『真值』必须来自被检对象之外」。

用法：
    python tools/dbg/choice_frame_pair_gate.py            # 闸门（pre-commit 用）
    python tools/dbg/choice_frame_pair_gate.py --selftest # 自测：造 3 种假场景验证闸门有牙
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _tag(name: str) -> str:
    """按 stem 结尾给 choice 帧贴标签：'selected' | 'unselected' | ''。"""
    if "choice" not in name.lower():
        return ""
    stem = Path(name).stem.lower()
    if stem.endswith("_unselected"):
        return "unselected"
    if stem.endswith("_selected"):
        return "selected"
    return ""


def _collect(data_dir: Path):
    """→ ({'selected': [Path], 'unselected': [Path]}, 无标签 choice 帧数)。"""
    tagged: dict[str, list[Path]] = {"selected": [], "unselected": []}
    untagged = 0
    if data_dir.is_dir():
        for f in sorted(data_dir.iterdir()):
            if not f.is_file():
                continue
            if "choice" not in f.name.lower():
                continue
            t = _tag(f.name)
            if t:
                tagged[t].append(f)
            else:
                untagged += 1
    return tagged, untagged


def _read_refs(test_files: list[Path], name: str) -> list[Path]:
    """哪些测试文件里出现了这个帧的文件名。"""
    return [t for t in test_files if name in t.read_text(encoding="utf-8", errors="replace")]


def check(data_dir: Path, test_files: list[Path]) -> list[str]:
    """跑三条规则，返回问题清单（空 = 通过）。"""
    problems: list[str] = []
    tagged, _untagged = _collect(data_dir)
    sel, unsel = tagged["selected"], tagged["unselected"]
    if sel and not unsel:
        problems.append(f"有 {len(sel)} 张 *_selected 帧，却没有 *_unselected 对照帧 ⇒ 单帧标定")
    if unsel and not sel:
        problems.append(f"有 {len(unsel)} 张 *_unselected 帧，却没有 *_selected 帧 ⇒ 不成对")

    for tag, frames in (("selected", sel), ("unselected", unsel)):
        for f in frames:
            refs = _read_refs(test_files, f.name)
            if not refs:
                problems.append(f"标定帧没被任何测试引用：{f.name}")
                continue
            other = "unselected" if tag == "selected" else "selected"
            for t in refs:
                txt = t.read_text(encoding="utf-8", errors="replace")
                if not any(Path(o.name).name in txt for o in tagged[other]):
                    problems.append(
                        f"{t.name} 引用了 {f.name}（{tag}），却没引用任何 {other} 对照帧"
                        " ⇒ 不是同一次动作前后成对验的")
    return problems


def _selftest() -> int:
    """造 3 种假场景：不成对 / 对但分在不同测试 / 对且在同一测试。闸门必须只放行第 3 种。"""
    import tempfile

    def _run_case(sel_ref: bool, unsel_ref: bool, same_test: bool, expect_fail: bool) -> bool:
        tmp = Path(tempfile.mkdtemp(prefix="choice_pair_gate_"))
        try:
            data = tmp / "data"
            tests = tmp / "tests"
            data.mkdir()
            tests.mkdir()
            (data / "x_choice_sel_selected.png").write_bytes(b"x")
            (data / "x_choice_sel_unselected.png").write_bytes(b"x")
            if unsel_ref and same_test:
                (tests / "test_one.py").write_text(
                    'A = "data/x_choice_sel_selected.png"\n'
                    'B = "data/x_choice_sel_unselected.png"\n', encoding="utf-8")
            else:
                (tests / "test_sel.py").write_text(
                    'A = "data/x_choice_sel_selected.png"\n', encoding="utf-8")
                (tests / "test_unsel.py").write_text(
                    'B = "data/x_choice_sel_unselected.png"\n', encoding="utf-8")
            if not unsel_ref:
                (data / "x_choice_sel_unselected.png").unlink()
                (tests / "test_one.py" if same_test else tests / "test_sel.py").write_text(
                    'A = "data/x_choice_sel_selected.png"\n', encoding="utf-8")
            problems = check(data, sorted(tests.glob("test_*.py")))
            ok = bool(problems) == expect_fail
            if not ok:
                print(f"  X 自测不符：expect_fail={expect_fail} 问题={problems}")
            return ok
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    ok = True
    ok &= _run_case(sel_ref=True, unsel_ref=False, same_test=True, expect_fail=True)    # 单帧
    ok &= _run_case(sel_ref=True, unsel_ref=True, same_test=False, expect_fail=True)    # 分开两个测试
    ok &= _run_case(sel_ref=True, unsel_ref=True, same_test=True, expect_fail=False)    # 成对同测
    print(f"  结果：{'PASS' if ok else 'FAIL'}（选择页标定帧成对闸门自测）")
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--selftest" in argv:
        return _selftest()
    data_dir = ROOT / "tests" / "data"
    test_files = sorted((ROOT / "tests").glob("test_*.py"))
    tagged, untagged = _collect(data_dir)
    problems = check(data_dir, test_files)
    if problems:
        print("  X 选择页标定帧闸门没过：")
        for p in problems:
            print("    -", p)
        print("    规矩：视觉判据的正负样本必须成对、同页、同一次动作前后，并进同一个测试"
              "（docs/工作规矩.md「视觉判据的『真值』必须来自被检对象之外」）")
        return 1
    print(f"  ✓ 选择页标定帧成对：selected {len(tagged['selected'])} 张 / "
          f"unselected {len(tagged['unselected'])} 张（无标签 choice 帧 {untagged} 张）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

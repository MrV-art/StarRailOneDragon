# -*- coding: utf-8 -*-
"""识别覆盖清单守卫：`docs/识别覆盖清单.md` ↔ `recog_report.GROUPS` 必须一致。

作者 2026-12-19：「想尽量覆盖，而不是等以后想起来忘了做哪些又来干」。
本文人维护；这条测试保证：✅ 的行都有组、组都在表里、⏳ 的行写清了素材在哪。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

DOC = _ROOT / "docs" / "识别覆盖清单.md"
REPORT = _ROOT / "tools" / "dbg" / "recog_report.py"


def _read_rows() -> list[list[str]]:
    rows = []
    for line in DOC.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| "):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 6 and cells[1] in ("✅", "⏳", "📚"):
            rows.append(cells)
    return rows


def _groups() -> set[str]:
    spec = importlib.util.spec_from_file_location("_recog_report_for_test", REPORT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return {g[0] for g in m.GROUPS}


def test_covered_rows_match_groups():
    covered = {r[2] for r in _read_rows() if r[1] == "✅"}
    groups = _groups()
    assert covered == groups, f"表里={sorted(covered)} GROUPS={sorted(groups)}"


def test_todo_rows_say_where_the_data_is():
    for r in _read_rows():
        if r[1] == "⏳":
            assert r[2] == "—", r
            assert r[3] and r[4], f"⏳ 行必须写清判据和素材：{r}"


def test_every_group_has_files_and_samples():
    """GROUPS 每一行的 set glob 与 samples.json 都真的存在（防写错路径/改名后忘改）。"""
    import glob as _glob

    spec = importlib.util.spec_from_file_location("_recog_report_for_test2", REPORT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for name, sets_glob, samples in m.GROUPS:
        assert _glob.glob(str(_ROOT / sets_glob)), f"{name}: set glob 无文件 {sets_glob}"
        assert (_ROOT / samples).is_file(), f"{name}: 缺 samples {samples}"

# -*- coding: utf-8 -*-
"""识别素材语料库回归（**通用**，一门一文件）。

数据：`tests/data/cases/<domain>.jsonl`（格式与规约见 `docs/识别素材规约.md`）
新增情形：`python tools/dbg/cases.py add ...`（或 harvest 自动采集）

dispatch 按 domain/kind 分派；新增域只需要在这里加一个分支 + 文档补一行。
"""
from __future__ import annotations

import glob
import json
import sys
from pathlib import Path

import pytest

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

CASES_DIR = _HERE / "data" / "cases"


def _load() -> list[dict]:
    rows: list[dict] = []
    for p in sorted(glob.glob(str(CASES_DIR / "*.jsonl"))):
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


ROWS = _load()
IDS = [f"{i:03d}-{r['domain']}-{r['kind']}-{str(r.get('note', ''))[:12]}" for i, r in enumerate(ROWS)]


def test_corpus_has_rows():
    assert len(ROWS) >= 40, f"语料库太小（{len(ROWS)} 条）：遇到新情形必须入库（docs/识别素材规约.md）"


def test_corpus_covers_manual_and_harvested():
    """正常情形与事故情形都要有（规约第 3 条：只收事故会得到偏差数据集）。"""
    kinds = {r.get("origin", "manual") for r in ROWS}
    assert "manual" in kinds, "没有任何人工确认的真值条目"
    assert len(ROWS) >= 10


@pytest.mark.parametrize("row", ROWS, ids=IDS)
def test_case(row):
    domain, kind = row["domain"], row["kind"]
    raw, want = row["raw"], row["expect"]

    if domain == "ocr":
        _check_ocr(kind, raw, want)
    elif domain == "vision":
        _check_vision(kind, raw, want)
    elif domain == "geometry":
        _check_geometry(kind, row)
    else:
        pytest.fail(f"未知 domain={domain!r}（见 docs/识别素材规约.md）")


# ----------------------------------------------------------------------
# ocr
# ----------------------------------------------------------------------
def _check_ocr(kind: str, raw: str, want):
    from sr_od.app.div_uni.m7a_port import runner as R

    if kind == "stage":
        got = R._parse_stage(R._norm_stage_text(raw))
        if want is None:
            assert got is None, f"{raw!r} 应为无效读，实际 {got}"
            return
        assert got is not None, f"{raw!r} 解析失败：{got}"
        assert (got[0], got[1]) == (want["cur"], want["total"]), f"进度数字错：{got} vs {want}"
        if "station" in want:
            assert got[3] == want["station"], f"区域名错：{got[3]!r} vs {want['station']!r}"
    elif kind == "state":
        from sr_od.app.div_uni.m7a_port import ui_flow as F

        assert F.classify(raw) == want, f"{raw[:40]!r} 状态判定不符（期望 {want}）"
    elif kind == "station_cards":
        import json as _j

        _rows = _j.loads(raw)
        _got = R._station_cards_from_rows([(t, x, y) for (t, x, y) in _rows])
        assert [n for (n, _rx, _ry) in _got] == want["names"], (
            f"站点卡类型读取不符：{_got} vs {want['names']}")
    elif kind == "text_hit":
        from sr_od.app.div_uni.m7a_port.ocr_text import normalize

        assert want["key"] in normalize(raw), f"归一化后未命中 {want['key']!r}"
    else:
        pytest.fail(f"未知 ocr/kind={kind!r}")


# ----------------------------------------------------------------------
# vision（模板/图标命中）
# ----------------------------------------------------------------------
def _check_vision(kind: str, raw: str, want):
    pytest.importorskip("cv2")
    cv2 = pytest.importorskip("cv2")
    from sr_od.app.div_uni.m7a_port import ui_icons as UI

    frame = _ROOT / str(want.get("frame", "")).replace("tests/", "tests/").replace("/", str(_ROOT / ""))
    cand = Path(want.get("frame", ""))
    frame = cand if cand.is_absolute() else (_ROOT / cand)
    if not frame.is_file():
        pytest.skip(f"缺帧：{frame}")
    img = cv2.imread(str(frame))
    assert img is not None

    if kind == "found_at":
        hit = UI.find_icon(raw, screen_bgr=img)
        assert hit is not None, f"{raw!r} 应命中但没找到（{frame.name}）"
        x, y, score = hit
        tol = int(want.get("tol", 25))
        assert abs(x - int(want["x"])) <= tol and abs(y - int(want["y"])) <= tol, (
            f"{raw!r} 命中位置偏了：({x},{y}) vs ({want['x']},{want['y']})")
        assert score >= float(want.get("min_score", UI.DEFAULT_THRESHOLD)), f"得分过低：{score:.3f}"
    elif kind == "absent":
        hit = UI.find_icon(raw, screen_bgr=img)
        assert hit is None, f"{raw!r} 不该命中却命中了：{hit}"
    else:
        pytest.fail(f"未知 vision/kind={kind!r}")


# ----------------------------------------------------------------------
# geometry（符号/幅度）
# ----------------------------------------------------------------------
def _check_geometry(kind: str, row: dict):
    if kind == "center_want_px":
        from sr_od.app.div_uni.m7a_port import camera_calib

        want = row["expect"]
        err = float(want["err"])
        width = int(want["width"])
        half = 0.25 * width
        want_px = max(-half, min(half, -err * 0.55))     # 与生产同一公式
        if want["sign"] == "+":
            assert want_px > 0, f"门在左（err={err}）应得到正位移，实际 {want_px}"
        elif want["sign"] == "-":
            assert want_px < 0, f"应得到负位移，实际 {want_px}"
        else:
            assert want_px == 0
        if want.get("count_sign"):
            counts = camera_calib.CameraGain(gain=0.9).counts_for_px(want_px)
            assert (counts < 0) if want["count_sign"] == "-" else (counts > 0), \
                f"counts 符号错：{counts}"
    else:
        pytest.fail(f"未知 geometry/kind={kind!r}")

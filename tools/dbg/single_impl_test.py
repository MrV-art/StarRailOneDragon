# -*- coding: utf-8 -*-
"""**L10：唯一实现检查**（作者 2026-11-30 要求：函数复用就好，用形参输入，不许再犯）

由来（真实事故）：
  `_rotate_feature_to_center(getter, ...)` 本来就是"目标由形参注入"的居中机器，
  门居中传门检测器即可。但我为了省事又写了 `_center_on_candidate()`，
  于是"居中"这个意图有了**两个实现**：一个能收敛（门那套），一个符号写反（我新写的）
  ⇒ 事件永远转错方向、走近 timeout ⇒ 作者连问"你怎么又做了一个？"

检查（读 `docs/唯一实现登记表.md`）：
  R2  源码里出现**新的**"实现类"函数名（命中「禁止新建关键词」、又不在「允许名单」）
      ⇒ FAIL，并提示"给唯一实现加形参"
  R3  几何魔数只允许出现在白名单函数里（`* 120` / `shape[1] / 2` 等）
  --selftest：内存里造一个"第二个居中函数"，验证 R2 真的能 FAIL

注意：允许名单里的都是**历史层的包装/原语**（例如 `_turn_camera` 是 `_turn_ctx` 的底层）。
新代码要加进名单必须改登记表 —— 那是一次显眼 diff，等于强制"先审后写"。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port"
REGISTRY = ROOT / "docs" / "唯一实现登记表.md"

#: 只看当前在用的实现文件；`divergent_universe.py` 是旧版流程（已不在主链路）
SCAN_FILES = ("runner.py", "move_policy.py", "door_tracker.py", "door_projective.py")

#: R3 魔数白名单（与登记表一致）
MAGIC_ALLOWED = {
    "deg120": {"_turn_camera", "_turn_ctx", "_add", "_exit_door_strict"},
    "screen_center": {"_rotate_feature_to_center"},
}
#: R4：_turn_ctx 调用里不许出现数字字面量（角度只能来自 TURN_PARAMS / _turn_step）
TURN_CTX_LITERAL = re.compile(r"_turn_ctx\([^)]*,\s*-?\d+(?:\d|\.)*\s*(?:/|,|\))")

MAGIC_PATTERNS = {
    "deg120": re.compile(r"\*\s*120(?:\.0)?\b"),
    "screen_center": re.compile(r"shape\[1\]\s*/\s*2"),
}


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def load_registry(path: Path = REGISTRY) -> list[tuple[str, str, set[str], list[str]]]:
    """解析登记表 -> [(意图, 唯一实现, 允许名单, 禁止关键词)]"""
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = _cells(line)
        if len(cells) < 4:
            continue
        intent, impl, allowed, kw = cells[0], cells[1], cells[2], cells[3]
        if intent in ("意图", "魔数") or set(intent) <= {"-", ":", " "}:
            continue
        names = {n.strip().strip("`") for n in re.split(r"[,，]", allowed) if n.strip()}
        impl_name = impl.strip("`").strip()
        names.add(impl_name)
        keys = [k.strip() for k in re.split(r"[,，/\s]+", kw) if k.strip()]
        rows.append((intent, impl_name, names, keys))
    return rows


def load_magic(path: Path = REGISTRY) -> dict[str, set[str]]:
    """解析「几何魔数白名单」表：| `* 120`（dx→角度） | `_turn_camera`, `_turn_ctx` |"""
    if not path.is_file():
        return {}
    out: dict[str, set[str]] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        cells = _cells(line) if line.strip().startswith("|") else []
        if len(cells) < 2:
            continue
        key = "deg120" if "* 120" in cells[0] else ("screen_center" if "shape[1]" in cells[0] else None)
        if key is None:
            continue
        names = {n.strip().strip("`") for n in re.split(r"[,，]", cells[1]) if n.strip()}
        names = {n for n in names if re.fullmatch(r"\w+", n)}   # 只收纯标识符
        if names:
            out[key] = names
    return out


def _defs_with_owner(src: str) -> list[tuple[int, str, str]]:
    """返回 [(行号, 函数名, 最内层所属函数名)] —— 用缩进栈算最内层 def。"""
    stack: list[tuple[int, str]] = []
    out = []
    for i, ln in enumerate(src.splitlines(), 1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        indent = len(ln) - len(ln.lstrip())
        while stack and indent <= stack[-1][0]:
            stack.pop()
        m = re.match(r"\s*def (\w+)\(", ln)
        if m:
            out.append((i, m.group(1), stack[-1][1] if stack else ""))
            stack.append((indent, m.group(1)))
            continue
        out.append((i, "", stack[-1][1] if stack else ""))
    return out


def scan(rows, magic: dict[str, set[str]], files=SCAN_FILES, target: Path | None = None) -> list[str]:
    target = target or TARGET
    bad: list[str] = []
    for fname in files:
        path = target / fname
        if not path.is_file():
            continue
        src = path.read_text(encoding="utf-8")
        defs: dict[str, str] = {}
        for _ln, name, _owner in _defs_with_owner(src):
            if name:
                defs.setdefault(name, fname)
        for intent, impl, allowed, keys in rows:
            for name, where in defs.items():
                if name in allowed:
                    continue
                low = name.lower()
                if any(k.lower() in low for k in keys):
                    bad.append(f"{where}::{name}() 是「{intent}」的**新**实现"
                               f"（唯一实现是 {impl}()；请给它加形参，别另写）")
        src_lines = src.splitlines()
        for ln, name, owner in _defs_with_owner(src):
            if name:
                continue                      # 只看**普通代码行**（def 行没有魔数语义）
            line = src_lines[ln - 1]
            if not line.strip() or line.strip().startswith("#"):
                continue
            # R3：魔数只允许出现在白名单函数里；用"最内层函数名"，匿名/闭包用空串
            for key, pat in MAGIC_PATTERNS.items():
                if pat.search(line) and owner not in magic.get(key, MAGIC_ALLOWED[key]):
                    bad.append(f"{fname}:{ln} [{owner or '模块层'}] 出现魔数 {key}，"
                               f"只允许在 {sorted(magic.get(key, MAGIC_ALLOWED[key]))} 里")
            # R4：_turn_ctx 调用里数字字面量
            if TURN_CTX_LITERAL.search(line) and "def _turn_ctx" not in line:
                bad.append(f"{fname}:{ln} [{owner or '模块层'}] _turn_ctx() 里出现数字字面量 ⇒ "
                           f"固定角度必须用 _turn_step(reason, scope)，参数只能来自 TURN_PARAMS")
            # R5（作者 2026-11-30 裁定 A：符号错第二次了）dx 算法唯一
            #   除 _dx_for_want 外，任何地方都不许自己拿 _TURN_DX_PER_PX 做乘法
            if ("_TURN_DX_PER_PX" in line
                    and owner != "_dx_for_want"
                    and not line.strip().startswith("global ")
                    and "def _dx_for_want" not in line):
                if re.search(r"_TURN_DX_PER_PX\s*\*|\*\s*_TURN_DX_PER_PX", line):
                    bad.append(f"{fname}:{ln} [{owner or '模块层'}] 自己算 dx ⇒ "
                               f"必须调用 _dx_for_want(want_px)（dx 的唯一算法）")
    return bad


def _selftest() -> int:
    rows = [("居中（任何目标）", "_rotate_feature_to_center",
             {"_rotate_feature_to_center"}, ["center", "居中"])]
    magic = {"deg120": {"_turn_camera"}, "screen_center": {"_rotate_feature_to_center"}}
    fake_dir = ROOT / "debug" / "_single_impl_selftest"
    fake_dir.mkdir(parents=True, exist_ok=True)
    (fake_dir / "runner.py").write_text(
        "def _rotate_feature_to_center(getter):\n    return getter()\n\n"
        "def _center_event_by_math(box):\n    return box\n", encoding="utf-8")
    try:
        bad = scan(rows, magic, files=("runner.py",), target=fake_dir)
    finally:
        try:
            (fake_dir / "runner.py").unlink()
            fake_dir.rmdir()
        except OSError:
            pass
    if any("_center_event_by_math" in b for b in bad):
        print("  OK 自测：故意写的第二个居中函数被拦住了")
        return 0
    print(f"  X 自测失败：第二个居中函数没被拦住（结果={bad}）")
    return 1


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--selftest" in sys.argv:
        return _selftest()
    rows = load_registry()
    if not rows:
        print(f"  X 读不到唯一实现登记表：{REGISTRY}")
        return 1
    bad = scan(rows, load_magic())
    if bad:
        for b in bad:
            print(f"  X {b}")
        print("  结果：FAIL")
        return 1
    print(f"  OK {len(rows)} 个意图：源码里没有新增的第二个实现，几何魔数都在白名单位置")
    print("  结果：PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

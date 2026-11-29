# -*- coding: utf-8 -*-
"""闸门自测（变异测试的替代品）：**故意把代码改坏，验证每道闸门真的会红**。

背景 2026-11-29：
    · mutmut 在 Windows 上不可用（依赖 Unix-only 的 `resource` 模块）；
    · mutatest 在本机 3.11 装上了，但它的 `subprocess.run(test_cmds)` 在 Windows 上把
      整条命令当程序名，`CreateProcess` 直接 FileNotFoundError（上游 Windows 兼容 bug）。
    所以自己实现一个**够用**的变异测试：只变异"我们关心且闸门应该抓到"的三类缺陷，
    每类都拿真实闸门去跑，闸门必须报错（非 0 退出）才算"有牙"。

三类变异（与今天的真实事故一一对应）：
    1. 把昂贵函数塞回热 while 循环        → latency_lint 必须 ERROR
    2. 把"走门"排到"开怪"之前            → stage_order_test 必须 FAIL
    3. 名牌模板阈值改成 0.0（永不命中）    → enemy_detect_test 必须 FAIL

用法：
    .venv\\Scripts\\python.exe tools/dbg/gate_selftest.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.is_file():
    PY = Path(sys.executable)

RUNNER = ROOT / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "runner.py"


def _run(args: list[str], env_extra: dict | None = None) -> tuple[int, str]:
    import os

    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    cp = subprocess.run(
        [str(PY), *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        cwd=str(ROOT),
    )
    return cp.returncode, ((cp.stdout or "") + (cp.stderr or ""))


def _mutate(src: str, kind: str) -> str | None:
    """返回被故意改坏的源码；改不动返回 None（说明变异点已漂移）。"""
    if kind == "hot_loop_ocr":
        # 在走位循环里塞一个昂贵调用
        old = "                if _see_enemy_fast():"
        new = "                if _see_enemy_ocr() or _see_enemy_fast():"
        return src.replace(old, new, 1) if old in src else None

    if kind == "order_reversed":
        # 交换：把 _walk_f_gated 的调用移到 _battle_engage_by_z 之前
        # 锚点随代码演进：现在开怪调用前多了 `_cleared` 判断
        m1 = src.find("        if (not _cleared) and _battle_engage_by_z(self):")
        if m1 < 0:
            m1 = src.find("        if _battle_engage_by_z(self):")
        m2 = src.find("    try:\n        if _walk_f_gated(")
        if m1 < 0 or m2 < 0 or m1 > m2:
            return None
        eng = src[m1:m2]
        # 粗暴版：把开怪那段整体挪到文件末尾的注释里，等价于"走门在开怪之前"
        return src[:m1] + src[m2:] + "\n# mutated: engage removed from order\n" + eng

    if kind == "threshold_zero":
        return re.sub(r"ENEMY_TPL_THRESHOLD = [0-9.]+",
                      "ENEMY_TPL_THRESHOLD = 0.0", src, count=1) if "ENEMY_TPL_THRESHOLD" in src else None

    return None


CASES = [
    ("hot_loop_ocr", ["tools/dbg/latency_lint.py"], "latency_lint"),
    ("order_reversed", ["tools/dbg/stage_order_test.py"], "stage_order_test"),
    ("threshold_zero", ["tools/dbg/enemy_detect_test.py"], "enemy_detect_test"),
]


def main() -> int:
    src = RUNNER.read_text(encoding="utf-8")
    ok = True
    for kind, gate_args, gate_name in CASES:
        mutated = _mutate(src, kind)
        if mutated is None:
            print(f"  [SKIP] 变异点漂移：{kind}（闸门 {gate_name} 无法自测）")
            ok = False
            continue
        tmpdir = Path(tempfile.mkdtemp(prefix="gate_mut_"))
        tmp = tmpdir / "runner.py"
        tmp.write_text(mutated, encoding="utf-8")
        try:
            # 闸门要么支持路径参数，要么靠 ENV 指路
            args = list(gate_args)
            if gate_name != "enemy_detect_test":
                args = [args[0], str(tmp)]
            rc, out = _run(args, env_extra={"DU_RUNNER_PATH": str(tmp)})
            caught = rc != 0
            ok &= caught
            print(f"  [{'OK' if caught else 'FAIL'}] {gate_name}: 变异 {kind} "
                  f"{'被抓住（有牙）' if caught else '没抓住（闸门无牙！）'}")
            if not caught:
                print("       " + out.strip().splitlines()[-1][:160] if out.strip() else "")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    print(f"  结果：{'PASS' if ok else 'FAIL'}（闸门自测）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

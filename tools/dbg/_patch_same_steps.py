# -*- coding: utf-8 -*-
"""C · 连续 N 步结论完全相同 ⇒ 判卡住并强制重置（作者裁定 C）。"""
import io
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
RP = r"D:\_GAME_miHoYo_StarRail_OneDragon\src\sr_od\app\div_uni\m7a_port\runner.py"
raw = io.open(RP, encoding="utf-8", newline="").read()
crlf = "\r\n" in raw
s = raw.replace("\r\n", "\n")

OLD = '''        if _step_ok:
            _decide("dispatch", station=station, handler="step_once", cur=cur, total=total)
            if getattr(self, "process_stage", False):
                log.info("本区域处理完成（process_stage=True）⇒ 交给单步继续走门")
            time.sleep(0.4)
            quiet += 1
            continue'''
NEW = '''        if _step_ok:
            _decide("dispatch", station=station, handler="step_once", cur=cur, total=total)
            if getattr(self, "process_stage", False):
                log.info("本区域处理完成（process_stage=True）⇒ 交给单步继续走门")
            # ★ 2026-12-02（作者裁定 C）：**连续 N 步结论完全相同 ⇒ 判卡住**。
            #   单看"FSM 状态没变"不够（实测走近门时状态恒为 HUNTING_DOOR，被误判卡住）；
            #   反过来"每步结论都一模一样"（同一条搜索/同一句报错）才是真没进展。
            #   归一化：去掉 flow#序号、帧名、数字（门宽/坐标每步都会变，不算结论变化）。
            _sig_txt = re.sub(r"flow#\\d+|\\[\\d+_\\d+\\.jpg\\]|\\d+(?:\\.\\d+)?", "#", _step_out or "")
            if _sig_txt == _prev_step_sig:
                _same_steps += 1
            else:
                _prev_step_sig, _same_steps = _sig_txt, 1
            if _same_steps >= SAME_STEP_LIMIT:
                log.warning("连续 %d 步结论完全相同（%s…）⇒ 判定卡住，强制重置位置",
                            _same_steps, (_step_out or "")[:60])
                _same_steps = 0
                _prev_step_sig = ""
                try:
                    _re_ok2 = bool(self.process_re_enter())
                except Exception as exc:         # noqa: BLE001
                    log.warning("（连续同结论）重置失败：%s: %s", type(exc).__name__, exc)
                    _re_ok2 = False
                log.info("（连续同结论）重置结果：%r", _re_ok2)
                machine.restart_clock()
                last_key = None
            time.sleep(0.4)
            quiet += 1
            continue'''
assert s.count(OLD) == 1, f"anchor {s.count(OLD)}"
s = s.replace(OLD, NEW, 1)

# 初始化计数器（在 stuck_hits = 0 之后）
OLD2 = '''    stuck_hits = 0'''
NEW2 = '''    stuck_hits = 0
    #: 连续"结论完全相同"的步数（作者裁定 C：达到 SAME_STEP_LIMIT 判卡住）
    _same_steps = 0
    _prev_step_sig = ""'''
assert s.count(OLD2) == 1, f"init anchor {s.count(OLD2)}"
s = s.replace(OLD2, NEW2, 1)

# 常量 + re 导入
OLD3 = '''_LAST_BATTLE_AREA = False'''
NEW3 = '''_LAST_BATTLE_AREA = False

#: 2026-12-02（作者裁定 C）：连续这么多步"结论完全相同"⇒ 判卡住并强制重置位置。
#: 与 fsm 的"状态时限"互补：时限治"长时间同一状态"，本判据治"一直重复同一结论"。
SAME_STEP_LIMIT = 8'''
assert s.count(OLD3) == 1
s = s.replace(OLD3, NEW3, 1)

io.open(RP, "w", encoding="utf-8", newline="").write(s.replace("\n", "\r\n") if crlf else s)
print("  [OK] C：连续 8 步同结论 ⇒ 强制重置（SAME_STEP_LIMIT）")

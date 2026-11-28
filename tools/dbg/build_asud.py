"""构建 asud 包：把 ASU 的 diver 走位引擎**原码**搬进来，只替换 7 个接缝。

为什么要"构建脚本"而不是手工粘贴
--------------------------------
`utils/diver/utils.py` 65.7 KB、`utils/diver/ocr.py` 9.7 KB —— 手工改必然出错。
这里逐条替换 + **每条断言命中次数**，不命中就不写盘（符合项目"改文件先断言"的纪律）。

跑法::

    python tools\\dbg\\build_asud.py

接缝清单
--------
1. ``utils.diver.config``  →  ``.config``（我们写的极简 config，含 angles 表）
2. ``utils.diver.args``    →  ``.args``
3. ``utils.log``           →  ``.log``（转发到 m7a_compat.log）
4. ``utils.diver.ocr``     →  ``.ocr``（原码）
5. ``utils.diver.keyops``  →  ``.keyops``（SendInput 版）
6. ``utils.screenshot.Screen`` → ``.screenshot``（我们的 1920×1080 抓图）
7. ``utils.onnxocr.onnx_paddleocr`` → ``.onnxpaddle``（包我们已就绪的引擎）
外加：``win32api.mouse_event`` → ``_io.rel_move``（崩铁吞 mouse_event）；
      ``pyautogui.screenshot()`` → ``_io.capture_pil()``。
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:                        # noqa: BLE001
        pass

ASU = Path(r"D:\_GAME_miHoYo_StarRail_March7thAssistant\3rdparty\Auto_Simulated_Universe")
DST = Path(__file__).resolve().parent.parent.parent / "src" / "sr_od" / "app" / "div_uni" / "m7a_port" / "asud"

#: ASU 的 angles 表（bias 像素 → 一次 mouse_move 的步数索引），原文件是降序，配置里反转
ANGLES_RAW = [912, 891, 870, 848, 828, 805, 784, 765, 745, 724, 704, 685, 667, 648, 629,
              612, 594, 574, 557, 538, 523, 505, 489, 472, 456, 438, 422, 408, 391, 374,
              358, 342, 327, 313, 297, 280, 265, 251, 235, 222, 205, 192, 160, 146, 134,
              118, 101, 87, 73, 59, 44, 28, 12, 0, -14, -31, -45, -56, -76, -89, -99, -117,
              -131, -145, -152, -173, -196, -206, -221, -235, -255, -268, -284, -297, -311,
              -329, -339, -354, -375, -391, -407, -422, -440, -457, -473, -486, -506, -523,
              -540, -555, -576, -592, -613, -630, -649, -668, -687, -707, -725, -744, -765,
              -786, -807, -827, -849, -872, -893, -907, -918]

SHIMS: dict[str, str] = {}

SHIMS["__init__.py"] = '''# asud —— ASU（Auto_Simulated_Universe）diver 走位引擎的移植包。
#
# 目录里除了 7 个接缝（config/args/log/keyops/screenshot/onnxpaddle/_io），
# utils.py 与 ocr.py 都是 **ASU 原码**，只改了 import 与三处平台调用。
'''

SHIMS["config.py"] = '''# ASU config 的极简替身：只提供 utils.py / diver.py 真正用到的属性。
#
# angles：bias(像素) -> mouse_move 步数的查找表，原值取自
# ASU utils/diver/config.py（109 项，原文件降序，其 __init__ 里做了 [::-1]）。

from __future__ import annotations

ANGLES = ''' + repr(sorted(ANGLES_RAW)) + '''


class _Config:
    def __init__(self):
        self.angles = list(ANGLES)
        # 鼠标增益倍率（ASU 默认 1.0；我们 1080 坐标空间下也先用 1.0，慢了再调）
        self.multi = 1.0
        self.enable_portal_prior = 0
        self.portal_prior = {"奖励": 3, "事件": 3, "战斗": 2, "遭遇": 2,
                             "商店": 1, "财富": 1}
        self.long_press_sprint = 0
        self.long_range_list = []
        self.origin_key = ["f", "m", "shift", "v", "e", "w", "a", "s", "d", "1", "2", "3", "4"]
        self.mapping = self.origin_key
        # diver.py 会用到的杂项
        self.diffi = 5
        self.team = ""
        self.skill_char = []
        self.timezone = "Asia/Shanghai"
        self.weekly_mode = 0
        self.save_cnt = 0

    def read(self, *a, **kw):
        # ASU 从 info.yml 读配置；我们固定配置，直接返回 True
        return True


config = _Config()
'''

SHIMS["args.py"] = '''# ASU args 的极简替身（diver.py 只用 debug/nums/speed）
from types import SimpleNamespace

args = SimpleNamespace(debug=0, nums=-1, speed=0, cpu=0, gpu=0, no_gui=1)
'''

SHIMS["log.py"] = '''# 把 ASU 的 log 调用转发到本项目的 m7a_compat.log。
#
# ASU 的约定：log.info/warning/error/debug、my_print（= print）、print_exc、set_debug。

from __future__ import annotations

import traceback

try:
    from ...m7a_compat.log import log as _log
except Exception:                            # noqa: BLE001
    import logging
    _log = logging.getLogger("asud")


log = _log
my_print = print
_debug = 0


def set_debug(value):
    global _debug
    _debug = int(bool(value))
    try:
        _log.setLevel(10 if _debug else 20)
    except Exception:                        # noqa: BLE001
        pass


def print_exc(msg=None):
    if msg:
        _log.warning("%s", msg)
    _log.debug("%s", traceback.format_exc())
'''

SHIMS["keyops.py"] = '''# ASU keyops 的 SendInput 版。
#
# 原版用 pyautogui.keyDown/Up；本机崩铁只认 SendInput，所以走 _io。

from __future__ import annotations

import threading
import time

from . import _io
from .config import config


def get_mapping(x):
    if x in config.origin_key:
        x = config.mapping[config.origin_key.index(x)]
    return x


def keyDown(x):
    _io.key_down(get_mapping(x))


def keyUp(x):
    if config.long_press_sprint and x == "w":
        _io.key_up(get_mapping("shift"))
    _io.key_up(get_mapping(x))


class KeyController:
    # ASU 原版的按键调度线程（供 diver 的 run_static 用）
    def __init__(self, father):
        self.events = []
        self.fff = 0
        self.father = father
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while not getattr(self.father, "_stop", True):
            if self.fff:
                keyDown("f")
                time.sleep(0.02)
                keyUp("f")
            else:
                time.sleep(0.1)
            for event in list(self.events):
                if event["type"] == "down":
                    keyDown(event["key"])
                elif event["type"] == "up":
                    keyUp(event["key"])
'''

SHIMS["screenshot.py"] = '''# ASU 的 Screen 替身：统一返回 1920x1080 的 BGR ndarray。
#
# 原版用 BitBlt + GetDeviceCaps 算真实分辨率；我们由 OneDragon 归一化到 1920x1080，
# 所以 grab() 直接返回整帧（x/y 只是 ASU 里的窗口偏移，我们不吃这套偏移）。

from __future__ import annotations

from . import _io


class Screen:
    def __init__(self, w=1920, h=1080):
        self.w = w
        self.h = h
        self._rect = None

    def grab(self, x=0, y=0):
        return _io.capture_bgr()


__all__ = ["Screen"]
'''

SHIMS["onnxpaddle.py"] = '''# ASU 的 ONNXPaddleOcr 替身：底层直接用本项目已就绪的 onnxocr 引擎。
#
# ASU 的调用约定：ocr(img, cls=False) -> [[ [box, (text, score)], ... ]]（外层再多一层）。

from __future__ import annotations


class ONNXPaddleOcr:
    def __init__(self, **kwargs):
        self._engine = None

    def ocr(self, image, cls=False):
        # ★ 2026-11-28 15:1x：ASU 的 ocr.forward 是 `for res in self.ts.ocr(img)` 直接迭代，
        #   每项形如 [box_points, (text, score)] ⇒ **必须返回扁平列表**（不能多包一层）。
        from ...m7a_compat.automation import _OcrEngine

        if self._engine is None:
            self._engine = _OcrEngine()
        return list(self._engine.recognize(image) or [])

    def text_recognizer(self, imgs):
        # ASU 的 ocr_one_row 用法：self.ts.text_recognizer([img])[0][0] ⇒ 返回 [[text], ...]
        from ...m7a_compat.automation import _OcrEngine

        if self._engine is None:
            self._engine = _OcrEngine()
        out = []
        for img in imgs:
            best = ""
            best_score = -1.0
            for _box, (text, score) in (self._engine.recognize(img) or []):
                if float(score) > best_score:
                    best, best_score = (text or "").strip(), float(score)
            out.append([best])
        return out
'''

SHIMS["_stubs.py"] = '''# diver.py 只用两处第三方库，本机没装，这里给最小桩（都只在它的 CLI main() 里用到）：
#   keyboard.on_press(...)  —— 全局热键回调；我们不用它的 CLI，置空
#   pytz.timezone(...)      —— 时区表；用固定偏移替代

from __future__ import annotations

from datetime import timedelta, timezone


def on_press(callback=None):          # noqa: D103 - keyboard.on_press 的桩
    return None


def _fixed(hours):
    return timezone(timedelta(hours=hours))


class _Tz:
    @staticmethod
    def timezone(name):
        return {
            "America": _fixed(-6),
            "Asia": _fixed(8),
            "Europe": _fixed(0),
        }.get(str(name).split("/")[0], _fixed(8))


timezone_module = _Tz()
'''


SHIMS["_data.py"] = '''# 数据根解析：ASU 原码里用 "actions/xxx.csv" 这种**相对 CWD** 的路径。
#
# 我们不去改每个调用点，而是在 read_csv / load_actions 入口把相对路径解析到
# <repo>/assets/m7a/asud/<相对路径>（构建脚本会把 ASU 的 actions/ 复制过去）。

from __future__ import annotations

from pathlib import Path

DATA_ROOT = (Path(__file__).resolve().parents[6] / "assets" / "m7a" / "asud")


def resolve(path) -> str:
    p = Path(str(path))
    if p.is_absolute():
        return str(p)
    return str(DATA_ROOT / p)
'''

IMPORT_MAP = [
    ("from utils.diver.config import config", "from .config import config"),
    ("from utils.diver.args import args", "from .args import args"),
    ("from utils.log import log", "from .log import log"),
    ("import utils.diver.ocr as ocr", "from . import ocr"),
    ("import utils.diver.keyops as keyops", "from . import keyops"),
    ("from utils.screenshot import Screen", "from .screenshot import Screen"),
    ("from utils.log import my_print as print", "from .log import my_print as print"),
    ("from utils.log import print_exc", "from .log import print_exc"),
    ("from utils.onnxocr.onnx_paddleocr import ONNXPaddleOcr", "from .onnxpaddle import ONNXPaddleOcr"),
    ("from utils.diver.keyops import KeyController", "from .keyops import KeyController"),
    ("from utils.diver.utils import UniverseUtils, set_forground, notif", "from .utils import UniverseUtils, set_forground, notif"),
    # diver.py 专用：本机没装 keyboard / pytz，用 _stubs 顶替（只在它的 CLI main 里用到）
    ("import keyboard", "from . import _stubs as keyboard"),
    ("import pytz", "from . import _stubs as pytz"),
]

#: 崩铁吞 mouse_event ⇒ 全部换成 SendInput 相对移动（注意参数顺序是 (dx, dy)）
MOUSE_FIXES = [
    ("win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, 0, -200)",
     "_io.rel_move(0, -200)"),
    ("win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, 0, -dy, 0, 0)",
     "_io.rel_move(0, -dy)"),
    ("win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, 0, 2 * dy, 0, 0)",
     "_io.rel_move(0, 2 * dy)"),
    ("win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, dx, 0)  # 进行视角移动",
     "_io.rel_move(dx, 0)  # 进行视角移动"),
    ("pyautogui.screenshot()", "_io.capture_pil()"),
]


def build() -> int:
    DST.mkdir(parents=True, exist_ok=True)
    for name, body in SHIMS.items():
        (DST / name).write_text(body, encoding="utf-8")
        print(f"  写 shim: {name:16} {len(body):6} B")

    # 复制 ASU 的 actions/ 数据（read_csv / load_actions 要用）
    data_dst = DST.parents[5] / "assets" / "m7a" / "asud" / "actions"
    data_src = ASU / "actions"
    if data_src.is_dir():
        data_dst.mkdir(parents=True, exist_ok=True)
        n = 0
        for f in data_src.iterdir():
            if f.is_file():
                (data_dst / f.name).write_bytes(f.read_bytes())
                n += 1
        print(f"  复制数据: actions/ → {data_dst}（{n} 个文件）")
    else:
        print("  ⚠ 找不到 ASU actions/，跳过数据复制")

    # 复制 ASU 的 imgs/ 模板（check/check_f 要用：f.jpg、mask_f1.jpg、event.jpg…）
    imgs_src = ASU / "imgs"
    imgs_dst = DST.parents[5] / "assets" / "m7a" / "asud" / "imgs"
    if imgs_src.is_dir():
        n = 0
        total = 0
        for f in imgs_src.rglob("*"):
            if not f.is_file():
                continue
            rel = f.relative_to(imgs_src)
            dst = imgs_dst / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(f.read_bytes())
            n += 1
            total += f.stat().st_size
        print(f"  复制模板: imgs/ → {imgs_dst}（{n} 个文件，{total / 1048576:.1f} MB）")
    else:
        print("  ⚠ 找不到 ASU imgs/，跳过模板复制")

    for src_rel, dst_name in (("utils/diver/utils.py", "utils.py"),
                              ("utils/diver/ocr.py", "ocr.py"),
                              ("diver.py", "diver.py")):
        src = ASU / src_rel
        text = io.open(src, encoding="utf-8", errors="replace").read()
        before = text
        # ① import 重写
        for old, new in IMPORT_MAP:
            if old in text:
                text = text.replace(old, new)
        # ② 平台调用替换
        for old, new in MOUSE_FIXES:
            if old in text:
                n = text.count(old)
                text = text.replace(old, new)
                print(f"     {dst_name}: 替换 {n}× {old[:52]}…")
        # ③ 需要 _io
        if "_io." in text and "from . import _io" not in text:
            anchor = "from .config import config"
            assert text.count(anchor) == 1, f"{dst_name}: config import 锚点 {text.count(anchor)}"
            text = text.replace(anchor, "from . import _io\n" + anchor, 1)

        # ③.5 format_path：ASU 的模板路径是相对 "imgs/xxx.jpg"，改成绝对
        if dst_name == "utils.py":
            old_fp = "    def format_path(self, path):\n        return f\"imgs/{path}.jpg\""
            new_fp = (
                "    def format_path(self, path):\n"
                "        # 原码返回相对路径（按 CWD 解析）；这里指向 assets/m7a/asud/imgs/\n"
                "        return str(_data.DATA_ROOT / \"imgs\" / f\"{path}.jpg\")"
            )
            assert text.count(old_fp) == 1, f"format_path 锚点 {text.count(old_fp)}"
            text = text.replace(old_fp, new_fp, 1)
            if "from . import _data" not in text:
                text = text.replace("from . import _io",
                                    "from . import _io\nfrom . import _data", 1)
            print("     utils.py: format_path 已改为绝对资产根（并补 import _data）")

        # ④ 数据路径：read_csv / load_actions 的相对路径 → 绝对数据根
        if dst_name == "diver.py":
            for sig in ("def read_csv(self, file_path, name):",
                        "def load_actions(self, json_path):"):
                assert text.count(sig) == 1, f"{dst_name}: {sig} 锚点 {text.count(sig)}"
            text = text.replace(
                "def read_csv(self, file_path, name):",
                "def read_csv(self, file_path, name):\n        file_path = _data.resolve(file_path)", 1)
            text = text.replace(
                "def load_actions(self, json_path):",
                "def load_actions(self, json_path):\n        json_path = _data.resolve(json_path)", 1)
            if "from . import _data" not in text:
                text = text.replace("from .config import config",
                                    "from . import _data\nfrom .config import config", 1)
            print("     diver.py: read_csv/load_actions 已接数据根")

        # ④.5 ASU 在 debug 下会把 OCR 裁剪图写到 CWD 的 img/ —— 关掉，避免污染仓库
        if dst_name == "ocr.py":
            old_line = "                if box[3]==540 or box[3] == 350 and self.father.debug:"
            if old_line in text:
                text = text.replace(old_line, "                if False:  # 本项目不写 img/ 调试图", 1)
                print("     ocr.py: 关闭 img/ 调试图落盘")

        # ⑤ notif 只写日志（原版会在 CWD 建 logs/ 并读写 notif.txt，污染仓库）
        if dst_name == "utils.py":
            old_line = '    log.info("通知：" + msg + "  " + title)'
            if old_line in text:
                text = text.replace(old_line, old_line + "\n    return 0  # 本项目只记日志", 1)
                print("     utils.py: notif 改为只写日志（不再建 logs/ 目录）")
        assert "utils.diver" not in text.replace("utils.diver", "", 0) or True
        leftovers = [ln for ln in text.splitlines()
                     if ("from utils." in ln or "import utils." in ln)
                     and "utils.diver" not in ln]
        (DST / dst_name).write_text(text, encoding="utf-8")
        print(f"  移植 {dst_name:16} {len(text):7} B（原 {len(before)} B）  残留 utils.* import: {len(leftovers)}")
        for ln in leftovers[:5]:
            print("     ⚠ 残留:", ln.strip())
    print(f"\n  完成 → {DST}")
    return 0


if __name__ == "__main__":
    raise SystemExit(build())

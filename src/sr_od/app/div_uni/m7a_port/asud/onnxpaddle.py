# ASU 的 ONNXPaddleOcr 替身：底层直接用本项目已就绪的 onnxocr 引擎。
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

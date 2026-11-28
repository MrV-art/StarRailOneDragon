# ASU 的 ONNXPaddleOcr 替身：底层直接用本项目已就绪的 onnxocr 引擎。
#
# ASU 的调用约定：ocr(img, cls=False) -> [[ [box, (text, score)], ... ]]（外层再多一层）。

from __future__ import annotations


class ONNXPaddleOcr:
    def __init__(self, **kwargs):
        self._engine = None

    def ocr(self, image, cls=False):
        from ...m7a_compat.automation import _OcrEngine

        if self._engine is None:
            self._engine = _OcrEngine()
        res = self._engine.recognize(image)
        return [list(res)] if res else [None]

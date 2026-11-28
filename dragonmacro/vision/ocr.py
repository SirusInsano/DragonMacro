"""OCR wrapper backed by RapidOCR (ONNXRuntime) with graceful fallback."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import threading
from typing import Any, Iterable

import numpy as np


@dataclass(slots=True)
class OcrBox:
    text: str
    confidence: float
    x: int
    y: int
    width: int
    height: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class OcrEngine:
    """Lazy-loading RapidOCR text reader for Roblox client regions."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._engine: Any = None
        self._load_error: str = ""
        self._attempted: bool = False

    def _ensure_engine(self) -> bool:
        with self._lock:
            if self._engine is not None:
                return True
            if self._attempted:
                return False
            self._attempted = True
            try:
                from rapidocr_onnxruntime import RapidOCR

                try:
                    self._engine = RapidOCR(
                        use_cls=False,
                        intra_op_num_threads=2,
                        inter_op_num_threads=1,
                    )
                except TypeError:
                    self._engine = RapidOCR()
                return True
            except Exception as exc:
                self._load_error = str(exc)
                return False

    def status(self) -> dict[str, Any]:
        available = False
        try:
            import rapidocr_onnxruntime  # noqa: F401

            available = True
        except Exception as exc:
            self._load_error = str(exc)
        return {
            "available": available,
            "loaded": self._engine is not None,
            "error": self._load_error,
            "engine": "rapidocr_onnxruntime",
        }

    def read_text(
        self,
        image_bgr: np.ndarray,
        region: Iterable[int] | None = None,
        min_confidence: float = 0.4,
    ) -> list[OcrBox]:
        if image_bgr is None or image_bgr.size == 0:
            return []
        if not self._ensure_engine():
            return []

        off_x, off_y = 0, 0
        crop = image_bgr
        if region is not None:
            rx, ry, rw, rh = [int(v) for v in region]
            ih, iw = image_bgr.shape[:2]
            x1 = max(0, min(iw, rx))
            y1 = max(0, min(ih, ry))
            x2 = max(x1, min(iw, rx + rw))
            y2 = max(y1, min(ih, ry + rh))
            crop = image_bgr[y1:y2, x1:x2]
            off_x, off_y = x1, y1

        if crop.size == 0:
            return []

        result, _elapse = self._engine(crop)
        if not result:
            return []

        boxes: list[OcrBox] = []
        for item in result:
            if not item or len(item) < 3:
                continue
            pts, text, conf = item[0], str(item[1]), float(item[2])
            if conf < min_confidence:
                continue
            xs = [int(p[0]) for p in pts]
            ys = [int(p[1]) for p in pts]
            x_min, x_max = min(xs), max(xs)
            y_min, y_max = min(ys), max(ys)
            boxes.append(
                OcrBox(
                    text=text,
                    confidence=conf,
                    x=off_x + x_min,
                    y=off_y + y_min,
                    width=max(1, x_max - x_min),
                    height=max(1, y_max - y_min),
                )
            )
        return boxes

    def read_plain_text(
        self,
        image_bgr: np.ndarray,
        region: Iterable[int] | None = None,
        min_confidence: float = 0.4,
    ) -> str:
        boxes = self.read_text(image_bgr, region=region, min_confidence=min_confidence)
        return " ".join(b.text for b in boxes).strip()

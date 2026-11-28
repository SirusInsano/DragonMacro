"""OpenCV template matching and pixel color helpers."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

import cv2
import numpy as np


@dataclass(slots=True)
class TemplateMatch:
    x: int
    y: int
    width: int
    height: int
    confidence: float

    @property
    def center_x(self) -> int:
        return self.x + self.width // 2

    @property
    def center_y(self) -> int:
        return self.y + self.height // 2

    def to_dict(self) -> dict[str, object]:
        d = asdict(self)
        d["center_x"] = self.center_x
        d["center_y"] = self.center_y
        return d


class TemplateMatcher:
    """Fast OpenCV template & pixel color matching over BGR images."""

    @staticmethod
    def load_template(path: Path) -> np.ndarray:
        raw = np.fromfile(str(path), dtype=np.uint8)
        img = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        if img is None:
            raise FileNotFoundError(f"Não foi possível carregar template: {path}")
        return img

    @staticmethod
    def match_template(
        image_bgr: np.ndarray,
        template_bgr: np.ndarray,
        *,
        threshold: float = 0.85,
        region: Iterable[int] | None = None,
        grayscale: bool = False,
    ) -> TemplateMatch | None:
        if image_bgr is None or template_bgr is None:
            return None
        off_x, off_y = 0, 0
        hay = image_bgr
        if region is not None:
            rx, ry, rw, rh = [int(v) for v in region]
            ih, iw = image_bgr.shape[:2]
            x1 = max(0, min(iw, rx))
            y1 = max(0, min(ih, ry))
            x2 = max(x1, min(iw, rx + rw))
            y2 = max(y1, min(ih, ry + rh))
            hay = image_bgr[y1:y2, x1:x2]
            off_x, off_y = x1, y1

        th, tw = template_bgr.shape[:2]
        hh, hw = hay.shape[:2]
        if hw < tw or hh < th or tw <= 0 or th <= 0:
            return None

        if grayscale:
            hay_cmp = cv2.cvtColor(hay, cv2.COLOR_BGR2GRAY)
            tpl_cmp = cv2.cvtColor(template_bgr, cv2.COLOR_BGR2GRAY)
        else:
            hay_cmp = hay
            tpl_cmp = template_bgr

        res = cv2.matchTemplate(hay_cmp, tpl_cmp, cv2.TM_CCOEFF_NORMED)
        _min_val, max_val, _min_loc, max_loc = cv2.minMaxLoc(res)
        if float(max_val) < float(threshold):
            return None
        return TemplateMatch(
            x=off_x + int(max_loc[0]),
            y=off_y + int(max_loc[1]),
            width=int(tw),
            height=int(th),
            confidence=float(max_val),
        )

    @staticmethod
    def pixel_matches(
        image_bgr: np.ndarray,
        x: int,
        y: int,
        target_rgb: tuple[int, int, int],
        tolerance: int = 18,
    ) -> bool:
        ih, iw = image_bgr.shape[:2]
        if x < 0 or y < 0 or x >= iw or y >= ih:
            return False
        b, g, r = [int(c) for c in image_bgr[y, x]]
        tr, tg, tb = target_rgb
        return (
            abs(r - tr) <= tolerance
            and abs(g - tg) <= tolerance
            and abs(b - tb) <= tolerance
        )

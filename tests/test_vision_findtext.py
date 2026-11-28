from __future__ import annotations

import json
from pathlib import Path
import zipfile

import numpy as np

from dragonmacro.paths import AppPaths
from dragonmacro.vision.findtext import (
    decode_pattern,
    encode_pattern_from_mask,
    find_pattern,
    render_pattern_preview_png,
)
from dragonmacro.vision.matcher import TemplateMatcher
from dragonmacro.vision.ocr import OcrEngine


def test_findtext_encode_decode_and_match_synthetic():
    # Create a distinct 14x10 glyph mask
    mask = np.zeros((10, 14), dtype=np.bool_)
    mask[1:9, 2:4] = True
    mask[4:6, 4:10] = True
    mask[1:9, 10:12] = True

    pat = encode_pattern_from_mask(mask, tag="H", threshold=120, diff_mode=False)
    parsed = decode_pattern(pat)
    assert parsed.width == 14
    assert parsed.height == 10
    assert parsed.mode == "gray_thresh"
    assert np.array_equal(parsed.mask, mask)

    # Place glyph into a 120x80 dark image at (42, 31)
    img = np.full((80, 120, 3), 25, dtype=np.uint8)
    img[31:41, 42:56][mask] = (230, 230, 230)

    matches = find_pattern(img, pat, err1=0.05, err0=0.05)
    assert len(matches) >= 1
    assert abs(matches[0].x - 42) <= 1
    assert abs(matches[0].y - 31) <= 1
    assert matches[0].score >= 0.98

    png = render_pattern_preview_png(pat, scale=2)
    assert png.startswith(b"\x89PNG")


def test_findtext_real_nitmas_pattern_if_present():
    zip_path = AppPaths.default().nitmas_zip
    if not zip_path.exists():
        return
    with zipfile.ZipFile(zip_path) as zf:
        raw = json.loads(zf.read("NITMAS Free-20261115-200834/assets/patterns.json").decode("utf-8"))
    yen_txt = raw["patterns"]["yen"]["text"]
    parsed = decode_pattern(yen_txt)
    assert parsed.mode == "gray_diff"
    assert parsed.width == 38
    assert parsed.height == 18
    assert render_pattern_preview_png(yen_txt).startswith(b"\x89PNG")


def test_template_matcher_and_pixel_check():
    img = np.zeros((100, 100, 3), dtype=np.uint8)
    tpl = np.zeros((16, 16, 3), dtype=np.uint8)
    tpl[3:13, 3:13] = (50, 200, 100)  # BGR
    img[40:56, 60:76] = tpl

    hit = TemplateMatcher.match_template(img, tpl, threshold=0.95)
    assert hit is not None
    assert hit.x == 60 and hit.y == 40
    assert TemplateMatcher.pixel_matches(img, 65, 45, (100, 200, 50), tolerance=5) is True


def test_ocr_engine_status():
    ocr = OcrEngine()
    st = ocr.status()
    assert "available" in st
    assert st["engine"] == "rapidocr_onnxruntime"

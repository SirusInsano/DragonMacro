"""Vision subsystem: screen capture, FindText matching, OpenCV template matching, and OCR."""

from .capture import ScreenCapture, encode_screenshot
from .findtext import (
    FindTextMatch,
    ParsedPattern,
    decode_pattern,
    encode_pattern_from_mask,
    find_pattern,
    render_pattern_preview_png,
)
from .matcher import TemplateMatch, TemplateMatcher
from .ocr import OcrBox, OcrEngine

__all__ = [
    "FindTextMatch",
    "OcrBox",
    "OcrEngine",
    "ParsedPattern",
    "ScreenCapture",
    "TemplateMatch",
    "TemplateMatcher",
    "decode_pattern",
    "encode_pattern_from_mask",
    "encode_screenshot",
    "find_pattern",
    "render_pattern_preview_png",
]

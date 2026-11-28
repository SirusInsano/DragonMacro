"""Pure Python + NumPy implementation of FeiYue FindText patterns (*N and **N modes)."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from functools import lru_cache
import io
import re
from typing import Iterable

import cv2
import numpy as np
from PIL import Image

# Exact FeiYue FindText v9.9 Base64 bit-stream alphabet (0..63).
FINDTEXT_ALPHABET = "0123456789+/ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_ALPHABET_INDEX = {ch: idx for idx, ch in enumerate(FINDTEXT_ALPHABET)}
_PATTERN_RE = re.compile(r"^\|<([^>]*)>([^$]*)\$(\d+)\.([0-9+/A-Za-z]+)$")


@dataclass(slots=True)
class ParsedPattern:
    tag: str
    mode: str  # "gray_thresh" (*N) | "gray_diff" (**N)
    threshold: int
    width: int
    height: int
    mask: np.ndarray  # bool array (height, width)

    def to_dict(self) -> dict[str, object]:
        return {
            "tag": self.tag,
            "mode": self.mode,
            "threshold": self.threshold,
            "width": self.width,
            "height": self.height,
            "fg_pixels": int(self.mask.sum()),
            "bg_pixels": int((~self.mask).sum()),
        }


@dataclass(slots=True)
class FindTextMatch:
    x: int
    y: int
    width: int
    height: int
    score: float
    tag: str = ""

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


@lru_cache(maxsize=512)
def decode_pattern(pattern_str: str) -> ParsedPattern:
    """Decode a FeiYue FindText pattern string (`|<tag>*N$W.<b64>` or `**<D>$W.<b64>`)."""
    raw = str(pattern_str or "").strip()
    m = _PATTERN_RE.match(raw)
    if not m:
        raise ValueError(f"Formato FindText inválido: {raw[:60]}")

    tag = m.group(1)
    mode_raw = m.group(2).strip()
    width = int(m.group(3))
    b64 = m.group(4)

    if width <= 0:
        raise ValueError("Largura do padrão FindText deve ser > 0.")

    if mode_raw.startswith("**"):
        mode = "gray_diff"
        threshold = int(mode_raw[2:] or "50")
    elif mode_raw.startswith("*"):
        mode = "gray_thresh"
        threshold = int(mode_raw[1:] or "128")
    else:
        mode = "gray_thresh"
        nums = re.findall(r"\d+", mode_raw)
        threshold = int(nums[0]) if nums else 128

    bits: list[int] = []
    for ch in b64:
        val = _ALPHABET_INDEX.get(ch)
        if val is None:
            raise ValueError(f"Caractere inválido no bitstream FindText: {ch!r}")
        for shift in range(5, -1, -1):
            bits.append((val >> shift) & 1)

    height = len(bits) // width
    if height <= 0:
        raise ValueError("Padrão FindText sem linhas suficientes.")

    used = bits[: width * height]
    mask = np.array(used, dtype=np.bool_).reshape((height, width))
    return ParsedPattern(
        tag=tag,
        mode=mode,
        threshold=threshold,
        width=width,
        height=height,
        mask=mask,
    )


def encode_pattern_from_mask(
    mask: np.ndarray,
    *,
    tag: str = "",
    threshold: int = 128,
    diff_mode: bool = False,
) -> str:
    """Encode a 2D boolean mask into FeiYue FindText string format."""
    arr = np.asarray(mask, dtype=np.bool_)
    if arr.ndim != 2 or arr.shape[0] <= 0 or arr.shape[1] <= 0:
        raise ValueError("Mask deve ser matriz 2D não vazia.")
    h, w = arr.shape
    flat = arr.reshape(-1).tolist()
    while len(flat) % 6 != 0:
        flat.append(False)

    chars: list[str] = []
    for i in range(0, len(flat), 6):
        val = 0
        for bit in flat[i : i + 6]:
            val = (val << 1) | (1 if bit else 0)
        chars.append(FINDTEXT_ALPHABET[val])

    prefix = "**" if diff_mode else "*"
    return f"|<{tag}>{prefix}{int(threshold)}${w}." + "".join(chars)


def _binarize_grayscale(gray: np.ndarray, parsed: ParsedPattern) -> np.ndarray:
    """Convert grayscale image to binary uint8 (0/1) matching FindText *N or **N."""
    if parsed.mode == "gray_thresh":
        return (gray >= parsed.threshold).astype(np.uint8)

    # Grayscale difference mode (**N): pixel is foreground if contrast vs 3x3 neighborhood >= threshold,
    # or falls back to local mean contrast so crisp UI glyphs match cleanly.
    g_i16 = gray.astype(np.int16)
    kernel = np.ones((3, 3), dtype=np.uint8)
    dil = cv2.dilate(gray, kernel).astype(np.int16)
    ero = cv2.erode(gray, kernel).astype(np.int16)
    local_contrast = np.maximum(dil - g_i16, g_i16 - ero)
    # Also check global bright vs dark separation when contrast highlights edges/glyphs
    return (local_contrast >= parsed.threshold).astype(np.uint8)


@lru_cache(maxsize=512)
def _compiled_kernels(
    pattern_str: str,
) -> tuple[ParsedPattern, np.ndarray, np.ndarray, float, float, float]:
    parsed = decode_pattern(pattern_str)
    fg_kernel = parsed.mask.astype(np.float32)
    bg_kernel = (~parsed.mask).astype(np.float32)
    fg_total = float(fg_kernel.sum())
    bg_total = float(bg_kernel.sum())
    total_px = float(parsed.width * parsed.height)
    return parsed, fg_kernel, bg_kernel, fg_total, bg_total, total_px


def find_pattern(
    image_bgr: np.ndarray,
    pattern_str: str,
    *,
    region: Iterable[int] | None = None,
    err1: float = 0.08,
    err0: float = 0.08,
    max_matches: int = 10,
    gray_image: np.ndarray | None = None,
) -> list[FindTextMatch]:
    """Find occurrences of a FindText pattern inside `image_bgr` (or precomputed `gray_image`)."""
    src = gray_image if (gray_image is not None and gray_image.size > 0) else image_bgr
    if src is None or src.size == 0:
        return []
    parsed, fg_kernel, bg_kernel, fg_total, bg_total, total_px = _compiled_kernels(pattern_str)

    off_x, off_y = 0, 0
    hay = src
    if region is not None:
        rx, ry, rw, rh = [int(v) for v in region]
        ih, iw = src.shape[:2]
        x1 = max(0, min(iw, rx))
        y1 = max(0, min(ih, ry))
        x2 = max(x1, min(iw, rx + rw))
        y2 = max(y1, min(ih, ry + rh))
        hay = src[y1:y2, x1:x2]
        off_x, off_y = x1, y1

    hh, hw = hay.shape[:2]
    if hw < parsed.width or hh < parsed.height:
        return []

    gray = cv2.cvtColor(hay, cv2.COLOR_BGR2GRAY) if hay.ndim == 3 else hay

    if parsed.mode == "gray_thresh":
        img_bin = (gray >= parsed.threshold).astype(np.float32)
        candidates = [img_bin]
    else:
        # In **N mode, support both high-contrast edge binarization and adaptive bright-on-dark
        b1 = _binarize_grayscale(gray, parsed).astype(np.float32)
        mean_val = float(gray.mean())
        b2 = (gray >= min(240, int(mean_val + parsed.threshold * 0.5))).astype(np.float32)
        candidates = [b1, b2]

    best_matches: list[FindTextMatch] = []
    min_score = max(0.0, 1.0 - max(float(err1), float(err0)))

    for img_bin in candidates:
        inv_bin = 1.0 - img_bin
        fg_hits = cv2.matchTemplate(img_bin, fg_kernel, cv2.TM_CCORR) if fg_total > 0 else 0.0
        bg_hits = cv2.matchTemplate(inv_bin, bg_kernel, cv2.TM_CCORR) if bg_total > 0 else 0.0

        fg_ok = (fg_hits / fg_total) >= (1.0 - float(err1)) if fg_total > 0 else np.ones_like(bg_hits, dtype=bool)
        bg_ok = (bg_hits / bg_total) >= (1.0 - float(err0)) if bg_total > 0 else np.ones_like(fg_hits, dtype=bool)
        score_map = (fg_hits + bg_hits) / total_px

        valid = fg_ok & bg_ok & (score_map >= min_score)
        ys, xs = np.where(valid)
        if len(xs) == 0:
            continue

        order = np.argsort(score_map[ys, xs])[::-1]
        for idx in order:
            mx = int(xs[idx])
            my = int(ys[idx])
            sc = float(score_map[my, mx])
            # Deduplicate overlapping boxes
            if any(
                abs((off_x + mx) - m.x) < max(4, parsed.width // 2)
                and abs((off_y + my) - m.y) < max(4, parsed.height // 2)
                for m in best_matches
            ):
                continue
            best_matches.append(
                FindTextMatch(
                    x=off_x + mx,
                    y=off_y + my,
                    width=parsed.width,
                    height=parsed.height,
                    score=sc,
                    tag=parsed.tag,
                )
            )
            if len(best_matches) >= max_matches:
                return best_matches

    best_matches.sort(key=lambda m: m.score, reverse=True)
    return best_matches[:max_matches]


def render_pattern_preview_png(pattern_str: str, scale: int = 4) -> bytes:
    """Render a FindText pattern into a high-contrast PNG preview for the Diagnostics tab."""
    parsed = decode_pattern(pattern_str)
    h, w = parsed.mask.shape
    img_arr = np.zeros((h, w, 3), dtype=np.uint8)
    img_arr[:, :] = (20, 16, 36)  # dark background
    img_arr[parsed.mask] = (167, 139, 250)  # violet foreground

    pil = Image.fromarray(img_arr, mode="RGB")
    if scale > 1:
        pil = pil.resize((w * scale, h * scale), Image.Resampling.NEAREST)
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    return buf.getvalue()

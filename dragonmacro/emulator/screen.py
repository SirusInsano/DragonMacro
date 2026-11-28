"""ADB screen capture: decodes raw `screencap` frames into BGR ndarrays."""

from __future__ import annotations

import struct
import threading
import time
from typing import Any

import numpy as np

from dragonmacro.emulator.adb import AdbClient, AdbError

_HEADER_SIZE = 12


def decode_raw_screencap(blob: bytes) -> np.ndarray | None:
    """Decode `adb exec-out screencap` raw output (12-byte header + pixels) to BGR.

    The Android screencap buffer is RGBA byte order, so the first three bytes are
    already BGR and can be used directly by the OpenCV-based vision stack.
    """
    if len(blob) < _HEADER_SIZE + 4:
        return None
    try:
        width, height, pixel_format = struct.unpack("<III", blob[:_HEADER_SIZE])
    except struct.error:
        return None
    if width <= 0 or height <= 0 or width > 8192 or height > 8192:
        return None

    # Android PixelFormat constants as emitted in the screencap header:
    # 1=RGBA_8888, 2=RGBX_8888, 3=RGB_888, 4=RGB_565
    bpp = {1: 4, 2: 4, 3: 3, 4: 2}.get(pixel_format, 4)
    expected = _HEADER_SIZE + width * height * bpp
    if len(blob) < expected:
        # Some builds emit a shorter buffer; fall back to what is available
        available = len(blob) - _HEADER_SIZE
        if available < width * height * 2:
            return None
        bpp = available // (width * height)
        if bpp < 2:
            return None
        expected = _HEADER_SIZE + width * height * bpp

    pixels = np.frombuffer(blob[_HEADER_SIZE:expected], dtype=np.uint8)
    try:
        arr = pixels.reshape((height, width, bpp))
    except ValueError:
        return None

    if bpp == 4:
        # Byte order on the wire is R,G,B,A -> drop alpha and keep B,G,R for OpenCV.
        return arr[:, :, 2::-1].copy()
    if bpp == 3:
        return arr[:, :, ::-1].copy()
    if bpp == 2:
        # 16-bit RGB565
        pairs = pixels.reshape((height, width, 2)).astype(np.uint16)
        val = (pairs[:, :, 0] | (pairs[:, :, 1] << 8)).astype(np.uint32)
        r = ((val >> 11) & 0x1F) * 255 // 31
        g = ((val >> 5) & 0x3F) * 255 // 63
        b = (val & 0x1F) * 255 // 31
        return np.dstack([b, g, r]).astype(np.uint8)
    return None


class AdbScreenCapture:
    """Captures the emulator framebuffer, mirroring the ScreenCapture interface used by MacroEngine."""

    def __init__(self, client: AdbClient, *, prefer_png: bool = False) -> None:
        self.client = client
        self.prefer_png = prefer_png
        self._lock = threading.RLock()
        self._last_frame: np.ndarray | None = None
        self._last_ts = 0.0
        self._frame_count = 0
        self._fail_count = 0
        self.last_error = ""
        self.cache_ms = 0

    def _capture_raw(self) -> np.ndarray | None:
        try:
            blob = self.client.exec_out(["screencap"], timeout=12.0)
        except AdbError as exc:
            self.last_error = str(exc)
            self._fail_count += 1
            return None
        frame = decode_raw_screencap(blob)
        if frame is None:
            self.last_error = "frame screencap inválido"
            self._fail_count += 1
        else:
            self._fail_count = 0
            self.last_error = ""
        return frame

    def capture_screen(self, force: bool = False) -> np.ndarray | None:
        """Grab a full-screen frame as BGR, honoring the optional cache window."""
        now = time.monotonic()
        with self._lock:
            if not force and self.cache_ms > 0 and self._last_frame is not None:
                if (now - self._last_ts) * 1000.0 < self.cache_ms:
                    return self._last_frame
            frame = self._capture_raw()
            if frame is not None:
                self._last_frame = frame
                self._last_ts = now
                self._frame_count += 1
            return frame

    def capture_window(self, hwnd: int | None = None) -> np.ndarray | None:
        """ScreenCapture-compatible alias; the emulator has one logical screen per instance."""
        return self.capture_screen()

    def capture_region(self, x: int, y: int, width: int, height: int) -> np.ndarray | None:
        frame = self.capture_screen()
        if frame is None:
            return None
        ih, iw = frame.shape[:2]
        x1 = max(0, min(iw, int(x)))
        y1 = max(0, min(ih, int(y)))
        x2 = max(x1, min(iw, int(x) + int(width)))
        y2 = max(y1, min(ih, int(y) + int(height)))
        if x2 <= x1 or y2 <= y1:
            return None
        return frame[y1:y2, x1:x2].copy()

    @staticmethod
    def crop_region(
        image_bgr: np.ndarray, region: list[int] | tuple[int, int, int, int] | None
    ) -> tuple[np.ndarray, int, int]:
        if region is None:
            return image_bgr, 0, 0
        x, y, w, h = [int(v) for v in region]
        ih, iw = image_bgr.shape[:2]
        x1 = max(0, min(iw, x))
        y1 = max(0, min(ih, y))
        x2 = max(x1, min(iw, x + w))
        y2 = max(y1, min(ih, y + h))
        return image_bgr[y1:y2, x1:x2], x1, y1

    def stats(self) -> dict[str, Any]:
        return {
            "frames": self._frame_count,
            "fails": self._fail_count,
            "last_error": self.last_error,
            "cache_ms": self.cache_ms,
        }

"""Window & region screenshot capture with Win32 PrintWindow + mss fallback."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import io
import sys
from typing import Iterable

import cv2
import mss
import numpy as np
from PIL import Image

from dragonmacro.multi_roblox.windows import RobloxWindowManager

_USER32 = None
_GDI32 = None


def _win32_dc():
    global _USER32, _GDI32
    if _USER32 is None or _GDI32 is None:
        _USER32 = ctypes.WinDLL("user32", use_last_error=True)
        _GDI32 = ctypes.WinDLL("gdi32", use_last_error=True)
    return _USER32, _GDI32

_PW_RENDERFULLCONTENT = 0x00000002
_SRCCOPY = 0x00CC0020
_DIB_RGB_COLORS = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", wintypes.DWORD * 3),
    ]


def encode_screenshot(
    image_bgr: np.ndarray,
    max_bytes: int = 950_000,
    prefer_ext: str = "png",
) -> tuple[bytes, str]:
    """Encode BGR ndarray to PNG or compressed JPEG keeping payload <= max_bytes."""
    rgb = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2RGB)
    pil_img = Image.fromarray(rgb)

    if prefer_ext.lower() == "png":
        buf = io.BytesIO()
        pil_img.save(buf, format="PNG", optimize=True)
        raw = buf.getvalue()
        if len(raw) <= max_bytes:
            return raw, "screenshot.png"

    for quality in (88, 76, 62, 48):
        buf = io.BytesIO()
        pil_img.save(buf, format="JPEG", quality=quality, optimize=True)
        raw = buf.getvalue()
        if len(raw) <= max_bytes:
            return raw, "screenshot.jpg"

    # Last resort: downscale slightly
    w, h = pil_img.size
    resized = pil_img.resize((max(320, w // 2), max(240, h // 2)), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    resized.save(buf, format="JPEG", quality=70, optimize=True)
    return buf.getvalue(), "screenshot.jpg"


class ScreenCapture:
    """Captures a Roblox window client area or arbitrary desktop rectangle as BGR ndarray."""

    def __init__(self) -> None:
        self._dib_bufs: dict[tuple[int, int], Any] = {}

    def capture_region(self, x: int, y: int, width: int, height: int) -> np.ndarray | None:
        if width <= 0 or height <= 0:
            return None
        with mss.mss() as sct:
            mon = {"left": int(x), "top": int(y), "width": int(width), "height": int(height)}
            raw = sct.grab(mon)
            arr = np.asarray(raw, dtype=np.uint8)
            return arr[:, :, :3].copy()  # BGRA -> BGR

    def capture_window(self, hwnd: int) -> np.ndarray | None:
        if sys.platform != "win32" or not hwnd or not RobloxWindowManager.is_valid_window(hwnd):
            return None

        crect = RobloxWindowManager.get_client_rect_screen(hwnd)
        if not crect:
            return None
        cx, cy, cw, ch = crect
        if cw <= 0 or ch <= 0:
            return None

        img = self._print_window_client(hwnd, cw, ch)
        if img is not None and int(img.max()) > 0:
            return img

        # Fallback to desktop capture over client rect
        return self.capture_region(cx, cy, cw, ch)

    def _get_dib_buf(self, ww: int, wh: int):
        key = (int(ww), int(wh))
        buf = self._dib_bufs.get(key)
        if buf is None:
            if len(self._dib_bufs) > 4:
                self._dib_bufs.clear()
            buf = (ctypes.c_ubyte * (ww * wh * 4))()
            self._dib_bufs[key] = buf
        return buf

    def _print_window_client(self, hwnd: int, cw: int, ch: int) -> np.ndarray | None:
        user32, gdi32 = _win32_dc()

        wrect = wintypes.RECT()
        if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wrect)):
            return None
        ww = wrect.right - wrect.left
        wh = wrect.bottom - wrect.top
        if ww <= 0 or wh <= 0:
            return None

        pt = wintypes.POINT(0, 0)
        user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt))
        off_x = max(0, pt.x - wrect.left)
        off_y = max(0, pt.y - wrect.top)

        hwnd_dc = user32.GetWindowDC(wintypes.HWND(hwnd))
        if not hwnd_dc:
            return None
        mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
        bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, ww, wh)
        old = gdi32.SelectObject(mem_dc, bmp)
        try:
            ok = user32.PrintWindow(wintypes.HWND(hwnd), mem_dc, _PW_RENDERFULLCONTENT)
            if not ok:
                ok = gdi32.BitBlt(mem_dc, 0, 0, ww, wh, hwnd_dc, 0, 0, _SRCCOPY)
            if not ok:
                return None

            bmi = _BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = ww
            bmi.bmiHeader.biHeight = -wh  # top-down
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0

            buf = self._get_dib_buf(ww, wh)
            rows = gdi32.GetDIBits(mem_dc, bmp, 0, wh, buf, ctypes.byref(bmi), _DIB_RGB_COLORS)
            if rows <= 0:
                return None
            arr = np.frombuffer(buf, dtype=np.uint8).reshape((wh, ww, 4))
            y2 = min(wh, off_y + ch)
            x2 = min(ww, off_x + cw)
            return arr[off_y:y2, off_x:x2, :3].copy()
        finally:
            gdi32.SelectObject(mem_dc, old)
            gdi32.DeleteObject(bmp)
            gdi32.DeleteDC(mem_dc)
            user32.ReleaseDC(wintypes.HWND(hwnd), hwnd_dc)

    @staticmethod
    def crop_region(image_bgr: np.ndarray, region: Iterable[int] | None) -> tuple[np.ndarray, int, int]:
        if region is None:
            return image_bgr, 0, 0
        x, y, w, h = [int(v) for v in region]
        ih, iw = image_bgr.shape[:2]
        x1 = max(0, min(iw, x))
        y1 = max(0, min(ih, y))
        x2 = max(x1, min(iw, x + w))
        y2 = max(y1, min(ih, y + h))
        return image_bgr[y1:y2, x1:x2], x1, y1

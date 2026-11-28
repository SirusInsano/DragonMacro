"""Win32 SendInput keyboard (scan-code) and client-coordinate mouse controller."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import threading
import time
from typing import Any

from dragonmacro.multi_roblox.windows import RobloxWindowManager

_USER32 = None
_KERNEL32 = None


def _get_user32():
    global _USER32
    if _USER32 is None:
        _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    return _USER32


def _get_kernel32():
    global _KERNEL32
    if _KERNEL32 is None:
        _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return _KERNEL32

_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_SCANCODE = 0x0008
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_VIRTUALDESK = 0x4000
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MAPVK_VK_TO_VSC = 0
_SW_RESTORE = 9
_SM_XVIRTUALSCREEN = 76
_SM_YVIRTUALSCREEN = 77
_SM_CXVIRTUALSCREEN = 78
_SM_CYVIRTUALSCREEN = 79

_VK_MAP: dict[str, int] = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "shift": 0x10,
    "ctrl": 0x11,
    "alt": 0x12,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "0": 0x30,
    "1": 0x31,
    "2": 0x32,
    "3": 0x33,
    "4": 0x34,
    "5": 0x35,
    "6": 0x36,
    "7": 0x37,
    "8": 0x38,
    "9": 0x39,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}
for _ch_code in range(ord("a"), ord("z") + 1):
    _VK_MAP[chr(_ch_code)] = ord(chr(_ch_code).upper())


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def key_to_vk(key: str) -> int:
    clean = str(key).strip().lower()
    if clean in _VK_MAP:
        return _VK_MAP[clean]
    if len(clean) == 1:
        return ord(clean.upper())
    raise ValueError(f"Tecla não suportada: {key}")


class Win32InputController:
    """Sends keyboard scan codes and client-relative mouse actions (supports dry-run for tests)."""

    def __init__(
        self,
        dry_run: bool = False,
        require_foreground: bool = True,
        discreet_mode: bool = False,
        restore_cursor: bool = True,
        pause_on_user_mouse_s: float = 2.0,
    ) -> None:
        self.dry_run = dry_run
        self.require_foreground = require_foreground
        self.discreet_mode = discreet_mode
        self.restore_cursor = restore_cursor
        self.pause_on_user_mouse_s = float(pause_on_user_mouse_s)
        self._last_macro_cursor: tuple[int, int] | None = None
        self._last_human_move_ts: float = 0.0
        self.action_log: list[dict[str, Any]] = []
        self._lock = threading.RLock()

    @staticmethod
    def get_cursor_pos() -> tuple[int, int]:
        if sys.platform != "win32":
            return (0, 0)
        pt = wintypes.POINT()
        _get_user32().GetCursorPos(ctypes.byref(pt))
        return (int(pt.x), int(pt.y))

    def _wait_if_human_moving_mouse(self) -> None:
        if (
            self.dry_run
            or not self.discreet_mode
            or sys.platform != "win32"
            or self.pause_on_user_mouse_s <= 0
        ):
            return
        cx, cy = self.get_cursor_pos()
        if self._last_macro_cursor is not None:
            mx, my = self._last_macro_cursor
            if abs(cx - mx) > 12 or abs(cy - my) > 12:
                self._last_human_move_ts = time.monotonic()
                self._last_macro_cursor = (cx, cy)
        deadline = time.monotonic() + min(6.0, max(1.0, self.pause_on_user_mouse_s * 2.5))
        while (time.monotonic() - self._last_human_move_ts) < self.pause_on_user_mouse_s and time.monotonic() < deadline:
            time.sleep(0.08)
            nx, ny = self.get_cursor_pos()
            if abs(nx - cx) > 8 or abs(ny - cy) > 8:
                self._last_human_move_ts = time.monotonic()
                cx, cy = nx, ny
                self._last_macro_cursor = (cx, cy)

    def clear_log(self) -> None:
        with self._lock:
            self.action_log.clear()

    def _record(self, op: str, **kwargs: Any) -> None:
        with self._lock:
            self.action_log.append({"op": op, **kwargs})

    def ensure_foreground(self, hwnd: int | None) -> None:
        if self.dry_run or not self.require_foreground or not hwnd or sys.platform != "win32":
            return
        user32 = _get_user32()
        kernel32 = _get_kernel32()
        h = wintypes.HWND(hwnd)
        if user32.IsIconic(h):
            user32.ShowWindow(h, _SW_RESTORE)
        fg = user32.GetForegroundWindow()
        if int(fg or 0) != int(hwnd):
            cur_tid = kernel32.GetCurrentThreadId()
            fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            attached = False
            if fg_tid and fg_tid != cur_tid:
                attached = bool(user32.AttachThreadInput(ctypes.c_uint(cur_tid), ctypes.c_uint(fg_tid), True))
            try:
                user32.BringWindowToTop(h)
                user32.SetForegroundWindow(h)
            finally:
                if attached:
                    user32.AttachThreadInput(ctypes.c_uint(cur_tid), ctypes.c_uint(fg_tid), False)
            time.sleep(0.05)

    @staticmethod
    def _send_inputs(*inputs: _INPUT) -> None:
        user32 = _get_user32()
        arr = (_INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))

    def key_down(self, key: str, hwnd: int | None = None) -> None:
        self._record("key_down", key=key, hwnd=hwnd)
        if self.dry_run or sys.platform != "win32":
            return
        self.ensure_foreground(hwnd)
        vk = key_to_vk(key)
        user32 = _get_user32()
        scan = user32.MapVirtualKeyW(vk, _MAPVK_VK_TO_VSC)
        inp = _INPUT(type=_INPUT_MOUSE)
        inp.type = _INPUT_KEYBOARD
        inp.union.ki = _KEYBDINPUT(wVk=0, wScan=scan, dwFlags=_KEYEVENTF_SCANCODE, time=0, dwExtraInfo=None)
        self._send_inputs(inp)

    def key_up(self, key: str, hwnd: int | None = None) -> None:
        self._record("key_up", key=key, hwnd=hwnd)
        if self.dry_run or sys.platform != "win32":
            return
        vk = key_to_vk(key)
        user32 = _get_user32()
        scan = user32.MapVirtualKeyW(vk, _MAPVK_VK_TO_VSC)
        inp = _INPUT()
        inp.type = _INPUT_KEYBOARD
        inp.union.ki = _KEYBDINPUT(
            wVk=0,
            wScan=scan,
            dwFlags=_KEYEVENTF_SCANCODE | _KEYEVENTF_KEYUP,
            time=0,
            dwExtraInfo=None,
        )
        self._send_inputs(inp)

    def tap_key(self, key: str, hold_ms: int = 45, hwnd: int | None = None) -> None:
        self.key_down(key, hwnd=hwnd)
        if not self.dry_run:
            time.sleep(max(10, hold_ms) / 1000.0)
        self.key_up(key, hwnd=hwnd)

    def type_text(self, text: str, hwnd: int | None = None, per_char_ms: int = 55) -> None:
        """Type an alphanumeric string (captcha codes, search boxes) via scan-code taps.

        Only single characters supported by :func:`key_to_vk` are typed (letters and
        digits); spaces map to the ``space`` key. Anything else is skipped so a bad
        OCR read never sends junk keystrokes into the client.
        """
        self._record("type_text", text=str(text), hwnd=hwnd)
        for ch in str(text):
            if ch == " ":
                self.tap_key("space", hold_ms=40, hwnd=hwnd)
            elif ch.isalnum():
                self.tap_key(ch.lower(), hold_ms=40, hwnd=hwnd)
            else:
                continue
            if not self.dry_run:
                time.sleep(max(10, per_char_ms) / 1000.0)

    def _client_to_screen_and_abs(self, hwnd: int | None, cx: int, cy: int) -> tuple[int, int, int, int]:
        user32 = _get_user32()
        sx, sy = int(cx), int(cy)
        if hwnd:
            crect = RobloxWindowManager.get_client_rect_screen(hwnd)
            if crect:
                sx = crect[0] + int(cx)
                sy = crect[1] + int(cy)
        vx = int(user32.GetSystemMetrics(_SM_XVIRTUALSCREEN))
        vy = int(user32.GetSystemMetrics(_SM_YVIRTUALSCREEN))
        vw = max(1, int(user32.GetSystemMetrics(_SM_CXVIRTUALSCREEN)) or int(user32.GetSystemMetrics(0)))
        vh = max(1, int(user32.GetSystemMetrics(_SM_CYVIRTUALSCREEN)) or int(user32.GetSystemMetrics(1)))
        abs_x = int(round(((sx - vx) * 65535) / max(1, vw - 1)))
        abs_y = int(round(((sy - vy) * 65535) / max(1, vh - 1)))
        return sx, sy, abs_x, abs_y

    def _client_to_abs(self, hwnd: int | None, cx: int, cy: int) -> tuple[int, int]:
        _sx, _sy, abs_x, abs_y = self._client_to_screen_and_abs(hwnd, cx, cy)
        return abs_x, abs_y

    def move_to_client(self, hwnd: int | None, cx: int, cy: int, move_ms: int = 25) -> None:
        self._record("mouse_move", x=int(cx), y=int(cy), hwnd=hwnd)
        if self.dry_run or sys.platform != "win32":
            return
        self.ensure_foreground(hwnd)
        user32 = _get_user32()
        sx, sy, abs_x, abs_y = self._client_to_screen_and_abs(hwnd, cx, cy)
        user32.SetCursorPos(sx, sy)
        inp = _INPUT()
        inp.type = _INPUT_MOUSE
        inp.union.mi = _MOUSEINPUT(
            dx=abs_x,
            dy=abs_y,
            mouseData=0,
            dwFlags=_MOUSEEVENTF_MOVE | _MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_VIRTUALDESK,
            time=0,
            dwExtraInfo=None,
        )
        self._send_inputs(inp)
        time.sleep(max(15, int(move_ms)) / 1000.0)
        # Roblox UI buttons require a tiny relative mouse motion to register hover before click.
        wiggle_r = _INPUT()
        wiggle_r.type = _INPUT_MOUSE
        wiggle_r.union.mi = _MOUSEINPUT(dx=1, dy=0, mouseData=0, dwFlags=_MOUSEEVENTF_MOVE, time=0, dwExtraInfo=None)
        self._send_inputs(wiggle_r)
        time.sleep(0.015)
        wiggle_l = _INPUT()
        wiggle_l.type = _INPUT_MOUSE
        wiggle_l.union.mi = _MOUSEINPUT(dx=-1, dy=0, mouseData=0, dwFlags=_MOUSEEVENTF_MOVE, time=0, dwExtraInfo=None)
        self._send_inputs(wiggle_l)
        time.sleep(0.02)

    def click_client(
        self,
        hwnd: int | None,
        cx: int,
        cy: int,
        button: str = "left",
        clicks: int = 1,
        move_ms: int = 25,
    ) -> None:
        self._record("click", x=int(cx), y=int(cy), button=button, clicks=clicks, hwnd=hwnd)
        if self.dry_run or sys.platform != "win32":
            return
        self._wait_if_human_moving_mouse()
        user32 = _get_user32()
        prev_pos = self.get_cursor_pos() if (self.discreet_mode and self.restore_cursor) else None
        prev_fg = int(user32.GetForegroundWindow() or 0) if (self.discreet_mode and self.restore_cursor) else 0

        self.move_to_client(hwnd, cx, cy, move_ms=move_ms)
        down_flag, up_flag = {
            "left": (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP),
            "right": (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP),
            "middle": (_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP),
        }.get(button.lower(), (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP))

        for _ in range(max(1, clicks)):
            d = _INPUT()
            d.type = _INPUT_MOUSE
            d.union.mi = _MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=down_flag, time=0, dwExtraInfo=None)
            u = _INPUT()
            u.type = _INPUT_MOUSE
            u.union.mi = _MOUSEINPUT(dx=0, dy=0, mouseData=0, dwFlags=up_flag, time=0, dwExtraInfo=None)
            self._send_inputs(d)
            time.sleep(0.045)
            self._send_inputs(u)
            time.sleep(0.04)

        if prev_pos is not None:
            user32.SetCursorPos(prev_pos[0], prev_pos[1])
            self._last_macro_cursor = prev_pos
            if prev_fg and hwnd and prev_fg != int(hwnd):
                user32.SetForegroundWindow(wintypes.HWND(prev_fg))
        elif self.discreet_mode:
            self._last_macro_cursor = self.get_cursor_pos()

    def scroll_client(self, hwnd: int | None, cx: int, cy: int, delta: int) -> None:
        self._record("scroll", x=int(cx), y=int(cy), delta=int(delta), hwnd=hwnd)
        if self.dry_run or sys.platform != "win32":
            return
        self.move_to_client(hwnd, cx, cy, move_ms=10)
        inp = _INPUT()
        inp.type = _INPUT_MOUSE
        inp.union.mi = _MOUSEINPUT(
            dx=0,
            dy=0,
            mouseData=int(delta) * 120,
            dwFlags=_MOUSEEVENTF_WHEEL,
            time=0,
            dwExtraInfo=None,
        )
        self._send_inputs(inp)

    @staticmethod
    def sleep_ms(
        ms: int,
        stop_event: threading.Event | None = None,
        pause_event: threading.Event | None = None,
    ) -> bool:
        """Sleep up to `ms` milliseconds; returns False if interrupted by `stop_event`."""
        remaining = max(0, int(ms)) / 1000.0
        while remaining > 0:
            if stop_event and stop_event.is_set():
                return False
            while pause_event and pause_event.is_set():
                if stop_event and stop_event.is_set():
                    return False
                time.sleep(0.05)
            chunk = min(0.05, remaining)
            time.sleep(chunk)
            remaining -= chunk
        return True

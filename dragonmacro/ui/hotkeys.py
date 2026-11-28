"""Global Windows RegisterHotKey manager with thread-safe Qt signal fallback."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import time
from typing import Any

from PySide6.QtCore import QObject, Signal

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_DEFAULT_HOTKEYS: tuple[tuple[int, str, str], ...] = (
    (0xD001, "fit_window", "F1"),
    (0xD002, "start", "F2"),
    (0xD003, "stop", "F3"),
    (0xD004, "pause", "F4"),
)

VK_MAP: dict[str, int] = {
    **{f"F{i}": 0x6F + i for i in range(1, 13)},
    "HOME": 0x24,
    "END": 0x23,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "DEL": 0x2E,
    "PAGE_UP": 0x21,
    "PGUP": 0x21,
    "PAGE_DOWN": 0x22,
    "PGDN": 0x22,
    "PAUSE": 0x13,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "SPACE": 0x20,
    **{chr(c): c for c in range(ord("A"), ord("Z") + 1)},
    **{chr(c): c for c in range(ord("0"), ord("9") + 1)},
}

_MOD_ALIASES: dict[str, int] = {
    "ALT": MOD_ALT,
    "CTRL": MOD_CONTROL,
    "CONTROL": MOD_CONTROL,
    "SHIFT": MOD_SHIFT,
    "WIN": MOD_WIN,
    "META": MOD_WIN,
    "SUPER": MOD_WIN,
}


def parse_hotkey(spec: str) -> tuple[int, int, str] | None:
    """Parse hotkey spec like 'F1' or 'Ctrl+Shift+P' into `(modifiers, vk, label)`."""
    raw = str(spec or "").strip().upper()
    if not raw:
        return None
    parts = [p.strip() for p in raw.split("+") if p.strip()]
    if not parts:
        return None

    mods = 0
    for mod_part in parts[:-1]:
        m = _MOD_ALIASES.get(mod_part)
        if m is None:
            return None
        mods |= m

    key_part = parts[-1]
    vk = VK_MAP.get(key_part)
    if vk is None:
        return None
    return (mods, vk, raw)


_USER32 = None


def _user32():
    global _USER32
    if _USER32 is None:
        _USER32 = ctypes.WinDLL("user32", use_last_error=True)
    return _USER32


class GlobalHotkeyManager(QObject):
    """Registers system-wide hotkeys via Win32 `RegisterHotKey` + safe `pynput` fallback."""

    triggered = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._hwnd: int = 0
        self._id_to_action: dict[int, str] = {}
        self._fallback_key_to_action: dict[str, str] = {}
        self._listener: Any = None
        self._last_fire: dict[str, float] = {}

    @property
    def registered_hwnd(self) -> int:
        return self._hwnd

    def _emit_debounced(self, action: str) -> bool:
        now = time.monotonic()
        if (now - self._last_fire.get(action, 0.0)) < 0.25:
            return False
        self._last_fire[action] = now
        self.triggered.emit(action)
        return True

    def register(self, hwnd: int, hotkeys: dict[str, Any] | None = None) -> dict[str, list[str]]:
        self.unregister()
        self._hwnd = int(hwnd or 0)
        hk_cfg = dict(hotkeys or {})
        summary: dict[str, list[str]] = {"native": [], "fallback": [], "failed": []}

        user32 = _user32() if sys.platform == "win32" else None
        for hid, action, default_spec in _DEFAULT_HOTKEYS:
            spec = str(hk_cfg.get(action) or default_spec).strip()
            parsed = parse_hotkey(spec)
            if not parsed:
                summary["failed"].append(action)
                continue
            mods, vk, label = parsed

            ok = False
            if sys.platform == "win32" and self._hwnd and user32 is not None:
                try:
                    ok = bool(user32.RegisterHotKey(wintypes.HWND(self._hwnd), hid, mods | MOD_NOREPEAT, vk))
                except Exception:
                    ok = False

            if ok:
                self._id_to_action[hid] = action
                summary["native"].append(action)
            elif mods == 0:
                self._fallback_key_to_action[label] = action
                summary["fallback"].append(action)
            else:
                summary["failed"].append(action)

        if self._fallback_key_to_action:
            self._start_fallback_listener()

        return summary

    def _start_fallback_listener(self) -> None:
        try:
            from pynput import keyboard

            def key_label(k: Any) -> str:
                if hasattr(k, "name") and k.name:
                    return str(k.name).upper()
                if hasattr(k, "char") and k.char:
                    return str(k.char).upper()
                return ""

            def on_press(k: Any) -> None:
                lbl = key_label(k)
                if not lbl:
                    return
                action = self._fallback_key_to_action.get(lbl)
                if action:
                    self._emit_debounced(action)

            self._listener = keyboard.Listener(on_press=on_press)
            self._listener.start()
        except Exception:
            self._listener = None

    def handle_native_event(self, event_type: Any, message: Any) -> bool:
        if sys.platform != "win32":
            return False
        try:
            if bytes(event_type) != b"windows_generic_MSG":
                return False
            msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
            if msg.message == WM_HOTKEY:
                action = self._id_to_action.get(int(msg.wParam))
                if action:
                    self._emit_debounced(action)
                    return True
        except Exception:
            return False
        return False

    def unregister(self) -> None:
        if sys.platform == "win32" and self._hwnd and self._id_to_action:
            user32 = _user32()
            h = wintypes.HWND(self._hwnd)
            for hid in list(self._id_to_action):
                try:
                    user32.UnregisterHotKey(h, hid)
                except Exception:
                    pass
        self._id_to_action.clear()
        self._fallback_key_to_action.clear()
        if self._listener is not None:
            try:
                self._listener.stop()
            except Exception:
                pass
            self._listener = None

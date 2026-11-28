"""ADB touch/keyboard input mirroring Win32InputController's interface so MacroEngine can swap it."""

from __future__ import annotations

import threading
import time
from typing import Any

from dragonmacro.emulator.adb import AdbClient, AdbError

# Roblox Mobile (800x600 landscape) virtual thumbstick center & radius, and 6-slot unit bar X positions.
JOYSTICK_CENTER: tuple[int, int] = (115, 465)
JOYSTICK_RADIUS: int = 65
MOBILE_UNIT_SLOT_Y: int = 535
MOBILE_UNIT_SLOT_X: dict[str, int] = {
    "1": 262,
    "2": 317,
    "3": 372,
    "4": 427,
    "5": 482,
    "6": 537,
}
_MOVEMENT_VECTORS: dict[str, tuple[int, int]] = {
    "w": (0, -1),
    "up": (0, -1),
    "s": (0, 1),
    "down": (0, 1),
    "a": (-1, 0),
    "left": (-1, 0),
    "d": (1, 0),
    "right": (1, 0),
}
_ANDROID_KEYS: dict[str, int] = {
    "back": 4,
    "home": 3,
    "menu": 82,
    "enter": 66,
    "return": 66,
    "space": 62,
    "tab": 61,
    "esc": 111,
    "escape": 111,
    "del": 67,
    "backspace": 67,
    "up": 19,
    "down": 20,
    "left": 21,
    "right": 22,
    "volume_up": 24,
    "volume_down": 25,
    "power": 26,
    "0": 7, "1": 8, "2": 9, "3": 10, "4": 11,
    "5": 12, "6": 13, "7": 14, "8": 15, "9": 16,
}
for _c in range(ord("a"), ord("z") + 1):
    _ANDROID_KEYS[chr(_c)] = 29 + (_c - ord("a"))


def key_to_android(key: str) -> int:
    clean = str(key).strip().lower()
    if clean in _ANDROID_KEYS:
        return _ANDROID_KEYS[clean]
    if len(clean) == 1:
        ch = clean.upper()
        if "A" <= ch <= "Z":
            return 29 + (ord(ch) - ord("A"))
        if "0" <= ch <= "9":
            return 7 + (ord(ch) - ord("0"))
    raise ValueError(f"Tecla não suportada no Android: {key}")


class AdbInputController:
    """Sends taps, swipes and key events through adb, without touching the Windows cursor."""

    def __init__(
        self,
        client: AdbClient,
        *,
        dry_run: bool = False,
        require_foreground: bool = False,
        default_hold_ms: int = 60,
        tap_jitter: bool = True,
    ) -> None:
        self.client = client
        self.dry_run = dry_run
        # Kept for interface parity: the emulator has no window to foreground.
        self.require_foreground = require_foreground
        self.default_hold_ms = max(10, int(default_hold_ms))
        self.tap_jitter = tap_jitter
        self.joystick_center: tuple[int, int] = JOYSTICK_CENTER
        self.joystick_radius: int = JOYSTICK_RADIUS
        self.mobile_hotbar_tap: bool = True
        self.action_log: list[dict[str, Any]] = []
        self._lock = threading.RLock()
        self._held_keys: set[str] = set()
        self._held_touch: tuple[int, int] | None = None

    # ------------------------------------------------------------------ plumbing
    def clear_log(self) -> None:
        with self._lock:
            self.action_log.clear()

    def _record(self, op: str, **kwargs: Any) -> None:
        with self._lock:
            self.action_log.append({"op": op, **kwargs})
            if len(self.action_log) > 400:
                self.action_log = self.action_log[-400:]

    def _sh(self, cmd: str, timeout: float = 8.0) -> str:
        if self.dry_run:
            return ""
        try:
            return self.client.shell(cmd, timeout=timeout)
        except AdbError:
            return ""

    def ensure_foreground(self, hwnd: int | None = None) -> None:
        """No-op: kept so MacroEngine/recorder code paths remain unchanged."""
        return None

    # --------------------------------------------------------------------- touch
    def tap(self, x: int, y: int, hold_ms: int | None = None) -> None:
        hold = self.default_hold_ms if hold_ms is None else max(0, int(hold_ms))
        self._record("tap", x=int(x), y=int(y), hold_ms=hold)
        if self.dry_run:
            return
        if hold <= 0:
            self._sh(f"input tap {int(x)} {int(y)}")
            return
        # motionevent gives a real press duration, which Roblox mobile buttons require.
        self._sh(f"input motionevent DOWN {int(x)} {int(y)}")
        time.sleep(hold / 1000.0)
        self._sh(f"input motionevent UP {int(x)} {int(y)}")

    def click_client(
        self,
        hwnd: int | None,
        cx: int,
        cy: int,
        button: str = "left",
        clicks: int = 1,
        move_ms: int = 25,
    ) -> None:
        """ScreenCapture-style click. `hwnd` is ignored; coordinates are emulator pixels."""
        self._record("click", x=int(cx), y=int(cy), button=button, clicks=clicks)
        if self.dry_run:
            return
        for i in range(max(1, int(clicks))):
            self.tap(int(cx), int(cy))
            if i + 1 < max(1, int(clicks)):
                time.sleep(0.09)

    def long_press(self, x: int, y: int, hold_ms: int = 700) -> None:
        self.tap(x, y, hold_ms=hold_ms)

    def swipe(
        self,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
        duration_ms: int = 300,
    ) -> None:
        dur = max(30, int(duration_ms))
        self._record("swipe", x1=int(x1), y1=int(y1), x2=int(x2), y2=int(y2), duration_ms=dur)
        self._sh(f"input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {dur}")

    def touch_down(self, x: int, y: int) -> None:
        """Hold a finger down at (x, y) — used to drive the on-screen joystick."""
        self._record("touch_down", x=int(x), y=int(y))
        if self.dry_run:
            return
        if self._held_touch is not None:
            self.touch_up(*self._held_touch)
        self._held_touch = (int(x), int(y))
        self._sh(f"input motionevent DOWN {int(x)} {int(y)}")

    def touch_move(self, x: int, y: int) -> None:
        """Move the held finger; emits a synthetic swipe from the current hold point."""
        self._record("touch_move", x=int(x), y=int(y))
        if self.dry_run or self._held_touch is None:
            return
        hx, hy = self._held_touch
        self._sh(f"input motionevent MOVE {int(x)} {int(y)}")

    def touch_up(self, x: int | None = None, y: int | None = None) -> None:
        self._record("touch_up", x=x, y=y)
        if self.dry_run:
            self._held_touch = None
            return
        if x is None or y is None:
            if self._held_touch is None:
                return
            x, y = self._held_touch
        self._sh(f"input motionevent UP {int(x)} {int(y)}")
        self._held_touch = None

    def joystick_drag(self, cx: int, cy: int, dx: int, dy: int, duration_ms: int = 400) -> None:
        """Drag the virtual joystick from its centre by (dx, dy) and release."""
        self.swipe(cx, cy, cx + int(dx), cy + int(dy), duration_ms=duration_ms)

    def hold_joystick(self, cx: int, cy: int, dx: int, dy: int, hold_ms: int = 600) -> None:
        """Press the joystick centre, drag to the direction and keep it held for `hold_ms`."""
        self._record("hold_joystick", cx=int(cx), cy=int(cy), dx=int(dx), dy=int(dy), hold_ms=int(hold_ms))
        if self.dry_run:
            return
        self.touch_down(cx, cy)
        time.sleep(0.05)
        self.touch_move(cx + int(dx), cy + int(dy))
        time.sleep(max(50, int(hold_ms)) / 1000.0)
        self.touch_up(cx + int(dx), cy + int(dy))

    # ------------------------------------------------------------------ keyboard & virtual joystick
    def _compute_movement_vector(self) -> tuple[int, int]:
        vx, vy = 0, 0
        with self._lock:
            for k in self._held_keys:
                vec = _MOVEMENT_VECTORS.get(k)
                if vec:
                    vx += vec[0]
                    vy += vec[1]
        if vx == 0 and vy == 0:
            return (0, 0)
        mag = (vx * vx + vy * vy) ** 0.5
        dx = int(round((vx / mag) * self.joystick_radius))
        dy = int(round((vy / mag) * self.joystick_radius))
        return (dx, dy)

    def _sync_virtual_joystick(self) -> None:
        dx, dy = self._compute_movement_vector()
        jx, jy = self.joystick_center
        if dx == 0 and dy == 0:
            if self._held_touch is not None:
                self.touch_up()
            return
        tx, ty = jx + dx, jy + dy
        self._record("joystick_move", cx=jx, cy=jy, dx=dx, dy=dy, tx=tx, ty=ty)
        if self._held_touch is None:
            self._held_touch = (jx, jy)
            if not self.dry_run:
                self._sh(f"input motionevent DOWN {jx} {jy}")
                time.sleep(0.025)
                self._sh(f"input motionevent MOVE {tx} {ty}")
            self._held_touch = (tx, ty)
        else:
            if not self.dry_run:
                self._sh(f"input motionevent MOVE {tx} {ty}")
            self._held_touch = (tx, ty)

    def key_down(self, key: str, hwnd: int | None = None) -> None:
        clean = str(key).strip().lower()
        self._record("key_down", key=key)
        with self._lock:
            self._held_keys.add(clean)
        if clean in _MOVEMENT_VECTORS:
            self._sync_virtual_joystick()
            return
        if self.dry_run:
            return
        try:
            code = key_to_android(clean)
        except ValueError:
            return
        self._sh(f"input keyevent {code}")

    def key_up(self, key: str, hwnd: int | None = None) -> None:
        clean = str(key).strip().lower()
        self._record("key_up", key=key)
        with self._lock:
            self._held_keys.discard(clean)
        if clean in _MOVEMENT_VECTORS:
            self._sync_virtual_joystick()

    def tap_key(self, key: str, hold_ms: int = 45, hwnd: int | None = None) -> None:
        clean = str(key).strip().lower()
        self._record("tap_key", key=key, hold_ms=int(hold_ms))
        if self.mobile_hotbar_tap and clean in MOBILE_UNIT_SLOT_X:
            sx = MOBILE_UNIT_SLOT_X[clean]
            self.tap(sx, MOBILE_UNIT_SLOT_Y, hold_ms=hold_ms)
            return
        if self.dry_run:
            return
        try:
            code = key_to_android(clean)
        except ValueError:
            return
        self._sh(f"input keyevent {code}")

    def text(self, value: str) -> None:
        """Type literal text into the focused field (spaces escaped for the shell)."""
        safe = str(value).replace(" ", "%s").replace("'", "").replace('"', "")
        self._record("text", value=str(value)[:60])
        self._sh(f"input text '{safe}'")

    # --------------------------------------------------------------------- misc
    def move_to_client(self, hwnd: int | None, cx: int, cy: int, move_ms: int = 25) -> None:
        """The emulator has no hover; recorded as a no-op so mouse routes still validate."""
        self._record("mouse_move", x=int(cx), y=int(cy))
        return None

    def scroll_client(self, hwnd: int | None, cx: int, cy: int, delta: int) -> None:
        """Map wheel scroll to a vertical swipe."""
        self._record("scroll", x=int(cx), y=int(cy), delta=int(delta))
        direction = -1 if int(delta) > 0 else 1
        self.swipe(int(cx), int(cy), int(cx), int(cy) + direction * 240, duration_ms=280)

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

    def release_all(self) -> None:
        """Release any held touch so a stopped macro never leaves a finger stuck down."""
        if self._held_touch is not None:
            self.touch_up()
        with self._lock:
            self._held_keys.clear()

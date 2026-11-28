"""Engine-compatible emulator backend.

`MacroEngine` was written against two collaborators: a capture object exposing
`capture_window(hwnd)` and an input object exposing `click_client(hwnd, x, y)` and
friends. This module wraps `EmulatorSession` in proxies with those exact shapes, so
the whole automation stack (Anime Adventures controller, route player, build orders,
watchdog, notifications) runs unchanged against an Android emulator.

Because MuMu is pinned to an 800x600 landscape framebuffer, the coordinates the game
controller already knows (baseline 800x599) map almost 1:1 onto the emulator screen.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np

from dragonmacro.emulator import EmulatorSession
from dragonmacro.emulator.adb import AdbError
from dragonmacro.emulator.input_adb import AdbInputController
from dragonmacro.emulator.mumu import MumuInstance, MumuManager, ROBLOX_ANDROID_PACKAGE
from dragonmacro.emulator.screen import AdbScreenCapture

# Sentinel "window handle" used across the engine when the target is an emulator.
EMULATOR_HWND = -1

# MuMu renders Roblox landscape at this size; matches the 800x599 game baseline closely
# enough that measured button coordinates stay valid.
DEFAULT_WIDTH = 800
DEFAULT_HEIGHT = 600
DEFAULT_DPI = 160


@dataclass(slots=True)
class LandscapeResult:
    """Outcome of pinning the emulator to a landscape framebuffer."""

    ok: bool = False
    width: int = 0
    height: int = 0
    rotation: int = 0
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "width": self.width,
            "height": self.height,
            "rotation": self.rotation,
            "message": self.message,
        }


class _CaptureProxy:
    """Forwards capture calls to whichever emulator session is currently active."""

    def __init__(self, backend: "EmulatorBackend") -> None:
        self._backend = backend

    def _session(self) -> EmulatorSession:
        session = self._backend.active
        if session is None:
            raise RuntimeError("Nenhuma instância do emulador conectada.")
        return session

    # ScreenCapture-compatible surface -------------------------------------
    def capture_window(self, hwnd: int | None = None) -> np.ndarray | None:
        return self._session().capture.capture_window(hwnd)

    def capture_screen(self, force: bool = False) -> np.ndarray | None:
        return self._session().capture.capture_screen(force=force)

    def capture_region(self, x: int, y: int, width: int, height: int) -> np.ndarray | None:
        return self._session().capture.capture_region(x, y, width, height)

    @staticmethod
    def crop_region(
        image_bgr: np.ndarray, region: list[int] | tuple[int, int, int, int] | None
    ) -> tuple[np.ndarray, int, int]:
        return AdbScreenCapture.crop_region(image_bgr, region)

    def stats(self) -> dict[str, Any]:
        session = self._backend.active
        if session is None:
            return {"frames": 0, "fails": 0, "last_error": "sem sessão", "cache_ms": 0}
        return session.capture.stats()


class _InputProxy:
    """Forwards input calls to the active emulator session (ignoring window handles)."""

    def __init__(self, backend: "EmulatorBackend") -> None:
        self._backend = backend

    def _ctrl(self) -> AdbInputController:
        session = self._backend.active
        if session is None:
            raise RuntimeError("Nenhuma instância do emulador conectada.")
        return session.input

    # --- attributes the engine reads/writes directly -----------------------
    @property
    def dry_run(self) -> bool:
        return self._backend.dry_run

    @dry_run.setter
    def dry_run(self, value: bool) -> None:
        self._backend.dry_run = bool(value)

    @property
    def require_foreground(self) -> bool:
        return False

    @require_foreground.setter
    def require_foreground(self, _value: bool) -> None:
        # The emulator is driven over ADB; there is no foreground window to require.
        return None

    # --- delegated operations ---------------------------------------------
    def click_client(self, hwnd, cx, cy, button="left", clicks=1, move_ms=25) -> None:
        self._ctrl().click_client(hwnd, cx, cy, button=button, clicks=clicks, move_ms=move_ms)

    def tap_key(self, key, hold_ms=45, hwnd=None) -> None:
        self._ctrl().tap_key(key, hold_ms=hold_ms, hwnd=hwnd)

    def key_down(self, key, hwnd=None) -> None:
        self._ctrl().key_down(key, hwnd=hwnd)

    def key_up(self, key, hwnd=None) -> None:
        self._ctrl().key_up(key, hwnd=hwnd)

    def move_to_client(self, hwnd, cx, cy, move_ms=25) -> None:
        self._ctrl().move_to_client(hwnd, cx, cy, move_ms=move_ms)

    def scroll_client(self, hwnd, cx, cy, delta) -> None:
        self._ctrl().scroll_client(hwnd, cx, cy, delta)

    @staticmethod
    def sleep_ms(ms, stop_event=None, pause_event=None) -> bool:
        return AdbInputController.sleep_ms(ms, stop_event=stop_event, pause_event=pause_event)

    def _record(self, op: str, **kwargs: Any) -> None:
        session = self._backend.active
        if session is not None:
            session.input._record(op, **kwargs)

    def clear_log(self) -> None:
        session = self._backend.active
        if session is not None:
            session.input.clear_log()

    def release_all(self) -> None:
        session = self._backend.active
        if session is not None:
            session.input.release_all()

    # --- emulator-only helpers used by the UI -----------------------------
    def swipe(self, x1, y1, x2, y2, duration_ms=300) -> None:
        self._ctrl().swipe(x1, y1, x2, y2, duration_ms=duration_ms)

    def long_press(self, x, y, hold_ms=700) -> None:
        self._ctrl().long_press(x, y, hold_ms=hold_ms)

    def hold_joystick(self, cx, cy, dx, dy, hold_ms=600) -> None:
        self._ctrl().hold_joystick(cx, cy, dx, dy, hold_ms=hold_ms)


class EmulatorBackend:
    """Owns MuMu instances, keeps one ADB session per index, and exposes engine proxies."""

    def __init__(
        self,
        *,
        manager: MumuManager | None = None,
        dry_run: bool = False,
        width: int = DEFAULT_WIDTH,
        height: int = DEFAULT_HEIGHT,
        dpi: int = DEFAULT_DPI,
        auto_launch_roblox: bool = True,
    ) -> None:
        self.manager = manager or MumuManager()
        self.dry_run = dry_run
        self.width = int(width)
        self.height = int(height)
        self.dpi = int(dpi)
        self.auto_launch_roblox = bool(auto_launch_roblox)
        self._sessions: dict[int, EmulatorSession] = {}
        self._active_index: int = -1
        self._lock = threading.RLock()
        self.last_error = ""
        self.capture = _CaptureProxy(self)
        self.input = _InputProxy(self)

    # ------------------------------------------------------------------ state
    @property
    def available(self) -> bool:
        return self.manager.available

    @property
    def active_index(self) -> int:
        return self._active_index

    @property
    def active(self) -> EmulatorSession | None:
        with self._lock:
            if self._active_index < 0:
                return None
            return self._sessions.get(self._active_index)

    @property
    def connected(self) -> bool:
        session = self.active
        return bool(session and session.connected)

    def is_alive(self, _hwnd: int | None = None) -> bool:
        """Drop-in replacement for `RobloxWindowManager.is_valid_window`."""
        return self.connected

    # -------------------------------------------------------------- discovery
    def instances(self) -> list[dict[str, Any]]:
        return [inst.to_dict() for inst in self.manager.list_instances()]

    def find_instance(self, index: int) -> MumuInstance | None:
        return self.manager.get_instance(index)

    # ------------------------------------------------------------- lifecycle
    def connect(self, index: int = 0, *, force: bool = False, landscape: bool = True) -> dict[str, Any]:
        """Attach ADB to one MuMu instance and optionally pin it to landscape."""
        with self._lock:
            session = self._sessions.get(index)
            if session is None:
                session = EmulatorSession(index, manager=self.manager, dry_run=self.dry_run)
                self._sessions[index] = session
            if not session.connect(force=force):
                self.last_error = session.last_error or "Falha ao conectar ADB."
                return self.status()
            self._active_index = index
            self.last_error = ""

        if landscape and not self.dry_run:
            # Unlock first: while the keyguard is up, screencap returns the lock screen
            # and any size/rotation change is reverted when the keyguard clears.
            self.ensure_unlocked()
            res = self.ensure_landscape()
            if not res.ok:
                self.last_error = res.message

        if self.auto_launch_roblox:
            try:
                session.launch_roblox()
            except Exception:
                pass
        return self.status()

    def disconnect(self, index: int | None = None) -> dict[str, Any]:
        with self._lock:
            targets = [index] if index is not None else list(self._sessions.keys())
            for idx in targets:
                session = self._sessions.pop(idx, None)
                if session is not None:
                    session.disconnect()
            if index is None or index == self._active_index:
                self._active_index = -1
        return self.status()

    def ensure_landscape(
        self,
        width: int | None = None,
        height: int | None = None,
    ) -> LandscapeResult:
        """Force a landscape framebuffer matching the game's 800x599 baseline.

        MuMu's panel is natively 600x800 portrait and the compositor already renders an
        800x600 landscape framebuffer once `user_rotation 1` is set. A `wm size WxH`
        override is actively harmful: Android interprets the override in the *rotated*
        coordinate space, so `wm size 800x600` produces a 600x800 framebuffer. The
        correct sequence is therefore `wm size reset` (drop any stale override) plus
        rotation, verified against the real captured frame rather than `wm size`.
        """
        session = self.active
        if session is None or session.client is None:
            return LandscapeResult(ok=False, message="Sessão do emulador não conectada.")
        target_w = int(width or self.width)
        target_h = int(height or self.height)
        if self.dry_run:
            return LandscapeResult(ok=True, width=target_w, height=target_h, message="dry-run")

        client = session.client

        def measure(tag: str) -> LandscapeResult | None:
            frame = session.capture.capture_screen(force=True)
            if frame is not None and frame.shape[1] > frame.shape[0]:
                info = client.device_info()
                # Report the real framebuffer, never the native-order override.
                info["width"] = int(frame.shape[1])
                info["height"] = int(frame.shape[0])
                session._info = info
                session.capture.cache_ms = 0
                session.capture._last_frame = None
                return LandscapeResult(
                    ok=True,
                    width=int(frame.shape[1]),
                    height=int(frame.shape[0]),
                    rotation=1,
                    message=tag,
                )
            return None

        try:
            # Preferred path: no size override at all, just pin the rotation.
            client.shell(
                "settings put system accelerometer_rotation 0; "
                "settings put system user_rotation 1; wm size reset",
                timeout=15.0,
            )
            time.sleep(1.5)
            result = measure("")
            if result is not None:
                return result

            # Last resort for panels that refuse to rotate natively: write the override
            # in portrait (native) order so the compositor yields a landscape frame.
            native_w, native_h = min(target_w, target_h), max(target_w, target_h)
            client.shell(
                "settings put system accelerometer_rotation 0; "
                f"settings put system user_rotation 1; wm size {native_w}x{native_h}",
                timeout=15.0,
            )
            time.sleep(1.5)
            result = measure("")
            if result is not None:
                return result

            frame = session.capture.capture_screen(force=True)
            got = f"{frame.shape[1]}x{frame.shape[0]}" if frame is not None else "sem frame"
            return LandscapeResult(
                ok=False,
                width=int(frame.shape[1]) if frame is not None else 0,
                height=int(frame.shape[0]) if frame is not None else 0,
                rotation=1,
                message=f"Emulador ficou em {got} (esperado paisagem).",
            )
        except AdbError as exc:
            return LandscapeResult(ok=False, message=str(exc))

    def lock_state(self) -> dict[str, Any]:
        """Report whether the keyguard is up and whether the framebuffer is blank.

        `screencap` returns an all-black frame whenever a secure window (PIN/pattern
        keyguard) owns the display, so a black frame is treated as "locked or secure"
        instead of being handed to the vision stack as a real screenshot.
        """
        session = self.active
        if session is None or session.client is None:
            return {"locked": False, "secure": False, "blank": False, "reason": "sem sessão"}
        client = session.client
        try:
            raw = client.shell(
                "dumpsys window | grep -m1 -E 'mDreamingLockscreen'; "
                "dumpsys window | grep -m1 -E 'mCurrentFocus'; "
                "dumpsys power | grep -m1 -E 'mWakefulness'",
                timeout=8.0,
            )
        except AdbError:
            raw = ""
        dreaming = "mDreamingLockscreen=true" in raw
        shade = "NotificationShade" in raw
        awake = "mWakefulness=Awake" in raw
        frame = session.capture.capture_screen(force=True)
        blank = frame is None or float(frame.mean()) < 1.0
        secure = bool(blank and (dreaming or shade))
        return {
            "locked": bool(dreaming or shade),
            "secure": secure,
            "blank": blank,
            "awake": awake,
            "reason": "keyguard ativo" if dreaming else ("gaveta de notificações" if shade else ""),
        }

    def ensure_unlocked(self) -> bool:
        """Wake the device and clear the keyguard so the game is actually visible.

        MuMu can boot into a PIN-locked keyguard; while it is up, `screencap` returns an
        all-black secure frame and taps land on the keyguard. This only uses supported
        shell entry points — it never deletes `locksettings.db`, which corrupts the
        lock-settings service (`SQLITE_READONLY_DBMOVED`) and requires a VM restart.
        """
        session = self.active
        if session is None or session.client is None or self.dry_run:
            return False
        client = session.client
        try:
            client.shell(
                "settings put secure lockscreen.disabled 1; "
                "settings put global stay_on_while_plugged_in 7; "
                "settings put system screen_off_timeout 2147483647; "
                "svc power stayon true",
                timeout=10.0,
            )
            client.shell("input keyevent KEYCODE_WAKEUP", timeout=8.0)
            time.sleep(0.6)
            # Clear the notification shade if it is covering the game.
            client.shell("cmd statusbar collapse", timeout=8.0)
            client.shell("wm dismiss-keyguard", timeout=8.0)
            time.sleep(1.0)
            # Swipe up as a fallback for builds that ignore dismiss-keyguard.
            client.shell("input swipe 400 620 400 140 220", timeout=10.0)
            time.sleep(1.0)
            client.shell("cmd statusbar collapse", timeout=8.0)
            time.sleep(0.6)
            state = self.lock_state()
            return not state.get("secure", False)
        except AdbError:
            return False

    # ------------------------------------------------------------- convenience
    def screenshot(self, *, quality: int = 82) -> dict[str, Any]:
        """Grab the emulator screen and return it as a data URL for the UI."""
        import base64

        from PIL import Image
        import io

        session = self.active
        if session is None:
            raise RuntimeError("Nenhuma instância do emulador conectada.")
        frame = session.capture.capture_screen()
        if frame is None:
            raise RuntimeError("Não foi possível capturar a tela do emulador.")
        if float(frame.mean()) < 1.0:
            state = self.lock_state()
            raise RuntimeError(
                "A tela do emulador está preta"
                + (f" ({state['reason']}). Desbloqueie a instância no MuMu." if state.get("reason") else
                   ". Verifique se o display está ligado ou se há um PIN ativo.")
            )
        img = Image.fromarray(frame[:, :, ::-1])
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=quality)
        raw = buf.getvalue()
        return {
            "width": int(frame.shape[1]),
            "height": int(frame.shape[0]),
            "data_url": "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii"),
        }

    def tap(self, x: int, y: int, hold_ms: int = 60) -> None:
        session = self.active
        if session is None:
            raise RuntimeError("Nenhuma instância do emulador conectada.")
        session.input.tap(int(x), int(y), hold_ms=hold_ms)

    def launch_roblox(self, index: int | None = None) -> bool:
        idx = self._active_index if index is None else int(index)
        if idx < 0:
            return False
        return self.manager.launch_app(idx, ROBLOX_ANDROID_PACKAGE)

    def close_roblox(self, index: int | None = None) -> bool:
        idx = self._active_index if index is None else int(index)
        if idx < 0:
            return False
        return self.manager.close_app(idx, ROBLOX_ANDROID_PACKAGE)

    def foreground_package(self) -> str:
        session = self.active
        if session is None or not session.connected:
            return ""
        return session.foreground_package()

    # ----------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        session = self.active
        inst = self.manager.get_instance(self._active_index) if self._active_index >= 0 else None
        info = dict(session.device) if session is not None else {}
        fg = ""
        if session is not None and session.connected:
            try:
                fg = session.foreground_package()
            except Exception:
                fg = ""
        return {
            "available": self.available,
            "manager_path": self.manager.manager_path,
            "instances": self.instances(),
            "connected": self.connected,
            "active_index": self._active_index,
            "instance": inst.to_dict() if inst else None,
            "serial": session.serial if session is not None else "",
            "android": str(info.get("android", "")),
            "model": str(info.get("model", "")),
            "width": int(info.get("width", 0)),
            "height": int(info.get("height", 0)),
            "density": int(info.get("density", 0)),
            "foreground_package": fg,
            "roblox_foreground": fg == ROBLOX_ANDROID_PACKAGE,
            "dry_run": self.dry_run,
            "last_error": self.last_error,
            "lock_state": self.lock_state() if session is not None and session.connected else None,
        }


__all__ = [
    "EMULATOR_HWND",
    "EmulatorBackend",
    "LandscapeResult",
    "DEFAULT_WIDTH",
    "DEFAULT_HEIGHT",
    "DEFAULT_DPI",
]

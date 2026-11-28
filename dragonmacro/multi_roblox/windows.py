"""Win32 multi-instance Roblox window enumeration, DPI-exact 800x599 fitting, docking and tiling."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import ctypes
from ctypes import wintypes
import sys
import threading
from typing import Any

_SW_RESTORE = 9
_HWND_TOP = 0
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_GWL_STYLE = -16
_GWL_EXSTYLE = -20
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_SPI_GETWORKAREA = 0x0030


@dataclass(slots=True)
class RobloxInstanceInfo:
    hwnd: int
    pid: int
    title: str
    exe_name: str
    x: int
    y: int
    width: int
    height: int
    client_w: int
    client_h: int
    account_label: str = ""
    is_minimized: bool = False
    is_docked: bool = False
    macro_state: str = "idle"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def compute_tile_layout(
    count: int,
    cols: int = 2,
    margin: int = 8,
    work_area: tuple[int, int, int, int] = (0, 0, 1920, 1040),
    item_w: int = 800,
    item_h: int = 599,
) -> list[tuple[int, int, int, int]]:
    """Compute non-overlapping grid slots `(x, y, w, h)` fitted inside `work_area`."""
    if count <= 0:
        return []
    cols = max(1, min(cols, count))
    rows = (count + cols - 1) // cols
    wa_x, wa_y, wa_r, wa_b = work_area
    avail_w = max(320, wa_r - wa_x)
    avail_h = max(240, wa_b - wa_y)

    max_slot_w = max(200, (avail_w - margin * (cols + 1)) // cols)
    max_slot_h = max(160, (avail_h - margin * (rows + 1)) // rows)
    scale = min(1.0, max_slot_w / float(item_w), max_slot_h / float(item_h))
    slot_w = max(200, int(round(item_w * scale)))
    slot_h = max(150, int(round(item_h * scale)))

    slots: list[tuple[int, int, int, int]] = []
    for idx in range(count):
        r = idx // cols
        c = idx % cols
        x = wa_x + margin + c * (slot_w + margin)
        y = wa_y + margin + r * (slot_h + margin)
        slots.append((x, y, slot_w, slot_h))
    return slots


_USER32 = None
_KERNEL32 = None


def _win32():
    global _USER32, _KERNEL32
    if _USER32 is None or _KERNEL32 is None:
        _USER32 = ctypes.WinDLL("user32", use_last_error=True)
        _KERNEL32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return _USER32, _KERNEL32


def _process_exe_name(pid: int) -> str:
    if sys.platform != "win32" or pid <= 0:
        return ""
    _, kernel32 = _win32()
    handle = kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            full = buf.value
            return full.rsplit("\\", 1)[-1]
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _get_work_area() -> tuple[int, int, int, int]:
    if sys.platform != "win32":
        return (0, 0, 1920, 1040)
    user32, _ = _win32()
    rect = wintypes.RECT()
    if user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
        return (rect.left, rect.top, rect.right, rect.bottom)
    return (0, 0, 1920, 1040)


class RobloxWindowManager:
    """Detects, fits (800x599 client area), docks, focuses and tiles Roblox windows."""

    ROBLOX_EXES = {
        "robloxplayerbeta.exe",
        "robloxplayer.exe",
        "windows10universal.exe",
        "eurotrucks_roblox.exe",
    }

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._account_labels: dict[int, str] = {}
        self._macro_states: dict[int, str] = {}
        self._docked_hwnd: int | None = None

    def bind_account_label(self, hwnd: int, label: str) -> None:
        with self._lock:
            clean = label.strip()
            if clean:
                self._account_labels[int(hwnd)] = clean
            else:
                self._account_labels.pop(int(hwnd), None)

    def set_macro_state(self, hwnd: int, state: str) -> None:
        with self._lock:
            self._macro_states[int(hwnd)] = state

    def set_docked_hwnd(self, hwnd: int | None) -> None:
        with self._lock:
            self._docked_hwnd = int(hwnd) if hwnd else None

    def get_docked_hwnd(self) -> int | None:
        with self._lock:
            return self._docked_hwnd

    @staticmethod
    def is_valid_window(hwnd: int) -> bool:
        if sys.platform != "win32" or not hwnd:
            return False
        user32, _ = _win32()
        return bool(user32.IsWindow(wintypes.HWND(hwnd)) and user32.IsWindowVisible(wintypes.HWND(hwnd)))

    @staticmethod
    def get_client_rect_screen(hwnd: int) -> tuple[int, int, int, int] | None:
        if sys.platform != "win32" or not hwnd:
            return None
        user32, _ = _win32()
        crect = wintypes.RECT()
        if not user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(crect)):
            return None
        pt = wintypes.POINT(0, 0)
        if not user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt)):
            return None
        return (pt.x, pt.y, crect.right - crect.left, crect.bottom - crect.top)

    def list_instances(self, own_pid: int | None = None) -> list[RobloxInstanceInfo]:
        if sys.platform != "win32":
            return []
        user32, _ = _win32()
        found: list[RobloxInstanceInfo] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value.strip()
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if own_pid and pid.value == own_pid:
                return True

            exe_name = _process_exe_name(pid.value)
            exe_low = exe_name.lower()
            is_roblox = exe_low in self.ROBLOX_EXES or (
                title == "Roblox" and "dragon" not in exe_low and "python" not in exe_low
            )
            if not is_roblox:
                return True

            wrect = wintypes.RECT()
            crect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(wrect))
            user32.GetClientRect(hwnd, ctypes.byref(crect))
            is_min = bool(user32.IsIconic(hwnd))
            ihwnd = int(hwnd)
            with self._lock:
                label = self._account_labels.get(ihwnd, "")
                mstate = self._macro_states.get(ihwnd, "idle")
                docked = self._docked_hwnd == ihwnd
            found.append(
                RobloxInstanceInfo(
                    hwnd=ihwnd,
                    pid=int(pid.value),
                    title=title,
                    exe_name=exe_name or "Roblox",
                    x=wrect.left,
                    y=wrect.top,
                    width=max(0, wrect.right - wrect.left),
                    height=max(0, wrect.bottom - wrect.top),
                    client_w=max(0, crect.right - crect.left),
                    client_h=max(0, crect.bottom - crect.top),
                    account_label=label,
                    is_minimized=is_min,
                    is_docked=docked,
                    macro_state=mstate,
                )
            )
            return True

        cb = WNDENUMPROC(callback)
        user32.EnumWindows(cb, 0)
        return found

    def get_instance_info(self, hwnd: int) -> RobloxInstanceInfo | None:
        """Fast single-window query avoiding full EnumWindows traversal on periodic ticks."""
        if sys.platform != "win32" or not self.is_valid_window(hwnd):
            return None
        user32, _ = _win32()
        h = wintypes.HWND(hwnd)
        length = user32.GetWindowTextLengthW(h)
        title = ""
        if length > 0:
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(h, buf, length + 1)
            title = buf.value.strip()
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        wrect = wintypes.RECT()
        crect = wintypes.RECT()
        user32.GetWindowRect(h, ctypes.byref(wrect))
        user32.GetClientRect(h, ctypes.byref(crect))
        is_min = bool(user32.IsIconic(h))
        ihwnd = int(hwnd)
        with self._lock:
            label = self._account_labels.get(ihwnd, "")
            mstate = self._macro_states.get(ihwnd, "idle")
            docked = self._docked_hwnd == ihwnd
        return RobloxInstanceInfo(
            hwnd=ihwnd,
            pid=int(pid.value),
            title=title or "Roblox",
            exe_name="Roblox",
            x=wrect.left,
            y=wrect.top,
            width=max(0, wrect.right - wrect.left),
            height=max(0, wrect.bottom - wrect.top),
            client_w=max(0, crect.right - crect.left),
            client_h=max(0, crect.bottom - crect.top),
            account_label=label,
            is_minimized=is_min,
            is_docked=docked,
            macro_state=mstate,
        )

    @staticmethod
    def get_foreground_hwnd() -> int:
        if sys.platform != "win32":
            return 0
        user32, _ = _win32()
        return int(user32.GetForegroundWindow() or 0)

    def get_window_chrome_size(self, hwnd: int) -> tuple[int, int]:
        """Return `(left_border, top_chrome)` pixel offsets from outer window rect to client (0, 0)."""
        if sys.platform != "win32" or not hwnd:
            return (8, 31)
        user32, _ = _win32()
        wrect = wintypes.RECT()
        if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wrect)):
            return (8, 31)
        c_screen = self.get_client_rect_screen(hwnd)
        if not c_screen:
            return (8, 31)
        left_border = max(0, int(c_screen[0]) - int(wrect.left))
        top_chrome = max(0, int(c_screen[1]) - int(wrect.top))
        return (left_border, top_chrome)

    def bring_above(self, hwnd: int, reference_hwnd: int | None = None) -> bool:
        """Raise `hwnd` visibly without activating it, keeping `reference_hwnd` directly below it."""
        if sys.platform != "win32" or not self.is_valid_window(hwnd):
            return False
        user32, _ = _win32()
        h = wintypes.HWND(hwnd)
        if user32.IsIconic(h):
            user32.ShowWindow(h, _SW_RESTORE)
        flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE
        user32.SetWindowPos(h, wintypes.HWND(_HWND_TOP), 0, 0, 0, 0, flags)
        if reference_hwnd and int(reference_hwnd) != int(hwnd) and user32.IsWindow(wintypes.HWND(reference_hwnd)):
            user32.SetWindowPos(wintypes.HWND(reference_hwnd), h, 0, 0, 0, 0, flags)
        return True

    def lower_behind(self, hwnd: int, reference_hwnd: int) -> bool:
        """Place `hwnd` directly behind `reference_hwnd` without stealing focus."""
        if sys.platform != "win32" or not hwnd or not reference_hwnd or int(hwnd) == int(reference_hwnd):
            return False
        user32, _ = _win32()
        if not user32.IsWindow(wintypes.HWND(hwnd)) or not user32.IsWindow(wintypes.HWND(reference_hwnd)):
            return False
        flags = _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE
        user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(reference_hwnd), 0, 0, 0, 0, flags)
        return True

    def fit_client_size(
        self,
        hwnd: int,
        target_w: int = 800,
        target_h: int = 599,
        x: int | None = None,
        y: int | None = None,
        *,
        raise_window: bool = False,
    ) -> tuple[int, int, int, int] | None:
        """Resize window so its inner client area is exactly `target_w x target_h`."""
        if sys.platform != "win32" or not self.is_valid_window(hwnd):
            return None
        user32, _ = _win32()
        h = wintypes.HWND(hwnd)
        if user32.IsIconic(h):
            user32.ShowWindow(h, _SW_RESTORE)

        wrect = wintypes.RECT()
        crect = wintypes.RECT()
        user32.GetWindowRect(h, ctypes.byref(wrect))
        user32.GetClientRect(h, ctypes.byref(crect))
        frame_w = max(0, (wrect.right - wrect.left) - (crect.right - crect.left))
        frame_h = max(0, (wrect.bottom - wrect.top) - (crect.bottom - crect.top))

        if frame_w == 0 and frame_h == 0:
            style = user32.GetWindowLongW(h, _GWL_STYLE)
            exstyle = user32.GetWindowLongW(h, _GWL_EXSTYLE)
            adj = wintypes.RECT(0, 0, target_w, target_h)
            if user32.AdjustWindowRectEx(ctypes.byref(adj), style, False, exstyle):
                outer_w = adj.right - adj.left
                outer_h = adj.bottom - adj.top
            else:
                outer_w, outer_h = target_w, target_h
        else:
            outer_w = target_w + frame_w
            outer_h = target_h + frame_h

        new_x = wrect.left if x is None else int(x)
        new_y = wrect.top if y is None else int(y)
        insert_after = wintypes.HWND(_HWND_TOP) if raise_window else 0
        flags = _SWP_NOACTIVATE if raise_window else (_SWP_NOZORDER | _SWP_NOACTIVATE)
        user32.SetWindowPos(
            h,
            insert_after,
            new_x,
            new_y,
            outer_w,
            outer_h,
            flags,
        )
        return (new_x, new_y, outer_w, outer_h)

    def position_over_rect(
        self,
        hwnd: int,
        x: int,
        y: int,
        target_w: int = 800,
        target_h: int = 599,
        *,
        align_top_outer: bool = True,
        raise_window: bool = False,
    ) -> bool:
        """Align a Roblox window inside the `#dock` rect with exact `target_w x target_h` client area."""
        if sys.platform != "win32" or not self.is_valid_window(hwnd):
            return False
        user32, _ = _win32()
        h = wintypes.HWND(hwnd)
        if user32.IsIconic(h):
            user32.ShowWindow(h, _SW_RESTORE)

        dx, dy = self.get_window_chrome_size(hwnd)
        new_x = int(x) - dx
        new_y = int(y) if align_top_outer else (int(y) - dy)
        res = self.fit_client_size(
            hwnd,
            target_w=target_w,
            target_h=target_h,
            x=new_x,
            y=new_y,
            raise_window=raise_window,
        )
        return res is not None

    def tile_windows(self, hwnds: list[int] | None = None, cols: int = 2, margin: int = 8) -> int:
        """Arrange multiple Roblox windows in a non-overlapping grid."""
        if sys.platform != "win32":
            return 0
        if hwnds is None:
            hwnds = [inst.hwnd for inst in self.list_instances()]
        valid = [h for h in hwnds if self.is_valid_window(h)]
        if not valid:
            return 0
        slots = compute_tile_layout(len(valid), cols=cols, margin=margin, work_area=_get_work_area())
        user32, _ = _win32()
        for hwnd, (sx, sy, sw, sh) in zip(valid, slots):
            h = wintypes.HWND(hwnd)
            if user32.IsIconic(h):
                user32.ShowWindow(h, _SW_RESTORE)
            user32.SetWindowPos(h, 0, sx, sy, sw, sh, _SWP_NOZORDER | _SWP_NOACTIVATE)
        return len(valid)

    def focus_window(self, hwnd: int) -> bool:
        if sys.platform != "win32" or not self.is_valid_window(hwnd):
            return False
        user32, _ = _win32()
        h = wintypes.HWND(hwnd)
        if user32.IsIconic(h):
            user32.ShowWindow(h, _SW_RESTORE)
        return bool(user32.SetForegroundWindow(h))

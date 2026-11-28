from __future__ import annotations

import ctypes
from ctypes import wintypes
import gc
from pathlib import Path
import threading
from unittest.mock import MagicMock

from PySide6.QtCore import QEventLoop, QTimer, Qt
from PySide6.QtWidgets import QApplication, QWidget

from dragonmacro.paths import AppPaths
from dragonmacro.ui.hotkeys import MOD_ALT, MOD_CONTROL, MOD_SHIFT, WM_HOTKEY, GlobalHotkeyManager, parse_hotkey
from dragonmacro.ui.main_window import DragonMainWindow


def _pump(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_parse_hotkey_variants():
    assert parse_hotkey("F1") == (0, 0x70, "F1")
    assert parse_hotkey("f2") == (0, 0x71, "F2")
    assert parse_hotkey("F3") == (0, 0x72, "F3")
    assert parse_hotkey("F4") == (0, 0x73, "F4")
    assert parse_hotkey("Ctrl+F5") == (MOD_CONTROL, 0x74, "CTRL+F5")
    assert parse_hotkey("Alt+Shift+p") == (MOD_ALT | MOD_SHIFT, ord("P"), "ALT+SHIFT+P")
    assert parse_hotkey("") is None
    assert parse_hotkey("UnknownKeyXYZ") is None


def test_global_hotkey_native_wm_hotkey_and_debounce():
    app = QApplication.instance() or QApplication([])
    fired: list[str] = []

    class ProbeWidget(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.mgr = GlobalHotkeyManager(self)
            self.mgr.triggered.connect(fired.append, Qt.ConnectionType.QueuedConnection)

        def nativeEvent(self, eventType, message):  # noqa: N802
            if self.mgr.handle_native_event(eventType, message):
                return True, 0
            return super().nativeEvent(eventType, message)

    w = ProbeWidget()
    hwnd = int(w.winId())
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        # Use F6-F9 so we never collide if F1-F4 are held by another live instance
        summary = w.mgr.register(
            hwnd,
            {"fit_window": "F6", "start": "F7", "stop": "F8", "pause": "F9"},
        )
        assert set(summary["native"]) == {"fit_window", "start", "stop", "pause"}

        for hid in (0xD001, 0xD002, 0xD003, 0xD004):
            user32.PostMessageW(wintypes.HWND(hwnd), WM_HOTKEY, hid, 0)
        # Rapid duplicate for 0xD002 should be debounced
        user32.PostMessageW(wintypes.HWND(hwnd), WM_HOTKEY, 0xD002, 0)
        _pump(80)
        assert fired == ["fit_window", "start", "stop", "pause"]
    finally:
        w.mgr.unregister()
        w.close()
        w.deleteLater()
        app.processEvents()
        del w
        gc.collect()


def test_cross_thread_signal_delivery():
    app = QApplication.instance() or QApplication([])
    fired: list[str] = []
    mgr = GlobalHotkeyManager()
    mgr.triggered.connect(fired.append, Qt.ConnectionType.QueuedConnection)
    try:
        t = threading.Thread(target=lambda: mgr._emit_debounced("start"))
        t.start()
        t.join(timeout=2)
        _pump(80)
        assert fired == ["start"]
    finally:
        mgr.unregister()
        mgr.deleteLater()
        app.processEvents()
        del mgr
        gc.collect()


def test_main_window_hotkeys_trigger_actions_and_unregister(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    win = DragonMainWindow(paths=paths)
    win.show()
    try:
        win.bridge.dispatch("set", {"key": "hotkeys", "value": {"fit_window": "F6", "start": "F7", "stop": "F8", "pause": "F9"}})
        _pump(80)

        calls: list[tuple[str, dict]] = []
        orig_dispatch = win.bridge.dispatch

        def fake_dispatch(name: str, args=None):
            if name in ("macro_start", "macro_stop", "macro_pause"):
                calls.append((name, dict(args or {})))
                return {"running": name != "macro_stop", "paused": name == "macro_pause"}
            return orig_dispatch(name, args)

        win.bridge.dispatch = fake_dispatch  # type: ignore[method-assign]
        win._on_fit_window = MagicMock(return_value={"resized": True})  # type: ignore[method-assign]

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hwnd = int(win.winId())
        for hid in (0xD001, 0xD002, 0xD004, 0xD003):
            user32.PostMessageW(wintypes.HWND(hwnd), WM_HOTKEY, hid, 0)
        _pump(120)

        win._on_fit_window.assert_called_once()
        assert [c[0] for c in calls] == ["macro_start", "macro_pause", "macro_stop"]
    finally:
        win.bridge.dispatch = orig_dispatch  # type: ignore[method-assign]
        win.close()
        win.deleteLater()
        app.processEvents()
        assert win._hotkeys._id_to_action == {}
        del win
        gc.collect()

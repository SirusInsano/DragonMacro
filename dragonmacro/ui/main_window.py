"""PySide6 main window hosting QtWebEngine UI, QWebChannel bridge, Roblox docking, hotkeys, and tray."""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import QEvent, QTimer, Qt, QUrl
from PySide6.QtGui import QAction, QColor, QIcon
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication, QMainWindow, QMenu, QStyle, QSystemTrayIcon

from dragonmacro.paths import AppPaths
from dragonmacro.ui.bridge import DragonBridge
from dragonmacro.ui.dragontalk_browser import DragonTalkConnectWindow
from dragonmacro.ui.floating_popup import DragonFloatingPopup
from dragonmacro.ui.hotkeys import GlobalHotkeyManager
from dragonmacro.ui.overlay import PlacementOverlay
from dragonmacro.ui.roblox_browser import RobloxAccountBrowserWindow, RobloxLoginWindow


class LoggingWebPage(QWebEnginePage):
    """QWebEnginePage capturing JS console errors for diagnostics and tests."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.js_errors: list[str] = []

    def javaScriptConsoleMessage(self, level, message, lineNumber, sourceID) -> None:  # noqa: N802
        if level == QWebEnginePage.JavaScriptConsoleMessageLevel.ErrorMessageLevel:
            self.js_errors.append(f"{sourceID}:{lineNumber}: {message}")
        super().javaScriptConsoleMessage(level, message, lineNumber, sourceID)


class DragonMainWindow(QMainWindow):
    """Frameless dark-glass desktop window with docked Roblox stage slot and live right panel."""

    def __init__(self, paths: AppPaths | None = None) -> None:
        super().__init__()
        self.paths = paths or AppPaths.default()
        self.setWindowTitle("DragonMacro")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setStyleSheet("background:#07060d;")

        self._dock_rect = (82, 60, 800, 599)
        self._covered = False
        self._overlay_visible = False
        self._last_placed: tuple[int, int, int] | None = None
        self._last_tick_key: tuple | None = None
        self._sync_tick: int = 0
        self._cached_instance_count: int = 0
        self._overlay = PlacementOverlay()
        self._hotkeys = GlobalHotkeyManager(self)
        self._hotkeys.triggered.connect(self._on_hotkey_triggered, Qt.ConnectionType.QueuedConnection)
        self._hotkeys_hwnd: int = 0
        self._login_win: RobloxLoginWindow | None = None
        self._account_browsers: list[RobloxAccountBrowserWindow] = []
        self._dragontalk_win: DragonTalkConnectWindow | None = None
        self._floating_popup: DragonFloatingPopup | None = None

        self.bridge = DragonBridge(
            paths=self.paths,
            on_dock_rect=self._on_dock_rect,
            on_dock_toggle=self._on_dock_toggle,
            on_dock_refresh=self._sync_dock,
            on_fit_window=self._on_fit_window,
            on_overlay_change=self._on_overlay_change,
            on_window_action=self._on_window_action,
            on_covered=self._on_covered,
            on_open_login_browser=self._open_login_browser,
            on_open_account_browser=self._open_account_browser,
            on_open_dragontalk_connect=self._open_dragontalk_connect,
            on_hotkeys_changed=self._reload_hotkeys,
            on_popup_action=self._on_popup_action,
        )

        self.view = QWebEngineView(self)
        self._page = LoggingWebPage(self.view)
        self.view.setPage(self._page)
        self._page.setBackgroundColor(QColor("#07060d"))
        settings = self.view.settings()
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        settings.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)

        self.channel = QWebChannel(self._page)
        self.channel.registerObject("bridge", self.bridge)
        self._page.setWebChannel(self.channel)

        self.setCentralWidget(self.view)
        self.setMinimumSize(1120, 660)
        self._fit_to_screen()

        index_url = QUrl.fromLocalFile(str(self.paths.static_dir / "index.html"))
        self.view.load(index_url)

        self._sync_timer = QTimer(self)
        self._sync_timer.setInterval(1200)
        self._sync_timer.timeout.connect(self._periodic_sync)
        self._sync_timer.start()

        self.bridge.notifications.start_retry_worker()
        self._setup_tray()
        self._reload_hotkeys()

    @property
    def js_errors(self) -> list[str]:
        return list(self._page.js_errors)

    def _fit_to_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if not screen:
            self.resize(1344, 728)
            return
        avail = screen.availableGeometry()
        w = min(1440, max(1160, avail.width() if avail.height() < 800 else avail.width() - 16))
        h_target = avail.height() if avail.height() < 800 else avail.height() - 16
        h = min(860, max(680, h_target))
        w = min(w, avail.width())
        h = min(h, avail.height())
        x = avail.x() + max(0, (avail.width() - w) // 2)
        y = avail.y() + max(0, (avail.height() - h) // 2)
        self.setGeometry(x, y, w, h)

    def _load_app_icon(self) -> QIcon:
        ico_path = self.paths.static_dir / "assets" / "dragon_logo.ico"
        png_path = self.paths.static_dir / "assets" / "dragon_logo.png"
        if ico_path.exists():
            return QIcon(str(ico_path))
        if png_path.exists():
            return QIcon(str(png_path))
        return self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)

    def _setup_tray(self) -> None:
        icon = self._load_app_icon()
        self.setWindowIcon(icon)
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self._tray = QSystemTrayIcon(icon, self)
        menu = QMenu()
        act_show = QAction("Mostrar DragonMacro", self)
        act_show.triggered.connect(self._restore_window)
        act_quit = QAction("Sair", self)
        act_quit.triggered.connect(self.close)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_quit)
        self._tray.setContextMenu(menu)
        self._tray.setToolTip("DragonMacro — Rede Dragon")
        self._tray.show()

    def _restore_window(self) -> None:
        self.showNormal()
        self.activateWindow()

    def _reload_hotkeys(self) -> None:
        hwnd = int(self.winId())
        hk = self.bridge.config.get("hotkeys", {})
        self._hotkeys.register(hwnd, hk if isinstance(hk, dict) else {})
        self._hotkeys_hwnd = hwnd

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        hwnd = int(self.winId())
        if hwnd and hwnd != self._hotkeys_hwnd:
            self._reload_hotkeys()

    def nativeEvent(self, eventType, message):  # noqa: N802
        if self._hotkeys.handle_native_event(eventType, message):
            return True, 0
        return super().nativeEvent(eventType, message)

    def _on_hotkey_triggered(self, action: str) -> None:
        if action == "fit_window":
            res = self._on_fit_window()
            ok = bool(res.get("resized")) if isinstance(res, dict) else False
            self.bridge._emit_event(
                "toast",
                {
                    "text": "Janela Roblox ajustada (800×599)" if ok else "Nenhuma janela Roblox encontrada para ajustar",
                    "kind": "ok" if ok else "err",
                },
            )
        elif action == "start":
            self._safe_hotkey_action("macro_start", ok_toast="Macro iniciado (F2)")
        elif action == "stop":
            self._safe_hotkey_action("macro_stop", ok_toast="Macro parado (F3)")
        elif action == "pause":
            snap = self._safe_hotkey_action("macro_pause")
            if isinstance(snap, dict):
                self.bridge._emit_event(
                    "toast",
                    {
                        "text": "Macro pausado (F4)" if snap.get("paused") else "Macro retomado (F4)",
                        "kind": "ok",
                    },
                )

    def _safe_hotkey_action(self, action: str, ok_toast: str = "") -> Any:
        try:
            res = self.bridge.dispatch(action, {})
            if ok_toast:
                self.bridge._emit_event("toast", {"text": ok_toast, "kind": "ok"})
            return res
        except Exception as exc:
            msg = str(exc)
            self.bridge.engine.log("err", msg)
            self.bridge._emit_event("toast", {"text": msg, "kind": "err"})
            return None

    def _on_dock_rect(self, x: int, y: int, w: int, h: int) -> None:
        nxt = (x, y, max(200, w), max(150, h))
        if nxt == self._dock_rect:
            return
        self._dock_rect = nxt
        self._sync_dock()

    def _on_dock_toggle(self, on: bool) -> None:
        self._last_placed = None
        if not on:
            hwnd = self.bridge.engine.get_active_hwnd()
            if hwnd:
                self.bridge.windows.lower_behind(hwnd, int(self.winId()))
        self._sync_dock(force_raise=bool(on))

    def _on_covered(self, covered: bool) -> None:
        self._covered = bool(covered)
        hwnd = self.bridge.engine.get_active_hwnd()
        if self._covered:
            if hwnd:
                self.bridge.windows.lower_behind(hwnd, int(self.winId()))
        elif hwnd and self.bridge.config.get("window.dock_enabled", True):
            self._sync_dock(force_raise=True)

    def _on_window_action(self, action: str) -> None:
        if action == "minimize":
            self.showMinimized()
        elif action == "maximize":
            if self.isMaximized():
                self.showNormal()
            else:
                self.showMaximized()
        elif action == "close":
            self.close()
        elif action == "drag":
            wh = self.windowHandle()
            if wh:
                wh.startSystemMove()

    def _on_fit_window(self) -> dict[str, object]:
        hwnd = self.bridge.engine.get_active_hwnd()
        if not hwnd:
            return {"resized": False}
        dpr = self.devicePixelRatioF() or 1.0
        dx, dy, _dw, _dh = self._dock_rect
        gpos = self.view.mapToGlobal(self.view.rect().topLeft())
        sx = int(round((gpos.x() + dx) * dpr))
        sy = int(round((gpos.y() + dy) * dpr))
        res = self.bridge.windows.position_over_rect(
            hwnd,
            sx,
            sy,
            800,
            599,
            align_top_outer=True,
            raise_window=True,
        )
        self.bridge.windows.bring_above(hwnd, int(self.winId()))
        self._last_placed = None
        self._sync_dock(force_raise=True)
        return {"resized": bool(res)}

    def _on_overlay_change(self, visible: bool, spots: list[dict]) -> bool:
        self._overlay_visible = bool(visible)
        self._overlay.set_spots(spots)
        hwnd = self.bridge.engine.get_active_hwnd()
        return self._overlay.sync_to_roblox(hwnd, self._overlay_visible)

    def _raise_docked_if_active(self) -> None:
        if (
            self.isActiveWindow()
            and not self._covered
            and not self.isMinimized()
            and self.bridge.config.get("window.dock_enabled", True)
        ):
            hwnd = self.bridge.windows.get_docked_hwnd() or self.bridge.engine.get_active_hwnd()
            if hwnd:
                self.bridge.windows.bring_above(hwnd, int(self.winId()))

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            QTimer.singleShot(30, self._raise_docked_if_active)

    def _sync_dock(self, force_raise: bool = False, full_scan: bool = False) -> None:
        wanted = bool(self.bridge.config.get("window.dock_enabled", True))
        hwnd = self.bridge.engine.get_active_hwnd()
        need_full = bool(
            full_scan
            or force_raise
            or not hwnd
            or not self.bridge.windows.is_valid_window(hwnd)
        )
        if need_full:
            instances = self.bridge.windows.list_instances(own_pid=os.getpid())
            self._cached_instance_count = len(instances)
        else:
            fast_inst = self.bridge.windows.get_instance_info(hwnd)
            instances = [fast_inst] if fast_inst is not None else []
            if not instances:
                self._cached_instance_count = 0

        if not instances or not hwnd:
            self._last_placed = None
            self.bridge.windows.set_docked_hwnd(None)
            self.bridge.update_dock_state(
                {
                    "state": "waiting",
                    "wanted": wanted,
                    "text": "Aguardando Roblox",
                    "info": f"Nenhuma janela Roblox aberta ({self._cached_instance_count} detectadas).",
                }
            )
            return

        inst_count = max(len(instances), self._cached_instance_count)
        if not wanted:
            self._last_placed = None
            self.bridge.update_dock_state(
                {
                    "state": "undocked",
                    "wanted": False,
                    "text": "Roblox desacoplado",
                    "info": f"{inst_count} instância(s) Roblox em janela livre.",
                }
            )
            return

        inst = next((i for i in instances if i.hwnd == hwnd), instances[0])
        self.bridge.windows.set_docked_hwnd(inst.hwnd)
        left_border, top_chrome = self.bridge.windows.get_window_chrome_size(inst.hwnd)
        if not self._covered and not self.isMinimized():
            dpr = self.devicePixelRatioF() or 1.0
            dx, dy, _dw, _dh = self._dock_rect
            gpos = self.view.mapToGlobal(self.view.rect().topLeft())
            sx = int(round((gpos.x() + dx) * dpr))
            sy = int(round((gpos.y() + dy) * dpr))
            expected_x = sx - left_border
            expected_y = sy
            my_hwnd = int(self.winId())
            is_fg = self.bridge.windows.get_foreground_hwnd() == my_hwnd
            should_raise = bool(force_raise or is_fg)
            moved = (inst.hwnd, expected_x, expected_y) != self._last_placed
            drifted = (
                abs(inst.x - expected_x) > 2
                or abs(inst.y - expected_y) > 2
                or inst.client_w != 800
                or inst.client_h != 599
            )
            if (force_raise or self.bridge.config.get("window.auto_position", True)) and (
                moved or drifted or force_raise
            ):
                self.bridge.windows.position_over_rect(
                    inst.hwnd,
                    sx,
                    sy,
                    800,
                    599,
                    align_top_outer=True,
                    raise_window=should_raise,
                )
                if should_raise:
                    self.bridge.windows.bring_above(inst.hwnd, my_hwnd)
                self._last_placed = (inst.hwnd, expected_x, expected_y)
            elif should_raise:
                self.bridge.windows.bring_above(inst.hwnd, my_hwnd)

        self.bridge.update_dock_state(
            {
                "state": "docked",
                "wanted": True,
                "text": "Roblox acoplado (800×599)",
                "info": f"{inst.account_label or inst.title} • {inst_count} janela(s)",
                "hwnd": inst.hwnd,
                "chrome_h": int(top_chrome),
            }
        )

    def _periodic_sync(self) -> None:
        self._sync_tick += 1
        self._sync_dock(full_scan=(self._sync_tick % 4 == 0))
        if self._overlay_visible:
            self._overlay.sync_to_roblox(self.bridge.engine.get_active_hwnd(), True)
        snap = self.bridge.engine.snapshot()
        st = snap.get("stats") or {}
        tick_key = (
            snap.get("running"),
            snap.get("paused"),
            snap.get("state"),
            snap.get("action"),
            snap.get("recording"),
            st.get("wins"),
            st.get("losses"),
            st.get("runs"),
            st.get("runtime_s"),
            st.get("gems_total"),
            st.get("last_result"),
            len(snap.get("logs") or []),
        )
        if tick_key != self._last_tick_key:
            self._last_tick_key = tick_key
            self.bridge._emit_event("tick", snap)
        if self._floating_popup is not None and self._floating_popup.isVisible():
            self._floating_popup.sync_state(
                snap,
                current_mode=str(self.bridge.config.get("run.mode", "dungeon")),
            )

    def _ensure_floating_popup(self) -> DragonFloatingPopup:
        if self._floating_popup is not None:
            return self._floating_popup

        def _start_or_resume() -> dict[str, object]:
            snap = self.bridge.engine.snapshot()
            if not snap.get("running"):
                return self._safe_hotkey_action("macro_start", ok_toast="Macro iniciado pelo Popup") or self.bridge.engine.snapshot()
            return self._safe_hotkey_action("macro_pause") or self.bridge.engine.snapshot()

        def _min_and_pause() -> dict[str, object]:
            snap = self.bridge.engine.pause("Macro pausado ao minimizar popup — livre para jogar manualmente.")
            self.bridge._emit_event("toast", {"text": "Macro pausado — você pode jogar normalmente!", "kind": "ok"})
            return snap

        def _stop() -> dict[str, object]:
            return self._safe_hotkey_action("macro_stop", ok_toast="Macro parado") or self.bridge.engine.snapshot()

        def _mode_change(mode_id: str) -> None:
            self.bridge.config.set("run.mode", mode_id)
            self.bridge._emit_event("toast", {"text": f"Modo alterado para {mode_id}", "kind": "ok"})

        def _backend_toggle() -> dict[str, object]:
            cur = self.bridge.engine.backend_mode
            nxt = "pc" if cur == "emulator" else "emulator"
            try:
                return self.bridge.dispatch("backend_set", {"mode": nxt})
            except Exception as exc:
                self.bridge._emit_event("toast", {"text": str(exc), "kind": "err"})
                return self.bridge.engine.snapshot()

        def _restore_main() -> None:
            self._restore_window()

        def _close_popup() -> None:
            if self.bridge.engine.snapshot().get("running"):
                self.bridge.engine.stop("Menu popup fechado pelo usuário")
            if self._floating_popup is not None:
                self._floating_popup.hide()
            if self.isMinimized() or not self.isVisible():
                self._restore_window()

        pop = DragonFloatingPopup(
            on_start_or_resume=_start_or_resume,
            on_minimize_and_pause=_min_and_pause,
            on_stop=_stop,
            on_mode_change=_mode_change,
            on_backend_toggle=_backend_toggle,
            on_restore_main=_restore_main,
            on_close_popup=_close_popup,
            icon=self._load_app_icon(),
        )
        screen = QApplication.primaryScreen()
        if screen:
            avail = screen.availableGeometry()
            pop.move(avail.x() + 24, avail.y() + 72)
        self._floating_popup = pop
        return pop

    def _on_popup_action(self, action: str, args: dict) -> dict[str, object]:
        pop = self._ensure_floating_popup()
        snap = self.bridge.engine.snapshot()
        pop.sync_state(snap, current_mode=str(self.bridge.config.get("run.mode", "dungeon")))

        if action == "popup_open":
            if bool(args.get("start_minimized_bubble", False)):
                pop.minimize_to_bubble(pause_macro=False)
                pop.show()
                pop.raise_()
            else:
                pop.expand_popup()
            if bool(args.get("minimize_main", False)):
                self.showMinimized()
        elif action == "popup_minimize_pause":
            pop.minimize_to_bubble(pause_macro=True)
            pop.show()
            pop.raise_()
        elif action == "popup_expand":
            pop.expand_popup()
        elif action == "popup_close":
            if bool(args.get("stop_macro", True)) and self.bridge.engine.snapshot().get("running"):
                self.bridge.engine.stop("Menu popup fechado pelo usuário")
            pop.hide()
            if bool(args.get("restore_main", True)) and self.isMinimized():
                self._restore_window()

        return {**pop.status(), "state": self.bridge.engine.snapshot()}

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self._sync_dock()

    def _open_login_browser(self) -> dict[str, object]:
        if self._login_win is not None:
            try:
                self._login_win.close()
            except Exception:
                pass
            self._login_win = None

        win = RobloxLoginWindow(icon=self._load_app_icon())
        win.loginSucceeded.connect(lambda info: self.bridge.complete_browser_login(info))
        win.show()
        win.raise_()
        win.activateWindow()
        self._login_win = win
        return {"opened": True}

    def _open_account_browser(self, username: str, cookie: str, place_id: str) -> dict[str, object]:
        self._account_browsers = [w for w in self._account_browsers if w.isVisible()]
        win = RobloxAccountBrowserWindow(
            username=username,
            cookie=cookie,
            place_id=place_id,
            icon=self._load_app_icon(),
        )
        win.show()
        win.raise_()
        win.activateWindow()
        self._account_browsers.append(win)
        return {"opened": True, "username": username}

    def _open_dragontalk_connect(self, payload: dict) -> dict[str, object]:
        if self._dragontalk_win is not None:
            try:
                self._dragontalk_win.close()
            except Exception:
                pass
            QApplication.processEvents()
            self._dragontalk_win = None

        win = DragonTalkConnectWindow(
            base_url=str(payload.get("base_url") or ""),
            central_url=str(payload.get("central_url") or ""),
            device_token=str(payload.get("device_token") or ""),
            bot_username=str(payload.get("bot_username") or "Dragon_Alertas"),
            code=str(payload.get("code") or ""),
            command=str(payload.get("command") or ""),
            dm_url=str(payload.get("dm_url") or ""),
            profile_dir=self.bridge.paths.dragontalk_profile_dir,
            icon=self._load_app_icon(),
        )
        win.pairingSucceeded.connect(lambda info: self.bridge.complete_dragontalk_pairing(info))
        win.show()
        win.raise_()
        win.activateWindow()
        self._dragontalk_win = win
        return {"opened": True, "bot_username": win.bot_username}

    def closeEvent(self, event) -> None:  # noqa: N802
        self._sync_timer.stop()
        self._hotkeys.unregister()
        if self._login_win is not None:
            try:
                self._login_win.close()
            except Exception:
                pass
        if self._dragontalk_win is not None:
            try:
                self._dragontalk_win.close()
            except Exception:
                pass
        for bw in list(self._account_browsers):
            try:
                bw.close()
            except Exception:
                pass
        self._overlay.close()
        if self._floating_popup is not None:
            try:
                self._floating_popup.close()
            except Exception:
                pass
        self.bridge.shutdown()
        super().closeEvent(event)


def launch_desktop_app(paths: AppPaths | None = None) -> int:
    """Start the PySide6 desktop application."""
    if os.name == "nt":
        os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("DragonMacro")
    win = DragonMainWindow(paths=paths)
    win.show()
    return app.exec()

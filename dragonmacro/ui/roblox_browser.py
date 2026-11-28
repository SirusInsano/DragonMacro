"""Isolated QtWebEngine browser windows for Roblox account login (cookie capture) & per-account browsing."""

from __future__ import annotations

import re
import threading
from urllib.parse import urlparse

from PySide6.QtCore import QByteArray, QUrl, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from dragonmacro.multi_roblox.roblox_auth import fetch_authenticated_user


def _clean_user_agent(profile: QWebEngineProfile) -> str:
    ua = profile.httpUserAgent() or ""
    cleaned = re.sub(r"\s*QtWebEngine/[^\s]+", "", ua).strip()
    return cleaned or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36"


def _fit_child_geometry(win: QMainWindow, pref_w: int, pref_h: int) -> None:
    screen = QApplication.primaryScreen()
    if not screen:
        win.resize(pref_w, pref_h)
        return
    avail = screen.availableGeometry()
    w = min(pref_w, max(440, avail.width() - 24))
    h = min(pref_h, max(480, avail.height() - 24))
    x = avail.x() + max(0, (avail.width() - w) // 2)
    y = avail.y() + max(0, (avail.height() - h) // 2)
    win.setGeometry(x, y, w, h)


def _configure_profile(profile: QWebEngineProfile) -> None:
    profile.setHttpUserAgent(_clean_user_agent(profile))
    settings = profile.settings()
    settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
    settings.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
    settings.setAttribute(QWebEngineSettings.WebAttribute.JavascriptCanOpenWindows, True)


class RobloxLoginWindow(QMainWindow):
    """Isolated off-the-record Roblox login browser capturing `.ROBLOSECURITY` cleanly."""

    loginSucceeded = Signal(dict)
    loginFailed = Signal(str)
    _userResolved = Signal(dict)
    _userErrored = Signal(str)

    def __init__(
        self,
        *,
        login_url: str = "https://www.roblox.com/login",
        users_api_base: str = "https://users.roblox.com",
        icon: QIcon | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Entrar na Conta Roblox — DragonMacro")
        if icon:
            self.setWindowIcon(icon)
        _fit_child_geometry(self, 540, 700)

        self.login_url = login_url
        self.users_api_base = users_api_base
        self._allowed_host = (urlparse(login_url).hostname or "roblox.com").lower()
        self._capturing = False
        self._closed = False

        # Off-the-record profile keeps every login completely isolated (zero shared cookies).
        self._profile = QWebEngineProfile(self)
        _configure_profile(self._profile)

        root = QWidget(self)
        root.setStyleSheet("background:#0c0a16;color:#f1effa;font-family:'Segoe UI',sans-serif;")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QWidget(root)
        bar.setStyleSheet("background:#151127;border-bottom:1px solid rgba(255,255,255,0.1);")
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(12, 8, 12, 8)
        bar_lay.setSpacing(8)

        self._status_lbl = QLabel("Faça login na sua conta Roblox. Ela será salva automaticamente.", bar)
        self._status_lbl.setStyleSheet("font-size:12px;color:#c4b5fd;")
        self._status_lbl.setWordWrap(True)

        btn_reload = QPushButton("Recarregar", bar)
        btn_reload.setStyleSheet(
            "QPushButton{background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.15);"
            "border-radius:7px;padding:5px 10px;color:#fff;}"
            "QPushButton:hover{background:rgba(255,255,255,0.16);}"
        )
        btn_cancel = QPushButton("Cancelar", bar)
        btn_cancel.setStyleSheet(
            "QPushButton{background:rgba(248,113,113,0.18);border:1px solid rgba(248,113,113,0.4);"
            "border-radius:7px;padding:5px 10px;color:#fecaca;}"
        )

        bar_lay.addWidget(self._status_lbl, 1)
        bar_lay.addWidget(btn_reload)
        bar_lay.addWidget(btn_cancel)
        layout.addWidget(bar)

        self.view = QWebEngineView(root)
        self._page = QWebEnginePage(self._profile, self.view)
        self.view.setPage(self._page)
        layout.addWidget(self.view, 1)
        self.setCentralWidget(root)

        btn_reload.clicked.connect(self.view.reload)
        btn_cancel.clicked.connect(self.close)

        self._userResolved.connect(self._finish_login_success)
        self._userErrored.connect(self._finish_login_error)
        self._profile.cookieStore().cookieAdded.connect(self._on_cookie_added)

        self.view.load(QUrl(login_url))

    def _is_matching_cookie(self, cookie: QNetworkCookie) -> tuple[bool, str]:
        name = bytes(cookie.name()).decode("utf-8", "ignore")
        if name != ".ROBLOSECURITY":
            return False, ""
        domain = str(cookie.domain() or "").lower().lstrip(".")
        if "roblox.com" not in domain and domain != self._allowed_host:
            return False, ""
        val = bytes(cookie.value()).decode("utf-8", "ignore").strip()
        if len(val) < 30:
            return False, ""
        return True, val

    def _on_cookie_added(self, cookie: QNetworkCookie) -> None:
        ok, val = self._is_matching_cookie(cookie)
        if not ok:
            return
        self._handle_captured_cookie_value(val)

    def _handle_captured_cookie_value(self, cookie_val: str) -> None:
        if self._capturing or self._closed:
            return
        self._capturing = True
        self._status_lbl.setText("Sessão Roblox detectada! Validando usuário e salvando com DPAPI...")

        def worker() -> None:
            try:
                info = fetch_authenticated_user(cookie_val, users_api_base=self.users_api_base)
                info["cookie"] = cookie_val
                self._userResolved.emit(info)
            except Exception as exc:
                self._userErrored.emit(str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_login_success(self, info: dict) -> None:
        if self._closed:
            return
        self.loginSucceeded.emit(info)
        self.close()

    def _finish_login_error(self, msg: str) -> None:
        self._capturing = False
        if not self._closed:
            self._status_lbl.setText(f"Aguardando sessão válida ({msg})")
            self.loginFailed.emit(msg)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closed = True
        try:
            self._profile.cookieStore().cookieAdded.disconnect(self._on_cookie_added)
        except Exception:
            pass
        self.view.setPage(None)
        if self._page is not None:
            self._page.deleteLater()
            self._page = None
        super().closeEvent(event)


class RobloxAccountBrowserWindow(QMainWindow):
    """Per-account isolated browser pre-authenticated with that account's DPAPI cookie."""

    def __init__(
        self,
        *,
        username: str,
        cookie: str,
        place_id: str = "",
        icon: QIcon | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Navegador Roblox — {username}")
        if icon:
            self.setWindowIcon(icon)
        _fit_child_geometry(self, 1120, 700)

        self._profile = QWebEngineProfile(self)
        _configure_profile(self._profile)

        net_cookie = QNetworkCookie(
            QByteArray(b".ROBLOSECURITY"),
            QByteArray(cookie.encode("utf-8")),
        )
        net_cookie.setDomain(".roblox.com")
        net_cookie.setPath("/")
        net_cookie.setSecure(True)
        net_cookie.setHttpOnly(True)
        self._profile.cookieStore().setCookie(net_cookie, QUrl("https://www.roblox.com/"))

        root = QWidget(self)
        root.setStyleSheet("background:#0c0a16;color:#f1effa;font-family:'Segoe UI',sans-serif;")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QWidget(root)
        bar.setStyleSheet("background:#151127;border-bottom:1px solid rgba(255,255,255,0.1);")
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(12, 7, 12, 7)
        bar_lay.setSpacing(8)
        lbl = QLabel(f"Sessão isolada: {username}", bar)
        lbl.setStyleSheet("font-size:12px;color:#34d399;font-weight:600;")
        btn_home = QPushButton("Início Roblox", bar)
        btn_home.setStyleSheet(
            "QPushButton{background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.15);"
            "border-radius:7px;padding:4px 10px;color:#fff;}"
        )
        btn_reload = QPushButton("Recarregar", bar)
        btn_reload.setStyleSheet(btn_home.styleSheet())
        bar_lay.addWidget(lbl, 1)
        bar_lay.addWidget(btn_home)
        bar_lay.addWidget(btn_reload)
        layout.addWidget(bar)

        self.view = QWebEngineView(root)
        self._page = QWebEnginePage(self._profile, self.view)
        self.view.setPage(self._page)
        layout.addWidget(self.view, 1)
        self.setCentralWidget(root)

        target_url = (
            f"https://www.roblox.com/games/{place_id}"
            if place_id and place_id.isdigit()
            else "https://www.roblox.com/home"
        )
        btn_home.clicked.connect(lambda: self.view.load(QUrl("https://www.roblox.com/home")))
        btn_reload.clicked.connect(self.view.reload)
        self.view.load(QUrl(target_url))

    def closeEvent(self, event) -> None:  # noqa: N802
        self.view.setPage(None)
        if self._page is not None:
            self._page.deleteLater()
            self._page = None
        super().closeEvent(event)

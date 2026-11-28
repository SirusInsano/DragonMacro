from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time

from PySide6.QtCore import QByteArray, QEventLoop, QTimer, QUrl
from PySide6.QtNetwork import QNetworkCookie
from PySide6.QtWidgets import QApplication

from dragonmacro.multi_roblox.launcher import launch_instance
from dragonmacro.multi_roblox.roblox_auth import (
    build_authenticated_player_uri,
    fetch_auth_ticket,
    fetch_authenticated_user,
)
from dragonmacro.paths import AppPaths
from dragonmacro.ui.bridge import DragonBridge
from dragonmacro.ui.roblox_browser import RobloxLoginWindow


def _start_mock_roblox_auth_server():
    state = {"csrf_issued": False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def do_GET(self):
            if self.path == "/v1/users/authenticated":
                cookie_hdr = self.headers.get("Cookie", "")
                if ".ROBLOSECURITY=" not in cookie_hdr:
                    self.send_response(401)
                    self.end_headers()
                    return
                body = json.dumps(
                    {"id": 987654321, "name": "SirusInsano", "displayName": "Sirus"}
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            if self.path == "/login":
                html = b"<html><body><h1>Roblox Mock Login</h1></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            if self.path == "/v1/authentication-ticket":
                if not self.headers.get("x-csrf-token"):
                    state["csrf_issued"] = True
                    self.send_response(403)
                    self.send_header("x-csrf-token", "csrf-mock-123")
                    self.end_headers()
                    return
                if self.headers.get("x-csrf-token") == "csrf-mock-123":
                    self.send_response(200)
                    self.send_header("rbx-authentication-ticket", "TICKET-ABC-999")
                    self.end_headers()
                    return
            self.send_response(400)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}", state


def test_fetch_user_ticket_and_authenticated_launch(monkeypatch):
    srv, base, state = _start_mock_roblox_auth_server()
    try:
        user = fetch_authenticated_user("FAKE_COOKIE_VALUE_12345678901234567890", users_api_base=base)
        assert user["user_id"] == "987654321"
        assert user["username"] == "SirusInsano"
        assert user["display_name"] == "Sirus"

        ticket = fetch_auth_ticket("FAKE_COOKIE_VALUE_12345678901234567890", auth_api_base=base)
        assert state["csrf_issued"] is True
        assert ticket == "TICKET-ABC-999"

        uri_priv = build_authenticated_player_uri(ticket, place_id="8304191830", link_code="777888")
        assert uri_priv.startswith("roblox-player:1+launchmode:play+gameinfo:TICKET-ABC-999+")
        assert "RequestPrivateGame" in uri_priv

        launched_uris: list[str] = []
        monkeypatch.setattr(os, "startfile", lambda u: launched_uris.append(u))
        res = launch_instance(
            place_id="8304191830",
            cookie="FAKE_COOKIE_VALUE_12345678901234567890",
            auth_api_base=base,
            dry_run=False,
        )
        assert res["authenticated"] is True
        assert len(launched_uris) == 1
        assert "TICKET-ABC-999" in launched_uris[0]
    finally:
        srv.shutdown()
        srv.server_close()


def test_bridge_complete_browser_login_dpapi_and_dedup(tmp_path: Path):
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    bridge = DragonBridge(paths=paths, dry_run_input=True)
    events: list[tuple[str, str]] = []
    bridge.eventEmitted.connect(lambda k, p: events.append((k, p)))
    try:
        cookie_secret = "_|WARNING:-DO-NOT-SHARE-THIS.--ROBLOX-BROWSER-SECRET-9999999999"
        saved1 = bridge.complete_browser_login(
            {
                "user_id": "111222333",
                "username": "Zjuram",
                "display_name": "ZjuramDisplay",
                "cookie": cookie_secret,
            }
        )
        assert saved1["username"] == "Zjuram"
        assert saved1["has_cookie"] is True
        assert cookie_secret not in paths.accounts_file.read_text(encoding="utf-8")
        assert bridge.accounts.get_cookie(saved1["id"]) == cookie_secret
        assert any(k == "accounts_updated" for k, _ in events)

        # Re-logging into the same account updates rather than duplicating
        saved2 = bridge.complete_browser_login(
            {
                "user_id": "111222333",
                "username": "Zjuram",
                "display_name": "ZjuramNew",
                "cookie": cookie_secret + "-v2",
            }
        )
        assert saved2["id"] == saved1["id"]
        assert len(bridge.dispatch("accounts_list")) == 1
        assert bridge.accounts.get_cookie(saved1["id"]) == cookie_secret + "-v2"
    finally:
        bridge.shutdown()


def test_roblox_login_window_captures_cookie_and_closes():
    srv, base, _ = _start_mock_roblox_auth_server()
    app = QApplication.instance() or QApplication([])
    captured: list[dict] = []
    win = RobloxLoginWindow(login_url=f"{base}/login", users_api_base=base)
    win.loginSucceeded.connect(lambda info: captured.append(info))
    win.show()

    try:
        # Inject synthetic .ROBLOSECURITY cookie into the isolated profile cookie store
        cookie_val = "ROBLOSECURITY_BROWSER_CAPTURE_TEST_TOKEN_1234567890"
        c = QNetworkCookie(QByteArray(b".ROBLOSECURITY"), QByteArray(cookie_val.encode("utf-8")))
        c.setDomain("127.0.0.1")
        c.setPath("/")
        win._profile.cookieStore().setCookie(c, QUrl(base))

        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline and not captured:
            loop = QEventLoop()
            QTimer.singleShot(50, loop.quit)
            loop.exec()

        assert len(captured) == 1
        assert captured[0]["username"] == "SirusInsano"
        assert captured[0]["user_id"] == "987654321"
        assert captured[0]["cookie"] == cookie_val
    finally:
        win.close()
        app.processEvents()
        srv.shutdown()
        srv.server_close()

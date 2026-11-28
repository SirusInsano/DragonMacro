from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading

import pytest

from dragonmacro.notifications.helpers import (
    discover_dragontalk_targets,
    extract_callmebot_apikey,
    extract_discord_user_id,
    extract_discord_webhook,
    extract_https_url,
    extract_telegram_token,
    fetch_telegram_bot_info,
)
from dragonmacro.paths import AppPaths
from dragonmacro.ui.bridge import DragonBridge


def test_smart_clipboard_extractors():
    # Discord webhook hidden inside noisy text
    wh = extract_discord_webhook("Meu webhook é https://discord.com/api/webhooks/123456789012345678/AbCdEfGhIjKlMnOpQrStUvWxYz123456 confira!")
    assert wh == "https://discord.com/api/webhooks/123456789012345678/AbCdEfGhIjKlMnOpQrStUvWxYz123456"

    assert extract_discord_user_id("User mention: <@!987654321098765432>") == "987654321098765432"

    # Full @BotFather reply pasted directly from Telegram
    botfather_msg = (
        "Done! Congratulations on your new bot. You will find it at t.me/DragonAlertsBot. "
        "Use this token to access the HTTP API:\n"
        "7890123456:AAH1x2y3z4W5v6u7t8s9r0q1p2o3n4m5l6k\n"
        "Keep your token secure and store it safely."
    )
    assert extract_telegram_token(botfather_msg) == "7890123456:AAH1x2y3z4W5v6u7t8s9r0q1p2o3n4m5l6k"

    # Full CallMeBot reply message
    callmebot_msg = "API Activated for your phone number. Your APIKEY is 4829103. You can now send messages."
    assert extract_callmebot_apikey(callmebot_msg) == "4829103"

    assert extract_https_url("Link: https://omniroute.tail.ts.net/api/webhooks/abc") == "https://omniroute.tail.ts.net/api/webhooks/abc"

    with pytest.raises(ValueError):
        extract_telegram_token("texto sem token algum")


def test_discovery_helpers_and_bridge_actions(tmp_path: Path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _json(self, code: int, obj):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/bot99887766:AAH1x2y3z4W5v6u7t8s9r0q1p2o3n4m5l6k/getMe":
                return self._json(200, {"ok": True, "result": {"username": "DragonMacroTestBot", "first_name": "DragonBot"}})
            if self.path == "/api/servers":
                return self._json(200, {"success": True, "data": [{"id": "s1", "name": "Dragon | Alertas"}]})
            if self.path == "/api/servers/s1/channels":
                return self._json(200, {"success": True, "data": [{"id": "c1", "type": "text", "name": "general"}]})
            if self.path == "/api/direct":
                return self._json(200, {"success": True, "data": [{"id": "dm1", "username": "SirusInsano"}]})
            return self._json(404, {"error": "not found"})

        def do_POST(self):
            if self.path == "/api/auth/login":
                return self._json(200, {"success": True, "data": {"accessToken": "tok-123"}})
            return self._json(404, {"error": "not found"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        info = fetch_telegram_bot_info("99887766:AAH1x2y3z4W5v6u7t8s9r0q1p2o3n4m5l6k", api_base=base)
        assert info["username"] == "DragonMacroTestBot"
        assert info["start_url"] == "https://t.me/DragonMacroTestBot?start=dragonmacro"

        dt = discover_dragontalk_targets(base_url=base, username="bot", password="pw")
        assert dt["servers"][0]["channels"][0]["name"] == "general"
        assert dt["dms"][0]["username"] == "SirusInsano"
    finally:
        srv.shutdown()
        srv.server_close()

    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    bridge = DragonBridge(paths=paths, dry_run_input=True)
    try:
        # Test clipboard_extract saving straight to DPAPI SecretStore
        res = bridge.dispatch(
            "clipboard_extract",
            {
                "kind": "callmebot_key",
                "text": "Your APIKEY is 7654321",
            },
        )
        assert res["ok"] is True
        assert bridge.secrets.get("whatsapp_api_key") == "7654321"
        assert bridge.config.get("notifications.whatsapp.enabled") is True

        # open_external_url dry_run accepts HTTPS and blocks non-HTTPS
        ok_url = bridge.dispatch("open_external_url", {"url": "https://t.me/BotFather", "dry_run": True})
        assert ok_url["opened"] is True
        with pytest.raises(ValueError):
            bridge.dispatch("open_external_url", {"url": "javascript:alert(1)", "dry_run": True})
    finally:
        bridge.shutdown()

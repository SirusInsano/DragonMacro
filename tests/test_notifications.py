from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
from typing import Any

from dragonmacro.notifications.hub import NotificationHub
from dragonmacro.notifications.models import EventQueue, NotificationEvent
from dragonmacro.security.dpapi import SecretStore
from dragonmacro.storage.config import ConfigStore


class _MockInbox:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.fail_next = False


def _start_mock_server():
    inbox = _MockInbox()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _reply(self, code: int, body: Any) -> None:
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            length = 0
            inbox.requests.append({"method": "GET", "path": self.path, "headers": dict(self.headers)})
            if inbox.fail_next:
                inbox.fail_next = False
                return self._reply(503, {"error": "down"})
            if self.path == "/nitmas/v1/pair/status":
                return self._reply(200, {"status": "linked", "account": "SirusInsano"})
            if self.path == "/api/servers":
                return self._reply(200, {"success": True, "data": [{"id": "srv1", "name": "Dragon | Alertas"}]})
            if self.path == "/api/servers/srv1/channels":
                return self._reply(200, {"success": True, "data": [{"id": "ch1", "type": "text", "name": "general"}]})
            if self.path == "/api/direct":
                return self._reply(200, {"success": True, "data": [{"id": "dm1", "peerId": "u2"}]})
            if self.path.startswith("/botTOK/getUpdates"):
                return self._reply(
                    200,
                    {"ok": True, "result": [{"message": {"chat": {"id": 99887766, "username": "SirusBotUser", "type": "private"}}}]},
                )
            if self.path.startswith("/whatsapp.php"):
                return self._reply(200, {"ok": True})
            return self._reply(404, {"error": "not found"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length) if length > 0 else b""
            inbox.requests.append(
                {
                    "method": "POST",
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": raw,
                }
            )
            if inbox.fail_next:
                inbox.fail_next = False
                return self._reply(500, {"error": "temporary failure"})

            if self.path == "/nitmas/v1/pair/start":
                return self._reply(201, {"code": "RD-ABCD1234EFGH", "expiresInSeconds": 900})
            if self.path == "/nitmas/v1/events":
                return self._reply(202, {"accepted": True})
            if self.path == "/nitmas/v1/device/revoke":
                return self._reply(200, {"revoked": True})
            if self.path == "/api/auth/login":
                return self._reply(200, {"success": True, "data": {"accessToken": "jwt-test-token"}})
            if self.path in ("/api/channels/ch1/messages", "/api/direct/dm1/messages", "/api/files/direct/dm1"):
                return self._reply(201, {"success": True, "data": {"id": "msg1"}})
            if self.path in ("/dt-hook", "/discord-hook", "/zap-central", "/message/sendText/inst1", "/message/sendMedia/inst1", "/v21.0/112233/messages"):
                return self._reply(204 if "hook" in self.path else 200, {"ok": True})
            if self.path in ("/botTOK/sendMessage", "/botTOK/sendPhoto"):
                return self._reply(200, {"ok": True, "result": {"message_id": 1}})
            return self._reply(404, {"error": "not found"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}", inbox


def test_all_notification_channels_and_offline_queue(tmp_path: Path):
    srv, base, inbox = _start_mock_server()
    try:
        cfg = ConfigStore(tmp_path / "settings.json")
        sec = SecretStore(tmp_path / "secrets.json")
        queue = EventQueue(tmp_path / "queue.json", tmp_path / "qimg")
        hub = NotificationHub(
            cfg,
            sec,
            queue,
            telegram_api_base=base,
            whatsapp_callmebot_url=f"{base}/whatsapp.php",
            whatsapp_meta_base=f"{base}/v21.0",
        )

        # Configure secrets & channels
        sec.set("dragontalk_webhook_url", f"{base}/dt-hook")
        sec.set("discord_webhook_url", f"{base}/discord-hook")
        sec.set("discord_user_id", "1234567890")
        sec.set("telegram_bot_token", "TOK")
        sec.set("whatsapp_api_key", "zap-secret")

        cfg.update_many(
            {
                "notifications.dragontalk.enabled": True,
                "notifications.dragontalk.mode": "webhook",
                "notifications.discord.enabled": True,
                "notifications.discord.ping_user": True,
                "notifications.telegram.enabled": True,
                "notifications.whatsapp.enabled": True,
                "notifications.whatsapp.provider": "callmebot",
                "notifications.whatsapp.phone": "+55 11 98765-4321",
            }
        )

        # 1. Telegram auto chat detection
        det = hub.telegram.detect_chat_id("TOK")
        assert det["chat_id"] == "99887766"
        cfg.set("notifications.telegram.chat_id", det["chat_id"])

        # 2. Fan-out with fake PNG screenshot
        fake_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
        evt = NotificationEvent(
            kind="win",
            title="Vitória • Planet Greenie",
            message="Wave 15 concluída",
            fields=[("Tempo", "02:14")],
            screenshot_bytes=fake_png,
        )
        res = hub.emit(evt)
        assert all(res[ch]["ok"] for ch in ("dragontalk", "discord", "telegram", "whatsapp"))

        # Check Discord multipart + Telegram sendPhoto + DragonTalk webhook received
        paths = [r["path"] for r in inbox.requests]
        assert "/dt-hook" in paths
        assert "/discord-hook" in paths
        assert "/botTOK/sendPhoto" in paths
        assert any(p.startswith("/whatsapp.php") for p in paths)

        # 3. DragonTalk Central Pairing mode
        inbox.requests.clear()
        pair = hub.dragontalk.pair_start(central_url=f"{base}/nitmas", device_token="", device_label="MeuPC")
        assert pair["code"] == "RD-ABCD1234EFGH"
        sec.set("dragontalk_device_token", pair["device_token"])
        cfg.set("notifications.dragontalk.central_url", f"{base}/nitmas")
        cfg.set("notifications.dragontalk.mode", "central_pairing")
        st = hub.dragontalk.pair_status(central_url=f"{base}/nitmas", device_token=pair["device_token"])
        assert st["status"] == "linked"
        res_pair = hub.emit(evt, channels=["dragontalk"])
        assert res_pair["dragontalk"]["ok"] is True

        # 4. DragonTalk Direct REST API mode (channel & DM with attachment)
        cfg.set("notifications.dragontalk.mode", "direct_api")
        cfg.set("notifications.dragontalk.base_url", base)
        cfg.set("notifications.dragontalk.delivery_target", "channel")
        sec.set("dragontalk_username", "Dragon_Alertas")
        sec.set("dragontalk_password", "super-secret-pass")
        res_ch = hub.emit(evt, channels=["dragontalk"])
        assert res_ch["dragontalk"]["ok"] is True
        login_req = next(r for r in inbox.requests if r["path"] == "/api/auth/login")
        assert "origin" in login_req["headers"]

        cfg.set("notifications.dragontalk.delivery_target", "dm")
        res_dm = hub.emit(evt, channels=["dragontalk"])
        assert res_dm["dragontalk"]["ok"] is True
        assert any(r["path"] == "/api/files/direct/dm1" for r in inbox.requests)

        # 5. WhatsApp Evolution (media) + Meta Cloud + Central
        cfg.set("notifications.whatsapp.provider", "evolution")
        cfg.set("notifications.whatsapp.evolution_base_url", base)
        cfg.set("notifications.whatsapp.evolution_instance", "inst1")
        assert hub.emit(evt, channels=["whatsapp"])["whatsapp"]["ok"] is True

        cfg.set("notifications.whatsapp.provider", "meta_cloud")
        cfg.set("notifications.whatsapp.meta_phone_number_id", "112233")
        assert hub.emit(evt, channels=["whatsapp"])["whatsapp"]["ok"] is True

        cfg.set("notifications.whatsapp.provider", "central_webhook")
        cfg.set("notifications.whatsapp.central_url", f"{base}/zap-central")
        assert hub.emit(evt, channels=["whatsapp"])["whatsapp"]["ok"] is True

        # 6. Offline retry queue on temporary failure
        inbox.fail_next = True
        res_fail = hub.emit(evt, channels=["discord"], queue_on_failure=True)
        assert res_fail["discord"]["ok"] is False
        assert res_fail["discord"]["queued"] is True
        assert hub.queue.stats()["pending"] == 1

        retried = hub.retry_due(force_all=True)
        assert retried["delivered"] == 1
        assert hub.queue.stats()["pending"] == 0
    finally:
        srv.shutdown()
        srv.server_close()

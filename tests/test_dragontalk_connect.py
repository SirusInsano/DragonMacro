from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import threading
import time

from PySide6.QtWidgets import QApplication
import pytest

from dragonmacro.notifications.channels.dragontalk import DragonTalkChannel
from dragonmacro.notifications.models import NotificationEvent
from dragonmacro.paths import AppPaths
from dragonmacro.ui.bridge import DragonBridge
from dragonmacro.ui.dragontalk_browser import DragonTalkConnectWindow


_MOCK_HTML = """<!doctype html>
<html>
<head><meta charset="utf-8"><title>DragonTalk Mock</title></head>
<body>
  <aside>
    <button type="button" class="direct-person" onclick="openBotDm()">
      <span><strong>Dragon_Alertas</strong><small>@Dragon_Alertas</small></span>
    </button>
  </aside>
  <main id="chat"></main>
  <script>
    function openBotDm() {
      const chat = document.getElementById('chat');
      chat.innerHTML = `
        <header class="chat-header">Dragon_Alertas @Dragon_Alertas</header>
        <form class="direct-compose" onsubmit="sendCmd(event)">
          <textarea aria-label="Mensagem privada" placeholder="Conversar com Dragon_Alertas"></textarea>
          <button type="submit" aria-label="Enviar mensagem privada">Enviar</button>
        </form>
      `;
    }
    async function sendCmd(e) {
      e.preventDefault();
      const ta = e.target.querySelector('textarea');
      await fetch('/nitmas/mock-send', { method: 'POST', body: ta ? ta.value : '' });
    }
  </script>
</body>
</html>
"""


def _start_mock_dragontalk():
    state = {"linked": False, "sent": [], "pair_mode": "default"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return

        def _json(self, code: int, body: dict):
            raw = json.dumps(body).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/" or self.path.startswith("/?"):
                raw = _MOCK_HTML.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if self.path == "/nitmas/v1/pair/status":
                return self._json(200, {"status": "linked" if state["linked"] else "waiting"})
            return self._json(404, {"error": "Not found"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or "0")
            body_txt = self.rfile.read(length).decode("utf-8", "ignore") if length else ""
            if self.path == "/nitmas/v1/pair/start":
                if state["pair_mode"] == "override":
                    return self._json(
                        201,
                        {
                            "code": "RD-SRV999",
                            "expiresInSeconds": 900,
                            "command": "DRAGON RD-SRV999",
                            "botUsername": "DragonBot_Oficial",
                            "dmUrl": "https://dt.local/?dm=conv123456",
                        },
                    )
                return self._json(201, {"code": "RD-ABCD1234", "expiresInSeconds": 900})
            if self.path == "/nitmas/v1/events":
                if not state["linked"]:
                    return self._json(403, {"error": "Dispositivo não vinculado"})
                return self._json(202, {"accepted": True})
            if self.path == "/nitmas/mock-send":
                state["sent"].append(body_txt)
                if "RD-" in body_txt:
                    state["linked"] = True
                return self._json(200, {"ok": True})
            return self._json(404, {"error": "Not found"})

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}", state


def test_dragontalk_pair_options_and_clear_unlinked_error():
    evt_footer = NotificationEvent(kind="test", title="Teste", message="Oi", game_name="Anime Adventures")
    rendered = evt_footer.render_footer({"footer": "Rede Dragon • {game_name}"})
    assert rendered == "Rede Dragon • Anime Adventures"
    assert "{game_name}" not in evt_footer.to_plain_text(include_footer=rendered)

    srv, base, state = _start_mock_dragontalk()
    try:
        ch = DragonTalkChannel()
        central = f"{base}/nitmas"
        tok = ch.ensure_device_token("")

        res = ch.pair_start(
            central_url=central,
            device_token=tok,
            command_prefix="DRAGON",
            bot_username="DragonMacro_Alertas",
        )
        assert res["command"] == "DRAGON RD-ABCD1234"
        assert res["bot_username"] == "DragonMacro_Alertas"

        state["pair_mode"] = "override"
        res2 = ch.pair_start(central_url=central, device_token=tok)
        assert res2["command"] == "DRAGON RD-SRV999"
        assert res2["bot_username"] == "DragonBot_Oficial"
        assert res2["dm_url"] == "https://dt.local/?dm=conv123456"

        st_wait = ch.pair_status(central_url=central, device_token=tok)
        assert st_wait["paired"] is False

        with pytest.raises(RuntimeError) as exc:
            ch.send(
                NotificationEvent(kind="test", title="Teste", message="Oi"),
                mode="central_pairing",
                central_url=central,
                device_token=tok,
            )
        assert "Este PC ainda não está vinculado no DragonTalk" in str(exc.value)

        state["linked"] = True
        st_ok = ch.pair_status(central_url=central, device_token=tok)
        assert st_ok["paired"] is True
    finally:
        srv.shutdown()
        srv.server_close()


def test_dragontalk_connect_wizard_bridge_and_pairing_event(tmp_path: Path):
    srv, base, _state = _start_mock_dragontalk()
    app = QApplication.instance() or QApplication([])
    captured_payload: dict = {}
    emitted_events: list[tuple[str, dict]] = []

    try:
        paths = AppPaths.for_root(tmp_path, data_dir=tmp_path / "data")
        bridge = DragonBridge(
            paths=paths,
            dry_run_input=True,
            on_open_dragontalk_connect=lambda payload: captured_payload.update(payload) or {"opened": True},
        )
        bridge.eventEmitted.connect(lambda k, raw: emitted_events.append((k, json.loads(raw))))
        bridge.config.set("notifications.dragontalk.base_url", base)
        bridge.config.set("notifications.dragontalk.central_url", f"{base}/nitmas")

        res = bridge.dispatch("dragontalk_connect_wizard", {})
        assert res["opened_window"] is True
        assert res["code"] == "RD-ABCD1234"
        assert captured_payload["command"] == "Dragon RD-ABCD1234"
        assert captured_payload["bot_username"] == "Dragon_Alertas"
        assert bridge.config.get("notifications.dragontalk.pairing_code") == "RD-ABCD1234"
        assert bridge.config.get("notifications.dragontalk.paired_status") == "waiting"

        bridge.complete_dragontalk_pairing({"paired": True, "status": "linked", "deviceId": "dev-99"})
        app.processEvents()
        assert bridge.config.get("notifications.dragontalk.paired_status") == "linked"
        assert bridge.config.get("notifications.dragontalk.device_id") == "dev-99"
        assert any(k == "dragontalk_paired" and d.get("paired") is True for k, d in emitted_events)
        bridge.shutdown()
    finally:
        srv.shutdown()
        srv.server_close()


def test_dragontalk_connect_window_navigates_fills_submits_and_confirms_pairing():
    srv, base, state = _start_mock_dragontalk()
    app = QApplication.instance() or QApplication([])
    paired_signals: list[dict] = []

    win = DragonTalkConnectWindow(
        base_url=base,
        central_url=f"{base}/nitmas",
        device_token="a" * 64,
        bot_username="Dragon_Alertas",
        code="RD-TEST1234",
        command="Dragon RD-TEST1234",
        profile_dir=None,
        poll_interval_ms=650,
    )
    win.pairingSucceeded.connect(lambda info: paired_signals.append(info))
    win.show()

    def _pump(ms: int) -> None:
        end = time.time() + (ms / 1000.0)
        while time.time() < end:
            app.processEvents()
            time.sleep(0.02)

    try:
        # Wait until window navigates into Dragon_Alertas DM and prefills command
        deadline = time.time() + 12.0
        while time.time() < deadline and not win._dm_ready:
            _pump(80)
        assert win._dm_ready is True

        val_box: list[str] = []
        win._page.runJavaScript(
            "document.querySelector('form.direct-compose textarea')?.value || ''",
            lambda v: val_box.append(str(v)),
        )
        t0 = time.time()
        while not val_box and time.time() - t0 < 2.0:
            _pump(30)
        assert val_box and val_box[0] == "Dragon RD-TEST1234"

        # Click 'Enviar Código e Vincular' and wait for pairing confirmation signal
        win._btn_send.click()
        deadline2 = time.time() + 8.0
        while time.time() < deadline2 and not paired_signals:
            _pump(80)

        assert state["sent"] and "Dragon RD-TEST1234" in state["sent"][0]
        assert paired_signals and paired_signals[0].get("paired") is True
    finally:
        win.close()
        _pump(150)
        srv.shutdown()
        srv.server_close()

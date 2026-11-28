"""Integrated QtWebEngine window to connect DragonMacro directly inside the DragonTalk bot DM."""

from __future__ import annotations

import json
import threading
import webbrowser
from pathlib import Path
from typing import Any

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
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

from dragonmacro.notifications.channels.dragontalk import DragonTalkChannel
from dragonmacro.ui.roblox_browser import _configure_profile, _fit_child_geometry


def build_dragontalk_nav_js(
    bot_username: str,
    command: str,
    *,
    auto_submit: bool = False,
    try_create: bool = True,
) -> str:
    """Return JS that navigates DragonTalk DOM into the bot DM, fills the command, and optionally submits."""
    bot = (bot_username or "Dragon_Alertas").strip() or "Dragon_Alertas"
    candidates: list[str] = []
    for cand in (bot, "Dragon_Alertas", "DragonMacro_Alertas", "NITMAS_Alertas"):
        low = cand.lower()
        if low and low not in candidates:
            candidates.append(low)

    return f"""(() => {{
  const bot = {json.dumps(bot)};
  const cands = {json.dumps(candidates)};
  const cmd = {json.dumps(command or "")};
  const autoSubmit = {json.dumps(bool(auto_submit))};
  const tryCreate = {json.dumps(bool(try_create))};

  const isVisible = (el) => Boolean(el && (el.offsetParent !== null || el.getClientRects().length > 0));

  const ta = document.querySelector('form.direct-compose textarea[aria-label="Mensagem privada"], form.direct-compose textarea');
  if (ta) {{
    const ph = (ta.getAttribute('placeholder') || '').toLowerCase();
    const selText = (document.querySelector('.direct-person.selected')?.innerText || '').toLowerCase();
    const hdrText = (document.querySelector('.direct-header, .chat-header, header')?.innerText || '').toLowerCase();
    const inBot = cands.some((c) => ph.includes(c) || selText.includes(c) || hdrText.includes(c));
    if (inBot) {{
      const form = ta.closest('form');
      if (cmd && (autoSubmit || !ta.value.trim())) {{
        const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value')?.set;
        if (setter) setter.call(ta, cmd);
        else ta.value = cmd;
        ta.dispatchEvent(new Event('input', {{ bubbles: true }}));
        ta.dispatchEvent(new Event('change', {{ bubbles: true }}));
        ta.focus();
      }}
      if (autoSubmit && form) {{
        setTimeout(() => {{
          if (typeof form.requestSubmit === 'function') {{
            form.requestSubmit();
          }} else {{
            const subBtn = form.querySelector('button[type="submit"]');
            if (subBtn) subBtn.click();
          }}
        }}, 40);
        return JSON.stringify({{ stage: 'ready_sent', detail: cmd }});
      }}
      return JSON.stringify({{ stage: cmd ? 'dm_filled' : 'dm_opened', detail: ph || bot }});
    }}
  }}

  const people = [...document.querySelectorAll('button.direct-person')];
  for (const c of cands) {{
    const hit = people.find((el) => (el.innerText || '').toLowerCase().includes(c));
    if (hit) {{
      hit.click();
      return JSON.stringify({{ stage: 'dm_opening', detail: c }});
    }}
  }}

  const passInp = document.querySelector('section.login-panel input[type="password"], input[type="password"]');
  if (passInp && isVisible(passInp) && people.length === 0) {{
    return JSON.stringify({{ stage: 'login', detail: 'login_required' }});
  }}

  const startInp = document.querySelector('form.direct-start input[aria-label="Nome de usuário"]');
  if (tryCreate && startInp && isVisible(startInp)) {{
    if (!window.__dt_dm_submitted) {{
      window.__dt_dm_submitted = true;
      const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
      if (setter) setter.call(startInp, bot);
      else startInp.value = bot;
      startInp.dispatchEvent(new Event('input', {{ bubbles: true }}));
      const f = startInp.closest('form');
      setTimeout(() => {{
        if (f && typeof f.requestSubmit === 'function') f.requestSubmit();
        else f?.querySelector('button')?.click();
      }}, 80);
    }}
    return JSON.stringify({{ stage: 'creating_dm', detail: bot }});
  }}

  const newBtn = document.querySelector('button[aria-label="Nova conversa privada"]');
  if (tryCreate && newBtn && isVisible(newBtn) && !window.__dt_create_tried) {{
    window.__dt_create_tried = true;
    newBtn.click();
    return JSON.stringify({{ stage: 'creating_dm', detail: bot }});
  }}

  if (people.length === 0 && !newBtn && !window.__dt_home_clicked) {{
    const homeBtn = [...document.querySelectorAll('button')].find((b) => {{
      const t = (b.innerText || '').trim().toLowerCase();
      const a = (b.getAttribute('aria-label') || '').toLowerCase();
      return t === 'início' || a.includes('início') || a === 'home';
    }});
    if (homeBtn && isVisible(homeBtn)) {{
      window.__dt_home_clicked = true;
      homeBtn.click();
      return JSON.stringify({{ stage: 'opening_home', detail: 'home' }});
    }}
  }}

  return JSON.stringify({{ stage: 'searching', detail: bot }});
}})();"""


class DragonTalkConnectWindow(QMainWindow):
    """Embedded DragonTalk browser that opens the bot DM, fills the pairing command, and polls linking status."""

    pairingSucceeded = Signal(dict)
    _pollResult = Signal(dict)

    def __init__(
        self,
        *,
        base_url: str,
        central_url: str = "",
        device_token: str = "",
        bot_username: str = "Dragon_Alertas",
        code: str = "",
        command: str = "",
        dm_url: str = "",
        profile_dir: Path | None = None,
        poll_interval_ms: int = 2200,
        icon: QIcon | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.base_url = str(base_url or "https://omniroute-f780c9fa.tail6b7e5a.ts.net:8443").strip()
        self.central_url = str(central_url or "").strip()
        self.device_token = str(device_token or "").strip()
        self.bot_username = (bot_username or "Dragon_Alertas").strip() or "Dragon_Alertas"
        self.code = str(code or "").strip()
        self.command = str(command or "").strip()
        self.dm_url = str(dm_url or "").strip()

        self._dm_ready = False
        self._paired = False
        self._polling = False
        self._closed = False

        self.setWindowTitle(f"Conectar DragonTalk — @{self.bot_username}")
        if icon:
            self.setWindowIcon(icon)
        _fit_child_geometry(self, 1080, 720)

        if profile_dir is not None:
            Path(profile_dir).mkdir(parents=True, exist_ok=True)
            cache_dir = Path(profile_dir) / "cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            self._profile = QWebEngineProfile("dragontalk_connect", self)
            self._profile.setPersistentStoragePath(str(profile_dir))
            self._profile.setCachePath(str(cache_dir))
        else:
            self._profile = QWebEngineProfile(self)
        _configure_profile(self._profile)

        root = QWidget(self)
        root.setStyleSheet("background:#0c0a16;color:#f1effa;font-family:'Segoe UI',sans-serif;")
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        bar = QWidget(root)
        bar.setStyleSheet("background:#151127;border-bottom:1px solid rgba(255,255,255,0.12);")
        bar_lay = QHBoxLayout(bar)
        bar_lay.setContentsMargins(12, 8, 12, 8)
        bar_lay.setSpacing(8)

        self._status_lbl = QLabel(f"Abrindo conversa com @{self.bot_username}...", bar)
        self._status_lbl.setStyleSheet("font-size:12px;color:#34d399;font-weight:600;")
        self._status_lbl.setWordWrap(True)
        bar_lay.addWidget(self._status_lbl, 1)

        if self.command:
            cmd_badge = QLabel(self.command, bar)
            cmd_badge.setStyleSheet(
                "background:rgba(16,185,129,0.14);border:1px solid rgba(16,185,129,0.45);"
                "border-radius:7px;padding:4px 9px;font-family:Consolas,monospace;font-size:11.5px;color:#a7f3d0;"
            )
            bar_lay.addWidget(cmd_badge)

        sec_btn_ss = (
            "QPushButton{background:rgba(255,255,255,0.08);border:1px solid rgba(255,255,255,0.15);"
            "border-radius:7px;padding:5px 10px;color:#fff;font-size:12px;}"
            "QPushButton:hover{background:rgba(255,255,255,0.16);}"
        )
        prim_btn_ss = (
            "QPushButton{background:#10b981;border:1px solid #34d399;border-radius:7px;"
            "padding:5px 12px;color:#052e1c;font-weight:700;font-size:12px;}"
            "QPushButton:hover{background:#34d399;}"
        )

        self._btn_send = QPushButton("Enviar Código e Vincular", bar)
        self._btn_send.setStyleSheet(prim_btn_ss)
        self._btn_send.clicked.connect(self._on_send_clicked)

        btn_go_dm = QPushButton("Ir para DM do Bot", bar)
        btn_go_dm.setStyleSheet(sec_btn_ss)
        btn_go_dm.clicked.connect(self._on_go_dm_clicked)

        btn_copy = QPushButton("Copiar", bar)
        btn_copy.setStyleSheet(sec_btn_ss)
        btn_copy.clicked.connect(self._on_copy_clicked)

        btn_ext = QPushButton("Navegador", bar)
        btn_ext.setStyleSheet(sec_btn_ss)
        btn_ext.clicked.connect(self._on_open_browser)

        if self.command:
            bar_lay.addWidget(self._btn_send)
        bar_lay.addWidget(btn_go_dm)
        if self.command:
            bar_lay.addWidget(btn_copy)
        bar_lay.addWidget(btn_ext)
        layout.addWidget(bar)

        self.view = QWebEngineView(root)
        self._page = QWebEnginePage(self._profile, self.view)
        self.view.setPage(self._page)
        layout.addWidget(self.view, 1)
        self.setCentralWidget(root)

        self._pollResult.connect(self._on_poll_result)
        self.view.loadFinished.connect(self._on_load_finished)

        self._nav_timer = QTimer(self)
        self._nav_timer.setInterval(900)
        self._nav_timer.timeout.connect(lambda: self._run_nav(auto_submit=False))
        self._nav_timer.start()

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(max(600, int(poll_interval_ms)))
        self._poll_timer.timeout.connect(self._poll_once)
        if self.central_url and self.device_token:
            self._poll_timer.start()

        target = self.dm_url or self.base_url
        self.view.load(QUrl(target))

    def _on_load_finished(self, ok: bool) -> None:
        if ok and not self._closed:
            self._run_nav(auto_submit=False)

    def _on_send_clicked(self) -> None:
        self._run_nav(auto_submit=True)
        QTimer.singleShot(900, self._poll_once)

    def _on_go_dm_clicked(self) -> None:
        self._dm_ready = False
        if self._page and not self._closed:
            self._page.runJavaScript("window.__dt_create_tried = false; window.__dt_dm_submitted = false; window.__dt_home_clicked = false;")
        self._run_nav(auto_submit=False)

    def _on_copy_clicked(self) -> None:
        if self.command:
            cb = QApplication.clipboard()
            if cb:
                cb.setText(self.command)
            self._status_lbl.setText(f"Comando copiado: {self.command}")

    def _on_open_browser(self) -> None:
        webbrowser.open(self.dm_url or self.base_url)

    def _run_nav(self, *, auto_submit: bool) -> None:
        if self._closed or self._page is None or self._paired:
            return
        if self._dm_ready and not auto_submit:
            return
        js = build_dragontalk_nav_js(self.bot_username, self.command, auto_submit=auto_submit)
        self._page.runJavaScript(js, self._on_nav_result)

    def _on_nav_result(self, raw: object) -> None:
        if self._closed or not isinstance(raw, str) or not raw:
            return
        try:
            data: dict[str, Any] = json.loads(raw)
        except Exception:
            return
        stage = str(data.get("stage") or "")
        if stage == "login":
            self._status_lbl.setText(
                f"Faça login no DragonTalk abaixo — em seguida abriremos a conversa com @{self.bot_username}."
            )
        elif stage in ("dm_opening", "opening_home", "creating_dm"):
            self._status_lbl.setText(f"Abrindo conversa privada com @{self.bot_username}...")
        elif stage in ("dm_filled", "dm_opened"):
            self._dm_ready = True
            if self.command:
                self._status_lbl.setText(
                    f"Conversa com @{self.bot_username} aberta! Clique em 'Enviar Código e Vincular' ou aperte Enter."
                )
            else:
                self._status_lbl.setText(f"Conversa aberta com @{self.bot_username}.")
        elif stage == "ready_sent":
            self._dm_ready = True
            self._status_lbl.setText("Código enviado! Aguardando confirmação da Central Rede Dragon...")

    def _poll_once(self) -> None:
        if self._closed or self._paired or self._polling:
            return
        if not self.central_url or not self.device_token:
            return
        self._polling = True

        def worker() -> None:
            try:
                res = DragonTalkChannel().pair_status(
                    central_url=self.central_url,
                    device_token=self.device_token,
                    timeout=5.0,
                )
            except Exception as exc:
                res = {"ok": False, "paired": False, "error": str(exc)}
            if not self._closed:
                self._pollResult.emit(res)

        threading.Thread(target=worker, daemon=True).start()

    def _on_poll_result(self, res: dict[str, Any]) -> None:
        self._polling = False
        if self._closed or self._paired:
            return
        if res.get("paired"):
            self._paired = True
            self._nav_timer.stop()
            self._poll_timer.stop()
            self._status_lbl.setText("✅ DragonTalk vinculado com sucesso!")
            self.pairingSucceeded.emit(res)
            QTimer.singleShot(1100, self.close)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._closed = True
        self._nav_timer.stop()
        self._poll_timer.stop()
        self.view.setPage(None)
        if self._page is not None:
            self._page.deleteLater()
            self._page = None
        if self._profile is not None:
            self._profile.deleteLater()
            self._profile = None
        super().closeEvent(event)

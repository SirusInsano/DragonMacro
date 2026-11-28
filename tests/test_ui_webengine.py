from __future__ import annotations

import json
import os
from pathlib import Path
import time

from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication

from dragonmacro.paths import AppPaths
from dragonmacro.ui.bridge import DragonBridge
from dragonmacro.ui.main_window import DragonMainWindow


def test_bridge_dock_state_deduplicates_identical_events(tmp_path: Path):
    paths = AppPaths.for_root(tmp_path, data_dir=tmp_path / "data")
    bridge = DragonBridge(paths=paths, dry_run_input=True)
    emitted: list[str] = []
    bridge.eventEmitted.connect(lambda kind, _raw: emitted.append(kind))
    try:
        st = {"state": "waiting", "wanted": True, "text": "Aguardando", "info": "0 detectadas"}
        bridge.update_dock_state(st)
        bridge.update_dock_state(dict(st))
        assert emitted.count("dock") == 1
        bridge.update_dock_state({**st, "info": "1 detectada"})
        assert emitted.count("dock") == 2
    finally:
        bridge.shutdown()


def _run_js(win: DragonMainWindow, script: str, timeout_ms: int = 4000):
    box: dict[str, object] = {"done": False, "val": None}
    loop = QEventLoop()

    def cb(val):
        box["val"] = val
        box["done"] = True
        loop.quit()

    win.view.page().runJavaScript(script, cb)
    QTimer.singleShot(timeout_ms, loop.quit)
    if not box["done"]:
        loop.exec()
    return box["val"]


def _pump(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_webengine_real_navigation_and_zero_js_errors(tmp_path: Path):
    app = QApplication.instance() or QApplication([])
    paths = AppPaths.for_root(AppPaths.default().root_dir, data_dir=tmp_path / "data")
    win = DragonMainWindow(paths=paths)
    # Emulate user's 1360x768 desktop available geometry
    win.setGeometry(8, 8, 1344, 728)
    win.show()

    try:
        # Wait for QWebChannel + boot() to finish
        booted = False
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            _pump(80)
            if _run_js(win, "Boolean(window.__DRAGON_BOOTED__)"):
                booted = True
                break
        assert booted is True, f"UI did not finish boot(); js_errors={win.js_errors}"
        assert win.js_errors == []

        # Verify bottom KPI row fits completely inside viewport (no clipping!)
        bounds_raw = _run_js(
            win,
            """(() => {
              const s = document.getElementById('session').getBoundingClientRect();
              const q = document.getElementById('quick').getBoundingClientRect();
              return JSON.stringify({ ih: window.innerHeight, iw: window.innerWidth, sBottom: s.bottom, qBottom: q.bottom });
            })()""",
        )
        bounds = json.loads(bounds_raw)
        assert bounds["sBottom"] <= bounds["ih"] + 1
        assert bounds["qBottom"] <= bounds["ih"] + 1

        # Verify rich bottom KPIs (6 boxes), quick toggles (6 items), 6 advanced unit cards, entry segment & setup bar
        inicio_check = json.loads(
            _run_js(
                win,
                """(() => {
                  const kpis = document.querySelectorAll('#session .kpi-box').length;
                  const qtogs = document.querySelectorAll('#quick .qtog').length;
                  const slots = document.querySelectorAll('#page .slot-card').length;
                  const sTxt = document.getElementById('session').innerText;
                  const qTxt = document.getElementById('quick').innerText;
                  const pTxt = document.getElementById('page').innerText;
                  return JSON.stringify({ kpis, qtogs, slots, sTxt, qTxt, pTxt });
                })()""",
            )
        )
        assert inicio_check["kpis"] == 6
        assert inicio_check["qtogs"] == 6
        assert inicio_check["slots"] == 6
        s_low = inicio_check["sTxt"].lower()
        q_low = inicio_check["qTxt"].lower()
        p_low = inicio_check["pTxt"].lower()
        for lbl in ("vitórias", "derrotas", "taxa", "partidas", "gemas/h", "tempo"):
            assert lbl in s_low
        for lbl in ("upgrade prioridade", "uma unidade por vez", "upar slot igual", "rechecar posições", "auto habilidade", "challenge 30m"):
            assert lbl in q_low
        for lbl in ("jogar aqui", "buscar partida", "salvar como...", "compartilhar", "colar código", "fila ("):
            assert lbl in p_low

        capture_dir = os.environ.get("DRAGON_CAPTURE_DIR", "").strip()
        if capture_dir:
            Path(capture_dir).mkdir(parents=True, exist_ok=True)
            _pump(450)
            win.view.grab().save(str(Path(capture_dir) / "01_inicio.png"))

        # Test slot config modal opens & closes cleanly, and entry mode toggle works
        _run_js(win, "document.querySelector('#page .slot-card .icon-btn')?.click()")
        _pump(100)
        assert _run_js(win, "Boolean(document.querySelector('.modal'))") is True
        assert "Configurar Slot #1" in (_run_js(win, "document.querySelector('.modal')?.innerText || ''"))
        _run_js(win, "document.querySelector('.modal .actions button.ghost')?.click()")
        _pump(80)
        assert _run_js(win, "Boolean(document.querySelector('.modal'))") is False
        _run_js(win, "[...document.querySelectorAll('.entry-seg button')].find(b => b.innerText.includes('Buscar Partida'))?.click()")
        _pump(100)

        # Click every single navigation tab and assert page rendered with zero errors
        tabs = [
            "Inicio",
            "MultiRoblox",
            "Emulador",
            "ModosAA",
            "Rotas",
            "Posicionamento",
            "BuildOrders",
            "Loja",
            "Notificacoes",
            "Diagnostico",
            "Configuracoes",
        ]
        for tab in tabs:
            clicked = _run_js(
                win,
                f"""(() => {{
                  const b = document.querySelector('#nav .nav-btn[data-page="{tab}"]');
                  if (!b) return false;
                  b.click();
                  return true;
                }})()""",
            )
            assert clicked is True, f"Missing nav button for {tab}"
            _pump(150)
            page_text = _run_js(win, "document.getElementById('page').innerText")
            assert page_text and "Erro na página" not in page_text, f"Page {tab} error: {page_text}"
            assert "is not a function" not in page_text

            if capture_dir and tab in ("MultiRoblox", "Loja", "Notificacoes", "Configuracoes"):
                _pump(220)
                win.view.grab().save(str(Path(capture_dir) / f"tab_{tab}.png"))

        # Test Notificacoes segmented channel tabs, 1-click DragonTalk button, persistent test feedback & guide modal
        _run_js(win, "document.querySelector('#nav .nav-btn[data-page=\"Notificacoes\"]').click()")
        _pump(120)
        has_one_click = _run_js(
            win,
            "Boolean([...document.querySelectorAll('#page button')].find(b => b.innerText.includes('Conectar em 1 Clique')))",
        )
        assert has_one_click is True
        dt_text = _run_js(win, "document.getElementById('page').innerText")
        assert "Bot no DragonTalk" in dt_text
        assert "Prefixo do comando" in dt_text
        assert "Vínculo deste PC com o DragonTalk" in dt_text

        # Click Testar DragonTalk and verify clear unlinked message persists across sub-tab switches
        _run_js(win, "[...document.querySelectorAll('#page button')].find(b => b.innerText.includes('Testar DragonTalk'))?.click()")
        _pump(220)
        out_txt = _run_js(win, "document.querySelector('#page .output')?.innerText || ''")
        assert "Falha:" in out_txt
        _run_js(win, "document.querySelectorAll('.seg-tab')[1]?.click()")
        _pump(80)
        _run_js(win, "document.querySelectorAll('.seg-tab')[0]?.click()")
        _pump(80)
        out_persisted = _run_js(win, "document.querySelector('#page .output')?.innerText || ''")
        assert "Falha:" in out_persisted
        seg_fit = json.loads(
            _run_js(
                win,
                "(() => { const s = document.querySelector('.seg-tabs'); return JSON.stringify({ sw: s.scrollWidth, cw: s.clientWidth }); })()",
            )
        )
        assert seg_fit["sw"] <= seg_fit["cw"] + 2, f"Segmented tabs overflow: {seg_fit}"
        for idx in range(5):
            _run_js(win, f"document.querySelectorAll('.seg-tab')[{idx}]?.click()")
            _pump(80)
            txt = _run_js(win, "document.getElementById('page').innerText")
            assert "Erro na página" not in txt
        # Open "Como Pegar?" guide modal on Discord tab
        _run_js(win, "document.querySelectorAll('.seg-tab')[1]?.click()")
        _pump(80)
        _run_js(win, "[...document.querySelectorAll('#page button')].find(b => b.innerText.includes('Como Pegar'))?.click()")
        _pump(80)
        assert _run_js(win, "Boolean(document.querySelector('.modal'))") is True
        _run_js(win, "document.querySelector('.modal .actions button')?.click()")
        _pump(80)
        assert _run_js(win, "Boolean(document.querySelector('.modal'))") is False

        # Test custom dark dropdown on WhatsApp tab (replaces blank OS-native popup on QtWebEngine)
        _run_js(win, "document.querySelectorAll('.seg-tab')[3]?.click()")
        _pump(100)
        _run_js(win, "document.querySelector('#page .dd-btn')?.click()")
        _pump(140)
        dd_info = json.loads(
            _run_js(
                win,
                """(() => {
                  const m = document.querySelector('.dd-menu');
                  if (!m) return JSON.stringify({ open: false });
                  const r = m.getBoundingClientRect();
                  const opts = [...m.querySelectorAll('.dd-opt')].map(o => o.innerText.trim());
                  return JSON.stringify({
                    open: true,
                    count: opts.length,
                    opts,
                    top: r.top,
                    left: r.left,
                    bottom: r.bottom,
                    right: r.right,
                    iw: window.innerWidth,
                    ih: window.innerHeight,
                  });
                })()""",
            )
        )
        assert dd_info["open"] is True
        assert dd_info["count"] == 4
        assert any("CallMeBot" in o for o in dd_info["opts"])
        assert any("Evolution API / WAHA" in o for o in dd_info["opts"])
        assert any("Meta Cloud API Oficial" in o for o in dd_info["opts"])
        assert any("Webhook HTTP / Central Rede Dragon" in o for o in dd_info["opts"])
        assert dd_info["top"] >= 0 and dd_info["left"] >= 0
        assert dd_info["bottom"] <= dd_info["ih"] + 1
        assert dd_info["right"] <= dd_info["iw"] + 1
        if capture_dir:
            _pump(220)
            win.view.grab().save(str(Path(capture_dir) / "whatsapp_dropdown_open.png"))

        _run_js(win, "document.querySelector('.dd-menu .dd-opt[data-value=\"evolution\"]')?.click()")
        _pump(150)
        assert _run_js(win, "Boolean(document.querySelector('.dd-menu'))") is False
        wa_text = _run_js(win, "document.getElementById('page').innerText")
        assert "URL Evolution / WAHA" in wa_text
        assert "Instância" in wa_text

        # Test MultiRoblox manual modal open & cancel, plus verify browser login button exists
        _run_js(win, "document.querySelector('#nav .nav-btn[data-page=\"MultiRoblox\"]').click()")
        _pump(100)
        has_browser_btn = _run_js(
            win,
            "Boolean([...document.querySelectorAll('#page button')].find(x => x.innerText.includes('Adicionar Conta')))",
        )
        assert has_browser_btn is True
        _run_js(win, """(() => {
          const btns = [...document.querySelectorAll('#page button')];
          const b = btns.find(x => x.innerText.trim() === 'Manual');
          if (b) b.click();
        })()""")
        _pump(100)
        modal_open = _run_js(win, "Boolean(document.querySelector('.modal'))")
        assert modal_open is True
        _run_js(win, "document.querySelector('.modal .actions button.ghost')?.click()")
        _pump(80)
        assert _run_js(win, "Boolean(document.querySelector('.modal'))") is False

        # Test docked state at 1344x728 guarantees zero header overlap and zero bottom clipping
        _run_js(
            win,
            "renderDock({state:'docked', wanted:true, text:'Roblox acoplado (800×599)', info:'Roblox • 1 janela(s)', hwnd:1234, chrome_h:31})",
        )
        _pump(200)
        docked_bounds = json.loads(
            _run_js(
                win,
                """(() => {
                  const h = document.querySelector('.stage-head').getBoundingClientRect();
                  const d = document.getElementById('dock').getBoundingClientRect();
                  const s = document.getElementById('session').getBoundingClientRect();
                  const q = document.getElementById('quick').getBoundingClientRect();
                  return JSON.stringify({
                    ih: window.innerHeight,
                    headBottom: h.bottom,
                    dockTop: d.top,
                    dockHeight: d.height,
                    sBottom: s.bottom,
                    qBottom: q.bottom,
                  });
                })()""",
            )
        )
        assert docked_bounds["headBottom"] <= docked_bounds["dockTop"] + 1, f"Header overlaps dock: {docked_bounds}"
        assert docked_bounds["dockHeight"] >= 628, f"Dock too short for titlebar+599: {docked_bounds}"
        assert docked_bounds["sBottom"] <= docked_bounds["ih"] + 1, f"Session clipped: {docked_bounds}"
        assert docked_bounds["qBottom"] <= docked_bounds["ih"] + 1, f"Quick clipped: {docked_bounds}"

        if capture_dir:
            _pump(220)
            win.view.grab().save(str(Path(capture_dir) / "01_inicio_docked.png"))

        # Test clicking #dock-toggle switches Desacoplar -> Acoplar -> Desacoplar cleanly
        assert "Desacoplar" in _run_js(win, "document.getElementById('dock-toggle').innerText")
        _run_js(win, "document.getElementById('dock-toggle').click()")
        _pump(180)
        assert "Acoplar" in _run_js(win, "document.getElementById('dock-toggle').innerText")
        _run_js(win, "document.getElementById('dock-toggle').click()")
        _pump(180)
        # Restore waiting dock state (no real Roblox open in test)
        _run_js(
            win,
            "renderDock({state:'waiting', wanted:true, text:'Aguardando Roblox', info:'0 detectadas'})",
        )
        _pump(120)

        # Verify zero idle feedback-loop flood (no 20ms dock/tick storms while idle)
        _pump(250)
        idle_counts = {"dock": 0, "tick": 0}

        def _count_idle(kind: str, _raw: str) -> None:
            if kind in idle_counts:
                idle_counts[kind] += 1

        win.bridge.eventEmitted.connect(_count_idle)
        try:
            _pump(1600)
        finally:
            try:
                win.bridge.eventEmitted.disconnect(_count_idle)
            except Exception:
                pass
        assert idle_counts["dock"] <= 1, f"Unexpected idle dock flood: {idle_counts}"
        assert idle_counts["tick"] <= 1, f"Unexpected idle tick flood: {idle_counts}"

        assert win.js_errors == []
    finally:
        win.close()
        app.processEvents()

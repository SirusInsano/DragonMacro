/* DragonMacro main shell, navigation, live status/session cards & QWebChannel boot */
"use strict";

const NAV_ITEMS = [
  { id: "Inicio", head: "JOGAR", icon: "home", label: "Início" },
  { id: "MultiRoblox", icon: "multi", label: "Multi" },
  { id: "Emulador", icon: "play", label: "Emulador" },
  { id: "ModosAA", icon: "swords", label: "AA" },
  { id: "Rotas", head: "CONFIG", icon: "route", label: "Rotas" },
  { id: "Posicionamento", icon: "target", label: "Spots" },
  { id: "BuildOrders", icon: "layers", label: "Builds" },
  { id: "Loja", icon: "store", label: "Loja" },
  { id: "Notificacoes", head: "APP", icon: "bell", label: "Hooks" },
  { id: "Diagnostico", icon: "scan", label: "Visão" },
  { id: "Configuracoes", icon: "settings", label: "Ajustes" },
];

let currentTab = "Inicio";

function buildNav() {
  const nav = $("#nav");
  clear(nav);
  for (const item of NAV_ITEMS) {
    if (item.head) nav.append(h("div", { class: "nav-head", text: item.head }));
    const b = h("button", {
      class: "nav-btn" + (item.id === currentTab ? " on" : ""),
      title: item.label,
      onclick: () => go(item.id),
    }, window.svgIcon(item.icon, 17), h("span", { class: "nl", text: item.label }));
    b.dataset.page = item.id;
    nav.append(b);
  }
}

function go(name, remember = true) {
  if (typeof PAGES[name] !== "function") name = "Inicio";
  currentTab = name;
  clearPageListeners();
  document.querySelectorAll("#nav .nav-btn").forEach((b) => {
    b.classList.toggle("on", b.dataset.page === name);
  });
  const page = $("#page");
  clear(page);
  try {
    page.append(PAGES[name]());
  } catch (e) {
    console.error(e);
    page.append(card("Erro na página", h("div", { class: "output", text: e.stack || e.message })));
  }
  if (remember && bridge) S.set("ui.last_tab", name);
}

function fmtRuntime(sec) {
  sec = Math.max(0, sec | 0);
  const h0 = (sec / 3600) | 0;
  const m0 = ((sec % 3600) / 60) | 0;
  const s0 = sec % 60;
  return `${h0}:${String(m0).padStart(2, "0")}:${String(s0).padStart(2, "0")}`;
}

function renderStatus() {
  const g = activeGameObj();
  $("#game-info").textContent = `${g.name} • ${S.state.action || "Pronto"}`;
  const hk = S.get("hotkeys", { fit_window: "F1", start: "F2", stop: "F3", pause: "F4" });
  $("#hotkeys").innerHTML = `<span><span class="kbd">${hk.fit_window}</span> Ajustar &nbsp; <span class="kbd">${hk.start}</span> Iniciar &nbsp; <span class="kbd">${hk.stop}</span> Parar &nbsp; <span class="kbd">${hk.pause}</span> Pausar</span><span class="muted">Rede Dragon</span>`;
}

function refreshRunButtons() {
  const running = !!S.state.running;
  const paused = !!S.state.paused;

  const bStart = $("#btn-start");
  clear(bStart).append(window.svgIcon("play", 13), h("span", { text: "Iniciar" }));
  bStart.disabled = running;

  const bPause = $("#btn-pause");
  clear(bPause).append(window.svgIcon(paused ? "play" : "pause", 13), h("span", { text: paused ? "Retomar" : "Pausar" }));
  bPause.disabled = !running;

  const bStop = $("#btn-stop");
  clear(bStop).append(window.svgIcon("stop", 13), h("span", { text: "Parar" }));
  bStop.disabled = !running;

  const bPop = $("#btn-popup");
  if (bPop) {
    clear(bPop).append(window.svgIcon("expand", 13), h("span", { text: "Popup" }));
  }
  renderInAppPopup();
}

let inAppPopupState = { visible: false, bubble: false };

function renderInAppPopup() {
  const root = $("#inapp-popup");
  if (!root) return;
  root.classList.toggle("hidden", !inAppPopupState.visible);
  if (!inAppPopupState.visible) return;
  clear(root);

  const running = !!S.state.running;
  const paused = !!S.state.paused;
  const st = (S.state && S.state.stats) || {};
  const curMode = S.get("run.mode", "dungeon");
  const modes = ((S.aa_meta && S.aa_meta.modes) || [
    { id: "summer", label: "Evento Verão (Cartas)" },
    { id: "dungeon", label: "Dungeon" },
    { id: "story", label: "História / Infinite" },
    { id: "raid", label: "Raid" },
    { id: "portal", label: "Portais" },
  ]);

  if (inAppPopupState.bubble) {
    const statusText = running ? (paused ? "Pausado (Livre)" : "Rodando") : "Abrir Macro";
    root.append(
      h("button", {
        type: "button",
        class: "popup-bubble-btn",
        onclick: async () => {
          inAppPopupState.bubble = false;
          renderInAppPopup();
          try { await call("popup_expand"); } catch {}
        },
      },
        h("span", { class: "bubble-dot " + (running && !paused ? "on" : paused ? "paused" : "") }),
        h("span", { text: `Dragon • ${statusText}` })
      )
    );
    return;
  }

  const badgeCls = running ? (paused ? "warn" : "ok") : "";
  const badgeTxt = running ? (paused ? "PAUSADO (LIVRE)" : "RODANDO") : "PRONTO";
  const modeSel = selectEl(
    modes.map((m) => [m.id, m.label]),
    curMode,
    async (val) => { await S.set("run.mode", val); renderInAppPopup(); }
  );
  modeSel.style.maxWidth = "100%";

  root.append(
    h("div", { class: "popup-card glass" },
      h("div", { class: "row", style: "justify-content:space-between" },
        h("strong", { text: "DragonMacro • Popup", style: "font-size:13px" }),
        h("span", { class: "badge " + badgeCls, text: badgeTxt })
      ),
      h("div", { class: "small muted", text: S.state.action || "Pronto para iniciar no jogo" }),
      modeSel,
      h("div", { class: "popup-kpis" },
        h("span", { text: `Vitórias: ${st.wins || 0}` }),
        h("span", { text: `Derrotas: ${st.losses || 0}` }),
        h("span", { text: `Partidas: ${st.runs || 0}` })
      ),
      h("button", {
        type: "button",
        class: "btn primary popup-main-btn",
        text: !running ? "▶ Iniciar Macro" : (paused ? "▶ Retomar Macro" : "⏸ Pausar Macro"),
        onclick: async () => {
          const cmd = !running ? "macro_start" : "macro_pause";
          const d = await act(cmd);
          if (d) { S.state = d; refreshRunButtons(); renderStatus(); }
        },
      }),
      h("button", {
        type: "button",
        class: "btn popup-min-btn",
        text: "— Minimizar (Pausar p/ Jogar)",
        onclick: async () => {
          inAppPopupState.bubble = true;
          const r = await act("popup_minimize_pause", {}, "Macro pausado — pode jogar normalmente!");
          if (r && r.state) { S.state = r.state; }
          refreshRunButtons();
          renderStatus();
        },
      }),
      h("div", { class: "row", style: "justify-content:space-between;gap:6px" },
        btn("Parar", async () => {
          const d = await act("macro_stop");
          if (d) { S.state = d; refreshRunButtons(); renderStatus(); }
        }, "danger sm"),
        btn("Flutuar no Jogo", () => act("popup_open", { minimize_main: true }, "Popup flutuante ativado sobre o jogo!"), "sm"),
        btn("Fechar", async () => {
          inAppPopupState.visible = false;
          inAppPopupState.bubble = false;
          renderInAppPopup();
          const r = await act("popup_close", { stop_macro: true });
          if (r && r.state) { S.state = r.state; refreshRunButtons(); renderStatus(); }
        }, "ghost sm")
      )
    )
  );
}

function renderSession() {
  const st = (S.state && S.state.stats) || {};
  const box = $("#session");
  const gemsH = st.gems_per_hour != null ? String(st.gems_per_hour) : "—";
  clear(box).append(
    h("div", { class: "row", style: "justify-content:space-between" },
      h("strong", { text: "Sessão Atual", style: "font-size:12px" }),
      btn("Zerar", () => act("reset_stats").then((d) => { S.state = d; renderSession(); }), "ghost sm")
    ),
    h("div", { class: "kpi-strip kpi-6" },
      h("div", { class: "kpi-box" }, h("div", { class: "kpi-lbl", text: "Vitórias" }), h("div", { class: "kpi-val", style: "color:var(--ok)", text: String(st.wins || 0) })),
      h("div", { class: "kpi-box" }, h("div", { class: "kpi-lbl", text: "Derrotas" }), h("div", { class: "kpi-val", style: "color:var(--bad)", text: String(st.losses || 0) })),
      h("div", { class: "kpi-box" }, h("div", { class: "kpi-lbl", text: "Taxa" }), h("div", { class: "kpi-val", text: `${st.win_rate || 0}%` })),
      h("div", { class: "kpi-box" }, h("div", { class: "kpi-lbl", text: "Partidas" }), h("div", { class: "kpi-val", text: String(st.runs || 0) })),
      h("div", { class: "kpi-box" }, h("div", { class: "kpi-lbl", text: "Gemas/h" }), h("div", { class: "kpi-val", text: gemsH })),
      h("div", { class: "kpi-box" }, h("div", { class: "kpi-lbl", text: "Tempo" }), h("div", { class: "kpi-val mono", style: "font-size:11.5px;padding-top:1px", text: fmtRuntime(st.runtime_s || 0) }))
    ),
    h("div", { class: "small muted session-footer", text: st.last_result || "Nenhuma partida finalizada ainda." })
  );
}

function renderQuick() {
  const insts = (S.multi && S.multi.instances) || [];
  const box = $("#quick");
  const toggles = [
    ["Upgrade prioridade", "units.priority_upgrade"],
    ["Uma unidade por vez", "units.one_at_a_time"],
    ["Upar slot igual", "units.upgrade_evenly"],
    ["Rechecar posições", "units.recheck_placements"],
    ["Auto habilidade", "units.auto_ability"],
    ["Challenge 30m", "anime_adventures.challenge.enabled"],
  ];
  const grid = h("div", { class: "quick-grid" }, toggles.map(([lbl, key]) =>
    h("label", { class: "qtog", title: lbl },
      toggleEl(!!S.get(key, false), async (v) => {
        await S.set(key, v);
        if (key === "anime_adventures.challenge.enabled" && v && Number(S.get("anime_adventures.challenge.every_min", 0)) < 5) {
          await S.set("anime_adventures.challenge.every_min", 30);
        }
      }, true),
      h("span", { text: lbl })
    )
  ));
  clear(box).append(
    h("div", { class: "row", style: "justify-content:space-between" },
      h("div", { class: "row", style: "gap:5px" },
        h("strong", { text: "Opções Rápidas", style: "font-size:12px" }),
        h("span", { class: "badge", text: `${insts.length} Roblox` })
      ),
      h("div", { class: "row", style: "gap:4px" },
        btn("Multi", () => go("MultiRoblox"), "ghost sm"),
        btn("Loja", () => go("Loja"), "ghost sm"),
        btn("Hooks", () => go("Notificacoes"), "primary sm")
      )
    ),
    grid
  );
}

let _lastDockKey = "";
let _lastDockedMode = null;
let _lastDockSig = "";
let _lastTickSig = "";

function renderDock(d) {
  S.dock = d || {};
  const sig = JSON.stringify([S.dock.state, S.dock.wanted, S.dock.text, S.dock.info, S.dock.hwnd, S.dock.chrome_h]);
  if (sig === _lastDockSig) return;
  _lastDockSig = sig;
  const docked = S.dock.state === "docked";
  if (Number(S.dock.chrome_h) > 0) {
    const dpr = window.devicePixelRatio || 1;
    document.documentElement.style.setProperty("--dock-chrome-h", `${(Number(S.dock.chrome_h) / dpr).toFixed(2)}px`);
  }
  document.body.classList.toggle("dock-active", docked);
  const chip = $("#dock-chip");
  chip.className = "chip " + ({ docked: "ok", undocked: "warn", waiting: "bad" }[S.dock.state] || "bad");
  $("#dock-chip-text").textContent = S.dock.text || "Aguardando";
  $("#dock").classList.toggle("docked", docked);
  $("#dock-sub").textContent = S.dock.info || "Abra o Roblox ou gerencie múltiplas contas na aba Multi-Roblox.";
  $("#dock-toggle").textContent = S.dock.wanted ? "Desacoplar" : "Acoplar";
  if (_lastDockedMode !== null && _lastDockedMode !== docked) {
    setTimeout(reportDock, 40);
  }
  _lastDockedMode = docked;
}

function fitLayout() {
  const dpr = window.devicePixelRatio || 1;
  const st = document.documentElement.style;
  st.setProperty("--dock-w", `${(800 / dpr).toFixed(2)}px`);
  st.setProperty("--dock-h", `${(599 / dpr).toFixed(2)}px`);
  document.body.classList.toggle("compact-h", window.innerHeight < 810);
  reportDock();
}

function reportDock() {
  const el = $("#dock");
  if (!el || !bridge || document.body.classList.contains("panel-wide")) return;
  const r = el.getBoundingClientRect();
  const x = Math.round(r.left);
  const y = Math.round(r.top);
  const w = Math.round(r.width);
  const h0 = Math.round(r.height);
  const key = `${x},${y},${w},${h0}`;
  if (key === _lastDockKey) return;
  _lastDockKey = key;
  bridge.dockRect(x, y, w, h0);
}

function applyTheme() {
  document.documentElement.dataset.theme = S.get("ui.theme", "dragon_violet");
}

function applyBackground() {
  const b = S.background || {};
  const el = $("#bg");
  el.classList.toggle("on", !!b.url);
  el.querySelector(".img").style.backgroundImage = b.url ? `url("${b.url}")` : "";
  const root = document.documentElement.style;
  root.setProperty("--bg-dim", String((b.dim ?? 55) / 100));
  root.setProperty("--bg-blur", `${b.blur ?? 0}px`);
}

function wireShell() {
  const shortcut = $("#btn-market-shortcut");
  clear(shortcut).append(window.svgIcon("store", 17), h("span", { class: "nl", text: "Loja" }));
  shortcut.onclick = () => go("Loja");

  const refBtn = $("#dock-refresh");
  clear(refBtn).append(window.svgIcon("refresh", 14));
  refBtn.onclick = () => act("instances_refresh").then((list) => { S.multi.instances = list; renderQuick(); });

  const wideBtn = $("#btn-panel-wide");
  clear(wideBtn).append(window.svgIcon("expand", 14));
  const togglePanelWide = () => {
    const wide = document.body.classList.toggle("panel-wide");
    cover(wide ? +1 : -1);
    if (!wide) {
      _lastDockKey = "";
      setTimeout(reportDock, 40);
    }
  };
  wideBtn.onclick = togglePanelWide;

  clear($("#win-min")).append(window.svgIcon("minimize", 13));
  clear($("#win-max")).append(window.svgIcon("maximize", 12));
  clear($("#win-close")).append(window.svgIcon("close", 13));

  $("#win-min").onclick = () => bridge && bridge.windowAction("minimize");
  $("#win-max").onclick = () => bridge && bridge.windowAction("maximize");
  $("#win-close").onclick = () => bridge && bridge.windowAction("close");

  const qa = $("#dock-quick-actions");
  clear(qa).append(
    btn("Abrir Roblox", () => act("launch_roblox", { place_id: S.get("multi_roblox.default_place_id", "8304191830"), private_server_link: S.get("multi_roblox.last_private_server", "") }, "Iniciando Roblox..."), "sm primary", "play"),
    btn("Multi-Roblox", () => go("MultiRoblox"), "sm", "multi"),
    btn("Expandir Painel", togglePanelWide, "sm ghost", "expand")
  );

  $("#btn-start").onclick = () => act("macro_start").then((d) => { S.state = d; refreshRunButtons(); renderStatus(); });
  $("#btn-pause").onclick = () => act("macro_pause").then((d) => { S.state = d; refreshRunButtons(); renderStatus(); });
  $("#btn-stop").onclick = () => act("macro_stop").then((d) => { S.state = d; refreshRunButtons(); renderStatus(); });
  if ($("#btn-popup")) {
    $("#btn-popup").onclick = async () => {
      inAppPopupState.visible = true;
      inAppPopupState.bubble = false;
      renderInAppPopup();
      try { await call("popup_open", { minimize_main: false }); } catch {}
    };
  }
  $("#dock-toggle").onclick = async () => {
    const want = !(S.dock && S.dock.wanted);
    if (want && document.body.classList.contains("panel-wide")) {
      togglePanelWide();
    }
    const r = await act("set_docking", { on: want });
    if (r && r.dock) {
      renderDock(r.dock);
      if (want && r.dock.state === "waiting") {
        toast("Nenhuma janela do Roblox aberta. Abra o Roblox para acoplar.", "err");
      }
    } else if (r) {
      renderDock({ ...S.dock, wanted: !!r.dock_enabled });
    }
  };

  document.querySelectorAll("[data-drag]").forEach((el) => {
    el.addEventListener("mousedown", (e) => {
      if (e.target.closest("button,input,select,a")) return;
      if (e.button === 0 && bridge) bridge.windowAction("drag");
    });
  });

  window.addEventListener("resize", fitLayout);
  new ResizeObserver(reportDock).observe($("#dock"));
}

async function boot() {
  fitLayout();
  wireShell();
  const data = await call("init");
  S.data = data.settings || {};
  S.secrets = data.secrets || {};
  S.background = data.background || {};
  S.state = data.state || S.state;
  S.dock = data.dock || S.dock;
  S.multi = data.multi || S.multi;
  S.accounts = data.accounts || [];
  S.games = data.games || [];
  S.aa_meta = data.aa_meta || {};
  S.routes = data.routes || [];
  S.placements = data.placements || [];
  S.build_orders = data.build_orders || [];
  S.setups = data.setups || [];
  S.marketplace = data.marketplace || [];
  S.notifications = data.notifications || S.notifications;
  S.ocr = data.ocr || {};
  S.emulator = data.emulator || S.emulator;
  S.state.backend = data.backend || "pc";

  bus.on("setting", (key) => {
    if (key.startsWith("units.") || key.startsWith("anime_adventures.challenge")) renderQuick();
  });

  $("#version").textContent = "v" + (data.version || "1.0.0");
  applyTheme();
  applyBackground();
  buildNav();
  renderStatus();
  renderSession();
  renderQuick();
  renderDock(S.dock);
  refreshRunButtons();
  go(S.get("ui.last_tab", "Inicio"), false);
  window.__DRAGON_BOOTED__ = true;
  setTimeout(reportDock, 80);
  if (S.get("updater.check_on_startup", true)) {
    setTimeout(async () => {
      try {
        const u = await call("aa_check_updates", {});
        if (u && u.aa_meta) S.aa_meta = u.aa_meta;
        if (u && Array.isArray(u.routes)) S.routes = u.routes;
      } catch {}
    }, 1500);
  }
}

window.addEventListener("DOMContentLoaded", () => {
  if (typeof QWebChannel === "undefined" || !window.qt || !window.qt.webChannelTransport) {
    console.warn("QWebChannel indisponível fora do QtWebEngine.");
    return;
  }
  new QWebChannel(window.qt.webChannelTransport, (channel) => {
    bridge = channel.objects.bridge;
    bridge.eventEmitted.connect((kind, jsonStr) => {
      let payload = null;
      try { payload = JSON.parse(jsonStr); } catch { payload = jsonStr; }
      if (kind === "tick") {
        S.state = payload || {};
        const st = S.state.stats || {};
        const sig = JSON.stringify([
          S.state.running, S.state.paused, S.state.state, S.state.action,
          st.wins, st.losses, st.runs, st.runtime_s, st.gems_per_hour, st.last_result,
        ]);
        if (sig !== _lastTickSig) {
          _lastTickSig = sig;
          refreshRunButtons();
          renderSession();
          renderStatus();
        }
      }
      else if (kind === "dock") { renderDock(payload); }
      else if (kind === "toast") { if (payload) toast(payload.text || String(payload), payload.kind || ""); }
      else if (kind === "log") {
        S.state.logs = S.state.logs || [];
        S.state.logs.push(payload);
        if (S.state.logs.length > 200) S.state.logs.shift();
      }
      bus.emit(kind, payload);
    });
    boot().catch((e) => toast("Erro ao inicializar: " + e.message, "err"));
  });
});

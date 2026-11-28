/* DragonMacro Emulator Pages: MuMu Player + ADB background backend */

PAGES.Emulador = () => {
  const emu = S.emulator || { available: false, connected: false, instances: [] };
  const backend = S.state.backend || "pc";
  const onEmu = backend === "emulator";

  const statusChip = h("span", {
    class: "badge " + (emu.connected ? "ok" : emu.available ? "warn" : "bad"),
    text: emu.connected
      ? `Conectado • ${emu.width}×${emu.height}`
      : emu.available
        ? "MuMu detectado"
        : "MuMu não encontrado",
  });

  const modeChip = h("span", {
    class: "badge " + (onEmu ? "ok" : ""),
    text: onEmu ? "Backend: Emulador" : "Backend: Roblox PC",
  });

  const screenBox = h("div", {
    class: "emu-screen",
    style: "width:100%;aspect-ratio:4/3;border-radius:12px;background:#0b0b14;display:flex;align-items:center;justify-content:center;overflow:hidden;border:1px solid rgba(255,255,255,.09)",
  }, h("span", { class: "small muted", text: emu.connected ? "Clique em Capturar para ver a tela" : "Emulador desconectado" }));

  const drawScreen = (dataUrl) => {
    clear(screenBox);
    screenBox.append(h("img", {
      src: dataUrl,
      style: "width:100%;height:100%;object-fit:contain;display:block",
    }));
  };

  const refreshStatus = async () => {
    try {
      const st = await call("emu_status");
      S.emulator = st;
      S.local("emulator", st);
      go("Emulador", false);
    } catch (e) {
      toast(e.message || String(e), "err");
    }
  };

  const instanceSel = selectEl(
    (emu.instances || []).map((i) => [String(i.index), `#${i.index} — ${i.name} (${i.serial || "sem ADB"})${i.running ? " • rodando" : " • parado"}`]),
    String(S.get("emulator.instance_index", 0)),
    async (v) => { await S.set("emulator.instance_index", Number(v)); }
  );

  const connectBtn = btn(
    emu.connected ? "Reconectar" : "Conectar ao MuMu",
    async () => {
      const idx = Number(instanceSel.value || 0);
      const r = await act("emu_connect", { index: idx, force: emu.connected }, (d) =>
        d.connected ? `Emulador conectado em ${d.width}×${d.height}` : (d.last_error || "Falha ao conectar")
      );
      S.emulator = r;
      S.local("emulator", r);
      if (r.state) { S.state = r.state; renderStatus(); }
      go("Emulador", false);
    },
    "primary", "play"
  );

  return h("div", {},
    pageTitle("Emulador Android", "macro em segundo plano sem tomar o mouse", statusChip),
    card(h("span", {}, "MuMu Player via ADB", modeChip),
      h("div", { class: "note", text: "No modo emulador o DragonMacro enxerga a tela por screencap e age por toques ADB. O mouse e o teclado do Windows ficam 100% livres — dá até para minimizar o emulador e usar o PC normalmente." }),
      fieldRow("Instância do MuMu", instanceSel, emu.available ? `${(emu.instances || []).length} instância(s) encontrada(s)` : "Instale o MuMu Player para usar este modo"),
      h("div", { class: "row" },
        connectBtn,
        btn("Desconectar", async () => {
          const r = await act("emu_disconnect", {}, "Emulador desconectado");
          S.emulator = r;
          S.local("emulator", r);
          if (r.state) { S.state = r.state; renderStatus(); }
          go("Emulador", false);
        }, "ghost", "close"),
        btn("Forçar Paisagem", () => act("emu_landscape", {}, (r) => r.ok ? `Paisagem ${r.width}×${r.height}` : r.message), "", "expand"),
        btn("Atualizar", refreshStatus, "ghost", "refresh")
      ),
      emu.last_error ? h("div", { class: "note", style: "color:var(--err)", text: emu.last_error }) : null
    ),

    card("Tela do Emulador",
      h("div", { class: "row" },
        btn("Capturar Tela", async () => {
          try {
            const s = await call("emu_screenshot");
            drawScreen(s.data_url);
            toast(`Capturado ${s.width}×${s.height}`, "ok");
          } catch (e) {
            toast(e.message || String(e), "err");
          }
        }, "primary", "camera"),
        btn("Abrir Roblox", () => act("emu_launch_roblox", {}, "Roblox iniciado no emulador"), "", "play"),
        btn("Fechar Roblox", () => act("emu_close_roblox", {}, "Roblox fechado"), "ghost", "stop"),
        btn("Testar Toque", async () => {
          try {
            await call("emu_tap", { x: 400, y: 300 });
            toast("Toque enviado em 400,300", "ok");
          } catch (e) {
            toast(e.message || String(e), "err");
          }
        }, "ghost", "target")
      ),
      h("div", { style: "margin-top:10px" }, screenBox)
    ),

    card("Modo de Execução",
      h("div", { class: "note", text: "O backend define quem o macro controla. Troque com o macro parado." }),
      h("div", { class: "row" },
        btn("Usar Roblox PC", async () => {
          const st = await act("backend_set", { mode: "pc" }, "Backend: Roblox PC");
          S.state = st;
          renderStatus();
          go("Emulador", false);
        }, onEmu ? "" : "primary", "multi"),
        btn("Usar Emulador", async () => {
          const st = await act("backend_set", { mode: "emulator" }, "Backend: Emulador (ADB)");
          S.state = st;
          renderStatus();
          go("Emulador", false);
        }, onEmu ? "primary" : "", "play"),
        btn("Abrir Menu Popup no Jogo", async () => {
          inAppPopupState.visible = true;
          inAppPopupState.bubble = false;
          renderInAppPopup();
          await act("popup_open", { minimize_main: false }, "Menu Popup aberto! Clique em Minimizar para pausar e jogar.");
        }, "primary", "expand")
      ),
      fToggle("Fixar paisagem ao conectar", "emulator.auto_landscape", "Força 800×600 para casar com as coordenadas do jogo"),
      fToggle("Abrir Roblox ao conectar", "emulator.auto_launch_roblox", "Inicia com.roblox.client automaticamente")
    ),

    card("Diagnóstico do Dispositivo",
      h("div", { class: "kv" },
        h("div", {}, h("span", { class: "k", text: "Gerenciador" }), h("span", { class: "v", text: emu.manager_path || "—" })),
        h("div", {}, h("span", { class: "k", text: "Serial ADB" }), h("span", { class: "v", text: emu.serial || "—" })),
        h("div", {}, h("span", { class: "k", text: "Android" }), h("span", { class: "v", text: emu.android || "—" })),
        h("div", {}, h("span", { class: "k", text: "Modelo" }), h("span", { class: "v", text: emu.model || "—" })),
        h("div", {}, h("span", { class: "k", text: "Resolução" }), h("span", { class: "v", text: emu.width ? `${emu.width}×${emu.height}` : "—" })),
        h("div", {}, h("span", { class: "k", text: "App em foco" }), h("span", { class: "v", text: emu.foreground_package || "—" }))
      )
    )
  );
};

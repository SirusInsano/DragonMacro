/* DragonMacro Play Pages: Início, Multi-Roblox & Modos Anime Adventures */
"use strict";

let selectedSetup = "";

function makeStepper(val, min, max, onStep) {
  let cur = Number(val);
  const lbl = h("span", { text: String(cur) });
  const set = (next) => {
    cur = Math.max(min, Math.min(max, next));
    lbl.textContent = String(cur);
    onStep(cur);
  };
  return h("div", { class: "stepper" },
    h("button", { type: "button", text: "-", onclick: () => set(cur - 1) }),
    lbl,
    h("button", { type: "button", text: "+", onclick: () => set(cur + 1) })
  );
}

PAGES.Inicio = () => {
  const game = activeGameObj();
  const isAA = game.game_id === "anime-adventures";
  const modes = (game.modes && game.modes.length ? game.modes : [{ id: "auto", label: "Farm Automático" }])
    .map((m) => [m.id, m.label]);
  const curMode = S.get("run.mode", "dungeon");
  const entryMode = S.get("run.entry_mode", "play_here");

  const gameOpts = (S.games || []).map((g) => [g.game_id, `${g.name} (${g.place_id})`]);
  const gameSel = selectEl(gameOpts, game.game_id, async (gid) => {
    await act("game_select", { game_id: gid });
    await S.set("active_game", gid);
    S.routes = await call("routes_list", { game_id: gid });
    S.build_orders = await call("bo_list", { game_id: gid });
    renderStatus();
    go("Inicio", false);
  });

  const entryRow = h("div", { class: "row", style: "justify-content:space-between;margin:2px 0" },
    h("div", { class: "entry-seg" },
      h("button", {
        type: "button",
        class: entryMode === "play_here" ? "on" : "",
        text: "Jogar Aqui",
        onclick: async () => { await S.set("run.entry_mode", "play_here"); go("Inicio", false); },
      }),
      h("button", {
        type: "button",
        class: entryMode === "find_match" ? "on" : "",
        text: "Buscar Partida",
        onclick: async () => { await S.set("run.entry_mode", "find_match"); go("Inicio", false); },
      })
    ),
    h("label", { class: "qtog", style: "flex:0 0 auto" },
      toggleEl(!!S.get("run.return_to_lobby", false), (v) => S.set("run.return_to_lobby", v), true),
      h("span", { text: "Voltar ao Lobby" })
    )
  );

  const flagsRow = h("div", { class: "row", style: "justify-content:space-between" },
    h("label", { class: "qtog", style: "flex:0 0 auto" },
      toggleEl(!!S.get("run.loop_enabled", true), (v) => S.set("run.loop_enabled", v), true),
      h("span", { text: "Loop contínuo" })
    ),
    h("label", { class: "qtog", style: "flex:0 0 auto" },
      toggleEl(!!S.get("run.stop_after_defeat", false), (v) => S.set("run.stop_after_defeat", v), true),
      h("span", { text: "Parar após derrota" })
    )
  );

  const slots = S.get("units.slots", []);
  const saveSlot = (idx, patch, rerender = false) => {
    act("save_unit_slot", { slot: idx, data: patch }).then((saved) => {
      slots[idx - 1] = saved;
      S.local("units.slots", slots);
      if (rerender) go("Inicio", false);
    });
  };

  const openSlotConfigModal = (idx, slot) => {
    const nameInp = h("input", { class: "input", style: "width:100%", value: slot.name || `Unidade ${idx}` });
    const maxUpg = Number(slot.target_upgrade ?? 99);
    const upgSel = selectEl(
      [[99, "Upa até o MAX (99)"], ...Array.from({ length: 15 }, (_, k) => [k + 1, `Parar no Nível ${k + 1}`])],
      [99, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15].includes(maxUpg) ? maxUpg : 99,
      () => {}
    );
    const targetSel = selectEl([
      ["first", "Primeiro (First)"],
      ["last", "Último (Last)"],
      ["strongest", "Mais Forte (Strongest)"],
      ["closest", "Mais Perto (Closest)"],
      ["boss", "Boss"],
    ], slot.target_priority || "first", () => {});
    const sellInp = h("input", { class: "input num", type: "number", min: 0, max: 999, value: String(slot.sell_at_wave || 0) });
    let isFarm = !!slot.is_farm;
    let autoAb = !!slot.auto_ability;

    const body = h("div", { style: "display:flex;flex-direction:column;gap:8px" },
      fieldRow("Nome da Unidade", nameInp),
      fieldRow("Limite de Upgrade", upgSel),
      fieldRow("Prioridade de Alvo", targetSel),
      fieldRow("Vender na Wave (0=nunca)", sellInp),
      fieldRow("Unidade de Farm (Yen)", toggleEl(isFarm, (v) => { isFarm = v; })),
      fieldRow("Auto Habilidade no Slot", toggleEl(autoAb, (v) => { autoAb = v; }))
    );
    modal(`Configurar Slot #${idx}`, body, {
      onOk: async () => {
        const saved = await act("save_unit_slot", {
          slot: idx,
          data: {
            name: nameInp.value.trim() || `Unidade ${idx}`,
            target_upgrade: Number(upgSel.value),
            target_priority: targetSel.value,
            sell_at_wave: Math.max(0, Number(sellInp.value) || 0),
            is_farm: isFarm,
            auto_ability: autoAb,
          },
        }, `Slot #${idx} atualizado!`);
        slots[idx - 1] = saved;
        S.local("units.slots", slots);
        go("Inicio", false);
      },
    });
  };

  const unitRows = h("div", { class: "unit-grid" });
  for (let i = 1; i <= 6; i++) {
    const slot = slots[i - 1] || {
      slot: i, enabled: i === 1, name: `Unidade ${i}`,
      priority: i, place_order: i, max_placements: i <= 3 ? 3 : 1,
      target_upgrade: 99, upgrade_immediately: false, is_hill: false, is_buff: false,
    };
    const cardEl = h("div", { class: "slot-card" + (slot.enabled ? " on" : "") });
    const enInp = toggleEl(slot.enabled, (v) => {
      slot.enabled = v;
      cardEl.classList.toggle("on", v);
      saveSlot(i, { enabled: v });
    }, true);
    const gearBtn = h("button", {
      type: "button",
      class: "icon-btn",
      title: `Configurar Slot #${i}`,
      onclick: () => openSlotConfigModal(i, slot),
    }, window.svgIcon("settings", 12));

    const hillBtn = h("span", {
      class: "pill" + (slot.is_hill ? " on" : ""),
      text: "HILL",
      onclick: () => {
        slot.is_hill = !slot.is_hill;
        hillBtn.classList.toggle("on", slot.is_hill);
        saveSlot(i, { is_hill: slot.is_hill });
      },
    });
    const buffBtn = h("span", {
      class: "pill" + (slot.is_buff ? " on" : ""),
      text: "BUFF",
      onclick: () => {
        slot.is_buff = !slot.is_buff;
        buffBtn.classList.toggle("on", slot.is_buff);
        saveSlot(i, { is_buff: slot.is_buff });
      },
    });

    const immRow = h("label", { class: "qtog", style: "font-size:10.5px" },
      toggleEl(!!slot.upgrade_immediately, (v) => {
        slot.upgrade_immediately = v;
        saveSlot(i, { upgrade_immediately: v });
      }, true),
      h("span", { text: "Upg imediato" })
    );

    const tgtUpg = Number(slot.target_upgrade ?? 99);
    const upgLabel = tgtUpg >= 99 ? "Upa até MAX" : `Upa até Nv. ${tgtUpg}`;

    cardEl.append(
      h("div", { class: "slot-head" },
        enInp,
        h("span", { class: "slot-title", title: slot.name || `Slot ${i}`, text: `Slot ${i}` }),
        gearBtn
      ),
      h("div", { class: "slot-pills" }, hillBtn, buffBtn),
      h("div", { class: "step-row" }, h("span", { class: "step-lbl", text: "Qtd" }), makeStepper(slot.max_placements || 1, 1, 10, (v) => { slot.max_placements = v; saveSlot(i, { max_placements: v }); })),
      h("div", { class: "step-row" }, h("span", { class: "step-lbl", text: "Ordem" }), makeStepper(slot.place_order || i, 1, 6, (v) => { slot.place_order = v; saveSlot(i, { place_order: v }); })),
      h("div", { class: "step-row" }, h("span", { class: "step-lbl", text: "Prio Upg" }), makeStepper(slot.priority || i, 1, 6, (v) => { slot.priority = v; saveSlot(i, { priority: v }); })),
      immRow,
      h("div", { class: "slot-sub", text: upgLabel, onclick: () => openSlotConfigModal(i, slot) })
    );
    unitRows.append(cardEl);
  }

  // --- Setup Presets, Code Share & Run Queue ---
  const setupsList = S.setups || [];
  if (!selectedSetup || !setupsList.some((s) => s.name === selectedSetup)) {
    selectedSetup = setupsList.length ? setupsList[0].name : "";
  }
  const setupOpts = setupsList.length
    ? setupsList.map((s) => [s.name, s.name])
    : [["", "Nenhum setup salvo ainda"]];
  const setupSel = selectEl(setupOpts, selectedSetup, (val) => { selectedSetup = val; });
  setupSel.style.flex = "1";
  setupSel.style.minWidth = "120px";

  const applyNewSettings = (settingsObj) => {
    if (!settingsObj) return;
    S.data = settingsObj;
    renderQuick();
    renderStatus();
    go("Inicio", false);
  };

  const openSaveSetupModal = () => {
    const inp = h("input", { class: "input", style: "width:100%", value: selectedSetup || "", placeholder: "Ex: Dungeon Verão 6x" });
    const extra = selectedSetup ? [
      btn("Excluir", async () => {
        const res = await act("setup_delete", { name: selectedSetup }, "Setup removido!");
        S.setups = res.setups || [];
        selectedSetup = "";
        document.querySelector(".backdrop")?.click();
        go("Inicio", false);
      }, "danger sm", "trash")
    ] : [];
    modal("Salvar Setup", h("div", { style: "display:flex;flex-direction:column;gap:8px" },
      h("label", { class: "small muted", text: "Nome do preset de slots, modo e opções:" }),
      inp
    ), {
      extra,
      onOk: async () => {
        const r = await act("setup_save", { name: inp.value }, "Setup salvo!");
        S.setups = r.setups || [];
        selectedSetup = r.saved.name;
        go("Inicio", false);
      },
    });
  };

  const openImportCodeModal = () => {
    const codeInp = h("textarea", { class: "input", placeholder: "Cole aqui o código DSETUP1:..." });
    const saveAsInp = h("input", { class: "input", style: "width:100%", placeholder: "Salvar na lista como (opcional)" });
    modal("Importar Código de Setup", h("div", { style: "display:flex;flex-direction:column;gap:8px" },
      h("label", { class: "small muted", text: "Código compartilhado (DSETUP1:...)" }), codeInp,
      h("label", { class: "small muted", text: "Nome local opcional" }), saveAsInp
    ), {
      onOk: async () => {
        const r = await act("setup_import_code", { code: codeInp.value.trim(), save_as: saveAsInp.value.trim() }, "Setup aplicado!");
        S.setups = r.setups || S.setups;
        if (saveAsInp.value.trim()) selectedSetup = saveAsInp.value.trim();
        applyNewSettings(r.settings);
      },
    });
  };

  const openQueueModal = () => {
    let qEnabled = !!S.get("run.queue_enabled", false);
    let qItems = JSON.parse(JSON.stringify(S.get("run.queue_items", []) || []));
    const listWrap = h("div", { style: "display:flex;flex-direction:column;gap:6px;max-height:200px;overflow:auto" });
    const redrawQ = () => {
      clear(listWrap);
      if (!qItems.length) {
        listWrap.append(h("div", { class: "note", text: "Nenhuma etapa na fila ainda. Adicione modos/mapas abaixo." }));
        return;
      }
      qItems.forEach((it, idx) => {
        listWrap.append(
          h("div", { class: "step-item" },
            h("span", { class: "small", text: `#${idx + 1} ${it.mode} • ${it.map_name} (${it.completed || 0}/${it.runs || 1} runs)` }),
            btn("", () => { qItems.splice(idx, 1); redrawQ(); }, "danger sm", "trash")
          )
        );
      });
    };
    redrawQ();

    const modeAdd = selectEl(modes, curMode, () => {});
    const mapList = (S.routes.length ? S.routes : (S.aa_meta.maps || ["Planet Greenie"])).map((m) => [m, m]);
    const mapAdd = selectEl(mapList, S.get("run.story_map", "Planet Greenie"), () => {});
    const runsAdd = h("input", { class: "input num", type: "number", min: 1, max: 99, value: "3" });

    modal("Fila de Execução (Run Queue)", h("div", { style: "display:flex;flex-direction:column;gap:8px" },
      fieldRow("Ativar troca automática na fila", toggleEl(qEnabled, (v) => { qEnabled = v; })),
      listWrap,
      h("div", { class: "sep" }),
      h("div", { class: "row" }, modeAdd, mapAdd, runsAdd, btn("Adicionar", () => {
        qItems.push({
          label: `${modeAdd.value} • ${mapAdd.value}`,
          mode: modeAdd.value,
          map_name: mapAdd.value,
          runs: Math.max(1, Number(runsAdd.value) || 1),
          completed: 0,
        });
        redrawQ();
      }, "sm primary", "plus"))
    ), {
      wide: true,
      onOk: async () => {
        const res = await act("queue_save", { enabled: qEnabled, items: qItems }, "Fila salva!");
        S.local("run.queue_enabled", res.enabled);
        S.local("run.queue_items", res.items);
        go("Inicio", false);
      },
    });
  };

  const qCount = (S.get("run.queue_items", []) || []).length;
  const setupCard = card("Setup & Fila",
    h("div", { class: "row" },
      h("span", { class: "small muted", style: "font-weight:700", text: "SETUP" }),
      setupSel,
      btn("Carregar", async () => {
        if (!selectedSetup) return toast("Salve um setup antes de carregar.", "err");
        const r = await act("setup_load", { name: selectedSetup }, `Setup '${selectedSetup}' carregado!`);
        applyNewSettings(r.settings);
      }, "sm"),
      btn("Salvar como...", openSaveSetupModal, "sm primary")
    ),
    h("div", { class: "row" },
      btn("Compartilhar", () => act("setup_export_code", { name: selectedSetup }, "Código DSETUP1 copiado!"), "sm", "copy"),
      btn("Colar Código", openImportCodeModal, "sm", "download"),
      btn(`Fila (${qCount})`, openQueueModal, "sm" + (S.get("run.queue_enabled", false) ? " primary" : ""), "layers")
    )
  );

  const logBox = h("div", { class: "output", id: "live-log" });
  const renderLogs = () => {
    const logs = S.state.logs || [];
    logBox.textContent = logs.length
      ? logs.slice(-25).map((l) => `[${l.ts}] (${l.level}) ${l.message}`).join("\n")
      : "Nenhuma atividade registrada ainda. Pressione Iniciar (F2) com o Roblox aberto.";
  };
  renderLogs();
  onPage("log", renderLogs);

  return h("div", {},
    pageTitle("Início", "controle principal de macro e slots"),
    card("Jogo e Modo Ativo",
      fieldRow("Jogo Roblox", gameSel, "Adicione outros jogos na aba Ajustes ou Loja"),
      fSelect("Modo", "run.mode", modes, null, () => go("Inicio", false)),
      entryRow,
      isAA ? fSelect("Mapa / Rota", "run.story_map", (S.routes.length ? S.routes : (S.aa_meta.maps || ["Planet Greenie"])).map((m) => [m, m])) : null,
      isAA && curMode === "story" ? fSelect("Act", "run.story_act", [1, 2, 3, 4, 5, 6].map((n) => [`Act ${n}`, `Act ${n}`])) : null,
      isAA && curMode === "story" ? fSelect("Dificuldade", "run.story_difficulty", [["Normal", "Normal"], ["Nightmare", "Nightmare"]]) : null,
      isAA && curMode === "story" ? fToggle("Próxima fase automática", "run.next_level") : null,
      fNumber("Reiniciar na Wave (0=desligado)", "run.restart_wave", { min: 0, max: 50 }),
      flagsRow
    ),
    card("Slots de Unidades (1–6)", unitRows),
    setupCard,
    card(h("span", {}, "Console ao Vivo", btn("Limpar", () => { S.state.logs = []; renderLogs(); }, "sm ghost")), logBox)
  );
};

PAGES.MultiRoblox = () => {
  const mStatus = S.multi.mutex || {};
  const isOwned = !!mStatus.owned;
  const mutexChip = h("span", {
    class: "badge " + (isOwned ? "ok" : mStatus.state === "CONFLICT" ? "warn" : "bad"),
    text: isOwned ? "Multi-Roblox ATIVO" : (mStatus.state === "CONFLICT" ? "Conflito de Mutex" : "Desativado"),
  });

  const placeInp = h("input", { class: "input", style: "width:150px", value: S.get("multi_roblox.default_place_id", "8304191830"), placeholder: "Place ID" });
  placeInp.onchange = () => S.set("multi_roblox.default_place_id", placeInp.value.trim());

  const privInp = h("input", { class: "input", style: "width:220px", value: S.get("multi_roblox.last_private_server", ""), placeholder: "https://www.roblox.com/share?code=..." });
  privInp.onchange = () => S.set("multi_roblox.last_private_server", privInp.value.trim());

  const accBody = h("tbody");
  const selectedIds = new Set();

  const openAccountModal = (existing = null) => {
    const uInp = h("input", { class: "input", style: "width:100%", value: existing ? existing.username : "", placeholder: "Ex: SirusInsano" });
    const aInp = h("input", { class: "input", style: "width:100%", value: existing ? existing.alias : "", placeholder: "Ex: Conta Principal" });
    const pInp = h("input", { class: "input", style: "width:100%", value: existing ? existing.last_place_id : placeInp.value, placeholder: "8304191830" });
    const dInp = h("input", { class: "input", style: "width:100%", value: existing ? existing.description : "", placeholder: "Anotações opcionais" });
    const cInp = h("input", { class: "input", type: "password", style: "width:100%", placeholder: existing && existing.has_cookie ? "Salvo com DPAPI (vazio = manter)" : "Cookie .ROBLOSECURITY opcional" });

    const body = h("div", { style: "display:flex;flex-direction:column;gap:8px" },
      h("label", { class: "small muted", text: "Usuário Roblox" }), uInp,
      h("label", { class: "small muted", text: "Apelido" }), aInp,
      h("label", { class: "small muted", text: "Place ID padrão" }), pInp,
      h("label", { class: "small muted", text: "Descrição" }), dInp,
      h("label", { class: "small muted", text: "Cookie .ROBLOSECURITY (protegido por Windows DPAPI)" }), cInp
    );
    modal(existing ? "Editar Conta" : "Adicionar Conta Roblox", body, {
      onOk: async () => {
        await call("account_save", {
          id: existing ? existing.id : undefined,
          username: uInp.value,
          alias: aInp.value,
          last_place_id: pInp.value,
          description: dInp.value,
          cookie: cInp.value ? cInp.value : undefined,
        });
        S.accounts = await call("accounts_list");
        drawAccounts();
        toast("Conta salva com segurança!", "ok");
      },
    });
  };

  const drawAccounts = () => {
    clear(accBody);
    const list = S.accounts || [];
    if (!list.length) {
      accBody.append(h("tr", {}, h("td", { colspan: 5, class: "muted", text: "Nenhuma conta cadastrada ainda. Clique em 'Nova Conta'." })));
      return;
    }
    for (const acc of list) {
      const chk = h("input", { type: "checkbox" });
      chk.checked = selectedIds.has(acc.id);
      chk.onchange = () => (chk.checked ? selectedIds.add(acc.id) : selectedIds.delete(acc.id));
      const initials = (acc.alias || acc.username || "R").slice(0, 2).toUpperCase();
      accBody.append(
        h("tr", {},
          h("td", {}, chk),
          h("td", {},
            h("div", { class: "row" },
              h("span", { class: "avatar-dot", text: initials }),
              h("div", {},
                h("div", { text: acc.display_username || acc.username, style: "font-weight:600" }),
                h("div", { class: "small muted", text: acc.alias || acc.description || "Sem apelido" })
              ),
              acc.has_cookie ? h("span", { class: "badge ok", text: "DPAPI" }) : null
            )
          ),
          h("td", { class: "mono", text: acc.last_place_id || "-" }),
          h("td", {},
            h("div", { class: "row" },
              btn("Abrir", () => act("launch_roblox", { account_id: acc.id, place_id: acc.last_place_id || placeInp.value, private_server_link: privInp.value, account_alias: acc.alias || acc.username }, "Instância iniciada"), "sm primary", "play"),
              btn("Navegador", () => act("account_open_browser", { id: acc.id, place_id: acc.last_place_id || placeInp.value }, "Abrindo navegador isolado da conta..."), "sm", "eye"),
              btn("", () => openAccountModal(acc), "sm ghost", "edit"),
              btn("", async () => {
                await act("account_delete", { id: acc.id }, "Conta removida");
                S.accounts = await call("accounts_list");
                drawAccounts();
              }, "sm danger", "trash")
            )
          )
        )
      );
    }
  };
  drawAccounts();

  const instBody = h("tbody");
  const drawInstances = () => {
    clear(instBody);
    const insts = S.multi.instances || [];
    if (!insts.length) {
      instBody.append(h("tr", {}, h("td", { colspan: 3, class: "muted", text: "Nenhuma janela Roblox aberta no momento." })));
      return;
    }
    for (const inst of insts) {
      instBody.append(
        h("tr", {},
          h("td", {}, h("strong", { text: inst.account_label || inst.title }), h("div", { class: "small muted", text: `PID ${inst.pid} • ${inst.client_w}×${inst.client_h}` })),
          h("td", {}, h("span", { class: "badge " + (inst.is_docked ? "ok" : ""), text: inst.is_docked ? "Acoplada" : inst.macro_state })),
          h("td", {},
            h("div", { class: "row" },
              btn("Acoplar", async () => {
                const r = await act("dock_instance", { hwnd: inst.hwnd }, "Janela acoplada");
                if (r && Array.isArray(r.instances)) { S.multi.instances = r.instances; drawInstances(); }
                if (r && r.dock) renderDock(r.dock);
              }, "sm primary", "dock"),
              btn("Focar", () => act("focus_instance", { hwnd: inst.hwnd }), "sm", "eye"),
              btn("Vincular", () => {
                const lblInp = h("input", { class: "input", style: "width:100%", value: inst.account_label || "" });
                modal("Vincular Apelido à Janela", lblInp, {
                  onOk: async () => {
                    await call("bind_instance_account", { hwnd: inst.hwnd, label: lblInp.value });
                    S.multi.instances = await call("instances_refresh");
                    drawInstances();
                  },
                });
              }, "sm ghost", "edit")
            )
          )
        )
      );
    }
  };
  drawInstances();
  onPage("instances", (list) => { S.multi.instances = list; drawInstances(); });
  onPage("accounts_updated", (payload) => {
    if (payload && Array.isArray(payload.accounts)) S.accounts = payload.accounts;
    drawAccounts();
    if (payload && payload.account) {
      toast(`Conta ${payload.account.username} conectada pelo navegador!`, "ok");
    }
  });

  return h("div", {},
    pageTitle("Multi-Roblox", "contas, mutex e múltiplas instâncias"),
    card(h("span", {}, "Controle Multi-Instância", mutexChip),
      h("div", { class: "note", text: mStatus.message || "Ative o bloqueio ROBLOX_singletonMutex antes de abrir várias janelas do Roblox." }),
      h("div", { class: "row" },
        btn(isOwned ? "Desativar Multi-Roblox" : "Ativar Multi-Roblox", async () => {
          const r = await act("multi_toggle", { enabled: !isOwned });
          S.multi = await call("multi_status");
          toast(r.message, r.owned ? "ok" : "err");
          go("MultiRoblox", false);
        }, isOwned ? "danger" : "primary", "lock"),
        btn("Detectar Janelas", async () => {
          S.multi = await call("multi_status");
          drawInstances();
          toast(`${(S.multi.instances || []).length} janela(s) detectadas`);
        }, "", "refresh"),
        btn("Organizar em Grade", () => act("tile_windows", { cols: S.get("multi_roblox.tile_columns", 2) }, (r) => `${r.tiled} janela(s) organizadas`), "", "grid")
      ),
      fToggle("Ocultar nomes de usuário na lista", "multi_roblox.hide_usernames", null, async () => {
        S.accounts = await call("accounts_list");
        drawAccounts();
      })
    ),
    card("Lançador Rápido (Place ID / Servidor Privado)",
      fieldRow("Place ID do Jogo", placeInp),
      fieldRow("Link do Servidor Privado", privInp),
      h("div", { class: "row" },
        btn("Abrir Nova Instância", () => act("launch_roblox", { place_id: placeInp.value, private_server_link: privInp.value }, "Solicitado lançamento do Roblox"), "primary", "play"),
        btn("Abrir Selecionadas", () => {
          if (!selectedIds.size) return toast("Marque ao menos uma conta na lista abaixo.", "err");
          act("launch_multi", { account_ids: [...selectedIds], place_id: placeInp.value, private_server_link: privInp.value }, (r) => `${r.count} conta(s) iniciadas`);
        }, "", "multi")
      )
    ),
    card(
      h("span", {}, "Contas Salvas",
        h("div", { class: "row" },
          btn("Adicionar Conta", () => act("account_login_browser", {}, "Navegador de login Roblox aberto! Entre na sua conta."), "sm primary", "plus"),
          btn("Manual", () => openAccountModal(null), "sm ghost", "edit")
        )
      ),
      h("table", { class: "table" },
        h("thead", {}, h("tr", {}, h("th", { text: "✓" }), h("th", { text: "Conta" }), h("th", { text: "Place ID" }), h("th", { text: "Ações" }))),
        accBody
      )
    ),
    card("Janelas Roblox Abertas",
      h("table", { class: "table" },
        h("thead", {}, h("tr", {}, h("th", { text: "Janela / PID" }), h("th", { text: "Estado" }), h("th", { text: "Controle" }))),
        instBody
      )
    )
  );
};

let aaSubTab = "dungeon";
PAGES.ModosAA = () => {
  const meta = S.aa_meta || {};
  const tabs = [
    ["dungeon", "Dungeon"],
    ["upgrades", "Upgrades & Buffs"],
    ["events", "Mahoraga & Verão"],
    ["drops", "Drops Raros"],
  ];
  const bar = h("div", { class: "seg-tabs" }, tabs.map(([id, lbl]) =>
    h("button", {
      class: "seg-tab" + (aaSubTab === id ? " on" : ""),
      text: lbl,
      onclick: () => { aaSubTab = id; go("ModosAA", false); },
    })
  ));

  const avoidSet = new Set(S.get("anime_adventures.dungeon.avoid_curses", []));
  const cursePills = h("div", { class: "pills" }, (meta.curses || []).map(([id, lbl]) => {
    const p = h("span", {
      class: "pill" + (avoidSet.has(id) ? " on" : ""),
      text: lbl,
      onclick: () => {
        avoidSet.has(id) ? avoidSet.delete(id) : avoidSet.add(id);
        p.classList.toggle("on");
        S.set("anime_adventures.dungeon.avoid_curses", [...avoidSet]);
      },
    });
    return p;
  }));

  const dropSet = new Set(S.get("anime_adventures.drops.alerts", []));
  const dropPills = h("div", { class: "pills" }, (meta.drops || []).map(([id, lbl]) => {
    const p = h("span", {
      class: "pill" + (dropSet.has(id) ? " on" : ""),
      text: lbl,
      onclick: () => {
        dropSet.has(id) ? dropSet.delete(id) : dropSet.add(id);
        p.classList.toggle("on");
        S.set("anime_adventures.drops.alerts", [...dropSet]);
      },
    });
    return p;
  }));

  let content = null;
  if (aaSubTab === "dungeon") {
    content = card("Configurações de Dungeon",
      fToggle("Rejeitar todos os Altares (Shrines)", "anime_adventures.dungeon.deny_shrines"),
      fToggle("Comprar itens na Loja automaticamente", "anime_adventures.dungeon.buy_shop_items"),
      fToggle("Guardar baús para o Boss", "anime_adventures.dungeon.save_chests_for_boss"),
      fNumber("Parar após X derrotas seguidas (0=off)", "anime_adventures.dungeon.stop_after_losses", { min: 0, max: 50 }),
      h("div", { class: "sep" }),
      h("div", { class: "small muted", text: "Maldições para evitar ao escolher salas:" }),
      cursePills
    );
  } else if (aaSubTab === "upgrades") {
    content = card("Upgrades & Buff Stagger",
      fToggle("Melhorar unidades igualmente (Upgrade Evenly)", "units.upgrade_evenly"),
      fToggle("Respeitar prioridade dos slots", "units.priority_upgrade"),
      fToggle("Uma unidade por vez", "units.one_at_a_time"),
      fToggle("Rechecar posicionamentos", "units.recheck_placements"),
      fToggle("Auto habilidade global", "units.auto_ability"),
      fToggle("Auto Challenge periódico", "anime_adventures.challenge.enabled"),
      fNumber("Challenge a cada X min", "anime_adventures.challenge.every_min", { min: 5, max: 180 }),
      fNumber("Intervalo do Buff Stagger (s)", "units.buff_gap_s", { min: 5, max: 120 }),
      fNumber("Delay de espera de Yen (ms)", "units.money_wait_ms", { min: 100, max: 5000 })
    );
  } else if (aaSubTab === "events") {
    content = card("Mahoraga, Cartas de Verão & Party",
      fToggle("Adaptações automáticas do Mahoraga", "anime_adventures.adaptations.enabled"),
      fToggle("Substituir Shadow Sorcerer quando cheio", "anime_adventures.adaptations.replace_shadow"),
      fToggle("Prioridade automática de Cartas (Verão)", "anime_adventures.cards.enabled"),
      fToggle("Seguir líder da Party automaticamente", "anime_adventures.party.follow")
    );
  } else {
    content = card("Alertas de Drops Raros",
      h("div", { class: "note", text: "Dispara alerta imediato + screenshot para DragonTalk, Discord, Telegram e WhatsApp quando qualquer drop abaixo for detectado." }),
      dropPills
    );
  }

  return h("div", {},
    pageTitle("Modos Anime Adventures", "regras avançadas nativas"),
    bar,
    content
  );
};

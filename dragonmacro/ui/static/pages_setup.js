/* DragonMacro Setup Pages: Rotas & Gravador, Posicionamento, Build Orders & Loja DragonHub */
"use strict";

function formatStepHuman(s, idx) {
  if (s.type === "key_down") return `${idx + 1}. Segurar tecla [${String(s.key || "").toUpperCase()}]`;
  if (s.type === "key_up") return `${idx + 1}. Soltar tecla [${String(s.key || "").toUpperCase()}]`;
  if (s.type === "tap") return `${idx + 1}. Pressionar [${String(s.key || "").toUpperCase()}]`;
  if (s.type === "wait") return `${idx + 1}. Aguardar ${s.ms} ms`;
  if (s.type === "click") return `${idx + 1}. Clicar (${s.x}, ${s.y}) [${s.button || "left"}]`;
  return `${idx + 1}. ${s.type}`;
}

PAGES.Rotas = () => {
  const gid = S.get("active_game", "anime-adventures");
  let currentMap = S.routes[0] || "Planet Greenie";
  let steps = [];
  let recording = !!S.state.recording;

  const mapInput = h("input", { class: "input", value: currentMap, placeholder: "Nome do mapa / rota" });
  const listSel = selectEl((S.routes.length ? S.routes : ["Planet Greenie"]).map((r) => [r, r]), currentMap, async (val) => {
    currentMap = val;
    mapInput.value = val;
    await loadRoute();
  });

  const stepList = h("div", { style: "display:flex;flex-direction:column;gap:5px;max-height:220px;overflow:auto" });
  const renderSteps = () => {
    clear(stepList);
    if (!steps.length) {
      stepList.append(h("div", { class: "muted small", text: "Rota vazia. Clique em 'Gravar Rota' para capturar teclas e cliques no Roblox." }));
      return;
    }
    steps.forEach((s, idx) => {
      stepList.append(
        h("div", { class: "step-item" },
          h("span", { class: "mono", text: formatStepHuman(s, idx) }),
          btn("", () => { steps.splice(idx, 1); renderSteps(); }, "sm ghost", "trash")
        )
      );
    });
  };

  const loadRoute = async () => {
    const r = await call("route_load", { game_id: gid, map_name: mapInput.value || currentMap });
    steps = r.steps || [];
    renderSteps();
  };
  loadRoute().catch(renderSteps);

  onPage("route_recorded", (d) => {
    steps = d.steps || [];
    recording = false;
    renderSteps();
    toast(`Gravação concluída (${steps.length} passos)!`, "ok");
  });

  const recClicksChk = toggleEl(true, () => {});
  const recBtn = btn(recording ? "Parar Gravação (G)" : "Gravar Rota", async () => {
    if (!recording) {
      const inp = recClicksChk.querySelector("input");
      await act("route_record_start", { record_clicks: !!(inp && inp.checked) });
      recording = true;
      recBtn.textContent = "Parar Gravação (G)";
      toast("Gravando! Caminhe no Roblox e pressione G ou Esc para finalizar.", "ok");
    } else {
      const r = await act("route_record_stop");
      steps = r.steps || [];
      recording = false;
      recBtn.textContent = "Gravar Rota";
      renderSteps();
    }
  }, "primary", "play");

  return h("div", {},
    pageTitle("Rotas & Gravador", "movimentação e cliques por mapa"),
    card("Gravador e Controles",
      fieldRow("Rotas salvas", listSel),
      fieldRow("Nome da rota", mapInput),
      fieldRow("Capturar cliques do mouse", recClicksChk),
      h("div", { class: "row" },
        recBtn,
        btn("Testar", () => act("route_play", { steps }, "Executando rota..."), "", "play"),
        btn("Parar", () => act("route_stop"), "ghost", "stop"),
        btn("Compactar", async () => {
          const r = await call("route_compact", { steps });
          steps = r.steps || [];
          renderSteps();
          toast("Esperas compactadas!", "ok");
        }, "", "refresh"),
        btn("Salvar", async () => {
          await act("route_save", { game_id: gid, map_name: mapInput.value, steps }, "Rota salva!");
          S.routes = await call("routes_list", { game_id: gid });
        }, "primary", "check"),
        btn("Excluir", async () => {
          await act("route_delete", { game_id: gid, map_name: mapInput.value }, "Rota excluída");
          S.routes = await call("routes_list", { game_id: gid });
          go("Rotas", false);
        }, "danger sm", "trash")
      )
    ),
    card(h("span", {}, "Sequência da Rota", h("span", { class: "badge", text: `${steps.length} passos` })), stepList),
    card("Pacote Declarativo Anime Adventures (ZIP)",
      h("div", { class: "note", text: `Rotas atualmente instaladas neste jogo: ${S.routes.length}. Você pode reimportar as 34 rotas padrão, 254 padrões FindText e ícones a qualquer momento.` }),
      btn("Importar Ativos do Pacote ZIP", async () => {
        const res = await act("import_nitmas_assets", {});
        S.routes = await call("routes_list", { game_id: "anime-adventures" });
        toast(`Importado: ${res.routes_imported} rotas, ${res.patterns_imported} padrões!`, "ok");
        go("Rotas", false);
      }, "primary", "download")
    )
  );
};

PAGES.Posicionamento = () => {
  const gid = S.get("active_game", "anime-adventures");
  let profile = "Padrão";
  let spots = [];
  let overlayOn = false;

  const profInp = h("input", { class: "input", value: profile });
  const shapeSel = selectEl([["grid", "Grade"], ["circle", "Círculo"], ["spiral", "Espiral"], ["line", "Linha"], ["diamond", "Losango"]], "grid", () => {});
  const slotSel = selectEl([1, 2, 3, 4, 5, 6].map((n) => [n, `Unidade #${n}`]), "1", () => {});
  const kindSel = selectEl([["ground", "Chão (Ground)"], ["hill", "Alto (Hill)"]], "ground", () => {});
  const countInp = h("input", { class: "input num", type: "number", min: 1, max: 20, value: "6" });
  const cxInp = h("input", { class: "input num", type: "number", min: 20, max: 780, value: "400" });
  const cyInp = h("input", { class: "input num", type: "number", min: 20, max: 580, value: "300" });

  const tblBody = h("tbody");
  const drawSpots = () => {
    clear(tblBody);
    if (!spots.length) {
      tblBody.append(h("tr", {}, h("td", { colspan: 5, class: "muted", text: "Nenhum ponto definido. Gere um padrão abaixo." })));
      return;
    }
    spots.forEach((sp, idx) => {
      tblBody.append(
        h("tr", {},
          h("td", { text: `#${idx + 1}` }),
          h("td", { class: "mono", text: `${sp.x}, ${sp.y}` }),
          h("td", { text: `Slot ${sp.unit_slot}` }),
          h("td", {}, h("span", { class: "badge " + (sp.kind === "hill" ? "warn" : ""), text: sp.kind === "hill" ? "Hill" : "Ground" })),
          h("td", {}, btn("", () => { spots.splice(idx, 1); drawSpots(); if (overlayOn) call("overlay_toggle", { visible: true, spots }); }, "sm danger", "trash"))
        )
      );
    });
  };

  call("spots_load", { game_id: gid, profile }).then((r) => {
    spots = r.spots || [];
    drawSpots();
  }).catch(drawSpots);

  const overlayBtn = btn("Mostrar Overlay no Roblox", async () => {
    overlayOn = !overlayOn;
    const res = await call("overlay_toggle", { visible: overlayOn, spots });
    overlayOn = !!res.visible;
    overlayBtn.textContent = overlayOn ? "Ocultar Overlay no Roblox" : "Mostrar Overlay no Roblox";
  }, "", "eye");

  return h("div", {},
    pageTitle("Posicionamento", "overlay transparente e padrões 800×599"),
    card("Perfil de Pontos",
      fieldRow("Nome do perfil", profInp),
      h("div", { class: "row" },
        overlayBtn,
        btn("Salvar Perfil", async () => {
          await act("spots_save", { game_id: gid, profile: profInp.value, spots }, "Pontos salvos!");
          S.placements = (await call("spots_load", { game_id: gid, profile: profInp.value })).profiles || [];
        }, "primary", "check")
      )
    ),
    card("Gerador de Padrões",
      fieldRow("Formato", shapeSel),
      fieldRow("Unidade & Terreno", h("div", { class: "row" }, slotSel, kindSel)),
      fieldRow("Qtd / Centro X / Centro Y", h("div", { class: "row" }, countInp, cxInp, cyInp)),
      btn("Gerar Pontos", async () => {
        const res = await act("pattern_generate", {
          shape: shapeSel.value,
          unit_slot: Number(slotSel.value),
          kind: kindSel.value,
          count: Number(countInp.value) || 6,
          center_x: Number(cxInp.value) || 400,
          center_y: Number(cyInp.value) || 300,
        }, "Padrão gerado!");
        spots = spots.concat(res.spots || []);
        drawSpots();
        if (overlayOn) call("overlay_toggle", { visible: true, spots });
      }, "primary", "target")
    ),
    card(h("span", {}, "Coordenadas Salvas", btn("Limpar", () => { spots = []; drawSpots(); if (overlayOn) call("overlay_toggle", { visible: true, spots }); }, "sm ghost")),
      h("table", { class: "table" },
        h("thead", {}, h("tr", {}, h("th", { text: "#" }), h("th", { text: "X, Y" }), h("th", { text: "Slot" }), h("th", { text: "Tipo" }), h("th", { text: "" }))),
        tblBody
      )
    )
  );
};

PAGES.BuildOrders = () => {
  const gid = S.get("active_game", "anime-adventures");
  let boName = S.build_orders[0] || "Padrão";
  let steps = [];

  const nameInp = h("input", { class: "input", value: boName });
  const typeSel = selectEl([
    ["place", "Colocar Unidade (place)"],
    ["upgrade", "Melhorar Unidade (upgrade)"],
    ["upgrade_all", "Melhorar Todas do Slot"],
    ["ability", "Ativar Habilidade (ability)"],
    ["sell", "Vender Unidade (sell)"],
    ["wait", "Aguardar ms (wait)"],
    ["key", "Pressionar Tecla (key)"],
    ["click", "Clicar em X,Y (click)"],
  ], "place", () => {});
  const slotInp = h("input", { class: "input num", type: "number", min: 1, max: 6, value: "1" });
  const argInp = h("input", { class: "input", value: "1", placeholder: "spot / ms / tecla", style: "width:130px" });

  const body = h("tbody");
  const draw = () => {
    clear(body);
    if (!steps.length) {
      body.append(h("tr", {}, h("td", { colspan: 4, class: "muted", text: "Nenhum passo na Build Order ainda." })));
      return;
    }
    steps.forEach((st, idx) => {
      body.append(
        h("tr", {},
          h("td", { text: String(idx + 1) }),
          h("td", {}, h("span", { class: "badge", text: st.type })),
          h("td", { class: "mono", text: JSON.stringify(st) }),
          h("td", {}, btn("", () => { steps.splice(idx, 1); draw(); }, "sm danger", "trash"))
        )
      );
    });
  };

  call("bo_load", { game_id: gid, name: boName }).then((r) => { steps = r.steps || []; draw(); }).catch(draw);

  return h("div", {},
    pageTitle("Build Orders", "ordem exata de colocação e upgrades"),
    card("Perfil da Build Order",
      fieldRow("Nome", nameInp),
      h("div", { class: "row" },
        btn("Carregar", async () => {
          const r = await act("bo_load", { game_id: gid, name: nameInp.value });
          steps = r.steps || [];
          draw();
        }, "", "refresh"),
        btn("Salvar Build Order", async () => {
          await act("bo_save", { game_id: gid, name: nameInp.value, steps }, "Build Order salva!");
          S.build_orders = await call("bo_list", { game_id: gid });
        }, "primary", "check")
      )
    ),
    card("Adicionar Ação",
      fieldRow("Ação", typeSel),
      fieldRow("Slot (1-6) / Parâmetro", h("div", { class: "row" }, slotInp, argInp)),
      btn("Adicionar Passo", () => {
        const t = typeSel.value;
        const slot = Number(slotInp.value) || 1;
        const raw = argInp.value.trim();
        let item = { type: t };
        if (t === "place") item = { type: "place", slot, spot_index: Number(raw) || 1 };
        else if (t === "upgrade") item = { type: "upgrade", slot, mode: raw === "max" ? "max" : "steps", value: Number(raw) || 1 };
        else if (t === "upgrade_all" || t === "sell" || t === "ability") item = { type: t, slot, spot_index: Number(raw) || 1 };
        else if (t === "wait") item = { type: "wait", ms: Number(raw) || 1000 };
        else if (t === "key") item = { type: "key", key: raw || "e" };
        else if (t === "click") {
          const [cx, cy] = raw.split(",").map((x) => Number(x.trim()) || 400);
          item = { type: "click", x: cx, y: cy || 300 };
        }
        steps.push(item);
        draw();
      }, "primary", "plus")
    ),
    card("Passos Configurados",
      h("table", { class: "table" },
        h("thead", {}, h("tr", {}, h("th", { text: "#" }), h("th", { text: "Ação" }), h("th", { text: "Parâmetros" }), h("th", { text: "" }))),
        body
      )
    )
  );
};

PAGES.Loja = () => {
  const searchInp = h("input", { class: "input", style: "flex:1;min-width:120px", placeholder: "Buscar rota ou Place ID..." });
  const gameFilter = selectEl(
    [["all", "Todos os jogos"], ...(S.games || []).map((g) => [g.game_id, `${g.name}`])],
    "all",
    () => refreshList()
  );
  let activeCat = "all";
  const catPills = h("div", { class: "pills" },
    [["all", "Todos"], ["full_pack", "Pack Completo"], ["route", "Rotas"], ["build_order", "Builds"], ["macro", "Macros"]].map(([id, lbl]) => {
      const p = h("span", {
        class: "pill" + (activeCat === id ? " on" : ""),
        text: lbl,
        onclick: () => {
          activeCat = id;
          catPills.querySelectorAll(".pill").forEach((x, i) => x.classList.toggle("on", i === ["all", "full_pack", "route", "build_order", "macro"].indexOf(id)));
          refreshList();
        },
      });
      return p;
    })
  );

  const listBox = h("div", { style: "display:flex;flex-direction:column;gap:8px" });
  const renderItems = (items) => {
    clear(listBox);
    if (!items.length) {
      listBox.append(h("div", { class: "muted", text: "Nenhum pack encontrado com este filtro." }));
      return;
    }
    for (const it of items) {
      listBox.append(
        h("div", { class: "sub-card" },
          h("div", { class: "row", style: "justify-content:space-between" },
            h("strong", { text: it.title, style: "font-size:13.5px" }),
            h("span", { class: "badge ok" }, window.svgIcon("shield", 11), h("span", { text: `Verificado • ${it.game_name}` }))
          ),
          h("div", { class: "small muted", text: it.summary || "Pack declarativo comunitário" }),
          h("div", { class: "row small muted" },
            h("span", { class: "badge", text: `Place ${it.place_id}` }),
            h("span", { text: `Autor: ${it.author}` }),
            h("span", { text: `${it.routes_count} rota(s) • ${it.build_orders_count} build(s)` }),
            h("span", { text: `${it.downloads} downloads` })
          ),
          h("div", { class: "row" },
            btn("Instalar no Jogo", async () => {
              const r = await act("market_install", { item_id: it.id });
              toast(`Instalado em ${r.game_name}!`, "ok");
              refreshList();
            }, "sm primary", "download"),
            btn("Copiar Código DRAGON-", async () => {
              const r = await act("market_share_code", { item_id: it.id });
              await call("copy_text", { text: r.code });
              toast("Código DRAGON- copiado! Cole no DragonTalk, Discord ou Zap.", "ok");
            }, "sm", "copy"),
            btn("Exportar .dmacro", async () => {
              const r = await act("market_export_file", { item_id: it.id });
              toast(`Salvo em ${r.path}`, "ok");
            }, "sm ghost", "upload")
          )
        )
      );
    }
  };

  const refreshList = async () => {
    const items = await call("market_list", {
      game_id: gameFilter.value,
      category: activeCat,
      query: searchInp.value,
    });
    S.marketplace = items;
    renderItems(items);
  };
  searchInp.addEventListener("input", () => refreshList());
  renderItems(S.marketplace || []);

  const openPublishModal = () => {
    const game = activeGameObj();
    const tInp = h("input", { class: "input", style: "width:100%", placeholder: `Ex: Rota + Build ${game.name}` });
    const dInp = h("input", { class: "input", style: "width:100%", placeholder: "Descrição rápida do pack" });
    const aInp = h("input", { class: "input", style: "width:100%", value: S.get("marketplace.author_name", "SirusInsano") });
    const routeSel = selectEl([["", "(nenhuma)"], ...(S.routes || []).map((r) => [r, r])], S.routes[0] || "", () => {});
    const boSel = selectEl([["", "(nenhuma)"], ...(S.build_orders || []).map((b) => [b, b])], "", () => {});
    const catSel = selectEl([["full_pack", "Pack Completo"], ["route", "Somente Rota"], ["build_order", "Build Order"]], "full_pack", () => {});

    const body = h("div", { style: "display:flex;flex-direction:column;gap:8px" },
      h("div", { class: "note", text: `Será publicado para ${game.name} (Place ${game.place_id}) sem segredos, cookies ou webhooks.` }),
      h("label", { class: "small muted", text: "Título do Pack" }), tInp,
      h("label", { class: "small muted", text: "Descrição" }), dInp,
      h("label", { class: "small muted", text: "Autor" }), aInp,
      h("label", { class: "small muted", text: "Categoria" }), catSel,
      h("label", { class: "small muted", text: "Rota" }), routeSel,
      h("label", { class: "small muted", text: "Build Order" }), boSel
    );
    modal("Publicar na Loja DragonHub", body, {
      ok: "Publicar Pack",
      onOk: async () => {
        await call("market_publish", {
          game_id: game.game_id,
          title: tInp.value,
          summary: dInp.value,
          author: aInp.value,
          category: catSel.value,
          route_names: routeSel.value ? [routeSel.value] : [],
          build_order_names: boSel.value ? [boSel.value] : [],
          placement_names: S.placements.length ? [S.placements[0]] : [],
        });
        toast("Pack publicado com validação de segurança!", "ok");
        await refreshList();
      },
    });
  };

  const codeInp = h("input", { class: "input", style: "flex:1;min-width:170px", placeholder: "Cole um código DRAGON-..." });

  return h("div", {},
    pageTitle("Loja DragonHub", "compartilhe e baixe rotas por jogo", btn("Publicar Gravação", openPublishModal, "sm primary", "plus")),
    card("Buscar & Filtrar",
      h("div", { class: "row" }, searchInp, gameFilter, btn("", refreshList, "sm", "refresh")),
      catPills,
      h("div", { class: "sep" }),
      h("div", { class: "row" },
        codeInp,
        btn("Importar Código", async () => {
          await act("market_import_code", { code: codeInp.value }, "Pack importado!");
          codeInp.value = "";
          refreshList();
        }, "sm", "download")
      ),
      fText("Servidor DragonHub (opcional)", "marketplace.remote_url", "http://127.0.0.1:8795")
    ),
    card("Catálogo da Comunidade", listBox)
  );
};

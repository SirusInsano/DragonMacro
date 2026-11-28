/* DragonMacro App Pages: Hooks (DragonTalk/Discord/Telegram/WhatsApp), Visão & Ajustes */
"use strict";

let notifyTab = "dragontalk";
let lastTestOutput = "Pronto para testar envios. Resultados aparecem aqui.";

function openGuideModal(title, steps) {
  const list = h("div", { style: "display:flex;flex-direction:column;gap:8px" },
    steps.map((txt, idx) =>
      h("div", { class: "step-item" },
        h("span", { class: "badge", text: `Passo ${idx + 1}` }),
        h("span", { style: "flex:1;font-size:12.5px", text: txt })
      )
    )
  );
  modal(title, list, { ok: "Entendi", cancel: null });
}

PAGES.Notificacoes = () => {
  const dtOn = !!S.get("notifications.dragontalk.enabled", false);
  const dcOn = !!S.get("notifications.discord.enabled", false);
  const tgOn = !!S.get("notifications.telegram.enabled", false);
  const waOn = !!S.get("notifications.whatsapp.enabled", false);

  const tabItems = [
    ["dragontalk", "DragonTalk", dtOn, h("img", { class: "brand-mini", src: "assets/dragontalk.png", alt: "" })],
    ["discord", "Discord", dcOn, window.svgIcon("discord", 13)],
    ["telegram", "Telegram", tgOn, window.svgIcon("telegram", 13)],
    ["whatsapp", "WhatsApp", waOn, window.svgIcon("whatsapp", 13)],
    ["regras", "Regras", true, window.svgIcon("bell", 13)],
  ];

  const tabBar = h("div", { class: "seg-tabs" }, tabItems.map(([id, lbl, active, icon]) =>
    h("button", {
      class: "seg-tab" + (notifyTab === id ? " on" : ""),
      onclick: () => { notifyTab = id; go("Notificacoes", false); },
    }, icon, h("span", { text: lbl }), id !== "regras" ? h("span", { class: "led" + (active ? " ok" : "") }) : null)
  ));

  const testOut = h("div", { class: "output", text: lastTestOutput });
  const runTest = async (ch) => {
    lastTestOutput = "Enviando notificação de teste...";
    testOut.textContent = lastTestOutput;
    try {
      const r = await call("notify_test", ch ? { channel: ch } : {});
      const firstErr = Object.values(r.results || {}).map((x) => x && x.error).find(Boolean) || "";
      if (r.ok) {
        lastTestOutput = `Enviado com sucesso!\n\n${JSON.stringify(r, null, 2)}`;
        testOut.textContent = lastTestOutput;
        toast("Notificação enviada com sucesso!", "ok");
      } else {
        lastTestOutput = `Falha: ${firstErr || "Verifique as configurações"}\n\n${JSON.stringify(r, null, 2)}`;
        testOut.textContent = lastTestOutput;
        toast(firstErr || "Falha ao enviar", "err");
      }
    } catch (e) {
      lastTestOutput = `Falha: ${e.message || String(e)}`;
      testOut.textContent = lastTestOutput;
      toast(e.message || String(e), "err");
    }
  };

  const pasteSecret = async (kind, okLabel) => {
    const r = await act("clipboard_extract", { kind }, okLabel);
    if (r && r.secret_key) S.secrets[r.secret_key] = r.masked;
    if (kind === "discord_webhook") S.local("notifications.discord.enabled", true);
    if (kind === "telegram_token") {
      S.local("notifications.telegram.enabled", true);
      if (r.username) S.local("notifications.telegram.bot_username", r.username);
    }
    if (kind === "callmebot_key") S.local("notifications.whatsapp.enabled", true);
    if (kind === "dragontalk_webhook") S.local("notifications.dragontalk.enabled", true);
    go("Notificacoes", false);
    return r;
  };

  let bodyCard = null;
  if (notifyTab === "dragontalk") {
    const dtMode = S.get("notifications.dragontalk.mode", "central_pairing");
    const dtBase = S.get("notifications.dragontalk.base_url", "https://omniroute-f780c9fa.tail6b7e5a.ts.net:8443");
    const dtBot = S.get("notifications.dragontalk.bot_username", "Dragon_Alertas");
    const dtPrefix = S.get("notifications.dragontalk.command_prefix", "Dragon");
    const dtCode = S.get("notifications.dragontalk.pairing_code", "");
    const dtStatus = String(S.get("notifications.dragontalk.paired_status", "not_paired") || "not_paired").toLowerCase();
    const isLinked = dtStatus === "linked" || dtStatus === "paired" || dtStatus === "connected" || dtStatus === "active";
    const fullCmd = dtCode ? `${dtPrefix} ${dtCode}` : "";

    onPage("dragontalk_paired", () => {
      S.local("notifications.dragontalk.paired_status", "linked");
      toast("DragonTalk conectado automaticamente!", "ok");
      go("Notificacoes", false);
    });

    if (dtMode === "central_pairing" && dtStatus === "waiting") {
      let busyPoll = false;
      const pollId = setInterval(async () => {
        if (busyPoll || currentTab !== "Notificacoes" || notifyTab !== "dragontalk") return;
        busyPoll = true;
        try {
          const r = await call("dragontalk_pair_status", {});
          if (r && r.paired) {
            clearInterval(pollId);
            S.local("notifications.dragontalk.paired_status", "linked");
            toast("DragonTalk conectado automaticamente!", "ok");
            go("Notificacoes", false);
          }
        } catch (e) { /* polling silencioso em segundo plano */ }
        finally { busyPoll = false; }
      }, 4000);
      pageOff.push(() => clearInterval(pollId));
    }

    const pairStatusBadge = isLinked
      ? h("span", { class: "badge ok", text: "Conectado" })
      : dtStatus === "waiting" && dtCode
        ? h("span", { class: "badge warn", text: "Aguardando confirmação" })
        : h("span", { class: "badge", text: "Não vinculado" });

    const pairBox = h("div", { class: "sub-card" },
      h("div", { class: "row", style: "justify-content:space-between" },
        h("strong", { style: "font-size:12px", text: "Vínculo deste PC com o DragonTalk" }),
        pairStatusBadge
      ),
      isLinked
        ? h("div", { style: "display:flex;flex-direction:column;gap:6px" },
            h("div", { class: "small muted", text: `Este PC está vinculado ao DragonTalk (@${dtBot}) e pronto para enviar alertas e prints.` }),
            h("div", { class: "row" },
              btn("Abrir DM do Bot", () => act("dragontalk_open_dm_window", {}), "sm", "external")
            )
          )
        : dtStatus === "waiting" && dtCode
          ? h("div", { style: "display:flex;flex-direction:column;gap:6px" },
              h("div", { class: "small muted", text: `Envie este comando na conversa privada com @${dtBot} no DragonTalk:` }),
              h("div", { class: "note mono", style: "font-weight:600;color:var(--accent-hi)", text: fullCmd }),
              h("div", { class: "row" },
                btn("Copiar Comando", () => act("copy_text", { text: fullCmd }, "Comando copiado!"), "sm", "clipboard"),
                btn("Abrir Conversa do Bot", () => act("dragontalk_open_dm_window", {}), "sm primary", "external")
              )
            )
          : h("div", { class: "small muted", text: `Clique em 'Conectar em 1 Clique' acima para abrir a conversa de @${dtBot} já com o código preenchido.` })
    );
    const discoverBox = h("div", { class: "row" });

    const assistDT = h("div", { class: "assist-box" },
      h("div", { class: "assist-head" },
        h("span", { class: "row" }, window.svgIcon("sparkles", 13), h("span", { text: "Assistente Rápido DragonTalk" })),
        btn("Como Pegar?", () => openGuideModal("Como conectar no DragonTalk", [
          `Modo 1 (Pareamento Fácil - Recomendado): clique em 'Conectar em 1 Clique'. Uma janela integrada do DragonTalk abre direto na conversa de @${dtBot} com o código preenchido.`,
          "Na janela aberta, entre na sua conta (se ainda não estiver logado) e clique em 'Enviar Código e Vincular'. O DragonMacro confirma o vínculo sozinho!",
          "Dica: o nome do bot (@usuário) e o prefixo do comando podem ser ajustados abaixo quando você renomear na Central.",
        ]), "sm ghost", "help")
      ),
      h("div", { class: "row" },
        btn("Conectar em 1 Clique", async () => {
          await S.set("notifications.dragontalk.enabled", true);
          await S.set("notifications.dragontalk.mode", "central_pairing");
          const r = await act("dragontalk_connect_wizard", {});
          S.local("notifications.dragontalk.enabled", true);
          S.local("notifications.dragontalk.mode", "central_pairing");
          if (r && r.code) S.local("notifications.dragontalk.pairing_code", r.code);
          S.local("notifications.dragontalk.paired_status", "waiting");
          toast(`Janela do DragonTalk aberta na DM de @${(r && r.bot_username) || dtBot}!`, "ok");
          go("Notificacoes", false);
        }, "sm primary", "sparkles"),
        btn("Abrir DragonTalk", () => act("open_external_url", { url: dtBase }), "sm", "external"),
        dtMode === "webhook" ? btn("Colar Webhook do Ctrl+C", () => pasteSecret("dragontalk_webhook", "Webhook DragonTalk salvo!"), "sm", "clipboard") : null,
        dtMode === "direct_api" ? btn("Listar Servidores e Canais", async () => {
          const res = await act("dragontalk_discover", {}, "Canais carregados!");
          clear(discoverBox);
          for (const srv of (res.servers || [])) {
            for (const ch of (srv.channels || [])) {
              discoverBox.append(
                btn(`${srv.name} / #${ch.name}`, async () => {
                  await S.set("notifications.dragontalk.delivery_target", "channel");
                  await S.set("notifications.dragontalk.server_name", srv.name);
                  await S.set("notifications.dragontalk.channel_name", ch.name);
                  toast(`Selecionado ${srv.name} #${ch.name}!`, "ok");
                  go("Notificacoes", false);
                }, "sm", "check")
              );
            }
          }
          for (const dm of (res.dms || [])) {
            discoverBox.append(
              btn(`DM: ${dm.username}`, async () => {
                await S.set("notifications.dragontalk.delivery_target", "dm");
                await S.set("notifications.dragontalk.dm_conversation_id", dm.id);
                toast(`DM com ${dm.username} selecionada!`, "ok");
                go("Notificacoes", false);
              }, "sm ghost", "check")
            );
          }
        }, "sm", "scan") : null
      )
    );

    bodyCard = card(
      h("span", { class: "row" }, h("img", { class: "brand-mini", src: "assets/dragontalk.png", alt: "" }), h("span", { text: "DragonTalk • Canal Principal" })),
      assistDT,
      fToggle("Ativar envios no DragonTalk", "notifications.dragontalk.enabled", null, () => go("Notificacoes", false)),
      fSelect("Modo de conexão", "notifications.dragontalk.mode", [
        ["central_pairing", "1. Pareamento Fácil (Recomendado)"],
        ["webhook", "2. Webhook Direto (URL)"],
        ["direct_api", "3. API Direta (Canal ou DM oficial)"],
      ], null, () => go("Notificacoes", false)),
      dtMode === "webhook" ? secretRow("URL do Webhook DragonTalk", "dragontalk_webhook_url", "https://.../api/webhooks/...") : null,
      dtMode === "central_pairing" ? h("div", { style: "display:flex;flex-direction:column;gap:8px" },
        fText("URL da Central Rede Dragon", "notifications.dragontalk.central_url", "https://.../nitmas"),
        fText("Bot no DragonTalk (@usuário)", "notifications.dragontalk.bot_username", "Dragon_Alertas"),
        fText("Prefixo do comando na Central", "notifications.dragontalk.command_prefix", "Dragon"),
        pairBox,
        h("div", { class: "row" },
          btn("Gerar Código RD-", async () => {
            const r = await act("dragontalk_pair_start", { copy: true });
            if (r && r.code) S.local("notifications.dragontalk.pairing_code", r.code);
            S.local("notifications.dragontalk.paired_status", "waiting");
            toast("Código gerado e copiado!", "ok");
            go("Notificacoes", false);
          }, "primary sm", "plus"),
          btn("Checar Status", async () => {
            const r = await act("dragontalk_pair_status", {});
            const nextStatus = r.paired ? "linked" : (r.status || "waiting");
            S.local("notifications.dragontalk.paired_status", nextStatus);
            toast(
              r.paired ? "Conectado ao DragonTalk!" : "Ainda aguardando envio do código na DM do bot.",
              r.paired ? "ok" : ""
            );
            go("Notificacoes", false);
          }, "sm", "refresh"),
          btn("Desvincular", async () => {
            await act("dragontalk_pair_revoke", {}, "Dispositivo desvinculado");
            S.local("notifications.dragontalk.pairing_code", "");
            S.local("notifications.dragontalk.paired_status", "not_paired");
            go("Notificacoes", false);
          }, "danger sm", "trash")
        )
      ) : null,
      dtMode === "direct_api" ? h("div", { style: "display:flex;flex-direction:column;gap:8px" },
        fText("URL base do DragonTalk", "notifications.dragontalk.base_url", "https://..."),
        fSelect("Destino", "notifications.dragontalk.delivery_target", [["channel", "Canal do Servidor"], ["dm", "Mensagem Privada (DM + Print)"]]),
        fText("Servidor no Talk", "notifications.dragontalk.server_name", "Dragon | Alertas"),
        fText("Canal de Texto", "notifications.dragontalk.channel_name", "general"),
        fText("ID Conversa DM (opcional)", "notifications.dragontalk.dm_conversation_id", "automático se vazio"),
        secretRow("Usuário da Conta Bot", "dragontalk_username", "Dragon_Alertas", true),
        secretRow("Senha da Conta Bot", "dragontalk_password", "••••••••"),
        discoverBox
      ) : null,
      h("div", { class: "row" }, btn("Testar DragonTalk", () => runTest("dragontalk"), "primary sm", "play"))
    );
  } else if (notifyTab === "discord") {
    const assistDC = h("div", { class: "assist-box" },
      h("div", { class: "assist-head" },
        h("span", { class: "row" }, window.svgIcon("sparkles", 13), h("span", { text: "Assistente Rápido Discord" })),
        btn("Como Pegar?", () => openGuideModal("Como pegar Webhook e ID do Discord", [
          "No seu servidor do Discord: Configurações do Canal (engrenagem) → Integrações → Webhooks → Novo Webhook → Copiar URL do Webhook.",
          "Volte aqui e clique em 'Colar Webhook do Ctrl+C' — o DragonMacro limpa e salva automaticamente com DPAPI.",
          "Opcional (para @Ping): no Discord, ative Configurações → Avançado → Modo Desenvolvedor, clique com botão direito no seu perfil → Copiar ID de Usuário → clique em 'Colar meu ID do Ctrl+C'.",
        ]), "sm ghost", "help")
      ),
      h("div", { class: "row" },
        btn("Abrir Discord", () => act("open_external_url", { url: "https://discord.com/app" }), "sm", "external"),
        btn("Colar Webhook do Ctrl+C", () => pasteSecret("discord_webhook", "Webhook do Discord salvo!"), "sm primary", "clipboard"),
        btn("Colar meu ID do Ctrl+C", () => pasteSecret("discord_user_id", "ID do Discord salvo!"), "sm", "clipboard")
      )
    );
    bodyCard = card("Discord Webhook",
      assistDC,
      fToggle("Ativar Discord Webhook", "notifications.discord.enabled", null, () => go("Notificacoes", false)),
      secretRow("Webhook URL", "discord_webhook_url", "https://discord.com/api/webhooks/..."),
      secretRow("ID do Usuário Discord", "discord_user_id", "dígitos para @menção", true),
      fToggle("Mencionar usuário (@Ping)", "notifications.discord.ping_user"),
      h("div", { class: "row" }, btn("Testar Discord", () => runTest("discord"), "primary sm", "play"))
    );
  } else if (notifyTab === "telegram") {
    const botUser = S.get("notifications.telegram.bot_username", "");
    const assistTG = h("div", { class: "assist-box" },
      h("div", { class: "assist-head" },
        h("span", { class: "row" }, window.svgIcon("sparkles", 13), h("span", { text: "Configurar Telegram em 4 Cliques" })),
        btn("Como Pegar?", () => openGuideModal("Como configurar o Bot do Telegram", [
          "1. Clique em '1. Abrir @BotFather', envie /newbot e escolha um nome terminado em 'bot'. Copie a mensagem inteira que ele responder.",
          "2. Clique em '2. Colar Token do Ctrl+C' — o DragonMacro extrai o token da mensagem automaticamente!",
          "3. Clique em '3. Abrir Meu Bot' e aperte Start / Iniciar no chat do seu bot.",
          "4. Clique em '4. Detectar Chat ID' — pronto, Chat ID preenchido na hora!",
        ]), "sm ghost", "help")
      ),
      h("div", { class: "row" },
        btn("1. Abrir @BotFather", () => act("open_external_url", { url: "https://t.me/BotFather" }), "sm", "external"),
        btn("2. Colar Token do Ctrl+C", () => pasteSecret("telegram_token", "Token Telegram extraído e salvo!"), "sm primary", "clipboard"),
        btn("3. Abrir Meu Bot", async () => {
          let url = botUser ? `https://t.me/${botUser}?start=dragonmacro` : "";
          if (!url) {
            const info = await act("telegram_bot_info", {});
            url = info.start_url;
          }
          await act("open_external_url", { url }, "Bot aberto! Envie /start lá e volte.");
        }, "sm", "external"),
        btn("4. Detectar Chat ID", async () => {
          const r = await act("telegram_detect_chat_id", {}, (d) => `Chat ID: ${d.chat_id} (${d.label})`);
          S.local("notifications.telegram.chat_id", r.chat_id);
          go("Notificacoes", false);
        }, "sm primary", "scan")
      )
    );
    bodyCard = card("Telegram Bot (Gratuito, Rápido e com Print)",
      assistTG,
      fToggle("Ativar Telegram Bot", "notifications.telegram.enabled", null, () => go("Notificacoes", false)),
      secretRow("Token (@BotFather)", "telegram_bot_token", "123456:ABC-DEF..."),
      fText("Chat ID", "notifications.telegram.chat_id", "Ex: 987654321"),
      h("div", { class: "row" },
        btn("Testar Telegram", () => runTest("telegram"), "primary sm", "play")
      )
    );
  } else if (notifyTab === "whatsapp") {
    const waProv = S.get("notifications.whatsapp.provider", "callmebot");
    const assistWA = h("div", { class: "assist-box" },
      h("div", { class: "assist-head" },
        h("span", { class: "row" }, window.svgIcon("sparkles", 13), h("span", { text: "Assistente Rápido WhatsApp" })),
        btn("Como Pegar?", () => openGuideModal("Como pegar a API Key do WhatsApp (CallMeBot)", [
          "1. Clique em '1. Ativar no WhatsApp' para abrir a conversa oficial do CallMeBot e envie a mensagem pronta.",
          "2. O CallMeBot responderá na hora com 'Your APIKEY is 1234567'. Copie a mensagem inteira!",
          "3. Volte aqui, informe seu número com 55+DDD e clique em '2. Colar API Key do Ctrl+C'.",
          "Dica: se quiser receber prints/imagens no WhatsApp, mude o provedor para Evolution API / WAHA ou Webhook Central.",
        ]), "sm ghost", "help")
      ),
      h("div", { class: "row" },
        waProv === "callmebot" ? btn("1. Ativar no WhatsApp", () => act("open_external_url", { url: "https://wa.me/34644719838?text=I%20allow%20callmebot%20to%20send%20me%20messages" }), "sm", "external") : null,
        waProv === "meta_cloud" ? btn("Abrir Meta Developers", () => act("open_external_url", { url: "https://developers.facebook.com/apps/" }), "sm", "external") : null,
        waProv === "central_webhook" ? btn("Portal Rede Dragon", () => act("open_external_url", { url: "https://rededragon.pages.dev/" }), "sm", "external") : null,
        btn("2. Colar API Key do Ctrl+C", () => pasteSecret("callmebot_key", "API Key do WhatsApp salva!"), "sm primary", "clipboard")
      )
    );
    bodyCard = card("WhatsApp (Sem Risco de Ban)",
      assistWA,
      fToggle("Ativar WhatsApp", "notifications.whatsapp.enabled", null, () => go("Notificacoes", false)),
      fSelect("Provedor seguro", "notifications.whatsapp.provider", [
        ["callmebot", "CallMeBot (Grátis e simples — só texto)"],
        ["evolution", "Evolution API / WAHA (Envia Print)"],
        ["meta_cloud", "Meta Cloud API Oficial"],
        ["central_webhook", "Webhook HTTP / Central Rede Dragon (n8n, Bot próprio)"],
      ], null, () => go("Notificacoes", false)),
      fText("Número WhatsApp (DDI+DDD)", "notifications.whatsapp.phone", "5511999999999"),
      waProv === "evolution" ? h("div", { style: "display:flex;flex-direction:column;gap:8px" },
        fText("URL Evolution / WAHA", "notifications.whatsapp.evolution_base_url", "https://..."),
        fText("Instância", "notifications.whatsapp.evolution_instance", "rede-dragon")
      ) : null,
      waProv === "meta_cloud" ? fText("Phone Number ID (Meta)", "notifications.whatsapp.meta_phone_number_id", "ID numérico") : null,
      waProv === "central_webhook" ? fText("URL Webhook Central Zap", "notifications.whatsapp.central_url", "https://...") : null,
      secretRow("API Key / Token", "whatsapp_api_key", "Sua chave do provedor"),
      h("div", { class: "row" }, btn("Testar WhatsApp", () => runTest("whatsapp"), "primary sm", "play"))
    );
  } else {
    const eventLabels = [
      ["win", "Vitória"], ["loss", "Derrota"], ["rare_drop", "Drop Raro"],
      ["disconnect", "Desconectado"], ["stuck", "Watchdog Travado"], ["stopped", "Macro Parado"],
    ];
    const evSet = new Set(S.get("notifications.events", []));
    const evPills = h("div", { class: "pills" }, eventLabels.map(([id, lbl]) => {
      const p = h("span", {
        class: "pill" + (evSet.has(id) ? " on" : ""),
        text: lbl,
        onclick: () => {
          evSet.has(id) ? evSet.delete(id) : evSet.add(id);
          p.classList.toggle("on");
          S.set("notifications.events", [...evSet]);
        },
      });
      return p;
    }));
    const qStats = (S.notifications && S.notifications.queue) || { pending: 0, delivered: 0 };
    bodyCard = card("Regras Globais & Fila Offline",
      fToggle("Notificações habilitadas", "notifications.enabled"),
      fToggle("Anexar screenshot do Roblox", "notifications.attach_screenshot"),
      fSelect("Resumo automático", "notifications.summary_min", [[0, "Desligado"], [30, "30 min"], [60, "1 hora"], [120, "2 horas"]]),
      h("div", { class: "small muted", text: "Disparar notificações nos eventos:" }),
      evPills,
      h("div", { class: "sep" }),
      h("div", { class: "row" },
        btn("Testar TODOS Ativos", () => runTest(null), "primary sm", "play"),
        btn(`Reenviar Fila (${qStats.pending || 0} pendentes)`, () => act("notify_retry_queue", { force_all: true }, (r) => `${r.delivered} reenviadas`), "sm", "refresh")
      )
    );
  }

  return h("div", {},
    pageTitle("Hooks & Notificações", "DragonTalk, Discord, Telegram e WhatsApp"),
    tabBar,
    bodyCard,
    card("Resultado do Teste", testOut)
  );
};

PAGES.Diagnostico = () => {
  const previewBox = h("div", { style: "min-height:80px;display:grid;place-items:center;background:rgba(0,0,0,0.35);border-radius:10px;padding:8px" }, h("span", { class: "muted small", text: "Nenhuma captura ainda." }));
  const out = h("div", { class: "output", text: "Pronto para diagnósticos de visão." });
  const patInp = h("input", { class: "input", value: "victorytext", placeholder: "Nome do padrão (ex: victorytext)" });

  return h("div", {},
    pageTitle("Diagnóstico & Visão", "captura, FindText, OCR e coordenadas"),
    card("Captura da Janela Roblox",
      h("div", { class: "row" },
        btn("Capturar Roblox", async () => {
          const r = await act("diag_capture", {}, "Captura salva!");
          clear(previewBox).append(h("img", { src: r.data_url, style: "max-width:100%;max-height:210px;border-radius:8px" }));
          out.textContent = `Resolução: ${r.width}×${r.height}\nArquivo: ${r.path}`;
        }, "primary", "camera"),
        btn("Ler Texto (OCR)", async () => {
          const r = await act("diag_ocr_test", {});
          out.textContent = JSON.stringify(r, null, 2);
        }, "", "scan"),
        btn("Cursor 800×599", async () => {
          const r = await act("diag_cursor_read", {});
          out.textContent = `Tela: (${r.screen_x}, ${r.screen_y}) | Cliente: (${r.client_x}, ${r.client_y})`;
        }, "", "target")
      ),
      previewBox
    ),
    card("Teste FindText",
      fieldRow("Padrão", patInp),
      h("div", { class: "row" },
        btn("Visualizar Padrão", async () => {
          const r = await act("diag_pattern_preview", { pattern_name: patInp.value });
          if (r.image) clear(previewBox).append(h("img", { src: r.image, style: "image-rendering:pixelated;max-width:100%;max-height:86px" }));
          out.textContent = `Padrão: ${r.pattern_name}\nTotal disponíveis: ${(r.available || []).length}`;
        }, "", "eye"),
        btn("Procurar no Roblox", async () => {
          const r = await act("diag_findtext_test", { pattern_name: patInp.value });
          out.textContent = JSON.stringify(r, null, 2);
        }, "primary", "scan")
      ),
      out
    )
  );
};

PAGES.Configuracoes = () => {
  const themes = [
    ["dragon_violet", "Dragon Roxo", "#0f0b1f", "#8b5cf6"],
    ["dragon_ruby", "Dragon Rubi", "#19090f", "#f43f5e"],
    ["ocean", "Oceano", "#081523", "#38bdf8"],
    ["emerald", "Esmeralda", "#081711", "#10b981"],
    ["sakura", "Sakura", "#190b16", "#f472b6"],
  ];
  const curTheme = S.get("ui.theme", "dragon_violet");
  const themeGrid = h("div", { class: "themes" }, themes.map(([id, name, bg, acc]) =>
    h("div", {
      class: "theme-tile" + (id === curTheme ? " on" : ""),
      onclick: async () => {
        await S.set("ui.theme", id);
        document.documentElement.dataset.theme = id;
        go("Configuracoes", false);
      },
    }, h("div", { class: "sw", style: `background:${bg};border:1px solid ${acc}` }, h("i", { style: `background:${acc};color:${acc}` })), h("div", { text: name }))
  ));

  const newGameName = h("input", { class: "input", placeholder: "Ex: Anime Vanguards" });
  const newGamePid = h("input", { class: "input", placeholder: "Place ID (dígitos)" });

  let preserveRoutes = true;
  const updUrlInp = h("input", { class: "input", style: "flex:1;min-width:180px", placeholder: "https://.../NITMAS-Free-vX.XX.zip (opcional)" });
  const updOut = h("div", { class: "output", text: "Carregando status dos dados atuais..." });

  const formatUpdateSummary = (r, isPreview = false) => {
    if (!r || r.canceled) return;
    if (isPreview) {
      const lines = [
        `📋 Pré-visualização de ${r.zip_name || r.zip_path}:`,
        `• Rotas no pacote: ${r.total_routes_in_zip} | Padrões FindText: ${r.total_patterns_in_zip}`,
        `• Mapas NOVOS (${(r.new_routes || []).length}): ${(r.new_routes || []).join(", ") || "nenhum"}`,
        `• Rotas padrão atualizadas (${(r.updated_routes || []).length}): ${(r.updated_routes || []).join(", ") || "nenhuma"}`,
        `• Suas rotas protegidas (${(r.protected_user_routes || []).length}): ${(r.protected_user_routes || []).join(", ") || "nenhuma"}`,
        `• Padrões FindText novos: +${r.new_patterns_count || 0} | alterados: ${r.updated_patterns_count || 0}`,
        `• Drops novos (${(r.new_drops || []).length}): ${(r.new_drops || []).join(", ") || "nenhum"}`,
      ];
      updOut.textContent = lines.join("\n");
      return;
    }
    if (r.aa_meta) S.aa_meta = r.aa_meta;
    if (Array.isArray(r.routes)) S.routes = r.routes;
    const lines = [
      `✅ Atualização concluída (${r.zip_name || "pacote"}) em ${r.updated_at || "agora"}:`,
      `• Rotas importadas: ${r.routes_imported} (Novas: ${(r.new_routes || []).length}, Atualizadas: ${(r.updated_routes || []).length})`,
      `• Suas rotas personalizadas preservadas: ${(r.preserved_user_routes || []).join(", ") || "todas intactas"}`,
      `• Padrões FindText totais: ${r.patterns_imported} (+${r.new_patterns_count || 0} novos, ${r.updated_patterns_count || 0} atualizados)`,
      `• Drops: ${r.drops_imported} (+${(r.new_drops || []).length} novos) | Telas de loading: ${r.loading_screens_imported}`,
    ];
    updOut.textContent = lines.join("\n");
  };

  call("aa_update_status").then((st) => {
    const lu = st.last_update;
    const luTxt = lu ? `Última atualização: ${lu.updated_at || "-"} (${lu.zip_name || "-"})` : "Pacote base instalado.";
    updOut.textContent = `Instalado atualmente: ${st.routes_installed} rotas (${(st.user_routes || []).length} personalizadas), ${st.patterns_installed} padrões FindText, ${st.drops_installed} drops.\n${luTxt}`;
  }).catch(() => {});

  return h("div", {},
    pageTitle("Ajustes", "temas, janela, modo discreto, updates opcionais e jogos"),
    card("Tema & Papel de Parede",
      themeGrid,
      h("div", { class: "row", style: "margin-top:4px" },
        btn("Escolher Imagem / GIF...", async () => {
          const b = await act("pick_background", {});
          if (b) { S.background = b; applyBackground(); toast("Fundo atualizado!", "ok"); }
        }, "sm primary", "camera"),
        btn("Remover Fundo", async () => {
          S.background = await act("clear_background", {});
          applyBackground();
        }, "sm", "trash")
      ),
      fRange("Escurecer fundo", "ui.background.dim", { min: 0, max: 95 }, (v) => { S.background.dim = v; applyBackground(); }),
      fRange("Desfoque (Blur)", "ui.background.blur", { min: 0, max: 24, suffix: "px" }, (v) => { S.background.blur = v; applyBackground(); })
    ),
    card("Janela Roblox, Modo Discreto & Watchdog",
      fToggle("Acoplar Roblox automaticamente na esquerda", "window.dock_enabled", null, (v) => call("set_docking", { on: v })),
      fToggle("Redimensionar Roblox para 800×599 exato", "window.auto_resize"),
      fToggle("Modo Discreto (devolver cursor e janela ativa após cada clique)", "window.discreet_mode", "Opcional: reduz interferência no mouse ao navegar/assistir vídeos"),
      fToggle("Restaurar posição do mouse após clicar (Modo Discreto)", "window.restore_cursor"),
      fNumber("Aguardar se você mexer o mouse (s)", "window.pause_on_user_mouse_s", { min: 0, max: 10 }, "Pausa cliques do macro enquanto sua mão move o mouse"),
      fToggle("Watchdog anti-travamento ativo", "watchdog.enabled"),
      fNumber("Tempo limite sem progresso (min)", "watchdog.minutes", { min: 1, max: 120 }),
      fToggle("Auto-Rejoin se travar ou desconectar", "watchdog.rejoin_enabled")
    ),
    card("Atualização Opcional & Automática (DragonMacro + Macro do AA)",
      h("div", { class: "note", text: "Você escolhe: pode receber apenas a notificação quando sair update do macro do Anime Adventures (ou do nosso DragonMacro), ou ativar o Auto-Update para atualizar mapas, rotas e padrões sozinho sem perder suas próprias rotas e configurações." }),
      fToggle("Verificar atualizações automaticamente ao abrir", "updater.check_on_startup"),
      fToggle("🔔 Mostrar notificação quando lançar update do Macro do AA", "updater.notify_aa_updates"),
      fToggle("📨 Avisar também nos Hooks (DragonTalk / Discord / Telegram / WhatsApp)", "updater.notify_via_hooks"),
      fToggle("⚡ Atualizar dados do Macro do AA sozinho (Auto-Update seguro)", "updater.auto_update_aa_data", "Baixa e aplica novos mapas/rotas do AA automaticamente preservando suas rotas personalizadas"),
      fToggle("🚀 Atualizar DragonMacro sozinho quando lançarmos nova versão", "updater.auto_update_app"),
      fieldRow("Preservar minhas rotas personalizadas", toggleEl(preserveRoutes, (v) => { preserveRoutes = v; S.set("updater.preserve_user_routes", v); }), "Não sobrescreve rotas gravadas ou editadas por você"),
      h("div", { class: "row" },
        btn("🔍 Verificar Updates Online Agora", async () => {
          const r = await act("aa_check_updates", { preserve_user_routes: preserveRoutes });
          if (!r) return;
          if (r.aa_meta) S.aa_meta = r.aa_meta;
          if (Array.isArray(r.routes)) S.routes = r.routes;
          const lines = [
            `🔍 Verificação concluída em ${r.checked_at}:`,
            `• DragonMacro: instalado v${r.current_app_version} | online v${r.remote_app_version} (${r.has_app_update ? "NOVA VERSÃO DISPONÍVEL!" : "atualizado"})`,
            `• Dados do Macro AA: instalado ${r.local_aa_version} | online ${r.remote_aa_version} (${r.has_aa_update ? (r.auto_applied ? "ATUALIZADO SOZINHO AGORA!" : "NOVO UPDATE DO AA DISPONÍVEL!") : "atualizado"})`,
          ];
          if (r.aa_changelog) lines.push(`• Notas do AA: ${r.aa_changelog}`);
          if (r.auto_apply_result) {
            lines.push(`• Auto-Update aplicou: ${r.auto_apply_result.routes_imported} rotas (+${(r.auto_apply_result.new_routes || []).length} novas) e ${r.auto_apply_result.patterns_imported} padrões FindText.`);
          }
          updOut.textContent = lines.join("\n");
          if (!r.has_aa_update && !r.has_app_update) {
            toast("Tudo atualizado! Nenhuma versão nova pendente.", "ok");
          }
        }, "sm primary", "refresh"),
        btn("Pré-visualizar .ZIP...", async () => {
          const r = await act("aa_inspect_zip", { pick_file: true });
          formatUpdateSummary(r, true);
        }, "sm", "eye"),
        btn("Escolher .ZIP e Atualizar", async () => {
          const r = await act("import_nitmas_assets", { pick_file: true, preserve_user_routes: preserveRoutes, merge_patterns: true });
          if (r && !r.canceled) {
            formatUpdateSummary(r, false);
            toast("Dados do jogo atualizados com segurança!", "ok");
          }
        }, "sm", "download"),
        btn("Reimportar Pacote Local", async () => {
          const r = await act("import_nitmas_assets", { preserve_user_routes: preserveRoutes, merge_patterns: true }, "Pacote local sincronizado!");
          formatUpdateSummary(r, false);
        }, "sm ghost", "refresh")
      ),
      h("div", { class: "row" },
        updUrlInp,
        btn("Baixar via URL", async () => {
          const r = await act("aa_update_from_url", { url: updUrlInp.value.trim(), preserve_user_routes: preserveRoutes, merge_patterns: true }, "Update baixado e aplicado!");
          formatUpdateSummary(r, false);
        }, "sm primary", "download")
      ),
      updOut
    ),
    card("Adicionar Jogo Roblox (Multi-Jogos)",
      fieldRow("Nome do Jogo", newGameName),
      fieldRow("Place ID", newGamePid),
      h("div", { class: "row" },
        btn("Adicionar Jogo", async () => {
          const g = await act("game_add", { name: newGameName.value, place_id: newGamePid.value }, "Jogo adicionado!");
          const gl = await call("games_list");
          S.games = gl.games;
          newGameName.value = "";
          newGamePid.value = "";
          toast(`${g.name} selecionado!`, "ok");
        }, "primary", "plus"),
        btn("Abrir Pasta de Dados", () => act("open_folder", { target: "data" }), "ghost sm", "folder")
      )
    )
  );
};

/* DragonMacro WebUI shared globals, DOM helpers, QWebChannel bridge RPC, state store & controls */
"use strict";

window.PAGES = window.PAGES || {};
const PAGES = window.PAGES;

let pageOff = [];
function onPage(kind, fn) {
  pageOff.push(bus.on(kind, fn));
}
function clearPageListeners() {
  pageOff.forEach((off) => off());
  pageOff = [];
}

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  if (props) {
    for (const [k, v] of Object.entries(props)) {
      if (v === undefined || v === null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k === "html") el.innerHTML = v;
      else if (k === "style") el.style.cssText = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "value") el.value = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
  }
  for (const kid of kids.flat(3)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

const $ = (s, r = document) => r.querySelector(s);
const clear = (el) => { while (el && el.firstChild) el.removeChild(el.firstChild); return el; };

const bus = {
  map: new Map(),
  on(kind, fn) {
    if (!this.map.has(kind)) this.map.set(kind, new Set());
    this.map.get(kind).add(fn);
    return () => this.map.get(kind).delete(fn);
  },
  emit(kind, data) {
    for (const fn of [...(this.map.get(kind) || [])]) {
      try { fn(data); } catch (e) { console.error(e); }
    }
  },
};

let bridge = null;

function call(name, args = {}) {
  return new Promise((resolve, reject) => {
    if (!bridge) return reject(new Error("Bridge Qt ainda não conectado"));
    bridge.call(name, JSON.stringify(args || {}), (raw) => {
      let r;
      try { r = typeof raw === "string" ? JSON.parse(raw) : raw; }
      catch (e) { return reject(new Error("Resposta inválida do backend")); }
      if (!r || !r.ok) return reject(new Error((r && r.error) || "Falha na operação"));
      resolve(r.data);
    });
  });
}

async function act(name, args = {}, okText = null) {
  try {
    const d = await call(name, args);
    if (okText) toast(typeof okText === "function" ? okText(d) : okText, "ok");
    return d;
  } catch (e) {
    toast(e.message || String(e), "err");
    throw e;
  }
}

const S = {
  data: {},
  secrets: {},
  background: {},
  state: { running: false, paused: false, state: "idle", action: "Aguardando", stats: { wins: 0, losses: 0, runs: 0, runtime_s: 0, drops: [] }, logs: [] },
  dock: { state: "waiting", wanted: true, text: "Aguardando Roblox", info: "" },
  multi: { mutex: {}, roblox: {}, instances: [] },
  accounts: [],
  games: [],
  aa_meta: {},
  routes: [],
  placements: [],
  build_orders: [],
  setups: [],
  marketplace: [],
  notifications: { active_channels: [], queue: { total: 0, pending: 0, delivered: 0, recent: [] } },
  ocr: {},
  emulator: { available: false, connected: false, instances: [], active_index: -1 },
  get(key, fallback) {
    const val = key.split(".").reduce((o, k) => (o == null ? undefined : o[k]), this.data);
    return val === undefined ? fallback : val;
  },
  local(key, value) {
    const parts = key.split(".");
    let o = this.data;
    for (const p of parts.slice(0, -1)) {
      if (o[p] == null || typeof o[p] !== "object") o[p] = {};
      o = o[p];
    }
    o[parts[parts.length - 1]] = value;
  },
  async set(key, value) {
    const old = this.get(key);
    this.local(key, value);
    bus.emit("setting", key);
    try {
      const r = await call("set", { key, value });
      this.local(key, r.value);
    } catch (e) {
      this.local(key, old);
      bus.emit("setting", key);
      toast(e.message, "err");
    }
  },
};

function activeGameObj() {
  const gid = S.get("active_game", "anime-adventures");
  return (S.games || []).find((g) => g.game_id === gid) || { game_id: gid, name: "Anime Adventures", place_id: "8304191830", modes: [] };
}

function toast(text, kind = "") {
  const box = $("#toasts");
  if (!box) return;
  const t = h("div", { class: "toast " + kind, text });
  box.append(t);
  setTimeout(() => { t.style.transition = "opacity .3s"; t.style.opacity = "0"; }, 3400);
  setTimeout(() => t.remove(), 3800);
}

let coverCount = 0;
function cover(delta) {
  const was = coverCount > 0;
  coverCount = Math.max(0, coverCount + delta);
  if (bridge && was !== (coverCount > 0)) bridge.setCovered(coverCount > 0);
}

function modal(title, body, { ok = "Confirmar", cancel = "Cancelar", wide = false, onOk = null, extra = [] } = {}) {
  return new Promise((resolve) => {
    const err = h("div", { class: "err" });
    cover(+1);
    let closed = false;
    const close = (v) => {
      if (closed) return;
      closed = true;
      root.remove();
      cover(-1);
      resolve(v);
    };
    const okBtn = ok && h("button", {
      class: "btn primary",
      text: ok,
      onclick: async () => {
        if (!onOk) return close(true);
        try {
          err.textContent = "";
          const v = await onOk();
          if (v !== false) close(v === undefined ? true : v);
        } catch (e) {
          err.textContent = e.message || String(e);
        }
      },
    });
    const root = h(
      "div",
      { class: "backdrop", onmousedown: (e) => { if (e.target === root) close(null); } },
      h(
        "div",
        { class: "modal" + (wide ? " wide" : "") },
        h("h3", { text: title }),
        body,
        err,
        h("div", { class: "actions" }, ...extra, cancel && h("button", { class: "btn ghost", text: cancel, onclick: () => close(null) }), okBtn)
      )
    );
    $("#modal-root").append(root);
  });
}

function pageTitle(title, sub, actionEl = null) {
  return h("div", { class: "page-title" },
    h("div", { class: "pt-left" }, h("h1", { text: title }), sub && h("span", { class: "sub", text: sub })),
    actionEl
  );
}
function card(title, ...kids) {
  return h("div", { class: "glass card" }, title && h("h2", {}, title), ...kids);
}
function btn(text, onclick, cls = "", iconName = null) {
  const ic = iconName && window.svgIcon ? window.svgIcon(iconName, 14) : null;
  return h("button", { class: "btn " + cls, onclick }, ic, text ? h("span", { text }) : null);
}
function fieldRow(label, control, hint) {
  return h("div", { class: "field" },
    h("div", { class: "fl" }, h("span", { text: label }), hint && h("span", { class: "fh", text: hint })),
    h("div", { class: "fc" }, control)
  );
}

function toggleEl(checked, onChange, small = false) {
  const inp = h("input", { type: "checkbox" });
  inp.checked = !!checked;
  inp.addEventListener("change", () => onChange(inp.checked));
  return h("label", { class: "toggle" + (small ? " sm" : "") }, inp, h("span", { class: "track" }));
}

function fToggle(label, key, hint, onAfter) {
  const el = toggleEl(!!S.get(key, false), async (v) => {
    await S.set(key, v);
    if (onAfter) onAfter(v);
  });
  return fieldRow(label, el, hint);
}

let _ddActive = null;
function ddClose() {
  if (!_ddActive) return;
  const { menu, btnEl, close } = _ddActive;
  _ddActive = null;
  menu.remove();
  btnEl.classList.remove("open");
  btnEl.setAttribute("aria-expanded", "false");
  cover(-1);
  if (close) close();
}

document.addEventListener("mousedown", (e) => {
  if (_ddActive && !_ddActive.menu.contains(e.target) && !_ddActive.btnEl.contains(e.target)) {
    ddClose();
  }
}, true);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && _ddActive) ddClose();
});
window.addEventListener("resize", () => { if (_ddActive) ddClose(); });
document.addEventListener("scroll", (e) => {
  if (_ddActive && !_ddActive.menu.contains(e.target)) ddClose();
}, true);

function _chevSvg() {
  const ns = "http://www.w3.org/2000/svg";
  const s = document.createElementNS(ns, "svg");
  s.setAttribute("viewBox", "0 0 24 24");
  s.setAttribute("width", "14");
  s.setAttribute("height", "14");
  s.setAttribute("fill", "none");
  s.setAttribute("stroke", "currentColor");
  s.setAttribute("stroke-width", "2");
  s.setAttribute("stroke-linecap", "round");
  s.setAttribute("stroke-linejoin", "round");
  s.setAttribute("class", "dd-chev");
  const p = document.createElementNS(ns, "path");
  p.setAttribute("d", "m6 9 6 6 6-6");
  s.appendChild(p);
  return s;
}

function selectEl(options, value, onChange) {
  const items = options.map((it) => (Array.isArray(it) ? [String(it[0]), String(it[1])] : [String(it), String(it)]));
  let cur = (items.find(([v]) => v === String(value ?? "")) || items[0] || ["", ""])[0];
  const valSpan = h("span", { class: "dd-val" });
  const btnEl = h("button", {
    type: "button",
    class: "dd-btn",
    "aria-haspopup": "listbox",
    "aria-expanded": "false",
  }, valSpan, _chevSvg());
  const wrap = h("div", { class: "dd-wrap" }, btnEl);

  const syncLabel = () => {
    const found = items.find(([v]) => v === cur);
    valSpan.textContent = found ? found[1] : (items[0]?.[1] || "");
  };
  syncLabel();

  const setVal = (next, emit = false) => {
    const sNext = String(next ?? "");
    const changed = sNext !== cur;
    cur = sNext;
    syncLabel();
    if (emit && changed && onChange) onChange(cur);
  };

  Object.defineProperty(wrap, "value", {
    get: () => cur,
    set: (v) => setVal(v, false),
  });

  btnEl.addEventListener("click", (e) => {
    e.stopPropagation();
    if (_ddActive && _ddActive.btnEl === btnEl) {
      ddClose();
      return;
    }
    ddClose();

    const menu = h("div", { class: "dd-menu", role: "listbox" });
    for (const [val, lbl] of items) {
      const opt = h("button", {
        type: "button",
        role: "option",
        class: "dd-opt" + (val === cur ? " on" : ""),
        "data-value": val,
        text: lbl,
        onclick: () => {
          ddClose();
          setVal(val, true);
        },
      });
      menu.append(opt);
    }

    document.body.append(menu);
    const r = btnEl.getBoundingClientRect();
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    menu.style.minWidth = `${Math.max(Math.round(r.width), 190)}px`;
    menu.style.maxWidth = `${Math.min(360, vw - 16)}px`;
    const mw = menu.offsetWidth;
    const mh = Math.min(menu.scrollHeight, 260);
    const spaceBelow = vh - r.bottom - 10;
    const spaceAbove = r.top - 10;
    const openUp = spaceBelow < mh && spaceAbove > spaceBelow;
    const maxH = Math.max(120, Math.min(260, openUp ? spaceAbove : spaceBelow));
    menu.style.maxHeight = `${maxH}px`;
    const actualH = Math.min(menu.scrollHeight, maxH);
    const top = openUp ? Math.max(8, r.top - actualH - 4) : Math.min(vh - actualH - 8, r.bottom + 4);
    const left = Math.max(8, Math.min(r.left, vw - mw - 8));
    menu.style.top = `${Math.round(top)}px`;
    menu.style.left = `${Math.round(left)}px`;

    btnEl.classList.add("open");
    btnEl.setAttribute("aria-expanded", "true");
    cover(+1);
    _ddActive = { menu, btnEl };
  });

  return wrap;
}

function fSelect(label, key, options, hint, onAfter) {
  const el = selectEl(options, S.get(key, ""), async (v) => {
    await S.set(key, v);
    if (onAfter) onAfter(v);
  });
  return fieldRow(label, el, hint);
}

function fNumber(label, key, { min = 0, max = 99999, step = 1 } = {}, hint) {
  const inp = h("input", { class: "input num", type: "number", min, max, step, value: String(S.get(key, min)) });
  inp.addEventListener("change", () => {
    const n = Math.max(min, Math.min(max, Number(inp.value) || min));
    inp.value = String(n);
    S.set(key, n);
  });
  return fieldRow(label, inp, hint);
}

function fRange(label, key, { min = 0, max = 100, step = 1, suffix = "%" } = {}, onLive, hint) {
  const v = Number(S.get(key, min));
  const out = h("span", { class: "mono small muted", style: "min-width:36px;text-align:right", text: `${v}${suffix}` });
  const r = h("input", { class: "range-input", type: "range", min, max, step, value: String(v) });
  r.addEventListener("input", () => {
    out.textContent = `${r.value}${suffix}`;
    if (onLive) onLive(Number(r.value));
  });
  r.addEventListener("change", () => S.set(key, Number(r.value)));
  return fieldRow(label, h("div", { class: "row" }, r, out), hint);
}

function fText(label, key, placeholder = "", hint) {
  const inp = h("input", { class: "input", style: "width:225px", placeholder, value: String(S.get(key, "")) });
  inp.addEventListener("change", () => S.set(key, inp.value.trim()));
  return fieldRow(label, inp, hint);
}

function secretRow(label, secretKey, placeholder = "", isText = false, hint = "") {
  const masked = S.secrets[secretKey] || "";
  const inp = h("input", {
    class: "input",
    style: "width:185px",
    type: isText ? "text" : "password",
    placeholder: masked ? `Salvo (${masked})` : placeholder,
  });
  const saveBtn = btn("Salvar", async () => {
    const r = await act("save_secret", { key: secretKey, value: inp.value }, "Salvo com DPAPI");
    S.secrets[secretKey] = r.masked;
    inp.value = "";
    inp.placeholder = r.masked ? `Salvo (${r.masked})` : placeholder;
  }, "sm primary", "lock");
  return fieldRow(label, h("div", { class: "row" }, inp, saveBtn), hint);
}

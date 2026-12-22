/* kevin-hop UI layer: theme picker in the top bar + Styles tab with a live
   colour pad. Talks to the Python bridge (get_theme/set_theme/get_styles/
   preview_style/save_style/delete_style) and keeps the active theme's CSS in
   #kh-theme. index.html stays stock: everything here is injected on top. */
(function () {
  "use strict";

  const DEFAULT_ID = "liquid-glass";
  const VIEW_KEY = "openhop.view";
  let meta = Array.isArray(window.__KH_THEMES__) ? window.__KH_THEMES__.slice() : [];
  let current = window.__KH_THEME__ || DEFAULT_ID;
  const stylesDefaults = Object.assign(
    { accent: "#8b5cf6", accent2: "#22d3ee", bg: "#0e1118" },
    window.__KH_STYLE_DEFAULTS__ || {}
  );
  let maxCustom = Number(window.__KH_MAX_CUSTOM__) > 0 ? Number(window.__KH_MAX_CUSTOM__) : 24;
  const api = () => (window.pywebview && window.pywebview.api) || null;

  /* ---------- theme picker state ---------- */
  let wrap = null, btn = null, pop = null, listEl = null;
  let isOpen = false;

  /* ---------- styles view state ---------- */
  let stylesView = null, mainEl = null;
  let shellBuilt = false, themeBtnName = null;
  let svEl = null, svCursor = null, hueEl = null, hexEl = null, nativeEl = null;
  let nameEl = null, saveBtn = null, resetBtn = null, cancelEditBtn = null;
  let editChip = null, padStatusEl = null, padPreview = null;
  let slotBtns = [], modeBtns = [];
  let presetGrid = null, presetCount = null, customGrid = null, customEmpty = null, customCount = null;
  let activeChip = null, activeChipDot = null, activeChipName = null;

  const pad = {
    h: 258, s: 0.78, v: 0.96,
    slot: "accent",
    colors: { accent: stylesDefaults.accent, accent2: stylesDefaults.accent2, bg: stylesDefaults.bg },
    mode: "glass",
    editing: "",
    name: "",
  };
  let padTouched = false;
  let previewActive = false;
  let previewTimer = 0;
  let previewSeq = 0;
  let restoreSeq = 0;
  let saving = false;
  let svDragging = false;
  let stockSetView = null;
  let viewTouched = false;

  const IDEAS = [
    { name: "Sunset", colors: { accent: "#ff7a59", accent2: "#ffd166", bg: "#140f14" } },
    { name: "Lagoon", colors: { accent: "#22d3ee", accent2: "#818cf8", bg: "#071318" } },
    { name: "Forest", colors: { accent: "#34d399", accent2: "#a3e635", bg: "#07140f" } },
    { name: "Candy", colors: { accent: "#f472b6", accent2: "#a78bfa", bg: "#160b16" } },
    { name: "Ember", colors: { accent: "#f97316", accent2: "#facc15", bg: "#150d08" } },
    { name: "Mono", colors: { accent: "#e5e7eb", accent2: "#9ca3af", bg: "#0b0c0f" } },
  ];

  /* ---------- tiny helpers ---------- */
  function mk(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = text;
    return n;
  }

  function clamp01(x) { return Math.max(0, Math.min(1, x)); }

  function normHex(value) {
    let s = String(value || "").trim();
    if (s.charAt(0) === "#") s = s.slice(1);
    if (/^[0-9a-fA-F]{3}$/.test(s)) s = s.split("").map((c) => c + c).join("");
    if (!/^[0-9a-fA-F]{6}$/.test(s)) return "";
    return "#" + s.toLowerCase();
  }

  function hexToRgb(hex) {
    const n = normHex(hex);
    if (!n) return null;
    return [parseInt(n.slice(1, 3), 16), parseInt(n.slice(3, 5), 16), parseInt(n.slice(5, 7), 16)];
  }

  function rgbToHex(r, g, b) {
    const h = (v) => Math.max(0, Math.min(255, Math.round(v))).toString(16).padStart(2, "0");
    return "#" + h(r) + h(g) + h(b);
  }

  function rgbToHsv(r, g, b) {
    r /= 255; g /= 255; b /= 255;
    const max = Math.max(r, g, b), min = Math.min(r, g, b), d = max - min;
    let h = 0;
    if (d > 0) {
      if (max === r) h = ((g - b) / d) % 6;
      else if (max === g) h = (b - r) / d + 2;
      else h = (r - g) / d + 4;
      h *= 60;
      if (h < 0) h += 360;
    }
    return { h: h, s: max === 0 ? 0 : d / max, v: max };
  }

  function hsvToRgb(h, s, v) {
    h = ((h % 360) + 360) % 360;
    const c = v * s;
    const x = c * (1 - Math.abs(((h / 60) % 2) - 1));
    const m = v - c;
    let r = 0, g = 0, b = 0;
    if (h < 60) { r = c; g = x; }
    else if (h < 120) { r = x; g = c; }
    else if (h < 180) { g = c; b = x; }
    else if (h < 240) { g = x; b = c; }
    else if (h < 300) { r = x; b = c; }
    else { r = c; b = x; }
    return [(r + m) * 255, (g + m) * 255, (b + m) * 255];
  }

  function hsvToHex(h, s, v) {
    const rgb = hsvToRgb(h, s, v);
    return rgbToHex(rgb[0], rgb[1], rgb[2]);
  }

  /* ---------- theme application ---------- */
  function applyCss(css) {
    const el = document.getElementById("kh-theme");
    if (el && typeof css === "string" && css) el.textContent = css;
  }

  function recolorFx() {
    try {
      if (typeof TurboFx !== "undefined" && TurboFx && typeof TurboFx.recolor === "function") {
        TurboFx.recolor();
      }
    } catch (e) { /* openhop's canvas is optional */ }
  }

  function setModeAttr(mode) {
    document.documentElement.dataset.khMode = mode === "glass" ? "glass" : "solid";
  }

  function metaFor(id) {
    return meta.find((t) => t.id === id) || null;
  }

  function modeFor(id, explicit) {
    if (explicit) return explicit;
    const m = metaFor(id);
    if (m && m.mode) return m.mode;
    return id === "liquid-glass" ? "glass" : "solid";
  }

  function applyThemeCss(css, mode) {
    applyCss(css);
    setModeAttr(mode);
    recolorFx();
  }

  /* ---------- picker popup ---------- */
  function renderActive() {
    if (listEl) {
      listEl.querySelectorAll(".kh-theme-item").forEach((node) => {
        const on = node.dataset.theme === current;
        node.classList.toggle("active", on);
        node.setAttribute("aria-checked", String(on));
      });
    }
    const cur = metaFor(current);
    const label = document.getElementById("khThemeCurrent");
    if (label) label.textContent = cur ? cur.name : current;
    if (themeBtnName) themeBtnName.textContent = cur ? cur.name : current;
    if (btn) {
      btn.title = "Theme: " + (cur ? cur.name : current);
      btn.setAttribute("aria-label", "Theme: " + (cur ? cur.name : current));
    }
    if (stylesView) renderStyles();
  }

  function renderPickerList() {
    if (!listEl) return;
    listEl.replaceChildren();
    const presets = meta.filter((t) => !t.custom);
    const customs = meta.filter((t) => t.custom);

    function addItem(t, wide) {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "kh-theme-item" + (wide ? " kh-theme-item-wide" : "");
      item.dataset.theme = t.id;
      item.setAttribute("role", "menuitemradio");
      item.setAttribute("aria-checked", "false");

      const sw = document.createElement("span");
      sw.className = "kh-swatch";
      const s = t.swatch || {};
      sw.style.background = "linear-gradient(135deg, " + (s.bg || "#151619") + " 0 38%, " +
        (s.surface || "#24262b") + " 38% 64%, " + (s.accent || "#f2b318") + " 64% 100%)";
      sw.style.borderColor = "rgba(255, 255, 255, 0.16)";

      const box = document.createElement("span");
      box.className = "kh-tmeta";
      const name = document.createElement("span");
      name.className = "kh-tname";
      name.textContent = t.name || t.id;
      const tag = document.createElement("span");
      tag.className = "kh-ttag";
      tag.textContent = t.tagline || "";
      box.append(name, tag);
      item.append(sw, box);
      item.title = (t.name || t.id) + (t.tagline ? " — " + t.tagline : "");
      item.addEventListener("click", () => select(t.id));
      listEl.appendChild(item);
    }

    presets.forEach((t) => addItem(t, false));
    if (customs.length) {
      const sep = document.createElement("div");
      sep.className = "kh-theme-sep";
      sep.textContent = "My styles";
      listEl.appendChild(sep);
      customs.forEach((t) => addItem(t, true));
    }
    renderActive();
  }

  function refreshMeta(themesList) {
    if (Array.isArray(themesList) && themesList.length) {
      meta = themesList.slice();
      window.__KH_THEMES__ = meta;
      renderPickerList();
      renderStyles();
    }
  }

  function place() {
    if (!pop || !btn) return;
    const r = btn.getBoundingClientRect();
    const w = pop.offsetWidth || 300;
    const side = btn.closest(".kh-side");
    if (side) {
      const sr = side.getBoundingClientRect();
      const h = pop.offsetHeight || 440;
      let left = Math.round(sr.right + 12);
      if (left + w > window.innerWidth - 8) left = Math.max(8, window.innerWidth - w - 8);
      let top = Math.round(r.top + r.height / 2 - h / 2);
      top = Math.max(50, Math.min(top, window.innerHeight - h - 12));
      pop.style.top = top + "px";
      pop.style.left = left + "px";
      return;
    }
    pop.style.top = Math.round(r.bottom + 8) + "px";
    let left = Math.round(r.right - w);
    left = Math.max(8, Math.min(left, window.innerWidth - w - 8));
    pop.style.left = left + "px";
  }

  function open() {
    if (!pop || isOpen) return;
    isOpen = true;
    pop.hidden = false;
    if (btn) btn.setAttribute("aria-expanded", "true");
    place();
    requestAnimationFrame(place);
  }

  function close() {
    if (!pop || !isOpen) return;
    isOpen = false;
    pop.hidden = true;
    if (btn) btn.setAttribute("aria-expanded", "false");
  }

  function toggle() { if (isOpen) close(); else open(); }

  async function restoreActive() {
    clearTimeout(previewTimer);
    previewSeq++;
    const seq = ++restoreSeq;
    const a = api();
    if (!a || typeof a.get_theme !== "function") return;
    try {
      const res = await a.get_theme();
      if (seq !== restoreSeq || previewActive) return;
      if (res && res.ok) {
        if (res.theme) current = res.theme;
        if (Array.isArray(res.themes)) refreshMeta(res.themes);
        applyThemeCss(res.css, modeFor(current));
        renderActive();
      }
    } catch (e) { /* bridge not ready */ }
  }

  async function select(id, opts) {
    opts = opts || {};
    if (!id) return;
    if (id === current && !previewActive) {
      if (!opts.keepOpen) close();
      return;
    }
    const previous = current;
    const wasPreview = previewActive;
    current = id;
    previewActive = false;
    restoreSeq++;
    clearTimeout(previewTimer);
    previewSeq++;
    renderActive();
    try {
      const a = api();
      if (!a || typeof a.set_theme !== "function") {
        current = previous;
        renderActive();
        return;
      }
      const res = await a.set_theme(id);
      if (res && res.ok) {
        if (res.theme) current = res.theme;
        if (Array.isArray(res.themes)) refreshMeta(res.themes);
        applyThemeCss(res.css, modeFor(current));
        padTouched = false;
        preloadPadFromActive();
        setPadStatus("Applied " + ((metaFor(current) || {}).name || current));
        renderActive();
        if (stylesView) renderStyles();
        if (!opts.keepOpen) close();
      } else {
        current = previous;
        renderActive();
        if (wasPreview) restoreActive();
        if (res && res.message) console.warn("kevin-hop theme:", res.message);
      }
    } catch (err) {
      current = previous;
      renderActive();
      if (wasPreview) restoreActive();
      console.warn("kevin-hop theme failed:", err);
    }
  }

  async function syncFromApi() {
    try {
      const a = api();
      if (!a || typeof a.get_theme !== "function") return;
      const res = await a.get_theme();
      if (!res || !res.ok || !res.theme) return;
      current = res.theme;
      if (Array.isArray(res.themes)) refreshMeta(res.themes);
      if (!previewActive) applyThemeCss(res.css, modeFor(current));
      renderActive();
      if (stylesView) renderStyles();
      if (!viewTouched && typeof res.view === "string" &&
          ["simple", "advanced", "ranking", "styles"].includes(res.view) &&
          document.body.dataset.view !== res.view && typeof window.setView === "function") {
        window.setView(res.view, false);
      }
      if (document.body.dataset.view === "styles") loadStylesFromApi();
    } catch (e) { /* bridge not ready yet */ }
  }

  function build() {
    if (wrap) return;
    const topRight = document.querySelector(".topbar .top-right");
    if (!topRight) return;

    wrap = document.createElement("div");
    wrap.className = "kh-theme-wrap";

    btn = document.createElement("button");
    btn.id = "khThemeBtn";
    btn.type = "button";
    btn.className = "btn btn-sm btn-ghost kh-theme-btn";
    btn.title = "Theme";
    btn.setAttribute("aria-label", "Theme");
    btn.setAttribute("aria-haspopup", "true");
    btn.setAttribute("aria-expanded", "false");
    btn.appendChild(mk("span", "kh-theme-btn-txt", "Theme"));
    themeBtnName = mk("span", "kh-theme-btn-name");
    themeBtnName.id = "khThemeBtnName";
    btn.appendChild(themeBtnName);
    wrap.appendChild(btn);

    const refreshBtn = document.getElementById("btnRefresh");
    topRight.insertBefore(wrap, refreshBtn || null);

    pop = document.createElement("div");
    pop.id = "khThemePop";
    pop.className = "kh-theme-pop";
    pop.hidden = true;
    pop.setAttribute("role", "menu");
    pop.setAttribute("aria-label", "Theme");

    const head = document.createElement("div");
    head.className = "kh-theme-head";
    const title = document.createElement("span");
    title.className = "kh-theme-title";
    title.textContent = "Theme";
    const cur = document.createElement("span");
    cur.className = "kh-theme-current";
    cur.id = "khThemeCurrent";
    head.append(title, cur);

    listEl = document.createElement("div");
    listEl.className = "kh-theme-grid";
    renderPickerList();

    const more = document.createElement("button");
    more.type = "button";
    more.id = "khThemeMore";
    more.className = "kh-theme-more";
    more.textContent = "Styles & color pad";
    more.addEventListener("click", () => { close(); if (window.setView) window.setView("styles"); });

    pop.append(head, listEl, more);
    document.body.appendChild(pop);

    btn.addEventListener("click", (e) => { e.stopPropagation(); toggle(); });
    document.addEventListener("mousedown", (e) => {
      if (isOpen && !pop.contains(e.target) && !wrap.contains(e.target)) close();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && isOpen) close();
    });
    window.addEventListener("resize", () => { if (isOpen) place(); });

    renderActive();
  }

  /* ---------- Styles tab: view switching ---------- */
  function addStylesViewButton() {
    const sw = document.querySelector(".view-switch");
    if (!sw || sw.querySelector('[data-set-view="styles"]')) return;
    const b = document.createElement("button");
    b.type = "button";
    b.dataset.setView = "styles";
    b.dataset.icon = "styles";
    b.title = "Styles";
    b.setAttribute("aria-label", "Styles");
    const span = document.createElement("span");
    span.textContent = "Styles";
    b.appendChild(span);
    b.addEventListener("click", () => { if (window.setView) window.setView("styles"); });
    sw.appendChild(b);
  }

  function persistView(view) {
    try { localStorage.setItem(VIEW_KEY, view); } catch (e) { /* storage unavailable */ }
    try {
      const a = api();
      if (a && typeof a.set_view === "function") {
        const p = a.set_view(view);
        if (p && typeof p.catch === "function") p.catch(() => {});
      }
    } catch (e) { /* bridge not ready */ }
  }

  function enterStylesView(persist) {
    const prev = document.body.dataset.view || "simple";
    const viewChanged = persist && prev !== "styles";
    document.body.dataset.view = "styles";
    updateShellTitle("styles");
    document.querySelectorAll("[data-set-view]").forEach((b) => {
      const active = b.dataset.setView === "styles";
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", String(active));
    });
    if (viewChanged) {
      try {
        const layout = document.querySelector(".layout");
        if (layout && typeof window.replay === "function") window.replay(layout, "view-change", 1000);
      } catch (e) { /* optional animation */ }
    }
    onEnterStyles();
    if (persist) {
      viewTouched = true;
      persistView("styles");
    }
  }

  function installViewSwitch() {
    if (typeof window.setView !== "function") return;
    stockSetView = window.setView;
    window.setView = function (view, persist = true) {
      if (view === "styles") {
        enterStylesView(persist);
        return;
      }
      if (document.body.dataset.view === "styles") {
        cancelPreview();
        document.querySelectorAll('[data-set-view="styles"]').forEach((b) => {
          b.classList.remove("active");
          b.setAttribute("aria-pressed", "false");
        });
      }
      stockSetView.call(window, view, persist);
      updateShellTitle(document.body.dataset.view || "simple");
      if (persist) {
        viewTouched = true;
        persistView(document.body.dataset.view || "simple");
      }
    };
  }

  function restoreStoredView() {
    let v = "simple";
    try { v = localStorage.getItem(VIEW_KEY) || "simple"; } catch (e) { /* storage unavailable */ }
    if (v === "styles" && window.setView) {
      viewTouched = true;
      window.setView("styles", false);
    }
  }

  /* ---------- Styles tab: colour pad ---------- */
  function setPadStatus(text, kind) {
    if (!padStatusEl) return;
    padStatusEl.textContent = text || "";
    padStatusEl.className = "kh-pad-status" + (kind ? " " + kind : "");
  }

  function loadSlot(slot) {
    pad.slot = slot;
    const rgb = hexToRgb(pad.colors[slot]) || [0, 0, 0];
    const hsv = rgbToHsv(rgb[0], rgb[1], rgb[2]);
    if (hsv.s > 0.003) pad.h = hsv.h;
    pad.s = hsv.s;
    pad.v = hsv.v;
  }

  function updateEditChip() {
    if (editChip) {
      const m = pad.editing ? metaFor(pad.editing) : null;
      editChip.textContent = pad.editing ? "Editing " + ((m && m.name) || pad.name || "style") : "New style";
      editChip.classList.toggle("editing", !!pad.editing);
    }
    if (saveBtn && !saving) saveBtn.textContent = pad.editing ? "Update style" : "Save style";
    if (cancelEditBtn) cancelEditBtn.hidden = !pad.editing;
  }

  function syncPadInputs(opts) {
    opts = opts || {};
    if (!svEl) return;
    const hex = pad.colors[pad.slot];
    svEl.style.background =
      "linear-gradient(to top, #000 0%, rgba(0,0,0,0) 100%), linear-gradient(to right, #fff 0%, hsl(" +
      Math.round(pad.h) + " 100% 50%) 100%)";
    svCursor.style.left = (pad.s * 100).toFixed(2) + "%";
    svCursor.style.top = ((1 - pad.v) * 100).toFixed(2) + "%";
    svCursor.style.background = hex;
    svEl.setAttribute("aria-valuetext", hex.toUpperCase());
    if (document.activeElement !== hueEl) hueEl.value = String(Math.round(pad.h) % 360);
    hueEl.style.setProperty("--kh-hue", String(Math.round(pad.h)));
    if (!(opts.skipHex && document.activeElement === hexEl)) hexEl.value = hex.toUpperCase();
    nativeEl.value = hex;
    slotBtns.forEach((b) => {
      const on = b.dataset.slot === pad.slot;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", String(on));
      const dot = b.querySelector(".kh-slot-dot");
      if (dot) dot.style.background = pad.colors[b.dataset.slot];
    });
    modeBtns.forEach((b) => {
      const on = b.dataset.mode === pad.mode;
      b.classList.toggle("active", on);
      b.setAttribute("aria-pressed", String(on));
    });
    if (document.activeElement !== nameEl || opts.forceName) nameEl.value = pad.name || "";
    if (padPreview) {
      padPreview.style.background = "linear-gradient(110deg, " + pad.colors.bg + " 0 34%, " +
        pad.colors.accent + " 34% 67%, " + pad.colors.accent2 + " 67% 100%)";
    }
    updateEditChip();
  }

  function preloadPadFromActive() {
    const m = metaFor(current);
    if (m && m.custom && m.colors) {
      pad.colors = {
        accent: normHex(m.colors.accent) || stylesDefaults.accent,
        accent2: normHex(m.colors.accent2) || stylesDefaults.accent2,
        bg: normHex(m.colors.bg) || stylesDefaults.bg,
      };
      pad.mode = m.mode === "solid" ? "solid" : "glass";
      pad.editing = m.id;
      pad.name = m.name || "";
    } else {
      pad.colors = { accent: stylesDefaults.accent, accent2: stylesDefaults.accent2, bg: stylesDefaults.bg };
      pad.mode = "glass";
      pad.editing = "";
      pad.name = "";
    }
    loadSlot(pad.slot);
    syncPadInputs({ forceName: true });
  }

  function newStyle(preview) {
    pad.colors = { accent: stylesDefaults.accent, accent2: stylesDefaults.accent2, bg: stylesDefaults.bg };
    pad.mode = "glass";
    pad.editing = "";
    pad.name = "";
    padTouched = true;
    loadSlot(pad.slot);
    syncPadInputs({ forceName: true });
    setPadStatus("New style");
    if (preview !== false) schedulePreview();
  }

  function commitColor(source) {
    pad.colors[pad.slot] = hsvToHex(pad.h, pad.s, pad.v);
    padTouched = true;
    syncPadInputs({ skipHex: source === "hex" });
    schedulePreview();
  }

  function schedulePreview() {
    clearTimeout(previewTimer);
    previewTimer = setTimeout(runPreview, 70);
  }

  async function runPreview() {
    const a = api();
    if (!a || typeof a.preview_style !== "function") {
      setPadStatus("Preview needs the app bridge.", "error");
      return;
    }
    restoreSeq++;
    const seq = ++previewSeq;
    try {
      const res = await a.preview_style(pad.colors.accent, pad.colors.accent2, pad.colors.bg, pad.mode);
      if (seq !== previewSeq) return;
      if (res && res.ok && res.css) {
        previewActive = true;
        const mode = res.meta && res.meta.mode ? res.meta.mode : pad.mode;
        applyThemeCss(res.css, mode);
        setPadStatus("Live preview — not saved yet", "live");
      } else {
        setPadStatus((res && res.message) || "Couldn't preview those colours.", "error");
      }
    } catch (err) {
      if (seq === previewSeq) setPadStatus("Preview failed.", "error");
    }
  }

  function cancelPreview() {
    clearTimeout(previewTimer);
    previewSeq++;
    if (!previewActive) return;
    previewActive = false;
    setPadStatus("Preview reverted to the active style");
    restoreActive();
  }

  async function saveStyle() {
    if (saving) return;
    const a = api();
    if (!a || typeof a.save_style !== "function") {
      setPadStatus("Saving needs the app bridge.", "error");
      return;
    }
    const name = (nameEl.value || "").trim();
    if (!name) {
      setPadStatus("Give your style a name first.", "error");
      nameEl.focus();
      return;
    }
    clearTimeout(previewTimer);
    previewSeq++;
    restoreSeq++;
    saving = true;
    saveBtn.disabled = true;
    saveBtn.textContent = "Saving…";
    try {
      const res = await a.save_style(name, pad.colors.accent, pad.colors.accent2, pad.colors.bg, pad.mode, pad.editing || "");
      if (!res || !res.ok) {
        const msg = (res && res.message) || "Couldn't save the style.";
        setPadStatus(msg, "error");
        if (typeof showToast === "function") showToast(msg, "error");
        return;
      }
      current = res.theme || res.id || current;
      previewActive = false;
      pad.editing = res.id || "";
      pad.name = name;
      padTouched = false;
      if (Array.isArray(res.themes)) refreshMeta(res.themes);
      applyThemeCss(res.css, modeFor(current));
      renderActive();
      if (stylesView) renderStyles();
      setPadStatus("Saved and applied", "live");
      if (typeof showToast === "function") showToast(res.message || "Style saved and applied.", "success");
    } catch (err) {
      setPadStatus("Couldn't save the style.", "error");
      if (typeof showToast === "function") showToast("Couldn't save the style.", "error");
    } finally {
      saving = false;
      saveBtn.disabled = false;
      updateEditChip();
    }
  }

  function editStyle(id) {
    const m = metaFor(id);
    if (!m || !m.custom) return;
    const c = m.colors || {};
    pad.colors = {
      accent: normHex(c.accent) || stylesDefaults.accent,
      accent2: normHex(c.accent2) || stylesDefaults.accent2,
      bg: normHex(c.bg) || stylesDefaults.bg,
    };
    pad.mode = m.mode === "solid" ? "solid" : "glass";
    pad.editing = m.id;
    pad.name = m.name || "";
    padTouched = true;
    loadSlot(pad.slot);
    syncPadInputs({ forceName: true });
    setPadStatus("Editing " + (m.name || "style"), "live");
    schedulePreview();
    if (mainEl) mainEl.scrollTo({ top: 0, behavior: "smooth" });
  }

  function askDelete(id) {
    const m = metaFor(id);
    if (!m) return;
    const run = () => { doDelete(id); };
    if (typeof confirmDialog === "function") {
      confirmDialog("Delete style?", '"' + (m.name || id) + '" will be removed from your styles.', run, "Delete");
    } else {
      run();
    }
  }

  async function doDelete(id) {
    const a = api();
    if (!a || typeof a.delete_style !== "function") return;
    const wasPreview = previewActive;
    restoreSeq++;
    try {
      const res = await a.delete_style(id);
      if (!res || !res.ok) {
        if (typeof showToast === "function") showToast((res && res.message) || "Couldn't delete the style.", "error");
        return;
      }
      const switched = !!res.switched;
      current = res.theme || current;
      if (switched) {
        previewActive = false;
        applyThemeCss(res.css, modeFor(current));
        padTouched = false;
        pad.editing = "";
        preloadPadFromActive();
      } else if (pad.editing === id) {
        pad.editing = "";
        if (!wasPreview) {
          padTouched = false;
          preloadPadFromActive();
        } else {
          padTouched = true;
          syncPadInputs({ forceName: true });
        }
      }
      if (Array.isArray(res.themes)) refreshMeta(res.themes);
      renderActive();
      if (stylesView) renderStyles();
      setPadStatus("Style deleted", "live");
      if (typeof showToast === "function") showToast(res.message || "Style deleted.", "success");
    } catch (err) {
      if (typeof showToast === "function") showToast("Couldn't delete the style.", "error");
    }
  }

  /* ---------- Styles tab: DOM ---------- */
  function buildPadCard() {
    const card = mk("section", "styles-card styles-pad-card");

    const head = mk("div", "styles-card-head");
    const headLeft = mk("div", "styles-head-left");
    headLeft.append(mk("span", "styles-card-title", "Color pad"));
    padPreview = mk("span", "kh-pad-preview");
    padPreview.id = "khPadPreview";
    headLeft.appendChild(padPreview);
    editChip = mk("span", "styles-mode-chip", "New style");
    editChip.id = "khPadEditing";
    head.append(headLeft, editChip);

    const slots = mk("div", "kh-slots");
    slots.setAttribute("role", "group");
    slots.setAttribute("aria-label", "Colour slot");
    slotBtns = [];
    [["accent", "Accent"], ["accent2", "Highlight"], ["bg", "Background"]].forEach(([slot, label]) => {
      const b = mk("button", "kh-slot");
      b.type = "button";
      b.dataset.slot = slot;
      b.title = label;
      b.append(mk("span", "kh-slot-dot"), mk("span", "kh-slot-name", label));
      b.addEventListener("click", () => {
        if (pad.slot === slot) return;
        padTouched = true;
        loadSlot(slot);
        syncPadInputs();
      });
      slotBtns.push(b);
      slots.appendChild(b);
    });

    svEl = mk("div", "kh-sv");
    svEl.id = "khSv";
    svEl.tabIndex = 0;
    svEl.setAttribute("role", "slider");
    svEl.setAttribute("aria-label", "Saturation and brightness");
    svCursor = mk("div", "kh-sv-cursor");
    svEl.appendChild(svCursor);

    function setSVFromPointer(ev) {
      const r = svEl.getBoundingClientRect();
      if (!r.width || !r.height) return;
      pad.s = clamp01((ev.clientX - r.left) / r.width);
      pad.v = 1 - clamp01((ev.clientY - r.top) / r.height);
      padTouched = true;
      commitColor();
    }
    svEl.addEventListener("pointerdown", (ev) => {
      if (ev.button !== undefined && ev.button !== 0) return;
      svDragging = true;
      try { svEl.setPointerCapture(ev.pointerId); } catch (e) { /* older webview */ }
      setSVFromPointer(ev);
      ev.preventDefault();
    });
    svEl.addEventListener("pointermove", (ev) => { if (svDragging) setSVFromPointer(ev); });
    const endDrag = (ev) => {
      svDragging = false;
      try { svEl.releasePointerCapture(ev.pointerId); } catch (e) { /* ignore */ }
    };
    svEl.addEventListener("pointerup", endDrag);
    svEl.addEventListener("pointercancel", endDrag);
    svEl.addEventListener("keydown", (ev) => {
      const step = ev.shiftKey ? 0.1 : 0.02;
      let used = true;
      if (ev.key === "ArrowLeft") pad.s = clamp01(pad.s - step);
      else if (ev.key === "ArrowRight") pad.s = clamp01(pad.s + step);
      else if (ev.key === "ArrowUp") pad.v = clamp01(pad.v + step);
      else if (ev.key === "ArrowDown") pad.v = clamp01(pad.v - step);
      else used = false;
      if (used) {
        ev.preventDefault();
        padTouched = true;
        commitColor();
      }
    });

    const hueRow = mk("div", "kh-hue-row");
    hueEl = mk("input", "kh-hue");
    hueEl.type = "range";
    hueEl.min = "0";
    hueEl.max = "359";
    hueEl.step = "1";
    hueEl.setAttribute("aria-label", "Hue");
    hueEl.addEventListener("input", () => {
      pad.h = Number(hueEl.value) || 0;
      padTouched = true;
      commitColor();
    });
    hueRow.appendChild(hueEl);

    const colorRow = mk("div", "kh-color-row");
    const hexWrap = mk("label", "kh-hex-wrap");
    hexEl = mk("input", "kh-hex");
    hexEl.id = "khHex";
    hexEl.type = "text";
    hexEl.maxLength = 7;
    hexEl.spellcheck = false;
    hexEl.autocomplete = "off";
    hexEl.placeholder = "#8B5CF6";
    hexEl.setAttribute("aria-label", "Hex colour");
    hexWrap.appendChild(hexEl);
    nativeEl = mk("input", "kh-native");
    nativeEl.type = "color";
    nativeEl.setAttribute("aria-label", "Pick colour");
    colorRow.append(hexWrap, nativeEl);

    hexEl.addEventListener("input", () => {
      const norm = normHex(hexEl.value);
      if (!norm || norm === pad.colors[pad.slot]) return;
      pad.colors[pad.slot] = norm;
      const rgb = hexToRgb(norm);
      const hsv = rgbToHsv(rgb[0], rgb[1], rgb[2]);
      if (hsv.s > 0.003) pad.h = hsv.h;
      pad.s = hsv.s;
      pad.v = hsv.v;
      padTouched = true;
      syncPadInputs({ skipHex: true });
      schedulePreview();
    });
    hexEl.addEventListener("blur", () => { hexEl.value = pad.colors[pad.slot].toUpperCase(); });
    hexEl.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); hexEl.blur(); }
    });
    nativeEl.addEventListener("input", () => {
      const norm = normHex(nativeEl.value);
      if (!norm) return;
      pad.colors[pad.slot] = norm;
      const rgb = hexToRgb(norm);
      const hsv = rgbToHsv(rgb[0], rgb[1], rgb[2]);
      if (hsv.s > 0.003) pad.h = hsv.h;
      pad.s = hsv.s;
      pad.v = hsv.v;
      padTouched = true;
      syncPadInputs();
      schedulePreview();
    });

    const ideas = mk("div", "kh-ideas");
    ideas.appendChild(mk("span", "kh-field-label", "Quick palettes"));
    const ideaRow = mk("div", "kh-idea-row");
    IDEAS.forEach((idea) => {
      const b = mk("button", "kh-idea");
      b.type = "button";
      b.title = "Use " + idea.name + " colours";
      const dot = mk("span", "kh-idea-dot");
      dot.style.background = "linear-gradient(135deg, " + idea.colors.bg + " 0 30%, " +
        idea.colors.accent + " 30% 66%, " + idea.colors.accent2 + " 66% 100%)";
      b.append(dot, mk("span", "", idea.name));
      b.addEventListener("click", () => {
        pad.colors = { accent: idea.colors.accent, accent2: idea.colors.accent2, bg: idea.colors.bg };
        padTouched = true;
        loadSlot(pad.slot);
        syncPadInputs();
        schedulePreview();
      });
      ideaRow.appendChild(b);
    });
    ideas.appendChild(ideaRow);

    const modeField = mk("div", "kh-field");
    modeField.appendChild(mk("span", "kh-field-label", "Surface"));
    const modeBox = mk("div", "kh-mode");
    modeBox.setAttribute("role", "group");
    modeBox.setAttribute("aria-label", "Surface style");
    modeBtns = [];
    [["glass", "Frosted glass"], ["solid", "Solid"]].forEach(([mode, label]) => {
      const b = mk("button", "kh-mode-btn", label);
      b.type = "button";
      b.dataset.mode = mode;
      b.addEventListener("click", () => {
        if (pad.mode === mode) return;
        pad.mode = mode;
        padTouched = true;
        syncPadInputs();
        schedulePreview();
      });
      modeBtns.push(b);
      modeBox.appendChild(b);
    });
    modeField.appendChild(modeBox);

    const nameField = mk("div", "kh-field");
    nameField.appendChild(mk("span", "kh-field-label", "Style name"));
    const saveRow = mk("div", "kh-save-row");
    nameEl = mk("input", "kh-name");
    nameEl.id = "khStyleName";
    nameEl.type = "text";
    nameEl.maxLength = 28;
    nameEl.placeholder = "My style";
    nameEl.autocomplete = "off";
    nameEl.spellcheck = false;
    nameEl.setAttribute("aria-label", "Style name");
    nameEl.addEventListener("input", () => {
      pad.name = nameEl.value;
      padTouched = true;
    });
    nameEl.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter") { ev.preventDefault(); saveStyle(); }
    });
    saveBtn = mk("button", "btn btn-sm btn-solid kh-save-btn", "Save style");
    saveBtn.type = "button";
    saveBtn.id = "khStyleSave";
    saveBtn.addEventListener("click", () => { saveStyle(); });
    saveRow.append(nameEl, saveBtn);
    nameField.appendChild(saveRow);

    const foot = mk("div", "kh-pad-foot");
    padStatusEl = mk("span", "kh-pad-status", "Live preview");
    padStatusEl.id = "khPadStatus";
    resetBtn = mk("button", "btn btn-sm btn-ghost", "Reset");
    resetBtn.type = "button";
    resetBtn.id = "khPadReset";
    resetBtn.title = "Reset colours to defaults";
    resetBtn.addEventListener("click", () => {
      pad.colors = { accent: stylesDefaults.accent, accent2: stylesDefaults.accent2, bg: stylesDefaults.bg };
      pad.mode = "glass";
      padTouched = true;
      loadSlot(pad.slot);
      syncPadInputs();
      schedulePreview();
      setPadStatus("Reset to default colours");
    });
    cancelEditBtn = mk("button", "btn btn-sm btn-ghost", "New style");
    cancelEditBtn.type = "button";
    cancelEditBtn.id = "khPadNew";
    cancelEditBtn.hidden = true;
    cancelEditBtn.addEventListener("click", () => { newStyle(true); });
    foot.append(padStatusEl, resetBtn, cancelEditBtn);

    card.append(head, slots, svEl, hueRow, colorRow, ideas, modeField, nameField, foot);
    return card;
  }

  function styleTile(t, custom) {
    const tile = mk("div", "kh-style-tile" + (t.id === current ? " active" : ""));
    tile.dataset.id = t.id;
    const pick = mk("button", "kh-style-pick");
    pick.type = "button";
    pick.title = "Apply " + (t.name || t.id);

    const sw = mk("span", "kh-style-swatch");
    const s = t.swatch || {};
    const bg = s.bg || "#151619", surface = s.surface || "#24262b", accent = s.accent || "#f2b318";
    const accent2 = (t.colors && t.colors.accent2) || accent;
    sw.style.background = "linear-gradient(135deg, " + bg + " 0 36%, " + surface + " 36% 60%, " +
      accent + " 60% 82%, " + accent2 + " 82% 100%)";

    const info = mk("span", "kh-style-info");
    info.append(mk("span", "kh-style-name", t.name || t.id));
    info.appendChild(mk("span", "kh-style-tag", t.tagline || (t.custom ? "custom style" : "")));
    if (t.id === current) info.appendChild(mk("span", "kh-style-badge", "Active"));

    pick.append(sw, info);
    pick.addEventListener("click", () => { select(t.id); });
    tile.appendChild(pick);

    if (custom) {
      const actions = mk("div", "kh-style-actions");
      const edit = mk("button", "kh-mini", "Edit");
      edit.type = "button";
      edit.addEventListener("click", (ev) => { ev.stopPropagation(); editStyle(t.id); });
      const del = mk("button", "kh-mini kh-mini-danger", "Delete");
      del.type = "button";
      del.addEventListener("click", (ev) => { ev.stopPropagation(); askDelete(t.id); });
      actions.append(edit, del);
      tile.appendChild(actions);
    }
    return tile;
  }

  function renderStyles() {
    if (!stylesView) return;
    const cur = metaFor(current);
    if (activeChipName) activeChipName.textContent = cur ? cur.name : current;
    if (activeChipDot) {
      const s = (cur && cur.swatch) || {};
      activeChipDot.style.background = "linear-gradient(135deg, " + (s.bg || "#151619") + " 0 34%, " +
        (s.surface || "#24262b") + " 34% 60%, " + (s.accent || "#f2b318") + " 60% 100%)";
    }
    const presets = meta.filter((t) => !t.custom);
    const customs = meta.filter((t) => t.custom);
    if (presetGrid) presetGrid.replaceChildren(...presets.map((t) => styleTile(t, false)));
    if (customGrid) customGrid.replaceChildren(...customs.map((t) => styleTile(t, true)));
    if (customEmpty) customEmpty.hidden = customs.length > 0;
    if (customCount) customCount.textContent = customs.length + " / " + maxCustom;
    if (presetCount) presetCount.textContent = presets.length + " looks";
    updateEditChip();
  }

  function buildStylesView() {
    if (stylesView) return;
    const main = document.querySelector("main.main");
    if (!main) return;
    mainEl = main;

    stylesView = mk("div", "styles-view");
    stylesView.id = "stylesView";

    const head = mk("div", "styles-head");
    const headText = mk("div", "styles-head-text");
    headText.append(
      mk("div", "styles-kicker", "Appearance"),
      mk("h2", "styles-title", "Styles"),
      mk("p", "styles-sub", "Mix your own colours with the colour pad or start from a preset. Every change previews live across the whole app.")
    );
    activeChip = mk("div", "styles-active-chip");
    activeChip.title = "Active style";
    activeChipDot = mk("span", "kh-chip-dot");
    activeChipName = mk("b", "", current);
    activeChip.append(activeChipDot, mk("span", "", "Active"), activeChipName);
    head.append(headText, activeChip);

    const grid = mk("div", "styles-grid");
    grid.appendChild(buildPadCard());

    const right = mk("div", "styles-right");

    const customCard = mk("section", "styles-card");
    const customHead = mk("div", "styles-card-head");
    customHead.appendChild(mk("span", "styles-card-title", "Your styles"));
    customCount = mk("span", "styles-count", "0 / " + maxCustom);
    customHead.appendChild(customCount);
    customGrid = mk("div", "styles-style-grid");
    customGrid.id = "khCustomGrid";
    customEmpty = mk("div", "styles-empty", "No custom styles yet. Pick colours in the pad and save your first style.");
    customEmpty.id = "khCustomEmpty";
    customCard.append(customHead, customGrid, customEmpty);

    const presetCard = mk("section", "styles-card");
    const presetHead = mk("div", "styles-card-head");
    presetHead.appendChild(mk("span", "styles-card-title", "Presets"));
    presetCount = mk("span", "styles-count", "");
    presetHead.appendChild(presetCount);
    presetGrid = mk("div", "styles-style-grid");
    presetGrid.id = "khPresetGrid";
    presetCard.append(presetHead, presetGrid);

    right.append(customCard, presetCard);
    grid.appendChild(right);
    stylesView.append(head, grid);
    main.appendChild(stylesView);

    loadSlot("accent");
    syncPadInputs({ forceName: true });
    renderStyles();
  }

  function onEnterStyles() {
    if (!stylesView) return;
    renderStyles();
    if (!padTouched && !previewActive) preloadPadFromActive();
    loadStylesFromApi();
  }

  async function loadStylesFromApi() {
    const a = api();
    if (!a || typeof a.get_styles !== "function") return;
    try {
      const res = await a.get_styles();
      if (!res || !res.ok) return;
      if (res.defaults && typeof res.defaults === "object") {
        ["accent", "accent2", "bg"].forEach((k) => {
          const n = normHex(res.defaults[k]);
          if (n) stylesDefaults[k] = n;
        });
      }
      if (Number(res.max_custom) > 0) maxCustom = Number(res.max_custom);
      if (typeof res.active === "string") current = res.active;
      if (Array.isArray(res.themes)) refreshMeta(res.themes);
      if (!padTouched && !previewActive) preloadPadFromActive();
      renderStyles();
    } catch (e) { /* bridge not ready */ }
  }

  /* ---------- new shell: left rail sidebar + slim title strip + bento ---------- */
  const VIEW_TITLES = {
    simple: "Overview",
    advanced: "Control room",
    ranking: "Ranking",
    styles: "Styles studio",
  };

  function updateShellTitle(view) {
    const el = document.getElementById("khViewTitle");
    if (el) el.textContent = VIEW_TITLES[view] || VIEW_TITLES.simple;
  }

  function buildShell() {
    if (shellBuilt) return;
    shellBuilt = true;
    const body = document.body;
    const topbar = document.querySelector(".topbar");
    const main = document.querySelector("main.main");
    if (!topbar || !main) return;
    const brand = topbar.querySelector(".brand");
    const viewSwitch = document.querySelector(".view-switch");
    const refresh = document.getElementById("btnRefresh");
    const report = document.getElementById("btnReport");
    const pill = document.getElementById("overallPill");
    if (!brand || !viewSwitch || !pill) return;

    /* Brand says kevin hop, not openhop */
    const wordmark = brand.querySelector(".wordmark");
    if (wordmark) {
      wordmark.textContent = "";
      wordmark.append(mk("span", "", "kevin"), mk("b", "", "hop"));
    }
    const logo = brand.querySelector(".logo");
    if (logo) {
      logo.setAttribute("aria-label", "kevinhop");
      const letter = logo.querySelector("path:not(:first-child)");
      if (letter) {
        letter.setAttribute("d", "M34 52 L75 19 M48 45 L82 82");
        letter.setAttribute("stroke-width", "15");
        letter.setAttribute("stroke-linejoin", "miter");
      }
    }
    const versionEl = document.getElementById("appVersion");
    if (versionEl && window.__KH_VERSION__) {
      versionEl.textContent = "v" + String(window.__KH_VERSION__).replace(/^v/, "");
      versionEl.dataset.tip = "kevin hop " + versionEl.textContent;
    }
    if (window.__KH_VERSION__) document.title = "kevin hop " + String(window.__KH_VERSION__).replace(/^v/, "");

    body.classList.add("kh-shell");

    /* Move notices out of the bento so they stack cleanly above it */
    const layout = main.querySelector(".layout");
    if (layout) {
      const noticeList = document.getElementById("noticeList");
      const updateBar = document.getElementById("updateBar");
      if (noticeList) main.insertBefore(noticeList, layout);
      if (updateBar) main.insertBefore(updateBar, layout);
    }

    const side = mk("aside", "kh-side");
    side.id = "khSide";
    side.setAttribute("aria-label", "Sidebar");

    const brandBox = mk("div", "kh-side-brand");
    brandBox.appendChild(brand);
    side.appendChild(brandBox);

    const navSec = mk("div", "kh-side-sec kh-side-sec-nav");
    navSec.appendChild(mk("div", "kh-side-label", "Workspace"));
    const nav = mk("nav", "kh-side-nav");
    nav.setAttribute("aria-label", "Views");
    viewSwitch.querySelectorAll("button[data-set-view]").forEach((b) => {
      const sp = b.querySelector("span");
      const label = (sp && sp.textContent) || b.dataset.setView || "";
      if (!b.title) b.title = label;
      if (label && !b.getAttribute("aria-label")) b.setAttribute("aria-label", label);
    });
    nav.appendChild(viewSwitch);
    navSec.appendChild(nav);
    side.appendChild(navSec);

    const toolsSec = mk("div", "kh-side-sec kh-side-sec-tools");
    toolsSec.appendChild(mk("div", "kh-side-label", "Quick actions"));
    const tools = mk("div", "kh-side-tools");
    if (wrap) tools.appendChild(wrap);
    if (refresh) {
      refresh.classList.add("kh-side-btn");
      if (!refresh.title) refresh.title = "Refresh";
      refresh.setAttribute("aria-label", "Refresh");
      tools.appendChild(refresh);
    }
    if (report) {
      report.classList.add("kh-side-btn");
      if (!report.title) report.title = "Report a problem";
      tools.appendChild(report);
    }
    toolsSec.appendChild(tools);
    side.appendChild(toolsSec);

    const foot = mk("div", "kh-side-foot");
    foot.appendChild(mk("div", "kh-side-label", "Protection"));
    const dot = document.getElementById("overallDot");
    const text = document.getElementById("overallText");
    const master = document.getElementById("masterSwitch");
    if (dot || text) {
      const row = mk("div", "kh-side-status-row");
      if (dot) row.appendChild(dot);
      if (text) row.appendChild(text);
      if (master && master.parentNode === pill) master.after(row);
      else pill.appendChild(row);
    }
    foot.appendChild(pill);
    side.appendChild(foot);

    body.insertBefore(side, body.firstChild);

    const titleBox = mk("div", "kh-top-title");
    const kicker = mk("span", "kh-top-kicker", "kevin hop");
    const sep = mk("span", "kh-top-sep");
    const viewTitle = mk("span", "kh-top-view");
    viewTitle.id = "khViewTitle";
    titleBox.append(kicker, sep, viewTitle);
    topbar.insertBefore(titleBox, topbar.firstChild);
    const tr = topbar.querySelector(".top-right");
    if (tr && !tr.children.length) tr.hidden = true;
    updateShellTitle(body.dataset.view || "simple");
  }

  /* ---------- brand strings (stock UI says openhop) ---------- */
  function patchBrandStrings() {
    try {
      if (typeof STRINGS === "undefined") return;
      Object.keys(STRINGS).forEach((lang) => {
        const table = STRINGS[lang];
        if (!table || typeof table !== "object") return;
        Object.keys(table).forEach((key) => {
          if (key.indexOf("upd.") === 0 && typeof table[key] === "string") {
            table[key] = table[key].replace(/openhop/gi, "kevin hop");
          }
        });
      });
      if (STRINGS.en) {
        STRINGS.en["upd.title"] = "New update available: kevin hop {v}";
        STRINGS.en["upd.toast"] = "New update available: kevin hop {v}. Press Update now.";
        STRINGS.en["upd.restarting"] = "Updating. kevin hop will reopen by itself.";
      }
      if (STRINGS.es) {
        STRINGS.es["upd.title"] = "Nueva actualización disponible: kevin hop {v}";
      }
      applyHonestLimitStrings();
      refreshHonestStrings();
    } catch (e) { /* stock UI changed */ }
  }

  const HONEST_I18N_KEYS = new Set([
    "ctl.guard", "ctl.guardDesc", "ctl.resumeDesc",
    "ctl.newChat", "ctl.newChatDesc", "app.banner", "app.bannerDesc",
  ]);
  const HONEST_TIP_KEYS = new Set([
    "guard", "newChat", "tabGuard", "hideBanner", "hop", "autoResume",
  ]);

  /* Update only the strings we patched, without resetting dynamic UI text. */
  function refreshHonestStrings() {
    if (typeof t !== "function") return;
    document.querySelectorAll("[data-i18n]").forEach((el) => {
      const key = el.dataset.i18n;
      if (key && HONEST_I18N_KEYS.has(key)) el.textContent = t(key);
    });
    document.querySelectorAll("[data-tip]").forEach((el) => {
      const tipName = el.dataset.tip;
      if (!tipName || !HONEST_TIP_KEYS.has(tipName)) return;
      const tip = t("tip." + tipName);
      if (Array.isArray(tip)) {
        el.setAttribute("data-tip-title", tip[0]);
        el.setAttribute("data-tip-body", tip[1]);
        if (tip[2]) el.setAttribute("data-tip-tech", tip[2]);
        else el.removeAttribute("data-tip-tech");
      }
    });
  }

  /* Replace legacy auto-rotate wording with honest limit-handling copy. */
  function applyHonestLimitStrings() {
    if (typeof STRINGS === "undefined") return;
    const en = STRINGS.en;
    if (en) {
      en["ctl.guard"] = "Auto-rotate on limit (off)";
      en["ctl.guardDesc"] = "Automatic IP rotation on limits is off. kevin hop reports limits honestly; use Get a new IP for a manual hop.";
      en["ctl.resumeDesc"] = "After a manual compress, types the continue text in your chat so it keeps going.";
      en["tip.autoResume"] = ["Auto-continue", "After a manual compress, types the continue text in your OpenCode chat so the model keeps working."];
      en["ctl.newChat"] = "New chat at the limit (off)";
      en["ctl.newChatDesc"] = "Automatic new chats on limits are off. kevin hop reports limits honestly instead.";
      en["custom.guard"] = "Reconnect at the limit (off)";
      en["custom.guardDesc"] = "Automatic reconnects on limits are off. Use Get a new IP for a manual hop.";
      en["tip.guard"] = ["Auto-rotate on limit (off)", "Automatic IP rotation on limits is off. kevin hop detects your plan, shows quota and limits honestly, and keeps manual hops available."];
      en["tip.newChat"] = ["New chat at the limit (off)", "Automatic new chats on limits are off. kevin hop reports limits honestly instead."];
      en["tip.tabGuard"] = ["Activity log", "Limit detections and manual hops appear here."];
      en["log.empty.guard"] = "Nothing logged yet. Entries appear here when limits are detected or a manual hop runs.";
      en["app.banner"] = "Keep the chat box when the limit hits (off)";
      en["app.bannerDesc"] = "Automatic banner removal and OpenCode restarts on limits are off. kevin hop does not rotate IPs to bypass limits.";
      en["tip.hideBanner"] = ["Keep the chat box (off)", "Automatic banner removal and OpenCode restarts on limits are off. kevin hop reports limits honestly instead."];
      en["tip.hop"] = ["Get a new IP", "Manually gives OpenCode a new IP through WARP. Your chats are kept. Limits are never bypassed automatically."];
    }
    const es = STRINGS.es;
    if (es) {
      es["upd.title"] = "Nueva actualizaci\u00f3n disponible: kevin hop {v}";
      es["ctl.guard"] = "Cambiar de IP al llegar al l\u00edmite (off)";
      es["ctl.guardDesc"] = "El cambio autom\u00e1tico de IP al llegar al l\u00edmite est\u00e1 desactivado. kevin hop informa del l\u00edmite con honestidad; usa Conseguir una IP nueva para cambiar manualmente.";
      es["ctl.resumeDesc"] = "Despu\u00e9s de una compresi\u00f3n manual, escribe el texto de continuaci\u00f3n en tu chat para que siga.";
      es["tip.autoResume"] = ["Auto-continuar", "Despu\u00e9s de una compresi\u00f3n manual, escribe el texto de continuaci\u00f3n en tu chat de OpenCode para que el modelo siga trabajando."];
      es["ctl.newChat"] = "Chat nuevo al llegar al l\u00edmite (off)";
      es["ctl.newChatDesc"] = "Los chats nuevos autom\u00e1ticos al llegar al l\u00edmite est\u00e1n desactivados.";
      es["custom.guard"] = "Reconectar al llegar al l\u00edmite (off)";
      es["custom.guardDesc"] = "La reconexi\u00f3n autom\u00e1tica al llegar al l\u00edmite est\u00e1 desactivada.";
      es["tip.guard"] = ["Cambiar de IP al llegar al l\u00edmite (off)", "El cambio autom\u00e1tico de IP al llegar al l\u00edmite est\u00e1 desactivado. kevin hop detecta tu plan, muestra cuota y l\u00edmites con honestidad y deja el cambio manual disponible."];
      es["tip.newChat"] = ["Chat nuevo al llegar al l\u00edmite (off)", "Los chats nuevos autom\u00e1ticos al llegar al l\u00edmite est\u00e1n desactivados."];
      es["tip.tabGuard"] = ["Registro de actividad", "Aqu\u00ed aparecen las detecciones de l\u00edmite y los cambios manuales de IP."];
      es["log.empty.guard"] = "A\u00fan no hay nada. Aqu\u00ed aparecer\u00e1 cuando se detecte un l\u00edmite o se haga un cambio manual de IP.";
      es["app.banner"] = "Mantener la caja del chat al llegar al l\u00edmite (off)";
      es["app.bannerDesc"] = "La ocultaci\u00f3n autom\u00e1tica del aviso y los reinicios de OpenCode al llegar al l\u00edmite est\u00e1n desactivados. kevin hop no rota IPs para saltarse l\u00edmites.";
      es["tip.hideBanner"] = ["Mantener la caja del chat (off)", "La ocultaci\u00f3n autom\u00e1tica del aviso y los reinicios de OpenCode al llegar al l\u00edmite est\u00e1n desactivados."];
    }
  }

  function disableAutoLimitToggles() {
    try {
      const guard = document.getElementById("chkGuard");
      if (guard) {
        guard.disabled = true;
        guard.checked = false;
        guard.title = "Automatic IP rotation on limits is off";
      }
      const newChat = document.getElementById("chkNewChat");
      if (newChat) {
        newChat.disabled = true;
        newChat.checked = false;
        newChat.title = "Automatic new chats on limits are off";
      }
      const hideBanner = document.getElementById("chkHideBanner");
      if (hideBanner) {
        hideBanner.disabled = true;
        hideBanner.checked = false;
        hideBanner.title = "Automatic banner removal and OpenCode restarts on limits are off";
      }
    } catch (e) { /* stock UI changed */ }
  }

  /* ---------- OpenCode plan & honest quota card ---------- */
  let planCard = null;
  let planLast = null;
  let planSelect = null;
  let planBadge = null;
  let planSource = null;
  let planHint = null;
  let planLimitBox = null;
  let planUsageBox = null;
  let planPolicy = null;
  let planRefreshBtn = null;
  let planNotify = null;

  const PLAN_WINDOW_LABELS = {
    rolling: "5-hour rolling",
    weekly: "Weekly",
    monthly: "Monthly",
  };

  function planResetText(ts) {
    const n = Number(ts) || 0;
    if (!n) return "";
    try {
      return new Date(n * 1000).toLocaleString(undefined, {
        weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
      });
    } catch (e) {
      return "";
    }
  }

  function planLimitTitle(kind) {
    if (kind === "free_limit") return "Free limit reached";
    if (kind === "go_usage") return "Go usage limit reached";
    if (kind === "rate_limit") return "Rate limited by OpenCode";
    if (kind === "quota") return "Quota reached";
    return "OpenCode limit reached";
  }

  function planLimitDetail(limit) {
    const kind = (limit && limit.kind) || "unknown";
    const reset = planResetText(limit && limit.resets_at);
    if (kind === "free_limit") {
      return "OpenCode's free usage limit was reached. Wait for the daily reset" +
        (reset ? " (" + reset + ")" : "") +
        ", switch to another option OpenCode offers, or use a free model when available. kevin hop does not rotate IPs to bypass limits.";
    }
    if (kind === "go_usage") {
      return "Your OpenCode Go usage limit was reached. Wait for the reset" +
        (reset ? " (" + reset + ")" : "") +
        ", switch to a free model, or enable \"Use balance\" in OpenCode. kevin hop does not rotate IPs to bypass limits.";
    }
    if (kind === "rate_limit") {
      return "OpenCode reported a rate limit (HTTP 429). Wait a moment and try again. kevin hop does not rotate IPs to bypass limits.";
    }
    if (kind === "quota") {
      return "OpenCode reported an exhausted quota or balance. Check your plan or balance in OpenCode." +
        (reset ? " Reset: " + reset + "." : "") +
        " kevin hop does not rotate IPs to bypass limits.";
    }
    return "OpenCode reported a limit. Check OpenCode for the reset time or switch options. kevin hop does not rotate IPs to bypass limits.";
  }

  function planSourceText(plan) {
    const src = String((plan && plan.source) || "");
    if (src === "manual") return "manual override";
    if (src === "api") return "via official usage API";
    if (src === "auth") return "no OpenCode API key found";
    if (src === "network") return "usage API unreachable";
    if (src === "startup") return "checking...";
    return "local detection";
  }

  function buildPlanCard() {
    if (planCard) return;
    const main = document.querySelector("main.main");
    if (!main) return;
    const layout = main.querySelector(".layout");
    if (!layout) return;

    planCard = mk("section", "kh-plan-card");
    planCard.id = "khPlanCard";
    planCard.setAttribute("aria-label", "OpenCode plan and quota");

    const head = mk("div", "kh-plan-head");
    const titleBox = mk("div", "kh-plan-titlebox");
    titleBox.appendChild(mk("div", "kh-plan-kicker", "OpenCode plan"));
    const titleRow = mk("div", "kh-plan-title-row");
    planBadge = mk("span", "kh-plan-badge is-unknown", "Unknown");
    planBadge.id = "khPlanBadge";
    planSource = mk("span", "kh-plan-source", "");
    planSource.id = "khPlanSource";
    titleRow.append(planBadge, planSource);
    titleBox.appendChild(titleRow);
    head.appendChild(titleBox);

    const actions = mk("div", "kh-plan-actions");
    planSelect = mk("select", "kh-plan-select");
    planSelect.id = "khPlanOverride";
    planSelect.title = "Plan override";
    [
      ["auto", "Auto-detect"],
      ["free", "Free"],
      ["go", "Go"],
      ["go_plus", "Go Plus"],
      ["go_teams", "Go Teams"],
      ["unlimited", "Unlimited / paid"],
    ].forEach(([value, label]) => {
      const opt = mk("option", "", label);
      opt.value = value;
      planSelect.appendChild(opt);
    });
    planSelect.addEventListener("change", async () => {
      const a = api();
      if (!a) return;
      try {
        const res = await a.set_app_setting("plan_override", planSelect.value);
        if (res && res.plan) renderPlan(res.plan);
        else await syncPlanFromApi();
      } catch (e) { /* bridge not ready */ }
    });
    planRefreshBtn = mk("button", "kh-plan-btn", "Refresh");
    planRefreshBtn.id = "khPlanRefresh";
    planRefreshBtn.type = "button";
    planRefreshBtn.addEventListener("click", async () => {
      const a = api();
      if (!a || typeof a.get_plan !== "function") return;
      planRefreshBtn.disabled = true;
      planRefreshBtn.textContent = "Checking...";
      try {
        if (typeof a.refresh_plan === "function") await a.refresh_plan();
        else await a.get_plan(true);
      } catch (e) { /* bridge not ready */ }
      const poll = async (left) => {
        try {
          const p = await a.get_plan(false);
          if (p) renderPlan(p);
          if (left > 0 && p && p.refreshing) {
            setTimeout(() => poll(left - 1), 1500);
            return;
          }
        } catch (e) { /* bridge not ready */ }
        planRefreshBtn.disabled = false;
        planRefreshBtn.textContent = "Refresh";
      };
      setTimeout(() => poll(4), 1200);
    });
    planNotify = document.createElement("label");
    planNotify.className = "kh-plan-notify";
    planNotify.title = "Native Windows notification when a new limit is reported";
    const planNotifyBox = document.createElement("input");
    planNotifyBox.type = "checkbox";
    planNotifyBox.id = "khPlanNotify";
    planNotifyBox.checked = true;
    planNotifyBox.addEventListener("change", async () => {
      const a = api();
      if (!a || typeof a.set_app_setting !== "function") return;
      try {
        const res = await a.set_app_setting("notify_limits", planNotifyBox.checked);
        if (res && res.ok === false) planNotifyBox.checked = !planNotifyBox.checked;
      } catch (e) { /* bridge not ready */ }
    });
    planNotify.append(planNotifyBox, mk("span", "", "Limit alerts"));
    actions.append(planNotify, planSelect, planRefreshBtn);
    head.appendChild(actions);
    planCard.appendChild(head);

    planHint = mk("div", "kh-plan-hint", "");
    planHint.id = "khPlanHint";
    planCard.appendChild(planHint);

    planLimitBox = mk("div", "kh-plan-limit");
    planLimitBox.id = "khPlanLimit";
    planLimitBox.hidden = true;
    planCard.appendChild(planLimitBox);

    planUsageBox = mk("div", "kh-plan-usage");
    planUsageBox.id = "khPlanUsage";
    planCard.appendChild(planUsageBox);

    planPolicy = mk("div", "kh-plan-policy", "Automatic WARP hops on limits: off · Manual hop stays available");
    planPolicy.id = "khPlanPolicy";
    planCard.appendChild(planPolicy);

    main.insertBefore(planCard, layout);
  }

  function renderPlanUsage(plan) {
    if (!planUsageBox) return;
    planUsageBox.replaceChildren();
    const usage = (plan && plan.usage) || {};
    const rows = [];
    ["rolling", "weekly", "monthly"].forEach((key) => {
      const win = usage[key];
      if (!win || typeof win !== "object") return;
      const row = mk("div", "kh-plan-row");
      const label = mk("span", "kh-plan-row-label", PLAN_WINDOW_LABELS[key] || key);
      const bar = mk("span", "kh-plan-bar");
      const fill = mk("span", "kh-plan-bar-fill" + (win.limited ? " is-limited" : ""));
      const pct = Math.max(0, Math.min(100, Number(win.percent) || 0));
      fill.style.width = pct + "%";
      bar.appendChild(fill);
      const val = mk("span", "kh-plan-row-val", pct.toFixed(pct % 1 ? 1 : 0) + "%");
      const state = mk("span", "kh-plan-row-state" + (win.limited ? " is-limited" : ""),
        win.limited ? "limit reached" : (win.status || "ok"));
      const reset = planResetText(win.resets_at);
      const meta = mk("span", "kh-plan-row-reset", reset ? "resets " + reset : "");
      row.append(label, bar, val, state, meta);
      rows.push(row);
    });
    if (rows.length) {
      rows.forEach((row) => planUsageBox.appendChild(row));
      return;
    }
    const planId = String((plan && plan.plan) || "unknown");
    let msg = "";
    if (plan && plan.usage_error) {
      msg = "Usage check: " + plan.usage_error;
    } else if (planId === "go" || planId === "go_plus" || planId === "go_teams") {
      msg = "No official usage data returned for this key yet.";
    } else if (planId === "free") {
      msg = "Free plan has no Go usage endpoint. Limits appear here when OpenCode reports them.";
    } else if (planId === "unlimited") {
      msg = "Paid/unlimited plan selected. No quota polling is applied.";
    } else {
      msg = "Plan not detected. Pick your plan above if auto-detection cannot identify it.";
    }
    planUsageBox.appendChild(mk("div", "kh-plan-empty", msg));
  }

  function renderPlan(plan) {
    if (!planCard || !plan) return;
    planLast = plan;
    const planId = String(plan.plan || "unknown");
    if (planBadge) {
      planBadge.textContent = plan.label || "Unknown";
      planBadge.className = "kh-plan-badge " +
        (plan.paid ? "is-paid" : planId === "free" ? "is-free" : "is-unknown") +
        (plan.limit_active ? " is-limited" : "");
    }
    if (planSource) planSource.textContent = planSourceText(plan);
    if (planNotify && typeof plan.notify_limits === "boolean") {
      const box = document.getElementById("khPlanNotify");
      if (box && document.activeElement !== box) box.checked = plan.notify_limits;
    }
    if (planSelect && document.activeElement !== planSelect) {
      const want = String(plan.override || "auto");
      planSelect.value = Array.from(planSelect.options).some((o) => o.value === want) ? want : "auto";
    }
    if (planHint) {
      const hint = String(plan.hint || "");
      planHint.textContent = hint + (plan.usage_error ? " " + plan.usage_error : "");
    }
    if (planLimitBox) {
      const limit = plan.limit || {};
      if (limit.active) {
        planLimitBox.hidden = false;
        planLimitBox.replaceChildren();
        const head = mk("div", "kh-plan-limit-head");
        head.append(
          mk("strong", "kh-plan-limit-title", planLimitTitle(limit.kind)),
          mk("span", "kh-plan-limit-count", limit.count ? "seen " + limit.count + "x" : "")
        );
        const body = mk("div", "kh-plan-limit-body", planLimitDetail(limit));
        planLimitBox.append(head, body);
      } else {
        planLimitBox.hidden = true;
        planLimitBox.replaceChildren();
      }
    }
    renderPlanUsage(plan);
    if (planPolicy) {
      planPolicy.textContent = "Automatic WARP hops on limits: off · Manual hop stays available";
    }
  }

  async function syncPlanFromApi() {
    const a = api();
    if (!a || typeof a.get_plan !== "function") return;
    try {
      const plan = await a.get_plan(false);
      if (plan) renderPlan(plan);
    } catch (e) { /* bridge not ready */ }
  }

  function installPlanHook() {
    if (typeof window.renderState !== "function" || window.__khPlanHooked) return;
    const orig = window.renderState;
    window.renderState = function (s) {
      const out = orig.apply(this, arguments);
      try { if (s && s.plan) renderPlan(s.plan); } catch (e) { /* plan card must never break the UI */ }
      try { disableAutoLimitToggles(); } catch (e) { /* stock UI changed */ }
      return out;
    };
    window.__khPlanHooked = true;
  }

  /* ---------- boot ---------- */
  function init() {
    patchBrandStrings();
    build();
    addStylesViewButton();
    buildStylesView();
    buildShell();
    buildPlanCard();
    installPlanHook();
    disableAutoLimitToggles();
    installViewSwitch();
    restoreStoredView();
    syncFromApi();
    syncPlanFromApi();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
  window.addEventListener("pywebviewready", () => {
    installPlanHook();
    syncFromApi();
    syncPlanFromApi();
  });
  window.khPlan = {
    state: () => planLast,
    refresh: () => syncPlanFromApi(),
  };

  window.khThemes = {
    open,
    close,
    set: select,
    current: () => current,
    list: () => meta.map((m) => m.id),
    openStyles: () => { if (window.setView) window.setView("styles"); },
    refresh: syncFromApi,
  };
  window.khStyles = {
    open: () => { if (window.setView) window.setView("styles"); },
    pad: () => ({ h: pad.h, s: pad.s, v: pad.v, slot: pad.slot, mode: pad.mode, editing: pad.editing, name: pad.name, colors: Object.assign({}, pad.colors) }),
    setPad: (colors, mode) => {
      if (colors) {
        ["accent", "accent2", "bg"].forEach((k) => {
          const n = normHex(colors[k]);
          if (n) pad.colors[k] = n;
        });
      }
      if (mode === "glass" || mode === "solid") pad.mode = mode;
      padTouched = true;
      loadSlot(pad.slot);
      syncPadInputs();
      schedulePreview();
    },
    save: saveStyle,
    edit: editStyle,
    remove: doDelete,
    preview: runPreview,
  };
})();

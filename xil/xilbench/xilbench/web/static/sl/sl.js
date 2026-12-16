// xilbench – Simulink-style view. Uses the same API as the classic dashboard.
// Model layout (blocks, lines, dashboard, charts) comes from layout.simulink of /api/meta.
"use strict";

const NS = "http://www.w3.org/2000/svg";
const COLORS = ["#ffd400", "#00c8ff", "#ff5c8a", "#5cff7a", "#ff9f1a", "#b28bff", "#ffffff", "#3dd6c9"];
const SDI_COLORS = ["#0072bd", "#d95319", "#edb120", "#7e2f8e", "#77ac30", "#4dbeee", "#a2142f", "#333333"];
const S = {
  meta: null, model: null, sig: {}, running: false, t: 0, benchId: null, replay: null, speed: 1,
  showValues: true, selected: null, view: "model", stopTime: Infinity, events: [],
  refs: { vlabels: [], shows: [], dash: [], lines: [] }, vb: null,
  runs: [], cur: null, lastT: null, maxSamples: 15000,
  scopes: [], charts: [], chartPrev: {}, tests: null, testsVersion: null,
  tm: { sel: null, open: new Set(["root"]), speed: 1 },
  srv: { on: false, runs: [], busy: false },
  sdi: { tab: "inspect", layout: 1, plots: [[]], selPlot: 0, filter: "", open: new Set(), cmp: null, cmpSel: null },
  seqWin: null,
};

const $ = (s, e = document) => e.querySelector(s);
function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") e.className = v; else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids) if (k !== null && k !== undefined && k !== false) e.append(k);
  return e;
}
function sv(tag, attrs = {}, ...kids) {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined) continue;
    if (k === "class") e.setAttribute("class", v); else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
  }
  for (const k of kids) if (k) e.append(k);
  return e;
}
async function api(path, body) {
  const r = await fetch(path, body !== undefined ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  let j = {}; try { j = await r.json(); } catch (e) {}
  if (!r.ok) diag(`${path}: ${j.error || r.status}`, "error");
  return j;
}
function fmt(v, spec = {}) {
  if (v === undefined) return "–";
  if (v === null) return "NaN";
  if (spec.enum) { const n = spec.enum[String(Math.round(v))]; if (n !== undefined) return n; }
  if (typeof v === "number") {
    const d = spec.digits !== undefined ? spec.digits : (Number.isInteger(v) ? 0 : Math.abs(v) >= 100 ? 1 : Math.abs(v) >= 1 ? 2 : 3);
    return v.toFixed(d) + (spec.unit ? " " + spec.unit : "");
  }
  return String(v);
}
function diag(text, level = "info") {
  const t = S.t !== undefined ? S.t.toFixed(3) : "";
  S.events.push({ t, text, level });
  const b = $("#diag-body");
  b.append(el("div", { class: level, text: `[${t.padStart(9)}] ${text}` }));
  while (b.childNodes.length > 400) b.firstChild.remove();
  b.scrollTop = b.scrollHeight;
  $("#diag-count").textContent = `(${S.events.length})`;
}

// =====================================================================================
// Model canvas
// =====================================================================================
function block(id) { return S.model.blocks.find(b => b.id === id); }
function portPos(b, kind, name) {
  const list = b[kind] || [];
  const i = list.indexOf(name);
  return { x: kind === "in" ? b.x : b.x + b.w, y: b.y + (i + 1) * b.h / (list.length + 1) };
}
function route(ln) {
  const [fb, fp] = ln.from.split("."), [tb, tp] = ln.to.split(".");
  const a = portPos(block(fb), "out", fp), z = portPos(block(tb), "in", tp);
  if (ln.viaY !== undefined) {
    const ox = ln.outX ?? a.x + 20, ix = ln.inX ?? z.x - 20;
    return { pts: [[a.x, a.y], [ox, a.y], [ox, ln.viaY], [ix, ln.viaY], [ix, z.y], [z.x, z.y]], a, z };
  }
  const mx = ln.midX ?? (a.x + z.x) / 2;
  return { pts: [[a.x, a.y], [mx, a.y], [mx, z.y], [z.x, z.y]], a, z };
}
const ptsToD = pts => "M" + pts.map(p => p.join(" ")).join(" L");

function renderModel() {
  const m = S.model, svg = $("#canvas");
  svg.replaceChildren();
  S.refs = { vlabels: [], shows: [], dash: [], lines: [] };
  const defs = sv("defs", {}, sv("pattern", { id: "grid", width: 20, height: 20, patternUnits: "userSpaceOnUse" },
    sv("circle", { cx: 1, cy: 1, r: 0.9, fill: "#d9dee5" })));
  const world = sv("g", { id: "world" });
  svg.append(defs, sv("rect", { x: -4000, y: -4000, width: 9000, height: 9000, fill: "url(#grid)", class: "bg" }), world);

  // dashboard area frame
  if (m.dashboard && m.dashboard.length) {
    const xs = m.dashboard.map(d => d.x), ys = m.dashboard.map(d => d.y);
    const x0 = Math.min(...xs) - 14, y0 = Math.min(...ys) - 26;
    const x1 = Math.max(...m.dashboard.map(d => d.x + (d.w || 90))) + 14, y1 = Math.max(...m.dashboard.map(d => d.y + (d.h || 60))) + 12;
    world.append(sv("rect", { x: x0, y: y0, width: x1 - x0, height: y1 - y0, class: "dash-area", rx: 6 }),
      sv("text", { x: x0 + 8, y: y0 + 15, class: "dash-area-title", text: "Dashboard  (connect mode – bound to signals, no wires)" }));
  }
  // lines first (below blocks)
  for (const ln of m.lines) {
    const r = route(ln);
    const g = sv("g", { class: "lnk" });
    const d = ptsToD(r.pts);
    const path = sv("path", { d, class: "ln" + (ln.bus ? " bus" : "") });
    g.append(path);
    if (ln.bus) g.append(sv("path", { d, class: "ln bus-inner" }));
    const z = r.z;
    g.append(sv("polygon", { points: `${z.x - 7},${z.y - 4} ${z.x},${z.y} ${z.x - 7},${z.y + 4}`, class: "ln-arrow" }));
    // label & value label on the first horizontal segment (or the longest one)
    let best = 0, bl = -1;
    for (let i = 0; i < r.pts.length - 1; i++) {
      const [p, q] = [r.pts[i], r.pts[i + 1]];
      if (p[1] === q[1] && Math.abs(q[0] - p[0]) > bl) { bl = Math.abs(q[0] - p[0]); best = i; }
    }
    const [p, q] = [r.pts[best], r.pts[best + 1]];
    const lx = (p[0] + q[0]) / 2, ly = p[1];
    if (ln.label) g.append(sv("text", { x: lx, y: ly - 7, "text-anchor": "middle", class: "ln-label", text: ln.label }));
    g.addEventListener("click", e => { e.stopPropagation(); select({ kind: "line", ln }); });
    world.append(g);
    S.refs.lines.push({ ln, path });
    if (ln.sig && !ln.hideValue) {
      const vg = sv("g", { class: "vlabel" });
      const rect = sv("rect", { x: lx - 30, y: ly + 3, width: 60, height: 13, rx: 2 });
      const tx = sv("text", { x: lx, y: ly + 13, "text-anchor": "middle", text: "–" });
      vg.append(rect, tx);
      world.append(vg);
      S.refs.vlabels.push({ ln, g: vg, rect, tx, cx: lx });
    }
  }
  // blocks
  for (const b of m.blocks) {
    const g = sv("g", { class: `blk ${b.type}`, transform: `translate(${b.x},${b.y})`, "data-id": b.id });
    g.append(sv("rect", { class: "body", width: b.w, height: b.h, rx: b.type === "dut" ? 2 : 3 }));
    (b.in || []).forEach((p, i) => {
      const y = (i + 1) * b.h / (b.in.length + 1);
      g.append(sv("polygon", { class: "port", points: `0,${y - 4} 6,${y} 0,${y + 4}` }),
        sv("text", { class: "pname", x: 9, y: y + 3.5, text: p }));
    });
    (b.out || []).forEach((p, i) => {
      const y = (i + 1) * b.h / (b.out.length + 1);
      g.append(sv("polygon", { class: "port", points: `${b.w},${y - 4} ${b.w + 6},${y} ${b.w},${y + 4}` }),
        sv("text", { class: "pname", x: b.w - 9, y: y + 3.5, "text-anchor": "end", text: p }));
    });
    if (b.type === "dut") {
      g.append(sv("text", { class: "bname", x: b.w / 2, y: 22, "text-anchor": "middle", "font-weight": "600", text: b.title }),
        sv("text", { class: "bsub", x: b.w / 2, y: 37, "text-anchor": "middle", text: b.subtitle || "" }),
        sv("text", { class: "badge", x: b.w - 8, y: b.h - 8, "text-anchor": "end", text: "⬚ Model reference · look under mask ▸" }));
      const sh = sv("g", { class: "show" });
      (b.show || []).forEach(([k, sig, en], i) => {
        const y = 70 + i * 19;
        const v = sv("text", { x: 150, y, text: "–" });
        sh.append(sv("text", { x: 72, y, class: "k", text: k }), v);
        S.refs.shows.push({ sig, en, v });
      });
      g.append(sh);
    } else {
      if (b.icon) g.append(sv("text", { class: "icon", x: b.w / 2, y: b.h / 2 + 2, "text-anchor": "middle", text: b.icon }));
      if (b.type === "testseq") g.append(sv("text", { class: "icon", x: b.w / 2, y: b.h / 2 + 2, "text-anchor": "middle", text: "≡ Seq" }));
      if (b.subtitle) g.append(sv("text", { class: "bsub", x: b.w / 2, y: b.h / 2 + 18, "text-anchor": "middle", text: b.subtitle }));
    }
    // Simulink puts the block name under the block
    g.append(sv("text", { class: "bname", x: b.w / 2, y: b.h + 15, "text-anchor": "middle", text: b.type === "dut" ? "" : b.title }));
    g.addEventListener("click", e => { e.stopPropagation(); select({ kind: "block", b }); });
    g.addEventListener("dblclick", e => { e.stopPropagation(); openBlock(b); });
    world.append(g);
  }
  // dashboard blocks
  for (const d of m.dashboard || []) world.append(renderDash(d));
  svg.addEventListener("click", () => select(null));
  if (!S.vb) fitView(); else applyVB();
}

function renderDash(d) {
  const g = sv("g", { class: "dash", transform: `translate(${d.x},${d.y})` });
  const ref = { d, g };
  if (d.type === "lamp") {
    ref.lamp = sv("circle", { cx: 30, cy: 16, r: 13, class: "lamp off" });
    g.append(sv("rect", { class: "frame", width: 60, height: 50 }), ref.lamp,
      sv("text", { class: "dtitle", x: 30, y: 44, "text-anchor": "middle", text: d.title }));
  } else if (d.type === "display") {
    ref.val = sv("text", { class: "dval", x: 45, y: 24, "text-anchor": "middle", text: "–" });
    g.append(sv("rect", { class: "frame", width: 90, height: 48 }), ref.val,
      sv("text", { class: "dtitle", x: 45, y: 42, "text-anchor": "middle", text: d.title }));
  } else if (d.type === "switch") {
    ref.track = sv("rect", { class: "swtrack", x: 25, y: 8, width: 42, height: 20, rx: 10 });
    ref.knob = sv("circle", { class: "swknob", cx: 35, cy: 18, r: 8 });
    g.append(sv("rect", { class: "frame", width: 92, height: 54 }), ref.track, ref.knob,
      sv("text", { class: "dtitle", x: 46, y: 46, "text-anchor": "middle", text: d.title }));
    g.addEventListener("click", e => { e.stopPropagation(); api("/api/set", { path: d.param, value: !S.sig[d.param] }); });
  } else if (d.type === "slider") {
    const w = d.w || 200;
    ref.knob = sv("rect", { class: "slknob", x: 10, y: 10, width: 10, height: 20, rx: 2 });
    ref.val = sv("text", { class: "dtitle", x: w - 8, y: 46, "text-anchor": "end", text: "" });
    g.append(sv("rect", { class: "frame", width: w, height: 54 }), sv("line", { class: "sltrack", x1: 15, y1: 20, x2: w - 15, y2: 20 }),
      ref.knob, sv("text", { class: "dtitle", x: 8, y: 46, text: d.title }), ref.val);
    const toVal = cx => d.min + (d.max - d.min) * Math.min(1, Math.max(0, (cx - 15) / (w - 30)));
    ref.drag = false;
    ref.knob.addEventListener("pointerdown", e => {
      e.stopPropagation(); ref.drag = true; ref.knob.setPointerCapture(e.pointerId);
    });
    ref.knob.addEventListener("pointermove", e => {
      if (!ref.drag) return;
      const p = svgPoint(e); const v = Math.round(toVal(p.x - d.x));
      ref.pending = v; placeSlider(ref, v); ref.val.textContent = v;
    });
    ref.knob.addEventListener("pointerup", () => {
      ref.drag = false; if (ref.pending !== undefined) api("/api/set", { path: d.param, value: ref.pending });
    });
  } else if (d.type === "scope") {
    const w = d.w || 200, h = d.h || 110;
    ref.lines = d.sigs.map((s, i) => sv("polyline", { fill: "none", stroke: COLORS[i % COLORS.length], "stroke-width": 1.3 }));
    g.append(sv("rect", { class: "frame", width: w, height: h + 18 }), sv("rect", { class: "scope-bg", x: 4, y: 4, width: w - 8, height: h - 8 }),
      ...ref.lines, sv("text", { class: "dtitle", x: w / 2, y: h + 12, "text-anchor": "middle", text: d.title + "  (double-click)" }));
    g.addEventListener("dblclick", e => { e.stopPropagation(); openScope(d.title, d.sigs); });
  }
  g.addEventListener("click", e => { if (d.type !== "switch") { e.stopPropagation(); select({ kind: "dash", d }); } });
  S.refs.dash.push(ref);
  return g;
}
function placeSlider(ref, v) {
  const d = ref.d, w = d.w || 200;
  const f = (v - d.min) / (d.max - d.min);
  ref.knob.setAttribute("x", 15 + f * (w - 30) - 5);
}

function updateModel() {
  for (const r of S.refs.vlabels) {
    r.g.style.display = S.showValues ? "" : "none";
    if (!S.showValues) continue;
    const v = S.sig[r.ln.sig];
    const txt = fmt(v, { enum: r.ln.enum, unit: r.ln.unit });
    r.tx.textContent = txt;
    const w = Math.max(30, txt.length * 6.2 + 8);
    r.rect.setAttribute("x", r.cx - w / 2); r.rect.setAttribute("width", w);
  }
  for (const r of S.refs.lines) {
    const ln = r.ln;
    const on = ln.sig && ln.sig.startsWith("io.") && !!S.sig[ln.sig];
    r.path.classList.toggle("on", on);
  }
  for (const r of S.refs.shows) r.v.textContent = fmt(S.sig[r.sig], { enum: r.en || undefined });
  for (const r of S.refs.dash) {
    const d = r.d;
    if (d.type === "lamp") {
      const v = S.sig[d.sig]; const cls = d.map[String(Math.round(v))] || "off";
      r.lamp.setAttribute("class", "lamp " + cls);
    } else if (d.type === "display") r.val.textContent = fmt(S.sig[d.sig], { digits: d.digits });
    else if (d.type === "switch") {
      const on = !!S.sig[d.param];
      r.track.setAttribute("class", "swtrack" + (on ? " on" : "")); r.knob.setAttribute("cx", on ? 57 : 35);
    } else if (d.type === "slider") {
      if (!r.drag) { const v = S.sig[d.param]; if (typeof v === "number") { placeSlider(r, v); r.val.textContent = v; } }
    } else if (d.type === "scope") drawMiniScope(r);
  }
}
function drawMiniScope(r) {
  const d = r.d, w = (d.w || 200) - 8, h = (d.h || 110) - 8, run = S.cur;
  if (!run || run.t.length < 2) return;
  const n = run.t.length, t1 = run.t[n - 1], t0 = t1 - 20;
  let i0 = n - 1; while (i0 > 0 && run.t[i0 - 1] >= t0) i0--;
  let lo = Infinity, hi = -Infinity;
  for (const s of d.sigs) { const a = run.data[s]; if (!a) continue; for (let i = i0; i < n; i++) { const v = a[i]; if (v != null) { if (v < lo) lo = v; if (v > hi) hi = v; } } }
  if (!isFinite(lo)) return; if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
  d.sigs.forEach((s, k) => {
    const a = run.data[s]; if (!a) return;
    let pts = "";
    for (let i = i0; i < n; i++) { const v = a[i]; if (v == null) continue;
      pts += `${4 + w * (run.t[i] - t0) / 20},${4 + h - h * (v - lo) / (hi - lo)} `; }
    r.lines[k].setAttribute("points", pts);
  });
}

// ---- pan & zoom
function applyVB() {
  const v = S.vb; $("#canvas").setAttribute("viewBox", `${v.x} ${v.y} ${v.w} ${v.h}`);
  const r = $("#canvas").getBoundingClientRect();
  $("#st-zoom").textContent = `${Math.round(100 * r.width / v.w)}%`;
}
function fitView() {
  const m = S.model, r = $("#canvas").getBoundingClientRect();
  const w = m.width + 60, h = m.height + 60;
  const sc = Math.min(r.width / w, r.height / h) || 1;
  S.vb = { x: -30 - (r.width / sc - w) / 2, y: -30 - (r.height / sc - h) / 2, w: r.width / sc, h: r.height / sc };
  applyVB();
}
function svgPoint(e) {
  const svg = $("#canvas"), p = svg.createSVGPoint(); p.x = e.clientX; p.y = e.clientY;
  return p.matrixTransform(svg.getScreenCTM().inverse());
}
function initPanZoom() {
  const svg = $("#canvas");
  let pan = null;
  svg.addEventListener("pointerdown", e => {
    if (e.target.closest(".blk,.dash,.lnk")) return;
    pan = { x: e.clientX, y: e.clientY, vb: { ...S.vb } }; svg.classList.add("panning");
  });
  window.addEventListener("pointermove", e => {
    if (!pan) return; const r = svg.getBoundingClientRect(), k = S.vb.w / r.width;
    S.vb.x = pan.vb.x - (e.clientX - pan.x) * k; S.vb.y = pan.vb.y - (e.clientY - pan.y) * k; applyVB();
  });
  window.addEventListener("pointerup", () => { pan = null; svg.classList.remove("panning"); });
  svg.addEventListener("wheel", e => {
    e.preventDefault(); const p = svgPoint(e), f = e.deltaY > 0 ? 1.12 : 1 / 1.12;
    S.vb = { x: p.x - (p.x - S.vb.x) * f, y: p.y - (p.y - S.vb.y) * f, w: S.vb.w * f, h: S.vb.h * f }; applyVB();
  }, { passive: false });
}

// =====================================================================================
// Selection, model browser, property inspector
// =====================================================================================
function select(item) {
  S.selected = item;
  document.querySelectorAll(".blk").forEach(g => g.classList.toggle("sel", item && item.kind === "block" && g.dataset.id === item.b.id));
  renderProps(); renderTree();
}
function nodeParams(node, only) {
  const list = (S.meta.params[node] || []).filter(p => p.kind !== "action" || true);
  return only ? list.filter(p => only.includes(p.name)) : list;
}
function paramInput(node, p, onChange) {
  const path = `${node}.${p.name}`;
  let inp;
  if (p.kind === "bool") { inp = el("input", { type: "checkbox" }); inp.checked = !!(S.sig[path] ?? p.value); inp.onchange = () => onChange(path, inp.checked); }
  else if (p.kind === "enum") {
    inp = el("select", {}, ...Object.entries(p.options).map(([k, v]) => el("option", { value: JSON.stringify(v), text: k })));
    inp.value = JSON.stringify(S.sig[path] ?? p.value); inp.onchange = () => onChange(path, JSON.parse(inp.value));
  } else if (p.kind === "action") {
    const a = el("input", { type: "text", placeholder: "arg", size: 5 });
    inp = el("span", { style: "display:flex;gap:3px" }, a, el("button", { text: "Run", onclick: () => api("/api/set", { path, value: a.value || null }) }));
  } else { inp = el("input", { type: "number", step: "any", value: S.sig[path] ?? p.value }); inp.onchange = () => onChange(path, Number(inp.value)); }
  inp.dataset.path = path;
  return inp;
}
function renderProps() {
  const box = $("#props"); box.replaceChildren();
  const it = S.selected;
  if (!it) {
    box.append(el("h4", { text: "Model" }), el("div", { class: "kv" },
      el("span", { text: "Name" }), el("span", { text: S.model.name }),
      el("span", { text: "Solver" }), el("span", { text: S.model.solver || "" }),
      el("span", { text: "Blocks" }), el("span", { text: String(S.model.blocks.length) }),
      el("span", { text: "Buses" }), el("span", { text: Object.entries(S.meta.buses).map(([b, i]) => `${b}=${i.hardware}`).join(", ") })),
      el("h4", { text: "Hint" }), el("div", { class: "desc", text: "Click a block or line to inspect it, double-click a block for its parameters, double-click a scope to open it. Wheel = zoom, drag = pan." }));
    return;
  }
  if (it.kind === "line") {
    const ln = it.ln;
    box.append(el("h4", { text: "Signal line" }), el("div", { class: "kv" },
      el("span", { text: "From" }), el("span", { text: ln.from }), el("span", { text: "To" }), el("span", { text: ln.to }),
      el("span", { text: "Signal" }), el("span", { text: ln.sig || "–" }), el("span", { text: "Value" }), el("span", { id: "pv-line", text: fmt(S.sig[ln.sig], ln) }),
      el("span", { text: "Type" }), el("span", { text: ln.bus ? "CAN bus" : "signal" })),
      ln.sig ? el("button", { text: "Plot in Data Inspector", onclick: () => { sdiAddSignal(ln.sig); showView("sdi"); } }) : null);
    return;
  }
  if (it.kind === "dash") {
    const d = it.d;
    box.append(el("h4", { text: `Dashboard ${d.type}` }), el("div", { class: "kv" },
      el("span", { text: "Title" }), el("span", { text: d.title }),
      el("span", { text: "Bound to" }), el("span", { text: d.sig || d.param || (d.sigs || []).join(", ") })));
    return;
  }
  const b = it.b;
  box.append(el("h4", { text: "Block" }), el("div", { class: "kv" },
    el("span", { text: "Name" }), el("span", { text: b.title }), el("span", { text: "Type" }), el("span", { text: b.type }),
    el("span", { text: "Node" }), el("span", { text: b.node }), el("span", { text: "Inputs" }), el("span", { text: (b.in || []).join(", ") || "–" }),
    el("span", { text: "Outputs" }), el("span", { text: (b.out || []).join(", ") || "–" })),
    el("h4", { text: "Description" }), el("div", { class: "desc", text: b.desc || "" }));
  const prms = nodeParams(b.node, b.params || undefined).filter(p => p.kind !== "action");
  if (prms.length) {
    box.append(el("h4", { text: "Parameters" }));
    for (const p of prms) box.append(el("div", { class: "prm" }, el("label", { text: p.name, title: p.desc }), paramInput(b.node, p, (path, v) => api("/api/set", { path, value: v }))));
  }
  box.append(el("h4", { text: "Signals (live)" }));
  const kv = el("div", { class: "kv", id: "pv-sigs" });
  box.append(kv);
  updatePropsLive();
}
function updatePropsLive() {
  const it = S.selected;
  if (it && it.kind === "line") { const e = $("#pv-line"); if (e) e.textContent = fmt(S.sig[it.ln.sig], it.ln); return; }
  if (!it || it.kind !== "block") return;
  const kv = $("#pv-sigs"); if (!kv) return;
  const pre = it.b.node + ".";
  const keys = Object.keys(S.sig).filter(k => k.startsWith(pre) && !/\.(c\d+|cell\d+|bal\d+|temp\d)/.test(k)).slice(0, 60);
  kv.replaceChildren(...keys.flatMap(k => [el("span", { text: k.slice(pre.length), title: k }), el("span", { text: fmt(S.sig[k]) })]));
  document.querySelectorAll("#props [data-path]").forEach(inp => {
    if (document.activeElement === inp) return;
    const v = S.sig[inp.dataset.path]; if (v === undefined) return;
    if (inp.type === "checkbox") inp.checked = !!v; else if (inp.tagName === "SELECT") inp.value = JSON.stringify(v); else if (String(inp.value) !== String(v)) inp.value = v;
  });
}
function renderTree() {
  const t = $("#tree"); t.replaceChildren();
  const node = (lvl, icon, text, sel, onclick, ondbl) => {
    const e = el("div", { class: "tree-node" + (sel ? " sel" : ""), style: `--lvl:${lvl}`, onclick, ondblclick: ondbl },
      el("span", { class: "ti", text: icon }), text);
    t.append(e);
  };
  const s = S.selected;
  node(0, "▾", S.model.name, !s, () => { select(null); showView("model"); });
  for (const b of S.model.blocks) node(1, b.type === "dut" ? "▣" : b.type === "testseq" ? "≡" : "▢", b.title,
    s && s.kind === "block" && s.b.id === b.id, () => { showView("model"); select({ kind: "block", b }); }, () => openBlock(b));
  node(1, "▾", "Dashboard", false, () => showView("model"));
  for (const d of S.model.dashboard || []) node(2, d.type === "scope" ? "∿" : "◉", `${d.type}: ${d.title}`,
    s && s.kind === "dash" && s.d === d, () => { showView("model"); select({ kind: "dash", d }); }, () => d.type === "scope" && openScope(d.title, d.sigs));
  node(0, "▾", "Firmware internals (Stateflow view)", S.view === "charts", () => showView("charts"));
  for (const c of S.model.charts || []) node(1, "◎", c.title, false, () => { showView("charts"); setTimeout(() => S.sf && S.sf.scrollTo(c.id), 50); });
  node(0, "▾", "Test harness", false, () => openSeq());
  node(1, "≡", "Test Sequence (scenarios)", false, () => openSeq());
  node(1, "✔", "Test Manager", S.view === "tm", () => showView("tm"));
  node(1, "📈", "Simulation Data Inspector", S.view === "sdi", () => showView("sdi"));
  node(1, "▤", "Task Timing (scheduler trace)", S.view === "tasks", () => showView("tasks"));
}

// =====================================================================================
// Block parameter dialog (mask)
// =====================================================================================
function openBlock(b) {
  if (b.type === "testseq") return openSeq();
  const prms = nodeParams(b.node, b.params || undefined);
  const groups = [["control", "Control"], ["settings", "Parameters"], ["faults", "Fault injection"]].filter(([g]) => prms.some(p => p.group === g));
  const changed = new Map();
  const pages = groups.map(([g]) => el("div", { class: "dlg-page" }, ...prms.filter(p => p.group === g).map(p =>
    el("div", { class: "prm" }, el("label", { text: p.name + (p.unit ? ` [${p.unit}]` : ""), title: p.desc }, el("span", { class: "pdesc", text: p.desc })),
      p.kind === "action" ? paramInput(b.node, p, () => {}) : paramInput(b.node, p, (path, v) => changed.set(path, v))))));
  const tabs = groups.map(([g, label], i) => el("span", { class: "dlg-tab" + (i === 0 ? " active" : ""), text: label, onclick: () => {
    tabs.forEach((t, k) => t.classList.toggle("active", k === i)); pages.forEach((p, k) => p.classList.toggle("hidden", k !== i)); } }));
  pages.forEach((p, k) => k && p.classList.add("hidden"));
  const apply = async () => { for (const [path, value] of changed) await api("/api/set", { path, value }); changed.clear(); };
  const close = () => $("#modal").classList.add("hidden");
  const dlg = el("div", { class: "dlg" },
    el("div", { class: "dlg-title", text: `Block Parameters: ${b.title}` }),
    el("div", { class: "dlg-body" },
      el("fieldset", {}, el("legend", { text: `${b.title} (mask)` }), el("div", { text: b.desc || "" })),
      groups.length ? el("div", { class: "dlg-tabs" }, ...tabs) : el("div", { class: "muted", text: "No parameters." }), ...pages),
    el("div", { class: "dlg-buttons" },
      b.type === "dut" ? el("button", { class: "left", text: "Look under mask ▸", onclick: () => { close(); showView("charts"); } }) : null,
      el("button", { class: "primary", text: "OK", onclick: async () => { await apply(); close(); } }),
      el("button", { text: "Cancel", onclick: close }),
      el("button", { text: "Apply", onclick: apply })));
  const m = $("#modal"); m.replaceChildren(dlg); m.classList.remove("hidden");
  m.onclick = e => { if (e.target === m) close(); };
}

// =====================================================================================
// Floating windows: scopes, test sequence editor
// =====================================================================================
let winZ = 20, winN = 0;
function makeWindow(title, cls, w = 560, h = 340) {
  const n = winN++;
  const win = el("div", { class: `win ${cls}`, style: `left:${140 + (n % 6) * 30}px; top:${140 + (n % 6) * 30}px; width:${w}px; height:${h}px; z-index:${++winZ}` });
  const body = el("div", { class: "win-body" });
  const tools = el("div", { class: "win-tools" });
  const close = el("button", { class: "wbtn", text: "✕", title: "close" });
  const bar = el("div", { class: "win-title" }, el("span", { text: title }), close);
  win.append(bar, tools, body);
  $("#windows").append(win);
  win.addEventListener("pointerdown", () => { win.style.zIndex = ++winZ; });
  let drag = null;
  bar.addEventListener("pointerdown", e => { if (e.target === close) return; drag = { x: e.clientX - win.offsetLeft, y: e.clientY - win.offsetTop }; bar.setPointerCapture(e.pointerId); });
  bar.addEventListener("pointermove", e => { if (drag) { win.style.left = `${e.clientX - drag.x}px`; win.style.top = `${Math.max(0, e.clientY - drag.y)}px`; } });
  bar.addEventListener("pointerup", () => { drag = null; });
  const obj = { win, body, tools, closed: false };
  close.onclick = () => { win.remove(); obj.closed = true; };
  return obj;
}

function openScope(title, sigs) {
  const w = makeWindow(title, "scope");
  const cv = el("canvas");
  const legend = el("div", { class: "scope-legend" }, ...sigs.map((s, i) => el("div", {}, el("i", { style: `background:${COLORS[i % COLORS.length]}` }), s)));
  w.body.append(cv, legend);
  const sc = { w, cv, sigs, span: 20, auto: true, lo: 0, hi: 1, paused: false };
  for (const [lbl, span] of [["10 s", 10], ["20 s", 20], ["60 s", 60], ["5 min", 300], ["all", 0]])
    w.tools.append(el("button", { text: lbl, onclick: () => { sc.span = span; drawScope(sc); } }));
  w.tools.append(el("button", { text: "⏸ freeze", onclick: e => { sc.paused = !sc.paused; e.target.textContent = sc.paused ? "▶ live" : "⏸ freeze"; } }),
    el("button", { text: "→ Data Inspector", onclick: () => { sigs.forEach(sdiAddSignal); showView("sdi"); } }));
  S.scopes.push(sc);
  drawScope(sc);
}
function drawScope(sc) {
  if (sc.w.closed || sc.paused) return;
  const cv = sc.cv, W = cv.clientWidth, H = cv.clientHeight, dpr = devicePixelRatio || 1;
  if (!W || !H) return;
  if (cv.width !== W * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
  const c = cv.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0);
  c.fillStyle = "#0b0b0b"; c.fillRect(0, 0, W, H);
  const run = S.cur; if (!run || run.t.length < 2) return;
  const n = run.t.length, t1 = run.t[n - 1], t0 = sc.span ? t1 - sc.span : run.t[0];
  let i0 = 0; if (sc.span) { i0 = n - 1; while (i0 > 0 && run.t[i0 - 1] >= t0) i0--; }
  let lo = Infinity, hi = -Infinity;
  for (const s of sc.sigs) { const a = run.data[s]; if (!a) continue; for (let i = i0; i < n; i++) { const v = a[i]; if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); } } }
  if (!isFinite(lo)) return; if (hi - lo < 1e-9) { lo -= 1; hi += 1; } const pad = (hi - lo) * 0.08; lo -= pad; hi += pad;
  const L = 52, R = 10, T = 10, B = 22;
  c.strokeStyle = "#3a3a3a"; c.fillStyle = "#bdbdbd"; c.font = "11px Consolas, monospace"; c.lineWidth = 1;
  for (let k = 0; k <= 5; k++) {
    const y = T + (H - T - B) * k / 5, v = hi - (hi - lo) * k / 5;
    c.beginPath(); c.moveTo(L, y); c.lineTo(W - R, y); c.stroke(); c.fillText(Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(3), 2, y + 4);
    const x = L + (W - L - R) * k / 5; c.beginPath(); c.moveTo(x, T); c.lineTo(x, H - B); c.stroke();
    c.fillText((t0 + (t1 - t0) * k / 5).toFixed(1), x - 12, H - 6);
  }
  const X = t => L + (W - L - R) * (t - t0) / ((t1 - t0) || 1), Y = v => T + (H - T - B) * (hi - v) / (hi - lo);
  sc.sigs.forEach((s, k) => {
    const a = run.data[s]; if (!a) return;
    c.strokeStyle = COLORS[k % COLORS.length]; c.lineWidth = 1.5; c.beginPath(); let pen = false;
    for (let i = i0; i < n; i++) { const v = a[i]; if (v == null) { pen = false; continue; } const x = X(run.t[i]), y = Y(v); if (!pen) { c.moveTo(x, y); pen = true; } else c.lineTo(x, y); }
    c.stroke();
  });
}

async function openSeq() {
  if (S.seqWin && !S.seqWin.w.closed) { S.seqWin.w.win.style.zIndex = ++winZ; return; }
  const w = makeWindow("Test Sequence Editor: Test Sequence", "seq", 720, 420);
  w.body.style.overflow = "auto";
  const sq = { w, tab: null, info: null };
  S.seqWin = sq;
  w.tools.append(el("button", { text: "▶ Run scenario", onclick: () => sq.tab && api("/api/set", { path: "scenario.play", value: sq.tab }) }),
    el("button", { text: "■ Stop", onclick: () => api("/api/set", { path: "scenario.stop", value: null }) }),
    el("span", { class: "muted", style: "margin-left:8px", text: "Scenarios = tabs. Steps: at / after (time), set (action), wait_until (transition), log." }));
  await refreshSeq();
}
async function refreshSeq() {
  const sq = S.seqWin; if (!sq || sq.w.closed) return;
  const node = S.model.blocks.find(b => b.id === S.model.seq_block)?.node || "scenario";
  const info = await api(`/api/nodes/${node}/info`);
  sq.info = info;
  const names = Object.keys(info.library || {});
  if (!sq.tab) sq.tab = info.active && names.includes(info.active) ? info.active : names[0];
  const tabs = el("div", { class: "seq-tabs" }, ...names.map(n => el("span", { class: "seq-tab" + (n === sq.tab ? " active" : ""), text: n, onclick: () => { sq.tab = n; refreshSeq(); } })));
  const steps = info.library[sq.tab] || [];
  const live = info.active === sq.tab && info.status === "running";
  const rows = steps.map((s, i) => {
    const when = "at" in s ? `at t0+${s.at} s` : `after ${s.after ?? 0} s`;
    const action = [s.set ? `${s.set} = ${JSON.stringify(s.value)}` : "", s.log ? `log "${s.log}"` : ""].filter(Boolean).join("; ");
    const trans = s.wait_until ? `wait until ${s.wait_until}  (timeout ${s.timeout ?? 10} s)` : "";
    const cls = live ? (i === info.step ? "active" : i < info.step ? "done" : "") : (info.active === sq.tab && info.status === "done" ? "done" : "");
    return el("tr", { class: cls }, el("td", { text: String(i + 1) }), el("td", { text: when }), el("td", { text: action }), el("td", { text: trans }));
  });
  const status = el("div", { style: "padding:4px 8px", class: "muted", text: info.active ? `Scenario "${info.active}": ${info.status}, step ${info.step + 1}/${(info.steps || []).length}` : "No scenario running" });
  sq.w.body.replaceChildren(tabs, status, el("table", { class: "seq" }, el("tr", {}, el("th", { text: "#" }), el("th", { text: "Step (time)" }), el("th", { text: "Action" }), el("th", { text: "Transition" })), ...rows));
}

// =====================================================================================
// Stateflow-like charts of firmware state machines
// =====================================================================================
function renderCharts() {
  if (S.sf || !window.Stateflow) return;  // mounted once; ELK lays out each chart asynchronously
  const blk = (S.model.blocks || []).find(b => b.id === S.model.chart_block);
  S.sf = window.Stateflow.mount($("#view-charts"), S.model.charts || [],
    { recorder: !!S.meta.recorder, harness: S.model.name, block: blk ? blk.title : "DUT", now: () => S.t || 0 });
}
function updateCharts() {
  if (!S.sf) return;
  const report = fresh => fresh.forEach(f => {
    const ins = f.chart.m.instances ? " " + (f.chart.m.instances.find(i => i.sig === f.sig)?.label || "") : "";
    diag(`${f.chart.m.title}${ins}: ${S.sf.name(f.chart, f.from)} → ${S.sf.name(f.chart, f.to)}  (t=${f.t.toFixed(3)})`);
  });
  if (!S.meta.recorder) { report(S.sf.sample(S.sig, S.t || 0)); return; }
  const now = Date.now();
  const pb = S.pb && S.pb.state();
  if (pb) {  // playback: chart state at the playback time
    if (S.sfPbKey !== `${pb.run}:${pb.t}` && (!S.sfLast || now - S.sfLast > 250)) {
      S.sfLast = now; S.sfPbKey = `${pb.run}:${pb.t}`; S.sf.setTime(pb.run, pb.t).then(report);
    } else S.sf.refresh();
    return;
  }
  if (!S.sfLast || now - S.sfLast > 400) { S.sfLast = now; S.sf.poll().then(report); }
  else S.sf.refresh();
}

// =====================================================================================
// Signal logging (runs) and Simulation Data Inspector
// =====================================================================================
function newRun(reason) {
  const n = S.runs.length + 1;
  const label = S.replay && S.replay.status === "running" ? ` – replay ${S.replay.nodeid.split("::").pop()}` : "";
  S.cur = { name: `Run ${n}: ${S.model.name}${label}`, t: [], data: {}, started: new Date().toLocaleTimeString(), n: 0 };
  S.runs.push(S.cur);
  if (S.runs.length > 8) S.runs.shift();
  if (reason) diag(`Data Inspector: ${S.cur.name} (${reason})`);
  if (S.view === "sdi") renderSDI();
}
function logSample(t, sig) {
  if (!S.cur || (S.lastT !== null && t < S.lastT - 1e-9)) newRun(S.cur ? "simulation restarted" : "first data");
  if (S.lastT !== null && t === S.lastT) return;
  S.lastT = t;
  const run = S.cur;
  if (run.t.length >= S.maxSamples) return;
  const n = run.t.length;
  run.t.push(t);
  for (let [k, v] of Object.entries(sig)) {
    if (typeof v === "boolean") v = v ? 1 : 0;
    if (typeof v !== "number") continue;
    let a = run.data[k];
    if (!a) { a = run.data[k] = new Array(n).fill(null); }
    a.push(v);
  }
  for (const a of Object.values(run.data)) if (a.length < run.t.length) a.push(null);
}

// ---- data source: server recorder (all signals and parameters, on change) or browser samples
function sdiRuns() { return S.srv.on ? S.srv.runs : S.runs; }
function sdiCur() { return S.srv.on ? (S.srv.runs.find(r => r.current) || S.srv.runs[S.srv.runs.length - 1]) : S.cur; }
async function srvLoadRuns() {
  if (!S.srv.on) return;
  let infos; try { infos = await api("/api/record/runs"); } catch (e) { return; }
  const old = new Map(S.srv.runs.map(r => [r.id, r]));
  const runs = [];
  for (const info of infos) {
    const r = old.get(info.id) || { id: info.id, server: true, t: [], data: {}, sigList: [] };
    Object.assign(r, { name: info.name, started: info.started, points: info.points, n: info.signals, current: !!info.current });
    if (r.sigList.length !== info.signals) {
      try { const sg = await api(`/api/record/signals?run=${info.id}`); r.sigList = sg.numeric; } catch (e) {}
    }
    runs.push(r);
  }
  // keep plot items pointing at the same runs
  const idx = new Map(runs.map((r, i) => [r.id, i]));
  const prev = S.srv.runs;
  for (const plot of S.sdi.plots) for (const it of plot) { const r = prev[it.run]; it.run = r && idx.has(r.id) ? idx.get(r.id) : -1; }
  S.sdi.plots = S.sdi.plots.map(p => p.filter(it => it.run >= 0));
  S.srv.runs = runs;
}
async function srvFetch(run) {
  const ri = S.srv.runs.indexOf(run);
  const sigs = new Set();
  for (const plot of S.sdi.plots) for (const it of plot) if (it.run === ri) sigs.add(it.sig);
  if (!sigs.size && !run.prefix) return;
  const q = new URLSearchParams({ run: run.id, sigs: [...sigs].join(","), n: 1500 });
  if (run.prefix) q.set("prefix", run.prefix);
  try { const g = await api(`/api/record/grid?${q}`); run.t = g.t; run.data = g.data; } catch (e) {}
}
async function srvRefresh() {
  if (!S.srv.on || S.srv.busy) return;
  S.srv.busy = true;
  try { await srvLoadRuns(); for (const r of S.srv.runs) await srvFetch(r); } finally { S.srv.busy = false; }
}
function sdiAddSignal(sig, runIdx) {
  const ri = runIdx ?? sdiRuns().indexOf(sdiCur());
  const plot = S.sdi.plots[S.sdi.selPlot] || (S.sdi.plots[S.sdi.selPlot] = []);
  if (!plot.some(p => p.run === ri && p.sig === sig)) plot.push({ run: ri, sig, color: SDI_COLORS[plot.length % SDI_COLORS.length] });
  if (S.srv.on) srvRefresh().then(drawSDI);
}
function renderSDI() {
  const box = $("#view-sdi"); box.replaceChildren();
  const side = el("div", { class: "sdi-side" });
  const tabs = el("div", { class: "sdi-tabs" },
    el("div", { class: "sdi-tab" + (S.sdi.tab === "inspect" ? " active" : ""), text: "Inspect", onclick: () => { S.sdi.tab = "inspect"; renderSDI(); } }),
    el("div", { class: "sdi-tab" + (S.sdi.tab === "compare" ? " active" : ""), text: "Compare", onclick: () => { S.sdi.tab = "compare"; renderSDI(); } }));
  side.append(tabs);
  const main = el("div", { class: "sdi-main" });
  if (S.sdi.tab === "inspect") {
    const filt = el("input", { type: "text", placeholder: "filter signals", value: S.sdi.filter, size: 16 });
    filt.oninput = () => { S.sdi.filter = filt.value; renderSdiList(list); };
    const lay = el("select", {}, ...[[1, "1 plot"], [2, "2 plots"], [4, "2×2 plots"]].map(([v, t]) => el("option", { value: v, text: t })));
    lay.value = S.sdi.layout; lay.onchange = () => { S.sdi.layout = Number(lay.value); while (S.sdi.plots.length < S.sdi.layout) S.sdi.plots.push([]); S.sdi.plots.length = S.sdi.layout; S.sdi.selPlot = Math.min(S.sdi.selPlot, S.sdi.layout - 1); renderSDI(); };
    side.append(el("div", { class: "sdi-tools" }, filt, lay,
      S.srv.on ? el("a", { class: "btn-link", href: "/api/record.csv", target: "_blank", title: "every recorded change of every signal of the newest run (t,signal,value)", text: "Export CSV" })
        : el("button", { text: "New run", title: "start a new run (current signals continue there)", onclick: () => newRun("manual") }),
      el("button", { text: "Clear plots", onclick: () => { S.sdi.plots = S.sdi.plots.map(() => []); renderSDI(); } })));
    const list = el("div", { class: "sdi-list" }); side.append(list); renderSdiList(list);
    const grid = el("div", { class: "sdi-plots" });
    grid.style.gridTemplateColumns = S.sdi.layout === 4 ? "1fr 1fr" : "1fr";
    grid.style.gridTemplateRows = S.sdi.layout === 1 ? "1fr" : "1fr 1fr";
    S.sdi.canv = S.sdi.plots.map((p, i) => {
      const cv = el("canvas"), cur = el("div", { class: "sdi-cursor hidden" });
      const box = el("div", { class: "sdi-plot" + (i === S.sdi.selPlot ? " sel" : ""), onclick: () => { S.sdi.selPlot = i; renderSDI(); } }, cv, cur);
      cv.addEventListener("mousemove", e => sdiCursor(i, e, cur)); cv.addEventListener("mouseleave", () => cur.classList.add("hidden"));
      grid.append(box); return cv;
    });
    main.append(grid);
  } else renderCompare(side, main);
  box.append(el("div", { class: "sdi" }, side, main));
  drawSDI();
}
function renderSdiList(list) {
  list.replaceChildren();
  const q = S.sdi.filter.toLowerCase();
  sdiRuns().slice().reverse().forEach(run => {
    const ri = sdiRuns().indexOf(run);
    list.append(el("div", { class: "sdi-run" + (run === sdiCur() ? " cur" : ""), text: run.server
      ? `${run.name}  ·  ${run.sigList.length} signals · ${run.points} changes · ${run.started}`
      : `${run.name}  ·  ${run.t.length} samples · ${run.started}` }));
    const groups = {};
    for (const k of (run.sigList || Object.keys(run.data)).slice().sort()) { if (q && !k.toLowerCase().includes(q)) continue; const g = k.split(".").slice(0, 2).join("."); (groups[g] = groups[g] || []).push(k); }
    for (const [g, keys] of Object.entries(groups)) {
      const key = `${ri}:${g}`, open = S.sdi.open.has(key) || (q && keys.length < 40);
      list.append(el("div", { class: "sdi-grp", text: `${open ? "▾" : "▸"} ${g}  (${keys.length})`, onclick: () => { open ? S.sdi.open.delete(key) : S.sdi.open.add(key); renderSdiList(list); } }));
      if (!open) continue;
      for (const k of keys) {
        const plot = S.sdi.plots[S.sdi.selPlot] || [];
        const on = plot.find(p => p.run === ri && p.sig === k);
        const cb = el("input", { type: "checkbox" }); cb.checked = !!on;
        cb.onchange = () => { if (cb.checked) sdiAddSignal(k, ri); else S.sdi.plots[S.sdi.selPlot] = plot.filter(p => !(p.run === ri && p.sig === k)); renderSDI(); };
        list.append(el("label", { class: "sdi-sig" }, cb, on ? el("i", { style: `background:${on.color}` }) : null, k.slice(g.length + 1) || k));
      }
    }
  });
  if (!sdiRuns().length) list.append(el("div", { class: "muted", style: "padding:8px", text: "No runs yet - start the simulation." }));
}
function plotRange(items) {
  let t0 = Infinity, t1 = -Infinity, lo = Infinity, hi = -Infinity;
  for (const it of items) {
    const run = sdiRuns()[it.run]; if (!run) continue; const a = run.data[it.sig]; if (!a) continue;
    t0 = Math.min(t0, run.t[0]); t1 = Math.max(t1, run.t[run.t.length - 1]);
    for (const v of a) if (v != null) { lo = Math.min(lo, v); hi = Math.max(hi, v); }
  }
  if (!isFinite(lo)) return null; if (hi - lo < 1e-9) { lo -= 1; hi += 1; } const p = (hi - lo) * 0.06;
  return { t0, t1: t1 > t0 ? t1 : t0 + 1, lo: lo - p, hi: hi + p };
}
function drawPlot(cv, items, extra) {
  const W = cv.clientWidth, H = cv.clientHeight, dpr = devicePixelRatio || 1; if (!W || !H) return null;
  if (cv.width !== W * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
  const c = cv.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, W, H);
  const r = plotRange(items); const L = 56, R = 10, T = 10, B = 22;
  c.strokeStyle = "#e3e3e3"; c.fillStyle = "#555"; c.font = "11px Consolas, monospace";
  if (!r) { c.fillText("Select signals on the left (checkbox) to plot them here.", L, H / 2); return null; }
  for (let k = 0; k <= 5; k++) {
    const y = T + (H - T - B) * k / 5, v = r.hi - (r.hi - r.lo) * k / 5; c.beginPath(); c.moveTo(L, y); c.lineTo(W - R, y); c.stroke();
    c.fillText(Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(3), 2, y + 4);
    const x = L + (W - L - R) * k / 5; c.beginPath(); c.moveTo(x, T); c.lineTo(x, H - B); c.stroke(); c.fillText((r.t0 + (r.t1 - r.t0) * k / 5).toFixed(1), x - 12, H - 6);
  }
  const X = t => L + (W - L - R) * (t - r.t0) / (r.t1 - r.t0), Y = v => T + (H - T - B) * (r.hi - v) / (r.hi - r.lo);
  if (extra) extra(c, X, Y, r);
  items.forEach(it => {
    const run = sdiRuns()[it.run]; if (!run) return; const a = run.data[it.sig]; if (!a) return;
    c.strokeStyle = it.color; c.lineWidth = 1.5; c.beginPath(); let pen = false;
    const step = Math.max(1, Math.floor(a.length / (W * 2)));
    for (let i = 0; i < a.length; i += step) { const v = a[i]; if (v == null) { pen = false; continue; } const x = X(run.t[i]), y = Y(v); if (!pen) { c.moveTo(x, y); pen = true; } else c.lineTo(x, y); }
    c.stroke();
  });
  c.font = "11px Segoe UI"; let ly = T + 12;
  items.forEach(it => { c.fillStyle = it.color; c.fillRect(L + 8, ly - 7, 14, 3); c.fillStyle = "#333"; c.fillText(`${it.sig}${sdiRuns().length > 1 ? `  (run ${it.run + 1})` : ""}`, L + 26, ly - 2); ly += 14; });
  return { X, Y, r, L, R, W };
}
function drawSDI() {
  if (S.view !== "sdi") return;
  if (S.sdi.tab === "inspect") (S.sdi.canv || []).forEach((cv, i) => { cv._geo = drawPlot(cv, S.sdi.plots[i] || []); });
  else drawCompare();
}
function sdiCursor(i, e, box) {
  const cv = S.sdi.canv[i], geo = cv._geo; if (!geo) return;
  const x = e.offsetX; const t = geo.r.t0 + (x - geo.L) / (geo.W - geo.L - geo.R) * (geo.r.t1 - geo.r.t0);
  const vals = (S.sdi.plots[i] || []).map(it => {
    const run = sdiRuns()[it.run]; if (!run) return ""; let k = 0; while (k < run.t.length - 1 && run.t[k] < t) k++;
    return `${it.sig.split(".").slice(-1)[0]}=${fmt(run.data[it.sig]?.[k])}`; });
  box.textContent = `t=${t.toFixed(3)}  ${vals.join("  ")}`; box.classList.remove("hidden");
}

// ---- compare runs
function renderCompare(side, main) {
  const opts = () => sdiRuns().map((r, i) => el("option", { value: i, text: r.name }));
  const base = el("select", {}, ...opts()), cmp = el("select", {}, ...opts());
  base.value = S.sdi.cmp?.base ?? Math.max(0, sdiRuns().length - 2); cmp.value = S.sdi.cmp?.cmp ?? sdiRuns().length - 1;
  const abs = el("input", { type: "number", step: "any", value: S.sdi.cmp?.abs ?? 0.01, style: "width:70px" });
  const rel = el("input", { type: "number", step: "any", value: S.sdi.cmp?.rel ?? 0.01, style: "width:70px" });
  const only = el("input", { type: "text", value: S.sdi.cmp?.only ?? "dut.", size: 10, title: "signal prefix to compare" });
  side.append(el("div", { class: "sdi-tools", style: "flex-direction:column;align-items:stretch" },
    el("label", {}, "Baseline ", base), el("label", {}, "Compare to ", cmp),
    el("label", {}, "Abs tol ", abs, " Rel tol ", rel), el("label", {}, "Signals starting with ", only),
    el("button", { text: "Compare", onclick: async () => { await runCompare(Number(base.value), Number(cmp.value), Number(abs.value), Number(rel.value), only.value); renderSDI(); } })));
  const list = el("div", { class: "sdi-list" });
  const res = S.sdi.cmp?.results;
  if (res) {
    const nf = res.filter(r => !r.pass).length;
    list.append(el("div", { style: "padding:6px" }, el("b", { text: `${res.length} signals: ` }), el("span", { class: nf ? "fail" : "pass", text: nf ? `${nf} out of tolerance` : "all within tolerance" })));
    const tb = el("table", { class: "cmp-table" }, el("tr", {}, el("th", { text: "" }), el("th", { text: "signal" }), el("th", { text: "max diff" })));
    for (const r of res) tb.append(el("tr", { onclick: () => { S.sdi.cmpSel = r.sig; renderSDI(); }, style: r.sig === S.sdi.cmpSel ? "background:#dbe8ff" : null },
      el("td", { class: r.pass ? "pass" : "fail", text: r.pass ? "✔" : "✖" }), el("td", { text: r.sig }), el("td", { text: fmt(r.maxDiff) })));
    list.append(tb);
  } else list.append(el("div", { class: "muted", style: "padding:8px", text: "Pick two runs (e.g. a replay before and after a firmware change) and press Compare." }));
  side.append(list);
  const grid = el("div", { class: "sdi-plots", style: "grid-template-rows:1fr 1fr" });
  S.sdi.cmpCanv = [el("canvas"), el("canvas")];
  S.sdi.cmpCanv.forEach(cv => grid.append(el("div", { class: "sdi-plot" }, cv)));
  main.append(grid);
}
function interp(run, sig, t) {
  const ts = run.t, a = run.data[sig]; if (!a || !ts.length || t < ts[0] || t > ts[ts.length - 1]) return null;
  let lo = 0, hi = ts.length - 1; while (hi - lo > 1) { const m = (lo + hi) >> 1; if (ts[m] <= t) lo = m; else hi = m; }
  const v0 = a[lo], v1 = a[hi]; if (v0 == null || v1 == null) return v0 ?? v1;
  return ts[hi] === ts[lo] ? v0 : v0 + (v1 - v0) * (t - ts[lo]) / (ts[hi] - ts[lo]);
}
async function runCompare(bi, ci, abs, rel, only) {
  const B = sdiRuns()[bi], C = sdiRuns()[ci]; if (!B || !C) return;
  if (S.srv.on) { B.prefix = only; C.prefix = only; await srvFetch(B); await srvFetch(C); }
  const results = [];
  for (const sig of Object.keys(B.data)) {
    if (only && !sig.startsWith(only)) continue; if (!C.data[sig]) continue;
    let maxDiff = 0, pass = true; const diff = [];
    for (let i = 0; i < B.t.length; i++) {
      const b = B.data[sig][i], c = interp(C, sig, B.t[i]); if (b == null || c == null) { diff.push(null); continue; }
      const d = Math.abs(c - b); diff.push(c - b); maxDiff = Math.max(maxDiff, d); if (d > Math.max(abs, rel * Math.abs(b))) pass = false;
    }
    results.push({ sig, pass, maxDiff, diff });
  }
  results.sort((a, b) => (a.pass - b.pass) || (b.maxDiff - a.maxDiff));
  S.sdi.cmp = { base: bi, cmp: ci, abs, rel, only, results };
  S.sdi.cmpSel = results[0]?.sig;
  diag(`Compare ${B.name} vs ${C.name}: ${results.filter(r => !r.pass).length}/${results.length} signals out of tolerance`);
}
function drawCompare() {
  const cmp = S.sdi.cmp, sel = S.sdi.cmpSel; if (!cmp || !sel || !S.sdi.cmpCanv) return;
  drawPlot(S.sdi.cmpCanv[0], [{ run: cmp.base, sig: sel, color: SDI_COLORS[0] }, { run: cmp.cmp, sig: sel, color: SDI_COLORS[1] }]);
  const res = cmp.results.find(r => r.sig === sel); const B = sdiRuns()[cmp.base]; if (!res || !B) return;
  const tmp = { name: "diff", t: B.t, data: { [`${sel} (compare − baseline)`]: res.diff } };
  sdiRuns().push(tmp);
  drawPlot(S.sdi.cmpCanv[1], [{ run: sdiRuns().length - 1, sig: `${sel} (compare − baseline)`, color: res.pass ? "#2e9d3a" : "#d23b2f" }], (c, X, Y, r) => {
    c.fillStyle = "rgba(46,157,58,.12)"; const tol = cmp.abs; c.fillRect(X(r.t0), Y(tol), X(r.t1) - X(r.t0), Y(-tol) - Y(tol)); });
  sdiRuns().pop();
}

// =====================================================================================
// Test Manager
// =====================================================================================
async function refreshTests() { S.tests = await api("/api/tests"); if (S.view === "tm") renderTM(); }
function renderTM() {
  const box = $("#view-tm"); box.replaceChildren();
  const st = S.tests;
  if (!st || !st.available) { box.append(el("div", { style: "padding:20px", text: "No test configuration for this bench." })); return; }
  const tree = el("div", { class: "tm-tree" });
  const run = ids => api("/api/tests/run", { nodeids: ids });
  const selIds = () => { const s = S.tm.sel; if (!s) return null; if (s.type === "case") return [s.id]; if (s.type === "suite") return st.items.filter(i => i.group === s.id).map(i => i.nodeid); return null; };
  tree.append(el("div", { class: "tm-tools" },
    el("button", { class: "primary", text: "▶ Run", disabled: st.running, title: "run the selection (or everything)", onclick: () => run(selIds()) }),
    el("button", { text: "Run all", disabled: st.running, onclick: () => run(null) }),
    el("button", { text: "Run failed", disabled: st.running, onclick: () => run(st.items.filter(i => ["failed", "error", "xpassed"].includes(i.status)).map(i => i.nodeid)) }),
    el("button", { text: "■ Stop", disabled: !st.running, onclick: () => api("/api/tests/stop", {}) }),
    el("button", { text: "⟳", title: "reload test files", disabled: st.running, onclick: () => api("/api/tests/collect", {}) })));
  const node = (lvl, id, type, label, status, twisty) => {
    const sel = S.tm.sel && S.tm.sel.id === id;
    const e = el("div", { class: "tm-node" + (sel ? " sel" : ""), style: `--lvl:${lvl}`, onclick: () => { S.tm.sel = { id, type }; if (twisty !== undefined) { S.tm.open.has(id) ? S.tm.open.delete(id) : S.tm.open.add(id); } renderTM(); } },
      el("span", { class: "tw", text: twisty === undefined ? "" : (twisty ? "▾" : "▸") }), el("span", { class: `st-ic ${status || ""}` }), label);
    tree.append(e);
  };
  const agg = items => items.some(i => ["failed", "error", "xpassed"].includes(i.status)) ? "failed" : items.some(i => i.status === "running" || i.status === "queued") ? "running"
    : items.every(i => i.status === "passed") ? "passed" : items.some(i => i.status === "xfailed") && items.every(i => ["passed", "xfailed"].includes(i.status)) ? "xfailed" : "";
  node(0, "root", "file", "TeensyVCU_SIL  (test file)", agg(st.items), S.tm.open.has("root"));
  if (S.tm.open.has("root")) for (const g of st.groups) {
    const items = st.items.filter(i => i.group === g);
    node(1, g, "suite", g, agg(items), S.tm.open.has(g));
    if (S.tm.open.has(g)) for (const it of items) node(2, it.nodeid, "case", `${it.tc ? it.tc + "  " : ""}${it.name}`, it.status);
  }
  const main = el("div", { class: "tm-main" });
  const c = st.counts || {};
  const pr = st.progress;
  main.append(el("div", { class: "tm-summary" },
    ...[["passed", "Passed"], ["xfailed", "Known bug (xfail)"], ["failed", "Failed"], ["xpassed", "Bug fixed? (xpass)"], ["not run", "Not run"]].map(([k, l]) =>
      el("div", {}, el("div", { class: "num", style: `color:${k === "passed" ? "var(--ok)" : k === "failed" || k === "xpassed" ? "var(--bad)" : k === "xfailed" ? "var(--warn)" : "#666"}`, text: String(c[k] || 0) }), l)),
    el("div", { style: "flex:1" }, st.running ? `Running ${st.current || ""}` : st.finished ? `Last run ${new Date(st.finished * 1000).toLocaleTimeString()}` : "",
      st.running && pr ? el("div", { class: "bar" }, el("div", { style: `width:${(100 * pr.done / Math.max(1, pr.total)).toFixed(1)}%` })) : null),
    st.report ? el("a", { class: "tm-btn", href: "/api/tests/report", target: "_blank", text: "Report" }) : null));
  const s = S.tm.sel;
  if (s && s.type === "case") {
    const it = st.items.find(i => i.nodeid === s.id);
    if (it) {
      const sp = el("select", {}, ...[0.5, 1, 2, 5].map(v => el("option", { value: v, text: `${v}×` }))); sp.value = S.tm.speed; sp.onchange = () => { S.tm.speed = Number(sp.value); };
      main.append(el("div", { class: "tm-card" }, el("h3", { text: `Test case: ${it.tc || ""} ${it.name}` }),
        el("div", { class: "row" },
          el("span", { text: "Status" }), el("span", {}, el("span", { class: `st-ic ${it.status || ""}` }), ` ${it.status || "not run"}${it.duration != null ? `  (${it.duration.toFixed(1)} s)` : ""}`),
          el("span", { text: "Requirement" }), el("span", { text: it.group }),
          el("span", { text: "Known issue" }), el("span", { text: it.xfail_reason || "–" }),
          el("span", { text: "Test file" }), el("span", { text: it.nodeid })),
        el("pre", { text: it.doc || "" }),
        el("div", { style: "display:flex;gap:6px;align-items:center" },
          el("button", { class: "tm-btn primary", text: "▶ Run", disabled: st.running, onclick: () => run([it.nodeid]) }),
          it.replayable && st.replay_available ? el("button", { class: "tm-btn", text: "Run in harness (replay) ▸", title: "watch it on the model canvas",
            onclick: async () => { const r = await api("/api/tests/replay", { nodeid: it.nodeid, speed: S.tm.speed }); if (r.ok) showView("model"); } }) : null,
          it.replayable ? sp : el("span", { class: "muted", text: "(not replayable: table test / parametrised)" })),
        it.message && it.status !== "passed" ? el("div", {}, el("h3", { text: "Assessment" }), el("pre", { text: it.message })) : null,
        it.longrepr ? el("details", {}, el("summary", { text: "Log" }), el("pre", { text: it.longrepr })) : null));
    }
  } else if (s && s.type === "suite") {
    const items = st.items.filter(i => i.group === s.id);
    main.append(el("div", { class: "tm-card" }, el("h3", { text: `Test suite: ${s.id}` }),
      ...items.map(i => el("div", { class: "tm-node", onclick: () => { S.tm.sel = { id: i.nodeid, type: "case" }; renderTM(); } },
        el("span", { class: `st-ic ${i.status || ""}` }), `${i.tc} ${i.name}`, el("span", { class: "muted", style: "margin-left:auto", text: (i.bugs || []).join(" ") })))));
  } else main.append(el("div", { class: "tm-card" }, el("h3", { text: "Test Manager" }),
    el("div", { text: "Test file → test suites (one per requirement) → test cases. Select an item and press Run, or open a test case and use 'Run in harness' to watch it on the model canvas." })));
  box.append(el("div", { class: "tm" }, tree, main));
}

// =====================================================================================
// Views, toolstrip, websocket
// =====================================================================================
function showView(v) {
  S.view = v;
  for (const id of ["model", "charts", "sdi", "tm", "tasks"]) $(`#view-${id}`).classList.toggle("hidden", id !== v);
  if (window.TaskTiming) {
    if (!S.taskView) S.taskView = window.TaskTiming.mount($("#view-tasks"));
    v === "tasks" ? S.taskView.show() : S.taskView.hide();
  }
  document.querySelectorAll(".wtab").forEach(t => t.classList.toggle("active", t.dataset.view === v));
  if (v === "charts") { renderCharts(); S.sfLast = 0; updateCharts(); }
  if (v === "sdi") { renderSDI(); if (S.srv.on) srvRefresh().then(renderSDI); }
  if (v === "tm") refreshTests();
  if (v === "model") setTimeout(applyVB, 0);
  $("#crumb").textContent = `${S.model.name}`;
  renderTree();
}
function initToolstrip() {
  $("#btn-run").onclick = () => api("/api/sim", { cmd: S.running ? "pause" : "start", speed: S.speed });
  $("#btn-step").onclick = () => api("/api/sim", { cmd: "step", seconds: 0.1 });
  $("#btn-stop").onclick = async () => { await api("/api/sim", { cmd: "pause" }); await api("/api/sim", { cmd: "reset" }); diag("Simulation stopped (reset to t = 0)"); };
  $("#btn-stepback").onclick = async () => { await api("/api/sim", { cmd: "reset" }); await api("/api/sim", { cmd: "start" }); diag("Simulation restarted"); };
  $("#pacing").onchange = e => { S.speed = Number(e.target.value); api("/api/sim", { cmd: "speed", speed: S.speed }); };
  $("#stop-time").onchange = e => { const v = parseFloat(e.target.value); S.stopTime = isFinite(v) ? v : Infinity; };
  $("#btn-values").onclick = () => { S.showValues = !S.showValues; $("#btn-values").classList.toggle("on", S.showValues); updateModel(); };
  $("#btn-values").classList.toggle("on", S.showValues);
  $("#btn-fit").onclick = () => { showView("model"); fitView(); };
  $("#btn-seq").onclick = openSeq;
  document.querySelectorAll("[data-view]").forEach(b => b.addEventListener("click", () => showView(b.dataset.view)));
  $("#diag-toggle").onclick = () => $("#diag").classList.toggle("collapsed");
  window.addEventListener("resize", () => { if (S.view === "model") applyVB(); drawSDI(); });
}

let lastEventsLen = 0, frame = 0;
function onMessage(m) {
  if (S.pb) S.pb.onMessage(m);
  const pb = m.playback;
  if ((pb && pb.jump) || (!!pb !== !!S.inPlayback)) {
    S.lastT = null;
    newRun(pb ? `playback of ${pb.name} from t=${pb.t.toFixed(3)} s` : (S.inPlayback ? "back to live" : ""));
    if (!pb && S.inPlayback) S.sfLast = 0;
  }
  S.inPlayback = !!pb;
  document.body.classList.toggle("playback", !!pb);
  if (S.benchId !== null && m.bench_id !== S.benchId) {
    api("/api/meta").then(meta => { S.meta = meta; renderProps(); });
    newRun(m.branch && m.branch.status === "done" && !(m.replay && m.replay.status === "running") ? "bench replaced (re-run, continue live)" : "bench replaced (test replay)");
  }
  S.benchId = m.bench_id;
  const wasReplay = S.replay && S.replay.status === "running";
  S.replay = m.replay;
  if (wasReplay && S.replay && S.replay.status !== "running") diag(`Replay ${S.replay.nodeid.split("::").pop()}: ${S.replay.status.toUpperCase()} – ${S.replay.message}`, S.replay.status === "passed" ? "info" : "error");
  S.sig = m.signals; S.running = m.running; S.t = m.t;
  for (const e of m.events || []) diag(e.text, e.level);
  logSample(m.t, m.signals);
  if (!pb && S.running && m.t >= S.stopTime) { api("/api/sim", { cmd: "pause" }); diag(`Simulation paused at stop time ${S.stopTime} s`); }
  if (m.tests_version !== null && m.tests_version !== undefined && m.tests_version !== S.testsVersion) { S.testsVersion = m.tests_version; refreshTests(); }
  const replaying = S.replay && S.replay.status === "running";
  $("#run-ic").textContent = S.running ? "⏸" : "▶"; $("#run-lbl").textContent = S.running ? "Pause" : "Run";
  $("#st-state").textContent = pb ? `Playback: ${pb.name}${pb.playing ? ` (${pb.speed}×)` : " (paused)"}` : replaying ? "Running (test replay)" : S.running ? "Running" : (m.t > 0 ? "Paused" : "Ready");
  $("#st-replay").textContent = replaying ? `▶ ${S.replay.nodeid.split("::").pop()} (${S.replay.speed}×)` : "";
  $("#st-time").textContent = `T=${m.t.toFixed(3)}`;
  $("#st-load").textContent = S.running ? `load ${(m.load * 100).toFixed(0)} %` : "";
  if (S.view === "model") updateModel();
  updateCharts();  // also when hidden: transitions go to the Diagnostic Viewer
  updatePropsLive();
  S.scopes = S.scopes.filter(s => !s.w.closed); S.scopes.forEach(drawScope);
  if (S.view === "sdi" && (++frame % 3 === 0)) { const list = $(".sdi-list"); drawSDI(); if (list && S.sdi.tab === "inspect" && frame % 15 === 0) renderSdiList(list); }
  if (S.seqWin && !S.seqWin.w.closed && frame % 5 === 0) refreshSeq();
  if (S.view === "tm" && S.tests && S.tests.running && frame % 5 === 0) refreshTests();
  frame++;
}
function connect() {
  const ws = new WebSocket(S.pb ? S.pb.wsUrl() : `ws://${location.host}/ws`);
  ws.onmessage = ev => onMessage(JSON.parse(ev.data));
  ws.onclose = () => { diag("connection to the bench lost - retrying", "error"); setTimeout(connect, 1500); };
}
async function init() {
  S.meta = await api("/api/meta");
  S.srv.on = !!S.meta.recorder;
  setInterval(async () => {
    if (!S.srv.on || S.view !== "sdi") return;
    const n = S.srv.runs.length; await srvRefresh();
    if (S.srv.runs.length !== n) renderSDI(); else drawSDI();
  }, 1000);
  S.model = S.meta.layout.simulink;
  if (!S.model) { document.body.textContent = "This bench has no Simulink-style model (layout.simulink)."; return; }
  document.title = S.model.name;
  $("#model-title").textContent = `${S.model.name}  ·  ${S.meta.name}`;
  $("#st-solver").textContent = S.model.solver || "";
  const hw = Object.values(S.meta.buses).some(b => b.hardware !== "virtual");
  $("#sim-mode").textContent = `Mode: ${hw ? "Hardware-in-the-Loop / mixed" : "Software-in-the-Loop"}`;
  if (S.meta.recorder && window.Playback) {
    S.pb = window.Playback.mount($("#playback-host"), { toast: msg => diag(msg) });
    window.xilPlayback = () => S.pb.state();
    $("#btn-playback").onclick = () => S.pb.toggle();
  } else $("#btn-playback").disabled = true;
  initToolstrip(); renderModel(); initPanZoom(); renderTree(); renderProps(); renderCharts();
  showView("model");
  diag(`Model ${S.model.name} loaded (${S.model.blocks.length} blocks, ${S.model.lines.length} lines)`);
  if (S.meta.tests) refreshTests();
  connect();
}
init();

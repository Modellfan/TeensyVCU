// xilbench generic dashboard. Rendering is driven by the project layout from /api/meta.
"use strict";

const S = { meta: null, sig: {}, hist: {}, histT: [], running: false, frames: [], tracePaused: false,
  consoles: {}, events: [], tab: 0, panels: [], tests: null, testsVersion: null, benchId: null, replay: null,
  testsUi: { filter: "", status: "all", speed: 1, sel: new Set(), open: new Set(), draw: null } };

async function refreshTests() {
  S.tests = await api("/api/tests");
  if (S.testsUi.draw && document.querySelector(".tests")) S.testsUi.draw();
}

function showReplay(r) {
  const b = $("#replay-banner");
  if (!r) { b.classList.add("hidden"); return; }
  b.classList.remove("hidden");
  b.className = `replay ${r.status}`;
  const name = r.nodeid.split("::").pop();
  b.textContent = r.status === "running"
    ? `▶ Replay ${name} läuft (${r.speed}×) – die anderen Tabs zeigen den Testverlauf live`
    : `Replay ${name}: ${r.status.toUpperCase()} – ${r.message}`;
}
const HIST_MAX = 3000;
const $ = (sel, el = document) => el.querySelector(sel);
const el = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined) continue;
    if (k === "class") e.className = v; else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else e.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) e.append(k);
  return e;
};

function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.classList.remove("hidden");
  clearTimeout(toast.h); toast.h = setTimeout(() => t.classList.add("hidden"), 2500);
}

async function api(path, body) {
  const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body) } : {});
  const j = await r.json();
  if (!r.ok) toast(j.error || "request failed");
  return j;
}

// ------------------------------------------------------------------ formatting
function fmt(v, spec = {}) {
  if (v === undefined) return "–";
  if (v === null) return "n/a";
  if (spec.enum) { const name = spec.enum[String(Math.round(v))]; return name !== undefined ? name : String(v); }
  if (spec.bits) {
    const n = Math.round(v); if (!n) return spec.none || "none";
    return Object.entries(spec.bits).filter(([b]) => n & (1 << Number(b))).map(([, nm]) => nm).join(", ") || `0x${n.toString(16)}`;
  }
  if (typeof v === "number") {
    const d = spec.digits !== undefined ? spec.digits : (Math.abs(v) >= 100 ? 1 : 3);
    return v.toFixed(d) + (spec.unit ? " " + spec.unit : "");
  }
  return String(v) + (spec.unit ? " " + spec.unit : "");
}

function stateClass(v, spec) {
  if (!spec.good && !spec.bad && !spec.warn) return "";
  const n = Math.round(v);
  if (spec.bad && spec.bad.includes(n)) return "state-bad";
  if (spec.warn && spec.warn.includes(n)) return "state-warn";
  if (spec.good && spec.good.includes(n)) return "state-ok";
  return "state-idle";
}

// ------------------------------------------------------------------ panels
const PANELS = {
  kv(p) {
    const tb = el("tbody");
    const rows = p.rows.map(r => {
      const td = el("td", { class: "val" });
      tb.append(el("tr", {}, el("td", { text: r.label ?? r.sig, title: r.sig }), td));
      return [r, td];
    });
    return { body: el("table", { class: "kv" }, tb), update() {
      for (const [r, td] of rows) {
        const v = S.sig[r.sig];
        if (r.bits) {
          td.replaceChildren();
          const n = Math.round(v || 0);
          if (!n) td.append(el("span", { class: "muted", text: v === undefined ? "–" : (r.none || "none") }));
          else for (const [b, nm] of Object.entries(r.bits)) if (n & (1 << Number(b))) td.append(el("span", { class: "badge", text: nm }));
        } else { td.textContent = fmt(v, r); td.className = "val " + stateClass(v, r); }
      }
    } };
  },

  chart(p) {
    const cv = el("canvas", { class: "chart" });
    const legend = el("div", { class: "legend" });
    p.series.forEach((s, i) => { S.hist[s.sig] = S.hist[s.sig] || []; legend.append(el("span", {},
      el("i", { style: `background:var(--s${(i % 6) + 1})` }), s.label || s.sig)); });
    const win = p.window || 60;
    return { body: el("div", {}, cv, legend), update() {
      const W = cv.clientWidth, H = cv.clientHeight, dpr = window.devicePixelRatio || 1;
      if (cv.width !== W * dpr) { cv.width = W * dpr; cv.height = H * dpr; }
      const c = cv.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0); c.clearRect(0, 0, W, H);
      const T = S.histT; if (!T.length) return;
      const tEnd = T[T.length - 1], tStart = tEnd - win;
      let i0 = T.findIndex(t => t >= tStart); if (i0 < 0) i0 = 0;
      let lo = p.min, hi = p.max;
      if (lo === undefined || hi === undefined) {
        let a = Infinity, b = -Infinity;
        for (const s of p.series) for (let i = i0; i < T.length; i++) { const v = S.hist[s.sig][i]; if (v != null) { a = Math.min(a, v); b = Math.max(b, v); } }
        if (!isFinite(a)) { a = 0; b = 1; } if (a === b) { a -= 1; b += 1; }
        const pad = (b - a) * 0.08; lo = lo ?? a - pad; hi = hi ?? b + pad;
      }
      const css = getComputedStyle(document.documentElement);
      const L = 46, R = 6, Tp = 6, B = 18;
      c.strokeStyle = css.getPropertyValue("--line"); c.fillStyle = css.getPropertyValue("--muted");
      c.font = "11px Consolas, monospace"; c.lineWidth = 1;
      for (let k = 0; k <= 4; k++) {
        const y = Tp + (H - Tp - B) * k / 4, v = hi - (hi - lo) * k / 4;
        c.beginPath(); c.moveTo(L, y); c.lineTo(W - R, y); c.stroke();
        c.fillText(Math.abs(v) >= 100 ? v.toFixed(0) : v.toFixed(2), 2, y + 4);
      }
      c.fillText(`-${win}s`, L, H - 4); c.fillText(`${tEnd.toFixed(1)}s`, W - R - 50, H - 4);
      const X = t => L + (W - L - R) * (t - tStart) / win, Y = v => Tp + (H - Tp - B) * (hi - v) / (hi - lo);
      p.series.forEach((s, si) => {
        c.strokeStyle = css.getPropertyValue(`--s${(si % 6) + 1}`); c.lineWidth = 1.6; c.beginPath();
        let pen = false; const h = S.hist[s.sig];
        for (let i = i0; i < T.length; i++) { const v = h[i]; if (v == null) { pen = false; continue; }
          if (!pen) { c.moveTo(X(T[i]), Y(v)); pen = true; } else c.lineTo(X(T[i]), Y(v)); }
        c.stroke();
      });
    } };
  },

  heatmap(p) {
    const grid = el("div", { class: "heat" });
    const scale = el("div", { class: "scale" });
    const cells = [];
    grid.style.gridTemplateColumns = `56px repeat(${p.cols}, minmax(0,1fr))`;
    for (let r = 0; r < p.rows; r++) {
      grid.append(el("div", { class: "rowlabel", text: (p.rowLabel || "row {r}").replace("{r}", r) }));
      for (let c = 0; c < p.cols; c++) {
        const d = el("div", { class: "cell" }); grid.append(d); cells.push([r, c, d]);
      }
    }
    return { body: el("div", {}, grid, scale), update() {
      const valid = v => typeof v === "number" && !(p.ignoreZero && v === 0);
      let vals = cells.map(([r, c]) => S.sig[p.pattern.replace("{r}", r).replace("{c}", c)]).filter(valid);
      if (!vals.length) return;
      const lo = p.min ?? Math.min(...vals), hi = p.max ?? Math.max(...vals), span = Math.max(hi - lo, p.minSpan || 1e-6);
      for (const [r, c, d] of cells) {
        const v = S.sig[p.pattern.replace("{r}", r).replace("{c}", c)];
        if (!valid(v)) { d.style.background = "var(--chip)"; d.textContent = typeof v === "number" ? "–" : ""; continue; }
        const f = Math.min(1, Math.max(0, (v - lo) / span));
        d.style.background = `hsl(${220 - 220 * f} 75% ${62 - 8 * f}%)`;
        d.textContent = p.digits !== undefined ? v.toFixed(p.digits) : v.toFixed(3);
        d.title = `${p.pattern.replace("{r}", r).replace("{c}", c)} = ${v}`;
        if (p.marker) d.classList.toggle("bal", !!S.sig[p.marker.replace("{r}", r).replace("{c}", c)]);
      }
      scale.replaceChildren(el("span", { text: `${lo.toFixed(3)} ${p.unit || ""}` }),
        el("span", { text: `Δ ${(Math.max(...vals) - Math.min(...vals)).toFixed(4)} ${p.unit || ""}` }),
        el("span", { text: `${hi.toFixed(3)} ${p.unit || ""}` }));
    } };
  },

  trace(p) {
    const box = el("div", { class: "trace" });
    const busSel = el("select", {}, el("option", { value: "", text: "all buses" }),
      ...Object.keys(S.meta.buses).map(b => el("option", { value: b, text: b })));
    const idf = el("input", { type: "text", placeholder: "IDs hex, e.g. 41A 437", size: "18" });
    const pause = el("button", { class: "btn", text: "Pause", onclick: () => { S.tracePaused = !S.tracePaused; pause.textContent = S.tracePaused ? "Resume" : "Pause"; } });
    const stats = el("table", { class: "kv" });
    const statsBtn = el("button", { class: "btn", text: "ID statistics", onclick: async () => {
      const rows = await api("/api/bus_table");
      stats.replaceChildren(el("tr", {}, el("td", { text: "bus / id" }), el("td", { text: "count · period ms" })),
        ...rows.map(r => el("tr", {}, el("td", { text: `${r.bus} ${r.id.toString(16).toUpperCase().padStart(3, "0")}` }),
          el("td", { class: "val", text: `${r.count} · ${r.period_ms}` }))));
    } });
    return { body: el("div", {}, el("div", { class: "toolbar" }, busSel, idf, pause, statsBtn), box, stats), update() {
      if (S.tracePaused) return;
      const ids = idf.value.trim() ? idf.value.trim().split(/[ ,]+/).map(x => parseInt(x, 16)) : null;
      const list = S.frames.filter(f => (!busSel.value || f.bus === busSel.value) && (!ids || ids.includes(f.id))).slice(-200);
      box.replaceChildren(...list.map(f => el("div", { class: f.src === "dut" ? "src-dut" : (f.src === "__wire__" ? "src-wire" : ""),
        text: `${f.t.toFixed(4).padStart(10)} ${f.bus.padEnd(8)} ${(f.ext ? f.id.toString(16).padStart(8, "0") : f.id.toString(16).padStart(3, "0")).toUpperCase()} [${f.data.length / 2}] ${f.data.match(/../g)?.join(" ") || ""}  ${f.src}` })));
      box.scrollTop = box.scrollHeight;
    } };
  },

  console(p) {
    const box = el("div", { class: "console" });
    const inp = el("input", { type: "text", placeholder: p.placeholder || "command (Enter)", style: "flex:1" });
    inp.addEventListener("keydown", e => { if (e.key === "Enter" && inp.value) { api("/api/console", { node: p.node, text: inp.value }); inp.value = ""; } });
    const quick = (p.quick || []).map(q => el("button", { class: "btn", text: q.label, title: q.cmd,
      onclick: () => api("/api/console", { node: p.node, text: q.cmd }) }));
    const clear = el("button", { class: "btn", text: "Clear", onclick: () => { S.consoles[p.node] = []; box.textContent = ""; } });
    let shown = 0;
    return { body: el("div", {}, el("div", { class: "toolbar" }, inp, ...quick, clear), box), update() {
      const lines = S.consoles[p.node] || [];
      if (lines.length === shown) return;
      const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 20;
      box.textContent = lines.slice(-1500).join("\n"); shown = lines.length;
      if (atBottom) box.scrollTop = box.scrollHeight;
    } };
  },

  params(p) {
    const wrap = el("div", { class: "params" });
    for (const nodeName of p.nodes) {
      const plist = S.meta.params[nodeName]; if (!plist) continue;
      const groups = p.groups || ["control", "settings", "faults"];
      for (const g of groups) {
        const items = plist.filter(x => x.group === g && (!p.only || p.only.includes(`${nodeName}.${x.name}`)));
        if (!items.length) continue;
        const det = el("details", g === "control" || p.open ? { open: "" } : {}, el("summary", { text: `${nodeName} · ${g}` }));
        for (const prm of items) det.append(paramRow(nodeName, prm));
        wrap.append(det);
      }
    }
    return { body: wrap, update() {} };
  },

  events(p) {
    const box = el("div", { class: "events console", style: "height:220px" });
    return { body: box, update() {
      box.replaceChildren(...S.events.slice(-150).map(e => el("div", { class: e.level, text: `${e.t.toFixed(3).padStart(9)}  ${e.text}` })));
      box.scrollTop = box.scrollHeight;
    } };
  },

  tasks(p) {
    const body = el("div");
    if (!window.TaskTiming) return { body, update() {} };
    const view = window.TaskTiming.mount(body);
    view.show();
    return { body, update() {}, destroy() { view.hide(); } };
  },

  tests(p) {
    const T = S.testsUi;
    const body = el("div", { class: "tests" });
    const bar = el("div", { class: "toolbar" });
    const filt = el("input", { type: "text", placeholder: "filter (name, TC, BUG, REQ)", size: "24", value: T.filter });
    filt.addEventListener("input", () => { T.filter = filt.value; draw(); });
    const stSel = el("select", {}, ...["all", "failed", "xfailed", "xpassed", "passed", "not run"].map(v => el("option", { value: v, text: v === "all" ? "all statuses" : v })));
    stSel.value = T.status; stSel.onchange = () => { T.status = stSel.value; draw(); };
    const spSel = el("select", { title: "Replay speed (real-time factor)" }, ...[0.5, 1, 2, 5].map(v => el("option", { value: String(v), text: `replay ${v}×` })));
    spSel.value = String(T.speed); spSel.onchange = () => { T.speed = Number(spSel.value); };
    const run = ids => api("/api/tests/run", { nodeids: ids }).then(r => r.ok && toast(ids ? `running ${ids.length} test(s)` : "running all tests"));
    const btnAll = el("button", { class: "btn primary", text: "Run all", onclick: () => run(null) });
    const btnSel = el("button", { class: "btn", text: "Run selected", onclick: () => T.sel.size ? run([...T.sel]) : toast("nothing selected") });
    const btnFail = el("button", { class: "btn", text: "Run failed", onclick: () => {
      const ids = (S.tests?.items || []).filter(i => ["failed", "error", "xpassed"].includes(i.status)).map(i => i.nodeid);
      ids.length ? run(ids) : toast("no failed tests"); } });
    const btnStop = el("button", { class: "btn", text: "Stop", onclick: () => api("/api/tests/stop", {}) });
    const btnColl = el("button", { class: "btn", text: "Reload list", title: "collect tests again (after editing test files)", onclick: () => api("/api/tests/collect", {}) });
    const report = el("a", { class: "btn", href: "/api/tests/report", target: "_blank", text: "Report" });
    bar.append(btnAll, btnSel, btnFail, btnStop, btnColl, filt, stSel, spSel, report);
    const summary = el("div", { class: "tsummary" });
    const prog = el("div", { class: "progress" }, el("div", { class: "bar" }));
    const table = el("div", { class: "ttable" });
    body.append(bar, summary, prog, table);

    function matches(it) {
      if (T.status !== "all" && (it.status || "not run") !== T.status) return false;
      if (!T.filter) return true;
      const q = T.filter.toLowerCase();
      return [it.name, it.tc, it.group, it.doc, (it.bugs || []).join(" ")].some(x => (x || "").toLowerCase().includes(q));
    }
    function badge(st) { st = st || "not run"; return el("span", { class: `tbadge t-${st.replace(" ", "-")}`, text: st }); }
    function draw() {
      const st = S.tests;
      if (!st) { table.textContent = "loading…"; return; }
      if (!st.available) { table.textContent = "No test configuration for this bench."; return; }
      const c = st.counts || {};
      summary.replaceChildren(
        el("span", { class: "muted", text: st.running ? (st.mode === "collect" ? "collecting… " : `running ${st.current || ""} `) : (st.finished ? `last run finished ${new Date(st.finished * 1000).toLocaleTimeString()} ` : "") }),
        ...["passed", "xfailed", "failed", "error", "xpassed", "skipped", "queued", "running", "not run"].filter(k => c[k]).map(k => el("span", { class: "chip" }, badge(k), ` ${c[k]}`)));
      const pr = st.progress; const bar = prog.firstChild;
      prog.style.display = st.running && pr ? "block" : "none";
      if (pr && pr.total) bar.style.width = `${(100 * pr.done / pr.total).toFixed(1)}%`;
      report.style.display = st.report ? "" : "none";
      [btnAll, btnSel, btnFail, btnColl].forEach(b => b.disabled = st.running);
      btnStop.disabled = !st.running;
      const rows = [];
      for (const g of st.groups) {
        const items = st.items.filter(i => i.group === g && matches(i));
        if (!items.length) continue;
        const gc = {}; items.forEach(i => { const k = i.status || "not run"; gc[k] = (gc[k] || 0) + 1; });
        const gsel = el("input", { type: "checkbox", title: "select group" });
        gsel.checked = items.every(i => T.sel.has(i.nodeid));
        gsel.onchange = () => { items.forEach(i => gsel.checked ? T.sel.add(i.nodeid) : T.sel.delete(i.nodeid)); draw(); };
        rows.push(el("div", { class: "tgroup" }, gsel, el("b", { text: g }),
          el("span", { class: "gcounts" }, ...Object.entries(gc).map(([k, v]) => el("span", {}, badge(k), ` ${v} `))),
          el("button", { class: "btn small", text: "Run group", disabled: st.running ? "" : null, onclick: () => run(items.map(i => i.nodeid)) })));
        for (const it of items) {
          const cb = el("input", { type: "checkbox" }); cb.checked = T.sel.has(it.nodeid);
          cb.onchange = () => { cb.checked ? T.sel.add(it.nodeid) : T.sel.delete(it.nodeid); };
          const open = T.open.has(it.nodeid);
          const first = (it.doc || "").split("\n")[0];
          const actions = el("span", { class: "tact" },
            el("button", { class: "btn small", text: "Run", disabled: st.running ? "" : null, onclick: () => run([it.nodeid]) }),
            it.replayable && st.replay_available ? el("button", { class: "btn small", text: "Replay ▶", title: "run this test live on a fresh bench; watch it on the other tabs",
              onclick: () => api("/api/tests/replay", { nodeid: it.nodeid, speed: T.speed }).then(r => r.ok && toast("replay started – watch Overview / Battery / CAN")) }) : null,
            el("button", { class: "btn small ghost", text: open ? "▲" : "▼", title: "details", onclick: () => { open ? T.open.delete(it.nodeid) : T.open.add(it.nodeid); draw(); } }));
          rows.push(el("div", { class: "trow" }, cb, badge(it.status), el("span", { class: "ttc", text: it.tc || "" }),
            el("span", { class: "tname" }, el("span", { text: it.name }), first ? el("span", { class: "tdoc", text: first }) : null,
              it.message && it.status !== "passed" ? el("span", { class: "tmsg", text: it.message }) : null),
            el("span", { class: "tbugs", text: (it.bugs || []).join(" ") }),
            el("span", { class: "tdur", text: it.duration != null ? `${it.duration.toFixed(1)} s` : "" }), actions));
          if (open) rows.push(el("div", { class: "tdetail" },
            el("div", { class: "muted", text: it.nodeid }), el("pre", { text: it.doc || "" }),
            it.xfail_reason ? el("div", {}, el("b", { text: "Known bug: " }), it.xfail_reason) : null,
            it.longrepr ? el("pre", { class: "tlong", text: it.longrepr }) : null));
        }
      }
      if (st.output_tail && st.running === false && st.exitstatus > 1)
        rows.push(el("pre", { class: "tlong", text: st.output_tail.join("\n") }));
      table.replaceChildren(...rows);
    }
    T.draw = draw;
    draw();
    return { body, update() {} };
  },

  schematic(p) {
    const box = el("div", { class: "schematic", text: "loading…" });
    let binds = [];
    fetch(p.src).then(r => r.text()).then(svg => {
      box.innerHTML = svg;
      binds = [...box.querySelectorAll("[data-sig],[data-on],[data-state]")];
    });
    return { body: box, update() {
      for (const e of binds) {
        if (e.dataset.sig) {
          const v = S.sig[e.dataset.sig];
          const spec = { digits: e.dataset.digits !== undefined ? Number(e.dataset.digits) : undefined, unit: e.dataset.unit };
          if (e.dataset.enum) spec.enum = JSON.parse(e.dataset.enum);
          e.textContent = (e.dataset.prefix || "") + fmt(v, spec);
        }
        if (e.dataset.on) {
          const expr = e.dataset.on.split("&&").map(x => x.trim());
          e.classList.toggle("on", expr.every(k => k.startsWith("!") ? !S.sig[k.slice(1)] : !!S.sig[k]));
        }
        if (e.dataset.state) {
          const map = JSON.parse(e.dataset.map || "{}"); const v = S.sig[e.dataset.state];
          e.classList.remove("st-ok", "st-bad", "st-warn");
          const cls = map[String(Math.round(v))]; if (cls) e.classList.add(cls);
        }
      }
    } };
  },
};

const PARAM_INPUTS = [];  // [path, element, kind] - kept in sync with the live value

function paramRow(node, prm) {
  const path = `${node}.${prm.name}`;
  let input;
  const send = v => api("/api/set", { path, value: v }).then(r => { if (r.ok) toast(`${path} = ${JSON.stringify(v)}`); });
  if (prm.kind === "bool") {
    input = el("input", { type: "checkbox" }); input.checked = !!prm.value;
    input.addEventListener("change", () => send(input.checked));
  } else if (prm.kind === "enum") {
    input = el("select", {}, ...Object.entries(prm.options).map(([k, v]) => el("option", { value: JSON.stringify(v), text: k })));
    input.value = JSON.stringify(prm.value);
    input.addEventListener("change", () => send(JSON.parse(input.value)));
  } else if (prm.kind === "action") {
    const arg = el("input", { type: "text", placeholder: "value", size: "5" });
    input = el("span", { style: "display:flex;gap:4px" }, arg, el("button", { class: "btn", text: "Run", onclick: () => send(arg.value || null) }));
  } else {
    input = el("input", { type: "number", step: prm.step ?? "any" }); input.value = prm.value;
    if (prm.min != null) input.min = prm.min; if (prm.max != null) input.max = prm.max;
    input.addEventListener("change", () => send(Number(input.value)));
  }
  if (prm.kind !== "action") PARAM_INPUTS.push([path, input, prm.kind]);
  return el("div", { class: `prow ${prm.group}` },
    el("label", { class: "pname", text: prm.name + (prm.unit ? ` [${prm.unit}]` : "") }, el("span", { class: "pdesc", text: prm.desc })), input);
}

// ------------------------------------------------------------------ layout
function renderTab(i) {
  S.tab = i;
  document.querySelectorAll(".tab").forEach((t, k) => t.classList.toggle("active", k === i));
  const grid = el("div", { class: "grid" });
  S.panels.forEach(x => x.destroy && x.destroy());
  S.panels = [];
  PARAM_INPUTS.length = 0;
  for (const p of S.meta.layout.tabs[i].panels) {
    const impl = PANELS[p.type]; if (!impl) continue;
    const inst = impl(p);
    const head = el("h3", {}, p.title || p.type, p.subtitle ? el("span", { class: "sub", text: p.subtitle }) : null);
    const panel = el("section", { class: "panel" }, head, inst.body);
    panel.style.gridColumn = `span ${p.span || 6}`;
    grid.append(panel); S.panels.push(inst);
  }
  $("#content").replaceChildren(grid);
  S.panels.forEach(x => x.update());
}

function collectHistory() {
  const sigs = new Set();
  for (const tab of S.meta.layout.tabs) for (const p of tab.panels) if (p.type === "chart") p.series.forEach(s => sigs.add(s.sig));
  return [...sigs];
}

// recorded history of the chart signals before the playback time (the charts then continue live)
async function prefillHistory(pb) {
  if (!S.histSigs.length) return;
  const q = new URLSearchParams({ sigs: S.histSigs.join(","), run: pb.run, t0: Math.max(0, pb.t - 60), t1: pb.t, n: 300 });
  try {
    const g = await api(`/api/record/grid?${q}`);
    if (!g.t || !g.t.length) return;
    S.histT = g.t.slice();
    for (const k of S.histSigs) S.hist[k] = (g.data[k] || g.t.map(() => null)).slice();
  } catch (e) {}
}

function onMessage(m) {
  if (S.pb) S.pb.onMessage(m);
  const pb = m.playback;
  if ((pb && pb.jump) || (!!pb !== !!S.inPlayback)) {  // jump in time / playback on or off: start fresh
    S.frames = []; S.events = []; S.consoles = {}; S.histT = []; for (const k in S.hist) S.hist[k] = [];
    if (pb) prefillHistory(pb);
  }
  S.inPlayback = !!pb;
  document.body.classList.toggle("playback", !!pb);
  if (S.benchId !== null && m.bench_id !== S.benchId) {  // bench swapped (test replay): reload meta, keep tab
    S.benchId = m.bench_id;
    api("/api/meta").then(meta => { S.meta = meta; S.frames = []; S.consoles = {}; renderTab(S.tab); });
  }
  S.benchId = m.bench_id;
  showReplay(m.replay);
  if (m.tests_version !== null && m.tests_version !== undefined && m.tests_version !== S.testsVersion) {
    S.testsVersion = m.tests_version; refreshTests();
  }
  S.sig = m.signals; S.running = m.running;
  const T = S.histT; const t = m.t;
  if (T.length && t < T[T.length - 1]) { S.histT = []; for (const k in S.hist) S.hist[k] = []; }
  S.histT.push(t);
  for (const k of S.histSigs) { (S.hist[k] = S.hist[k] || []).push(m.signals[k] ?? null); }
  if (S.histT.length > HIST_MAX) { S.histT.shift(); for (const k of S.histSigs) S.hist[k].shift(); }
  if (!S.tracePaused) { S.frames.push(...m.frames); if (S.frames.length > 2000) S.frames.splice(0, S.frames.length - 2000); }
  S.events.push(...m.events); if (S.events.length > 500) S.events.splice(0, S.events.length - 500);
  for (const [n, lines] of Object.entries(m.console || {})) { (S.consoles[n] = S.consoles[n] || []).push(...lines);
    if (S.consoles[n].length > 3000) S.consoles[n].splice(0, S.consoles[n].length - 3000); }
  $("#sim-time").textContent = pb ? `⏵ ${t.toFixed(3)} s · ${pb.name}` : `${t.toFixed(3)} s`;
  $("#sim-time").classList.toggle("playback", !!pb);
  $("#btn-run").textContent = m.running ? "Pause" : "Start";
  const replaying = m.replay && m.replay.status === "running";
  $("#cpu-load").textContent = replaying ? "test replay" : (m.running ? `loop ${(m.load * 100).toFixed(0)} %` : "paused");
  const chips = $("#bus-chips"); chips.replaceChildren(...Object.entries(S.meta.buses).map(([b, info]) =>
    el("span", { class: "chip", title: info.hardware }, el("b", { text: b }), ` ${info.hardware === "virtual" ? "sim" : info.hardware} · ${m.signals[`bus.${b}.load_pct`] ?? 0}%`)));
  for (const p of S.panels) p.update();
  for (const [path, inp, kind] of PARAM_INPUTS) {
    const v = m.signals[path];
    if (v === undefined || document.activeElement === inp) continue;
    if (kind === "bool") inp.checked = !!v;
    else if (kind === "enum") inp.value = JSON.stringify(v);
    else if (String(inp.value) !== String(v)) inp.value = v;
  }
}

function connect() {
  const ws = new WebSocket(S.pb ? S.pb.wsUrl() : `ws://${location.host}/ws`);
  ws.onmessage = ev => onMessage(JSON.parse(ev.data));
  ws.onclose = () => { toast("connection lost - retrying"); setTimeout(connect, 1500); };
}

async function init() {
  try { const th = localStorage.getItem("xil-theme"); if (th) document.documentElement.dataset.theme = th; } catch (e) {}
  S.meta = await api("/api/meta");
  document.title = `xilbench – ${S.meta.name}`;
  $("#bench-name").textContent = S.meta.name;
  S.histSigs = collectHistory();
  const tabs = $("#tabs");
  S.meta.layout.tabs.forEach((t, i) => tabs.append(el("div", { class: "tab", text: t.title, onclick: () => renderTab(i) })));
  if (S.meta.tests) refreshTests();
  if (S.meta.recorder && window.Playback) {
    S.pb = window.Playback.mount($("#playback-host"), { toast });
    window.xilPlayback = () => S.pb.state();
    $(".simctl").append(el("button", { class: "btn", text: "⏪ Playback", onclick: () => S.pb.toggle(),
      title: S.meta.recorder.stored ? "Play back recorded runs (all signals, CAN frames, console, task runs), export, continue from a time"
        : "Play back the recording (signals only: no run store)" }));
  }
  renderTab(0);
  $("#btn-run").onclick = () => api("/api/sim", { cmd: S.running ? "pause" : "start" });
  setInterval(() => { if (S.tests && S.tests.running) refreshTests(); }, 1000);
  $("#btn-step").onclick = () => api("/api/sim", { cmd: "step", seconds: 0.1 });
  $("#btn-reset").onclick = () => api("/api/sim", { cmd: "reset" });
  $("#speed").onchange = e => api("/api/sim", { cmd: "speed", speed: Number(e.target.value) });
  $("#btn-theme").onclick = () => {
    const cur = document.documentElement.dataset.theme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const nxt = cur === "dark" ? "light" : "dark"; document.documentElement.dataset.theme = nxt;
    try { localStorage.setItem("xil-theme", nxt); } catch (e) {}
  };
  connect();
}
init();

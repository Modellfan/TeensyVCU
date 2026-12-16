// xilbench – Stateflow-style state charts, laid out automatically with ELK (elkjs, EPL-2.0).
//
// Chart model (from layout.simulink.charts, see teensy_bms/web/sl_charts.py):
//   { id, title, sig | instances:[{label,sig}], source, default, direction, open,
//     states:[{v,name,desc:[]}], groups:[{name,children:[v]}], transitions:[{from,to,label}] }
// Live data: exact state changes from the server recorder (/api/record/data), falling back to
// the websocket samples when no recorder runs.
(function () {
  "use strict";
  const NS = "http://www.w3.org/2000/svg";
  const STATE_COLORS = { FAULT: "#d23b2f", ERROR: "#d23b2f", INVALID: "#9a9a9a", INIT: "#9a9a9a", OPERATING: "#2e9d3a",
    CLOSED: "#2e9d3a", OPEN: "#5b8def", DRIVE: "#2e9d3a", CHARGE: "#2e9d3a", READY: "#77ac30", SLEEP: "#9a9a9a" };
  const FALLBACK = ["#0072bd", "#edb120", "#7e2f8e", "#4dbeee", "#a2142f", "#d95319", "#77ac30", "#333"];
  const HIST_S = 30;

  function sv(tag, attrs, ...kids) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) { if (k === "text") e.textContent = v; else e.setAttribute(k, v); }
    for (const k of kids) if (k) e.append(k);
    return e;
  }
  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) if (v !== null && v !== undefined) { if (k === "text") e.textContent = v; else if (k.startsWith("on")) e[k] = v; else e.setAttribute(k, v); }
    for (const k of kids) if (k !== null && k !== undefined) e.append(k);
    return e;
  }
  const measureCtx = document.createElement("canvas").getContext("2d");
  function textW(t, font) { measureCtx.font = font; return measureCtx.measureText(t).width; }
  const F_NAME = "600 12px 'Segoe UI', Arial, sans-serif", F_DESC = "10.5px Consolas, monospace", F_LBL = "11px 'Segoe UI', Arial, sans-serif";
  function stateColor(name, i) { return STATE_COLORS[name] || FALLBACK[i % FALLBACK.length]; }

  // ------------------------------------------------------------------ chart instance
  class Chart {
    constructor(model, host, opts) {
      this.m = model; this.opts = opts || {};
      this.sigs = model.sig ? [model.sig] : (model.instances || []).map(i => i.sig);
      this.inst = 0;                       // selected instance
      this.hist = {};                      // sig -> [[t, v], ...]
      this.counts = new Map();             // "a>b" -> n (all instances)
      this.extra = new Map();              // observed edges not in the model
      this.byV = new Map(model.states.map((s, i) => [s.v, { ...s, i }]));
      this.el = h("div", { class: "sf-chart", id: `sf-${model.id}` });
      this.head = h("div", { class: "sf-head" });
      this.chips = h("div", { class: "sf-chips" });
      this.svgBox = h("div", { class: "sf-canvas" });
      this.strip = h("canvas", { class: "sf-strip", height: 22 });
      this.foot = h("div", { class: "sf-foot" });
      this.el.append(this.head, this.chips, this.svgBox, this.strip, this.foot);
      host.append(this.el);
      this.head.append(h("span", { class: "sf-title", text: `Chart: ${model.title}` }),
        h("span", { class: "sf-crumb", text: `${opts.harness || "harness"} ▸ ${opts.block || "DUT"} ▸ ${model.title}` }),
        h("span", { class: "sf-src", text: model.source || "" }));
      this.renderChips();
      this.layout();
    }

    // ---------------- ELK layout
    async layout() {
      const m = this.m;
      if (!window.ELK) { this.svgBox.textContent = "ELK library not loaded (static/vendor/elk.bundled.js)"; return; }
      const elk = Chart.elk || (Chart.elk = new window.ELK());
      const grouped = new Map();
      for (const g of m.groups || []) for (const c of g.children) grouped.set(c, g.name);
      const nodeOf = s => {
        const w = Math.max(textW(s.name, F_NAME), ...s.desc.map(d => textW(d, F_DESC)), 70) + 26;
        return { id: `s${s.v}`, width: Math.ceil(w), height: 30 + 13 * s.desc.length + (s.desc.length ? 6 : 0) };
      };
      const root = {
        id: "root",
        layoutOptions: {
          "elk.algorithm": "layered", "elk.direction": m.direction || "RIGHT",
          "elk.hierarchyHandling": "INCLUDE_CHILDREN", "elk.edgeRouting": "SPLINES",
          "elk.layered.considerModelOrder.strategy": "NODES_AND_EDGES",
          "elk.layered.cycleBreaking.strategy": "MODEL_ORDER",
          "elk.layered.spacing.nodeNodeBetweenLayers": "60", "elk.spacing.nodeNode": "30",
          "elk.spacing.edgeLabel": "3", "elk.spacing.edgeNode": "16", "elk.padding": "[top=16,left=16,bottom=16,right=16]",
          "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX",
          "elk.aspectRatio": "3",  // packing of unconnected states (open charts)
        },
        children: [], edges: [],
      };
      const groups = {};
      for (const g of m.groups || []) {
        groups[g.name] = { id: `g${g.name}`, children: [], layoutOptions: { "elk.padding": "[top=30,left=14,bottom=14,right=14]" } };
        root.children.push(groups[g.name]);
      }
      if (m.default !== undefined && this.byV.has(m.default)) {
        const holder = grouped.has(m.default) ? groups[grouped.get(m.default)].children : root.children;
        holder.push({ id: "default", width: 8, height: 8 });
        root.edges.push({ id: "e-default", sources: ["default"], targets: [`s${m.default}`] });
      }
      for (const s of m.states) {
        const n = nodeOf(s);
        (grouped.has(s.v) ? groups[grouped.get(s.v)].children : root.children).push(n);
      }
      const ref = x => (typeof x === "string" ? `g${x}` : `s${x}`);
      m.transitions.forEach((t, k) => root.edges.push({
        id: `e${k}`, sources: [ref(t.from)], targets: [ref(t.to)],
        labels: t.label ? [{ id: `l${k}`, text: t.label, width: Math.ceil(textW(t.label, F_LBL)) + 6, height: 14 }] : [],
      }));
      for (const [key, x] of this.extra) {
        const [a, b] = key.split(">").map(Number);
        const txt = `${m.open ? "observed" : "not in model"}`;
        root.edges.push({ id: `x${a}_${b}`, sources: [`s${a}`], targets: [`s${b}`],
          labels: [{ id: `xl${a}_${b}`, text: txt, width: Math.ceil(textW(txt, F_LBL)) + 30, height: 14 }] });
      }
      let res;
      try { res = await elk.layout(root); } catch (e) { this.svgBox.textContent = `layout failed: ${e}`; return; }
      this.draw(res);
      this.refresh();
    }

    draw(g) {
      const m = this.m, W = Math.ceil(g.width), H = Math.ceil(g.height);
      const svg = sv("svg", { class: "sf-svg", width: W, height: H, viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "xMinYMin meet" });
      const mk = (id, color) => sv("marker", { id, viewBox: "0 0 10 10", refX: 9, refY: 5, markerWidth: 8, markerHeight: 8, orient: "auto-start-reverse" },
        sv("path", { d: "M0,0 L10,5 L0,10 z", fill: color }));
      svg.append(sv("defs", {}, mk(`sfa-${m.id}`, "#1f1f1f"), mk(`sfb-${m.id}`, "#0072bd"), mk(`sfr-${m.id}`, "#d23b2f"), mk(`sfg-${m.id}`, "#8a8a8a")));
      const abs = {};                       // node id -> absolute box
      const parent = {};
      const walk = (n, ox, oy) => { for (const c of n.children || []) { abs[c.id] = { x: ox + c.x, y: oy + c.y, w: c.width, h: c.height, n: c }; parent[c.id] = n.id; walk(c, ox + c.x, oy + c.y); } };
      walk(g, 0, 0);
      abs.root = { x: 0, y: 0, w: W, h: H };
      // ELK gives edge coordinates relative to the edge's container = lowest common ancestor
      const chain = id => { const out = []; let c = parent[id]; while (c) { out.push(c); c = parent[c]; } return out; };
      const containerOf = e => {
        if (e.container && abs[e.container]) return e.container;
        const a = chain(e.sources[0]), b = new Set(chain(e.targets[0]));
        return a.find(x => b.has(x)) || "root";
      };
      const shift = (sec, o) => o.x || o.y ? {
        startPoint: { x: sec.startPoint.x + o.x, y: sec.startPoint.y + o.y }, endPoint: { x: sec.endPoint.x + o.x, y: sec.endPoint.y + o.y },
        bendPoints: (sec.bendPoints || []).map(p => ({ x: p.x + o.x, y: p.y + o.y })) } : sec;
      this.stateEls = new Map(); this.edgeEls = new Map();
      // groups (superstates) first
      for (const gr of m.groups || []) {
        const b = abs[`g${gr.name}`]; if (!b) continue;
        svg.append(sv("rect", { class: "sf-group", x: b.x, y: b.y, width: b.w, height: b.h, rx: 14 }),
          sv("text", { class: "sf-gname", x: b.x + 10, y: b.y + 18, text: gr.name }));
      }
      // edges
      const edgeLayer = sv("g"), labelLayer = sv("g");
      for (const e of g.edges || []) {
        const off = abs[containerOf(e)] || abs.root;
        const raw = (e.sections || [])[0];
        const sec = raw ? shift(raw, off) : straight(abs[e.sources[0]], abs[e.targets[0]]); if (!sec) continue;
        const d = pathD(sec);
        const isDefault = e.id === "e-default", isExtra = e.id.startsWith("x");
        const cls = isExtra ? (m.open ? "sf-tr observed" : "sf-tr unexpected") : "sf-tr";
        const marker = isExtra ? (m.open ? `sfg-${m.id}` : `sfr-${m.id}`) : `sfa-${m.id}`;
        const p = sv("path", { class: cls, d, "marker-end": `url(#${marker})` });
        edgeLayer.append(p);
        if (isDefault) edgeLayer.append(sv("circle", { class: "sf-default", cx: sec.startPoint.x, cy: sec.startPoint.y, r: 4 }));
        let key = null;
        if (isExtra) key = e.id.slice(1).replace("_", ">");
        else if (!isDefault) { const t = m.transitions[Number(e.id.slice(1))]; key = `${t.from}>${t.to}`; }
        const lbls = [];
        for (const l of e.labels || []) {
          const lx = raw ? l.x + off.x : (sec.startPoint.x + sec.endPoint.x) / 2 - l.width / 2;
          const ly = raw ? l.y + off.y : (sec.startPoint.y + sec.endPoint.y) / 2 - 7;
          const tx = sv("text", { class: "sf-tl" + (isExtra && !m.open ? " unexpected" : ""), x: lx + 3, y: ly + 11 });
          tx.append(sv("tspan", { text: l.text }));
          const cnt = sv("tspan", { class: "sf-cnt", dx: 4, text: "" }); tx.append(cnt);
          labelLayer.append(tx); lbls.push(cnt);
        }
        if (key) { const lst = this.edgeEls.get(key) || []; lst.push({ p, cnt: lbls[0], marker }); this.edgeEls.set(key, lst); }
      }
      svg.append(edgeLayer);
      // states
      for (const s of m.states) {
        const b = abs[`s${s.v}`]; if (!b) continue;
        const grp = sv("g", { class: "sf-state", transform: `translate(${b.x},${b.y})` },
          sv("rect", { width: b.w, height: b.h, rx: 11 }),
          sv("text", { class: "sf-name", x: 9, y: 18, text: s.name }));
        if (s.desc.length) grp.append(sv("line", { x1: 0, x2: b.w, y1: 25, y2: 25, class: "sf-sep" }));
        s.desc.forEach((d, i) => grp.append(sv("text", { class: "sf-desc", x: 9, y: 38 + 13 * i, text: d })));
        const title = sv("title", { text: `${s.name} (value ${s.v})` }); grp.append(title);
        svg.append(grp); this.stateEls.set(s.v, grp);
      }
      svg.append(labelLayer);
      this.svgBox.replaceChildren(svg);
      this.strip.width = Math.max(W, 420);
    }

    // ---------------- data
    renderChips() {
      if (!this.m.instances) { this.chips.style.display = "none"; return; }
      this.chips.replaceChildren(...this.m.instances.map((ins, i) => {
        const chip = h("span", { class: "sf-chip" + (i === this.inst ? " sel" : ""), title: ins.sig, onclick: () => { this.inst = i; this.renderChips(); this.refresh(); } });
        const v = this.current(ins.sig), st = this.byV.get(v);
        chip.append(h("b", { text: ins.label }), " ", h("span", { class: "sf-chipstate", style: `color:${st ? stateColor(st.name, st.i) : "#999"}`, text: st ? st.name : "–" }));
        return chip;
      }));
    }
    current(sig) { const a = this.hist[sig]; return a && a.length ? Math.round(a[a.length - 1][1]) : undefined; }
    reset() { this.hist = {}; this.counts.clear(); if (this.extra.size) { this.extra.clear(); this.layout(); } }

    // changes: sig -> {t:[...], v:[...]} (exact, from the recorder); returns new transitions
    ingest(changes, isFullHistory) {
      const fresh = [];
      let relayout = false;
      for (const sig of this.sigs) {
        const c = changes[sig]; if (!c) continue;
        const a = this.hist[sig] || (this.hist[sig] = []);
        for (let i = 0; i < c.t.length; i++) {
          const t = c.t[i], v = Math.round(c.v[i]);
          const last = a.length ? a[a.length - 1] : null;
          if (last && t <= last[0] + 1e-9) continue;
          if (last && last[1] === v) continue;
          if (last) {
            const key = `${last[1]}>${v}`;
            this.counts.set(key, (this.counts.get(key) || 0) + 1);
            if (!this.modelHas(last[1], v) && !this.extra.has(key)) { this.extra.set(key, true); relayout = true; }
            fresh.push({ sig, from: last[1], to: v, t });
          }
          a.push([t, v]);
        }
        if (a.length > 2000) a.splice(0, a.length - 2000);
      }
      if (relayout) this.layout(); else this.refresh();
      return isFullHistory ? [] : fresh;
    }
    modelHas(a, b) {
      const m = this.m, grp = new Map();
      for (const g of m.groups || []) for (const c of g.children) grp.set(c, g.name);
      if (!this.byV.has(a) || !this.byV.has(b)) return true; // unknown value: nothing to draw
      return m.transitions.some(t => t.to === b && (t.from === a || (typeof t.from === "string" && grp.get(a) === t.from)));
    }

    refresh() {
      if (!this.stateEls) return;
      const sig = this.sigs[this.inst] ?? this.sigs[0];
      const a = this.hist[sig] || [];
      const v = a.length ? a[a.length - 1][1] : undefined;
      for (const [sv_, g] of this.stateEls) g.classList.toggle("active", sv_ === v);
      // last transition of the selected instance
      const lastKey = a.length > 1 ? `${a[a.length - 2][1]}>${a[a.length - 1][1]}` : null;
      for (const [key, lst] of this.edgeEls) for (const it of lst) {
        const on = key === lastKey;
        it.p.classList.toggle("last", on);
        it.p.setAttribute("marker-end", `url(#${on ? `sfb-${this.m.id}` : it.marker})`);
        const n = this.counts.get(key) || 0;
        if (it.cnt) it.cnt.textContent = n ? `${n}×` : "";
      }
      this.renderChips();
      this.drawStrip(sig);
      const st = this.byV.get(v), since = a.length ? a[a.length - 1][0] : null;
      const nT = [...this.counts.values()].reduce((x, y) => x + y, 0);
      this.foot.replaceChildren(
        h("span", { text: `${sig}` }),
        h("span", {}, "active: ", h("b", { style: st ? `color:${stateColor(st.name, st.i)}` : "", text: st ? st.name : (v === undefined ? "–" : `value ${v}`) })),
        h("span", { text: since !== null && this.opts.now ? `since ${(this.opts.now() - since).toFixed(2)} s (t=${since.toFixed(3)})` : "" }),
        h("span", { text: `${nT} transitions${this.m.instances ? " (all instances)" : ""}` }),
        ...(this.extra.size && !this.m.open ? [h("span", { class: "sf-warn", text: `${this.extra.size} transition(s) not in model` })] : []));
    }

    drawStrip(sig) {
      const cv = this.strip, c = cv.getContext("2d"), W = cv.width, H = cv.height;
      c.clearRect(0, 0, W, H);
      const a = this.hist[sig] || [], now = this.opts.now ? this.opts.now() : (a.length ? a[a.length - 1][0] : 0);
      const t0 = now - HIST_S, X = t => (t - t0) / HIST_S * (W - 2) + 1;
      c.fillStyle = "#f3f3f3"; c.fillRect(0, 0, W, H);
      for (let i = 0; i < a.length; i++) {
        const ts = a[i][0], te = i + 1 < a.length ? a[i + 1][0] : now;
        if (te < t0) continue;
        const st = this.byV.get(a[i][1]);
        c.fillStyle = st ? stateColor(st.name, st.i) : "#999";
        const x0 = Math.max(1, X(ts)), x1 = X(te);
        c.fillRect(x0, 3, Math.max(1, x1 - x0), H - 6);
        if (x1 - x0 > 50 && st) { c.fillStyle = "#fff"; c.font = "10px Segoe UI"; c.fillText(st.name, x0 + 3, H - 7); }
      }
      c.fillStyle = "#666"; c.font = "10px Segoe UI"; c.fillText(`last ${HIST_S} s`, W - 52, 11);
    }
  }

  // Straight edge between two boxes, clipped at their borders (layouts without edge routing).
  function straight(a, b) {
    if (!a || !b) return null;
    const ca = { x: a.x + a.w / 2, y: a.y + a.h / 2 }, cb = { x: b.x + b.w / 2, y: b.y + b.h / 2 };
    const clip = (c, box, dx, dy) => { const tx = dx ? (box.w / 2 + 2) / Math.abs(dx) : Infinity, ty = dy ? (box.h / 2 + 2) / Math.abs(dy) : Infinity, t = Math.min(tx, ty); return { x: c.x + dx * t, y: c.y + dy * t }; };
    const dx = cb.x - ca.x, dy = cb.y - ca.y;
    return { startPoint: clip(ca, a, dx, dy), endPoint: clip(cb, b, -dx, -dy), bendPoints: [] };
  }

  // Cubic Bézier chain if ELK delivered control points (3k-1 bend points), else a smooth polyline.
  function pathD(sec) {
    const s = sec.startPoint, e = sec.endPoint, b = sec.bendPoints || [];
    if (b.length && (b.length + 1) % 3 === 0) {
      let d = `M${s.x},${s.y}`; const pts = [...b, e];
      for (let i = 0; i < pts.length; i += 3) d += ` C${pts[i].x},${pts[i].y} ${pts[i + 1].x},${pts[i + 1].y} ${pts[i + 2].x},${pts[i + 2].y}`;
      return d;
    }
    const pts = [s, ...b, e];
    if (pts.length === 2) return `M${s.x},${s.y} L${e.x},${e.y}`;
    let d = `M${pts[0].x},${pts[0].y}`;
    for (let i = 1; i < pts.length - 1; i++) {
      const p = pts[i], q = pts[i + 1], mx = (p.x + q.x) / 2, my = (p.y + q.y) / 2;
      d += ` Q${p.x},${p.y} ${i === pts.length - 2 ? q.x : mx},${i === pts.length - 2 ? q.y : my}`;
    }
    return d;
  }

  // ------------------------------------------------------------------ view with all charts
  function mount(host, charts, opts) {
    opts = opts || {};
    const wrap = h("div", { class: "sf-view" });
    const bar = h("div", { class: "sf-bar" },
      h("span", { class: "sf-bar-title", text: `${charts.length} state machines · layout: ELK (layered) · live data: ${opts.recorder ? "recorder, exact change times" : "websocket samples"}` }));
    const grid = h("div", { class: "sf-grid" });
    wrap.append(bar, grid); host.replaceChildren(wrap);
    const list = charts.map(m => new Chart(m, grid, opts));
    const allSigs = [...new Set(list.flatMap(c => c.sigs))];
    let lastT = null, runId = null, busy = false;

    async function poll() {
      if (!opts.recorder || busy) return [];
      busy = true;
      try {
        const runs = await (await fetch("/api/record/runs")).json();
        const cur = runs.find(r => r.current) || runs[runs.length - 1]; if (!cur) return [];
        const full = cur.id !== runId;
        if (full) { runId = cur.id; lastT = null; list.forEach(c => c.reset()); }
        const q = new URLSearchParams({ sigs: allSigs.join(","), max_points: 100000 });
        if (lastT !== null) q.set("t0", lastT);
        const d = await (await fetch("/api/record/data?" + q)).json();
        lastT = d.t1;
        const fresh = [];
        for (const c of list) fresh.push(...c.ingest(d.signals || {}, full).map(f => ({ ...f, chart: c })));
        return fresh;
      } catch (e) { return []; } finally { busy = false; }
    }
    // playback: state of every chart at time t of a recorded run (forward steps load only the new part)
    async function setTime(run, t) {
      if (busy) return [];
      busy = true;
      try {
        const inc = run === runId && lastT !== null && t >= lastT && t - lastT < 10;
        if (!inc) { runId = run; lastT = null; list.forEach(c => c.reset()); }
        const q = new URLSearchParams({ sigs: allSigs.join(","), max_points: 100000, run, t1: t });
        if (inc) q.set("t0", lastT);
        const d = await (await fetch("/api/record/data?" + q)).json();
        lastT = t;
        const fresh = [];
        for (const c of list) fresh.push(...c.ingest(d.signals || {}, !inc).map(f => ({ ...f, chart: c })));
        return fresh;
      } catch (e) { return []; } finally { busy = false; }
    }
    // fallback without recorder: feed websocket samples
    function sample(sig, t) {
      if (opts.recorder) return [];
      const fresh = [];
      for (const c of list) {
        const ch = {};
        for (const s of c.sigs) if (typeof sig[s] === "number") ch[s] = { t: [t], v: [sig[s]] };
        fresh.push(...c.ingest(ch, false).map(f => ({ ...f, chart: c })));
      }
      return fresh;
    }
    return {
      poll, sample, setTime,
      refresh() { list.forEach(c => c.refresh()); },
      scrollTo(id) { const e = document.getElementById(`sf-${id}`); if (e) e.scrollIntoView({ behavior: "smooth", block: "start" }); },
      name(chart, v) { return chart.byV.get(v)?.name ?? String(v); },
    };
  }
  window.Stateflow = { mount };
})();

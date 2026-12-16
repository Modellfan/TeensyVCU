// xilbench – Task timing view (AUTOSAR-style OS trace) shared by both UIs.
//
// TaskTiming.mount(container) -> { show(), hide() }
// Gantt chart of task runs (one row per task, sorted by period = rate-monotonic
// priority), a CPU row with all tasks, CPU load over the window and a statistics
// table. Data: GET /api/tasks?window=..  (see xilbench/tasktrace.py).
(function () {
  "use strict";
  const PALETTE = ["#2f6fd6", "#d9622b", "#2e9d3a", "#8e44ad", "#c0392b", "#16a085", "#b8860b",
    "#5d6d7e", "#d35400", "#1f7a8c", "#7d3c98", "#3b7d23", "#a04000", "#2c3e50"];
  const WINDOWS = [[0.002, "2 ms"], [0.01, "10 ms"], [0.02, "20 ms"], [0.05, "50 ms"], [0.1, "100 ms"],
    [0.2, "200 ms"], [0.5, "500 ms"], [1, "1 s"], [2, "2 s"]];

  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined) continue;
      if (k === "text") e.textContent = v; else if (k.startsWith("on")) e[k] = v; else e.setAttribute(k, v);
    }
    for (const c of kids) if (c !== null && c !== undefined) e.append(c);
    return e;
  }
  const fmt = (v, d = 1) => (v === null || v === undefined ? "–" : Number(v).toFixed(d));

  function mount(root) {
    const st = {
      window: 0.1, frozen: false, scale: 1, node: null, data: null, timer: null, visible: false,
      sort: "period", hover: null, colors: {},
    };
    try { const s = JSON.parse(localStorage.getItem("xil-tasktiming") || "{}"); Object.assign(st, { window: s.window || st.window, scale: s.scale || 1 }); } catch (e) {}
    const save = () => { try { localStorage.setItem("xil-tasktiming", JSON.stringify({ window: st.window, scale: st.scale })); } catch (e) {} };

    const winSel = h("select", { title: "Time window of the Gantt chart" });
    WINDOWS.forEach(([v, l]) => winSel.append(h("option", { value: v, text: l })));
    winSel.value = String(st.window);
    winSel.onchange = () => { st.window = Number(winSel.value); save(); poll(); };
    const freeze = h("button", { class: "tt-btn", text: "Freeze", title: "Stop updating to inspect the trace" });
    freeze.onclick = () => { st.frozen = !st.frozen; freeze.textContent = st.frozen ? "Live" : "Freeze"; freeze.classList.toggle("on", st.frozen); if (!st.frozen) poll(); };
    const scale = h("input", { type: "number", min: "0.01", step: "any", value: st.scale, title: "Multiply host CET by this factor to estimate target timing (bar width, load)", style: "width:64px" });
    scale.onchange = () => { st.scale = Math.max(0.01, Number(scale.value) || 1); save(); draw(); };
    const reset = h("button", { class: "tt-btn", text: "Reset statistics", onclick: () => fetch("/api/tasks/reset" + (st.node ? `?node=${st.node}` : ""), { method: "POST" }).then(poll) });
    const btf = h("a", { class: "tt-btn", text: "Export BTF", title: "Best Trace Format (CSV) for AUTOSAR timing tools", target: "_blank" });
    const info = h("span", { class: "tt-info" });
    const bar = h("div", { class: "tt-bar" },
      h("label", {}, "Window ", winSel), freeze, h("label", {}, "CET × ", scale), reset, btf, info);

    const gantt = h("canvas", { class: "tt-gantt" });
    const tip = h("div", { class: "tt-tip hidden" });
    const gbox = h("div", { class: "tt-gbox" }, gantt, tip);
    const load = h("canvas", { class: "tt-load" });
    const table = h("table", { class: "tt-table" });
    const legend = h("div", { class: "tt-note" },
      h("span", { class: "tt-key act" }), " activation (planned)  ",
      h("span", { class: "tt-key ready" }), " ready / start delay  ",
      h("span", { class: "tt-key run" }), " running (CET × factor)  ",
      h("span", { class: "tt-key blk" }), " blocked inside the task (delay / busy wait, virtual time)");
    const note = h("div", { class: "tt-note muted" },
      "Activation, start delay and period use the virtual firmware clock (loop pass = 100 µs) and follow the real scheduler logic. " +
      "CET is measured on the PC (model time excluded): it shows relative cost and outliers, not Teensy timing. " +
      "Use the CET factor to estimate target load once one task has been measured on hardware.");
    const box = h("div", { class: "tt" }, bar, gbox, legend, h("div", { class: "tt-sub", text: "CPU load in the window (sum of CET × factor per bucket)" }), load,
      h("div", { class: "tt-sub", text: "Statistics since start / reset" }), table, note);
    root.append(box);

    gantt.addEventListener("mousemove", e => hover(e));
    gantt.addEventListener("mouseleave", () => { st.hover = null; tip.classList.add("hidden"); });

    function color(t) {
      if (!st.colors[t.id]) st.colors[t.id] = PALETTE[Object.keys(st.colors).length % PALETTE.length];
      return st.colors[t.id];
    }
    function css(name, fb) { const v = getComputedStyle(box).getPropertyValue(name).trim(); return v || fb; }

    async function poll() {
      if (!st.visible) return;
      try {
        const q = new URLSearchParams({ window: st.window });
        if (st.node) q.set("node", st.node);
        const pb = window.xilPlayback && window.xilPlayback();  // playback: read the recorded run
        if (pb) { q.set("run", pb.run); q.set("t_to", pb.t); }
        const r = await fetch("/api/tasks?" + q); st.data = await r.json();
        st.node = st.data.node;
        btf.href = `/api/tasks/btf?scale=${st.scale}` + (st.node ? `&node=${st.node}` : "");
      } catch (e) { st.data = null; }
      draw();
    }
    function schedule() {
      clearInterval(st.timer);
      st.timer = setInterval(() => { if (st.visible && !st.frozen) poll(); }, 500);
    }

    function rows() {
      const d = st.data; if (!d) return [];
      return d.tasks.slice().sort((a, b) => (a.interval_ms - b.interval_ms) || a.callback.localeCompare(b.callback));
    }

    function draw() {
      const d = st.data;
      if (!d || !d.available) {
        info.textContent = d && d.node === null ? "no firmware node with a task trace" : "waiting for task data – start the simulation";
        drawEmpty(gantt); drawEmpty(load); table.replaceChildren(); return;
      }
      const tasks = rows(), idx = new Map(tasks.map((t, i) => [t.id, i]));
      const evs = d.events, tEnd = d.t_last, tStart = tEnd - d.window;
      const totalCet = tasks.reduce((s, t) => s + t.cet_sum_us, 0) * st.scale;
      const loadAvg = d.span_s > 0 ? totalCet / (d.span_s * 1e6) * 100 : 0;
      info.textContent = `${d.node} · ${tasks.length} tasks · ${evs.length} runs in window · t = ${tEnd.toFixed(3)} s · avg load ${fmt(loadAvg, 3)} %` + (d.dropped ? ` · ${d.dropped} events dropped` : "") + (d.recorded ? " · recorded run (statistics: last 1 s before t)" : "");

      // ---------------- Gantt
      const W = gantt.clientWidth || 800, rowH = 20, top = 22, L = 190;
      const H = top + (tasks.length + 1) * rowH + 8;
      const dpr = window.devicePixelRatio || 1;
      gantt.width = W * dpr; gantt.height = H * dpr; gantt.style.height = H + "px";
      const c = gantt.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0);
      const ink = css("--tt-ink", "#222"), muted = css("--tt-muted", "#777"), line = css("--tt-line", "#ddd"), bg = css("--tt-bg", "#fff");
      c.fillStyle = bg; c.fillRect(0, 0, W, H);
      const X = t => L + (t - tStart) / d.window * (W - L - 8);
      // time grid
      c.font = "11px system-ui, sans-serif"; c.textBaseline = "middle";
      const stepMs = niceStep(d.window * 1000 / 8);
      const firstTick = Math.ceil(tStart * 1000 / stepMs) * stepMs;
      for (let ms = firstTick; ms <= tEnd * 1000 + 1e-9; ms += stepMs) {
        const x = X(ms / 1000); c.strokeStyle = line; c.beginPath(); c.moveTo(x, top - 4); c.lineTo(x, H - 6); c.stroke();
        c.fillStyle = muted; c.textAlign = "center"; c.fillText(`${(ms / 1000).toFixed(stepMs < 1 ? 4 : 3)}`, x, 9);
      }
      c.textAlign = "left";
      // row labels
      const rowY = i => top + (i + 1) * rowH;
      c.fillStyle = ink; c.font = "600 11px system-ui, sans-serif"; c.fillText("CPU (all tasks)", 6, top + rowH / 2);
      c.font = "11px system-ui, sans-serif";
      tasks.forEach((t, i) => {
        const y = rowY(i);
        if (i % 2 === 0) { c.fillStyle = css("--tt-stripe", "rgba(0,0,0,0.03)"); c.fillRect(0, y, W, rowH); }
        c.fillStyle = color(t); c.fillRect(6, y + 6, 8, 8);
        c.fillStyle = ink; c.fillText(clip(c, t.callback, L - 70), 18, y + rowH / 2);
        c.fillStyle = muted; c.textAlign = "right"; c.fillText(`${fmt(t.interval_ms, 0)} ms`, L - 8, y + rowH / 2); c.textAlign = "left";
      });
      c.strokeStyle = line; c.beginPath(); c.moveTo(L, top); c.lineTo(L, H - 6); c.stroke();
      c.beginPath(); c.moveTo(0, top + rowH); c.lineTo(W, top + rowH); c.stroke();
      // events
      const boxes = [];
      for (const e of evs) {
        const [id, s, en, cet, planned] = e; const i = idx.get(id); if (i === undefined) continue;
        const t = tasks[i], y = rowY(i), col = color(t);
        const runEnd = s + Math.max(cet * st.scale / 1e6, 0);
        const xs = X(s), xp = X(planned), xe = Math.max(X(runEnd), xs + 2), xb = X(en);
        if (s - planned > 1e-7) { c.fillStyle = css("--tt-ready", "#f2c94c"); c.fillRect(xp, y + 5, Math.max(1, xs - xp), rowH - 10); }
        if (en - s > 1e-7) { c.fillStyle = css("--tt-blocked", "#e67e22"); c.fillRect(xs, y + 3, Math.max(2, xb - xs), rowH - 6); }
        c.fillStyle = col; c.fillRect(xs, y + 3, xe - xs, rowH - 6);
        c.fillRect(xs, top + 3, xe - xs, rowH - 6); // CPU row
        c.strokeStyle = muted; c.beginPath(); c.moveTo(xp, y + rowH - 2); c.lineTo(xp - 3, y + rowH + 1); c.lineTo(xp + 3, y + rowH + 1); c.closePath(); c.stroke();
        boxes.push({ x0: Math.min(xp, xs) - 2, x1: Math.max(xe, xb) + 2, y0: y, y1: y + rowH, t, e });
      }
      st.boxes = boxes;

      // ---------------- load
      drawLoad(tasks, evs, tStart, tEnd);
      // ---------------- table
      drawTable(tasks, d.span_s);
    }

    function drawLoad(tasks, evs, tStart, tEnd) {
      const W = load.clientWidth || 800, H = 90, L = 190, dpr = window.devicePixelRatio || 1;
      load.width = W * dpr; load.height = H * dpr; load.style.height = H + "px";
      const c = load.getContext("2d"); c.setTransform(dpr, 0, 0, dpr, 0, 0);
      c.fillStyle = css("--tt-bg", "#fff"); c.fillRect(0, 0, W, H);
      const n = 50, dt = (tEnd - tStart) / n, buckets = new Array(n).fill(0);
      for (const [, s, , cet] of evs) { const k = Math.floor((s - tStart) / dt); if (k >= 0 && k < n) buckets[k] += cet * st.scale / 1e6; }
      const pct = buckets.map(b => b / dt * 100), mx = Math.max(1, ...pct) * 1.15;
      const muted = css("--tt-muted", "#777"), line = css("--tt-line", "#ddd");
      c.strokeStyle = line; c.strokeRect(L, 4, W - L - 8, H - 18);
      c.font = "11px system-ui, sans-serif"; c.fillStyle = muted; c.textBaseline = "middle";
      c.textAlign = "right"; c.fillText(`${fmt(mx, mx < 1 ? 3 : 1)} %`, L - 6, 8); c.fillText("0 %", L - 6, H - 14); c.textAlign = "left";
      const bw = (W - L - 8) / n;
      c.fillStyle = css("--tt-accent", "#2f6fd6");
      pct.forEach((p, k) => { const hgt = p / mx * (H - 18); c.fillRect(L + k * bw + 1, H - 14 - hgt, Math.max(1, bw - 2), hgt); });
      const avg = pct.reduce((a, b) => a + b, 0) / n;
      c.fillStyle = muted;
      c.fillText(`avg ${fmt(avg, 4)} %`, 6, H / 2 - 14);
      c.fillText(`peak ${fmt(Math.max(...pct), 4)} %`, 6, H / 2);
      c.fillText(`bucket ${fmt(dt * 1000, 2)} ms`, 6, H / 2 + 14);
    }

    function drawTable(tasks, span) {
      const totalCet = tasks.reduce((s, t) => s + t.cet_sum_us, 0) || 1;
      const head = ["", "Task (callback)", "Object", "Period ms", "Runs", "CET min µs", "CET avg µs", "CET max µs",
        "Start delay avg ms", "Start delay max ms", "Period min ms", "Period max ms", "Blocked max ms", "Late", "CPU share", "Load %"];
      table.replaceChildren(h("thead", {}, h("tr", {}, ...head.map(x => h("th", { text: x })))));
      const tb = h("tbody");
      for (const t of tasks) {
        const share = t.cet_sum_us / totalCet * 100;
        const loadPct = span > 0 ? t.cet_sum_us * st.scale / (span * 1e6) * 100 : 0;
        const jitter = t.period_max_ms !== null && t.period_min_ms !== null && (t.period_max_ms - t.period_min_ms) > 0.05;
        tb.append(h("tr", { class: (t.late ? "late " : "") + (jitter ? "jit" : "") },
          h("td", {}, h("span", { class: "tt-dot", style: `background:${color(t)}` })),
          h("td", { text: t.callback }), h("td", { class: "muted", text: t.name }),
          h("td", { text: fmt(t.interval_ms, 0) }), h("td", { text: t.count }),
          h("td", { text: fmt(t.cet_min_us, 2) }), h("td", { text: fmt(t.cet_avg_us, 2) }), h("td", { text: fmt(t.cet_max_us, 2) }),
          h("td", { text: fmt(t.delay_avg_ms, 3) }), h("td", { text: fmt(t.delay_max_ms, 3) }),
          h("td", { text: fmt(t.period_min_ms, 2) }), h("td", { text: fmt(t.period_max_ms, 2) }),
          h("td", { text: fmt(t.blocked_max_ms, 2) }), h("td", { text: t.late }),
          h("td", {}, h("span", { class: "tt-share" }, h("i", { style: `width:${share.toFixed(1)}%;background:${color(t)}` })), ` ${fmt(share, 1)} %`),
          h("td", { text: fmt(loadPct, 4) })));
      }
      table.append(tb);
    }

    function hover(ev) {
      const r = gantt.getBoundingClientRect(), x = ev.clientX - r.left, y = ev.clientY - r.top;
      const b = (st.boxes || []).find(b => x >= b.x0 && x <= b.x1 && y >= b.y0 && y <= b.y1);
      if (!b) { tip.classList.add("hidden"); return; }
      const [, s, en, cet, planned] = b.e;
      tip.replaceChildren(h("b", { text: b.t.callback }), h("br"),
        `activation ${planned.toFixed(4)} s`, h("br"), `start ${s.toFixed(4)} s (delay ${((s - planned) * 1000).toFixed(3)} ms)`, h("br"),
        `CET ${cet.toFixed(2)} µs host` + (st.scale !== 1 ? ` → ${(cet * st.scale).toFixed(2)} µs est.` : ""), h("br"),
        `blocked ${((en - s) * 1000).toFixed(3)} ms virtual`);
      tip.style.left = Math.min(x + 12, r.width - 230) + "px"; tip.style.top = (y + 12) + "px"; tip.classList.remove("hidden");
    }

    function drawEmpty(cv) { const c = cv.getContext("2d"); c.clearRect(0, 0, cv.width, cv.height); }
    function clip(c, s, w) { if (c.measureText(s).width <= w) return s; while (s.length > 3 && c.measureText(s + "…").width > w) s = s.slice(0, -1); return s + "…"; }
    function niceStep(raw) { const p = Math.pow(10, Math.floor(Math.log10(raw))); for (const m of [1, 2, 5, 10]) if (raw <= m * p) return m * p; return 10 * p; }

    schedule();
    return {
      show() { st.visible = true; poll(); },
      hide() { st.visible = false; },
      redraw: draw,
    };
  }
  window.TaskTiming = { mount };
})();

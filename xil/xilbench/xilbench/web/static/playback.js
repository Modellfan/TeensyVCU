// xilbench – playback of recorded runs, shared by both UIs.
//
// Playback.mount(container, { toast, onChange }) -> controller
//   controller.wsUrl()      websocket URL with this window's client id
//   controller.onMessage(m) call for every websocket message (updates the bar)
//   controller.state()      null (live) or { run, t, playing, ... }
//   controller.toggle()     open / close the bar
// While playback is active the server sends this window the recorded state at the
// playback time instead of the live bench (same message format), so every panel works
// unchanged. "Continue from here" re-runs the recorded run up to that time
// (POST /api/record/branch) and makes the result the live bench.
(function () {
  "use strict";
  const SPEEDS = [0.1, 0.25, 0.5, 1, 2, 5, 10, 50];

  function h(tag, attrs, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined) continue;
      if (k === "text") e.textContent = v; else if (k.startsWith("on")) e[k] = v; else e.setAttribute(k, v);
    }
    for (const c of kids) if (c !== null && c !== undefined) e.append(c);
    return e;
  }
  async function post(path, body) {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    return r.json();
  }

  function mount(host, opts) {
    opts = opts || {};
    const toast = opts.toast || (m => console.log(m));
    let client;
    try { client = sessionStorage.getItem("xil-client"); } catch (e) {}
    if (!client) { client = Math.random().toString(36).slice(2, 10); try { sessionStorage.setItem("xil-client", client); } catch (e) {} }
    const st = { open: false, pb: null, runs: [], dragging: false, branch: null, lastBranch: null };

    const runSel = h("select", { class: "pb-run", title: "Recorded run" });
    const bStart = h("button", { class: "pb-btn", text: "⏮", title: "Go to the start of the run" });
    const bBack = h("button", { class: "pb-btn", text: "−1 s", title: "One second back" });
    const bPlay = h("button", { class: "pb-btn pb-play", text: "▶", title: "Play / pause the recording" });
    const bFwd = h("button", { class: "pb-btn", text: "+1 s", title: "One second forward" });
    const bEnd = h("button", { class: "pb-btn", text: "⏭", title: "Go to the end (newest data)" });
    const speed = h("select", { class: "pb-speed", title: "Playback speed" }, ...SPEEDS.map(s => h("option", { value: s, text: `${s}×` })));
    speed.value = "1";
    const slider = h("input", { type: "range", class: "pb-slider", min: "0", max: "1", step: "0.001", value: "0" });
    const time = h("span", { class: "pb-time", text: "–" });
    const exp = h("select", { class: "pb-export", title: "Download this run" },
      h("option", { value: "", text: "Export…" }),
      h("option", { value: "csv", text: "Signals CSV (t,signal,value)" }),
      h("option", { value: "mf4", text: "Signals MDF4 (.mf4)" }),
      h("option", { value: "blf", text: "CAN frames BLF (.blf)" }),
      h("option", { value: "asc", text: "CAN frames ASC (.asc)" }));
    const bBranch = h("button", { class: "pb-btn pb-branch", text: "Continue from here",
      title: "Re-run this run up to the shown time (same start state and inputs) and continue live from there" });
    const status = h("span", { class: "pb-status" });
    const bLive = h("button", { class: "pb-btn pb-live", text: "● Live", title: "Back to the live simulation" });
    const bar = h("div", { class: "pb-bar hidden" }, h("span", { class: "pb-label", text: "Playback" }), runSel,
      bStart, bBack, bPlay, bFwd, bEnd, speed, slider, time, exp, bBranch, status, bLive);
    host.append(bar);

    const send = body => post("/api/playback", { client, ...body });
    const fmtT = t => (t === null || t === undefined ? "–" : `${t.toFixed(3)} s`);

    async function loadRuns() {
      try { st.runs = await (await fetch("/api/record/runs")).json(); } catch (e) { return; }
      const cur = st.pb ? st.pb.run : null;
      runSel.replaceChildren(...st.runs.slice().reverse().map(r => h("option", { value: r.id,
        text: `${r.name}${r.current ? " – live" : ""} · ${(r.t_last || 0).toFixed(1)} s${r.parent ? ` · from Run ${r.parent.run} @ ${Number(r.parent.t).toFixed(2)} s` : ""}` })));
      if (cur !== null) runSel.value = String(cur);
    }
    function hideBar() {
      st.open = false; st.pb = null; st.closedAt = Date.now(); bar.classList.add("hidden");
      clearInterval(st.timer);
      opts.onChange && opts.onChange(null);
    }
    async function open(run, t) {
      st.open = true; st.opening = true; bar.classList.remove("hidden");
      await loadRuns();
      const body = { playing: false };
      if (run !== undefined) body.run = run;
      if (t !== undefined) body.t = t;
      const r = await send(body);
      st.opening = false;
      st.pb = r.playback;
      await loadRuns();
      opts.onChange && opts.onChange(st.pb);
      clearInterval(st.timer); st.timer = setInterval(loadRuns, 3000);
    }
    async function close() {
      hideBar();
      await send({ stop: true });
    }
    runSel.onchange = () => send({ run: Number(runSel.value), t: 0 });
    bStart.onclick = () => send({ t: 0 });
    bEnd.onclick = () => send({ t: 1e12 });
    bBack.onclick = () => st.pb && send({ t: Math.max(0, st.pb.t - 1) });
    bFwd.onclick = () => st.pb && send({ t: st.pb.t + 1 });
    bPlay.onclick = () => st.pb && send({ playing: !st.pb.playing, speed: Number(speed.value) });
    speed.onchange = () => send({ speed: Number(speed.value) });
    slider.oninput = () => { st.dragging = true; time.textContent = fmtT(Number(slider.value)); clearTimeout(st.dragT);
      st.dragT = setTimeout(() => send({ t: Number(slider.value) }), 60); };
    slider.onchange = () => { send({ t: Number(slider.value) }); setTimeout(() => { st.dragging = false; }, 400); };
    exp.onchange = () => {
      if (!exp.value || !st.pb) return;
      window.open(`/api/record/export?fmt=${exp.value}&run=${st.pb.run}`, "_blank");
      exp.value = "";
    };
    bBranch.onclick = async () => {
      if (!st.pb) return;
      const t = st.pb.t;
      if (!confirm(`Re-run "${st.pb.name}" from its start up to t = ${t.toFixed(3)} s and continue live from there?\n` +
        "The live simulation is paused and replaced (it stays recorded).")) return;
      const r = await post("/api/record/branch", { run: st.pb.run, t });
      if (!r.ok) toast(r.error || "re-run not possible");
    };
    bLive.onclick = close;

    function onMessage(m) {
      const pb = m.playback;
      const br = m.branch;
      if (br && br.status === "running") {
        status.textContent = `re-running Run ${br.run} to ${br.t.toFixed(2)} s: ${(br.progress * 100).toFixed(0)} %`;
        status.className = "pb-status run";
      } else if (br && st.lastBranch !== br.t0 + ":" + br.status) {
        st.lastBranch = br.t0 + ":" + br.status;
        if (br.status === "done") {
          const c = br.compare || {};
          const msg = c.ok ? `Re-run identical to Run ${br.run} up to ${br.t.toFixed(3)} s (${c.signals} signals) – continue live`
            : `Re-run differs from Run ${br.run}: ${c.different} signal(s), first ${c.first?.[0]?.signal} at ${c.first?.[0]?.t} s`;
          toast(msg);
          status.textContent = ""; status.className = "pb-status";
          if (st.open && st.pb && st.pb.run === br.run) close();
        } else if (br.status === "error") { toast(`Re-run failed: ${br.message}`); status.textContent = ""; }
      }
      if (!pb) {
        if (st.open && !st.opening) hideBar();  // playback ended on the server (other tab, run deleted)
        return;
      }
      if (!st.open) {
        if (Date.now() - (st.closedAt || 0) < 2000) return;  // late message from before closing
        st.open = true; bar.classList.remove("hidden"); loadRuns();
      }
      st.pb = pb;
      slider.min = String(pb.t_first || 0); slider.max = String(Math.max(pb.t_last || 0, (pb.t_first || 0) + 0.001));
      if (!st.dragging) { slider.value = String(pb.t); time.textContent = `${fmtT(pb.t)} / ${fmtT(pb.t_last)}`; }
      bPlay.textContent = pb.playing ? "⏸" : "▶";
      bBranch.disabled = !pb.reproducible || (br && br.status === "running");
      bBranch.title = pb.reproducible ? "Re-run this run up to the shown time (same start state and inputs) and continue live from there"
        : "not available: the run used real hardware (not reproducible) or no run store";
      if (runSel.value !== String(pb.run) && runSel.querySelector(`option[value="${pb.run}"]`)) runSel.value = String(pb.run);
    }

    return {
      wsUrl: () => `ws://${location.host}/ws?client=${client}`,
      onMessage, open, close,
      toggle: () => (st.open ? close() : open()),
      state: () => (st.open ? st.pb : null),
      client,
    };
  }
  window.Playback = { mount };
})();

"""Re-run a recorded run up to a time and continue from there (XIL-DEC-008).

The firmware's memory is not saved. Instead a fresh bench is started with the run's start
state (parameters, persistent node state such as EEPROM), the recorded external inputs
(parameter sets, console commands) are applied at their exact bench times, and the
simulation runs up to the branch time. The SIL bench uses virtual time and seeded models,
so the result is the same state as in the original run - this is checked by comparing every
recorded signal change up to the branch time.

Only runs without real hardware are reproducible (``meta['reproducible']``). Test code that
changes the bench other than through Bench.set / write_console is not recorded as input;
the comparison then reports the first difference.
"""

from __future__ import annotations

from typing import Any, Callable


def rerun(make_bench: Callable[[], Any], meta: dict, inputs: list[dict], t_branch: float,
          progress: Callable[[float], None] | None = None, name: str | None = None):
    """Build a bench in the state of the recorded run at *t_branch*. Returns the bench (paused)."""
    bench = make_bench()
    tick = bench.tick
    start = meta.get("start_state") or {}
    if meta.get("reason", "start") != "start":  # the run began with a reset of a used bench
        bench.apply_start_state(start)
        bench.reset(reason=name or "re-run")
    elif bench.recorder is not None and name:
        bench.recorder.set_meta(name=f"Run {bench.recorder.current.id} ({name})")
    todo = sorted((i for i in inputs if i.get("t", 0.0) <= t_branch + tick / 2), key=lambda i: i.get("t", 0.0))
    chunk = max(1, int(round(0.25 / tick)))

    def run_to(t: float) -> None:
        while bench.t < t - tick / 2:
            n = min(chunk, max(1, int(round((t - bench.t) / tick))))
            bench.step(n)
            if progress:
                progress(min(1.0, bench.t / t_branch) if t_branch > 0 else 1.0)

    for inp in todo:
        run_to(inp["t"])
        apply_input(bench, inp)
    run_to(t_branch)
    return bench


def apply_input(bench, inp: dict) -> None:
    kind = inp.get("kind")
    if kind == "set":
        bench.set(inp["path"], inp.get("value"))
    elif kind == "console":
        bench.write_console(inp["node"], inp["text"])


def compare(rec_a, rid_a: int, rec_b, rid_b: int, t_end: float, tol: float = 0.0) -> dict:
    """Compare all recorded signal changes of two runs in [0, t_end]."""
    a = rec_a._run(rid_a)
    b = rec_b._run(rid_b)
    if a is None or b is None:
        return {"ok": False, "error": "run not found"}
    diffs: list[tuple[float, str]] = []
    names = set(a.num) | set(b.num)
    for k in names:
        ta, va = a.num.get(k, ([], []))
        tb, vb = b.num.get(k, ([], []))
        pa = [(t, v) for t, v in zip(ta, va) if t <= t_end + 1e-9]
        pb = [(t, v) for t, v in zip(tb, vb) if t <= t_end + 1e-9]
        if pa == pb:
            continue
        first = None
        for (t1, v1), (t2, v2) in zip(pa, pb):
            same_v = v1 == v2 or (v1 != v1 and v2 != v2) or abs(v1 - v2) <= tol
            if abs(t1 - t2) > 1e-9 or not same_v:
                first = min(t1, t2)
                break
        if first is None:
            first = (pa[len(pb)][0] if len(pa) > len(pb) else pb[len(pa)][0]) if len(pa) != len(pb) else 0.0
        diffs.append((first, k))
    for k in set(a.text) | set(b.text):
        la = [p for p in a.text.get(k, []) if p[0] <= t_end + 1e-9]
        lb = [p for p in b.text.get(k, []) if p[0] <= t_end + 1e-9]
        if la != lb:
            diffs.append((next((x[0] for x, y in zip(la, lb) if x != y), 0.0), k))
    diffs.sort()
    return {"ok": not diffs, "signals": len(names), "different": len(diffs),
            "first": [{"t": round(t, 6), "signal": k} for t, k in diffs[:10]]}


def start_branch(ctx, rid: int, t_branch: float) -> None:
    """Background re-run of run *rid* up to *t_branch*; the result replaces the live bench
    (paused at t_branch). Progress and the comparison are in ``ctx.branch``."""
    import threading
    import time

    if ctx.same_factory is None:
        raise RuntimeError("no bench factory for re-runs configured")
    if ctx.branch and ctx.branch.get("status") == "running":
        raise RuntimeError("a re-run is already running")
    rec = ctx.bench.recorder
    if rec is None or rec.store is None:
        raise RuntimeError("re-runs need the run store (enable_recorder(store=...))")
    meta = rec.meta(rid)
    if not meta:
        raise RuntimeError(f"run {rid} not found")
    if not meta.get("reproducible", False):
        raise RuntimeError("run used real hardware - it cannot be reproduced")
    t_last = float(meta.get("t_last") or rec._run(rid).t_last or 0.0)
    t_branch = max(0.0, min(float(t_branch), t_last))
    inputs = rec.inputs(rid)
    ctx.branch = {"run": rid, "t": t_branch, "status": "running", "progress": 0.0, "message": "",
                  "compare": None, "t0": time.time()}
    ctx.bench.pause()  # the re-run needs the CPU; the live run stays recorded

    def prog(x: float) -> None:
        ctx.branch["progress"] = round(x, 4)

    def worker():
        try:
            new = rerun(ctx.same_factory, meta, inputs, t_branch, prog, name=f"re-run of Run {rid} at {t_branch:.3f} s")
            new.recorder.set_meta(parent={"run": rid, "t": t_branch})
            old_rec = ctx.bench.recorder
            cmp_ = compare(old_rec, rid, new.recorder, new.recorder.current.id, t_branch)
            new.recorder.set_meta(parent={"run": rid, "t": t_branch, "identical": cmp_["ok"]})
            new.log_event(f"re-run of Run {rid} up to t={t_branch:.3f} s: " + (
                f"identical ({cmp_['signals']} signals)" if cmp_["ok"] else
                f"{cmp_['different']} signal(s) differ, first at t={cmp_['first'][0]['t']} ({cmp_['first'][0]['signal']})"),
                "info" if cmp_["ok"] else "error")
            ctx.swap(new)
            ctx.branch.update(status="done", progress=1.0, compare=cmp_, new_run=new.recorder.current.id,
                              message="identical up to the branch time" if cmp_["ok"] else "differs from the original")
        except Exception as exc:  # noqa: BLE001 - report to the UI
            ctx.branch.update(status="error", message=f"{type(exc).__name__}: {exc}"[:600])
        finally:
            ctx.branch["t1"] = time.time()

    threading.Thread(target=worker, daemon=True, name="xil-rerun").start()

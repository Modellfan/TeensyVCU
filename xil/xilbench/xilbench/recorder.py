"""Server-side recording of every bench signal, parameter and CAN frame.

* Change-based: a point (t, value) is stored only when a value changes, so the
  ~500 constant parameters cost nothing and long runs stay small.
* Sampled every ``period_s`` (bench time) from :meth:`Bench.signals`, plus
  parameter changes made through :meth:`Bench.set` are stored at the exact
  time, so even a 1 ms fault pulse appears. Signals in ``fast`` are read every tick.
* Numbers and booleans (0/1) are numeric signals; strings are text signals.
* One run per bench start / reset. Without a store the newest ``max_runs`` runs are
  kept in memory (``keep_s`` per run). With a :class:`~xilbench.runstore.RunStore`
  every run is also written to disk - signals, all CAN frames, task runs, events,
  console lines and external inputs - and stays available after a restart
  (playback, re-run from a time, export as CSV / ASC / BLF / MDF4).
"""

from __future__ import annotations

import bisect
import io
import math
import threading
import time
from array import array
from pathlib import Path
from typing import Any

from .runstore import RunReader, RunStore, RunWriter


class _Run:
    def __init__(self, rid: int, name: str, meta: dict | None = None, writer: RunWriter | None = None):
        self.id = rid
        self.name = name
        self.meta = meta or {}
        self.started = time.strftime("%H:%M:%S")
        self.t_first: float | None = None
        self.t_last = 0.0
        self.num: dict[str, tuple[array, array]] = {}
        self.text: dict[str, list[tuple[float, str]]] = {}
        self.last: dict[str, Any] = {}
        self.points = 0
        self.writer = writer
        self.console_seen: dict[str, int] = {}
        self.frames = 0

    def info(self) -> dict:
        return {"id": self.id, "name": self.name, "started": self.started, "t_first": self.t_first,
                "t_last": self.t_last, "signals": len(self.num) + len(self.text), "points": self.points,
                "frames": self.frames, "reason": self.meta.get("reason", ""),
                "reproducible": self.meta.get("reproducible", False), "parent": self.meta.get("parent"),
                "stored": self.writer is not None}


class Recorder:
    def __init__(self, period_s: float = 0.02, keep_s: float = 3600.0, max_runs: int = 5,
                 store: RunStore | str | Path | None = None):
        self.period = period_s
        self.keep_s = keep_s
        self.max_runs = max_runs
        self.store = RunStore(store) if isinstance(store, (str, Path)) else store
        self.runs: list[_Run] = []
        self._next_t = -math.inf
        self._next_id = 1
        self._lock = threading.RLock()
        self._cache: dict[int, _Run] = {}  # runs loaded from disk
        self.fast: set[str] = set()  # signals read every bench tick (exact change times), e.g. state machines

    # ---------------------------------------------------------------- writing
    def new_run(self, reason: str = "", meta: dict | None = None, consoles: dict[str, int] | None = None) -> _Run:
        """Start a new run. *meta*: start state etc. (see Bench.run_meta); *consoles*: console
        line counters at the start (lines before are not part of the run)."""
        with self._lock:
            old = self.runs[-1] if self.runs else None
            if old is not None:
                empty = old.t_first is None and old.frames == 0
                self._finish(old)
                if empty:
                    self.runs.pop()
                    if self.store is not None and old.writer is not None:
                        self.store.delete(old.id)
            meta = dict(meta or {}, reason=reason)
            if self.store is not None:
                name = meta.pop("name", None) or reason
                rid, w = self.store.create("", meta)
                name = f"Run {rid}" + (f" ({name})" if name else "")
                self.store.update(rid, name=name)
                run = _Run(rid, name, meta, w)
            else:
                rid = self._next_id
                run = _Run(rid, f"Run {rid}" + (f" ({reason})" if reason else ""), meta)
            self._next_id = rid + 1
            run.console_seen = dict(consoles or {})
            self.runs.append(run)
            keep = 1 if self.store is not None else self.max_runs  # stored runs are read back from disk
            del self.runs[: max(0, len(self.runs) - keep)]
            self._next_t = -math.inf
            return run

    def _finish(self, run: _Run) -> None:
        if run.writer is not None:
            run.writer.t_last = max(run.writer.t_last, run.t_last)
            run.writer.close()
            if self.store is not None:
                self.store.finished(run.id)

    def close(self) -> None:
        with self._lock:
            if self.runs:
                self._finish(self.runs[-1])

    def set_meta(self, **meta) -> None:
        """Update the current run's metadata (e.g. name, parent of a branch)."""
        with self._lock:
            run = self.current
            run.meta.update(meta)
            if "name" in meta:
                run.name = meta["name"]
            if self.store is not None and run.writer is not None:
                self.store.update(run.id, **meta)

    @property
    def current(self) -> _Run:
        if not self.runs:
            self.new_run("start")
        return self.runs[-1]

    def due(self, t: float) -> bool:
        return t >= self._next_t - 1e-9

    def sample(self, t: float, signals: dict[str, Any]) -> None:
        with self._lock:
            run = self.current
            for k, v in signals.items():
                if k != "t":
                    self._put(run, t, k, v)
            if run.t_first is None:
                run.t_first = t
            run.t_last = t
            self._next_t = t + self.period
            if run.t_first is not None and t - run.t_first > self.keep_s * 1.1:
                self._prune(run, t - self.keep_s)
            if run.writer is not None:
                run.writer.t_last = max(run.writer.t_last, t)

    def mark(self, t: float, name: str, value: Any) -> None:
        """Store a value at an exact time (parameter set through the bench)."""
        with self._lock:
            run = self.current
            self._put(run, t, name, value)
            run.t_last = max(run.t_last, t)

    def frame(self, f) -> None:
        run = self.current
        run.frames += 1
        if run.writer is not None:
            run.writer.frame(f)

    def task(self, node: str, task: int, name: str, callback: str, interval: int, start: float, end: float,
             planned: float, host_ns: int) -> None:
        w = self.current.writer
        if w is not None:
            w.task(node, task, name, callback, interval, start, end, planned, host_ns)

    def event(self, ev: dict) -> None:
        w = self.current.writer
        if w is not None:
            w.line("events.jsonl", ev)

    def input(self, rec: dict) -> None:
        """External stimulus (parameter set, console command): replayed by a re-run."""
        w = self.current.writer
        if w is not None:
            w.line("inputs.jsonl", rec)

    def poll_consoles(self, t: float, nodes: dict) -> None:
        run = self.current
        if run.writer is None:
            return
        for name, n in nodes.items():
            con = getattr(n, "console", None)
            if con is None or not hasattr(con, "since"):
                continue
            seen = run.console_seen.get(name, 0)
            if con.total == seen:
                continue
            run.console_seen[name], lines = con.since(seen, limit=5000)
            for ln in lines:
                run.writer.line("console.jsonl", {"t": round(t, 6), "node": name, "line": ln})

    def _put(self, run: _Run, t: float, k: str, v: Any) -> None:
        if isinstance(v, bool):
            v = int(v)
        if isinstance(v, (int, float)):
            v = float(v)
            if run.last.get(k) == v or (v != v and run.last.get(k) != run.last.get(k)):
                return
            run.last[k] = v
            arr = run.num.get(k)
            if arr is None:
                arr = run.num[k] = (array("d"), array("d"))
            arr[0].append(t)
            arr[1].append(v)
            run.points += 1
            if run.writer is not None:
                run.writer.signal(t, k, v)
        elif isinstance(v, str):
            if run.last.get(k) == v:
                return
            run.last[k] = v
            run.text.setdefault(k, []).append((t, v))
            run.points += 1
            if run.writer is not None:
                run.writer.signal(t, k, v)

    def _prune(self, run: _Run, cutoff: float) -> None:
        for k, (ts, vs) in run.num.items():
            n = 0
            while n < len(ts) - 1 and ts[n + 1] <= cutoff:  # keep the last value before the cutoff
                n += 1
            if n:
                del ts[:n], vs[:n]
        for k, lst in run.text.items():
            n = 0
            while n < len(lst) - 1 and lst[n + 1][0] <= cutoff:
                n += 1
            if n:
                del lst[:n]
        run.t_first = cutoff

    # ---------------------------------------------------------------- reading
    def _run(self, rid: int | None) -> _Run | None:
        if rid is None:
            return self.current
        for r in self.runs:
            if r.id == rid:
                return r
        if self.store is None:
            return None
        run = self._cache.get(rid)
        if run is None:
            rd = self.store.reader(rid)
            if rd is None:
                return None
            run = _Run(rid, rd.meta.get("name", f"Run {rid}"), rd.meta)
            run.num, run.text = rd.load_signals()
            ts = [a[0][0] for a in run.num.values() if len(a[0])] + [l[0][0] for l in run.text.values() if l]
            run.t_first = min(ts) if ts else None
            ends = [a[0][-1] for a in run.num.values() if len(a[0])]
            run.t_last = max([float(rd.meta.get("t_last") or 0.0), *ends])
            run.points = sum(len(a[0]) for a in run.num.values()) + sum(len(l) for l in run.text.values())
            run.frames = (rd.meta.get("counts") or {}).get("frames", 0)
            run.started = str(rd.meta.get("started", ""))[11:]
            if self.store.writer(rid) is None:  # finished (or left by a crash): will not change any more
                self._cache[rid] = run
                while len(self._cache) > 2:
                    self._cache.pop(next(iter(self._cache)))
        return run

    def reader(self, rid: int | None) -> RunReader | None:
        if self.store is None:
            return None
        return self.store.reader(self.current.id if rid is None else rid)

    def list_runs(self) -> list[dict]:
        with self._lock:
            cur = self.current
            if self.store is None:
                out = [r.info() for r in self.runs]
            else:
                out = []
                for m in self.store.runs():
                    if m["id"] == cur.id:
                        continue
                    out.append({"id": m["id"], "name": m.get("name", f"Run {m['id']}"),
                                "started": str(m.get("started", ""))[11:], "t_first": 0.0 if m.get("t_last") else None,
                                "t_last": m.get("t_last", 0.0), "signals": (m.get("counts") or {}).get("names", 0),
                                "points": (m.get("counts") or {}).get("signals", 0),
                                "frames": (m.get("counts") or {}).get("frames", 0), "reason": m.get("reason", ""),
                                "reproducible": m.get("reproducible", False), "parent": m.get("parent"),
                                "stored": True, "closed": m.get("closed", True)})
                out.append(cur.info())
            for r in out:
                r["current"] = r["id"] == cur.id
            return out

    def meta(self, rid: int | None = None) -> dict:
        with self._lock:
            run = self._run(rid)
            if run is None:
                return {}
            rd = self.reader(run.id)
            return rd.meta if rd is not None else dict(run.meta, id=run.id, name=run.name)

    def signal_names(self, rid: int | None = None) -> dict:
        with self._lock:
            if rid is not None and self.store is not None and all(r.id != rid for r in self.runs)                     and rid not in self._cache:
                rd = self.store.reader(rid)  # names from the index table, without loading the data
                if rd is None:
                    return {"numeric": [], "text": []}
                sig = rd.tables["sig"]
                return {"numeric": sorted(x["key"] for x in sig if x and x.get("kind") != "text"),
                        "text": sorted(x["key"] for x in sig if x and x.get("kind") == "text")}
            run = self._run(rid)
            if run is None:
                return {"numeric": [], "text": []}
            return {"numeric": sorted(run.num), "text": sorted(run.text)}

    def values_at(self, t: float, rid: int | None = None) -> dict[str, Any]:
        """Value of every signal at time *t* (last change at or before t)."""
        with self._lock:
            run = self._run(rid)
            if run is None:
                return {}
            out: dict[str, Any] = {"t": t}
            for k, (ts, vs) in run.num.items():
                i = bisect.bisect_right(ts, t + 1e-9) - 1
                if i >= 0:
                    v = vs[i]
                    out[k] = None if v != v else v
            for k, lst in run.text.items():
                i = bisect.bisect_right(lst, t + 1e-9, key=lambda p: p[0]) - 1
                if i >= 0:
                    out[k] = lst[i][1]
            return out

    def frames(self, t0: float, t1: float, rid: int | None = None, limit: int = 400) -> list:
        rd = self.reader(rid)
        return rd.frames(t0, t1, limit) if rd is not None else []

    def lines(self, file: str, t0: float | None, t1: float | None, rid: int | None = None) -> list[dict]:
        rd = self.reader(rid)
        return rd.jsonl(file, t0, t1) if rd is not None else []

    def inputs(self, rid: int | None = None) -> list[dict]:
        return self.lines("inputs.jsonl", None, None, rid)

    def task_snapshot(self, t0: float, t1: float, rid: int | None = None, node: str | None = None) -> dict:
        """Task-timing snapshot of a recorded run: events in [t0, t1], statistics over the last
        second before t1 (see TaskTrace.snapshot)."""
        from .tasktrace import TaskTrace

        rd = self.reader(rid)
        tr = TaskTrace(maxlen=200000)
        if rd is not None:
            for nd, key, name, cb, interval, start, end, planned, ns in rd.tasks(min(t0, t1 - 1.0), t1):
                if node and nd != node:
                    continue
                tr.add_resolved(key, name, cb, start, end, planned, interval, ns)
        snap = tr.snapshot(t0, t1)
        snap["stats_window_s"] = 1.0
        return snap

    def data(self, names: list[str], rid: int | None = None, t0: float | None = None, t1: float | None = None,
             max_points: int = 4000) -> dict:
        """Step data per signal in [t0, t1]; long series are reduced to min/max per bucket."""
        with self._lock:
            run = self._run(rid)
            if run is None:
                return {}
            lo = (run.t_first or 0.0) if t0 is None else t0
            hi = run.t_last if t1 is None else t1
            out = {}
            for k in names:
                if k in run.num:
                    ts, vs = run.num[k]
                    a = bisect.bisect_left(ts, lo)
                    b = bisect.bisect_right(ts, hi + 1e-9)
                    pts = list(zip(ts[a:b], vs[a:b]))
                    if a > 0 and t0 is not None:
                        pts.insert(0, (lo, vs[a - 1]))
                    if len(pts) > max_points:
                        pts = _minmax(pts, lo, hi, max_points // 2)
                    out[k] = {"t": [round(p[0], 6) for p in pts], "v": [p[1] for p in pts], "kind": "numeric"}
                elif k in run.text:
                    pts = [(t, v) for t, v in run.text[k] if lo <= t <= hi]
                    out[k] = {"t": [round(p[0], 6) for p in pts], "v": [p[1] for p in pts], "kind": "text"}
            return {"run": run.id, "t0": lo, "t1": hi, "signals": out}

    def grid(self, names: list[str] | None = None, rid: int | None = None, n: int = 1500,
             prefix: str | None = None, t0: float | None = None, t1: float | None = None) -> dict:
        """Numeric signals resampled (zero-order hold) on one common time grid."""
        with self._lock:
            run = self._run(rid)
            if run is None or run.t_first is None:
                return {"run": rid, "t": [], "data": {}}
            lo = run.t_first if t0 is None else max(t0, run.t_first)
            hi = run.t_last if t1 is None else min(t1, run.t_last)
            n = max(2, min(n, 20000))
            ts_grid = [lo + (hi - lo) * i / (n - 1) for i in range(n)] if hi > lo else [lo]
            keys = set(names or [])
            if prefix:
                keys |= {k for k in run.num if k.startswith(prefix)}
            data = {}
            for k in sorted(keys):
                if k not in run.num:
                    continue
                ts, vs = run.num[k]
                col = []
                for t in ts_grid:
                    i = bisect.bisect_right(ts, t + 1e-9) - 1
                    col.append(vs[i] if i >= 0 and vs[i] == vs[i] else None)
                data[k] = col
            return {"run": run.id, "t": [round(t, 6) for t in ts_grid], "data": data}

    # ---------------------------------------------------------------- export
    def to_csv(self, rid: int | None = None, names: list[str] | None = None) -> str:
        """Long format ``t,signal,value`` (every stored change, lossless)."""
        with self._lock:
            run = self._run(rid)
            if run is None:
                return ""
            rows = []
            for k, (ts, vs) in run.num.items():
                if names is None or k in names:
                    rows.extend((t, k, repr(v)) for t, v in zip(ts, vs))
            for k, lst in run.text.items():
                if names is None or k in names:
                    rows.extend((t, k, '"' + v.replace('"', '""') + '"') for t, v in lst)
        rows.sort(key=lambda r: (r[0], r[1]))
        buf = io.StringIO()
        buf.write("t,signal,value\n")
        for t, k, v in rows:
            buf.write(f"{t:.6f},{k},{v}\n")
        return buf.getvalue()

    def export_can(self, path: str | Path, rid: int | None = None) -> int:
        """All CAN frames of a run as Vector ASC or BLF (by suffix), via python-can.
        Channel number = position of the bus in the run's bus list + 1."""
        import can

        rd = self.reader(rid)
        if rd is None:
            raise FileNotFoundError("run has no stored CAN frames (no RunStore)")
        buses = list(rd.meta.get("buses") or [])
        n = 0
        path = Path(path)
        writer = can.ASCWriter(str(path)) if path.suffix.lower() == ".asc" else can.BLFWriter(str(path))
        try:
            for f in rd.iter_frames():
                if f.bus not in buses:
                    buses.append(f.bus)
                writer.on_message_received(can.Message(
                    timestamp=f.t, arbitration_id=f.id, is_extended_id=f.ext, is_remote_frame=f.rtr,
                    data=f.data, dlc=len(f.data), channel=buses.index(f.bus) + 1, is_rx=f.src != "dut"))
                n += 1
        finally:
            writer.stop()
        return n

    def export_mf4(self, path: str | Path, rid: int | None = None) -> int:
        """Signals of a run as ASAM MDF4 (asammdf). One channel group per signal (change-based)."""
        import numpy as np
        from asammdf import MDF, Signal

        with self._lock:
            run = self._run(rid)
            if run is None:
                raise FileNotFoundError("unknown run")
            num = {k: (list(ts), list(vs)) for k, (ts, vs) in run.num.items() if len(ts)}
            text = {k: list(v) for k, v in run.text.items() if v}
        mdf = MDF(version="4.10")
        sigs = [Signal(samples=np.asarray(vs, dtype=np.float64), timestamps=np.asarray(ts, dtype=np.float64),
                       name=k) for k, (ts, vs) in sorted(num.items())]
        for k, lst in sorted(text.items()):
            vals = [v.encode("utf-8") for _, v in lst]
            width = max(1, max(len(v) for v in vals))
            sigs.append(Signal(samples=np.asarray(vals, dtype=f"S{width}"),
                               timestamps=np.asarray([t for t, _ in lst], dtype=np.float64), name=k, encoding="utf-8"))
        for s in sigs:  # separate groups: every signal has its own change times
            mdf.append([s], comment=f"xilbench run {run.id}")
        mdf.save(str(path), overwrite=True)
        mdf.close()
        return len(sigs)


def _minmax(pts: list[tuple[float, float]], lo: float, hi: float, buckets: int) -> list[tuple[float, float]]:
    span = (hi - lo) or 1.0
    out: list[tuple[float, float]] = []
    cur = -1
    mn = mx = None
    for t, v in pts:
        b = min(buckets - 1, int((t - lo) / span * buckets))
        if b != cur:
            if mn is not None:
                out.extend(sorted({mn, mx}))
            cur, mn, mx = b, (t, v), (t, v)
        else:
            if v < mn[1]:
                mn = (t, v)
            if v > mx[1]:
                mx = (t, v)
    if mn is not None:
        out.extend(sorted({mn, mx}))
    return out

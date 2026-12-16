"""Task timing trace for host-compiled firmware (AUTOSAR-style OS trace).

How it works
------------
* :func:`instrument_taskscheduler` copies a cooperative scheduler library
  (arkhipenko/TaskScheduler) into the build directory and wraps each task
  callback with ``xil_task_begin()`` / ``xil_task_end()``. The firmware sources
  stay unchanged; only the copy of the library is patched.
* The harness core records one event per task run: start and end in virtual
  firmware time, the planned start time and the host CPU time of the callback
  (time spent in the Python models while the firmware blocks is excluded).
* :class:`TaskTrace` keeps recent events and per-task statistics. Task names
  come from the DLL symbol table (``nm``).

What the numbers mean
---------------------
* Activation, start delay and period are in *virtual* time and match the target
  as far as the scheduler logic goes (100 us loop pass resolution).
* Core execution time (CET) is measured on the *PC*. It shows relative cost
  and outliers, not Teensy timing. A scale factor can map it to an estimate.
"""

from __future__ import annotations

import collections
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

_DECL = (
    "\n// --- xilbench task trace hooks (added to this copy only) ---\n"
    'extern "C" void xil_task_begin(const void *task, const void *callback, unsigned long planned_ms, unsigned long interval);\n'
    'extern "C" void xil_task_end(const void *task);\n'
)

# (original text, replacement) inside Scheduler::execute() of TaskScheduler 3.x
_PATCHES = [
    (
        "iCurrent->iCallback();",
        "xil_task_begin(iCurrent, (const void *)iCurrent->iCallback, iCurrent->iPreviousMillis, iCurrent->iInterval); "
        "iCurrent->iCallback(); xil_task_end(iCurrent);",
    ),
    (
        "idleRun = !iCurrent->Callback();",
        "xil_task_begin(iCurrent, nullptr, iCurrent->iPreviousMillis, iCurrent->iInterval); "
        "idleRun = !iCurrent->Callback(); xil_task_end(iCurrent);",
    ),
]


def instrument_taskscheduler(src_dir: str | Path, out_dir: str | Path) -> Path | None:
    """Copy TaskScheduler from *src_dir* to *out_dir* with trace hooks.

    Returns *out_dir*, or None when the library layout is unknown (then the
    caller should use the original library; the trace stays empty).
    Files are only rewritten when their content changes, so builds stay cached.
    """
    src_dir, out_dir = Path(src_dir), Path(out_dir)
    main = src_dir / "TaskScheduler.h"
    if not main.exists():
        return None
    text = main.read_text(encoding="utf-8", errors="replace")
    anchor = '#include "TaskSchedulerDeclarations.h"'
    if anchor not in text or not any(old in text for old, _ in _PATCHES):
        return None
    text = text.replace(anchor, anchor + _DECL, 1)
    for old, new in _PATCHES:
        text = text.replace(old, new)
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in src_dir.iterdir():
        if f.is_file():
            data = text.encode("utf-8") if f.name == "TaskScheduler.h" else f.read_bytes()
            dst = out_dir / f.name
            if not dst.exists() or dst.read_bytes() != data:
                dst.write_bytes(data)
    return out_dir


# ---------------------------------------------------------------- symbols
_SYM_CACHE: dict[tuple[str, int], dict[int, str]] = {}


def _find_nm() -> str | None:
    nm = shutil.which("nm")
    if nm:
        return nm
    gxx = shutil.which("g++")
    if gxx:
        cand = Path(gxx).with_name("nm.exe")
        if cand.exists():
            return str(cand)
    return None


def read_symbols(lib_path: str | Path) -> dict[int, str]:
    """Address -> demangled name of data and text symbols in *lib_path*."""
    lib_path = Path(lib_path)
    key = (str(lib_path), lib_path.stat().st_mtime_ns)
    if key in _SYM_CACHE:
        return _SYM_CACHE[key]
    syms: dict[int, str] = {}
    nm = _find_nm()
    if nm:
        try:
            out = subprocess.run([nm, "-C", str(lib_path)], capture_output=True, text=True, timeout=60).stdout
        except (OSError, subprocess.SubprocessError):
            out = ""
        for line in out.splitlines():
            parts = line.split(" ", 2)
            name = parts[2].strip() if len(parts) == 3 else ""
            if len(parts) == 3 and parts[1] in "TtBbDd" and parts[0] and not name.startswith((".", "__tcf")):
                try:
                    syms.setdefault(int(parts[0], 16), name)
                except ValueError:
                    pass
    _SYM_CACHE[key] = syms
    return syms


# ---------------------------------------------------------------- trace
@dataclass
class TaskStats:
    id: int
    name: str
    callback: str
    interval_ms: float = 0.0
    count: int = 0
    cet_min: float = float("inf")  # host us
    cet_max: float = 0.0
    cet_sum: float = 0.0
    blocked_max: float = 0.0  # virtual ms spent inside the callback (delay / busy wait)
    delay_min: float = float("inf")  # start delay vs planned activation, ms
    delay_max: float = 0.0
    delay_sum: float = 0.0
    period_min: float = float("inf")  # measured start-to-start distance, ms
    period_max: float = 0.0
    late: int = 0  # start delay >= one interval (activation lost / overrun)
    last_start: float | None = None
    recent_cet: collections.deque = field(default_factory=lambda: collections.deque(maxlen=200))

    def to_dict(self) -> dict:
        def fin(x):
            return None if x in (float("inf"),) else round(x, 3)

        return {
            "id": self.id, "name": self.name, "callback": self.callback, "interval_ms": self.interval_ms,
            "count": self.count,
            "cet_min_us": fin(self.cet_min), "cet_avg_us": round(self.cet_sum / self.count, 3) if self.count else None,
            "cet_max_us": fin(self.cet_max), "cet_sum_us": round(self.cet_sum, 1),
            "blocked_max_ms": round(self.blocked_max, 3),
            "delay_min_ms": fin(self.delay_min), "delay_avg_ms": round(self.delay_sum / self.count, 3) if self.count else None,
            "delay_max_ms": fin(self.delay_max),
            "period_min_ms": fin(self.period_min), "period_max_ms": fin(self.period_max),
            "late": self.late,
        }


class TaskTrace:
    """Recent task runs plus statistics since the last reset.

    Event tuple: (task_id, start_s, end_s, cet_us, planned_s) in bench time.
    """

    def __init__(self, maxlen: int = 60000):
        self.events: collections.deque = collections.deque(maxlen=maxlen)
        self.tasks: dict[int, TaskStats] = {}
        self.t0: float | None = None
        self.t_last: float = 0.0
        self.dropped = 0
        self.available = False  # True once the first event arrived
        self._names: dict[int, str] = {}
        self._delta = 0

    def set_symbols(self, symbols: dict[int, str], delta: int) -> None:
        """*delta* = runtime address - link address (ASLR offset of the DLL)."""
        self._names = symbols
        self._delta = delta

    def _name(self, addr: int, fallback: str) -> str:
        if not addr:
            return fallback
        return self._names.get(addr - self._delta, f"{fallback}@{addr:#x}")

    def reset(self) -> None:
        self.events.clear()
        self.tasks.clear()
        self.t0 = None

    def add(self, task: int, callback: int, start_s: float, end_s: float, planned_s: float,
            interval: int, host_ns: int) -> None:
        st = self.tasks.get(task)
        if st is None:
            cb = self._name(callback, "callback")
            st = self.tasks[task] = TaskStats(id=task, name=self._name(task, "task"), callback=cb.replace("()", ""))
        self._add(st, task, start_s, end_s, planned_s, interval, host_ns)

    def add_resolved(self, key, name: str, callback: str, start_s: float, end_s: float, planned_s: float,
                     interval: int, host_ns: int) -> None:
        """Like add() with names already resolved (events read back from a recorded run)."""
        st = self.tasks.get(key)
        if st is None:
            st = self.tasks[key] = TaskStats(id=key, name=name, callback=callback)
        self._add(st, key, start_s, end_s, planned_s, interval, host_ns)

    def _add(self, st: "TaskStats", task, start_s: float, end_s: float, planned_s: float,
             interval: int, host_ns: int) -> None:
        self.available = True
        if self.t0 is None:
            self.t0 = start_s
        self.t_last = max(self.t_last, end_s)
        cet = host_ns / 1000.0
        delay = max(0.0, (start_s - planned_s) * 1000.0)
        st.interval_ms = float(interval)
        st.count += 1
        st.cet_min = min(st.cet_min, cet)
        st.cet_max = max(st.cet_max, cet)
        st.cet_sum += cet
        st.recent_cet.append(cet)
        st.blocked_max = max(st.blocked_max, (end_s - start_s) * 1000.0)
        st.delay_min = min(st.delay_min, delay)
        st.delay_max = max(st.delay_max, delay)
        st.delay_sum += delay
        if interval and delay >= interval:
            st.late += 1
        if st.last_start is not None:
            per = (start_s - st.last_start) * 1000.0
            st.period_min = min(st.period_min, per)
            st.period_max = max(st.period_max, per)
        st.last_start = start_s
        self.events.append((task, start_s, end_s, cet, planned_s))

    def snapshot(self, t_from: float | None = None, t_to: float | None = None, limit: int = 20000) -> dict:
        """Statistics plus events in [t_from, t_to] (bench seconds)."""
        if t_to is None:
            t_to = self.t_last
        if t_from is None:
            t_from = t_to - 0.2
        evs = []
        for e in reversed(self.events):
            if e[1] > t_to:
                continue
            if e[2] < t_from:
                break
            evs.append([e[0], round(e[1], 6), round(e[2], 6), round(e[3], 3), round(e[4], 6)])
            if len(evs) >= limit:
                break
        evs.reverse()
        span = (self.t_last - self.t0) if self.t0 is not None else 0.0
        return {
            "available": self.available,
            "t_first": self.t0, "t_last": self.t_last, "span_s": round(span, 6), "dropped": self.dropped,
            "tasks": [s.to_dict() for s in sorted(self.tasks.values(), key=lambda s: (s.interval_ms, s.name))],
            "events": evs,
        }

    def to_btf(self, cet_scale: float = 1.0, core: str = "Core_0") -> str:
        """Export the buffered events as BTF 2.x (Best Trace Format, CSV).

        Times in ns, relative to the first event. Activation = planned start,
        start = virtual start, terminate = start + max(blocked time, CET x scale).
        Readable by AUTOSAR timing tools that import BTF (e.g. Vector TA, Eclipse APP4MC).
        """
        evs = list(self.events)
        if not evs:
            return "#version 2.2.0\n#creator xilbench\n#timeScale ns\n"
        t0 = min(e[4] for e in evs)
        rows = []
        for task, start, end, cet, planned in evs:
            st = self.tasks.get(task)
            name = (st.callback or st.name) if st else f"task_{task:x}"
            name = name.replace(",", "_").replace(" ", "_")
            t_act = int(round((planned - t0) * 1e9))
            t_start = int(round((start - t0) * 1e9))
            dur = max((end - start) * 1e9, cet * 1000.0 * cet_scale)
            t_end = t_start + max(1, int(round(dur)))
            rows.append((t_act, 0, f"{t_act},{core},0,T,{name},0,activate"))
            rows.append((t_start, 1, f"{t_start},{core},0,T,{name},0,start"))
            rows.append((t_end, 2, f"{t_end},{core},0,T,{name},0,terminate"))
        rows.sort(key=lambda r: (r[0], r[1]))
        head = ["#version 2.2.0", "#creator xilbench task trace (SIL, virtual time; CET measured on the host)",
                f"#timeScale ns", f"#cetScale {cet_scale}"]
        return "\n".join(head + [r[2] for r in rows]) + "\n"

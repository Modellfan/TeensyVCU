"""Persistent run store: one folder per recorded run (XIL-DEC-008).

Folder ``run-00012_20261109-153012/``:

* ``meta.json``      name, reason, start time, buses, start state (parameters, persistent
                     node state such as EEPROM), reproducibility, parent run (branches)
* ``tables.jsonl``   index tables: signal names, strings, buses, frame sources, tasks
* ``signals.bin``    every signal change: ``<d I d`` (t, signal index, value / string index)
* ``can.bin``        every CAN frame: ``<d B B B B I 8s`` (t, bus, flags, dlc, source, id, data)
* ``tasks.bin``      every scheduler task run: ``<H H I d d d I``
* ``events.jsonl``   bench events (diagnostics), ``console.jsonl`` console lines,
  ``inputs.jsonl``   external stimuli (parameter sets, console commands) for re-runs

Binary files have fixed-size records in time order, so a time window is found by binary
search without loading the file. Files are append-only and stay readable after a crash.
"""

from __future__ import annotations

import json
import shutil
import struct
import threading
import time
from array import array
from pathlib import Path
from typing import Any, Iterator

from .can import CanFrame

SIG = struct.Struct("<dId")
CAN = struct.Struct("<dBBBBI8s")
TASK = struct.Struct("<HHIdddI")
F_EXT, F_RTR, F_FD = 1, 2, 4
FORMAT = 1
_BIN = ("signals.bin", "can.bin", "tasks.bin")
_JSONL = ("tables.jsonl", "events.jsonl", "console.jsonl", "inputs.jsonl")


def _dump(obj: Any) -> str:
    return json.dumps(obj, default=str, separators=(",", ":"))


class RunWriter:
    def __init__(self, folder: Path, meta: dict):
        folder.mkdir(parents=True, exist_ok=False)
        self.folder = folder
        self.meta = dict(meta)
        self._bin = {n: open(folder / n, "ab", buffering=1 << 16) for n in _BIN}
        self._txt = {n: open(folder / n, "a", encoding="utf-8", buffering=1 << 15) for n in _JSONL}
        self._tab: dict[str, dict] = {"sig": {}, "str": {}, "bus": {}, "src": {}, "task": {}}
        self.counts = {"names": 0, "signals": 0, "frames": 0, "tasks": 0, "events": 0, "console": 0, "inputs": 0}
        self.t_last = 0.0
        self.closed = False
        self._lock = threading.Lock()
        self._meta_wall = 0.0
        self.write_meta()

    # ---------------------------------------------------------------- tables
    def _index(self, table: str, key, **extra) -> int:
        tab = self._tab[table]
        i = tab.get(key)
        if i is None:
            i = tab[key] = len(tab)
            if table == "sig":
                self.counts["names"] = len(tab)
            self._txt["tables.jsonl"].write(_dump({"type": table, "i": i, "key": key, **extra}) + "\n")
        return i

    # ---------------------------------------------------------------- records
    def signal(self, t: float, name: str, value: float | str) -> None:
        with self._lock:
            if self.closed:
                return
            if isinstance(value, str):
                i = self._index("sig", name, kind="text")
                v = float(self._index("str", value))
            else:
                i = self._index("sig", name, kind="numeric")
                v = float(value)
            self._bin["signals.bin"].write(SIG.pack(t, i, v))
            self.counts["signals"] += 1
            self.t_last = max(self.t_last, t)

    def frame(self, f: CanFrame) -> None:
        with self._lock:
            if self.closed:
                return
            b = self._index("bus", f.bus)
            s = self._index("src", f.src)
            flags = (F_EXT if f.ext else 0) | (F_RTR if f.rtr else 0) | (F_FD if f.fd else 0)
            data = f.data[:8]
            self._bin["can.bin"].write(CAN.pack(f.t, b, flags, len(data), min(s, 255), f.id, data.ljust(8, b"\0")))
            self.counts["frames"] += 1
            self.t_last = max(self.t_last, f.t)

    def task(self, node: str, task: int, name: str, callback: str, interval: int, start: float, end: float,
             planned: float, host_ns: int) -> None:
        with self._lock:
            if self.closed:
                return
            i = self._index("task", f"{node}:{task:x}", node=node, name=name, callback=callback)
            self._bin["tasks.bin"].write(TASK.pack(i, 0, int(interval) & 0xFFFFFFFF, start, end, planned,
                                                   min(int(host_ns), 0xFFFFFFFF)))
            self.counts["tasks"] += 1

    def line(self, file: str, rec: dict) -> None:
        with self._lock:
            if self.closed:
                return
            self._txt[file].write(_dump(rec) + "\n")
            self.counts[file.split(".")[0]] += 1

    # ---------------------------------------------------------------- housekeeping
    def flush(self) -> None:
        with self._lock:
            if self.closed:
                return
            for f in (*self._bin.values(), *self._txt.values()):
                f.flush()
            now = time.time()
            if now - self._meta_wall > 5.0:
                self._write_meta_locked()

    def write_meta(self) -> None:
        with self._lock:
            self._write_meta_locked()

    def _write_meta_locked(self) -> None:
        self._meta_wall = time.time()
        self.meta.update(format=FORMAT, t_last=self.t_last, counts=dict(self.counts), closed=self.closed)
        tmp = self.folder / "meta.json.tmp"
        tmp.write_text(json.dumps(self.meta, indent=1, default=str), encoding="utf-8")
        tmp.replace(self.folder / "meta.json")

    def close(self) -> None:
        with self._lock:
            if self.closed:
                return
            for f in (*self._bin.values(), *self._txt.values()):
                f.flush()
            self.closed = True
            self._write_meta_locked()
            for f in (*self._bin.values(), *self._txt.values()):
                f.close()

    def size(self) -> int:
        return sum(p.stat().st_size for p in self.folder.iterdir() if p.is_file())


class RunReader:
    """Read access to a run folder (also while it is being written: flush the writer first)."""

    def __init__(self, folder: str | Path):
        self.folder = Path(folder)
        self.meta = json.loads((self.folder / "meta.json").read_text(encoding="utf-8"))
        self.tables: dict[str, list[dict]] = {k: [] for k in ("sig", "str", "bus", "src", "task")}
        self._load_tables()

    def _load_tables(self) -> None:
        for k in self.tables:
            self.tables[k] = []
        for rec in self._jsonl("tables.jsonl"):
            lst = self.tables.setdefault(rec["type"], [])
            while len(lst) <= rec["i"]:
                lst.append({})
            lst[rec["i"]] = rec

    def refresh(self) -> None:
        self._load_tables()

    def _jsonl(self, name: str) -> Iterator[dict]:
        p = self.folder / name
        if not p.exists():
            return
        with open(p, encoding="utf-8") as fh:
            for ln in fh:
                if ln.endswith("\n"):  # skip a partly written last line
                    try:
                        yield json.loads(ln)
                    except ValueError:
                        pass

    def jsonl(self, name: str, t0: float | None = None, t1: float | None = None) -> list[dict]:
        return [r for r in self._jsonl(name)
                if (t0 is None or r.get("t", 0) > t0) and (t1 is None or r.get("t", 0) <= t1)]

    # ---------------------------------------------------------------- signals
    def load_signals(self) -> tuple[dict[str, tuple[array, array]], dict[str, list[tuple[float, str]]]]:
        sig = self.tables["sig"]
        strs = [s.get("key", "") for s in self.tables["str"]]
        num: dict[str, tuple[array, array]] = {}
        text: dict[str, list[tuple[float, str]]] = {}
        p = self.folder / "signals.bin"
        if not p.exists():
            return num, text
        raw = p.read_bytes()
        raw = raw[: len(raw) - len(raw) % SIG.size]
        for t, i, v in SIG.iter_unpack(raw):
            info = sig[i] if i < len(sig) else {}
            name = info.get("key", f"#{i}")
            if info.get("kind") == "text":
                k = int(v)
                text.setdefault(name, []).append((t, strs[k] if k < len(strs) else ""))
            else:
                arr = num.get(name)
                if arr is None:
                    arr = num[name] = (array("d"), array("d"))
                arr[0].append(t)
                arr[1].append(v)
        return num, text

    # ---------------------------------------------------------------- fixed-size records
    def _count(self, name: str, st: struct.Struct) -> int:
        p = self.folder / name
        return p.stat().st_size // st.size if p.exists() else 0

    def _search(self, fh, st: struct.Struct, n: int, t: float) -> int:
        """Index of the first record with time >= t (records are in time order)."""
        lo, hi = 0, n
        off = 8 if st is TASK else 0  # tasks: search by start time
        while lo < hi:
            mid = (lo + hi) // 2
            fh.seek(mid * st.size + off)
            (tm,) = struct.unpack("<d", fh.read(8))
            if tm < t:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def _range(self, name: str, st: struct.Struct, t0: float, t1: float, limit: int, tail: bool) -> list[tuple]:
        n = self._count(name, st)
        if not n:
            return []
        with open(self.folder / name, "rb") as fh:
            a = self._search(fh, st, n, t0)
            b = self._search(fh, st, n, t1 + 1e-9)
            if b - a > limit:
                a, b = (b - limit, b) if tail else (a, a + limit)
            if b <= a:
                return []
            fh.seek(a * st.size)
            return list(st.iter_unpack(fh.read((b - a) * st.size)))

    def frames(self, t0: float, t1: float, limit: int = 1000, tail: bool = True) -> list[CanFrame]:
        """Frames with t0 <= t <= t1 (the newest *limit* when *tail*)."""
        bus = [b.get("key", "?") for b in self.tables["bus"]]
        src = [s.get("key", "") for s in self.tables["src"]]
        out = []
        for t, b, flags, dlc, s, cid, data in self._range("can.bin", CAN, t0, t1, limit, tail):
            out.append(CanFrame(cid, data[:dlc], ext=bool(flags & F_EXT), rtr=bool(flags & F_RTR),
                                fd=bool(flags & F_FD), t=t, bus=bus[b] if b < len(bus) else str(b),
                                src=src[s] if s < len(src) else str(s)))
        return out

    def frame_count(self) -> int:
        return self._count("can.bin", CAN)

    def iter_frames(self, chunk: int = 20000) -> Iterator[CanFrame]:
        bus = [b.get("key", "?") for b in self.tables["bus"]]
        src = [s.get("key", "") for s in self.tables["src"]]
        p = self.folder / "can.bin"
        if not p.exists():
            return
        with open(p, "rb") as fh:
            while True:
                raw = fh.read(CAN.size * chunk)
                raw = raw[: len(raw) - len(raw) % CAN.size]
                if not raw:
                    return
                for t, b, flags, dlc, s, cid, data in CAN.iter_unpack(raw):
                    yield CanFrame(cid, data[:dlc], ext=bool(flags & F_EXT), rtr=bool(flags & F_RTR),
                                   fd=bool(flags & F_FD), t=t, bus=bus[b] if b < len(bus) else str(b),
                                   src=src[s] if s < len(src) else str(s))

    def tasks(self, t0: float, t1: float, limit: int = 200000) -> list[tuple]:
        """(node, task_key, name, callback, interval_ms, start, end, planned, host_ns) by start time."""
        tab = self.tables["task"]
        out = []
        for i, _, interval, start, end, planned, ns in self._range("tasks.bin", TASK, t0, t1, limit, True):
            info = tab[i] if i < len(tab) else {}
            out.append((info.get("node", ""), info.get("key", str(i)), info.get("name", f"task{i}"),
                        info.get("callback", ""), interval, start, end, planned, ns))
        return out


class RunStore:
    """All runs below *root*; old runs are deleted beyond *max_runs* or *max_bytes*."""

    def __init__(self, root: str | Path, max_runs: int = 50, max_bytes: float = 5e9):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_runs = max_runs
        self.max_bytes = max_bytes
        self._lock = threading.Lock()
        self._index: dict[int, dict] = {}
        self._writers: dict[int, RunWriter] = {}
        for d in sorted(self.root.glob("run-*")):
            try:
                rid = int(d.name[4:9])
                meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            meta["id"] = rid
            meta["folder"] = str(d)
            self._index[rid] = meta

    def create(self, name: str, meta: dict) -> tuple[int, RunWriter]:
        with self._lock:
            rid = max(self._index, default=0) + 1
            folder = self.root / f"run-{rid:05d}_{time.strftime('%Y%m%d-%H%M%S')}"
            w = RunWriter(folder, {**meta, "id": rid, "name": name, "started": time.strftime("%Y-%m-%d %H:%M:%S")})
            self._index[rid] = w.meta | {"folder": str(folder)}
            self._writers[rid] = w
        self.prune(keep={rid})
        return rid, w

    def finished(self, rid: int) -> None:
        with self._lock:
            w = self._writers.pop(rid, None)
            if w is not None:
                self._index[rid] = dict(w.meta) | {"folder": str(w.folder)}

    def update(self, rid: int, **meta) -> None:
        with self._lock:
            w = self._writers.get(rid)
            if w is not None:
                w.meta.update(meta)
                w.write_meta()
                self._index[rid] = dict(w.meta) | {"folder": str(w.folder)}
            elif rid in self._index:
                self._index[rid].update(meta)
                p = Path(self._index[rid]["folder"]) / "meta.json"
                m = json.loads(p.read_text(encoding="utf-8"))
                m.update(meta)
                p.write_text(json.dumps(m, indent=1, default=str), encoding="utf-8")

    def runs(self) -> list[dict]:
        with self._lock:
            out = []
            for rid in sorted(self._index):
                w = self._writers.get(rid)
                m = dict(w.meta) if w is not None else dict(self._index[rid])
                if w is not None:
                    m.update(t_last=w.t_last, counts=dict(w.counts), closed=False)
                out.append(m)
            return out

    def folder(self, rid: int) -> Path | None:
        m = self._index.get(rid)
        return Path(m["folder"]) if m else None

    def writer(self, rid: int) -> RunWriter | None:
        return self._writers.get(rid)

    def reader(self, rid: int) -> RunReader | None:
        w = self._writers.get(rid)
        if w is not None:
            w.flush()
        f = self.folder(rid)
        return RunReader(f) if f is not None and (f / "meta.json").exists() else None

    def delete(self, rid: int) -> None:
        with self._lock:
            m = self._index.pop(rid, None)
            w = self._writers.pop(rid, None)
        if w is not None:
            w.close()
        if m is not None:
            shutil.rmtree(m["folder"], ignore_errors=True)

    def prune(self, keep: set[int] = frozenset()) -> None:
        with self._lock:
            ids = sorted(self._index)
            sizes = {}
            for rid in ids:
                f = Path(self._index[rid]["folder"])
                sizes[rid] = sum(p.stat().st_size for p in f.iterdir() if p.is_file()) if f.exists() else 0
        total = sum(sizes.values())
        for rid in list(ids):
            if len(ids) <= self.max_runs and total <= self.max_bytes:
                break
            if rid in keep or rid in self._writers:
                continue
            self.delete(rid)
            ids.remove(rid)
            total -= sizes[rid]

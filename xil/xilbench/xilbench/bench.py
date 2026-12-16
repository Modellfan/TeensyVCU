"""The bench: logical CAN buses, nodes, an optional DUT, a digital IO map and
the simulation loop (virtual time or real-time paced)."""

from __future__ import annotations

import collections
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .can import CanFrame
from .node import Node


@dataclass
class BusInfo:
    name: str
    bitrate: int = 500_000
    channel: Any = None  # backends.CanChannel or None (pure virtual)
    frames: int = 0
    load_bits: float = 0.0
    load_pct: float = 0.0
    last_load_t: float = 0.0
    ids: dict = field(default_factory=dict)  # id -> [count, last_t, period_ema]


class Bench:
    """Owns the simulation. All public methods are thread safe."""

    def __init__(self, tick_s: float = 0.001, trace_len: int = 20000, name: str = "bench"):
        self.name = name
        self.tick = tick_s
        self.t = 0.0
        self.buses: dict[str, BusInfo] = {}
        self.nodes: dict[str, Node] = {}
        self.io: dict[str, Any] = {}  # shared digital/analog signals (models <-> DUT <-> IO hardware)
        self.io_backends: list = []
        self.trace: collections.deque[CanFrame] = collections.deque(maxlen=trace_len)
        self._trace_seq = 0
        self.trace_listeners: list[Callable[[CanFrame], None]] = []
        self.lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._running = threading.Event()
        self._stop = threading.Event()
        self.speed = 1.0  # real-time factor; 0 = as fast as possible
        self.realtime_required = False  # True when real hardware is attached
        self.events: collections.deque[dict] = collections.deque(maxlen=500)
        self._in_tick = False
        self._pending: list[CanFrame] = []
        self.wall_load = 0.0  # fraction of the tick budget used (real-time mode)
        self.pace: float | None = None  # real-time factor for synchronous step()/run_for() (replays)
        self._pace_ref = None
        self.recorder = None  # see enable_recorder()

    def enable_recorder(self, period_s: float = 0.02, keep_s: float = 3600.0, store=None):
        """Record every signal and parameter on change (see xilbench.recorder). *store*: a
        RunStore or folder: every run (signals, CAN frames, task runs, events, console,
        inputs, start state) is also written to disk."""
        from .recorder import Recorder

        with self.lock:
            if self.recorder is not None:
                self.recorder.close()
            self.recorder = Recorder(period_s=period_s, keep_s=keep_s, store=store)
            self.recorder.new_run("start", self.run_meta(), self._console_totals())
        return self.recorder

    # ---------------------------------------------------------------- run state (recording, re-runs)
    @property
    def reproducible(self) -> bool:
        """False when real hardware is attached: a re-run cannot reproduce external traffic."""
        return not self.realtime_required and not self.io_backends

    def start_state(self) -> dict:
        """Everything a fresh bench needs to start like this one: parameter values and
        persistent node state (e.g. EEPROM, see Node.persistent_state)."""
        params = {}
        for n in self.nodes.values():
            for k, prm in n.params.items():
                if prm.kind != "action" and (prm.value is None or isinstance(prm.value, (int, float, str, bool))):
                    params[f"{n.name}.{k}"] = prm.value
        persist = {}
        for n in self.nodes.values():
            fn = getattr(n, "persistent_state", None)
            if callable(fn):
                persist[n.name] = fn()
        return {"params": params, "persist": persist}

    def apply_start_state(self, state: dict) -> None:
        """Set parameters (without side effects) and persistent node state, then call reset()
        to start like the recorded run."""
        with self.lock:
            for path, v in (state.get("params") or {}).items():
                node_name, _, key = path.partition(".")
                prm = self.nodes.get(node_name, None)
                prm = prm.params.get(key) if prm is not None else None
                if prm is not None and prm.kind != "action" and prm.value != v:
                    prm.value = v
            for name, st in (state.get("persist") or {}).items():
                fn = getattr(self.nodes.get(name), "restore_persistent_state", None)
                if callable(fn):
                    fn(st)

    def run_meta(self) -> dict:
        return {"bench": self.name, "tick_s": self.tick, "buses": list(self.buses),
                "reproducible": self.reproducible, "start_state": self.start_state()}

    def _console_totals(self) -> dict[str, int]:
        out = {}
        for name, n in self.nodes.items():
            con = getattr(n, "console", None)
            if con is not None and hasattr(con, "total"):
                out[name] = con.total
        return out

    def log_input(self, rec: dict) -> None:
        """External stimulus between ticks (UI, API, test code); replayed by a re-run."""
        if self.recorder is not None and not self._in_tick:
            self.recorder.input({"t": round(self.t, 9), **rec})

    # ---------------------------------------------------------------- topology
    def add_bus(self, name: str, bitrate: int = 500_000, channel=None) -> BusInfo:
        info = BusInfo(name, bitrate, channel)
        self.buses[name] = info
        if channel is not None:
            self.realtime_required = True
        return info

    def add_node(self, node: Node) -> Node:
        if node.name in self.nodes:
            raise ValueError(f"duplicate node {node.name}")
        self.nodes[node.name] = node
        node.attach(self)
        return node

    def node(self, name: str) -> Node:
        return self.nodes[name]

    def log_event(self, text: str, level: str = "info") -> None:
        ev = {"t": round(self.t, 4), "level": level, "text": text}
        self.events.append(ev)
        if self.recorder is not None:
            self.recorder.event(ev)

    # ---------------------------------------------------------------- CAN routing
    def send(self, frame: CanFrame, bus: str, src: str = "") -> None:
        """Put a frame on a logical bus: delivered to all other local nodes on
        that bus and, when a hardware channel is attached, onto the wire."""
        info = self.buses[bus]
        frame.bus = bus
        frame.src = src
        if not frame.t:
            frame.t = self.t
        self._account(info, frame)
        if info.channel is not None and src != "__wire__":
            try:
                info.channel.send(frame)
            except Exception as exc:  # hardware errors must not kill the loop
                self.log_event(f"{bus}: send failed: {exc}", "error")
        self._deliver(frame, bus, src)

    def _deliver(self, frame: CanFrame, bus: str, src: str) -> None:
        for n in self.nodes.values():
            if n.enabled and n.name != src and bus in n.buses:
                n.on_frame(frame)
        self._trace_seq += 1
        self.trace.append(frame)
        if self.recorder is not None:
            self.recorder.frame(frame)
        for cb in self.trace_listeners:
            cb(frame)

    def _account(self, info: BusInfo, f: CanFrame) -> None:
        info.frames += 1
        info.load_bits += (47 + 8 * len(f.data)) * 1.15
        rec = info.ids.get(f.id)
        if rec is None:
            info.ids[f.id] = [1, f.t, 0.0]
        else:
            dt = f.t - rec[1]
            rec[2] = dt if rec[2] == 0 else 0.9 * rec[2] + 0.1 * dt
            rec[0] += 1
            rec[1] = f.t

    def _poll_hardware(self) -> None:
        for info in self.buses.values():
            if info.channel is None:
                continue
            try:
                frames = info.channel.poll()
            except Exception as exc:
                self.log_event(f"{info.name}: receive failed: {exc}", "error")
                continue
            for f in frames:
                f.t = self.t
                f.src = "__wire__"
                f.bus = info.name
                self._account(info, f)
                self._deliver(f, info.name, "__wire__")

    # ---------------------------------------------------------------- stepping
    def step(self, n: int = 1) -> None:
        for _ in range(n):
            with self.lock:  # per tick, so readers (web UI) are not blocked by long runs
                self._tick()
            if self.pace:
                self._pace_wait()

    def _pace_wait(self) -> None:
        """Real-time pacing for synchronous runs (used by live replays of tests)."""
        now = time.perf_counter()
        if self._pace_ref is None or self._pace_ref[2] != self.pace:
            self._pace_ref = (now, self.t, self.pace)
            return
        w0, s0, speed = self._pace_ref
        delay = w0 + (self.t - s0) / speed - now
        if delay > 0.002:
            time.sleep(delay)
        elif delay < -0.5:
            self._pace_ref = (now, self.t, speed)

    def _tick(self) -> None:
        self.t = round(self.t + self.tick, 9)
        self._in_tick = True
        try:
            self._poll_hardware()
            for be in self.io_backends:
                be.read(self.io)
            for n in list(self.nodes.values()):
                if n.enabled:
                    n.step(self.t, self.tick)
            for be in self.io_backends:
                be.write(self.io)
            self._update_load()
            rec = self.recorder
            if rec is not None:
                if rec.due(self.t):
                    rec.sample(self.t, self.signals())
                    rec.poll_consoles(self.t, self.nodes)
                elif rec.fast:
                    self._record_fast(rec)
        finally:
            self._in_tick = False

    def _record_fast(self, rec) -> None:
        for name in rec.fast:
            node_name, _, key = name.partition(".")
            node = self.nodes.get(node_name)
            fn = getattr(node, "read_fast", None)
            if fn is None:
                continue
            v = fn(key)
            if v is not None:
                rec.mark(self.t, name, v)

    def advance_models(self, t: float, exclude: Node | None = None) -> None:
        """Advance every node except ``exclude`` up to time t (used while a
        native DUT blocks inside firmware code and calls back)."""
        while self.t + self.tick <= t + 1e-9:
            self.t = round(self.t + self.tick, 9)
            self._poll_hardware()
            for n in list(self.nodes.values()):
                if n.enabled and n is not exclude:
                    n.step(self.t, self.tick)

    def _update_load(self) -> None:
        for info in self.buses.values():
            span = self.t - info.last_load_t
            if span >= 0.25:
                info.load_pct = 100.0 * info.load_bits / (info.bitrate * span)
                info.load_bits = 0.0
                info.last_load_t = self.t

    def run_for(self, seconds: float) -> None:
        self.step(max(1, int(round(seconds / self.tick))))

    def run_until(self, predicate: Callable[[], bool], timeout: float, check_every: float = 0.01) -> bool:
        """Run until predicate() is true. Returns False on timeout."""
        end = self.t + timeout
        every = max(1, int(round(check_every / self.tick)))
        while self.t < end - 1e-9:
            self.step(every)
            if predicate():
                return True
        return predicate()

    def reset(self, reason: str = "after reset") -> None:
        with self.lock:
            self.t = 0.0
            self.trace.clear()
            for info in self.buses.values():
                info.frames = 0
                info.ids.clear()
                info.load_bits = 0.0
                info.load_pct = 0.0
                info.last_load_t = 0.0
            for n in self.nodes.values():
                n.reset()
            if self.recorder is not None:
                self.recorder.new_run(reason, self.run_meta(), self._console_totals())
            self.log_event("bench reset")

    # ---------------------------------------------------------------- real-time thread
    def start(self, speed: float | None = None) -> None:
        if speed is not None:
            self.speed = speed
        if self._thread and self._thread.is_alive():
            self._running.set()
            return
        self._stop.clear()
        self._running.set()
        self._thread = threading.Thread(target=self._loop, name="xilbench", daemon=True)
        self._thread.start()

    def pause(self) -> None:
        self._running.clear()

    @property
    def running(self) -> bool:
        return self._running.is_set()

    def stop(self) -> None:
        self._stop.set()
        self._running.set()
        if self._thread:
            self._thread.join(timeout=2)
        for info in self.buses.values():
            if info.channel is not None:
                info.channel.close()
        for be in self.io_backends:
            be.close()

    def close(self) -> None:
        """Stop the thread, release hardware channels and node resources (firmware DLLs)."""
        self.stop()
        if self.recorder is not None:
            self.recorder.close()
        for n in self.nodes.values():
            fn = getattr(n, "close", None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass

    def _loop(self) -> None:
        wall0 = time.perf_counter()
        sim0 = self.t
        busy = 0.0
        last_report = wall0
        while not self._stop.is_set():
            if not self._running.is_set():
                self._running.wait(0.1)
                wall0 = time.perf_counter()
                sim0 = self.t
                continue
            speed = 1.0 if self.realtime_required else self.speed
            t_start = time.perf_counter()
            self.step(1 if speed > 0 else 20)
            busy += time.perf_counter() - t_start
            now = time.perf_counter()
            if now - last_report > 1.0:
                self.wall_load = busy / (now - last_report)
                busy = 0.0
                last_report = now
            if speed > 0:
                target = wall0 + (self.t - sim0) / speed
                delay = target - time.perf_counter()
                if delay > 0.0005:
                    time.sleep(delay)
                elif delay < -0.5:  # fell behind (debugger, heavy load): resync
                    wall0 = time.perf_counter()
                    sim0 = self.t

    # ---------------------------------------------------------------- signal access
    def signals(self) -> dict[str, Any]:
        out: dict[str, Any] = {"t": self.t}
        for n in self.nodes.values():
            for k, prm in n.params.items():  # parameters are observable too (set points, faults)
                if prm.kind != "action" and isinstance(prm.value, (int, float, str, bool)):
                    out[f"{n.name}.{k}"] = prm.value
            for k, v in n.signals().items():
                out[f"{n.name}.{k}"] = v
        for k, v in self.io.items():
            out[f"io.{k}"] = v
        for b in self.buses.values():
            out[f"bus.{b.name}.load_pct"] = round(b.load_pct, 1)
            out[f"bus.{b.name}.frames"] = b.frames
        return out

    def get(self, path: str) -> Any:
        """Read a signal by path, e.g. ``dut.bms.state`` or ``pack.cell_v_max``."""
        with self.lock:
            node_name, _, key = path.partition(".")
            if node_name == "io":
                return self.io.get(key)
            if node_name in self.nodes:
                sig = self.nodes[node_name].signals()
                if key in sig:
                    return sig[key]
                if key in self.nodes[node_name].params:
                    return self.nodes[node_name].p(key)
            raise KeyError(path)

    def set(self, path: str, value: Any) -> Any:
        """Set a node parameter by path ``node.param``."""
        with self.lock:
            node_name, _, key = path.partition(".")
            self.log_input({"kind": "set", "path": path, "value": value})
            res = self.nodes[node_name].set_param(key, value)
            self.log_event(f"set {path} = {value}")
            prm = self.nodes[node_name].params.get(key)
            if self.recorder is not None and prm is not None and prm.kind != "action":
                self.recorder.mark(self.t, path, prm.value)
            return res

    def write_console(self, node: str, text: str) -> None:
        """Send a console command to a node (logged as input by the node)."""
        with self.lock:
            self.nodes[node].write_console(text)

    def params_meta(self) -> dict[str, list[dict]]:
        return {n.name: [p.meta() for p in n.params.values()] for n in self.nodes.values()}

    def bus_table(self) -> list[dict]:
        rows = []
        for b in self.buses.values():
            for cid, (cnt, last, per) in sorted(b.ids.items()):
                rows.append({"bus": b.name, "id": cid, "count": cnt, "last": round(last, 3),
                             "period_ms": round(per * 1000, 1)})
        return rows

    def frames_since(self, seq_after: int, limit: int = 300) -> tuple[int, list[CanFrame]]:
        with self.lock:
            seq = self._trace_seq
            n_new = min(seq - seq_after, len(self.trace), limit)
            frames = list(self.trace)[-n_new:] if n_new > 0 else []
            return seq, frames

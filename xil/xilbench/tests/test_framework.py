"""Unit tests of the generic xilbench framework (no firmware, no hardware)."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from xilbench.backends import open_channel  # noqa: E402
from xilbench.backends.slcan import decode, encode  # noqa: E402
from xilbench.bench import Bench  # noqa: E402
from xilbench.can import CanFrame  # noqa: E402
from xilbench.node import Node, Periodic  # noqa: E402
from xilbench.scenario import ScenarioPlayer, eval_condition  # noqa: E402
from xilbench.testing.fake_gvret import FakeGvretServer  # noqa: E402


class Echo(Node):
    buses = ("a",)

    def __init__(self, name="echo"):
        super().__init__(name)
        self.seen = []
        self.add_param("gain", 1.0, min=0, max=10)
        self.add_param("mode", 0, kind="enum", options={"off": 0, "on": 1})

    def on_frame(self, f):
        self.seen.append(f)
        if f.id == 0x100:
            self.send("a", 0x101, f.data)

    def signals(self):
        return {"count": len(self.seen)}


class Pinger(Node):
    buses = ("a",)

    def __init__(self):
        super().__init__("pinger")
        self.cyc = Periodic(0.010)
        self.rx = []

    def step(self, t, dt):
        if self.cyc.due(t):
            self.send("a", 0x100, b"\x01\x02")

    def on_frame(self, f):
        self.rx.append(f)


def make():
    b = Bench()
    b.add_bus("a")
    e = b.add_node(Echo())
    p = b.add_node(Pinger())
    return b, e, p


def test_routing_and_periodic():
    b, e, p = make()
    b.run_for(0.1)
    assert len([f for f in e.seen if f.id == 0x100]) == 11  # t = 1 ms, 10 ms ... 100 ms
    assert len(p.rx) == 11 and p.rx[0].id == 0x101
    assert all(f.src == "pinger" for f in e.seen)
    assert b.get("echo.count") == 11


def test_params_coercion_and_limits():
    b, e, _ = make()
    assert b.set("echo.gain", "20") == 10.0
    assert b.set("echo.mode", "on") == 1
    with pytest.raises(ValueError):
        b.set("echo.mode", "maybe")


def test_scenario_waits_and_sets():
    b, e, _ = make()
    sc = b.add_node(ScenarioPlayer())
    sc.play([{"at": 0.0, "set": "echo.gain", "value": 2},
             {"after": 0.01, "wait_until": "echo.count >= 5", "timeout": 1},
             {"after": 0.0, "set": "echo.gain", "value": 3}])
    b.run_for(0.2)
    assert sc.status == "done"
    assert b.get("echo.gain") == 3.0
    assert eval_condition(b, "echo.count > 3 and echo.gain == 3")


def test_scenario_timeout_fails():
    b, e, _ = make()
    sc = b.add_node(ScenarioPlayer())
    sc.play([{"at": 0, "wait_until": "echo.count > 1000", "timeout": 0.05}])
    b.run_for(0.2)
    assert sc.status == "failed"


@pytest.mark.parametrize("frame", [
    CanFrame(0x123, b"\x01\x02\x03"), CanFrame(0x1ABCDEF0, b"", ext=True), CanFrame(0x7FF, bytes(8)),
    CanFrame(0x10, bytes(range(12)), fd=True), CanFrame(0x55, b"", rtr=True),
])
def test_slcan_roundtrip(frame):
    d = decode(encode(frame))
    assert d.id == frame.id and d.ext == frame.ext and d.rtr == frame.rtr
    assert d.data[:len(frame.data)] == frame.data


def test_bus_load_accounting():
    b, _, _ = make()
    b.run_for(1.0)
    assert 0.0 < b.buses["a"].load_pct < 5.0
    assert any(r["id"] == 0x100 and abs(r["period_ms"] - 10.0) < 0.5 for r in b.bus_table())


def test_gvret_tcp_channel_roundtrip():
    """HIL path without hardware: bench <-> GVRET over TCP <-> fake device."""
    srv = FakeGvretServer()
    try:
        b = Bench()
        b.add_bus("a", channel=open_channel(f"gvret-tcp:127.0.0.1:{srv.port}#1"))
        e = b.add_node(Echo())
        p = b.add_node(Pinger())
        p.enabled = False
        b.start()
        time.sleep(0.3)
        srv.inject(1, CanFrame(0x100, b"\xAA"))
        srv.inject(0, CanFrame(0x100, b"\xBB"))  # other bus: must not arrive
        deadline = time.time() + 2.0
        while time.time() < deadline and not srv.frames(1, 0x101):
            time.sleep(0.02)
        b.stop()
        assert [f.data for f in e.seen if f.id == 0x100] == [b"\xAA"]
        echoed = srv.frames(1, 0x101)
        assert echoed and echoed[0].data == b"\xAA"
        assert b.realtime_required
    finally:
        srv.close()

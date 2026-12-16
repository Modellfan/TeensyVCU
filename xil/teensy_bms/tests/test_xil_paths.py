"""Bench configurations beyond pure SIL (XIL-REQ-003/-004/-006) - no hardware needed:
an in-process GVRET TCP device plays the external ECU."""

from __future__ import annotations

import time

import pytest

from teensy_bms.bench_setup import create_bench
from teensy_bms.protocol import BMS_MSG_VOLTAGE, check_bms_frame, encode_vcu_command
from xilbench.can import CanFrame
from xilbench.testing.fake_gvret import FakeGvretServer

from .conftest import CM_CLOSED


def test_tc_xil_01_simulated_bms_against_external_vcu():
    """TC-XIL-01: firmware on the PC, VCU bus mapped to a GVRET device (role: ZombieVerter).
    The external VCU requests HV; the simulated BMS closes and reports on the real bus."""
    srv = FakeGvretServer()
    bench = create_bench("sil", buses={"vcu": {"channel": f"gvret-tcp:127.0.0.1:{srv.port}#0"}},
                         models={"vcu": False})
    try:
        assert bench.realtime_required
        bench.start()
        ctr = 0
        t_end = time.time() + 7.0
        closed = False
        while time.time() < t_end:
            srv.inject(0, CanFrame(0x437, encode_vcu_command(1, False, True, ctr)))
            ctr = (ctr + 1) & 0x0F
            time.sleep(0.1)
            if bench.get("dut.contactor.state") == CM_CLOSED:
                closed = True
                break
        bench.pause()
        assert closed, f"contactor state {bench.get('dut.contactor.state')}"
        rx = srv.frames(0, BMS_MSG_VOLTAGE)
        assert len(rx) > 10 and all(check_bms_frame(f.data) for f in rx)
        assert not srv.frames(0, 0x080)  # battery polls stay on the (virtual) battery bus
    finally:
        bench.stop()
        bench.nodes["dut"].fw.close()
        srv.close()


def test_tc_xil_02_web_api_smoke():
    """TC-XIL-02: the dashboard API serves layout, signals, parameter changes and console input."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from teensy_bms.web.layout import build_layout
    from xilbench.web.server import create_app

    bench = create_bench("sil", bench={"speed": 0})
    try:
        bench.run_for(1.0)
        client = TestClient(create_app(bench, build_layout()))
        meta = client.get("/api/meta").json()
        assert {t["title"] for t in meta["layout"]["tabs"]} >= {"Overview", "Battery", "CAN"}
        assert "vcu" in meta["params"]
        assert client.post("/api/set", json={"path": "vcu.close_contactors", "value": True}).json()["ok"]
        assert client.post("/api/set", json={"path": "vcu.nope", "value": 1}).status_code == 400
        assert client.post("/api/console", json={"node": "dut", "text": "h"}).json()["ok"]
        client.post("/api/sim", json={"cmd": "step", "seconds": 0.2})
        sig = client.get("/api/signals").json()
        assert "dut.bms.state" in sig and "pack.m0.c0.v" in sig
        assert "Available commands" in bench.nodes["dut"].console.text()
        with client.websocket_connect("/ws") as ws:
            msg = ws.receive_json()
            assert "signals" in msg and "frames" in msg
        assert client.get("/").status_code == 200
    finally:
        bench.nodes["dut"].fw.close()


def test_tc_xil_03_multi_ecu_on_virtual_bus():
    """TC-XIL-03: simulated BMS and a separate VCU process share the virtual bus vcan:<name>
    (stand-in for SocketCAN/vcan): the VCU process requests HV, the BMS closes and its
    frames reach the other process."""
    import subprocess
    import sys
    import uuid
    from pathlib import Path

    name = f"tc{uuid.uuid4().hex[:6]}"
    tool = Path(__file__).resolve().parents[1] / "tools" / "sim_vcu.py"
    proc = subprocess.Popen([sys.executable, str(tool), "--bus", f"vcan:{name}", "--close", "--duration", "12"],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    bench = create_bench("sil", buses={"vcu": {"channel": f"vcan:{name}"}}, models={"vcu": False})
    try:
        bench.start()
        closed = False
        t_end = time.time() + 10
        while time.time() < t_end:
            if bench.get("dut.contactor.state") == CM_CLOSED:
                closed = True
                break
            time.sleep(0.2)
        time.sleep(2.5)  # the VCU process prints once per second: let it see the CLOSED state
        bench.pause()
        assert closed, f"contactor state {bench.get('dut.contactor.state')}"
        out, _ = proc.communicate(timeout=15)
        assert "contactors=CLOSED" in out, out[-500:]
    finally:
        if proc.poll() is None:
            proc.kill()
        bench.close()


def test_tc_xil_04_task_trace_matches_scheduler_periods(bench):
    """Task timing view: every firmware task is traced with name and nominal period."""
    bench.run_for(3.0)
    snap = bench.nodes["dut"].task_trace.snapshot()
    assert snap["available"]
    tasks = {t["callback"]: t for t in snap["tasks"]}
    expected = {"BMS_Task2ms": 2, "handle_battery_CAN_messages": 2, "BMS_Task10ms": 10, "task10ms": 10,
                "poll_battery_for_data": 13, "update_contactors": 20, "BMS_Task100ms": 100, "BMS_Task1000ms": 1000}
    for name, period in expected.items():
        t = tasks[name]
        assert t["interval_ms"] == period
        assert t["period_min_ms"] == pytest.approx(period) and t["period_max_ms"] == pytest.approx(period)
        assert t["late"] == 0
    # about 2.7 s of runs after the 300 ms boot delay
    assert tasks["BMS_Task2ms"]["count"] == pytest.approx(1350, abs=3)
    btf = bench.nodes["dut"].task_trace.to_btf()
    assert btf.startswith("#version 2.2.0") and ",T,BMS_Task2ms,0,start" in btf


def test_tc_xil_05_recorder_keeps_every_parameter_change(bench):
    """Recorder: all signals incl. booleans/strings; a 1 ms parameter pulse is kept exactly."""
    rec = bench.enable_recorder(period_s=0.02)
    bench.run_for(0.5)
    bench.set("hv.pos_welded", True)
    bench.run_for(0.001)
    bench.set("hv.pos_welded", False)
    bench.run_for(0.2)
    names = rec.signal_names()
    total = len(names["numeric"]) + len(names["text"])
    assert total == len([k for k in bench.signals() if k != "t"])
    d = rec.data(["hv.pos_welded"])["signals"]["hv.pos_welded"]
    assert d["v"] == [0.0, 1.0, 0.0]
    assert d["t"][2] - d["t"][1] == pytest.approx(0.001, abs=1e-6)
    assert "scenario.status" in names["text"]


def test_tc_xil_06_state_charts_match_firmware(bench):
    """Stateflow view: chart signals exist and every observed transition is in the chart model."""
    from teensy_bms.web.sl_charts import build_charts, chart_signals

    from .conftest import boot, close_hv

    charts = build_charts(bench.nodes["pack"].module_ids)
    rec = bench.enable_recorder()
    rec.fast.update(chart_signals(charts))
    sigs = bench.signals()
    for name in chart_signals(charts):
        assert name in sigs, name
    # normal cycle: boot, close, open, then a supply loss (FAULT paths)
    boot(bench)
    close_hv(bench)
    bench.set("vcu.close_contactors", False)
    bench.run_for(4.0)
    close_hv(bench)
    bench.set("hv.coil_supply", False)
    bench.run_for(0.5)

    unexpected, seen = [], 0
    for ch in charts:
        groups = {g["name"]: set(g["children"]) for g in ch.get("groups", [])}
        allowed = set()
        for t in ch["transitions"]:
            srcs = groups.get(t["from"], {t["from"]}) if isinstance(t["from"], str) else {t["from"]}
            allowed |= {(a, t["to"]) for a in srcs}
        for sig in chart_signals([ch]):
            vs = [int(round(v)) for v in rec.data([sig])["signals"][sig]["v"]]
            for a, b in zip(vs, vs[1:]):
                seen += 1
                if not ch.get("open") and (a, b) not in allowed:
                    unexpected.append(f"{ch['title']} {sig}: {a}->{b}")
    assert seen >= 15
    assert not unexpected, unexpected


def _stored_bench(store):
    from teensy_bms.web.sl_charts import build_charts, chart_signals

    b = create_bench("sil", bench={"speed": 0})
    b.enable_recorder(store=store).fast.update(chart_signals(build_charts()))
    return b


def test_tc_xil_07_run_store_keeps_signals_and_frames(tmp_path):
    """Run store: signals, every CAN frame, task runs, console and inputs are on disk, readable
    after the bench is gone, and export to ASC / BLF (python-can) and MDF4 (asammdf)."""
    import can

    from xilbench.recorder import Recorder
    from xilbench.runstore import RunStore

    from .conftest import boot

    store = RunStore(tmp_path)
    bench = _stored_bench(store)
    frames = []
    bench.trace_listeners.append(frames.append)
    try:
        boot(bench)
        bench.write_console("dut", "h")
        bench.set("vcu.close_contactors", True)
        bench.run_for(2.0)
        live = bench.recorder.values_at(bench.t)
        rid = bench.recorder.current.id
    finally:
        bench.close()
    rec = Recorder(store=RunStore(tmp_path))  # fresh process view: everything comes from disk
    runs = {r["id"]: r for r in rec.list_runs()}
    assert runs[rid]["frames"] == len(frames) and runs[rid]["reproducible"]
    back = rec.values_at(live["t"], rid)
    assert {k: v for k, v in back.items() if k in live} == {k: v for k, v in live.items() if v is not None}
    rd = rec.reader(rid)
    assert rd.frame_count() == len(frames)
    win = rd.frames(1.0, 1.1, limit=10**6)
    assert [(f.t, f.id, f.data) for f in win] == [(f.t, f.id, f.data) for f in frames if 1.0 <= f.t <= 1.1 + 1e-9]
    assert len(rd.tasks(1.0, 1.1)) > 40
    assert any("Available commands" in c["line"] for c in rec.lines("console.jsonl", None, None, rid))
    assert [i["kind"] for i in rec.inputs(rid)][-2:] == ["console", "set"]
    for fmt, reader in (("asc", can.ASCReader), ("blf", can.BLFReader)):
        assert rec.export_can(tmp_path / f"x.{fmt}", rid) == len(frames)
        assert sum(1 for _ in reader(str(tmp_path / f"x.{fmt}"))) == len(frames)
    asammdf = pytest.importorskip("asammdf")
    rec.export_mf4(tmp_path / "x.mf4", rid)
    with asammdf.MDF(str(tmp_path / "x.mf4")) as mdf:
        s = mdf.get("dut.contactor.state")
        assert int(s.samples[-1]) == int(live["dut.contactor.state"])


def test_tc_xil_08_playback_over_websocket(tmp_path):
    """Playback: a browser window gets the recorded state at the chosen time over the normal
    websocket (signals, frames, events) and the task view reads the recorded run."""
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from teensy_bms.web.layout import build_layout
    from xilbench.runstore import RunStore
    from xilbench.web.server import create_app

    bench = _stored_bench(RunStore(tmp_path))
    try:
        bench.run_for(3.0)
        rid = bench.recorder.current.id
        want = bench.recorder.values_at(1.5)
        client = TestClient(create_app(bench, build_layout()))
        assert client.post("/api/playback", json={"client": "w1", "run": rid, "t": 1.5}).json()["ok"]
        with client.websocket_connect("/ws?client=w1") as ws:
            m = ws.receive_json()
        assert m["playback"]["run"] == rid and m["playback"]["t"] == pytest.approx(1.5)
        assert m["playback"]["jump"] and m["frames"] and m["signals"]["dut.bms.state"] == want["dut.bms.state"]
        assert all(f["t"] <= 1.5 + 1e-9 for f in m["frames"])
        with client.websocket_connect("/ws?client=other") as ws:  # other windows stay live
            assert ws.receive_json()["playback"] is None
        tasks = client.get(f"/api/tasks?run={rid}&t_to=1.5&window=0.1").json()
        assert tasks["recorded"] and tasks["events"] and max(e[1] for e in tasks["events"]) <= 1.5
        assert client.get(f"/api/record/export?fmt=blf&run={rid}").status_code == 200
        client.post("/api/playback", json={"client": "w1", "stop": True})
        with client.websocket_connect("/ws?client=w1") as ws:
            assert ws.receive_json()["playback"] is None
    finally:
        bench.close()


def test_tc_xil_09_rerun_reproduces_and_continues(tmp_path):
    """Re-run from a time: a fresh bench with the run's start state and recorded inputs reaches
    the same state (every recorded signal identical up to the branch time), also for a run
    that started with a reset (EEPROM and parameters kept), and continues from there."""
    from xilbench.rerun import compare, rerun
    from xilbench.runstore import RunStore

    from .conftest import close_hv

    store = RunStore(tmp_path)
    bench = _stored_bench(store)
    try:
        bench.run_for(1.0)
        bench.set("vcu.vehicle_state", 1)
        bench.run_for(2.0)
        bench.set("pack.soc_init", 40.0)  # kept over the reset: part of the start state
        bench.reset()
        bench.set("vcu.vehicle_state", 1)
        bench.run_for(1.0)
        bench.write_console("dut", "h")
        close_hv(bench)
        bench.run_for(1.0)
        rec, rid = bench.recorder, bench.recorder.current.id
        t_branch = round(bench.t - 0.8, 3)
        meta = rec.meta(rid)
        assert meta["reason"] == "after reset" and meta["start_state"]["persist"]["dut"]["eeprom"]

        def make():
            return _stored_bench(store)

        new = rerun(make, meta, rec.inputs(rid), t_branch)
        try:
            assert new.t == pytest.approx(t_branch)
            cmp_ = compare(rec, rid, new.recorder, new.recorder.current.id, t_branch)
            assert cmp_["ok"], cmp_
            assert cmp_["signals"] > 700
            assert new.get("dut.contactor.state") == rec.values_at(t_branch, rid)["dut.contactor.state"]
            new.set("vcu.close_contactors", False)  # continue differently from the branch point
            new.run_for(4.0)
            assert new.get("dut.contactor.state") == 1  # OPEN
        finally:
            new.close()
    finally:
        bench.close()

"""Web frontend for a running bench (FastAPI + WebSocket).

The page is generic; what it shows comes from a project *layout* (JSON):
tabs with panels of type schematic, kv, chart, heatmap, trace, console,
params and events. See xilbench/web/README.md for the layout format.
"""

from __future__ import annotations

import asyncio
import json
import math
import tempfile
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .testrunner import BenchContext, TestConfig, TestRunner, replay

STATIC = Path(__file__).resolve().parent / "static"


def _clean(v: Any) -> Any:
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            return None
        return round(v, 5)
    return v


class SetReq(BaseModel):
    path: str
    value: Any = None


class SimReq(BaseModel):
    cmd: str
    speed: float | None = None
    seconds: float | None = None


class ConsoleReq(BaseModel):
    node: str = "dut"
    text: str


class TestRunReq(BaseModel):
    nodeids: list[str] | None = None


class ReplayReq(BaseModel):
    nodeid: str
    speed: float = 1.0


class PlaybackReq(BaseModel):
    client: str
    run: int | None = None
    t: float | None = None
    playing: bool | None = None
    speed: float | None = None
    stop: bool = False


class BranchReq(BaseModel):
    run: int
    t: float


def create_app(bench, layout: dict, assets_dir: str | Path | None = None, rate_hz: float = 5.0,
               tests: TestConfig | None = None) -> FastAPI:
    """``bench`` is a Bench or a BenchContext (needed for test replays)."""
    ctx = bench if isinstance(bench, BenchContext) else BenchContext(bench)
    runner = TestRunner(tests) if tests else None
    app = FastAPI(title=f"xilbench - {ctx.bench.name}")
    app.state.ctx = ctx
    app.state.runner = runner
    playback: dict[str, dict] = {}  # browser window id -> {"run", "t", "playing", "speed", "jump", "sent_t"}
    app.state.playback = playback
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    if assets_dir:
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/simulink")
    def simulink():
        """Second UI in the style of Simulink (model canvas, scopes, test manager, data inspector)."""
        return FileResponse(STATIC / "sl" / "index.html")

    @app.get("/api/nodes/{name}/info")
    def node_info(name: str):
        node = ctx.bench.nodes.get(name)
        fn = getattr(node, "info", None)
        if node is None or not callable(fn):
            return JSONResponse({"ok": False, "error": "no info"}, status_code=404)
        with ctx.bench.lock:
            return fn()

    @app.get("/api/meta")
    def meta():
        bench = ctx.bench
        with bench.lock:
            return {
                "name": bench.name, "layout": layout, "params": bench.params_meta(),
                "buses": {b.name: {"bitrate": b.bitrate, "hardware": b.channel.name if b.channel else "virtual"}
                          for b in bench.buses.values()},
                "realtime_required": bench.realtime_required, "bench_id": ctx.bench_id,
                "tests": runner is not None, "replay_available": bool(tests and tests.replay_fixtures),
                "recorder": bench.recorder is not None and {"period_s": bench.recorder.period,
                                                            "stored": bench.recorder.store is not None,
                                                            "rerun": ctx.same_factory is not None},
                "task_nodes": [n.name for n in bench.nodes.values() if getattr(n, "task_trace", None) is not None],
            }

    @app.get("/api/signals")
    def signals():
        bench = ctx.bench
        with bench.lock:
            return {k: _clean(v) for k, v in bench.signals().items()}

    @app.get("/api/bus_table")
    def bus_table():
        return ctx.bench.bus_table()

    @app.post("/api/set")
    def set_param(req: SetReq):
        try:
            return {"ok": True, "value": ctx.bench.set(req.path, req.value)}
        except Exception as exc:  # report to UI
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

    @app.post("/api/sim")
    def sim(req: SimReq):
        bench = ctx.bench
        if ctx.replay and ctx.replay.get("status") == "running" and req.cmd in ("start", "step", "reset"):
            return JSONResponse({"ok": False, "error": "a test replay is running"}, status_code=409)
        if req.speed is not None:
            bench.speed = req.speed
        if req.cmd == "start":
            bench.start()
        elif req.cmd == "pause":
            bench.pause()
        elif req.cmd == "step":
            bench.run_for(req.seconds or 0.1)
        elif req.cmd == "reset":
            was = bench.running
            bench.pause()
            bench.reset()
            if was:
                bench.start()
        return {"running": bench.running, "speed": bench.speed, "t": bench.t}

    @app.post("/api/console")
    def console(req: ConsoleReq):
        bench = ctx.bench
        node = bench.nodes.get(req.node)
        if node is None or not hasattr(node, "write_console"):
            return JSONResponse({"ok": False, "error": "no console"}, status_code=400)
        bench.write_console(req.node, req.text)
        return {"ok": True}

    def _playback_msg(pb: dict, bench) -> dict:
        """One websocket message built from the recording at the playback time."""
        rec = bench.recorder
        runs = {r["id"]: r for r in rec.list_runs()}
        info = runs.get(pb["run"]) or {}
        t_first, t_last = info.get("t_first") or 0.0, info.get("t_last") or 0.0
        now = time.perf_counter()
        if pb.get("playing"):
            pb["t"] += (now - pb.get("wall", now)) * pb.get("speed", 1.0)
            if pb["t"] >= t_last and not (info.get("current") and bench.running):
                pb["playing"] = False  # end of a finished run
        pb["wall"] = now
        t = max(t_first, min(pb["t"], t_last))
        pb["t"] = t
        prev = pb.get("sent_t")
        jump = pb.pop("jump", False) or prev is None or t < prev or t - prev > 5.0
        sig = {k: _clean(v) for k, v in rec.values_at(t, pb["run"]).items()}
        if jump:
            frames = rec.frames(t - 2.0, t, pb["run"], limit=300)
            events = rec.lines("events.jsonl", None, t, pb["run"])[-80:]
            con = rec.lines("console.jsonl", None, t, pb["run"])[-400:]
        else:
            frames = rec.frames(prev + 1e-9, t, pb["run"], limit=400)
            events = rec.lines("events.jsonl", prev, t, pb["run"])
            con = rec.lines("console.jsonl", prev, t, pb["run"])
        consoles: dict[str, list[str]] = {}
        for c in con:
            consoles.setdefault(c["node"], []).append(c["line"])
        pb["sent_t"] = t
        return {"signals": sig, "frames": [f.to_dict() for f in frames], "events": events, "console": consoles,
                "t": t, "running": bench.running,
                "playback": {"run": pb["run"], "t": t, "playing": bool(pb.get("playing")), "speed": pb.get("speed", 1.0),
                             "jump": jump, "t_first": t_first, "t_last": t_last, "name": info.get("name", ""),
                             "current": bool(info.get("current")), "reproducible": info.get("reproducible", False)}}

    @app.post("/api/playback")
    def set_playback(req: PlaybackReq):
        """Per browser window: show a recorded run at a time instead of the live bench."""
        if req.stop:
            playback.pop(req.client, None)
            return {"ok": True, "playback": None}
        rec = _rec()
        pb = playback.get(req.client)
        if pb is None:
            pb = playback[req.client] = {"run": rec.current.id, "t": ctx.bench.t, "playing": False, "speed": 1.0,
                                         "jump": True}
        if req.run is not None and req.run != pb["run"]:
            pb.update(run=req.run, t=0.0, jump=True)
        if req.t is not None:
            pb.update(t=req.t, jump=True)
        if req.speed is not None:
            pb["speed"] = max(0.01, min(req.speed, 100.0))
        if req.playing is not None:
            pb["playing"] = req.playing
            pb["wall"] = time.perf_counter()
        return {"ok": True, "playback": {k: pb[k] for k in ("run", "t", "playing", "speed")}}

    @app.post("/api/record/branch")
    def record_branch(req: BranchReq):
        """Re-run a recorded run up to t, then continue live from there (xilbench.rerun)."""
        from ..rerun import start_branch

        try:
            start_branch(ctx, req.run, req.t)
        except RuntimeError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=409)
        return {"ok": True, "branch": ctx.branch}

    @app.get("/api/record/branch")
    def record_branch_state():
        return ctx.branch or {}

    @app.websocket("/ws")
    async def ws(sock: WebSocket, client: str = ""):
        await sock.accept()
        bench = None
        bench_id = -1
        try:
            while True:
                if ctx.bench_id != bench_id:  # bench swapped (replay): restart all cursors
                    bench, bench_id = ctx.bench, ctx.bench_id
                    seq, _ = bench.frames_since(10**12)
                    ev_seen = max(0, len(bench.events) - 50)
                    console_seen: dict[str, int] = {}
                pb = playback.get(client) if client else None
                if pb is not None and bench.recorder is not None:
                    try:
                        msg = _playback_msg(pb, bench)
                    except Exception as exc:  # noqa: BLE001 - e.g. run deleted: back to live
                        playback.pop(client, None)
                        msg = {"signals": {}, "frames": [], "console": {}, "t": bench.t, "running": bench.running,
                               "events": [{"t": 0, "level": "error", "text": f"playback stopped: {exc}"}], "playback": None}
                    msg.update(speed=bench.speed, load=0.0, bench_id=bench_id, replay=ctx.replay, branch=ctx.branch,
                               tests_version=runner.version if runner else None,
                               tests_running=bool(runner and runner.running))
                    await sock.send_text(json.dumps(msg))
                    seq, _ = bench.frames_since(10**12)  # when back to live: continue from now
                    ev_seen = len(bench.events)
                    await asyncio.sleep(1.0 / rate_hz)
                    continue
                with bench.lock:
                    sig = {k: _clean(v) for k, v in bench.signals().items()}
                    seq, frames = bench.frames_since(seq, limit=400)
                    events = list(bench.events)[ev_seen:] if len(bench.events) >= ev_seen else list(bench.events)
                    ev_seen = len(bench.events)
                    consoles = {}
                    for name, n in bench.nodes.items():
                        con = getattr(n, "console", None)
                        if con is None or not hasattr(con, "since"):
                            continue
                        seen = console_seen.get(name, max(0, con.total - 300))
                        console_seen[name], lines = con.since(seen)
                        if lines:
                            consoles[name] = lines
                    msg = {
                        "t": bench.t, "running": bench.running, "speed": bench.speed, "load": round(bench.wall_load, 3),
                        "signals": sig, "frames": [f.to_dict() for f in frames], "events": events,
                        "console": consoles, "bench_id": bench_id, "replay": ctx.replay, "branch": ctx.branch,
                        "playback": None,
                        "tests_version": runner.version if runner else None,
                        "tests_running": bool(runner and runner.running),
                    }
                await sock.send_text(json.dumps(msg))
                await asyncio.sleep(1.0 / rate_hz)
        except (WebSocketDisconnect, RuntimeError):
            return

    # ---------------------------------------------------------------- recording (all signals, on change)
    def _rec():
        rec = ctx.bench.recorder
        if rec is None:
            raise HTTPException(404, "recorder not enabled (Bench.enable_recorder)")
        return rec

    @app.get("/api/record/runs")
    def record_runs():
        return _rec().list_runs()

    @app.get("/api/record/signals")
    def record_signals(run: int | None = None):
        return _rec().signal_names(run)

    @app.get("/api/record/data")
    def record_data(sigs: str, run: int | None = None, t0: float | None = None, t1: float | None = None,
                    max_points: int = 4000):
        return _rec().data([s for s in sigs.split(",") if s], run, t0, t1, max_points)

    @app.get("/api/record/grid")
    def record_grid(sigs: str = "", run: int | None = None, n: int = 1500, prefix: str | None = None,
                    t0: float | None = None, t1: float | None = None):
        return _rec().grid([s for s in sigs.split(",") if s], run, n, prefix, t0, t1)

    @app.get("/api/record.csv")
    def record_csv(run: int | None = None, sigs: str | None = None):
        names = [s for s in sigs.split(",") if s] if sigs else None
        text = _rec().to_csv(run, names)
        return Response(text, media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="record_run{run or "current"}.csv"'})

    @app.get("/api/record/meta")
    def record_meta(run: int | None = None):
        return _rec().meta(run)

    @app.get("/api/record/frames")
    def record_frames(t0: float, t1: float, run: int | None = None, limit: int = 2000):
        return [f.to_dict() for f in _rec().frames(t0, t1, run, limit=min(limit, 100000))]

    @app.get("/api/record/export")
    def record_export(fmt: str, run: int | None = None):
        """Download a run: asc / blf (all CAN frames, python-can), mf4 (signals, asammdf), csv."""
        rec = _rec()
        rid = run if run is not None else rec.current.id
        fmt = fmt.lower()
        if fmt == "csv":
            return record_csv(rid)
        if fmt not in ("asc", "blf", "mf4"):
            raise HTTPException(400, "fmt must be csv, asc, blf or mf4")
        tmp = Path(tempfile.mkdtemp(prefix="xil_export_")) / f"run{rid}.{fmt}"
        try:
            if fmt == "mf4":
                rec.export_mf4(tmp, rid)
            else:
                rec.export_can(tmp, rid)
        except ImportError as exc:
            raise HTTPException(501, f"missing package: {exc.name} (pip install asammdf)") from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, str(exc)) from exc
        return FileResponse(tmp, filename=tmp.name, media_type="application/octet-stream")

    # ---------------------------------------------------------------- task timing
    def _trace(node: str | None):
        bench = ctx.bench
        names = [n for n, o in bench.nodes.items() if getattr(o, "task_trace", None) is not None]
        name = node if node in names else (names[0] if names else None)
        return (name, bench.nodes[name].task_trace) if name else (None, None)

    @app.get("/api/tasks")
    def tasks(node: str | None = None, window: float = 0.1, t_to: float | None = None, run: int | None = None):
        """Task runs in the last *window* seconds (or ending at *t_to*) plus statistics.
        With *run*: read from the recorded run (playback)."""
        rec = ctx.bench.recorder
        if run is not None and rec is not None and rec.store is not None:
            window = min(max(window, 0.0005), 5.0)
            end = t_to if t_to is not None else 0.0
            name = _trace(node)[0] or node
            snap = rec.task_snapshot(end - window, end, run, name)
            snap.update(node=name, window=window, t_bench=end, recorded=True)
            return snap
        with ctx.bench.lock:
            name, tr = _trace(node)
            if tr is None:
                return {"available": False, "node": None, "tasks": [], "events": []}
            window = min(max(window, 0.0005), 5.0)
            end = t_to if t_to is not None else tr.t_last
            snap = tr.snapshot(end - window, end)
            snap["node"] = name
            snap["window"] = window
            snap["t_bench"] = ctx.bench.t
            return snap

    @app.post("/api/tasks/reset")
    def tasks_reset(node: str | None = None):
        with ctx.bench.lock:
            _, tr = _trace(node)
            if tr is not None:
                tr.reset()
        return {"ok": True}

    @app.get("/api/tasks/btf")
    def tasks_btf(node: str | None = None, scale: float = 1.0):
        with ctx.bench.lock:
            name, tr = _trace(node)
            text = tr.to_btf(cet_scale=scale) if tr is not None else ""
        return Response(text, media_type="text/csv",
                        headers={"Content-Disposition": f'attachment; filename="{name or "trace"}_tasks.btf"'})

    # ---------------------------------------------------------------- tests
    @app.get("/api/tests")
    def tests_state():
        if runner is None:
            return {"available": False}
        st = runner.state()
        st["available"] = True
        st["replay"] = ctx.replay
        st["replay_available"] = bool(tests.replay_fixtures)
        return st

    @app.post("/api/tests/collect")
    def tests_collect():
        if runner is None:
            return JSONResponse({"ok": False, "error": "no test configuration"}, status_code=400)
        try:
            runner.collect()
            return {"ok": True}
        except RuntimeError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=409)

    @app.post("/api/tests/run")
    def tests_run(req: TestRunReq):
        if runner is None:
            return JSONResponse({"ok": False, "error": "no test configuration"}, status_code=400)
        try:
            runner.run(req.nodeids)
            return {"ok": True}
        except RuntimeError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=409)

    @app.post("/api/tests/stop")
    def tests_stop():
        if runner:
            runner.stop()
        return {"ok": True}

    @app.get("/api/tests/report")
    def tests_report():
        if runner is None or runner.report_path is None or not runner.report_path.exists():
            return JSONResponse({"ok": False, "error": "no report yet"}, status_code=404)
        return FileResponse(runner.report_path, media_type="text/html")

    @app.post("/api/tests/replay")
    def tests_replay(req: ReplayReq):
        if runner is None or not tests.replay_fixtures:
            return JSONResponse({"ok": False, "error": "replay not configured"}, status_code=400)
        item = runner.items.get(req.nodeid)
        if item is None or not item.get("replayable"):
            return JSONResponse({"ok": False, "error": "this test cannot be replayed"}, status_code=400)
        try:
            replay(ctx, tests, item, speed=max(0.05, req.speed))
        except RuntimeError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=409)
        return {"ok": True}

    return app


def serve(bench, layout: dict, assets_dir=None, host: str = "127.0.0.1", port: int = 8050, start: bool = True,
          tests: TestConfig | None = None) -> None:
    import uvicorn

    ctx = bench if isinstance(bench, BenchContext) else BenchContext(bench)
    if start:
        ctx.bench.start()
    app = create_app(ctx, layout, assets_dir, tests=tests)
    if tests is not None:
        app.state.runner.collect()  # list the tests right away
    uvicorn.run(app, host=host, port=port, log_level="warning")

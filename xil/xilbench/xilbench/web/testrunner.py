"""Run a project's pytest suite from the web UI and replay single tests live.

* :class:`TestRunner` starts pytest in a subprocess with the
  ``xilbench.testing.pytest_events`` plugin and follows its JSON event file.
* :class:`BenchContext` holds the bench shown in the UI and can swap it for a
  fresh one (needed for replays).
* :func:`replay` runs one test function in-process against a fresh live bench,
  paced to real time (or a chosen speed) so the dashboard shows what happens.
"""

from __future__ import annotations

import html
import importlib
import inspect
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

TC_DOC = re.compile(r"\b(TC-[A-Z]+-\d+[a-z]?)\b")
TC_FUNC = re.compile(r"^test_tc_([a-z]+)_(\d+)")
BUG = re.compile(r"\b(BUG-\d+)\b")


def tc_id(item: dict) -> str:
    m = TC_DOC.search(item.get("doc", ""))
    if m:
        return m.group(1)
    m = TC_FUNC.match(item.get("func", ""))
    return f"TC-{m.group(1).upper()}-{m.group(2)}" if m else ""


@dataclass
class TestConfig:
    cwd: str  # working dir for pytest (node ids are relative to it)
    paths: list[str]  # test paths relative to cwd
    pythonpath: list[str] = field(default_factory=list)
    group_of: Callable[[dict], str] | None = None  # item -> group label
    group_order: list[str] = field(default_factory=list)
    report_dir: str | None = None
    title: str = "Test report"
    replay_fixtures: dict[str, Callable] = field(default_factory=dict)  # name -> f(ctx) -> value


class BenchContext:
    """The bench currently shown in the UI; replays swap it for a fresh one."""

    def __init__(self, bench, factory: Callable[..., Any] | None = None,
                 same_factory: Callable[[], Any] | None = None):
        """*factory*: fresh pure-SIL bench for test replays; *same_factory*: fresh bench with the
        same configuration as the live one (re-run of a recorded run, see xilbench.rerun)."""
        self.bench = bench
        self.factory = factory
        self.same_factory = same_factory
        self.bench_id = 1
        self.replay: dict | None = None  # {"nodeid", "speed", "status", "message"}
        self.branch: dict | None = None  # {"run", "t", "status", "progress", "message", "compare"}
        self.lock = threading.RLock()

    def swap(self, new) -> None:
        """Show *new* instead of the current bench (the old one is closed)."""
        with self.lock:
            old = self.bench
            old.pause()
            self.bench = new
            self.bench_id += 1
        try:
            old.close()
        except Exception:
            pass

    def new_bench(self, **overrides):
        if self.factory is None:
            raise RuntimeError("no bench factory configured")
        with self.lock:
            old = self.bench
            old.pause()
            new = self.factory(**overrides)
            if self.replay:
                new.pace = self.replay.get("speed", 1.0)
            self.bench = new
            self.bench_id += 1
        try:
            old.close()
        except Exception:
            pass
        return new


class TestRunner:
    def __init__(self, cfg: TestConfig):
        self.cfg = cfg
        self.items: dict[str, dict] = {}
        self.order: list[str] = []
        self.version = 0
        self.running = False
        self.mode = ""  # "collect" | "run"
        self.proc: subprocess.Popen | None = None
        self.started = 0.0
        self.finished = 0.0
        self.current = ""
        self.exitstatus: int | None = None
        self.output_tail: list[str] = []
        self.report_path: Path | None = None
        self.run_selection: list[str] = []
        self.version_run = 0
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- state
    def _bump(self) -> None:
        self.version += 1

    def state(self) -> dict:
        with self._lock:
            items = [self.items[n] for n in self.order]
            counts: dict[str, int] = {}
            for it in items:
                counts[it.get("status") or "not run"] = counts.get(it.get("status") or "not run", 0) + 1
            sel = self.run_selection or self.order
            done = sum(1 for n in sel if self.items.get(n, {}).get("run_id") == self.version_run)
            return {
                "version": self.version, "running": self.running, "mode": self.mode, "current": self.current,
                "started": self.started, "finished": self.finished, "exitstatus": self.exitstatus,
                "progress": {"done": done, "total": len(sel)} if self.mode == "run" else None,
                "counts": counts, "items": items, "groups": self._group_list(items),
                "report": bool(self.report_path and self.report_path.exists()),
                "output_tail": self.output_tail[-40:],
            }

    def _group_list(self, items: list[dict]) -> list[str]:
        seen = []
        for g in self.cfg.group_order:
            if any(it["group"] == g for it in items):
                seen.append(g)
        for it in items:
            if it["group"] not in seen:
                seen.append(it["group"])
        return seen

    # ---------------------------------------------------------------- control
    def collect(self) -> None:
        self._start(["--collect-only", "-q"], mode="collect")

    def run(self, nodeids: list[str] | None = None) -> None:
        self.run_selection = list(nodeids or [])
        self.version_run += 1
        for n in (self.run_selection or self.order):
            if n in self.items:
                self.items[n].update(status="queued", message="", longrepr="", duration=None)
        self._start(list(nodeids or []), mode="run")

    def stop(self) -> None:
        p = self.proc
        if p and p.poll() is None:
            p.kill()

    def _start(self, extra: list[str], mode: str) -> None:
        if self.running:
            raise RuntimeError("tests are already running")
        fd, events = tempfile.mkstemp(prefix="xil_events_", suffix=".jsonl")
        os.close(fd)
        env = dict(os.environ)
        env["XIL_EVENTS_FILE"] = events
        pp = [str(Path(p).resolve()) for p in self.cfg.pythonpath]
        env["PYTHONPATH"] = os.pathsep.join(pp + ([env["PYTHONPATH"]] if env.get("PYTHONPATH") else []))
        env["PYTHONIOENCODING"] = "utf-8"
        # fixed rootdir: node ids are then paths relative to cwd (needed for re-runs and replays)
        args = [sys.executable, "-m", "pytest", "-p", "xilbench.testing.pytest_events", "-p", "no:cacheprovider",
                "-q", "--color=no", f"--rootdir={self.cfg.cwd}"]
        args += extra if (mode == "run" and extra) else (self.cfg.paths + extra)
        self.running = True
        self.mode = mode
        self.started = time.time()
        self.finished = 0.0
        self.exitstatus = None
        self.output_tail = []
        self._bump()
        self.proc = subprocess.Popen(args, cwd=self.cfg.cwd, env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
        threading.Thread(target=self._follow, args=(events,), daemon=True).start()
        threading.Thread(target=self._pump_output, daemon=True).start()

    def _pump_output(self) -> None:
        p = self.proc
        for line in p.stdout:
            self.output_tail.append(line.rstrip())
            if len(self.output_tail) > 200:
                del self.output_tail[:100]

    def _follow(self, path: str) -> None:
        pos = 0
        rest = b""
        p = self.proc
        while True:
            alive = p.poll() is None
            with open(path, "rb") as fh:
                fh.seek(pos)
                chunk = fh.read()
                pos += len(chunk)
            data = rest + chunk
            *lines, rest = data.split(b"\n")
            for line in lines:
                try:
                    self._handle(json.loads(line.decode("utf-8")))
                except (json.JSONDecodeError, UnicodeDecodeError):
                    pass
            if not alive:
                break
            time.sleep(0.2)
        with self._lock:
            for it in self.items.values():
                if it.get("status") in ("queued", "running"):
                    it["status"] = "not run"
            self.running = False
            self.current = ""
            self.finished = time.time()
            if self.exitstatus is None:
                self.exitstatus = p.returncode
            if self.mode == "run":
                self._write_report()
            self._bump()
        try:
            os.unlink(path)
        except OSError:
            pass

    def _handle(self, ev: dict) -> None:
        with self._lock:
            kind = ev.get("ev")
            if kind == "collected":
                if self.mode == "collect":
                    old = self.items
                    self.items, self.order = {}, []
                    for it in ev["items"]:
                        it["tc"] = tc_id(it)
                        it["bugs"] = sorted(set(BUG.findall(it.get("xfail_reason", "") + " " + it.get("doc", ""))))
                        it["group"] = self.cfg.group_of(it) if self.cfg.group_of else it["file"]
                        it["replayable"] = (not it["parametrized"] and bool(it["fixtures"])
                                            and set(it["fixtures"]) <= set(self.cfg.replay_fixtures))
                        prev = old.get(it["nodeid"], {})
                        it.update({k: prev.get(k) for k in ("status", "message", "longrepr", "duration")})
                        self.items[it["nodeid"]] = it
                        self.order.append(it["nodeid"])
            elif kind == "start":
                self.current = ev["nodeid"]
                if ev["nodeid"] in self.items:
                    self.items[ev["nodeid"]]["status"] = "running"
            elif kind == "result":
                it = self.items.get(ev["nodeid"])
                if it is not None:
                    if ev["phase"] == "teardown" and it.get("status") in ("failed",):
                        pass
                    else:
                        it.update(status=ev["status"], message=ev["message"], longrepr=ev["longrepr"],
                                  duration=ev["duration"], run_id=self.version_run, finished_at=ev["t"])
            elif kind == "finish":
                self.exitstatus = ev["exitstatus"]
            self._bump()

    # ---------------------------------------------------------------- report
    def _write_report(self) -> None:
        if not self.cfg.report_dir:
            return
        d = Path(self.cfg.report_dir)
        d.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(self.started))
        path = d / f"test_report_{stamp}.html"
        path.write_text(render_report(self.cfg.title, [self.items[n] for n in self.order],
                                      self._group_list([self.items[n] for n in self.order]),
                                      self.started, self.finished), encoding="utf-8")
        self.report_path = path


STATUS_STYLE = {"passed": "#15803d", "xfailed": "#b45309", "failed": "#b91c1c", "error": "#b91c1c",
                "xpassed": "#7c3aed", "skipped": "#6b7280", "not run": "#6b7280", None: "#6b7280"}


def render_report(title: str, items: list[dict], groups: list[str], started: float, finished: float) -> str:
    counts: dict[str, int] = {}
    for it in items:
        counts[it.get("status") or "not run"] = counts.get(it.get("status") or "not run", 0) + 1
    rows = []
    for g in groups:
        rows.append(f"<tr class='g'><td colspan='5'>{html.escape(g)}</td></tr>")
        for it in (i for i in items if i["group"] == g):
            st = it.get("status") or "not run"
            detail = html.escape(it.get("message") or "")
            long = it.get("longrepr") or ""
            if long and st in ("failed", "error", "xpassed"):
                detail += f"<details><summary>details</summary><pre>{html.escape(long)}</pre></details>"
            rows.append(
                f"<tr><td><span class='st' style='background:{STATUS_STYLE.get(st, '#6b7280')}'>{st}</span></td>"
                f"<td>{html.escape(it.get('tc') or '')}</td><td><b>{html.escape(it['name'])}</b><br>"
                f"<span class='doc'>{html.escape((it.get('doc') or '').splitlines()[0] if it.get('doc') else '')}</span></td>"
                f"<td>{html.escape(', '.join(it.get('bugs') or []))}</td><td>{detail}</td></tr>")
    summary = " · ".join(f"{k}: {v}" for k, v in sorted(counts.items()))
    when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(started))
    dur = f"{finished - started:.0f} s" if finished else "-"
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)}</title>
<style>body{{font-family:Segoe UI,system-ui,sans-serif;margin:16px;color:#1d2330;background:#fff}}
table{{border-collapse:collapse;width:100%}}td{{border-bottom:1px solid #e5e7eb;padding:4px 6px;vertical-align:top;font-size:13px}}
tr.g td{{background:#eef1f5;font-weight:600}}.st{{color:#fff;border-radius:4px;padding:1px 6px;font-size:12px}}
.doc{{color:#69707d}}pre{{white-space:pre-wrap;font-size:11px;background:#f7f8fa;padding:6px}}</style></head>
<body><h1>{html.escape(title)}</h1><p>Run {when}, duration {dur}. {html.escape(summary)}</p>
<p>xfailed = known bug (expected failure, see BUGS.md) · xpassed = a known bug no longer shows: remove the xfail marker.</p>
<table>{''.join(rows)}</table></body></html>"""


# ---------------------------------------------------------------- live replay
def replay(ctx: BenchContext, cfg: TestConfig, item: dict, speed: float = 1.0) -> None:
    """Run one test function against a fresh live bench in a background thread."""
    if ctx.replay and ctx.replay.get("status") == "running":
        raise RuntimeError("a replay is already running")
    file, _, func = item["nodeid"].partition("::")
    module = file[:-3].replace("/", ".").replace("\\", ".")
    ctx.replay = {"nodeid": item["nodeid"], "speed": speed, "status": "running", "message": "", "t0": time.time()}

    def worker():
        bench = None
        try:
            mod = importlib.import_module(module)
            fn = getattr(mod, func)
            kwargs = {}
            for name in inspect.signature(fn).parameters:
                kwargs[name] = cfg.replay_fixtures[name](ctx)
            bench = ctx.bench
            bench.log_event(f"REPLAY {item['nodeid']} started")
            fn(**kwargs)
            ctx.replay.update(status="passed", message="assertions passed")
        except AssertionError as exc:
            import traceback

            frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.name == func or f.filename.endswith(file)]
            where = f" at line {frames[-1].lineno}: {frames[-1].line}" if frames else ""
            ctx.replay.update(status="failed", message=(f"AssertionError{where}" + (f" - {exc}" if str(exc) else ""))[:800])
        except Exception as exc:  # noqa: BLE001 - report everything to the UI
            ctx.replay.update(status="error", message=f"{type(exc).__name__}: {exc}"[:800])
        finally:
            b = ctx.bench
            b.pace = None
            b.log_event(f"REPLAY {ctx.replay['status'].upper()}: {ctx.replay['message']}",
                        "info" if ctx.replay["status"] == "passed" else "error")
            ctx.replay["t1"] = time.time()

    threading.Thread(target=worker, daemon=True, name="xil-replay").start()

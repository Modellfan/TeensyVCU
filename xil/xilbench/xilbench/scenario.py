"""Timed scenarios: a list of steps applied to bench parameters.

A scenario file (JSON) or Python list looks like::

    [{"at": 0.0, "set": "vcu.vehicle_state", "value": 1},
     {"at": 2.0, "set": "vcu.close_contactors", "value": true},
     {"at": 5.0, "wait_until": "dut.contactor.state == 4", "timeout": 5},
     {"after": 1.0, "set": "hv.drive_power_kw", "value": 40}]

``at`` is relative to the scenario start, ``after`` relative to the previous
step. ``wait_until`` holds the scenario until a Python expression over signal
paths is true (paths are written as in :meth:`Bench.get`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .node import Node

_PATH = re.compile(r"[A-Za-z_][\w]*(?:\.[\w\[\]]+)+")


def eval_condition(bench, expr: str) -> bool:
    names: dict[str, Any] = {}

    def repl(m: re.Match) -> str:
        key = f"_v{len(names)}"
        names[key] = bench.get(m.group(0))
        return key

    py = _PATH.sub(repl, expr)
    return bool(eval(py, {"__builtins__": {}}, names))  # noqa: S307 - local test expressions only


class ScenarioPlayer(Node):
    """Plays one scenario at a time. Controlled through params or Python."""

    def __init__(self, name: str = "scenario", library: dict[str, list[dict]] | None = None):
        super().__init__(name)
        self.library = library or {}
        self.steps: list[dict] = []
        self.idx = 0
        self.t0 = 0.0
        self.t_prev = 0.0
        self.wait_since: float | None = None
        self.active = ""
        self.status = "idle"
        self.add_param("play", "", kind="enum", group="control",
                       options={"": ""} | {k: k for k in self.library}, desc="Start a scenario",
                       on_change=lambda v: v and self.play(v))
        self.add_param("stop", None, kind="action", group="control", desc="Stop the scenario",
                       on_change=lambda _: self.stop())

    def load_dir(self, folder: str | Path) -> None:
        for f in sorted(Path(folder).glob("*.json")):
            self.library[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        self.params["play"].options = {"": ""} | {k: k for k in self.library}

    def play(self, name_or_steps) -> None:
        self.steps = list(self.library[name_or_steps] if isinstance(name_or_steps, str) else name_or_steps)
        self.active = name_or_steps if isinstance(name_or_steps, str) else "custom"
        self.idx = 0
        self.t0 = self.t_prev = self.t
        self.wait_since = None
        self.status = "running"
        if self.bench:
            self.bench.log_event(f"scenario {self.active} started")

    def stop(self) -> None:
        self.steps = []
        self.status = "stopped"

    @property
    def done(self) -> bool:
        return self.status in ("done", "failed", "stopped", "idle")

    def step(self, t: float, dt: float) -> None:
        while self.status == "running" and self.idx < len(self.steps):
            s = self.steps[self.idx]
            due = self.t0 + s["at"] if "at" in s else self.t_prev + s.get("after", 0.0)
            if t + 1e-9 < due:
                return
            if "wait_until" in s:
                if self.wait_since is None:
                    self.wait_since = t
                if eval_condition(self.bench, s["wait_until"]):
                    self.wait_since = None
                elif t - self.wait_since > s.get("timeout", 10.0):
                    self.status = "failed"
                    self.bench.log_event(f"scenario {self.active}: timeout waiting for {s['wait_until']}", "error")
                    return
                else:
                    return
            if "set" in s:
                self.bench.set(s["set"], s["value"])
            if "log" in s:
                self.bench.log_event(s["log"])
            self.t_prev = t
            self.idx += 1
        if self.status == "running" and self.idx >= len(self.steps):
            self.status = "done"
            self.bench.log_event(f"scenario {self.active} done")

    def signals(self) -> dict:
        return {"active": self.active, "status": self.status, "step": self.idx, "steps": len(self.steps)}

    def info(self) -> dict:
        """Scenario library and the running sequence (for a test-sequence editor view)."""
        return {"library": self.library, "active": self.active, "status": self.status, "step": self.idx,
                "steps": self.steps}

"""Simulation nodes: device models, DUT adapters and helpers.

A node owns *parameters* (inputs a user, test or UI may change: set points and
fault injections) and publishes *signals* (observable values). Parameters are
declared with metadata so the web UI can build controls automatically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from .can import CanFrame

if TYPE_CHECKING:
    from .bench import Bench


@dataclass
class Param:
    name: str
    default: Any
    kind: str = "float"  # float | int | bool | enum | action
    unit: str = ""
    min: float | None = None
    max: float | None = None
    step: float | None = None
    options: dict[str, Any] | None = None  # enum: label -> value
    group: str = "settings"  # settings | faults | control
    desc: str = ""
    value: Any = None
    on_change: Callable[[Any], None] | None = field(default=None, repr=False)

    def __post_init__(self):
        if self.value is None:
            self.value = self.default

    def coerce(self, v: Any) -> Any:
        if self.kind == "bool":
            if isinstance(v, str):
                return v.strip().lower() in ("1", "true", "on", "yes")
            return bool(v)
        if self.kind == "int":
            return int(float(v))
        if self.kind == "float":
            v = float(v)
            if self.min is not None:
                v = max(self.min, v)
            if self.max is not None:
                v = min(self.max, v)
            return v
        if self.kind == "enum" and self.options is not None:
            if v in self.options.values():
                return v
            if isinstance(v, str) and v in self.options:
                return self.options[v]
            try:
                iv = int(v)
                if iv in self.options.values():
                    return iv
            except (TypeError, ValueError):
                pass
            raise ValueError(f"{self.name}: invalid option {v!r}")
        return v

    def meta(self) -> dict:
        return {
            "name": self.name, "kind": self.kind, "unit": self.unit, "min": self.min, "max": self.max,
            "step": self.step, "options": self.options, "group": self.group, "desc": self.desc,
            "default": self.default, "value": self.value,
        }


class Node:
    """Base class for everything that lives on the bench."""

    #: logical bus names this node is connected to
    buses: tuple[str, ...] = ()

    def __init__(self, name: str):
        self.name = name
        self.bench: Bench | None = None
        self.params: dict[str, Param] = {}
        self.enabled = True

    # ---------------------------------------------------------------- params
    def add_param(self, name: str, default: Any, **kw) -> Param:
        p = Param(name, default, **kw)
        self.params[name] = p
        return p

    def p(self, name: str) -> Any:
        return self.params[name].value

    def set_param(self, name: str, value: Any) -> Any:
        prm = self.params[name]
        if prm.kind == "action":
            if prm.on_change:
                prm.on_change(value)
            return None
        prm.value = prm.coerce(value)
        if prm.on_change:
            prm.on_change(prm.value)
        return prm.value

    # ---------------------------------------------------------------- hooks
    def attach(self, bench: Bench) -> None:
        self.bench = bench

    def reset(self) -> None:
        """Called on bench reset (after parameters keep their values)."""

    def on_frame(self, frame: CanFrame) -> None:
        """A frame arrived on one of ``self.buses``."""

    def step(self, t: float, dt: float) -> None:
        """Advance the node to time ``t`` (dt since last step)."""

    def signals(self) -> dict[str, Any]:
        """Observable values for UI, recording and tests."""
        return {}

    # ---------------------------------------------------------------- helpers
    def send(self, bus: str, can_id: int, data: bytes, ext: bool = False) -> None:
        if self.bench is not None and self.enabled:
            self.bench.send(CanFrame(can_id, bytes(data), ext=ext), bus=bus, src=self.name)

    @property
    def t(self) -> float:
        return self.bench.t if self.bench else 0.0


class Periodic:
    """Helper for cyclic transmissions: ``if self.cyc.due(t): ...``."""

    def __init__(self, period_s: float, phase_s: float = 0.0):
        self.period = period_s
        self.next = phase_s

    def due(self, t: float) -> bool:
        if self.period <= 0:
            return False
        if t + 1e-9 >= self.next:
            # keep a fixed raster; skip missed slots instead of bursting
            missed = int((t - self.next) / self.period)
            self.next += (missed + 1) * self.period
            return True
        return False

    def reset(self, t: float = 0.0) -> None:
        self.next = t

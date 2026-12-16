"""CAN frame type shared by all xilbench parts."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class CanFrame:
    id: int
    data: bytes = b""
    ext: bool = False
    rtr: bool = False
    fd: bool = False
    t: float = 0.0  # simulation time [s] when the frame was put on the bus
    bus: str = ""  # logical bus name (set by the hub)
    src: str = ""  # sender endpoint name (set by the hub)

    def __post_init__(self):
        self.data = bytes(self.data)

    @property
    def dlc(self) -> int:
        return len(self.data)

    def hex(self) -> str:
        return self.data.hex(" ").upper()

    def to_dict(self) -> dict:
        return {"t": round(self.t, 6), "bus": self.bus, "src": self.src, "id": self.id,
                "ext": self.ext, "data": self.data.hex().upper()}

    def __str__(self) -> str:
        ident = f"{self.id:08X}" if self.ext else f"{self.id:03X}"
        return f"{self.t:10.4f} {self.bus:>8} {ident} [{self.dlc}] {self.hex()}"


@dataclass
class FrameFilter:
    ids: set[int] = field(default_factory=set)

    def match(self, f: CanFrame) -> bool:
        return not self.ids or f.id in self.ids

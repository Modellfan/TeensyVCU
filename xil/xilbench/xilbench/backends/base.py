from __future__ import annotations

import queue

from ..can import CanFrame


class CanChannel:
    """One physical CAN bus. Receiving happens in a background thread that
    fills ``self.rx``; the bench drains it once per tick with :meth:`poll`."""

    name = "channel"

    def __init__(self, bitrate: int = 500_000):
        self.bitrate = bitrate
        self.rx: queue.Queue[CanFrame] = queue.Queue(maxsize=100_000)
        self.tx_count = 0
        self.rx_count = 0
        self.errors = 0

    def open(self) -> None:  # pragma: no cover - hardware
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover - hardware
        pass

    def send(self, frame: CanFrame) -> None:  # pragma: no cover - hardware
        raise NotImplementedError

    def _received(self, frame: CanFrame) -> None:
        self.rx_count += 1
        try:
            self.rx.put_nowait(frame)
        except queue.Full:
            self.errors += 1

    def poll(self) -> list[CanFrame]:
        out = []
        while True:
            try:
                out.append(self.rx.get_nowait())
            except queue.Empty:
                return out

    def status(self) -> dict:
        return {"name": self.name, "rx": self.rx_count, "tx": self.tx_count, "errors": self.errors}

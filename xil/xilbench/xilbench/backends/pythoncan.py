"""Any interface supported by python-can (PCAN, Kvaser, Vector, socketcan, slcan, gs_usb ...)."""

from __future__ import annotations

from ..can import CanFrame
from .base import CanChannel


class PythonCanChannel(CanChannel):
    def __init__(self, interface: str, channel: str, bitrate: int = 500_000, **opts):
        super().__init__(bitrate)
        self.interface = interface
        self.channel = channel
        self.opts = opts
        self.name = f"{interface}:{channel}"
        self._bus = None
        self._notifier = None

    def open(self) -> None:
        import can  # python-can

        self._bus = can.Bus(interface=self.interface, channel=self.channel, bitrate=self.bitrate, **self.opts)
        self._notifier = can.Notifier(self._bus, [self._on_msg], timeout=0.05)

    def _on_msg(self, msg) -> None:
        if msg.is_error_frame:
            self.errors += 1
            return
        if getattr(msg, "is_rx", True) is False:
            return  # own transmission echoed by some adapters
        self._received(CanFrame(msg.arbitration_id, bytes(msg.data), ext=msg.is_extended_id,
                                rtr=msg.is_remote_frame, fd=msg.is_fd))

    def send(self, frame: CanFrame) -> None:
        import can

        self._bus.send(can.Message(arbitration_id=frame.id, data=frame.data, is_extended_id=frame.ext,
                                   is_remote_frame=frame.rtr, is_fd=frame.fd), timeout=0.01)
        self.tx_count += 1

    def close(self) -> None:
        if self._notifier:
            self._notifier.stop()
        if self._bus:
            self._bus.shutdown()

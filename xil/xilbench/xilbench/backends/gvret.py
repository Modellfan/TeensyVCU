"""GVRET binary protocol (SavvyCAN, ESP32RET, M2RET, WiCAN, Teensy GVRET ...).

One device serves several CAN buses; each bench bus uses one
:class:`GvretChannel` (device + bus index). Transport is a serial port or TCP.

Frame from device:  F1 00 <ts u32 LE> <id u32 LE, bit31=ext> <len | bus<<4> <data> <00>
Frame to device:    F1 00 <id u32 LE, bit31=ext> <bus> <len> <data> <00>
"""

from __future__ import annotations

import socket
import struct
import threading
import time

from ..can import CanFrame
from .base import CanChannel

CMD_FRAME = 0x00
CMD_TIME_SYNC = 0x01
CMD_SETUP_CANBUS = 0x05
CMD_GET_CANBUS_PARAMS = 0x06
CMD_DEV_INFO = 0x07
CMD_KEEPALIVE = 0x09
CMD_NUM_BUSES = 0x0C
CMD_SET_EXT_BUSES = 0x0E


class GvretDevice:
    def __init__(self, target: str, tcp: bool = False, baud: str | int = 1_000_000, configure: str = "0"):
        self.target = target
        self.tcp = tcp
        self.baud = int(baud)
        self.configure = str(configure) in ("1", "true")
        self._io = None
        self._sock: socket.socket | None = None
        self.channels: dict[int, GvretChannel] = {}
        self._stop = threading.Event()
        self._wlock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.num_buses = None
        self.errors = 0
        self._last_keepalive = 0.0

    # ---------------------------------------------------------------- transport
    def open(self) -> None:
        if self.tcp:
            host, _, port = self.target.partition(":")
            self._sock = socket.create_connection((host, int(port or 23)), timeout=3)
            self._sock.settimeout(0.05)
        else:
            import serial

            self._io = serial.Serial(self.target, self.baud, timeout=0.02)
        self._write(b"\xE7\xE7")  # enter binary mode
        time.sleep(0.05)
        self._write(bytes([0xF1, CMD_NUM_BUSES]))
        self._thread = threading.Thread(target=self._reader, daemon=True, name=f"gvret:{self.target}")
        self._thread.start()

    def _write(self, data: bytes) -> None:
        with self._wlock:
            if self._sock is not None:
                self._sock.sendall(data)
            else:
                self._io.write(data)

    def _read(self) -> bytes:
        if self._sock is not None:
            try:
                return self._sock.recv(4096)
            except socket.timeout:
                return b""
        return self._io.read(4096)

    def close(self) -> None:
        self._stop.set()
        if self._sock is not None:
            self._sock.close()
        if self._io is not None:
            self._io.close()

    # ---------------------------------------------------------------- protocol
    def setup_buses(self, bitrates: dict[int, int]) -> None:
        """Enable buses 0/1 with the given bitrate (only if configure=1)."""
        payload = b""
        for b in (0, 1):
            br = bitrates.get(b, 0)
            payload += struct.pack("<I", (br | 0x80000000) if br else 0)
        self._write(bytes([0xF1, CMD_SETUP_CANBUS]) + payload)

    def send_frame(self, bus: int, frame: CanFrame) -> None:
        cid = frame.id | (0x80000000 if frame.ext else 0)
        pkt = bytes([0xF1, CMD_FRAME]) + struct.pack("<I", cid) + bytes([bus, len(frame.data)]) + frame.data + b"\x00"
        self._write(pkt)

    def _reader(self) -> None:
        buf = bytearray()
        while not self._stop.is_set():
            try:
                chunk = self._read()
            except Exception:
                self.errors += 1
                time.sleep(0.05)
                continue
            if chunk:
                buf += chunk
                self._parse(buf)
            now = time.monotonic()
            if now - self._last_keepalive > 1.0:
                self._last_keepalive = now
                try:
                    self._write(bytes([0xF1, CMD_KEEPALIVE]))
                except Exception:
                    self.errors += 1

    def _parse(self, buf: bytearray) -> None:
        while len(buf) >= 2:
            if buf[0] != 0xF1:
                del buf[0]
                continue
            cmd = buf[1]
            if cmd == CMD_FRAME:
                if len(buf) < 11:
                    return
                ln = buf[10] & 0x0F
                bus = buf[10] >> 4
                total = 11 + ln + 1
                if len(buf) < total:
                    return
                cid = struct.unpack_from("<I", buf, 6)[0]
                ext = bool(cid & 0x80000000)
                data = bytes(buf[11:11 + ln])
                del buf[:total]
                ch = self.channels.get(bus)
                if ch is not None:
                    ch._received(CanFrame(cid & 0x1FFFFFFF, data, ext=ext))
            elif cmd == CMD_NUM_BUSES:
                if len(buf) < 3:
                    return
                self.num_buses = buf[2]
                del buf[:3]
            elif cmd == CMD_KEEPALIVE:
                if len(buf) < 4:
                    return
                del buf[:4]
            elif cmd == CMD_TIME_SYNC:
                if len(buf) < 6:
                    return
                del buf[:6]
            elif cmd == CMD_GET_CANBUS_PARAMS:
                if len(buf) < 12:
                    return
                del buf[:12]
            elif cmd == CMD_DEV_INFO:
                if len(buf) < 8:
                    return
                del buf[:8]
            else:
                del buf[:2]  # unknown reply: resynchronise on next F1


class GvretChannel(CanChannel):
    def __init__(self, device: GvretDevice, bus: int, bitrate: int = 500_000):
        super().__init__(bitrate)
        self.device = device
        self.bus = bus
        self.name = f"gvret:{device.target}#{bus}"
        device.channels[bus] = self

    def open(self) -> None:
        if self.device.configure and self.bus < 2:
            self.device.setup_buses({b: c.bitrate for b, c in self.device.channels.items()})

    def send(self, frame: CanFrame) -> None:
        self.device.send_frame(self.bus, frame)
        self.tx_count += 1

    def close(self) -> None:
        self.device.channels.pop(self.bus, None)
        if not self.device.channels:
            self.device.close()

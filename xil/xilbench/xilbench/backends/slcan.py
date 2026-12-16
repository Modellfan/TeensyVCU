"""SLCAN (Lawicel ASCII) channel for CANable / CANivore adapters.

Compatible with the frame syntax of ``canivore-py-test-tool`` (t/T/r/R and the
CAN FD extensions d/D/b/B). Own implementation so no extra package is needed.
"""

from __future__ import annotations

import threading

from ..can import CanFrame
from .base import CanChannel

BITRATE_CMD = {10_000: "S0", 20_000: "S1", 50_000: "S2", 100_000: "S3", 125_000: "S4",
               250_000: "S5", 500_000: "S6", 800_000: "S7", 1_000_000: "S8"}
FD_LEN = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64]


def encode(frame: CanFrame) -> str:
    n = len(frame.data)
    if frame.fd or n > 8:
        code = FD_LEN.index(next(x for x in FD_LEN if x >= n))
        data = frame.data + bytes(FD_LEN[code] - n)
        kind = ("B" if frame.ext else "b")
        ident = f"{frame.id:08X}" if frame.ext else f"{frame.id:03X}"
        return f"{kind}{ident}{code:X}{data.hex().upper()}"
    ident = f"{frame.id:08X}" if frame.ext else f"{frame.id:03X}"
    if frame.rtr:
        return f"{'R' if frame.ext else 'r'}{ident}{n}"
    return f"{'T' if frame.ext else 't'}{ident}{n}{frame.data.hex().upper()}"


def decode(line: str) -> CanFrame | None:
    if not line:
        return None
    k = line[0]
    if k not in "tTrRdDbB":
        return None
    ext = k.isupper()
    id_len = 8 if ext else 3
    try:
        cid = int(line[1:1 + id_len], 16)
        code = int(line[1 + id_len], 16)
    except (ValueError, IndexError):
        return None
    fd = k in "dDbB"
    n = FD_LEN[code] if fd else code
    if k in "rR":
        return CanFrame(cid, b"", ext=ext, rtr=True)
    hexdata = line[2 + id_len:2 + id_len + 2 * n]
    try:
        data = bytes.fromhex(hexdata)
    except ValueError:
        return None
    return CanFrame(cid, data, ext=ext, fd=fd)


class SlcanChannel(CanChannel):
    def __init__(self, port: str, bitrate: int = 500_000, tty_baudrate: str | int = 115200, listen_only: str = "0"):
        super().__init__(bitrate)
        self.port = port
        self.tty_baudrate = int(tty_baudrate)
        self.listen_only = str(listen_only) in ("1", "true")
        self.name = f"slcan:{port}"
        self._ser = None
        self._thread = None
        self._stop = threading.Event()
        self._wlock = threading.Lock()

    def open(self) -> None:
        import serial

        if self.bitrate not in BITRATE_CMD:
            raise ValueError(f"SLCAN: unsupported bitrate {self.bitrate}")
        self._ser = serial.Serial(self.port, self.tty_baudrate, timeout=0.02)
        for cmd in ("C", BITRATE_CMD[self.bitrate], "L" if self.listen_only else "O"):
            self._ser.write((cmd + "\r").encode())
        self._ser.flush()
        self._thread = threading.Thread(target=self._reader, daemon=True, name=self.name)
        self._thread.start()

    def _reader(self) -> None:
        buf = bytearray()
        while not self._stop.is_set():
            try:
                chunk = self._ser.read(4096)
            except Exception:
                self.errors += 1
                continue
            if not chunk:
                continue
            buf += chunk
            while True:
                idx = buf.find(b"\r")
                if idx < 0:
                    break
                line = buf[:idx].decode("ascii", errors="ignore").strip("\x07\n")
                del buf[:idx + 1]
                f = decode(line)
                if f is not None:
                    self._received(f)
                elif line.startswith("\x07"):
                    self.errors += 1

    def send(self, frame: CanFrame) -> None:
        with self._wlock:
            self._ser.write((encode(frame) + "\r").encode())
        self.tx_count += 1

    def close(self) -> None:
        self._stop.set()
        if self._ser:
            try:
                self._ser.write(b"C\r")
            finally:
                self._ser.close()

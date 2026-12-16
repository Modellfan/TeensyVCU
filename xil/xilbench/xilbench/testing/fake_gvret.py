"""A software GVRET device on a TCP port.

Used to test the HIL path without hardware: the bench connects with
``gvret-tcp:127.0.0.1:<port>#<bus>``; the test plays the "real ECU" on the
other side through :meth:`inject` and :attr:`received`.
"""

from __future__ import annotations

import socket
import struct
import threading
import time

from ..can import CanFrame


class FakeGvretServer:
    def __init__(self, num_buses: int = 3, host: str = "127.0.0.1", port: int = 0):
        self.num_buses = num_buses
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind((host, port))
        self._srv.listen(1)
        self.port = self._srv.getsockname()[1]
        self.conn: socket.socket | None = None
        self.received: list[tuple[int, CanFrame]] = []  # (bus, frame) sent by the host
        self.binary = False
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._t0 = time.monotonic()
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        self._srv.settimeout(0.2)
        while not self._stop.is_set() and self.conn is None:
            try:
                self.conn, _ = self._srv.accept()
            except socket.timeout:
                continue
        if self.conn is None:
            return
        self.conn.settimeout(0.05)
        buf = bytearray()
        while not self._stop.is_set():
            try:
                chunk = self.conn.recv(4096)
                if not chunk:
                    break
                buf += chunk
            except socket.timeout:
                continue
            except OSError:
                break
            self._parse(buf)

    def _parse(self, buf: bytearray) -> None:
        while buf:
            if buf[0] == 0xE7:
                self.binary = True
                del buf[0]
                continue
            if buf[0] != 0xF1:
                del buf[0]
                continue
            if len(buf) < 2:
                return
            cmd = buf[1]
            if cmd == 0x00:
                if len(buf) < 8:
                    return
                ln = buf[7]
                total = 8 + ln + 1
                if len(buf) < total:
                    return
                cid = struct.unpack_from("<I", buf, 2)[0]
                bus = buf[6]
                data = bytes(buf[8:8 + ln])
                del buf[:total]
                with self._lock:
                    self.received.append((bus, CanFrame(cid & 0x1FFFFFFF, data, ext=bool(cid & 0x80000000))))
            elif cmd == 0x0C:
                del buf[:2]
                self._send(bytes([0xF1, 0x0C, self.num_buses]))
            elif cmd == 0x09:
                del buf[:2]
                self._send(bytes([0xF1, 0x09, 0xDE, 0xAD]))
            elif cmd == 0x05:
                if len(buf) < 10:
                    return
                del buf[:10]
            else:
                del buf[:2]

    def _send(self, data: bytes) -> None:
        if self.conn is not None:
            try:
                self.conn.sendall(data)
            except OSError:
                pass

    def inject(self, bus: int, frame: CanFrame) -> None:
        """A frame appears on the device bus (sent to the host)."""
        ts = int((time.monotonic() - self._t0) * 1e6) & 0xFFFFFFFF
        cid = frame.id | (0x80000000 if frame.ext else 0)
        pkt = bytes([0xF1, 0x00]) + struct.pack("<II", ts, cid) + bytes([(len(frame.data) & 0x0F) | (bus << 4)])
        self._send(pkt + frame.data + b"\x00")

    def frames(self, bus: int | None = None, can_id: int | None = None) -> list[CanFrame]:
        with self._lock:
            return [f for b, f in self.received if (bus is None or b == bus) and (can_id is None or f.id == can_id)]

    def close(self) -> None:
        self._stop.set()
        try:
            if self.conn:
                self.conn.close()
        finally:
            self._srv.close()

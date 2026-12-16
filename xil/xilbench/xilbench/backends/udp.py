"""CAN over UDP - no extra packages, works on Windows and Linux.

* :class:`VcanChannel` (``vcan:<name>``): virtual CAN bus over IP multicast.
  Every process that opens the same name joins the same bus - several
  simulated ECUs, test tools and bridges on one PC or in the LAN. Own frames
  are filtered by a random sender id. This is the Windows-friendly
  counterpart of a Linux ``vcan`` interface.
* :class:`CannelloniChannel` (``cannelloni:<host>:<port>``): the UDP protocol
  of `cannelloni <https://github.com/mguentner/cannelloni>`_, which forwards a
  Linux SocketCAN interface (``can0``, ``vcan0``) over the network, e.g.
  ``cannelloni -I vcan0 -R <pc-ip> -r 20000 -l 20000`` on a Raspberry Pi / WSL.
"""

from __future__ import annotations

import os
import socket
import struct
import threading
import zlib

from ..can import CanFrame
from .base import CanChannel

VCAN_GROUP = "239.74.163.2"
VCAN_BASE_PORT = 43000
_MAGIC = b"XCN1"


def vcan_port(name: str) -> int:
    return VCAN_BASE_PORT + zlib.crc32(name.encode()) % 2000


class VcanChannel(CanChannel):
    def __init__(self, name: str = "default", bitrate: int = 500_000, group: str = VCAN_GROUP,
                 port: int | str | None = None, ttl: int | str = 1, iface: str = "0.0.0.0"):
        super().__init__(bitrate)
        self.bus_name = name or "default"
        self.group = group
        self.port = int(port) if port else vcan_port(self.bus_name)
        self.ttl = int(ttl)
        self.iface = iface
        self.sender = os.urandom(8)
        self.name = f"vcan:{self.bus_name}"
        self._sock: socket.socket | None = None
        self._stop = threading.Event()

    def open(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        s.bind(("", self.port))
        mreq = struct.pack("4s4s", socket.inet_aton(self.group), socket.inet_aton(self.iface))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, self.ttl)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
        s.settimeout(0.1)
        self._sock = s
        threading.Thread(target=self._reader, daemon=True, name=self.name).start()

    def _reader(self) -> None:
        while not self._stop.is_set():
            try:
                pkt, _ = self._sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    return
                self.errors += 1
                continue
            if len(pkt) < 19 or pkt[:4] != _MAGIC or pkt[4:12] == self.sender:
                continue
            cid, flags, ln = struct.unpack_from("<IBB", pkt, 12)
            self._received(CanFrame(cid, pkt[18:18 + ln], ext=bool(flags & 1), rtr=bool(flags & 2), fd=bool(flags & 4)))

    def send(self, frame: CanFrame) -> None:
        flags = (1 if frame.ext else 0) | (2 if frame.rtr else 0) | (4 if frame.fd else 0)
        pkt = _MAGIC + self.sender + struct.pack("<IBB", frame.id, flags, len(frame.data)) + frame.data
        self._sock.sendto(pkt, (self.group, self.port))
        self.tx_count += 1

    def close(self) -> None:
        self._stop.set()
        if self._sock:
            self._sock.close()


# ---------------------------------------------------------------------------- cannelloni
CANNELLONI_VERSION = 2
OP_DATA = 0
CAN_EFF_FLAG = 0x80000000
CAN_RTR_FLAG = 0x40000000
CANFD_FRAME = 0x80


def cannelloni_encode(frames: list[CanFrame], seq: int) -> bytes:
    out = bytearray(struct.pack(">BBBH", CANNELLONI_VERSION, OP_DATA, seq & 0xFF, len(frames)))
    for f in frames:
        cid = f.id | (CAN_EFF_FLAG if f.ext else 0) | (CAN_RTR_FLAG if f.rtr else 0)
        out += struct.pack(">I", cid)
        if f.fd:
            out += bytes([len(f.data) | CANFD_FRAME, 0])
        else:
            out += bytes([len(f.data)])
        if not f.rtr:
            out += f.data
    return bytes(out)


def cannelloni_decode(pkt: bytes) -> list[CanFrame]:
    if len(pkt) < 5 or pkt[0] != CANNELLONI_VERSION or pkt[1] != OP_DATA:
        return []
    count = struct.unpack_from(">H", pkt, 3)[0]
    pos, frames = 5, []
    for _ in range(count):
        if pos + 5 > len(pkt):
            break
        cid = struct.unpack_from(">I", pkt, pos)[0]
        ln = pkt[pos + 4]
        pos += 5
        fd = bool(ln & CANFD_FRAME)
        if fd:
            pos += 1  # flags byte
            ln &= 0x7F
        rtr = bool(cid & CAN_RTR_FLAG)
        data = b"" if rtr else pkt[pos:pos + ln]
        if not rtr:
            pos += ln
        frames.append(CanFrame(cid & 0x1FFFFFFF, data, ext=bool(cid & CAN_EFF_FLAG), rtr=rtr, fd=fd))
    return frames


class CannelloniChannel(CanChannel):
    """Unicast UDP peer of a cannelloni daemon (one SocketCAN interface)."""

    def __init__(self, host: str, port: int | str = 20000, bitrate: int = 500_000, listen: int | str | None = None):
        super().__init__(bitrate)
        self.remote = (host, int(port))
        self.listen = int(listen) if listen else int(port)
        self.name = f"cannelloni:{host}:{port}"
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._seq = 0

    def open(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("", self.listen))
        s.settimeout(0.1)
        self._sock = s
        threading.Thread(target=self._reader, daemon=True, name=self.name).start()

    def _reader(self) -> None:
        while not self._stop.is_set():
            try:
                pkt, _ = self._sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    return
                self.errors += 1
                continue
            for f in cannelloni_decode(pkt):
                self._received(f)

    def send(self, frame: CanFrame) -> None:
        self._sock.sendto(cannelloni_encode([frame], self._seq), self.remote)
        self._seq = (self._seq + 1) & 0xFF
        self.tx_count += 1

    def close(self) -> None:
        self._stop.set()
        if self._sock:
            self._sock.close()

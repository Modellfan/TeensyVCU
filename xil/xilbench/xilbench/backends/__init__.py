"""Hardware CAN channels for HIL.

A *channel* connects one logical bench bus to one physical CAN bus. Channel
specs are short strings so they fit in config files and on the command line:

    virtual                         no hardware (default)
    gvret:COM7#0                    GVRET device on serial COM7, device bus 0
    gvret-tcp:192.168.4.1:23#1      GVRET over TCP (ESP32RET, WiCAN), bus 1
    slcan:COM22                     SLCAN adapter (CANable, CANivore firmware)
    canivore:22                     same as slcan:COM22 (CANivore tool port syntax)
    vcan:car                        virtual bus "car" over UDP multicast: every process (other
                                    simulated ECUs, tools, bridges) opening vcan:car shares it
    socketcan:can0                  Linux SocketCAN interface (can0, vcan0, slcan0 ...) - Linux/WSL only
    socketcand:192.168.1.5:29536/can0   SocketCAN of a remote Linux box via socketcand (works on Windows)
    cannelloni:192.168.1.5:20000    SocketCAN of a remote Linux box via the cannelloni UDP daemon
    pcan:PCAN_USBBUS1               any python-can interface: <interface>:<channel>
    pythoncan:kvaser:0              explicit python-can form

Options may follow after '?': ``slcan:COM22?bitrate=250000&tty_baudrate=115200``.
"""

from __future__ import annotations

import sys
from urllib.parse import parse_qsl

from .base import CanChannel
from .gvret import GvretChannel, GvretDevice
from .pythoncan import PythonCanChannel
from .slcan import SlcanChannel
from .udp import CannelloniChannel, VcanChannel

_gvret_devices: dict[str, GvretDevice] = {}


def open_channel(spec: str | None, bitrate: int = 500_000) -> CanChannel | None:
    """Create and open a channel from a spec string. ``None``/"virtual" -> None."""
    if not spec or spec == "virtual":
        return None
    spec, _, query = spec.partition("?")
    opts = dict(parse_qsl(query))
    bitrate = int(opts.pop("bitrate", bitrate))
    kind, _, rest = spec.partition(":")
    kind = kind.lower()

    if kind in ("gvret", "gvret-tcp"):
        target, _, bus = rest.rpartition("#")
        if not target:
            target, bus = rest, "0"
        key = f"{kind}:{target}"
        dev = _gvret_devices.get(key)
        if dev is None:
            dev = GvretDevice(target, tcp=(kind == "gvret-tcp"), **opts)
            dev.open()
            _gvret_devices[key] = dev
        ch = GvretChannel(dev, int(bus), bitrate)
    elif kind in ("slcan", "canivore"):
        port = rest
        if kind == "canivore" and port.isdigit():
            port = f"COM{port}"
        ch = SlcanChannel(port, bitrate, **opts)
    elif kind == "vcan":
        ch = VcanChannel(rest or "default", bitrate, **opts)
    elif kind == "cannelloni":
        host, _, port = rest.partition(":")
        ch = CannelloniChannel(host, port or 20000, bitrate, **opts)
    elif kind == "socketcan":
        if sys.platform == "win32":
            raise RuntimeError("socketcan needs Linux (or WSL2 with SocketCAN). On Windows use "
                               "'socketcand:<host>:<port>/<if>' or 'cannelloni:<host>:<port>' to reach a Linux "
                               "SocketCAN interface, or 'vcan:<name>' for a virtual bus between local processes.")
        ch = PythonCanChannel("socketcan", rest or "can0", bitrate, receive_own_messages=False, **opts)
    elif kind == "socketcand":
        addr, _, iface = rest.partition("/")
        host, _, port = addr.partition(":")
        ch = PythonCanChannel("socketcand", iface or "can0", bitrate, host=host, port=int(port or 29536), **opts)
    elif kind == "pythoncan":
        interface, _, channel = rest.partition(":")
        ch = PythonCanChannel(interface, channel, bitrate, **opts)
    else:
        ch = PythonCanChannel(kind, rest, bitrate, **opts)
    ch.open()
    return ch


__all__ = ["CanChannel", "open_channel", "GvretDevice", "GvretChannel", "SlcanChannel", "PythonCanChannel",
           "VcanChannel", "CannelloniChannel"]

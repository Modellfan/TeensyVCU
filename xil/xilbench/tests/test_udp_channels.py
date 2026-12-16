"""vcan (UDP multicast), cannelloni codec/channel, socketcan error message, bridge."""

from __future__ import annotations

import sys
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402

from xilbench.backends import open_channel  # noqa: E402
from xilbench.backends.udp import CannelloniChannel, cannelloni_decode, cannelloni_encode  # noqa: E402
from xilbench.bridge import bridge  # noqa: E402
from xilbench.can import CanFrame  # noqa: E402


def wait_rx(ch, n=1, timeout=2.0):
    got, t_end = [], time.time() + timeout
    while time.time() < t_end and len(got) < n:
        got += ch.poll()
        time.sleep(0.01)
    return got


def test_vcan_shared_between_three_members():
    name = f"t{uuid.uuid4().hex[:6]}"
    a, b, c = (open_channel(f"vcan:{name}") for _ in range(3))
    try:
        time.sleep(0.1)
        a.send(CanFrame(0x123, b"\x01\x02"))
        c.send(CanFrame(0x1ABCDEF0, b"\xAA" * 8, ext=True))
        rb = wait_rx(b, 2)
        assert {(f.id, f.data) for f in rb} == {(0x123, b"\x01\x02"), (0x1ABCDEF0, b"\xAA" * 8)}
        assert [f.id for f in wait_rx(a, 1)] == [0x1ABCDEF0]  # no echo of its own frame
        assert [f.id for f in wait_rx(c, 1)] == [0x123]
    finally:
        for ch in (a, b, c):
            ch.close()


def test_vcan_names_are_separate_buses():
    a, b = open_channel(f"vcan:x{uuid.uuid4().hex[:6]}"), open_channel(f"vcan:y{uuid.uuid4().hex[:6]}")
    try:
        a.send(CanFrame(0x55, b"\x01"))
        assert wait_rx(b, 1, 0.4) == []
    finally:
        a.close()
        b.close()


@pytest.mark.parametrize("frames", [
    [CanFrame(0x123, b"\x01\x02\x03")],
    [CanFrame(0x1ABCDEF0, bytes(8), ext=True), CanFrame(0x7FF, b"")],
    [CanFrame(0x100, bytes(range(16)), fd=True), CanFrame(0x55, b"", rtr=True)],
])
def test_cannelloni_codec_roundtrip(frames):
    out = cannelloni_decode(cannelloni_encode(frames, 7))
    assert [(f.id, f.data, f.ext, f.rtr, f.fd) for f in out] == [(f.id, f.data, f.ext, f.rtr, f.fd) for f in frames]


def test_cannelloni_channels_talk_to_each_other():
    a = CannelloniChannel("127.0.0.1", 47811, listen=47810)
    b = CannelloniChannel("127.0.0.1", 47810, listen=47811)
    a.open()
    b.open()
    try:
        a.send(CanFrame(0x437, b"\x01\x00\x01\x00\x00\x00\x03\x5A"))
        got = wait_rx(b, 1)
        assert got and got[0].id == 0x437 and got[0].data[0] == 1
    finally:
        a.close()
        b.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-specific message")
def test_socketcan_on_windows_explains_alternatives():
    with pytest.raises(RuntimeError, match="socketcand|cannelloni|vcan"):
        open_channel("socketcan:can0")


def test_bridge_connects_two_virtual_buses():
    n1, n2 = f"b{uuid.uuid4().hex[:6]}", f"c{uuid.uuid4().hex[:6]}"
    t = threading.Thread(target=bridge, args=(f"vcan:{n1}", f"vcan:{n2}"),
                         kwargs={"stats_every": 0, "duration": 1.5}, daemon=True)
    t.start()
    time.sleep(0.3)
    left, right = open_channel(f"vcan:{n1}"), open_channel(f"vcan:{n2}")
    try:
        time.sleep(0.1)
        left.send(CanFrame(0x10, b"\x01"))
        right.send(CanFrame(0x20, b"\x02"))
        assert [f.id for f in wait_rx(right, 1)] == [0x10]
        assert [f.id for f in wait_rx(left, 1)] == [0x20]
    finally:
        left.close()
        right.close()
        t.join(3)

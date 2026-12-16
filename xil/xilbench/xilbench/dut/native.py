"""Host-compiled firmware loaded through the xilbench C ABI (ctypes)."""

from __future__ import annotations

import ctypes
import os
import shutil
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Callable

from ..can import CanFrame

YIELD_CB = ctypes.CFUNCTYPE(None, ctypes.c_uint64)


class NativeFirmware:
    """One isolated instance of a firmware DLL.

    Each instance loads a private copy of the library, so static state of the
    firmware starts fresh (needed for power-cycle and parallel tests).
    """

    def __init__(self, lib_path: str | os.PathLike, loop_period_us: int = 100):
        src = Path(lib_path)
        tmp_dir = Path(tempfile.gettempdir()) / "xilbench_dlls"
        tmp_dir.mkdir(exist_ok=True)
        self._copy = tmp_dir / f"{src.stem}-{uuid.uuid4().hex[:8]}{src.suffix}"
        shutil.copy2(src, self._copy)
        self._lib = ctypes.CDLL(str(self._copy))
        self._declare()
        if self._lib.xil_abi_version() != 1:
            raise RuntimeError("Unsupported xilbench ABI version")
        self._lib.xil_set_loop_period_us(loop_period_us)
        self._yield_ref = None
        self._probe_names: list[str] | None = None
        self._probe_buf = None
        self.started = False
        self.lib_path = src
        self.has_task_trace = hasattr(self._lib, "xil_task_trace_read")
        if self.has_task_trace:
            self._lib.xil_task_trace_read.argtypes = [ctypes.POINTER(ctypes.c_uint64), ctypes.c_int]
            self._lib.xil_task_trace_read.restype = ctypes.c_int
            self._lib.xil_task_trace_dropped.restype = ctypes.c_uint32
            self._lib.xil_task_trace_enable.argtypes = [ctypes.c_int]
            self._trace_buf = (ctypes.c_uint64 * (7 * 4096))()

    # ------------------------------------------------------------------ setup
    def _declare(self) -> None:
        L = self._lib
        u64, u32, i = ctypes.c_uint64, ctypes.c_uint32, ctypes.c_int
        P = ctypes.POINTER
        L.xil_abi_version.restype = i
        L.xil_run_us.argtypes = [u64]
        L.xil_set_loop_period_us.argtypes = [u32]
        L.xil_time_us.restype = u64
        L.xil_set_time_us.argtypes = [u64]
        L.xil_set_yield_cb.argtypes = [YIELD_CB]
        L.xil_set_spin_limit.argtypes = [u32]
        L.xil_can_push.argtypes = [i, u32, i, i, i, ctypes.c_char_p]
        L.xil_can_push.restype = i
        L.xil_can_pop.argtypes = [i, P(u32), P(i), P(i), P(i), ctypes.c_char_p, P(u64)]
        L.xil_can_pop.restype = i
        L.xil_can_stats.argtypes = [i, P(u32), P(u32), P(u32), P(u32)]
        L.xil_can_set_begin_error.argtypes = [i, u32]
        L.xil_can_set_tx_blocked.argtypes = [i, i]
        L.xil_can_bitrate.argtypes = [i]
        L.xil_can_bitrate.restype = u32
        L.xil_pin_mode.argtypes = [i]
        L.xil_pin_mode.restype = i
        L.xil_pin_output.argtypes = [i]
        L.xil_pin_output.restype = i
        L.xil_pin_set_input.argtypes = [i, i]
        L.xil_analog_set_input.argtypes = [i, i]
        L.xil_analog_output.argtypes = [i]
        L.xil_analog_output.restype = i
        L.xil_serial_read.argtypes = [i, ctypes.c_char_p, i]
        L.xil_serial_read.restype = i
        L.xil_serial_write.argtypes = [i, ctypes.c_char_p, i]
        L.xil_eeprom_size.restype = i
        L.xil_eeprom_get.argtypes = [ctypes.c_char_p, i]
        L.xil_eeprom_set.argtypes = [ctypes.c_char_p, i]
        L.xil_probe_count.restype = i
        L.xil_probe_name.argtypes = [i]
        L.xil_probe_name.restype = ctypes.c_char_p
        L.xil_probe_read_all.argtypes = [P(ctypes.c_double), i]

    def set_yield_callback(self, fn: Callable[[int], None] | None) -> None:
        """fn(now_us) is called once per virtual ms while firmware code blocks."""
        self._yield_ref = YIELD_CB(fn) if fn else YIELD_CB()
        self._lib.xil_set_yield_cb(self._yield_ref)

    def setup(self) -> None:
        self._lib.xil_setup()
        self.started = True

    def run_us(self, us: int) -> None:
        self._lib.xil_run_us(int(us))

    @property
    def time_us(self) -> int:
        return int(self._lib.xil_time_us())

    def set_spin_limit(self, calls: int) -> None:
        self._lib.xil_set_spin_limit(calls)

    # ------------------------------------------------------------------ CAN
    def can_push(self, bus: int, frame: CanFrame) -> bool:
        data = bytes(frame.data)
        return self._lib.xil_can_push(bus, frame.id, int(frame.ext), int(frame.rtr), len(data), data) == 0

    def can_pop_all(self, bus: int) -> list[CanFrame]:
        out = []
        cid, ext, rtr, ln, t = ctypes.c_uint32(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_uint64()
        buf = ctypes.create_string_buffer(64)
        while self._lib.xil_can_pop(bus, cid, ext, rtr, ln, buf, t):
            out.append(CanFrame(cid.value, buf.raw[: ln.value], ext=bool(ext.value), rtr=bool(rtr.value), t=t.value / 1e6))
        return out

    def can_stats(self, bus: int) -> dict:
        a, b, c, d = (ctypes.c_uint32() for _ in range(4))
        self._lib.xil_can_stats(bus, a, b, c, d)
        return {"rx_dropped": a.value, "tx_rejected": b.value, "rx_count": c.value, "tx_count": d.value}

    def can_set_begin_error(self, bus: int, code: int) -> None:
        self._lib.xil_can_set_begin_error(bus, code)

    def can_set_tx_blocked(self, bus: int, blocked: bool) -> None:
        self._lib.xil_can_set_tx_blocked(bus, int(blocked))

    # ------------------------------------------------------------------ GPIO
    def pin_mode(self, pin: int) -> int:
        return self._lib.xil_pin_mode(pin)

    def pin_output(self, pin: int) -> int:
        return self._lib.xil_pin_output(pin)

    def pin_set_input(self, pin: int, level: int | None) -> None:
        self._lib.xil_pin_set_input(pin, -1 if level is None else int(bool(level)))

    # ------------------------------------------------------------------ serial
    def serial_read(self, port: int = 0) -> str:
        chunks = []
        buf = ctypes.create_string_buffer(65536)
        while True:
            n = self._lib.xil_serial_read(port, buf, len(buf))
            if n <= 0:
                break
            chunks.append(buf.raw[:n].decode("utf-8", errors="replace"))
        return "".join(chunks)

    def serial_write(self, text: str, port: int = 0) -> None:
        data = text.encode()
        self._lib.xil_serial_write(port, data, len(data))

    # ------------------------------------------------------------------ EEPROM
    def eeprom_get(self) -> bytes:
        n = self._lib.xil_eeprom_size()
        buf = ctypes.create_string_buffer(n)
        self._lib.xil_eeprom_get(buf, n)
        return buf.raw

    def eeprom_set(self, image: bytes) -> None:
        self._lib.xil_eeprom_set(image, len(image))

    # ------------------------------------------------------------------ probes
    @property
    def probe_names(self) -> list[str]:
        if self._probe_names is None:
            n = self._lib.xil_probe_count()
            self._probe_names = [self._lib.xil_probe_name(i).decode() for i in range(n)]
            self._probe_buf = (ctypes.c_double * max(n, 1))()
        return self._probe_names

    def probe(self, name: str) -> float | None:
        """Read one probe (cheap; used for per-tick recording of state signals)."""
        if not hasattr(self, "_probe_index"):
            self._probe_index = {n: i for i, n in enumerate(self.probe_names)}
            self._has_single = hasattr(self._lib, "xil_probe_read")
            if self._has_single:
                self._lib.xil_probe_read.argtypes = [ctypes.c_int]
                self._lib.xil_probe_read.restype = ctypes.c_double
        i = self._probe_index.get(name)
        if i is None:
            return None
        if self._has_single:
            return float(self._lib.xil_probe_read(i))
        return self.probes().get(name)

    def probes(self) -> dict[str, float]:
        names = self.probe_names
        self._lib.xil_probe_read_all(self._probe_buf, len(names))
        return dict(zip(names, self._probe_buf))

    # ------------------------------------------------------------------ task trace
    def address_delta(self) -> int:
        """Runtime minus link address of the DLL (for symbol lookup)."""
        from ..tasktrace import read_symbols

        anchor = ctypes.cast(self._lib.xil_abi_version, ctypes.c_void_p).value or 0
        for addr, name in read_symbols(self.lib_path).items():
            if name == "xil_abi_version":
                return anchor - addr
        return 0

    def task_trace_enable(self, on: bool) -> None:
        if self.has_task_trace:
            self._lib.xil_task_trace_enable(int(on))

    def task_trace_read(self) -> list[tuple]:
        """Drain task events: (task, callback, t_start_us, t_end_us, planned_ms, interval, host_ns)."""
        if not self.has_task_trace:
            return []
        out = []
        buf = self._trace_buf
        while True:
            n = self._lib.xil_task_trace_read(buf, 4096)
            if n <= 0:
                break
            flat = buf[: 7 * n]
            out.extend(tuple(flat[7 * i: 7 * i + 7]) for i in range(n))
            if n < 4096:
                break
        return out

    def task_trace_dropped(self) -> int:
        return int(self._lib.xil_task_trace_dropped()) if self.has_task_trace else 0

    # ------------------------------------------------------------------ teardown
    def close(self) -> None:
        if self._lib is None:
            return
        handle = self._lib._handle
        self._lib = None
        if sys.platform == "win32":
            ctypes.windll.kernel32.FreeLibrary.argtypes = [ctypes.c_void_p]
            ctypes.windll.kernel32.FreeLibrary(handle)
            try:
                self._copy.unlink()
            except OSError:
                pass

    def __del__(self):  # pragma: no cover
        try:
            self.close()
        except Exception:
            pass

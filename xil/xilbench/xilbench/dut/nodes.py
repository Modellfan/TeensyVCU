"""DUT adapters as bench nodes.

* :class:`NativeDut`  - firmware compiled for the PC (SIL). All interfaces are
  wrapped: CAN controllers, GPIO, serial console, EEPROM.
* :class:`ExternalDut` - the real ECU (HIL). It talks on the real buses; this
  node only offers an optional serial console connection for observation.
"""

from __future__ import annotations

import collections
import threading
from dataclasses import dataclass
from typing import Callable

from ..can import CanFrame
from ..linebuffer import LineBuffer
from ..node import Node
from ..tasktrace import TaskTrace, read_symbols
from .native import NativeFirmware


@dataclass
class PinLink:
    """Connects a firmware pin to a named bench IO signal.

    direction "out": firmware output -> io[signal]
    direction "in" : io[signal] -> firmware input (None/missing = floating)
    """

    pin: int
    signal: str
    direction: str  # "in" | "out"
    invert: bool = False


class NativeDut(Node):
    def __init__(
        self,
        name: str,
        lib_factory: Callable[[], str],
        bus_map: dict[str, int],
        pins: list[PinLink] | None = None,
        serial_port: int = 0,
        loop_period_us: int = 100,
        probe_prefix: str = "",
        boot_delay_ms: float = 0.0,
    ):
        super().__init__(name)
        self.lib_factory = lib_factory
        self.bus_map = bus_map
        self.buses = tuple(bus_map)
        self.pins = pins or []
        self.serial_port = serial_port
        self.loop_period_us = loop_period_us
        self.probe_prefix = probe_prefix
        self.fw: NativeFirmware | None = None
        self.console = LineBuffer()
        self._partial = ""
        self.eeprom_image: bytes | None = None
        self.powered = True
        self._probe_cache: dict[str, float] = {}
        self._probe_t = -1.0
        self._boot_left_ms = 0.0
        self._fw_epoch = 0.0
        self.task_trace = TaskTrace()
        self.add_param("boot_delay_ms", boot_delay_ms, unit="ms", min=0, max=5000,
                       desc="Time from reset to setup(); outputs are low meanwhile (Teensy 4: ~300 ms USB init)")
        self.add_param("task_trace", True, kind="bool",
                       desc="Record task runs of the instrumented scheduler (Task timing view)",
                       on_change=lambda v: self.fw and self.fw.task_trace_enable(v))
        self.add_param("power", True, kind="bool", group="control", desc="Supply of the ECU (off = power loss)",
                       on_change=self._on_power)
        self.add_param("power_cycle", None, kind="action", group="control",
                       desc="Reset the ECU, EEPROM content is kept", on_change=lambda _: self.power_cycle())
        self.add_param("erase_eeprom", None, kind="action", group="faults",
                       desc="Erase EEPROM image (takes effect on next power cycle)",
                       on_change=lambda _: self._erase_eeprom())
        for bus in bus_map:
            self.add_param(f"can_begin_error_{bus}", 0, kind="int", group="faults",
                           desc=f"Error code returned by CAN begin() on {bus} (next power cycle)")
            self.add_param(f"tx_blocked_{bus}", False, kind="bool", group="faults",
                           desc=f"No ACK on {bus}: TX buffer fills up",
                           on_change=lambda v, b=bus: self.fw and self.fw.can_set_tx_blocked(self.bus_map[b], v))
        self.boot()

    # ---------------------------------------------------------------- lifecycle
    def boot(self) -> None:
        if self.fw is not None:
            self.eeprom_image = self.fw.eeprom_get()
            self.fw.close()
        self.fw = NativeFirmware(self.lib_factory(), loop_period_us=self.loop_period_us)
        if self.eeprom_image is not None:
            self.fw.eeprom_set(self.eeprom_image)
        self.task_trace.reset()
        if self.fw.has_task_trace:
            self.fw.task_trace_enable(bool(self.params["task_trace"].value))
            self.task_trace.set_symbols(read_symbols(self.fw.lib_path), self.fw.address_delta())
        if self.bench is not None:
            self.fw.set_yield_callback(self._on_yield)
        for bus, idx in self.bus_map.items():
            code = self.params[f"can_begin_error_{bus}"].value
            if code:
                self.fw.can_set_begin_error(idx, code)
            if self.params[f"tx_blocked_{bus}"].value:
                self.fw.can_set_tx_blocked(idx, True)
        # The firmware clock starts at 0 like a real boot, independent of bench time.
        self._probe_t = -1.0
        delay = self.params["boot_delay_ms"].value if self.bench is not None else 0.0
        if delay > 0:
            self._boot_left_ms = delay
            self._outputs_low()
        else:
            self._start_firmware()

    def _start_firmware(self) -> None:
        self._boot_left_ms = 0.0
        # bench time at which the firmware clock reads 0 (frame time stamps -> bench time)
        self._fw_epoch = (self.bench.t if self.bench is not None else 0.0) - self.fw.time_us / 1e6
        self._sync_inputs()
        self.fw.setup()
        self._collect_outputs()

    def _outputs_low(self) -> None:
        if self.bench is None:
            return
        for link in self.pins:
            if link.direction == "out":
                self.bench.io[link.signal] = 1 if link.invert else 0

    def attach(self, bench) -> None:
        super().attach(bench)
        if self.fw is not None:
            self.fw.set_yield_callback(self._on_yield)

    def power_cycle(self) -> None:
        self.log("--- power cycle ---")
        self.boot()

    def _on_power(self, on: bool) -> None:
        if on and not self.powered:
            self.powered = True
            self.boot()
        elif not on:
            self.powered = False
            self.log("--- power off ---")
            self._outputs_low()  # outputs drop to 0 without supply

    def _erase_eeprom(self) -> None:
        self.eeprom_image = b"\xff" * len(self.fw.eeprom_get()) if self.fw else None
        if self.fw:
            self.fw.eeprom_set(self.eeprom_image)

    def log(self, text: str) -> None:
        self.console.append(f"[{self.t:9.3f}] {text}")

    # ---------------------------------------------------------------- IO
    def _sync_inputs(self) -> None:
        if self.bench is None or self.fw is None:
            return
        for link in self.pins:
            if link.direction == "in":
                v = self.bench.io.get(link.signal)
                if v is None:
                    self.fw.pin_set_input(link.pin, None)
                else:
                    self.fw.pin_set_input(link.pin, (not v) if link.invert else v)

    def _collect_outputs(self) -> None:
        if self.bench is None or self.fw is None:
            return
        for link in self.pins:
            if link.direction == "out":
                v = self.fw.pin_output(link.pin)
                self.bench.io[link.signal] = (1 - v) if link.invert else v

    def _drain_tx(self) -> None:
        for bus, idx in self.bus_map.items():
            for f in self.fw.can_pop_all(idx):
                t = round(self._fw_epoch + f.t, 6)
                self.bench.send(CanFrame(f.id, f.data, ext=f.ext, rtr=f.rtr, t=t), bus=bus, src=self.name)

    def _drain_serial(self) -> None:
        text = self.fw.serial_read(self.serial_port)
        if not text:
            return
        text = self._partial + text.replace("\r", "")
        lines = text.split("\n")
        self._partial = lines.pop()
        for ln in lines:
            self.console.append(f"[{self.t:9.3f}] {ln}")

    # ---------------------------------------------------------------- node hooks
    def on_frame(self, frame: CanFrame) -> None:
        if self.powered and self.fw is not None and self.fw.started:
            self.fw.can_push(self.bus_map[frame.bus], frame)

    def step(self, t: float, dt: float) -> None:
        if not self.powered or self.fw is None:
            return
        if not self.fw.started:
            self._boot_left_ms -= dt * 1000.0
            if self._boot_left_ms <= 1e-9:
                self._start_firmware()
            return
        self._sync_inputs()
        self.fw.run_us(int(round(dt * 1e6)))
        self._collect_outputs()
        self._drain_tx()
        self._drain_serial()
        self._drain_tasks()

    def _drain_tasks(self) -> None:
        events = self.fw.task_trace_read()
        if not events:
            return
        ep, tr = self._fw_epoch, self.task_trace
        rec = self.bench.recorder if self.bench is not None else None
        for task, cb, t0, t1, planned, interval, ns in events:
            s0, s1, sp = ep + t0 / 1e6, ep + t1 / 1e6, ep + planned / 1e3
            tr.add(task, cb, s0, s1, sp, interval, ns)
            if rec is not None:
                st = tr.tasks[task]
                rec.task(self.name, task, st.name, st.callback, interval, s0, s1, sp, ns)
        tr.dropped = self.fw.task_trace_dropped()

    def _on_yield(self, now_us: int) -> None:
        # Firmware blocks (delay / busy wait): keep the rest of the world running.
        bench = self.bench
        if bench is None:
            return
        self._collect_outputs()
        self._drain_tx()
        bench.advance_models(now_us / 1e6, exclude=self)
        self._sync_inputs()

    def close(self) -> None:
        if self.fw is not None:
            self.fw.close()

    def persistent_state(self) -> dict:
        """State that survives a reset (start state of a recorded run)."""
        return {"eeprom": self.eeprom_image.hex() if self.eeprom_image is not None else None}

    def restore_persistent_state(self, st: dict) -> None:
        img = st.get("eeprom")
        if img and self.fw is not None:
            self.eeprom_image = bytes.fromhex(img)
            self.fw.eeprom_set(self.eeprom_image)  # boot() reads it back from the firmware

    def write_console(self, text: str) -> None:
        if self.bench is not None:
            self.bench.log_input({"kind": "console", "node": self.name, "text": text})
        if self.fw is not None:
            self.log(f"> {text.strip()}")
            self.fw.serial_write(text if text.endswith("\n") else text + "\n", self.serial_port)

    def signals(self) -> dict:
        if self.fw is None or not self.powered:
            return {"powered": 0}
        if self._probe_t != self.t:  # cache per tick: probes are cheap but many
            self._probe_cache = self.fw.probes()
            self._probe_t = self.t
        out = {"powered": 1, "booting": int(not self.fw.started), "fw_time": self.fw.time_us / 1e6}
        out.update({self.probe_prefix + k: v for k, v in self._probe_cache.items()})
        for bus, idx in self.bus_map.items():
            st = self.fw.can_stats(idx)
            out[f"can.{bus}.rx_dropped"] = st["rx_dropped"]
            out[f"can.{bus}.tx_rejected"] = st["tx_rejected"]
        return out

    def read_fast(self, key: str):
        """Single probe value without building all signals (None if unknown)."""
        if self.fw is None or not self.powered or not self.fw.started:
            return None
        if self.probe_prefix and not key.startswith(self.probe_prefix):
            return None
        return self.fw.probe(key[len(self.probe_prefix):])

    def reset(self) -> None:
        self.boot()


class ExternalDut(Node):
    """Real ECU on real buses (HIL). Optionally watches its serial console."""

    def __init__(self, name: str, buses: tuple[str, ...], serial_port: str | None = None, baud: int = 115200):
        super().__init__(name)
        self.buses = buses
        self.console = LineBuffer()
        self._ser = None
        self._lock = threading.Lock()
        self.last_rx: dict[str, float] = {}
        if serial_port:
            import serial  # pyserial

            self._ser = serial.Serial(serial_port, baud, timeout=0)

    def on_frame(self, frame: CanFrame) -> None:
        if frame.src == "__wire__":
            self.last_rx[frame.bus] = frame.t

    def step(self, t: float, dt: float) -> None:
        if self._ser is None:
            return
        data = self._ser.read(4096)
        if data:
            for ln in data.decode("utf-8", errors="replace").replace("\r", "").split("\n"):
                if ln:
                    self.console.append(f"[{t:9.3f}] {ln}")

    def write_console(self, text: str) -> None:
        if self.bench is not None:
            self.bench.log_input({"kind": "console", "node": self.name, "text": text})
        if self._ser is not None:
            self.console.append(f"[{self.t:9.3f}] > {text.strip()}")
            self._ser.write((text.strip() + "\n").encode())

    def signals(self) -> dict:
        return {f"last_rx.{k}": v for k, v in self.last_rx.items()}

"""Isabellenhuette IVT-S current/voltage sensor emulation (bus "shunt").

Result frames 0x521..0x528 (DB0 mux, DB1 status|counter, DB2..5 value) and the
command/response protocol 0x411/0x511 used by Shunt_IVTS::configure_shunt().
Default state = already configured by the firmware ('cs' command): cyclic,
little-endian results, RUN mode. Raw sign: positive current = discharge
(the firmware flips it so that charge is positive).
"""

from __future__ import annotations

import random

from xilbench.node import Node, Periodic

from ..protocol import IVT_CMD_ID, IVT_RESP_ID, IVT_RESULT_IDS, ivt_result
from .hv_circuit import HvCircuit

CHANNELS = ["I", "U1", "U2", "U3", "T", "W", "As", "Wh"]
DEFAULT_INTERVAL_MS = {"I": 10, "U1": 20, "U2": 20, "U3": 20, "T": 100, "W": 20, "As": 100, "Wh": 100}


class IvtShunt(Node):
    buses = ("shunt",)

    def __init__(self, hv: HvCircuit, name: str = "shunt"):
        super().__init__(name)
        self.hv = hv
        self.rnd = random.Random(7)
        self.add_param("run", True, kind="bool", group="control", desc="Measurement mode RUN (False = STOP)")
        self.add_param("little_endian", True, kind="bool",
                       desc="Result byte order (True after firmware 'cs' configuration, factory default is big endian)")
        self.add_param("temperature_c", 25.0, unit="degC", min=-40, max=150, group="control", desc="Shunt temperature")
        self.add_param("current_offset_a", 0.0, unit="A", min=-600, max=600, group="faults", desc="Current offset error")
        self.add_param("current_gain", 1.0, min=0, max=2, group="faults", desc="Current gain error")
        self.add_param("current_noise_a", 0.05, unit="A", min=0, max=20, desc="Current noise (1 sigma)")
        self.add_param("as_counter_start", 0.0, unit="As", min=-1e7, max=1e7,
                       desc="Ah counter value at shunt power-up (shunt not reset together with the BMS)")
        self.add_param("wh_counter_start", 0.0, unit="Wh", min=-2.2e9, max=2.2e9,
                       desc="Wh counter value at shunt power-up (raw, discharge positive; sent modulo 2^32)")
        self.add_param("silent", False, kind="bool", group="faults", desc="Shunt stops sending (timeout)")
        self.add_param("silent_channel", "none", kind="enum", group="faults",
                       options={c: c for c in ["none"] + CHANNELS}, desc="Only this result message stops")
        self.add_param("status_fault_channel", "none", kind="enum", group="faults",
                       options={c: c for c in ["none"] + CHANNELS}, desc="Channel with status error bits")
        self.add_param("status_fault_nibble", 4, kind="int", group="faults",
                       desc="Status nibble: 1=OCS 2=out of range 4=any meas. error 8=system error")
        self.add_param("response_delay_ms", 5.0, unit="ms", min=0, max=1000,
                       desc="Answer delay for SET_MODE / CONFIG commands")
        self.add_param("store_delay_ms", 800.0, unit="ms", min=0, max=3000,
                       desc="Answer delay for STORE (datasheet: up to ~1 s, no other commands meanwhile)")
        self.add_param("power_cycle", None, kind="action", group="control", desc="Shunt power cycle (counters reset)",
                       on_change=lambda _: self.reset())
        self.reset()

    def reset(self) -> None:
        self.rnd = random.Random(7)  # same noise after every reset (reproducible runs)
        self.cyc = {c: Periodic(DEFAULT_INTERVAL_MS[c] / 1000.0, phase_s=0.003 + 0.001 * i)
                    for i, c in enumerate(CHANNELS)}
        self.counter = {c: 0 for c in CHANNELS}
        self.as_count = self.p("as_counter_start")
        self.wh_count = self.p("wh_counter_start")
        self.mode_run = bool(self.p("run"))
        self.startup_run = True
        self.commands_seen: list[str] = []
        self._pending: list[tuple[float, bytes]] = []

    # ---------------------------------------------------------------- command protocol
    def on_frame(self, frame) -> None:
        if frame.id != IVT_CMD_ID or len(frame.data) < 1:
            return
        d = frame.data
        mux = d[0]
        if mux == 0x34:  # SET_MODE
            self.mode_run = d[1] == 0x01 if len(d) > 1 else self.mode_run
            self.params["run"].value = self.mode_run
            self.startup_run = d[2] == 0x01 if len(d) > 2 else self.startup_run
            self._respond(bytes([0xB4]) + bytes(d[1:8]).ljust(7, b"\0"))
            self.commands_seen.append(f"SET_MODE run={self.mode_run}")
        elif 0x20 <= mux <= 0x27:  # SET CONFIG RESULT
            ch = CHANNELS[mux - 0x20]
            if self.mode_run:
                self.commands_seen.append(f"CONFIG {ch} rejected (RUN)")
                return  # only allowed in STOP mode: no answer
            interval = (d[2] << 8) | d[3]
            self.cyc[ch].period = interval / 1000.0 if (d[1] & 0x0F) == 0x02 else 0.0
            if d[1] & 0x40:
                self.params["little_endian"].value = True
            self._respond(bytes([0xA0 + (mux - 0x20)]) + bytes(d[1:8]).ljust(7, b"\0"))
            self.commands_seen.append(f"CONFIG {ch} {interval} ms")
        elif mux == 0x32:  # STORE
            if not self.mode_run:
                self._respond(bytes([0xB2]) + bytes(7), self.p("store_delay_ms"))
                self.commands_seen.append("STORE")

    def _respond(self, data: bytes, delay_ms: float | None = None) -> None:
        delay = self.p("response_delay_ms") if delay_ms is None else delay_ms
        self._pending.append((self.t + delay / 1000.0, data[:8]))

    # ---------------------------------------------------------------- cyclic results
    def step(self, t: float, dt: float) -> None:
        i = self.hv.i_batt
        self.as_count += i * dt  # discharge counts up (raw)
        self.wh_count += i * self.hv.battery_terminal_voltage() * dt / 3600.0
        if self._pending:
            due = [p for p in self._pending if p[0] <= t + 1e-9]
            self._pending = [p for p in self._pending if p[0] > t + 1e-9]
            for _, data in due:
                self.send("shunt", IVT_RESP_ID, data)
        if not self.mode_run or self.p("silent"):
            return
        values = {
            "I": (i * self.p("current_gain") + self.p("current_offset_a") + self.rnd.gauss(0, self.p("current_noise_a"))) * 1000.0,
            "U1": self.hv.battery_terminal_voltage() * 1000.0,
            "U2": self.hv.dclink_voltage() * 1000.0,
            "U3": 0.0,
            "T": self.p("temperature_c") * 10.0,
            "W": i * self.hv.battery_terminal_voltage(),
            "As": self.as_count,
            "Wh": self.wh_count,
        }
        le = bool(self.p("little_endian"))
        fault_ch = self.p("status_fault_channel")
        for idx, ch in enumerate(CHANNELS):
            if not self.cyc[ch].due(t) or self.p("silent_channel") == ch:
                continue
            status = self.p("status_fault_nibble") if fault_ch == ch else 0
            self.counter[ch] = (self.counter[ch] + 1) & 0x0F
            self.send("shunt", IVT_RESULT_IDS[ch], ivt_result(idx, self.counter[ch], status, round(values[ch]), le))

    def signals(self) -> dict:
        return {"run": int(self.mode_run), "as_counter": round(self.as_count, 1), "wh_counter": round(self.wh_count, 2),
                "little_endian": int(bool(self.p("little_endian"))),
                "last_command": self.commands_seen[-1] if self.commands_seen else ""}

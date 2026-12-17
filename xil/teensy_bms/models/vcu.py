"""VCU emulation on bus "vcu" (role of the ZombieVerter VCU).

Sends BMS_VCU 0x437 and decodes the BMS status frames 0x41A..0x41E, 0x420 and 0x421. Disable
this node when a real VCU is connected to the vcu bus.
"""

from __future__ import annotations

from xilbench.node import Node, Periodic

from ..protocol import (BMS_MSG_ENERGY_COUNTERS, BMS_MSG_FIRMWARE_INFO, BMS_MSG_HMI, BMS_MSG_LIMITS, BMS_MSG_SOC, BMS_MSG_VOLTAGE, BMS_MSG_CELL_TEMP,
                        BMS_VCU_MSG_ID, VEHICLE_STATES, decode_bms_frame, decode_firmware_info,
                        encode_vcu_command)

RX_IDS = {BMS_MSG_VOLTAGE: "voltage", BMS_MSG_CELL_TEMP: "temp", BMS_MSG_LIMITS: "limits", BMS_MSG_SOC: "soc",
          BMS_MSG_HMI: "hmi", BMS_MSG_ENERGY_COUNTERS: "energy"}


class VcuSim(Node):
    buses = ("vcu",)

    def __init__(self, name: str = "vcu"):
        super().__init__(name)
        self.add_param("transmit", True, kind="bool", group="control", desc="Send BMS_VCU (False = VCU silent)")
        self.add_param("vehicle_state", 1, kind="enum", group="control",
                       options={k: v for k, v in VEHICLE_STATES.items()}, desc="VehicleOperatingMode byte 0")
        self.add_param("close_contactors", False, kind="bool", group="control", desc="RequestContactorClose")
        self.add_param("shutdown", False, kind="bool", group="control", desc="RequestBMSShutdown")
        self.add_param("period_ms", 100.0, unit="ms", min=5, max=2000, desc="Cycle time of 0x437")
        self.add_param("crc_corrupt", False, kind="bool", group="faults", desc="Send wrong CRC")
        self.add_param("counter_frozen", False, kind="bool", group="faults", desc="Rolling counter does not change")
        self.add_param("wrong_dlc", False, kind="bool", group="faults", desc="Send 0x437 with DLC 7")
        self.add_param("raw_state_override", -1, kind="int", group="faults",
                       desc="Raw byte 0 value (e.g. 200 = undefined state); -1 = off")
        self.reset()

    def reset(self) -> None:
        self.cyc = Periodic(self.p("period_ms") / 1000.0, phase_s=0.005)
        self.counter = 0
        self.rx: dict[str, dict] = {}
        self.rx_t: dict[int, float] = {}
        self.rx_period: dict[int, float] = {}
        self.crc_errors = 0
        self.counter_errors = 0
        self._last_ctr: dict[int, int] = {}
        self.sent = 0

    def step(self, t: float, dt: float) -> None:
        self.cyc.period = self.p("period_ms") / 1000.0
        if not self.p("transmit") or not self.cyc.due(t):
            return
        state = self.p("vehicle_state") if self.p("raw_state_override") < 0 else self.p("raw_state_override")
        data = encode_vcu_command(state, self.p("shutdown"), self.p("close_contactors"), self.counter)
        if self.p("crc_corrupt"):
            data = data[:7] + bytes([data[7] ^ 0xFF])
        if self.p("wrong_dlc"):
            data = data[:7]
        self.send("vcu", BMS_VCU_MSG_ID, data)
        self.sent += 1
        if not self.p("counter_frozen"):
            self.counter = (self.counter + 1) & 0x0F

    def on_frame(self, frame) -> None:
        if frame.id == BMS_MSG_FIRMWARE_INFO:
            dec = decode_firmware_info(frame.data)
            if dec is not None:
                self.rx["firmware"] = dec
            return
        name = RX_IDS.get(frame.id)
        if name is None:
            return
        dec = decode_bms_frame(frame.id, frame.data)
        if dec is None:
            return
        if not dec["crc_ok"]:
            self.crc_errors += 1
        last = self._last_ctr.get(frame.id)
        if last is not None and dec["counter"] != ((last + 1) & 0x0F):
            self.counter_errors += 1
        self._last_ctr[frame.id] = dec["counter"]
        prev = self.rx_t.get(frame.id)
        if prev is not None:
            p = frame.t - prev
            self.rx_period[frame.id] = p if frame.id not in self.rx_period else 0.8 * self.rx_period[frame.id] + 0.2 * p
        self.rx_t[frame.id] = frame.t
        self.rx[name] = dec

    def bms_alive(self, timeout: float = 0.3) -> bool:
        return bool(self.rx_t) and all(self.t - t < timeout for t in self.rx_t.values())

    def signals(self) -> dict:
        out = {"sent": self.sent, "crc_errors": self.crc_errors, "counter_errors": self.counter_errors,
               "bms_alive": int(self.bms_alive())}
        for name, dec in self.rx.items():
            for k, v in dec.items():
                out[f"rx.{name}.{k}"] = v
        for cid, p in self.rx_period.items():
            out[f"period_ms.{cid:03X}"] = round(p * 1000, 1)
        return out

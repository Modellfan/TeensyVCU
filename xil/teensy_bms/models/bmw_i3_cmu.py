"""BMW i3 CMU (cell monitoring unit) emulation, all modules of the pack (bus "battery").

Each CMU answers a valid poll 0x080|id with seven frames, layout per
src/bms/battery i3/module.cpp:

  0x100|id  cmuError (bits 0-31), balance direction (32-43), counter (52-55), CRC
  0x120..0x150|id  3 cells each: 15 bit mV + balance bit, counter, CRC
  0x160|id  module voltage 16 bit mV, counter, CRC
  0x170|id  4 NTC + internal temperature (degC + 40), counter, CRC

ASSUMPTION (to be confirmed with a real pack trace): CMUs answer every poll
with the full set; with poll byte 3 = 0x00 (start-up) only the status frame.
"""

from __future__ import annotations

from xilbench.node import Node

from ..protocol import i3_check, i3_seal, put_bits
from .pack import PackModel

FRAME_TYPES = ["status", "v0", "v1", "v2", "v3", "total", "temp"]


class BmwI3Cmus(Node):
    buses = ("battery",)

    def __init__(self, pack: PackModel, name: str = "cmu"):
        super().__init__(name)
        self.pack = pack
        n = len(pack.module_ids)
        self.add_param("reply_in_startup", False, kind="bool",
                       desc="Send measurements also for start-up polls (byte3 = 0x00)")
        self.add_param("check_poll_crc", True, kind="bool", desc="Ignore polls with a wrong CRC")
        self.add_param("fault_module", 0, kind="int", min=0, max=n - 1, group="faults",
                       desc="Module index (0..n-1) the faults below apply to")
        self.add_param("silent", False, kind="bool", group="faults", desc="Selected CMU does not answer")
        self.add_param("all_silent", False, kind="bool", group="faults", desc="No CMU answers (battery CAN lost)")
        self.add_param("crc_corrupt", False, kind="bool", group="faults", desc="Selected CMU sends wrong CRCs")
        self.add_param("cmu_error", 0, kind="int", group="faults", desc="cmuError value of the selected CMU")
        self.add_param("drop_frame", "none", kind="enum", group="faults",
                       options={k: k for k in ["none"] + FRAME_TYPES}, desc="Selected CMU never sends this frame")
        self.add_param("module_v_offset", 0.0, unit="V", min=-60, max=60, group="faults",
                       desc="Error of the reported module total voltage")
        self.add_param("internal_temp_offset", 0.0, unit="K", min=-100, max=150, group="faults",
                       desc="Offset of the CMU internal temperature")
        self.add_param("ntc_offset", 0.0, unit="K", min=-150, max=150, group="faults",
                       desc="Offset of all 4 NTC readings of the selected module")
        self.add_param("balance_hysteresis_v", 0.005, unit="V", min=0, max=0.1,
                       desc="CMU balances cells above target + hysteresis")
        self.reset()

    def reset(self) -> None:
        n = len(self.pack.module_ids)
        self.counter = [0] * n
        self.last_poll = [-1.0] * n
        self.polls_ok = [0] * n
        self.polls_bad_crc = [0] * n
        self.balance_req = [False] * n
        self.balance_target = [0.0] * n
        self.last_poll_bytes = [""] * n

    def _index_of(self, can_id: int) -> int | None:
        try:
            return self.pack.module_ids.index(can_id)
        except ValueError:
            return None

    def on_frame(self, frame) -> None:
        if not (0x080 <= frame.id <= 0x08F) or len(frame.data) != 8:
            return
        m = self._index_of(frame.id & 0x0F)
        if m is None:
            return  # no module with this ID in the pack
        if self.p("check_poll_crc") and not i3_check(frame.id, frame.data):
            self.polls_bad_crc[m] += 1
            return
        self.polls_ok[m] += 1
        self.last_poll[m] = frame.t
        self.last_poll_bytes[m] = frame.data.hex(" ").upper()
        d = frame.data
        startup = d[3] == 0x00
        self.balance_req[m] = bool(d[4] & 0x08)
        self.balance_target[m] = (d[0] | (d[1] << 8)) / 1000.0
        if self.p("all_silent") or (self.p("silent") and m == self.p("fault_module")):
            return
        self._reply(m, measurements=(not startup) or self.p("reply_in_startup"))

    def step(self, t: float, dt: float) -> None:
        hyst = self.p("balance_hysteresis_v")
        for m, row in enumerate(self.pack.cells):
            alive = self.last_poll[m] >= 0 and (t - self.last_poll[m]) < 1.0
            for c in row:
                c.balancing = bool(alive and self.balance_req[m] and c.v > self.balance_target[m] + hyst)

    def _reply(self, m: int, measurements: bool) -> None:
        mid = self.pack.module_ids[m]
        self.counter[m] = (self.counter[m] + 1) & 0x0F
        ctr = self.counter[m]
        is_fault = m == self.p("fault_module")
        drop = self.p("drop_frame") if is_fault else "none"
        cells = self.pack.cells[m]

        def emit(kind: str, can_id: int, word: int) -> None:
            if drop == kind:
                return
            word = put_bits(word, ctr, 52, 4)
            data = i3_seal(can_id, word.to_bytes(8, "little")[:7])
            if is_fault and self.p("crc_corrupt"):
                data = data[:7] + bytes([data[7] ^ 0x5A])
            self.send("battery", can_id, data)

        # status / balance direction
        w = put_bits(0, self.p("cmu_error") if is_fault else 0, 0, 32)
        for ci, c in enumerate(cells):
            w = put_bits(w, 1 if c.balancing else 0, 32 + ci, 1)
        emit("status", 0x100 | mid, w)
        if not measurements:
            return
        for grp in range(4):
            w = 0
            for k in range(3):
                ci = grp * 3 + k
                mv = int(round(max(0.0, self.pack.measured_cell_v(m, ci)) * 1000))
                w = put_bits(w, min(mv, 0x7FFF), 16 * k, 15)
                w = put_bits(w, 1 if cells[ci].balancing else 0, 16 * k + 15, 1)
            emit(f"v{grp}", (0x120 + 0x10 * grp) | mid, w)
        total = sum(self.pack.measured_cell_v(m, ci) for ci in range(len(cells)))
        if is_fault:
            total += self.p("module_v_offset")
        emit("total", 0x160 | mid, put_bits(0, int(round(max(0.0, total) * 1000)) & 0xFFFF, 0, 16))
        temps = self.pack.module_sensor_temps(m)
        ntc_off = self.p("ntc_offset") if is_fault else 0.0
        w = 0
        for k, tc in enumerate(temps):
            w = put_bits(w, int(round(min(215, max(-40, tc + ntc_off)) + 40)), 8 * k, 8)
        t_int = self.pack.temp[m] + 5.0 + (self.p("internal_temp_offset") if is_fault else 0.0)
        w = put_bits(w, int(round(min(215, max(-40, t_int)) + 40)), 32, 8)
        emit("temp", 0x170 | mid, w)

    def signals(self) -> dict:
        out = {}
        for m, mid in enumerate(self.pack.module_ids):
            out[f"m{m}.polls"] = self.polls_ok[m]
            out[f"m{m}.bad_crc_polls"] = self.polls_bad_crc[m]
            out[f"m{m}.balance_req"] = int(self.balance_req[m])
            out[f"m{m}.balance_target"] = round(self.balance_target[m], 3)
            out[f"m{m}.last_poll"] = self.last_poll_bytes[m]
        return out

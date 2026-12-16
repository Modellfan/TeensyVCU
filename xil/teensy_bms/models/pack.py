"""Battery pack model: BMW i3 94 Ah modules (Samsung SDI NMC), 12 cells each.

Per cell: SOC, capacity, OCV(SOC), series resistance R0(SOC, T) and one RC
branch. Per module: lumped thermal mass, 4 NTC sensors, CMU internal
temperature, passive balancing (bleed resistor per cell).

Sign convention of the model: pack current I > 0 means DISCHARGE.
All values are plausible engineering assumptions, not measured data; they are
listed in xil/teensy_bms/README.md ("Model assumptions") for review.
"""

from __future__ import annotations

import random
from bisect import bisect_left

from xilbench.node import Node

# OCV curve: derived from the firmware SOC table, 25 degC column
# (src/utils/soc_lookup.h), extended below 3.40 V. (SOC %, V)
OCV_POINTS = [
    (0.0, 3.30), (2.0, 3.40), (5.35, 3.45), (11.19, 3.50), (17.14, 3.55), (26.50, 3.60), (42.57, 3.65),
    (53.20, 3.70), (59.87, 3.75), (67.21, 3.80), (73.52, 3.85), (79.20, 3.90), (84.17, 3.95), (89.03, 4.00),
    (93.36, 4.05), (97.56, 4.10), (100.0, 4.15),
]
# R0 [mOhm] at 294 A from src/utils/resistance_lookup.h, axes sorted ascending here.
R_SOC = [5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100]
R_TEMP = [-25, -10, 25, 40]
R_TABLE_294 = [  # rows = R_SOC ascending
    [48.00, 22.52, 3.79, 1.51], [39.36, 14.63, 1.88, 0.90], [19.61, 6.47, 1.03, 0.75], [10.69, 3.72, 0.91, 0.67],
    [5.44, 3.24, 0.88, 0.65], [5.09, 2.98, 0.90, 0.67], [4.71, 2.89, 0.91, 0.70], [4.54, 2.81, 0.91, 0.71],
    [4.42, 2.77, 0.93, 0.72], [4.39, 2.76, 0.94, 0.73], [4.31, 2.77, 0.95, 0.74], [4.29, 2.77, 0.96, 0.75],
]


def interp(x: float, xs: list[float], ys: list[float]) -> float:
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    i = bisect_left(xs, x)
    f = (x - xs[i - 1]) / (xs[i] - xs[i - 1])
    return ys[i - 1] + f * (ys[i] - ys[i - 1])


_OCV_S = [p[0] for p in OCV_POINTS]
_OCV_V = [p[1] for p in OCV_POINTS]


def ocv_from_soc(soc_pct: float) -> float:
    return interp(soc_pct, _OCV_S, _OCV_V)


def soc_from_ocv(v: float) -> float:
    return interp(v, _OCV_V, _OCV_S)


def r0_mohm(soc_pct: float, temp_c: float) -> float:
    col = [interp(temp_c, R_TEMP, row) for row in R_TABLE_294]
    return interp(soc_pct, R_SOC, col)


class Cell:
    __slots__ = ("soc", "cap_as", "r_scale", "v_rc", "v", "balancing", "bleed_as", "r0")

    def __init__(self, soc: float, cap_as: float, r_scale: float):
        self.soc = soc  # percent
        self.cap_as = cap_as
        self.r_scale = r_scale
        self.v_rc = 0.0
        self.v = ocv_from_soc(soc)
        self.balancing = False
        self.bleed_as = 0.0
        self.r0 = 0.001


class PackModel(Node):
    """Electrical + thermal pack model. ``current_a`` is set by the HV circuit."""

    R1_OHM = 0.0004  # RC branch per cell
    TAU_S = 20.0
    BLEED_A = 0.12  # balancing current per cell (approx. 33 Ohm at 4 V)
    MODULE_HEAT_CAP = 12 * 2.1 * 1000.0  # J/K (12 cells x 2.1 kg x 1000 J/kgK)
    INTERCONNECT_OHM = 0.0008  # busbars + fuse + contactor contacts (whole pack)

    def __init__(self, name: str = "pack", module_ids=(0, 1, 2, 3, 5, 6, 7), cells_per_module: int = 12,
                 capacity_ah: float = 94.0, soc_pct: float = 60.0, ambient_c: float = 20.0, seed: int = 1):
        super().__init__(name)
        self.module_ids = list(module_ids)
        self.cpm = cells_per_module
        self.capacity_ah = capacity_ah
        self.seed = seed
        self.current_a = 0.0
        self.add_param("soc_init", soc_pct, unit="%", min=0, max=100, desc="SOC of all cells at reset")
        self.add_param("soc_spread", 1.0, unit="%", min=0, max=20, desc="Random SOC spread (+/-) at reset")
        self.add_param("cap_spread", 1.0, unit="%", min=0, max=20, desc="Random capacity spread (+/-) at reset")
        self.add_param("soh", 1.0, min=0.3, max=1.2, desc="Capacity factor at reset")
        self.add_param("ambient_c", ambient_c, unit="degC", min=-40, max=80, desc="Ambient temperature")
        self.add_param("cooling_w_per_k", 4.0, unit="W/K", min=0, max=200, desc="Heat transfer per module")
        self.add_param("set_all_soc", None, kind="action", group="control", desc="Set every cell to the given SOC [%]",
                       on_change=lambda v: self.set_soc(float(v)))
        self.add_param("set_all_temp", None, kind="action", group="control",
                       desc="Set every module to the given temperature [degC]",
                       on_change=lambda v: self.set_temp(float(v)))
        self.add_param("fault_cell_module", 0, kind="int", group="faults", desc="Module index (0..n-1) for cell faults")
        self.add_param("fault_cell_index", 0, kind="int", group="faults", desc="Cell index 0..11 for cell faults")
        self.add_param("fault_cell_soc_offset", 0.0, unit="%", min=-100, max=100, group="faults",
                       desc="Shift the SOC of the selected cell (applied once)", on_change=self._apply_soc_offset)
        self.add_param("fault_cell_v_offset", 0.0, unit="V", min=-3, max=3, group="faults",
                       desc="Measurement offset of the selected cell (CMU reading only)")
        self.add_param("fault_temp_module", 0, kind="int", group="faults", desc="Module index for temperature fault")
        self.add_param("fault_temp_offset", 0.0, unit="K", min=-100, max=100, group="faults",
                       desc="Real temperature offset of the selected module (heating/cooling)")
        self.reset()

    # ---------------------------------------------------------------- state
    def reset(self) -> None:
        rnd = random.Random(self.seed)
        self.cells: list[list[Cell]] = []
        self.temp: list[float] = []
        cap = self.capacity_ah * 3600.0 * self.p("soh")
        for _ in self.module_ids:
            row = []
            for _ in range(self.cpm):
                s = self.p("soc_init") + rnd.uniform(-1, 1) * self.p("soc_spread")
                c = cap * (1 + rnd.uniform(-1, 1) * self.p("cap_spread") / 100.0)
                row.append(Cell(min(100.0, max(0.0, s)), c, 1 + rnd.uniform(-0.05, 0.05)))
            self.cells.append(row)
            self.temp.append(self.p("ambient_c"))
        self.current_a = 0.0
        self._refresh_r0()
        self._update_voltages()

    def set_soc(self, soc: float) -> None:
        for row in self.cells:
            for c in row:
                c.soc = min(100.0, max(0.0, soc))
                c.v_rc = 0.0
        self._refresh_r0()
        self._update_voltages()

    def set_temp(self, t: float) -> None:
        self.temp = [t for _ in self.temp]
        self._refresh_r0()

    def _apply_soc_offset(self, off: float) -> None:
        m, c = self.p("fault_cell_module"), self.p("fault_cell_index")
        if 0 <= m < len(self.cells) and 0 <= c < self.cpm:
            cell = self.cells[m][c]
            cell.soc = min(100.0, max(0.0, cell.soc + off))
            self._update_voltages()

    # ---------------------------------------------------------------- electrical helpers
    def cell_r0(self, m: int, cell: Cell) -> float:
        return cell.r0  # cached, refreshed by _refresh_r0() (R0 changes slowly)

    def _refresh_r0(self) -> None:
        for m, row in enumerate(self.cells):
            for c in row:
                c.r0 = r0_mohm(c.soc, self.temp[m]) / 1000.0 * c.r_scale
        self._r_int = sum(c.r0 for row in self.cells for c in row) + self.INTERCONNECT_OHM
        self._r0_t = self.t

    def open_circuit_voltage(self) -> float:
        """Sum of (OCV - V_rc) = source voltage of the Thevenin equivalent."""
        return sum(ocv_from_soc(c.soc) - c.v_rc for row in self.cells for c in row)

    def internal_resistance(self) -> float:
        return self._r_int

    def _update_voltages(self) -> None:
        i = self.current_a
        for m, row in enumerate(self.cells):
            for c in row:
                c.v = ocv_from_soc(c.soc) - c.v_rc - i * self.cell_r0(m, c)

    # ---------------------------------------------------------------- simulation
    def step(self, t: float, dt: float) -> None:
        if t - self._r0_t >= 0.1 or t < self._r0_t:
            self._refresh_r0()
        i = self.current_a
        amb = self.p("ambient_c")
        h = self.p("cooling_w_per_k")
        fm, foff = self.p("fault_temp_module"), self.p("fault_temp_offset")
        for m, row in enumerate(self.cells):
            heat = 0.0
            for c in row:
                bleed = self.BLEED_A if c.balancing else 0.0
                i_cell = i + bleed
                c.soc -= i_cell * dt / c.cap_as * 100.0
                c.soc = min(100.0, max(0.0, c.soc))
                if bleed:
                    c.bleed_as += bleed * dt
                # RC branch: dv/dt = (I*R1 - v)/tau
                c.v_rc += (i * self.R1_OHM - c.v_rc) * dt / self.TAU_S
                heat += i * i * (c.r0 + self.R1_OHM) + bleed * 4.0
            target_amb = amb + (foff if m == fm else 0.0)
            self.temp[m] += (heat - h * (self.temp[m] - target_amb)) * dt / self.MODULE_HEAT_CAP
        self._update_voltages()

    # ---------------------------------------------------------------- readings for the CMU emulation
    def measured_cell_v(self, m: int, c: int) -> float:
        v = self.cells[m][c].v
        if m == self.p("fault_cell_module") and c == self.p("fault_cell_index"):
            v += self.p("fault_cell_v_offset")
        return v

    def module_sensor_temps(self, m: int) -> list[float]:
        t = self.temp[m]
        return [t - 0.5, t, t + 0.3, t + 0.8]

    # ---------------------------------------------------------------- signals
    def signals(self) -> dict:
        vs = [c.v for row in self.cells for c in row]
        socs = [c.soc for row in self.cells for c in row]
        out = {
            "current_a": round(self.current_a, 2),
            "voltage": round(sum(vs), 2),
            "ocv": round(self.open_circuit_voltage(), 2),
            "r_int_mohm": round(self.internal_resistance() * 1000, 2),
            "cell_v_min": round(min(vs), 4), "cell_v_max": round(max(vs), 4),
            "soc_min": round(min(socs), 2), "soc_max": round(max(socs), 2),
            "soc_avg": round(sum(socs) / len(socs), 3),
            "soc_frac": round(min(socs) / 100.0, 4),  # pack SOC limited by the weakest cell
            "temp_min": round(min(self.temp), 2), "temp_max": round(max(self.temp), 2),
            "n_modules": len(self.module_ids), "cells_per_module": self.cpm,
        }
        for m, row in enumerate(self.cells):
            out[f"m{m}.temp"] = round(self.temp[m], 2)
            out[f"m{m}.id"] = self.module_ids[m]
            for ci, c in enumerate(row):
                out[f"m{m}.c{ci}.v"] = round(c.v, 4)
                out[f"m{m}.c{ci}.soc"] = round(c.soc, 2)
                out[f"m{m}.c{ci}.bal"] = int(c.balancing)
        return out

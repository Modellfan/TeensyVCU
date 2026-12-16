"""High-voltage circuit: battery -> negative contactor -> {positive contactor ||
precharge contactor + resistor} -> DC link capacitor -> inverter / charger /
auxiliary load.

Digital IO (logical levels in ``bench.io``, 1 = active):
  pos_coil, pre_coil   firmware outputs (HIGH energises the coil)
  pos_fb, pre_fb       auxiliary contacts, 1 = contactor closed (pin LOW)
  neg_fb               negative contactor closed (pin LOW), negative contactor is
                       switched outside the BMS (ignition / external relay)
  supply_ok            coil supply present (pin LOW)
"""

from __future__ import annotations

from xilbench.node import Node

from .pack import PackModel


class ContactorPhys:
    """Mechanics of one contactor with fault injection."""

    def __init__(self, close_ms: float = 15.0, open_ms: float = 8.0):
        self.closed = False
        self.close_ms = close_ms
        self.open_ms = open_ms
        self._timer = 0.0
        self.cycles = 0
        self.max_break_current = 0.0
        self.break_count_under_load = 0

    def step(self, coil: bool, supply: bool, dt: float, welded: bool, fail_close: bool, current: float) -> None:
        energised = coil and supply and not fail_close
        if welded and self.closed:
            return
        if energised and not self.closed:
            self._timer += dt * 1000
            if self._timer >= self.close_ms:
                self.closed = True
                self.cycles += 1
                self._timer = 0.0
        elif not energised and self.closed:
            self._timer += dt * 1000
            if self._timer >= self.open_ms:
                self.closed = False
                self._timer = 0.0
                a = abs(current)
                self.max_break_current = max(self.max_break_current, a)
                if a > 2.0:
                    self.break_count_under_load += 1
        else:
            self._timer = 0.0


class HvCircuit(Node):
    def __init__(self, pack: PackModel, name: str = "hv"):
        super().__init__(name)
        self.pack = pack
        self.pos = ContactorPhys()
        self.pre = ContactorPhys()
        self.v_dc = 0.0
        self.i_batt = 0.0
        self.i_load = 0.0
        self.p_pre = 0.0
        self.t_pre = 25.0
        self.e_pre = 0.0
        # control
        self.add_param("neg_closed", True, kind="bool", group="control",
                       desc="Negative contactor closed (switched outside the BMS)")
        self.add_param("coil_supply", True, kind="bool", group="control", desc="Contactor coil supply present")
        self.add_param("drive_power_kw", 0.0, unit="kW", min=-150, max=250, group="control",
                       desc="Inverter DC power demand (+ motoring, - regen)")
        self.add_param("charge_current_a", 0.0, unit="A", min=0, max=250, group="control",
                       desc="Charger current into the DC link")
        self.add_param("aux_power_kw", 0.0, unit="kW", min=0, max=10, group="control",
                       desc="DC/DC + heater load on the DC link")
        # settings
        self.add_param("r_precharge_ohm", 50.0, unit="Ohm", min=1, max=1000, desc="Precharge resistor")
        self.add_param("c_dclink_uf", 1000.0, unit="uF", min=10, max=10000, desc="DC link capacitance")
        self.add_param("r_bleed_kohm", 50.0, unit="kOhm", min=1, max=10000, desc="DC link discharge resistor")
        self.add_param("load_min_voltage", 150.0, unit="V", min=0, max=400,
                       desc="Inverter / DC-DC under-voltage lockout")
        # faults
        for c in ("pos", "pre"):
            self.add_param(f"{c}_welded", False, kind="bool", group="faults", desc=f"{c} contactor welded closed")
            self.add_param(f"{c}_fail_close", False, kind="bool", group="faults", desc=f"{c} contactor does not close")
            self.add_param(f"{c}_fb_stuck", "none", kind="enum", group="faults",
                           options={"none": "none", "open": "open", "closed": "closed"},
                           desc=f"{c} auxiliary contact stuck")
        self.add_param("neg_fb_stuck", "none", kind="enum", group="faults",
                       options={"none": "none", "open": "open", "closed": "closed"}, desc="neg auxiliary contact stuck")
        self.add_param("dclink_short", False, kind="bool", group="faults",
                       desc="Short circuit (2 Ohm) on the DC link: precharge never completes")

    def reset(self) -> None:
        self.pos = ContactorPhys()
        self.pre = ContactorPhys()
        self.v_dc = 0.0
        self.i_batt = 0.0
        self.t_pre = 25.0
        self.e_pre = 0.0

    @staticmethod
    def _fb(actual: bool, stuck: str) -> int:
        if stuck == "open":
            return 0
        if stuck == "closed":
            return 1
        return int(actual)

    def step(self, t: float, dt: float) -> None:
        io = self.bench.io
        supply = bool(self.p("coil_supply"))
        self.pos.step(bool(io.get("pos_coil", 0)), supply, dt, self.p("pos_welded"), self.p("pos_fail_close"), self.i_batt)
        self.pre.step(bool(io.get("pre_coil", 0)), supply, dt, self.p("pre_welded"), self.p("pre_fail_close"), self.i_batt)
        neg = bool(self.p("neg_closed"))

        # Electrical: implicit Euler on the DC link node (stable for stiff paths).
        g_path = 0.0
        if neg:
            if self.pos.closed:
                g_path += 1.0 / 0.0002
            if self.pre.closed:
                g_path += 1.0 / self.p("r_precharge_ohm")
        v_oc = self.pack.open_circuit_voltage()
        r_int = self.pack.internal_resistance()
        g_eff = 1.0 / (r_int + 1.0 / g_path) if g_path > 0 else 0.0
        c = self.p("c_dclink_uf") * 1e-6
        g_bleed = 1.0 / (self.p("r_bleed_kohm") * 1000.0)
        if self.p("dclink_short"):
            g_bleed += 0.5

        # Load current: constant power above the under-voltage lockout
        v_est = max(self.v_dc, 1.0)
        i_load = 0.0
        if self.v_dc >= self.p("load_min_voltage"):
            i_load = (self.p("drive_power_kw") + self.p("aux_power_kw")) * 1000.0 / v_est
            i_load -= self.p("charge_current_a")
        self.i_load = i_load

        sub = 10
        h = dt / sub
        for _ in range(sub if dt > 0 else 0):
            self.v_dc = (self.v_dc * c / h + g_eff * v_oc - i_load) / (c / h + g_eff + g_bleed)
            if self.v_dc < 0:
                self.v_dc = 0.0
        self.i_batt = g_eff * (v_oc - self.v_dc)

        # Precharge resistor dissipation (only when the positive path is open)
        if self.pre.closed and neg and not self.pos.closed:
            i_pre = self.i_batt
        elif self.pre.closed and neg and self.pos.closed:
            i_pre = self.i_batt * 0.0002 / (0.0002 + self.p("r_precharge_ohm"))
        else:
            i_pre = 0.0
        self.p_pre = i_pre * i_pre * self.p("r_precharge_ohm")
        self.e_pre += self.p_pre * dt
        # resistor thermal: 60 J/K, 0.6 W/K to 25 degC
        self.t_pre += (self.p_pre - 0.6 * (self.t_pre - 25.0)) * dt / 60.0

        self.pack.current_a = self.i_batt
        io["pos_fb"] = self._fb(self.pos.closed, self.p("pos_fb_stuck"))
        io["pre_fb"] = self._fb(self.pre.closed, self.p("pre_fb_stuck"))
        io["neg_fb"] = self._fb(neg, self.p("neg_fb_stuck"))
        io["supply_ok"] = int(supply)

    # ---------------------------------------------------------------- shunt view
    def battery_terminal_voltage(self) -> float:
        if not self.p("neg_closed"):
            return 0.0
        return self.pack.open_circuit_voltage() - self.i_batt * self.pack.internal_resistance()

    def dclink_voltage(self) -> float:
        return self.v_dc if self.p("neg_closed") else 0.0

    def signals(self) -> dict:
        return {
            "neg_closed": int(bool(self.p("neg_closed"))),
            "pos_closed": int(self.pos.closed), "pre_closed": int(self.pre.closed),
            "v_batt": round(self.battery_terminal_voltage(), 2), "v_dc": round(self.v_dc, 2),
            "dc_live": int(self.v_dc > 60.0),
            "i_batt": round(self.i_batt, 2), "i_load": round(self.i_load, 2),
            "p_precharge_w": round(self.p_pre, 1), "t_precharge_c": round(self.t_pre, 1),
            "e_precharge_j": round(self.e_pre, 1), "precharge_overheat": int(self.t_pre > 200.0),
            "pos_break_under_load": self.pos.break_count_under_load,
            "pos_max_break_a": round(self.pos.max_break_current, 1),
            "pre_break_under_load": self.pre.break_count_under_load,
            "pre_max_break_a": round(self.pre.max_break_current, 1),
            "pos_cycles": self.pos.cycles, "pre_cycles": self.pre.cycles,
        }

"""SOC / SOH algorithm (enhanced coulomb counting) at unit level (BMS-REQ-017, BMS-REQ-018).

The firmware's CoulombCounting (src/bms/coulomb_counting.cpp, unchanged) runs in its own instance
through shim/cc_hooks.cpp. Python plays the pack: a true capacity, a true SOC and the shunt As
counter. One update per second, like Task1000Ms. A full 15 % -> 90 % cycle takes milliseconds
instead of the ~20 min a system-level run needs.

Two OCV sources:
- ``fw_ocv``: the voltage at which the firmware's own SOC(OCV) table returns the true SOC.
  This isolates the learning algorithm from table errors.
- ``cell_ocv``: the pack model's cell OCV (the physical voltage). Shows the combined effect of
  the table and the algorithm (TC-SOH-06 failed before BUG-02 was fixed).
"""

from __future__ import annotations

import pytest

from teensy_bms.models.pack import PackModel, ocv_from_soc

from .conftest import xfail_bug

C_RATED = 94.0 * 3600.0  # CC_CAP_RATED_AS
C_PERSIST_DEFAULT = 0.8 * C_RATED  # PersistentData::C_as default
SHUNT_OPERATING, SHUNT_FAULT = 1, 2
CC_INIT, CC_OPERATING, CC_FAULT = 0, 1, 2
REST = 120  # s; OCV valid after 60 s (BMS-DEC-009) plus time for the b/C updates
G_SOC, G_B, G_C, G_SOH, G_LOW, G_QLOW, G_SOCLOW, G_ABOVE, G_OCVV, G_SOCOCV, G_STATE, G_Q = range(12)


class Cycle:
    """True pack + firmware CoulombCounting, stepped once per second."""

    def __init__(self, L, c_true: float, c_est: float, soc: float, ocv=None, temp: float = 25.0,
                 soc_est: float | None = None, rc: bool = False):
        self.L, self.c_true, self.temp = L, c_true, temp
        self.soc = soc  # true SOC 0..1
        self.q = 0.0  # shunt As counter
        self.ocv = ocv or (lambda s: fw_ocv(L, s, temp))
        self.rc = rc  # cell relaxation like the pack model (R1, TAU_S per cell)
        self.v_rc = 0.0
        # persistent data: soc_cc = (q - b) / C = soc_est (default: the true SOC)
        est = soc if soc_est is None else soc_est
        L.tb_cc_init(self.q - c_est * est, c_est, c_est / C_RATED, 0, 0.0, 0.0, 0, self.q)
        self.trace = []

    def get(self, what: int) -> float:
        return self.L.tb_cc_get(what)

    def step(self, current: float, shunt_state: int = SHUNT_OPERATING) -> None:
        self.q += current
        self.soc += current / self.c_true
        if self.rc:
            self.v_rc += (current * PackModel.R1_OHM - self.v_rc) / PackModel.TAU_S
        v = self.ocv(self.soc) + self.v_rc
        self.L.tb_cc_step(self.q, current, shunt_state, v, v, self.temp, 1000)
        self.trace.append((self.soc, self.get(G_SOC), self.get(G_C)))

    def rest(self, seconds: int) -> None:
        for _ in range(seconds):
            self.step(0.0)

    def charge_to(self, soc_end: float, current: float = 100.0) -> None:
        while self.soc < soc_end:
            self.step(current)

    def discharge_to(self, soc_end: float, current: float = 100.0) -> None:
        while self.soc > soc_end:
            self.step(-current)

    def c_changes(self) -> int:
        cs = [c for _, _, c in self.trace]
        return sum(1 for a, b in zip(cs, cs[1:]) if a != b)


def fw_ocv(L, soc: float, temp: float = 25.0) -> float:
    """Voltage at which the firmware table returns soc (bisection; table must rise with voltage)."""
    lo, hi = 3.0, 4.3
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if L.tb_soc_from_ocv(temp, mid) / 100.0 < soc:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def cell_ocv(soc: float) -> float:
    return ocv_from_soc(soc * 100.0)


@pytest.fixture
def L(luts):
    return luts.L


def test_tc_soh_00_firmware_table_is_monotonic(L):
    """Precondition for fw_ocv: the firmware SOC(OCV) rises with voltage at 25 degC (3.40..4.15 V)."""
    vs = [3.40 + 0.01 * k for k in range(76)]
    socs = [L.tb_soc_from_ocv(25.0, v) for v in vs]
    assert all(b >= a - 1e-6 for a, b in zip(socs, socs[1:]))
    assert abs(L.tb_soc_from_ocv(25.0, fw_ocv(L, 0.5)) - 50.0) < 0.1


def cycles(cy: Cycle, n: int, low: float = 0.15, high: float = 0.90) -> list[float]:
    """n cycles low -> high with rests at both ends; SOH after each cycle."""
    out = []
    for _ in range(n):
        cy.discharge_to(low)
        cy.rest(REST)
        cy.charge_to(high)
        cy.rest(REST)
        out.append(cy.get(G_SOH))
    return out


def test_tc_soh_01_capacity_learned_over_cycles(L):
    """TC-SOH-01 (BMS-REQ-018): pack at 70 % SOH, estimate at the persistent default (80 %), cycles
    15 % -> 90 % with 2 min rests. Each cycle moves the SOH by 25 % of its error (one cycle:
    0.775 +/- 0.005); after 6 cycles SOH 0.70 +/- 0.02. Firmware OCV table as truth."""
    cy = Cycle(L, 0.70 * C_RATED, C_PERSIST_DEFAULT, 0.15)
    sohs = cycles(cy, 6)
    assert abs(sohs[0] - 0.775) <= 0.005
    assert abs(sohs[-1] - 0.70) <= 0.02
    assert abs(cy.get(G_C) / C_RATED - cy.get(G_SOH)) < 1e-4


def test_tc_soh_02_no_update_without_low_anchor(L):
    """TC-SOH-02: a cycle that starts at 50 % (no rest in the low region) must not change C or SOH."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.50)
    cy.rest(REST)
    cy.charge_to(0.95)
    cy.rest(REST)
    assert cy.get(G_LOW) == 0
    assert cy.get(G_C) == pytest.approx(C_PERSIST_DEFAULT)
    assert cy.get(G_SOH) == pytest.approx(0.8)


def test_tc_soh_03_capacity_update_once_per_cycle(L):
    """TC-SOH-03 (BUG-24 fixed): the capacity estimate changes once per cycle (alpha = 0.25), not once
    per second while the pack rests in the high region (Q-17)."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15)
    cy.rest(REST)
    cy.charge_to(0.90)
    n0 = len(cy.trace)
    cy.rest(2 * REST)
    changes = sum(1 for a, b in zip(cy.trace[n0 - 1:], cy.trace[n0:]) if a[2] != b[2])
    assert changes <= 1, f"C changed {changes} times in 120 s rest"


def test_tc_soh_04_overestimated_capacity_is_corrected(L):
    """TC-SOH-04 (BUG-40 fixed): estimate at rated capacity (CoulombCounting default, or a learned value
    from a fresh pack), true pack aged to 70 % SOH. A full cycle 10 % -> 100 % with rests must move the
    estimate towards 0.70. Before the fix the high anchor needed soc_cc >= 80 %; with C too large
    soc_cc topped out at 0.10 + 0.90 * 0.70 = 73 % and learning never started."""
    cy = Cycle(L, 0.70 * C_RATED, C_RATED, 0.10)
    cy.rest(REST)
    cy.charge_to(1.0)
    cy.rest(REST)
    assert cy.get(G_SOH) < 0.95


def test_tc_soh_05_low_anchor_cleared_after_high_region(L):
    """TC-SOH-05: after the high region, falling below 75 % clears the low anchor, so the next capacity
    update needs a new low rest (no update from a stale anchor)."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15)
    cy.rest(REST)
    cy.charge_to(0.90)
    cy.rest(REST)
    assert cy.get(G_ABOVE) == 1
    cy.discharge_to(0.50)
    cy.rest(REST)
    assert cy.get(G_LOW) == 0 and cy.get(G_ABOVE) == 0
    c_before = cy.get(G_C)
    cy.charge_to(0.90)
    cy.rest(REST)
    assert cy.get(G_C) == pytest.approx(c_before)


def test_tc_soh_06_capacity_learned_with_real_cell_ocv(L):
    """TC-SOH-06: as TC-SOH-01, but the cells show their physical OCV (pack model). After 6 cycles the
    SOH must be 0.70 +/- 0.02."""
    cy = Cycle(L, 0.70 * C_RATED, C_PERSIST_DEFAULT, 0.15, ocv=cell_ocv)
    assert abs(cycles(cy, 6)[-1] - 0.70) <= 0.02


def test_tc_soc_06_shunt_fault_keeps_charge_frame(L):
    """TC-SOC-06 (BMS-REQ-017): during a shunt FAULT the coulomb counter follows the shunt counter
    (state FAULT, OCV invalid); after the shunt recovers it returns to OPERATING without a SOC jump."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.60)
    cy.rest(5)
    for _ in range(30):
        cy.step(-50.0, SHUNT_FAULT)
    assert cy.get(G_STATE) == CC_FAULT
    assert cy.get(G_OCVV) == 0
    assert cy.get(G_Q) == pytest.approx(cy.q)
    soc_fault = cy.get(G_SOC)
    cy.step(0.0)  # shunt OPERATING again
    assert cy.get(G_STATE) == CC_OPERATING
    cy.rest(3)
    assert abs(cy.get(G_SOC) - soc_fault) < 1e-4
    expected = 0.60 - 30 * 50.0 / C_PERSIST_DEFAULT
    assert abs(cy.get(G_SOC) - expected) < 1e-3


def test_tc_soc_07_low_region_correction_converges(L):
    """TC-SOC-07 (BMS-REQ-017): true SOC 15 %, estimate 19 % (inside the low region); after a 2 min rest
    the OCV correction pulls soc_cc to within 1 % of the true SOC."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15, soc_est=0.19)
    cy.rest(REST)
    assert abs(cy.get(G_SOC) - 0.15) < 0.01


def test_tc_soc_08_overestimate_at_low_soc_corrected(L):
    """TC-SOC-08 (BMS-REQ-017): true SOC 10 %, estimate 30 % (drift, wrong stored record). After a
    rest the SOC must follow the OCV (+/- 3 %). Before the BUG-07 fix the firmware only corrected while
    soc_cc <= 20 % and kept reporting 30 % until the pack was empty."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.10, soc_est=0.30)
    cy.rest(2 * REST)
    assert abs(cy.get(G_SOC) - 0.10) < 0.03


def test_tc_soc_09_mid_soc_drift_corrected(L):
    """TC-SOC-09 (BMS-REQ-017): true SOC 60 %, estimate 70 %. A long rest (10 min) must bring the SOC
    within 3 % of the OCV value; a deviation below 5 % is left alone (TC-SOC-12)."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.60, soc_est=0.70)
    cy.rest(600)
    assert abs(cy.get(G_SOC) - 0.60) < 0.03


def test_tc_soc_10_anchor_after_discharge_with_relaxation(L):
    """TC-SOC-10 (BMS-REQ-017/-018): discharge at 100 A to 15 %, then rest 2 min with cell relaxation
    (pack model RC: 0.4 mOhm, tau 20 s). The low anchor must end within 1.5 % of the true SOC
    The RC values are model assumptions, not measured on the i3 cells (BMS-DEC-009). Before the change
    (15 s rest) the anchor read 12.6 % at 30 s and 13.7 % at 60 s of rest."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.40, rc=True)
    cy.discharge_to(0.15)
    cy.rest(REST)
    assert cy.get(G_LOW) == 1
    assert abs(cy.get(G_SOC) - cy.soc) < 0.015


def test_tc_soc_11_ocv_needs_60s_rest(L):
    """TC-SOC-11 (BMS-REQ-017, BMS-DEC-009): after the start-up phase the OCV is not used before 60 s with
    |I| < 10 A, and is used after 60 s. A current of 9 A counts as rest, 11 A restarts the timer."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15, soc_est=0.19)
    cy.step(0.0)
    cy.step(11.0)  # current after start-up: the start-up rule (TC-SOC-14) no longer applies
    for _ in range(55):
        cy.step(0.0)
    assert cy.get(G_OCVV) == 0 and abs(cy.get(G_SOC) - 0.19) < 1e-4
    cy.step(11.0)  # breaks the rest
    for _ in range(59):
        cy.step(9.0 if _ % 2 else -9.0)
    assert cy.get(G_OCVV) == 0
    for _ in range(3):
        cy.step(0.0)
    assert cy.get(G_OCVV) == 1
    assert cy.get(G_SOC) < 0.19


def test_tc_soc_14_startup_rest_counts_after_30s(L):
    """TC-SOC-14 (BMS-REQ-017, BMS-DEC-013): right after start-up with a settled voltage (long rest while
    the BMS was off) the OCV counts after 30 s instead of 60 s."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15, soc_est=0.19)
    cy.rest(25)
    assert cy.get(G_OCVV) == 0
    cy.rest(10)  # 35 s after start-up
    assert cy.get(G_OCVV) == 1
    assert cy.get(G_SOC) < 0.19


def test_tc_soc_15_relaxing_voltage_is_not_an_ocv(L):
    """TC-SOC-15 (BMS-REQ-017, BMS-DEC-013): after a 100 A discharge the cell voltage still relaxes
    (pack model RC, tau 20 s). After 60 s of rest it still changes by > 2 mV per 30 s, so the OCV is not
    valid yet; it becomes valid once the voltage has settled (~90 s). The same check stops a short stop
    after a BMS restart from counting as a long rest."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.40, rc=True)
    cy.discharge_to(0.30)
    cy.rest(62)
    assert cy.get(G_OCVV) == 0
    cy.rest(58)  # 120 s
    assert cy.get(G_OCVV) == 1
    # BMS restart during a short stop: the voltage is still relaxing after the next discharge
    cy.discharge_to(0.25)
    L.tb_cc_init(cy.get(G_B), cy.get(G_C), cy.get(G_SOH), 0, 0.0, 0.0, 0, cy.q)
    cy.rest(35)
    assert cy.get(G_OCVV) == 0


def test_tc_soc_12_small_mid_deviation_left_alone(L):
    """TC-SOC-12 (BMS-REQ-017): outside the low region a deviation of 3 % (< 5 % tolerance) does not
    change the SOC, so the flat middle of the OCV curve does not make the SOC jitter."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.60, soc_est=0.63)
    cy.rest(600)
    assert abs(cy.get(G_SOC) - 0.63) < 1e-4

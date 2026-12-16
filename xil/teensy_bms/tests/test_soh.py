"""SOC / SOH algorithm (enhanced coulomb counting) at unit level (BMS-REQ-017, BMS-REQ-018).

The firmware's CoulombCounting (src/bms/coulomb_counting.cpp, unchanged) runs in its own instance
through shim/cc_hooks.cpp. Python plays the pack: a true capacity, a true SOC and the shunt As
counter. One update per second, like Task1000Ms. A full 15 % -> 90 % cycle takes milliseconds
instead of the ~20 min a system-level run needs.

Two OCV sources:
- ``fw_ocv``: the voltage at which the firmware's own SOC(OCV) table returns the true SOC.
  This isolates the learning algorithm from table errors.
- ``cell_ocv``: the pack model's cell OCV (the physical voltage). Shows the combined effect of
  the table (BUG-02) and the algorithm.
"""

from __future__ import annotations

import pytest

from teensy_bms.models.pack import PackModel, ocv_from_soc

from .conftest import xfail_bug

C_RATED = 94.0 * 3600.0  # CC_CAP_RATED_AS
C_PERSIST_DEFAULT = 0.8 * C_RATED  # PersistentData::C_as default
SHUNT_OPERATING, SHUNT_FAULT = 1, 2
CC_INIT, CC_OPERATING, CC_FAULT = 0, 1, 2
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
    """Precondition for fw_ocv: the firmware SOC(OCV) rises with voltage at 25 degC above 3.50 V (SOC > 2 %)."""
    vs = [3.50 + 0.01 * k for k in range(75)]  # below 3.50 V the table dips negative (BUG-02, TC-SOC-05)
    socs = [L.tb_soc_from_ocv(25.0, v) for v in vs]
    assert all(b >= a - 1e-6 for a, b in zip(socs, socs[1:]))
    assert abs(L.tb_soc_from_ocv(25.0, fw_ocv(L, 0.5)) - 50.0) < 0.1


def test_tc_soh_01_capacity_learned_over_one_cycle(L):
    """TC-SOH-01: pack at 85 % SOH, estimate at the persistent default (80 %); one cycle
    15 % -> 90 % with 60 s rests -> SOH 0.85 +/- 0.05 (BMS-REQ-018). Firmware OCV table as truth."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15)
    cy.rest(60)
    assert cy.get(G_LOW) == 1, "low anchor not taken at 15 %"
    cy.charge_to(0.90)
    cy.rest(60)
    assert abs(cy.get(G_SOH) - 0.85) <= 0.05
    assert abs(cy.get(G_C) / C_RATED - cy.get(G_SOH)) < 1e-4


def test_tc_soh_02_no_update_without_low_anchor(L):
    """TC-SOH-02: a cycle that starts at 50 % (no rest in the low region) must not change C or SOH."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.50)
    cy.rest(60)
    cy.charge_to(0.95)
    cy.rest(60)
    assert cy.get(G_LOW) == 0
    assert cy.get(G_C) == pytest.approx(C_PERSIST_DEFAULT)
    assert cy.get(G_SOH) == pytest.approx(0.8)


@xfail_bug("BUG-24", "capacity EMA runs every second in the high region; one cycle overwrites the estimate")
def test_tc_soh_03_capacity_update_once_per_cycle(L):
    """TC-SOH-03: the capacity estimate changes once per cycle (alpha = 0.1 weights one cycle with 10 %),
    not once per second while the pack rests in the high region (Q-17)."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15)
    cy.rest(60)
    cy.charge_to(0.90)
    n0 = len(cy.trace)
    cy.rest(120)
    changes = sum(1 for a, b in zip(cy.trace[n0 - 1:], cy.trace[n0:]) if a[2] != b[2])
    assert changes <= 1, f"C changed {changes} times in 120 s rest"


@xfail_bug("BUG-38", "high-region gate uses soc_cc: an over-estimated capacity is never corrected")
def test_tc_soh_04_overestimated_capacity_is_corrected(L):
    """TC-SOH-04: estimate at rated capacity (CoulombCounting default, or a learned value from a fresh
    pack), true pack aged to 70 % SOH. A full cycle 10 % -> 100 % with rests must move the estimate
    towards 0.70. The firmware takes the high anchor only when soc_cc >= 80 %; with C too large
    soc_cc tops out at 0.10 + 0.90 * 0.70 = 73 % and learning never starts."""
    cy = Cycle(L, 0.70 * C_RATED, C_RATED, 0.10)
    cy.rest(60)
    cy.charge_to(1.0)
    cy.rest(60)
    assert cy.get(G_SOH) < 0.95


def test_tc_soh_05_low_anchor_cleared_after_high_region(L):
    """TC-SOH-05: after the high region, falling below 75 % clears the low anchor, so the next capacity
    update needs a new low rest (no update from a stale anchor)."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15)
    cy.rest(60)
    cy.charge_to(0.90)
    cy.rest(30)
    assert cy.get(G_ABOVE) == 1
    cy.discharge_to(0.50)
    cy.rest(30)
    assert cy.get(G_LOW) == 0 and cy.get(G_ABOVE) == 0
    c_before = cy.get(G_C)
    cy.charge_to(0.90)
    cy.rest(60)
    assert cy.get(G_C) == pytest.approx(c_before)


@xfail_bug("BUG-02", "SOC(OCV) table interpolates a descending axis: wrong SOC in the low region")
def test_tc_soh_06_capacity_learned_with_real_cell_ocv(L):
    """TC-SOH-06: as TC-SOH-01, but the cells show their physical OCV (pack model). Learning must still
    end at 0.85 +/- 0.05."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15, ocv=cell_ocv)
    cy.rest(60)
    cy.charge_to(0.90)
    cy.rest(60)
    assert abs(cy.get(G_SOH) - 0.85) <= 0.05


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
    """TC-SOC-07 (BMS-REQ-017): true SOC 15 %, estimate 19 % (inside the low region); after a 60 s rest
    the OCV correction pulls soc_cc to within 1 % of the true SOC."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.15, soc_est=0.19)
    cy.rest(60)
    assert abs(cy.get(G_SOC) - 0.15) < 0.01


@xfail_bug("BUG-07", "OCV correction only while soc_cc <= 20 %: an over-estimate at low SOC is never corrected")
def test_tc_soc_08_overestimate_at_low_soc_corrected(L):
    """TC-SOC-08 (BMS-REQ-017): true SOC 10 %, estimate 30 % (drift, wrong stored record). After a
    120 s rest the SOC must follow the OCV (+/- 3 %). The firmware only corrects while soc_cc <= 20 %,
    so it keeps reporting 30 % until the pack is empty; together with BUG-03 (no cell undervoltage
    protection) this is the dangerous direction."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.10, soc_est=0.30)
    cy.rest(120)
    assert abs(cy.get(G_SOC) - 0.10) < 0.03


@xfail_bug("BUG-07", "OCV correction only while soc_cc <= 20 %: mid-SOC drift is never corrected")
def test_tc_soc_09_mid_soc_drift_corrected(L):
    """TC-SOC-09 (BMS-REQ-017): true SOC 60 %, estimate 70 %. A long rest (10 min) must bring the SOC
    within 3 % of the OCV value."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.60, soc_est=0.70)
    cy.rest(600)
    assert abs(cy.get(G_SOC) - 0.60) < 0.03


def test_tc_soc_10_anchor_after_discharge_with_relaxation(L):
    """TC-SOC-10 (BMS-REQ-017/-018): discharge at 100 A to 15 %, then rest 60 s with cell relaxation
    (pack model RC: 0.4 mOhm, tau 20 s). The low anchor must end within 1.5 % of the true SOC
    although the OCV is taken after only 15 s of rest. The RC values are model assumptions, not
    measured on the i3 cells (Q-34). Measured 2026-12-16: 12.6 % at 30 s, 13.7 % at 60 s."""
    cy = Cycle(L, 0.85 * C_RATED, C_PERSIST_DEFAULT, 0.40, rc=True)
    cy.discharge_to(0.15)
    cy.rest(60)
    assert cy.get(G_LOW) == 1
    assert abs(cy.get(G_SOC) - cy.soc) < 0.015

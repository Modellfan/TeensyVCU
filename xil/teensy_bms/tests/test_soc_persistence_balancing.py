"""SOC / SOH estimation, persistence, balancing and HMI values
(BMS-REQ-015/-016/-017/-018/-019)."""

from __future__ import annotations

import pytest

from .conftest import BMS_FAULT, BMS_OPERATING, VS_DRIVE, VS_STANDBY, boot, close_hv, g, xfail_bug

C_DEFAULT = 94.0 * 3600.0 * 0.8  # PersistentData default C_as
# 0x41D byte 4 (BMS::BalancingStatus)
BAL_NOT_EVALUATED, BAL_ACTIVE, BAL_FINISHED, BAL_BLOCKED, BAL_PENDING, BAL_INHIBITED = range(6)


def set_soc_via_console(bench, soc: float) -> None:
    """Persistent b_as so that soc_cc = soc with the default capacity (E 2 <b_as>)."""
    c = g(bench, "dut.cc.C_as")
    bench.nodes["dut"].write_console(f"E 2 {-soc * c:.1f}")
    bench.run_for(1.5)


def test_tc_soc_01_initial_soc_from_ocv(bench):
    """TC-SOC-01: without stored data the SOC is initialised from OCV after rest: true SOC 60 % ->
    55..65 % within 3 min (60 s rest criterion BMS-DEC-010, then b converges at <= 1 % of C per second)."""
    boot(bench)
    bench.run_for(180.0)
    assert 0.55 <= g(bench, "dut.cc.soc_cc") <= 0.65


def test_tc_soc_02_coulomb_counting_tracks_discharge(bench):
    """TC-SOC-02: 100 A for 60 s lowers soc_cc by 6000 As / C_as (+/- 5 %)."""
    boot(bench)
    set_soc_via_console(bench, 0.6)
    close_hv(bench)
    s0 = g(bench, "dut.cc.soc_cc")
    as0 = bench.nodes["shunt"].as_count
    bench.set("hv.drive_power_kw", 31.5)  # ~100 A
    bench.run_for(60.0)
    bench.set("hv.drive_power_kw", 0)
    bench.run_for(2.0)
    used = bench.nodes["shunt"].as_count - as0
    expected = used / g(bench, "dut.cc.C_as")
    assert used > 5000
    assert abs((s0 - g(bench, "dut.cc.soc_cc")) - expected) < 0.05 * expected + 0.001


def test_tc_soc_03_soc_persists_over_power_cycle(bench):
    """TC-SOC-03: stored SOC survives a BMS power cycle (shunt reset as well)."""
    boot(bench)
    set_soc_via_console(bench, 0.5)
    s_before = g(bench, "dut.cc.soc_cc")
    bench.nodes["shunt"].reset()
    bench.nodes["dut"].power_cycle()
    boot(bench)
    bench.run_for(2.0)
    assert abs(g(bench, "dut.cc.soc_cc") - s_before) < 0.005


def test_tc_soc_04_bms_only_reset(bench):
    """TC-SOC-04: BMS reboots (watchdog, USB) while the shunt keeps counting: SOC stays consistent.
    The shunt counted 6000 As before the last store; after the reboot the first shunt counter value
    is the zero point again (BUG-37), so the SOC stays at the stored value."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 31.5)
    bench.run_for(60.0)
    bench.set("hv.drive_power_kw", 0)
    bench.run_for(2.0)
    set_soc_via_console(bench, 0.5)  # stores and rebases (shunt.resetAs) - shunt counter is not zero
    s_before = g(bench, "dut.cc.soc_cc")
    bench.nodes["dut"].power_cycle()  # shunt keeps its counter
    boot(bench)
    bench.run_for(2.0)
    assert abs(g(bench, "dut.cc.soc_cc") - s_before) < 0.005


def test_tc_soc_04b_reset_while_driving_restarts_at_stored_soc(bench):
    """TC-SOC-04b (BUG-37, solution B): a BMS-only reset during driving restarts at the last stored
    SOC; the charge counted since the last store is lost (accepted by the owner, 2026-12-19), there
    is no jump beyond it."""
    boot(bench)
    set_soc_via_console(bench, 0.5)  # store at 50 %
    s_stored = g(bench, "dut.cc.soc_cc")
    close_hv(bench)
    bench.set("hv.drive_power_kw", 31.5)
    bench.run_for(60.0)
    bench.set("hv.drive_power_kw", 0)
    bench.run_for(2.0)
    assert g(bench, "dut.cc.soc_cc") < s_stored - 0.005  # SOC fell while driving
    bench.nodes["dut"].power_cycle()  # shunt keeps its counter
    boot(bench)
    bench.run_for(2.0)
    assert abs(g(bench, "dut.cc.soc_cc") - s_stored) < 0.005


@pytest.mark.parametrize("ocv,temp,expected", [(3.45, 25, 5.35), (3.45, -10, 3.78), (3.40, 25, 0.0), (3.60, 40, 26.36)])
def test_tc_soc_05_ocv_table(luts, ocv, temp, expected):
    """TC-SOC-05: SOC(OCV, T) equals the table in soc_lookup.h at the grid points."""
    got = luts.L.tb_soc_from_ocv(temp, ocv)
    assert abs(got - expected) <= 0.3, f"SOC LUT returns {got:.2f} % instead of {expected} % ({ocv} V, {temp} degC)"


def test_tc_per_01_ring_buffer_survives_many_writes(bench):
    """TC-PER-01: after 20 writes (more than the 16 slots) the last value is loaded after power cycle."""
    boot(bench)
    for k in range(20):
        bench.nodes["dut"].write_console(f"E 10 {1.0 + k * 0.1:.1f}")
        bench.run_for(0.05)
    bench.nodes["dut"].power_cycle()
    bench.run_for(0.5)
    assert abs(g(bench, "dut.contactor.open_current_limit") - 2.9) < 1e-3


def test_tc_per_02_erased_eeprom_uses_defaults(bench):
    """TC-PER-02: erased EEPROM -> defaults (strategy TIMED_DELAY, open limit 2 A)."""
    boot(bench)
    bench.nodes["dut"].write_console("E 10 5")
    bench.run_for(0.2)
    bench.set("dut.erase_eeprom", None)
    bench.nodes["dut"].power_cycle()
    bench.run_for(0.5)
    assert g(bench, "dut.contactor.open_current_limit") == 2.0
    assert g(bench, "dut.contactor.precharge_strategy") == 0


def unbalance(bench, delta_soc: float = 12.0) -> None:
    bench.set("pack.fault_cell_module", 1)
    bench.set("pack.fault_cell_index", 5)
    bench.set("pack.fault_cell_soc_offset", delta_soc)


def test_tc_bal_01_balancing_starts_in_standby(bench):
    """TC-BAL-01: STANDBY, delta > 50 mV, lowest > 3.6 V -> balancing with target lowest + 30 mV;
    only cells above the target bleed."""
    unbalance(bench)
    boot(bench, VS_STANDBY)
    bench.run_for(3.0)
    assert g(bench, "dut.pack.balancing_active") == 1
    vmin = g(bench, "dut.pack.cell_min")
    assert abs(g(bench, "dut.pack.balancing_voltage") - (vmin + 0.03)) < 0.003
    cells = bench.nodes["pack"].cells
    assert cells[1][5].balancing
    assert sum(c.balancing for row in cells for c in row) == 1


def test_tc_bal_02_no_balancing_while_driving(bench):
    """TC-BAL-02: in DRIVE balancing is switched off and reported PENDING (4); back in STANDBY it
    continues (1)."""
    unbalance(bench)
    boot(bench, VS_STANDBY)
    bench.run_for(3.0)
    bench.set("vcu.vehicle_state", VS_DRIVE)
    bench.run_for(3.0)
    assert g(bench, "dut.pack.balancing_active") == 0
    assert not any(c.balancing for row in bench.nodes["pack"].cells for c in row)
    assert bench.nodes["vcu"].rx["soc"]["balancing_status"] == BAL_PENDING
    bench.set("vcu.vehicle_state", VS_STANDBY)
    bench.run_for(3.0)
    assert bench.nodes["vcu"].rx["soc"]["balancing_status"] == BAL_ACTIVE


def test_tc_bal_03_balanced_pack_reports_finished(bench):
    """TC-BAL-03: delta < 50 mV in STANDBY -> balancing off, status 'finished' (2) on 0x41D."""
    bench.set("pack.soc_spread", 0.0)
    bench.nodes["pack"].reset()
    boot(bench, VS_STANDBY)
    bench.run_for(3.0)
    assert g(bench, "dut.pack.balancing_active") == 0
    assert bench.nodes["vcu"].rx["soc"]["balancing_status"] == 2


@pytest.mark.parametrize("unbalanced,status", [(True, 3), (False, 2)])
def test_tc_bal_04_low_cells_report_blocked_unless_balanced(bench, unbalanced, status):
    """TC-BAL-04 (#126): lowest cell below 3.6 V in STANDBY -> no balancing; status FINISHED (2)
    only if the pack is balanced, otherwise BLOCKED (3) because balancing is still needed."""
    bench.set("pack.soc_init", 8.0)
    if not unbalanced:
        bench.set("pack.soc_spread", 0.0)
    bench.nodes["pack"].reset()
    if unbalanced:
        unbalance(bench)
    boot(bench, VS_STANDBY)
    bench.run_for(3.0)
    assert g(bench, "dut.pack.cell_min") < 3.6
    assert g(bench, "dut.pack.balancing_active") == 0
    assert bench.nodes["vcu"].rx["soc"]["balancing_status"] == status


def test_tc_bal_05_bms_fault_stops_balancing(bench):
    """TC-BAL-05 (#126): balancing runs, then a cell fault puts the BMS into FAULT -> the CMUs are no
    longer asked to balance, no cell bleeds and 0x41D reports INHIBITED (5)."""
    unbalance(bench)
    boot(bench, VS_STANDBY)
    bench.run_for(3.0)
    assert bench.nodes["vcu"].rx["soc"]["balancing_status"] == 1
    bench.set("pack.fault_cell_module", 3)
    bench.set("pack.fault_cell_index", 2)
    bench.set("pack.fault_cell_v_offset", 2.0)
    bench.run_for(5.0)
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert g(bench, "dut.pack.balancing_active") == 0
    assert not any(c.balancing for row in bench.nodes["pack"].cells for c in row)
    assert bench.nodes["vcu"].rx["soc"]["balancing_status"] == BAL_INHIBITED


def test_tc_bal_06_not_evaluated_until_standby(bench):
    """TC-BAL-06 (#126): booted straight into DRIVE the pack is never evaluated: NOT_EVALUATED (0);
    the first STANDBY evaluates it."""
    unbalance(bench)
    boot(bench, VS_DRIVE)
    bench.run_for(3.0)
    assert bench.nodes["vcu"].rx["soc"]["balancing_status"] == BAL_NOT_EVALUATED
    bench.set("vcu.vehicle_state", VS_STANDBY)
    bench.run_for(3.0)
    assert bench.nodes["vcu"].rx["soc"]["balancing_status"] == BAL_ACTIVE


def test_tc_hmi_01_remaining_energy(bench):
    """TC-HMI-01: remaining energy = SOC x capacity (30 kWh class pack) within 10 %."""
    boot(bench)
    set_soc_via_console(bench, 0.5)
    bench.run_for(3.0)
    wh = bench.nodes["vcu"].rx["hmi"]["remaining_wh"]
    assert abs(wh - 0.5 * 345 * 7 * 12) < 0.1 * 0.5 * 345 * 7 * 12


def test_tc_hmi_02_time_remaining_when_driving(bench):
    """TC-HMI-02 (BUG-08, BMS-DEC-020): driving at ~30 kW gives negative energy per hour (discharge)
    and the time to empty (remaining energy / power)."""
    boot(bench)
    set_soc_via_console(bench, 0.5)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 30)
    bench.run_for(90.0)
    hmi = bench.nodes["vcu"].rx["hmi"]
    assert hmi["energy_per_hour_kwh"] < -5
    expected = hmi["remaining_wh"] * 3600.0 / (-hmi["energy_per_hour_kwh"] * 1000.0)
    assert abs(hmi["time_remaining_s"] - expected) < 0.05 * expected

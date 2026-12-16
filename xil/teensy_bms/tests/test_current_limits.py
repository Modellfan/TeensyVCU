"""Current limit chain (BMS-REQ-013, BMS-DEC-012) and shunt counter restart (BMS-REQ-017).

Minimal chain: table (coldest sensor) x voltage derating x high-temperature derating (hottest
sensor) -> invalid cell data 0 A -> state selection -> rate limiter (only while the state stays
the same: down at once, up 20 A/s) -> discharge >= 50 A in every state.
"""

from __future__ import annotations

import pytest

from .conftest import BMS_FAULT, BMS_SHUTDOWN, boot, g

RAMP_A_PER_S = 20.0


FLOOR = 50.0


def settle(bench, seconds: float = 1.0) -> None:
    bench.run_for(seconds)


def test_tc_lim_05_final_limit_equals_chain(bench):
    """TC-LIM-05: in OPERATING at 20 degC the sent limits equal table x voltage derating."""
    boot(bench)
    settle(bench)
    assert g(bench, "dut.bms.limit_cell_data_valid") == 1
    assert g(bench, "dut.bms.high_temp_derate") == pytest.approx(1.0)
    dis = g(bench, "dut.bms.limit_rms_derated_discharge")
    chg = g(bench, "dut.bms.limit_rms_derated_charge")
    assert g(bench, "dut.bms.max_discharge_current") == pytest.approx(dis, abs=0.5)
    assert g(bench, "dut.bms.max_charge_current") == pytest.approx(chg, abs=0.5)
    rx = bench.nodes["vcu"].rx["limits"]
    assert rx["max_discharge"] == pytest.approx(dis, abs=0.5)
    assert rx["max_charge"] == pytest.approx(chg, abs=0.5)


def test_tc_lim_06_no_ramp_at_start_ramp_in_operation(bench):
    """TC-LIM-06: right after start-up the full limit is sent (no ramp on a state change); in operation a
    lower limit (cell at 3.1 V -> 50 % derating) is sent within 0.3 s and the recovery rises by at most 20 A/s."""
    boot(bench)
    bench.run_for(0.3)
    full = g(bench, "dut.bms.limit_selected_discharge")
    assert full > 100
    assert g(bench, "dut.bms.max_discharge_current") == pytest.approx(full, abs=0.5)
    cell = bench.nodes["pack"].cells[0][0]
    bench.set("pack.fault_cell_v_offset", 3.1 - cell.v)
    bench.run_for(0.3)
    low = g(bench, "dut.bms.max_discharge_current")
    assert low == pytest.approx(g(bench, "dut.bms.limit_selected_discharge"), abs=0.5)
    assert low < 0.6 * full
    bench.set("pack.fault_cell_v_offset", 0.0)
    prev = low
    for _ in range(6):
        bench.run_for(1.0)
        now = g(bench, "dut.bms.max_discharge_current")
        assert now - prev <= RAMP_A_PER_S * 1.0 + 0.5
        prev = now
    assert prev > low + 60


def test_tc_lim_07_high_temperature_derating(bench):
    """TC-LIM-07: hottest sensor 52.5 degC -> limits halved; >= 60 degC -> charge 0 A, discharge at the 50 A floor."""
    boot(bench)
    bench.nodes["pack"].set_temp(52.5)
    settle(bench, 15.0)  # the pack cools slowly, the rising limit follows with 20 A/s
    t_max = g(bench, "dut.pack.temp_max")
    exp = (60.0 - t_max) / 15.0
    assert g(bench, "dut.bms.high_temp_derate") == pytest.approx(exp, abs=0.02)
    assert g(bench, "dut.bms.max_discharge_current") == pytest.approx(
        g(bench, "dut.bms.limit_rms_derated_discharge") * g(bench, "dut.bms.high_temp_derate"), abs=1.0)
    bench.nodes["pack"].temp[3] = 62.0
    bench.run_for(1.0)
    assert g(bench, "dut.bms.limit_selected_discharge") == 0.0
    assert g(bench, "dut.bms.max_discharge_current") == FLOOR
    assert g(bench, "dut.bms.max_charge_current") == 0.0


def test_tc_lim_08_invalid_cell_data_and_limp_home(bench):
    """TC-LIM-08: all CMUs silent -> cell data invalid (sentinels never reach the table) -> BMS FAULT:
    discharge = limp home 50 A, charge 0 A (owner decision Q-10)."""
    boot(bench)
    settle(bench)
    bench.set("cmu.all_silent", True)
    bench.run_for(2.0)
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert g(bench, "dut.bms.limit_cell_data_valid") == 0
    assert g(bench, "dut.bms.max_discharge_current") == pytest.approx(50.0)
    assert g(bench, "dut.bms.max_charge_current") == 0.0


def test_tc_lim_09_shutdown_sets_zero(bench):
    """TC-LIM-09: VCU shutdown request -> SHUTDOWN -> charge 0 A, discharge at the 50 A floor within 0.3 s."""
    boot(bench)
    settle(bench)
    bench.set("vcu.shutdown", True)
    bench.run_for(0.3)
    assert g(bench, "dut.bms.state") == BMS_SHUTDOWN
    assert g(bench, "dut.bms.max_discharge_current") == FLOOR
    assert g(bench, "dut.bms.max_charge_current") == 0.0


def test_tc_soc_13_shunt_restart_keeps_soc_and_drops_anchor(bench):
    """TC-SOC-13: the shunt restarts (its As counter starts at 0 again) while the BMS runs.
    The SOC does not jump, the jump is counted once and the low anchor is dropped."""
    bench.set("shunt.as_counter_start", 400000.0)
    bench.set("shunt.power_cycle", None)
    bench.nodes["pack"].set_soc(15.0)
    boot(bench)
    bench.run_for(75.0)  # > 60 s rest: low anchor taken (low region)
    assert g(bench, "dut.cc.have_low_anchor") == 1
    soc_before = g(bench, "dut.cc.soc_cc")
    bench.set("shunt.silent", True)
    bench.run_for(1.0)
    bench.set("shunt.as_counter_start", 0.0)
    bench.set("shunt.power_cycle", None)
    bench.set("shunt.silent", False)
    bench.run_for(3.0)
    assert g(bench, "dut.shunt.as_rebase_count") == 1
    # the old anchor is gone: either none, or a fresh one from the ongoing rest (same counter value)
    assert g(bench, "dut.cc.have_low_anchor") == 0 or abs(g(bench, "dut.cc.q_low_as") - g(bench, "dut.cc.q_as")) < 50.0
    assert abs(g(bench, "dut.cc.soc_cc") - soc_before) < 0.005

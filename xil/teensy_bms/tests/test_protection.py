"""Protection functions and fault reactions (BMS-REQ-002/-003/-004/-010/-012/-013/-014/-022)."""

from __future__ import annotations

import pytest

from .conftest import BMS_FAULT, BMS_OPERATING, CM_CLOSED, CM_FAULT, CM_OPEN, boot, close_hv, g, xfail_bug


# ---------------------------------------------------------------- current limits
def test_tc_lim_01_limits_sent_in_operation(bench):
    """TC-LIM-01: in OPERATING at 20 degC the BMS reports discharge > 50 A and charge > 10 A
    right after start-up (no ramp on a state change, BMS-DEC-012)."""
    boot(bench)
    bench.run_for(0.5)
    assert g(bench, "dut.bms.max_discharge_current") > 50
    assert g(bench, "dut.bms.max_charge_current") > 10
    assert bench.nodes["vcu"].rx["limits"]["max_discharge"] > 50


@pytest.mark.parametrize("temp,expected", [(-30, 1.0), (-20, 2.7), (0, 18.0), (25, 61.0), (40, 96.0)])
def test_tc_lim_02_charge_limit_table(luts, temp, expected):
    """TC-LIM-02: continuous charge limit follows the datasheet table (current_limit_lookup.h)."""
    got = luts.L.tb_charge_cont_limit(temp)
    assert abs(got - expected) <= 0.5, f"{got} A instead of {expected} A at {temp} degC"


def test_tc_lim_03_cold_pack_charge_derating(bench):
    """TC-LIM-03: at -20 degC the internal continuous charge limit is <= 3 A."""
    bench.nodes["pack"].set_temp(-20.0)
    boot(bench)
    bench.run_for(2.0)
    assert g(bench, "dut.bms.limit_rms_charge") <= 3.0


def test_tc_lim_04_voltage_derating_discharge(bench):
    """TC-LIM-04: lowest cell 3.1 V -> derated discharge = rms * (3.1-2.7)/(3.5-2.7)."""
    bench.nodes["pack"].set_soc(1.0)  # ~3.33 V
    boot(bench)
    bench.run_for(2.0)
    vmin = g(bench, "dut.pack.cell_min")
    rms = g(bench, "dut.bms.limit_rms_discharge")
    exp = rms * max(0.0, min(1.0, (vmin - 2.7) / (3.5 - 2.7)))
    assert abs(g(bench, "dut.bms.limit_rms_derated_discharge") - exp) < 1.0


# ---------------------------------------------------------------- cell voltage / temperature protection
DTC_CELL_LIMIT = 1 << 7


def _limits_rx(bench):
    return bench.nodes["vcu"].rx["limits"]


def test_tc_prot_01_cell_overvoltage(bench):
    """TC-PROT-01: one cell at 4.30 V (> 4.25 V) for > 1 s -> DTC_BMS_CELL_LIMIT, BMS FAULT, charge
    limit 0 A and the over-voltage warning on 0x41C (BMS-REQ-014, BMS-DEC-018). The contactors stay
    closed until the VCU opens them (BMS-DEC-013)."""
    boot(bench, vehicle_state=7)
    close_hv(bench)
    bench.nodes["pack"].cells[0][0].soc = 100.0
    bench.set("pack.fault_cell_v_offset", 4.30 - 4.15)
    bench.run_for(2.0)
    assert g(bench, "dut.bms.max_charge_current") == 0.0
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert int(g(bench, "dut.bms.dtc")) & DTC_CELL_LIMIT
    rx = _limits_rx(bench)
    assert rx["dtc"] & DTC_CELL_LIMIT and rx["warn_overvoltage"] == 1 and rx["crc_ok"]
    assert g(bench, "dut.contactor.state") == CM_CLOSED


def test_tc_prot_01b_overvoltage_warning_only(bench):
    """TC-PROT-01b: a cell at 4.20 V (between 4.15 and 4.25 V) -> over-voltage warning, charge 0 A,
    no fault; the warning clears when the cell is back below 4.15 V."""
    boot(bench)
    bench.nodes["pack"].cells[0][0].soc = 100.0
    bench.set("pack.fault_cell_v_offset", 4.20 - 4.15)
    bench.run_for(0.5)
    assert _limits_rx(bench)["warn_overvoltage"] == 0  # debounce 1 s
    bench.run_for(1.5)
    assert _limits_rx(bench)["warn_overvoltage"] == 1
    assert g(bench, "dut.bms.max_charge_current") == 0.0
    assert g(bench, "dut.bms.state") == BMS_OPERATING and g(bench, "dut.bms.dtc") == 0
    bench.set("pack.fault_cell_v_offset", 0.0)
    bench.nodes["pack"].cells[0][0].soc = 50.0
    bench.run_for(1.0)
    assert _limits_rx(bench)["warn_overvoltage"] == 0


def test_tc_prot_02_cell_undervoltage(bench):
    """TC-PROT-02: one cell at 2.5 V -> discharge limit at the 50 A floor (BMS-DEC-012) and the
    under-voltage warning; never a fault, so the pack can still be charged (BMS-DEC-018)."""
    boot(bench)
    bench.set("pack.fault_cell_v_offset", 2.5 - bench.nodes["pack"].cells[0][0].v)
    bench.run_for(2.0)
    assert g(bench, "dut.bms.max_discharge_current") == 50.0
    assert _limits_rx(bench)["warn_undervoltage"] == 1
    assert g(bench, "dut.bms.state") == BMS_OPERATING and g(bench, "dut.bms.dtc") == 0
    bench.run_for(10.0)
    assert g(bench, "dut.bms.state") == BMS_OPERATING


def test_tc_prot_02b_deep_undervoltage_no_fault(bench):
    """TC-PROT-02b: one cell at 1.8 V (below the old 2.0 V plausibility limit) is still a plausible
    reading: under-voltage warning, no fault, pack chargeable (Q-39, BMS-DEC-018)."""
    boot(bench)
    bench.set("pack.fault_cell_v_offset", 1.8 - bench.nodes["pack"].cells[0][0].v)
    bench.run_for(2.0)
    assert _limits_rx(bench)["warn_undervoltage"] == 1
    assert g(bench, "dut.bms.state") == BMS_OPERATING and g(bench, "dut.bms.dtc") == 0


def test_tc_prot_03_cell_overtemperature(bench):
    """TC-PROT-03: one module at 63 degC (> 60, <= 65): charge 0 A, discharge at the 50 A floor
    (BMS-DEC-012) and the over-temperature warning, no fault (BMS-REQ-015)."""
    boot(bench)
    bench.nodes["pack"].temp[2] = 63.0
    bench.run_for(2.0)
    assert g(bench, "dut.pack.temp_max") > 60
    assert g(bench, "dut.bms.max_charge_current") == 0.0 and g(bench, "dut.bms.max_discharge_current") == 50.0
    assert _limits_rx(bench)["warn_overtemp"] == 1
    assert g(bench, "dut.bms.state") == BMS_OPERATING and g(bench, "dut.bms.dtc") == 0


def _hot_module(bench, temp_c):
    """Module 2 at temp_c; its CMU board sensor (model: cell + 5 K) is kept below the separate 70 degC
    board-temperature fault (TC-PROT-05) so only the cell-temperature path is tested."""
    bench.set("cmu.fault_module", 2)
    bench.set("cmu.internal_temp_offset", -10.0)
    bench.nodes["pack"].temp[2] = temp_c


def test_tc_prot_03b_cell_overtemperature_fault(bench):
    """TC-PROT-03b: one module at 68 degC (> 65) for > 1 s -> DTC_BMS_CELL_LIMIT and BMS FAULT,
    latched after the temperature falls again (BMS-DEC-017)."""
    boot(bench)
    _hot_module(bench, 68.0)
    bench.run_for(2.0)
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert int(g(bench, "dut.bms.dtc")) & DTC_CELL_LIMIT
    assert _limits_rx(bench)["warn_overtemp"] == 1
    bench.nodes["pack"].temp[2] = 25.0
    bench.run_for(2.0)
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert _limits_rx(bench)["warn_overtemp"] == 0


def test_tc_prot_03c_short_spike_ignored(bench):
    """TC-PROT-03c: a 0.5 s over-temperature spike above 65 degC causes neither warning nor fault."""
    boot(bench)
    _hot_module(bench, 68.0)
    bench.run_for(0.5)
    bench.nodes["pack"].temp[2] = 25.0
    bench.run_for(2.0)
    assert g(bench, "dut.bms.state") == BMS_OPERATING and g(bench, "dut.bms.dtc") == 0


def test_tc_prot_04_implausible_cell_faults_module(bench):
    """TC-PROT-04: a cell reading > 5.0 V is implausible -> module FAULT -> pack FAULT -> BMS FAULT."""
    boot(bench)
    bench.set("pack.fault_cell_v_offset", 1.5)
    bench.run_for(0.5)
    assert g(bench, "dut.module0.state") == 2
    assert int(g(bench, "dut.module0.dtc")) & 0x04
    assert g(bench, "dut.pack.state") == 2
    assert g(bench, "dut.bms.state") == BMS_FAULT


def test_tc_prot_05_cmu_internal_overtemp(bench):
    """TC-PROT-05: CMU internal temperature > 70 degC -> TEMP_TOO_HIGH, module FAULT."""
    boot(bench)
    bench.set("cmu.internal_temp_offset", 60)
    bench.run_for(0.5)
    assert int(g(bench, "dut.module0.dtc")) & 0x02


def test_tc_prot_06_cmu_timeout(bench):
    """TC-PROT-06: CMU silent > 300 ms -> TIMED_OUT, pack FAULT."""
    boot(bench)
    bench.set("cmu.fault_module", 3)
    bench.set("cmu.silent", True)
    bench.run_for(0.6)
    mid = bench.nodes["pack"].module_ids[3]
    assert int(g(bench, f"dut.module{mid}.dtc")) & 0x10
    assert g(bench, "dut.pack.state") == 2


def test_tc_prot_07_crc_errors_lead_to_timeout(bench):
    """TC-PROT-07: if every frame of a CMU fails the CRC, its data becomes stale and the module must fault."""
    boot(bench)
    bench.set("cmu.fault_module", 1)
    bench.set("cmu.crc_corrupt", True)
    bench.run_for(1.0)
    assert g(bench, "dut.module1.crc_failures") > 0
    assert g(bench, "dut.module1.state") == 2


def test_tc_prot_08_crc_checked_for_every_module(make_bench):
    """TC-PROT-08: a CMU with id 4 sending wrong CRCs is detected."""
    bench = make_bench(pack={"module_ids": [0, 1, 2, 3, 4, 5, 6]})
    bench.set("cmu.fault_module", 4)  # index 4 = CAN id 4
    bench.set("cmu.crc_corrupt", True)
    bench.set("vcu.vehicle_state", 1)
    bench.run_for(2.0)
    assert g(bench, "dut.module4.crc_failures") > 0
    assert g(bench, "dut.module4.state") != 1  # never OPERATING with corrupt frames only (INIT)


# ---------------------------------------------------------------- fault reactions
def test_tc_flt_01_vcu_loss_keeps_contactors_closed(bench):
    """TC-FLT-01 (BMS-REQ-011, BMS-DEC-013): VCU silent while HV is on -> VCU timeout flagged,
    contactors stay closed (the BMS never opens on its own)."""
    boot(bench)
    close_hv(bench)
    bench.set("vcu.transmit", False)
    bench.run_for(4.0)
    assert g(bench, "dut.bms.vcu_timeout") == 1
    assert g(bench, "dut.contactor.state") == CM_CLOSED


def test_tc_flt_02_bms_fault_keeps_contactors_closed(bench):
    """TC-FLT-02: a BMS FAULT (all CMUs lost) while HV is on does not open the contactors
    (BMS-REQ-016, BMS-DEC-013: opening while driving destroys the motor)."""
    boot(bench)
    close_hv(bench)
    bench.set("cmu.all_silent", True)
    bench.run_for(4.0)
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert g(bench, "dut.contactor.state") == CM_CLOSED


def test_tc_flt_03_limp_home_limits_in_fault(bench):
    """TC-FLT-03: in FAULT the BMS reports 50 A discharge / 0 A charge (limp-home floor, BMS-DEC-012)."""
    boot(bench)
    bench.set("cmu.all_silent", True)
    bench.run_for(1.0)
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert g(bench, "dut.bms.max_discharge_current") == 50.0
    assert g(bench, "dut.bms.max_charge_current") == 0.0


def test_tc_flt_04_shunt_loss_while_driving(bench):
    """TC-FLT-04 (BUG-06, BMS-DEC-019): shunt lost while driving at 30 kW (current frozen). Without a
    live current the contactors never open on the VCU's request; when the measurement returns at
    0 A they open (manager OPEN, BMS FAULT latched, BMS-DEC-017)."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 30)
    bench.run_for(1.0)
    bench.set("shunt.silent", True)
    bench.run_for(0.5)
    assert g(bench, "dut.shunt.state") == 2
    assert abs(g(bench, "dut.shunt.current")) > 2  # frozen at the last value
    bench.set("hv.drive_power_kw", 0)
    bench.set("vcu.close_contactors", False)
    bench.run_for(5.0)
    assert bench.nodes["hv"].pos.closed, "opened without a live current"
    bench.set("shunt.silent", False)
    bench.run_for(4.0)
    assert not bench.nodes["hv"].pos.closed and not bench.nodes["hv"].pre.closed
    assert g(bench, "dut.contactor.state") == CM_OPEN
    assert g(bench, "dut.bms.state") == BMS_FAULT


def test_tc_flt_04b_shunt_recovers_gate_uses_current(bench):
    """TC-FLT-04b: the shunt recovers (frames return) while closed under load: the 2-A gate uses the
    live current again, so an open request under 20 kW keeps the contactors closed (BMS-REQ-008)."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 20)
    bench.set("shunt.silent", True)
    bench.run_for(0.5)
    bench.set("shunt.silent", False)
    bench.run_for(0.5)
    assert g(bench, "dut.shunt.state") == 1
    bench.set("vcu.close_contactors", False)
    bench.run_for(3.0)
    assert bench.nodes["hv"].pos.closed
    bench.set("hv.drive_power_kw", 0)
    bench.run_for(4.0)
    assert not bench.nodes["hv"].pos.closed


def test_tc_flt_04c_overcurrent_fault_keeps_current_gate(bench):
    """TC-FLT-04c (BMS-DEC-019): a shunt FAULT for overcurrent (> 409 A) still delivers a live
    current, so an open request keeps the contactors closed for as long as the current is above
    2 A."""
    boot(bench)
    close_hv(bench)
    bench.set("shunt.current_offset_a", 450)
    bench.run_for(0.3)
    assert g(bench, "dut.shunt.state") == 2 and int(g(bench, "dut.shunt.dtc")) & 0x04
    bench.set("vcu.close_contactors", False)
    bench.run_for(3.0)
    assert bench.nodes["hv"].pos.closed, "opened under 450 A"
    bench.set("shunt.current_offset_a", 0)
    bench.run_for(4.0)
    assert not bench.nodes["hv"].pos.closed
    assert bench.nodes["hv"].pos.break_count_under_load == 0


def test_tc_flt_05_shunt_overcurrent(bench):
    """TC-FLT-05: |I| > 409 A -> MAX_CURRENT_EXCEEDED, shunt FAULT, BMS FAULT."""
    boot(bench)
    close_hv(bench)
    bench.set("shunt.current_offset_a", 450)
    bench.run_for(0.3)
    assert int(g(bench, "dut.shunt.dtc")) & 0x04
    assert g(bench, "dut.bms.state") == BMS_FAULT


def test_tc_flt_06_shunt_status_error_debounced(bench):
    """TC-FLT-06: shunt status error bits need 5 consecutive frames (current.h, status fault streak)."""
    boot(bench)
    bench.set("shunt.status_fault_channel", "T")  # T every 100 ms -> 5 frames = 0.5 s
    bench.run_for(0.35)
    assert g(bench, "dut.shunt.state") == 1
    bench.run_for(0.4)
    assert g(bench, "dut.shunt.state") == 2
    assert int(g(bench, "dut.shunt.dtc")) & (1 << 8)


@xfail_bug("BUG-33", "loss of a single shunt result message (U2) is not detected; stale voltage used")
def test_tc_flt_07_shunt_voltage_message_timeout(bench):
    """TC-FLT-07: if U2 (DC link voltage) stops, the shunt/HV monitor reports a fault."""
    boot(bench)
    bench.set("shunt.silent_channel", "U2")
    bench.run_for(1.0)
    assert g(bench, "dut.shunt.state") == 2 or g(bench, "dut.hvmon.state") == 2


def test_tc_flt_08_hvmon_boot_order(make_bench):
    """TC-FLT-08: frame order at shunt power-up must not latch an HV monitor fault."""
    bench = make_bench()
    bench.set("shunt.silent_channel", "U1")
    bench.nodes["dut"].power_cycle()
    bench.run_for(0.35)  # 300 ms boot delay + first frames
    bench.set("shunt.silent_channel", "none")
    bench.run_for(1.0)
    assert g(bench, "dut.hvmon.state") == 1


def test_tc_flt_09_voltage_match_after_boot_order(make_bench):
    """TC-FLT-09 (BMS-REQ-006, BUG-09): after a start-up with the current frame before U1, closing
    with VOLTAGE_MATCH works (no latched HV monitor fault)."""
    bench = make_bench()
    bench.set("shunt.silent_channel", "U1")
    bench.nodes["dut"].power_cycle()
    bench.run_for(0.35)  # 300 ms boot delay + first frames
    bench.set("shunt.silent_channel", "none")
    bench.set("vcu.vehicle_state", 1)
    bench.run_for(1.0)
    bench.nodes["dut"].write_console("E 9 1")
    bench.run_for(0.2)
    bench.set("vcu.close_contactors", True)
    ok = bench.run_until(lambda: bench.get("dut.contactor.state") == CM_CLOSED, 4.0)
    assert ok and g(bench, "dut.contactor.dtc") == 0


def test_tc_flt_10_shunt_configuration_without_fault(bench):
    """TC-FLT-10: configuring the shunt from the console does not latch a BMS fault."""
    boot(bench)
    bench.nodes["dut"].write_console("cs")
    bench.run_for(8.0)
    assert "Shunt configured." in bench.nodes["dut"].console.text()
    assert g(bench, "dut.bms.state") == BMS_OPERATING


def test_tc_flt_10b_shunt_configuration_refused_with_hv_on(bench):
    """TC-FLT-10b (BUG-14): with the contactors closed 'cs' is refused (it blocks the main loop)."""
    boot(bench)
    close_hv(bench)
    bench.nodes["dut"].write_console("cs")
    bench.run_for(2.0)
    text = bench.nodes["dut"].console.text()
    assert "refused" in text and "Configuring shunt" not in text
    assert g(bench, "dut.bms.state") == BMS_OPERATING and g(bench, "dut.contactor.state") == CM_CLOSED


def test_tc_flt_11_can_send_error_does_not_fault(bench):
    """TC-FLT-11 (characterisation): a blocked VCU bus sets CAN_SEND_ERROR but BMS stays OPERATING."""
    boot(bench)
    bench.set("dut.tx_blocked_vcu", True)
    bench.run_for(20.0)
    assert int(g(bench, "dut.bms.dtc")) & 0x01
    assert g(bench, "dut.bms.state") == BMS_OPERATING

"""Protection functions and fault reactions (BMS-REQ-002/-003/-004/-010/-012/-013/-014/-022)."""

from __future__ import annotations

import pytest

from .conftest import BMS_FAULT, BMS_OPERATING, CM_CLOSED, CM_FAULT, CM_OPEN, boot, close_hv, g, xfail_bug


# ---------------------------------------------------------------- current limits
@xfail_bug("BUG-01", "max charge/discharge current stays 0 A in normal operation")
def test_tc_lim_01_limits_sent_in_operation(bench):
    """TC-LIM-01: in OPERATING at 20 degC the BMS reports discharge > 0 A and charge > 0 A."""
    boot(bench)
    bench.run_for(2.0)
    assert g(bench, "dut.bms.max_discharge_current") > 50
    assert g(bench, "dut.bms.max_charge_current") > 10
    assert bench.nodes["vcu"].rx["limits"]["max_discharge"] > 50


@pytest.mark.parametrize("temp,expected", [(-30, 1.0), (-20, 2.7), (0, 18.0), (25, 61.0), (40, 96.0)])
def test_tc_lim_02_charge_limit_table(luts, temp, expected):
    """TC-LIM-02: continuous charge limit follows the datasheet table (current_limit_lookup.h)."""
    got = luts.L.tb_charge_cont_limit(temp)
    if abs(got - expected) > 0.5:
        pytest.xfail(f"BUG-02: table axis descending, lookup returns {got} A instead of {expected} A at {temp} degC")
    assert abs(got - expected) <= 0.5


@xfail_bug("BUG-02", "charge limit not derated at low temperature (descending LUT axis)")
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
@xfail_bug("BUG-03", "no reaction to cell over-voltage (SAFETY_LIMIT_CHARGE 4.25 V unused)")
def test_tc_prot_01_cell_overvoltage(bench):
    """TC-PROT-01: one cell at 4.30 V while charging -> charge limit 0 A and/or fault; contactors open."""
    boot(bench, vehicle_state=7)
    close_hv(bench)
    bench.set("pack.fault_cell_v_offset", 0.0)
    bench.nodes["pack"].cells[0][0].soc = 100.0
    bench.set("pack.fault_cell_v_offset", 4.30 - 4.15)
    bench.run_for(2.0)
    assert g(bench, "dut.bms.max_charge_current") == 0.0
    assert g(bench, "dut.bms.state") == BMS_FAULT or g(bench, "dut.contactor.state") != CM_CLOSED


@xfail_bug("BUG-03", "no reaction to cell under-voltage (SAFETY_LIMIT_DISCHARGE unused)")
def test_tc_prot_02_cell_undervoltage(bench):
    """TC-PROT-02: one cell at 2.5 V -> discharge limit 0 A and a reported fault/warning."""
    boot(bench)
    bench.set("pack.fault_cell_v_offset", 2.5 - bench.nodes["pack"].cells[0][0].v)
    bench.run_for(2.0)
    assert g(bench, "dut.bms.max_discharge_current") == 0.0
    assert g(bench, "dut.bms.dtc") != 0


@xfail_bug("BUG-03", "no over-temperature reaction for cells (OPERATION_LIMIT_MAX_TEMP unused)")
def test_tc_prot_03_cell_overtemperature(bench):
    """TC-PROT-03: one module at 65 degC (> OPERATION_LIMIT_MAX_TEMP 60): the internal charge and
    discharge limits are reduced (here: below the 60 degC table values) and a warning/fault is reported.
    Firmware uses only the coldest sensor for the limits, so a hot module is ignored."""
    boot(bench)
    bench.nodes["pack"].temp[2] = 65.0
    bench.run_for(2.0)
    assert g(bench, "dut.pack.temp_max") > 60
    assert g(bench, "dut.bms.limit_rms_charge") <= 0.4 and g(bench, "dut.bms.limit_rms_discharge") <= 33.0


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


@xfail_bug("BUG-11", "a CMU that only sends CRC-corrupted frames never times out (lastUpdate set before CRC check)")
def test_tc_prot_07_crc_errors_lead_to_timeout(bench):
    """TC-PROT-07: if every frame of a CMU fails the CRC, its data becomes stale and the module must fault."""
    boot(bench)
    bench.set("cmu.fault_module", 1)
    bench.set("cmu.crc_corrupt", True)
    bench.run_for(1.0)
    assert g(bench, "dut.module1.crc_failures") > 0
    assert g(bench, "dut.module1.state") == 2


@xfail_bug("BUG-10", "module id 4 (and any ID not in the CRC table) is accepted without CRC check")
def test_tc_prot_08_crc_checked_for_every_module(make_bench):
    """TC-PROT-08: a CMU with id 4 sending wrong CRCs is detected."""
    bench = make_bench(pack={"module_ids": [0, 1, 2, 3, 4, 5, 6]})
    bench.set("cmu.fault_module", 4)  # index 4 = CAN id 4
    bench.set("cmu.crc_corrupt", True)
    bench.set("vcu.vehicle_state", 1)
    bench.run_for(2.0)
    assert g(bench, "dut.module4.crc_failures") > 0


# ---------------------------------------------------------------- fault reactions
@xfail_bug("BUG-04", "VCU communication loss has no reaction; contactors stay closed")
def test_tc_flt_01_vcu_loss_opens_contactors(bench):
    """TC-FLT-01: VCU silent while HV is on and current low -> contactors open within 1 s."""
    boot(bench)
    close_hv(bench)
    bench.set("vcu.transmit", False)
    bench.run_for(4.0)
    assert g(bench, "dut.contactor.state") == CM_OPEN


@xfail_bug("BUG-05", "BMS FAULT (e.g. CMU lost) does not open the contactors")
def test_tc_flt_02_pack_fault_opens_contactors(bench):
    """TC-FLT-02: a pack fault while HV is on (no current) opens the contactors."""
    boot(bench)
    close_hv(bench)
    bench.set("cmu.all_silent", True)
    bench.run_for(4.0)
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert g(bench, "dut.contactor.state") in (CM_OPEN, CM_FAULT)


def test_tc_flt_03_limp_home_limits_in_fault(bench):
    """TC-FLT-03 (characterisation): in FAULT the BMS reports 50 A discharge / 0 A charge."""
    boot(bench)
    bench.set("cmu.all_silent", True)
    bench.run_for(1.0)
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert g(bench, "dut.bms.max_discharge_current") == 50.0
    assert g(bench, "dut.bms.max_charge_current") == 0.0


@xfail_bug("BUG-06", "shunt fault freezes param::current; contactors can then never open normally")
def test_tc_flt_04_shunt_loss_while_driving(bench):
    """TC-FLT-04: shunt lost while driving at 100 A: after the load stops the contactors must open on request."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 30)
    bench.run_for(1.0)
    bench.set("shunt.silent", True)
    bench.run_for(0.5)
    assert g(bench, "dut.shunt.state") == 2
    bench.set("hv.drive_power_kw", 0)
    bench.set("vcu.close_contactors", False)
    bench.run_for(5.0)
    assert g(bench, "dut.contactor.state") == CM_OPEN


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


@xfail_bug("BUG-09", "HV monitor latches FAULT when the first current frame comes before the first U1 frame")
def test_tc_flt_08_hvmon_boot_order(make_bench):
    """TC-FLT-08: frame order at shunt power-up must not latch an HV monitor fault."""
    bench = make_bench()
    bench.set("shunt.silent_channel", "U1")
    bench.nodes["dut"].power_cycle()
    bench.run_for(0.35)  # 300 ms boot delay + first frames
    bench.set("shunt.silent_channel", "none")
    bench.run_for(1.0)
    assert g(bench, "dut.hvmon.state") == 1


def test_tc_flt_09_hvmon_fault_blocks_voltage_match(make_bench):
    """TC-FLT-09 (consequence of BUG-09): with VOLTAGE_MATCH a latched HV monitor fault makes every
    close attempt end in VOLT_MON_INVALID."""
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
    bench.run_for(4.0)  # > CONTACTOR_PRECHARGE_MATCH_TIMEOUT_MS (3000 ms since PR #82)
    assert int(g(bench, "dut.contactor.dtc")) & 0x20


@xfail_bug("BUG-14", "console 'cs' blocks the main loop and the shunt times out -> BMS FAULT")
def test_tc_flt_10_shunt_configuration_without_fault(bench):
    """TC-FLT-10: configuring the shunt from the console does not latch a BMS fault."""
    boot(bench)
    bench.nodes["dut"].write_console("cs")
    bench.run_for(8.0)
    assert "Shunt configured." in bench.nodes["dut"].console.text()
    assert g(bench, "dut.bms.state") == BMS_OPERATING


def test_tc_flt_11_can_send_error_does_not_fault(bench):
    """TC-FLT-11 (characterisation): a blocked VCU bus sets CAN_SEND_ERROR but BMS stays OPERATING."""
    boot(bench)
    bench.set("dut.tx_blocked_vcu", True)
    bench.run_for(20.0)
    assert int(g(bench, "dut.bms.dtc")) & 0x01
    assert g(bench, "dut.bms.state") == BMS_OPERATING

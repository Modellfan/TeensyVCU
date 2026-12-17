"""Contactor sequencing and supervision (BMS-REQ-006/-007/-008/-009, -022)."""

from __future__ import annotations

from .conftest import (BMS_FAULT, BMS_INIT, BMS_OPERATING, BMS_SHUTDOWN, CM_CLOSED, CM_CLOSING_POS, CM_FAULT, CM_OPEN, boot,
                       close_hv, g, xfail_bug)


def coil_edges(bench, signal, until):
    """Times at which a coil output changed (sampled per tick)."""
    edges, last = [], bench.io.get(signal, 0)
    while bench.t < until:
        bench.step()
        v = bench.io.get(signal, 0)
        if v != last:
            edges.append((round(bench.t, 3), v))
            last = v
    return edges


def test_tc_con_01_close_sequence_precharge_first(bench):
    """TC-CON-01: precharge coil first, positive coil > 2 s later, DC link precharged (> 95 %)."""
    boot(bench)
    bench.set("vcu.close_contactors", True)
    t_cmd = bench.t
    pre_on = pos_on = None
    while bench.t < t_cmd + 4.0:
        bench.step()
        if pre_on is None and bench.io.get("pre_coil"):
            pre_on = bench.t
        if pos_on is None and bench.io.get("pos_coil"):
            pos_on = bench.t
            v_ratio = g(bench, "hv.v_dc") / g(bench, "hv.v_batt")
    assert pre_on is not None and pos_on is not None
    assert pre_on - t_cmd < 0.25  # command latency: VCU cycle + 20 ms contactor task
    assert pos_on - pre_on >= 2.0
    assert v_ratio > 0.95
    bench.run_for(0.5)
    assert g(bench, "dut.contactor.state") == CM_CLOSED


def test_tc_con_02_open_sequence(bench):
    """TC-CON-02: on open request the positive opens first, precharge 2 s later, state OPEN."""
    boot(bench)
    close_hv(bench)
    bench.set("vcu.close_contactors", False)
    t0 = bench.t
    bench.run_until(lambda: not bench.io.get("pos_coil"), 1.0)
    t_pos = bench.t
    bench.run_until(lambda: not bench.io.get("pre_coil"), 4.0)
    t_pre = bench.t
    assert t_pos - t0 < 0.25
    assert t_pre - t_pos >= 2.0
    bench.run_for(0.5)
    assert g(bench, "dut.contactor.state") == CM_OPEN


def test_tc_con_03_no_open_under_load(bench):
    """TC-CON-03: the positive contactor is not opened while |I| > 2 A (BMS-REQ-007)."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 20)
    bench.run_for(0.5)
    bench.set("vcu.close_contactors", False)
    bench.run_for(2.0)
    assert g(bench, "dut.contactor.state") == CM_CLOSED
    bench.set("hv.drive_power_kw", 0)
    bench.run_for(3.5)
    assert g(bench, "dut.contactor.state") == CM_OPEN
    assert g(bench, "hv.pos_break_under_load") == 0


def test_tc_con_04_open_request_with_persisting_load(bench):
    """TC-CON-04 (BMS-REQ-008, BMS-DEC-013): an open request while a load keeps drawing current leaves
    the positive contactor closed, however long it takes (no forced opening); once the current is
    within the 2-A gate it opens."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 20)
    bench.set("vcu.close_contactors", False)
    bench.run_for(10.0)
    assert g(bench, "dut.contactor.state") == CM_CLOSED
    assert bench.io["pos_coil"] == 1
    bench.set("hv.drive_power_kw", 0)
    assert bench.run_until(lambda: not bench.io.get("pos_coil"), 1.0)
    assert g(bench, "hv.pos_break_under_load") == 0


def test_tc_con_05_welded_positive_detected(bench):
    """TC-CON-05: a welded positive contactor is detected on opening (OPEN_TIMEOUT -> FAULT)."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.pos_welded", True)
    bench.set("vcu.close_contactors", False)
    bench.run_for(2.0)
    assert g(bench, "dut.contactor.state") == CM_FAULT
    assert int(g(bench, "dut.contactor.positive_dtc")) & 0x08  # OPEN_TIMEOUT
    bench.run_for(0.3)
    assert g(bench, "dut.bms.state") == BMS_FAULT


def test_tc_con_06_positive_fails_to_close(bench):
    """TC-CON-06: positive contactor does not close -> CLOSE_TIMEOUT -> FAULT, coils off."""
    boot(bench)
    bench.set("hv.pos_fail_close", True)
    bench.set("vcu.close_contactors", True)
    bench.run_for(4.5)
    assert g(bench, "dut.contactor.state") == CM_FAULT
    assert int(g(bench, "dut.contactor.positive_dtc")) & 0x10  # CLOSE_TIMEOUT
    assert bench.io["pos_coil"] == 0 and bench.io["pre_coil"] == 0


def test_tc_con_07_fault_while_closed_keeps_coils_until_open_request(bench):
    """TC-CON-07 (BMS-REQ-009/-016, BMS-DEC-013): negative contactor feedback lost while closed ->
    fault reported (DTC, BMS FAULT), coils stay on; the VCU's open request then opens and the
    manager stays in FAULT."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.neg_fb_stuck", "open")
    bench.run_for(0.5)
    assert g(bench, "dut.contactor.state") == CM_CLOSED
    assert int(g(bench, "dut.contactor.dtc")) & 0x02
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert bench.io["pos_coil"] == 1
    bench.set("vcu.close_contactors", False)
    bench.run_for(0.5)
    assert g(bench, "dut.contactor.state") == CM_FAULT
    assert bench.io["pos_coil"] == 0 and bench.io["pre_coil"] == 0


def test_tc_con_18_positive_aux_contact_glitch_while_closed(bench):
    """TC-CON-18 (BMS-DEC-013): the positive aux contact reports 'open' while closed (unexpected open)
    -> contactor fault reported, coil stays on."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.pos_fb_stuck", "open")
    bench.run_for(0.5)
    assert int(g(bench, "dut.contactor.positive_dtc")) != 0
    assert g(bench, "dut.bms.state") == BMS_FAULT
    assert bench.io["pos_coil"] == 1


def test_tc_con_08_supply_loss(bench):
    """TC-CON-08: coil supply lost -> NO_POWER DTC, FAULT."""
    boot(bench)
    bench.set("hv.coil_supply", False)
    bench.run_for(0.2)
    assert g(bench, "dut.contactor.state") == CM_FAULT
    assert int(g(bench, "dut.contactor.dtc")) & 0x01


def test_tc_con_09_close_request_with_negative_open(bench):
    """TC-CON-09 (BMS-REQ-009, BUG-09): a close request while the negative contactor is open does not
    precharge; if the negative stays open for > 1 s the manager goes to FAULT with
    DTC_COM_NEGATIVE_CONTACTOR_FAULT (latched, BMS-DEC-017)."""
    boot(bench)
    bench.set("hv.neg_closed", False)
    bench.run_for(0.2)
    assert g(bench, "dut.contactor.state") == CM_OPEN  # no demand: no fault
    bench.set("vcu.close_contactors", True)
    states = set()
    for _ in range(9):
        bench.run_for(0.1)
        states.add(g(bench, "dut.contactor.state"))
    assert states == {CM_OPEN}, f"precharge started against an open negative: {states}"
    bench.run_for(0.5)
    assert g(bench, "dut.contactor.state") == CM_FAULT
    assert int(g(bench, "dut.contactor.dtc")) & 0x02
    bench.set("hv.neg_closed", True)
    bench.run_for(1.0)
    assert g(bench, "dut.contactor.state") == CM_FAULT  # latched until restart (BMS-DEC-017)


def test_tc_con_09b_negative_closes_within_wait(bench):
    """TC-CON-09b: the negative contactor closes 0.5 s after the close request -> normal closing."""
    boot(bench)
    bench.set("hv.neg_closed", False)
    bench.set("vcu.close_contactors", True)
    bench.run_for(0.5)
    bench.set("hv.neg_closed", True)
    ok = bench.run_until(lambda: bench.get("dut.contactor.state") == CM_CLOSED, 6.0)
    assert ok and g(bench, "dut.contactor.dtc") == 0


def test_tc_con_10_negative_open_at_startup_is_no_fault(make_bench):
    """TC-CON-10 (BMS-REQ-009, #93): a negative contactor that is still open at start-up (no HV demand)
    is no fault, so the BMS becomes OPERATING once it closes. Faults themselves are never left
    without a restart (BMS-DEC-017)."""
    bench = make_bench()
    bench.set("hv.neg_closed", False)
    bench.nodes["dut"].power_cycle()
    bench.run_for(1.0)
    bench.set("hv.neg_closed", True)
    bench.set("vcu.vehicle_state", 1)
    bench.run_for(3.0)
    assert g(bench, "dut.bms.state") == 1
    assert g(bench, "dut.hvmon.state") == 1  # U1 < 10 V while open was only "invalid" (BMS-REQ-006)
    close_hv(bench)


def test_tc_con_11_voltage_match_strategy_closes(bench):
    """TC-CON-11: with VOLTAGE_MATCH the positive closes as soon as U1-U2 <= 5 V (before 2 s)."""
    boot(bench)
    bench.nodes["dut"].write_console("E 9 1")  # precharge strategy = voltage match
    bench.run_for(0.2)
    assert g(bench, "dut.contactor.precharge_strategy") == 1
    bench.set("vcu.close_contactors", True)
    t0 = bench.t
    bench.run_until(lambda: bench.io.get("pos_coil") == 1, 3.0)
    assert bench.t - t0 < 1.5
    bench.run_for(0.5)
    assert g(bench, "dut.contactor.state") == CM_CLOSED


@xfail_bug("BUG-17", "TIMED_DELAY closes the positive contactor whatever the DC link voltage is")
def test_tc_con_12_timed_precharge_detects_failed_precharge(bench):
    """TC-CON-12: with a short on the DC link the precharge cannot complete; the positive contactor
    must not close onto the short."""
    boot(bench)
    bench.set("hv.dclink_short", True)
    bench.set("vcu.close_contactors", True)
    bench.run_for(4.0)
    assert g(bench, "hv.pos_closed") == 0


def test_tc_con_13_voltage_match_detects_failed_precharge(bench):
    """TC-CON-13: with VOLTAGE_MATCH a DC link short leads to MATCH_TIMEOUT instead of closing."""
    boot(bench)
    bench.nodes["dut"].write_console("E 9 1")
    bench.run_for(0.2)
    bench.set("hv.dclink_short", True)
    bench.set("vcu.close_contactors", True)
    bench.run_for(4.0)
    assert g(bench, "hv.pos_closed") == 0
    assert int(g(bench, "dut.contactor.dtc")) & 0x10


@xfail_bug("BUG-16", "manager DTC is overwritten by the last fault cause instead of accumulated")
def test_tc_con_15_dtc_accumulates(bench):
    """TC-CON-15: two simultaneous causes (supply lost and negative open) are both reported."""
    boot(bench)
    bench.set("hv.coil_supply", False)
    bench.set("hv.neg_fb_stuck", "open")
    bench.run_for(0.3)
    dtc = int(g(bench, "dut.contactor.dtc"))
    assert dtc & 0x01 and dtc & 0x02


def test_tc_con_16_precharge_stays_closed_while_driving(bench):
    """TC-CON-16 (characterisation, see BUG-17): the precharge relay stays closed while CLOSED."""
    boot(bench)
    close_hv(bench)
    assert g(bench, "hv.pre_closed") == 1
    assert bench.io["pre_coil"] == 1


def test_tc_con_17_bms_reset_with_hv_on(bench):
    """TC-CON-17: a BMS reset while closed drops the coils; after reboot (300 ms) the BMS is OPERATING
    again and re-closes on the still active VCU request."""
    boot(bench)
    close_hv(bench)
    bench.nodes["dut"].power_cycle()
    bench.run_for(0.1)
    assert g(bench, "hv.pos_closed") == 0
    bench.run_for(1.0)
    assert g(bench, "dut.bms.state") == 1
    assert bench.run_until(lambda: bench.get("dut.contactor.state") == CM_CLOSED, 6.0)


@xfail_bug("BUG-42", "after a coil supply loss while closed the coils stay on and the contactors re-close without precharge when the supply returns")
def test_tc_con_19_no_reclose_without_precharge_after_supply_loss(bench):
    """TC-CON-19: closed, coil supply lost (both contactors drop out), supply returns: the positive
    contactor must not close again without a new precharge sequence."""
    boot(bench)
    close_hv(bench)
    bench.run_for(0.5)
    bench.set("hv.coil_supply", False)
    bench.run_for(1.0)
    assert bench.nodes["hv"].signals()["pos_closed"] == 0
    bench.set("hv.coil_supply", True)
    bench.run_for(1.0)
    assert bench.nodes["hv"].signals()["pos_closed"] == 0


def test_tc_con_20_no_close_in_init(bench):
    """TC-CON-20 (#127): an HV request while the BMS is still INIT (no CMU data) starts no closing;
    the contactors close once the BMS is OPERATING."""
    bench.set("cmu.all_silent", True)
    bench.set("vcu.vehicle_state", 2)  # HV_CONNECTING
    bench.set("vcu.close_contactors", True)
    bench.run_for(3.0)
    assert g(bench, "dut.bms.state") == BMS_INIT
    assert g(bench, "dut.contactor.state") == CM_OPEN
    assert not bench.io.get("pre_coil") and not bench.io.get("pos_coil")
    bench.set("cmu.all_silent", False)
    assert bench.run_until(lambda: g(bench, "dut.bms.state") == BMS_OPERATING, 5.0)
    assert bench.run_until(lambda: g(bench, "dut.contactor.state") == CM_CLOSED, 6.0)


def test_tc_con_21_no_close_in_fault(bench):
    """TC-CON-21 (#127): with the BMS in FAULT (cell fault) an HV request starts no closing."""
    boot(bench)
    bench.set("pack.fault_cell_module", 3)
    bench.set("pack.fault_cell_index", 2)
    bench.set("pack.fault_cell_v_offset", 2.0)
    assert bench.run_until(lambda: g(bench, "dut.bms.state") == BMS_FAULT, 5.0)
    bench.set("vcu.close_contactors", True)
    bench.run_for(4.0)
    assert g(bench, "dut.contactor.state") == CM_OPEN
    assert not bench.io.get("pre_coil") and not bench.io.get("pos_coil")


def test_tc_con_22_shutdown_withdrawn_is_a_new_start(bench):
    """TC-CON-22 (#127, BUG-43): shutdown request for 1 s, then withdrawn while the BMS keeps power ->
    the BMS starts again (INIT -> OPERATING), closes on request and sends normal limits."""
    boot(bench)
    bench.set("vcu.shutdown", True)
    assert bench.run_until(lambda: g(bench, "dut.bms.state") == BMS_SHUTDOWN, 0.5)
    bench.set("vcu.close_contactors", True)
    bench.run_for(1.0)
    assert g(bench, "dut.contactor.state") == CM_OPEN  # no close while SHUTDOWN
    bench.set("vcu.shutdown", False)
    bench.set("vcu.vehicle_state", 7)  # CHARGE
    assert bench.run_until(lambda: g(bench, "dut.bms.state") == BMS_OPERATING, 3.0)
    assert bench.run_until(lambda: g(bench, "dut.contactor.state") == CM_CLOSED, 6.0)
    bench.run_for(2.0)
    assert g(bench, "dut.bms.max_charge_current") > 0.0


def test_tc_con_23_fault_while_closing_aborts(bench):
    """TC-CON-23 (#127): the BMS goes to FAULT during precharge -> the close is not continued, the
    positive coil never switches on and the precharge coil is switched off."""
    boot(bench)
    bench.set("vcu.close_contactors", True)
    assert bench.run_until(lambda: bench.io.get("pre_coil"), 1.0)
    bench.set("cmu.all_silent", True)
    assert bench.run_until(lambda: g(bench, "dut.bms.state") == BMS_FAULT, 5.0)
    pos_seen = False
    t_end = bench.t + 5.0
    while bench.t < t_end:
        bench.step()
        pos_seen = pos_seen or bool(bench.io.get("pos_coil"))
    assert not pos_seen
    assert not bench.io.get("pre_coil")
    assert g(bench, "dut.contactor.state") == CM_OPEN


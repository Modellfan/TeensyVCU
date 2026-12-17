"""Start-up, CAN communication with CMUs, shunt and VCU (BMS-REQ-001/-005/-010/-011)."""

from __future__ import annotations

import pytest

from teensy_bms.protocol import (BMS_MSG_HMI, BMS_MSG_LIMITS, BMS_MSG_SOC, BMS_MSG_VOLTAGE, can_crc8,
                                 check_bms_frame, decode_bms_frame, firmware_poll_crc, i3_check)

from .conftest import BMS_INIT, BMS_OPERATING, CM_OPEN, boot, close_hv, g, xfail_bug


def frames(bench, bus, can_id, t_from=0.0):
    return [f for f in bench.trace if f.bus == bus and f.id == can_id and f.t >= t_from]


def test_tc_sys_01_boot_to_operating(bench):
    """TC-SYS-01: with all devices present the BMS is OPERATING within 2 s, contactors OPEN."""
    boot(bench, timeout=2.0)
    assert g(bench, "dut.pack.state") == 1
    assert g(bench, "dut.shunt.state") == 1
    assert g(bench, "dut.contactor.state") == CM_OPEN
    assert g(bench, "dut.bms.dtc") == 0


def test_tc_cmu_01_poll_sequence_and_crc(bench):
    """TC-CMU-01: the firmware polls 0x080..0x087 every 13 ms with valid CRC (table and getcheck agree)."""
    bench.run_for(2.0)
    polls = [f for f in bench.trace if f.bus == "battery" and 0x080 <= f.id <= 0x087]
    assert len(polls) > 120  # 1.7 s after the 300 ms boot delay
    ids = [f.id for f in polls[:16]]
    assert ids[:8] == list(range(0x080, 0x088))
    dts = [b.t - a.t for a, b in zip(polls[10:60], polls[11:61])]
    assert all(abs(dt - 0.013) < 0.0015 for dt in dts)
    for f in polls[-16:]:
        assert i3_check(f.id, f.data)
        assert f.data[7] == firmware_poll_crc(f.id, f.data[:7], f.id & 0x0F)


def test_tc_cmu_02_cell_values_match_model(bench):
    """TC-CMU-02: firmware cell voltages equal the model within 1 mV (15-bit mV encoding)."""
    boot(bench)
    pack = bench.nodes["pack"]
    for m, mid in enumerate(pack.module_ids):
        for c in range(12):
            assert abs(g(bench, f"dut.module{mid}.cell{c}") - pack.cells[m][c].v) < 0.0015
    assert abs(g(bench, "dut.pack.voltage") - sum(c.v for row in pack.cells for c in row)) < 0.2


def test_tc_cmu_03_absent_module_id_stays_init(bench):
    """TC-CMU-03: CMU id 4 is absent in the 7-module pack and stays INIT without fault."""
    boot(bench)
    assert g(bench, "dut.module4.state") == 0
    assert g(bench, "dut.module4.dtc") == 0


def test_tc_can_01_bms_frames_cycle_crc_counter(bench):
    """TC-CAN-01: 0x41A..0x41C every 100 ms with valid CRC and incrementing counter."""
    boot(bench)
    t0 = bench.t
    bench.run_for(2.0)
    for cid in (BMS_MSG_VOLTAGE, 0x41B, BMS_MSG_LIMITS):
        fr = frames(bench, "vcu", cid, t0)
        assert 18 <= len(fr) <= 22
        assert all(check_bms_frame(f.data) for f in fr)
        ctrs = [f.data[6] for f in fr]
        assert all(b == (a + 1) & 0x0F for a, b in zip(ctrs, ctrs[1:]))


@xfail_bug("BUG-21", "MSG4/MSG5 are documented as 1 Hz but sent at 10 Hz")
def test_tc_can_02_soc_and_hmi_at_1hz(bench):
    """TC-CAN-02: 0x41D and 0x41E are sent every 1000 ms (CAN_Message_Packing.md)."""
    boot(bench)
    t0 = bench.t
    bench.run_for(3.0)
    for cid in (BMS_MSG_SOC, BMS_MSG_HMI):
        assert 2 <= len(frames(bench, "vcu", cid, t0)) <= 4


def test_tc_can_03_pack_voltage_on_can(bench):
    """TC-CAN-03: 0x41A pack voltage equals the model within 0.5 V."""
    boot(bench)
    dec = bench.nodes["vcu"].rx["voltage"]
    assert abs(dec["pack_voltage"] - bench.get("pack.voltage")) < 0.5


@xfail_bug("BUG-08", "pack current is sent with discharge negative; documentation says discharge positive")
def test_tc_can_04_current_sign_discharge_positive(bench):
    """TC-CAN-04: discharge current is positive in 0x41A (CAN_Message_Packing.md sign convention)."""
    boot(bench)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 30)
    bench.run_for(1.0)
    assert bench.get("pack.current_a") > 50
    assert bench.nodes["vcu"].rx["voltage"]["pack_current"] > 50


@xfail_bug("BUG-12", "with no module OPERATING the firmware sends sentinel values (10 V -> byte overflow)")
def test_tc_can_05_no_garbage_when_battery_missing(make_bench):
    """TC-CAN-05: without CMU data the BMS sends 0 / 'not available', never wrapped sentinel values."""
    bench = make_bench()
    bench.set("cmu.all_silent", True)
    bench.run_for(1.0)
    dec = bench.nodes["vcu"].rx["voltage"]
    # firmware: lowest cell = 10.0 V sentinel * 50 = 500 -> uint8 = 244 -> 4.88 V on CAN
    assert dec["cell_min"] == 0.0 or dec["cell_min"] <= dec["cell_max"]
    assert bench.nodes["vcu"].rx["temp"]["temp_min"] <= bench.nodes["vcu"].rx["temp"]["temp_max"]


def test_tc_vcu_01_bad_crc_is_ignored(bench):
    """TC-VCU-01: a 0x437 frame with wrong CRC does not change the vehicle state or contactor request."""
    boot(bench)
    bench.set("vcu.crc_corrupt", True)
    bench.set("vcu.close_contactors", True)
    bench.set("vcu.vehicle_state", 6)
    bench.run_for(1.0)
    assert g(bench, "dut.contactor.state") == CM_OPEN
    assert g(bench, "dut.bms.vehicle_state") == 1
    assert g(bench, "dut.bms.vcu_timeout") == 1  # no valid frame -> timeout flag


def test_tc_vcu_02_timeout_flag(bench):
    """TC-VCU-02: VCU silence > 300 ms sets vcu_timeout; it clears with the next valid frame."""
    boot(bench)
    bench.set("vcu.transmit", False)
    bench.run_for(0.45)
    assert g(bench, "dut.bms.vcu_timeout") == 1
    bench.set("vcu.transmit", True)
    bench.run_for(0.25)
    assert g(bench, "dut.bms.vcu_timeout") == 0


@xfail_bug("BUG-20", "undefined vehicle state values are accepted without range check")
def test_tc_vcu_03_invalid_vehicle_state_rejected(bench):
    """TC-VCU-03: an out-of-range VehicleOperatingMode (e.g. 200) is not taken over."""
    boot(bench)
    bench.set("vcu.raw_state_override", 200)
    bench.run_for(0.5)
    assert g(bench, "dut.bms.vehicle_state") in range(-1, 10)


def test_tc_can_06_crc_helper_matches_firmware(luts):
    """TC-CAN-06: Python can_crc8 equals the firmware implementation (test oracle check)."""
    import random

    rnd = random.Random(3)
    for _ in range(50):
        d = bytes(rnd.randrange(256) for _ in range(7)) + b"\0"
        assert luts.L.tb_can_crc8(d) == can_crc8(d)


def test_tc_can_07_decoder_roundtrip():
    d = bytes([0x52, 0x0C, 0x88, 0x13, 190, 192, 3, 0])
    d = d[:7] + bytes([can_crc8(d)])
    dec = decode_bms_frame(BMS_MSG_VOLTAGE, d)
    assert dec["crc_ok"] and dec["pack_voltage"] == 315.4 and dec["pack_current"] == 0.0


def test_tc_cmu_04_rx_queue_does_not_overflow(bench):
    """TC-CMU-04: battery CAN RX buffer is drained fast enough (one frame per 2 ms task) with 7 modules."""
    boot(bench)
    bench.run_for(5.0)
    assert g(bench, "dut.can.battery.rx_dropped") == 0


@xfail_bug("BUG-13", "with 8 CMUs (64 frames per 104 ms) the 1 frame / 2 ms reader falls behind")
def test_tc_cmu_05_rx_queue_with_8_modules(make_bench):
    """TC-CMU-05: an 8-module pack is read without loss and without growing latency."""
    bench = make_bench(pack={"module_ids": [0, 1, 2, 3, 4, 5, 6, 7]})
    bench.set("vcu.vehicle_state", 1)
    bench.run_for(20.0)
    assert g(bench, "dut.can.battery.rx_dropped") == 0
    assert g(bench, "dut.pack.state") == 1  # no timeouts from stale queue


def test_tc_sys_02_eight_module_pack_reaches_operating(make_bench):
    """TC-SYS-02 (characterisation): with 8 modules PACK_WAIT_FOR_NUM_MODULES == 7 (exact compare)."""
    bench = make_bench(pack={"module_ids": [0, 1, 2, 3, 4, 5, 6, 7]})
    bench.set("vcu.vehicle_state", 1)
    bench.run_for(3.0)
    assert g(bench, "dut.pack.state") in (1, 2)


def test_tc_sys_03_bms_stays_init_without_shunt(make_bench):
    """TC-SYS-03: without shunt frames the BMS stays INIT (no current measurement -> no operation)."""
    bench = make_bench(models={"shunt": False})
    bench.run_for(3.0)
    assert g(bench, "dut.bms.state") == BMS_INIT
    assert g(bench, "dut.shunt.state") == 0


def _source_version() -> tuple[int, int, int]:
    import re
    from teensy_bms.protocol import REPO
    txt = (REPO / "src" / "version.h").read_text(encoding="utf-8")
    return tuple(int(re.search(rf"#define FW_VERSION_{k} (\d+)", txt).group(1)) for k in ("MAJOR", "MINOR", "PATCH"))


def test_tc_can_09_firmware_info_frame(bench):
    """TC-CAN-09 (#125): 0x421 every 1000 ms, standard ID, DLC 8: version from src/version.h; the SIL
    build has no git information, so the hash is 0 and flagged unknown (bit 1), not dirty."""
    boot(bench)
    start = bench.t
    bench.run_for(5.0)
    fr = [f for f in frames(bench, "vcu", 0x421, start) if f.src == "dut"]
    assert 4 <= len(fr) <= 6
    assert all(not f.ext and f.dlc == 8 for f in fr)
    assert all(0.9 <= b.t - a.t <= 1.1 for a, b in zip(fr, fr[1:]))
    major, minor, patch = _source_version()
    assert all(f.data == bytes([major, minor, patch, 0, 0, 0, 0, 0x02]) for f in fr)
    rx = bench.nodes["vcu"].rx["firmware"]
    assert (rx["major"], rx["minor"], rx["patch"], rx["git_unknown"]) == (major, minor, patch, 1)


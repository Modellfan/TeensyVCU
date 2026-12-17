"""Energy counters since BMS start for the mVCU trip computer (BMS-REQ-026, issue #123)."""

from __future__ import annotations

import pytest

from .conftest import VS_DRIVE, VS_STANDBY, boot, close_hv, g

ENERGY_ID = 0x420


def model_wh(bench) -> float:
    """Signed energy integrated by the shunt model (raw IVT-S sign: discharge positive)."""
    return bench.nodes["shunt"].wh_count


def drive(bench, kw: float, seconds: float) -> float:
    """Run at constant DC power and return the energy the shunt model saw (Wh, discharge > 0)."""
    w0 = model_wh(bench)
    bench.set("hv.drive_power_kw", kw)
    bench.run_for(seconds)
    bench.set("hv.drive_power_kw", 0.0)
    bench.run_for(0.5)
    return model_wh(bench) - w0


def counters(bench) -> tuple[float, float]:
    return g(bench, "dut.bms.energy_discharged_wh"), g(bench, "dut.bms.energy_charged_wh")


def test_tc_nrg_01_discharge_and_regen_are_counted_separately(bench):
    """TC-NRG-01: discharge only increases energy out, regen only energy in; both match the shunt within 1 %."""
    boot(bench, VS_DRIVE)
    close_hv(bench)
    out0, in0 = counters(bench)

    e_dis = drive(bench, 30.0, 60.0)
    out1, in1 = counters(bench)
    assert e_dis > 400
    assert abs((out1 - out0) - e_dis) <= 0.01 * e_dis + 1.0
    assert in1 - in0 < 0.5

    e_regen = -drive(bench, -20.0, 30.0)
    out2, in2 = counters(bench)
    assert e_regen > 100
    assert abs((in2 - in1) - e_regen) <= 0.01 * e_regen + 1.0
    assert out2 - out1 < 0.5


def test_tc_nrg_02_frame_0x420(bench):
    """TC-NRG-02: 0x420 every 1000 ms, DLC 8, valid CRC, continuous counter, 0.01 kWh truncated values."""
    sent = []
    bench.trace_listeners.append(sent.append)
    boot(bench, VS_DRIVE)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 40.0)
    bench.run_for(20.0)
    bench.set("hv.drive_power_kw", 0.0)
    bench.run_for(1.5)
    start = bench.t
    bench.run_for(5.0)

    frames = [f for f in sent if f.bus == "vcu" and f.src == "dut" and f.id == ENERGY_ID and f.t > start]
    assert 4 <= len(frames) <= 6
    assert all(not f.ext and f.dlc == 8 for f in frames)
    assert all(0.9 <= b.t - a.t <= 1.1 for a, b in zip(frames, frames[1:]))
    vcu = bench.nodes["vcu"]
    assert vcu.crc_errors == 0 and vcu.counter_errors == 0
    rx = vcu.rx["energy"]
    out_wh, in_wh = counters(bench)
    assert rx["energy_discharged_kwh"] == int(out_wh // 10) / 100.0
    assert rx["energy_charged_kwh"] == int(in_wh // 10) / 100.0
    assert rx["energy_discharged_kwh"] > 0.15


class TripAccumulator:
    """Receiver contract of 0x420 (what the mVCU does, BMS-DEC-015): add the change of each counter;
    a counter lower than the last value means the BMS restarted, then the new value is the change."""

    def __init__(self):
        self.last = None
        self.out_kwh = 0.0
        self.in_kwh = 0.0
        self.restarts = 0

    def feed(self, out_kwh: float, in_kwh: float) -> None:
        if self.last is not None:
            lo, li = self.last
            if out_kwh < lo or in_kwh < li:
                self.restarts += 1
                lo, li = 0.0, 0.0
            self.out_kwh += out_kwh - lo
            self.in_kwh += in_kwh - li
        self.last = (out_kwh, in_kwh)


def test_tc_nrg_03_restart_starts_at_zero_and_receiver_keeps_trip(bench):
    """TC-NRG-03: nothing is stored; after a BMS restart both counters start at 0 and a receiver
    that follows the 0x420 contract still sums the whole trip within the CAN resolution."""
    trip = TripAccumulator()

    def on_frame(f):
        if f.bus == "vcu" and f.src == "dut" and f.id == ENERGY_ID:
            d = f.data
            trip.feed(int.from_bytes(d[0:3], "little") / 100.0, int.from_bytes(d[3:6], "little") / 100.0)

    bench.trace_listeners.append(on_frame)
    boot(bench, VS_DRIVE)
    close_hv(bench)
    e_dis = drive(bench, 30.0, 30.0)
    e_regen = -drive(bench, -15.0, 10.0)
    bench.set("vcu.vehicle_state", VS_STANDBY)
    bench.run_for(1.5)
    out_before, in_before = counters(bench)
    assert out_before > 200 and in_before > 30

    bench.nodes["dut"].power_cycle()
    boot(bench, VS_DRIVE)
    out_boot, in_boot = counters(bench)
    assert out_boot < 1.0 and in_boot < 1.0  # counted from 0 again (only the start-up seconds)

    close_hv(bench)
    e_dis += drive(bench, 30.0, 20.0)
    bench.run_for(1.5)
    assert trip.restarts == 1
    # each segment loses at most one 10 Wh step to truncation
    assert abs(trip.out_kwh * 1000.0 - e_dis) <= 0.01 * e_dis + 20.0
    assert abs(trip.in_kwh * 1000.0 - e_regen) <= 0.01 * e_regen + 20.0


def test_tc_nrg_04_missing_power_frames_still_counted(bench):
    """TC-NRG-04: while the W frames are missing the Wh counter still counts the energy."""
    boot(bench, VS_DRIVE)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 30.0)
    bench.run_for(2.0)
    out0, in0 = counters(bench)
    w0 = model_wh(bench)
    bench.set("shunt.silent_channel", "W")
    bench.run_for(5.0)
    bench.set("shunt.silent_channel", "none")
    bench.run_for(5.0)
    out1, in1 = counters(bench)
    e = model_wh(bench) - w0
    assert abs((out1 - out0) - e) <= 0.01 * e + 2.0
    assert in1 - in0 < 0.5


def test_tc_nrg_05_shunt_silent_gap_is_counted(bench):
    """TC-NRG-05: all shunt frames lost for 2 s: the energy of the gap is counted with the next Wh frame."""
    boot(bench, VS_DRIVE)
    close_hv(bench)
    bench.set("hv.drive_power_kw", 30.0)
    bench.run_for(2.0)
    out0, _ = counters(bench)
    w0 = model_wh(bench)
    bench.set("shunt.silent", True)
    bench.run_for(2.0)
    bench.set("shunt.silent", False)
    bench.run_for(3.0)
    out1, _ = counters(bench)
    e = model_wh(bench) - w0
    assert abs((out1 - out0) - e) <= 0.01 * e + 2.0
    assert g(bench, "dut.shunt.wh_rebase_count") == 0


@pytest.mark.parametrize("start,kw", [(2**31 - 100, 30.0), (-(2**31) + 100, -20.0)])
def test_tc_nrg_06_wh_counter_overflow(bench, start, kw):
    """TC-NRG-06: the IVT-S Wh counter passes +-2^31 (wraps in 32 bit): counted as a normal change."""
    bench.set("shunt.wh_counter_start", float(start))
    bench.nodes["shunt"].reset()
    boot(bench, VS_DRIVE)
    close_hv(bench)
    out0, in0 = counters(bench)
    e = drive(bench, kw, 40.0)  # > 200 Wh: crosses the limit
    out1, in1 = counters(bench)
    assert abs(model_wh(bench)) > 2**31  # the raw value really wrapped
    assert g(bench, "dut.shunt.wh_rebase_count") == 0
    if kw > 0:
        assert abs((out1 - out0) - e) <= 0.01 * e + 2.0 and in1 - in0 < 0.5
    else:
        assert abs((in1 - in0) + e) <= 0.01 * -e + 2.0 and out1 - out0 < 0.5


def test_tc_nrg_07_shunt_restart_jump_not_counted(bench):
    """TC-NRG-07: the shunt restarts and its counter jumps from 1 MWh to 0: no energy is added for the
    jump, counting continues."""
    bench.set("shunt.wh_counter_start", 1.0e6)
    bench.nodes["shunt"].reset()
    boot(bench, VS_DRIVE)
    close_hv(bench)
    drive(bench, 30.0, 10.0)
    out0, in0 = counters(bench)
    bench.set("shunt.wh_counter_start", 0.0)
    bench.nodes["shunt"].reset()
    bench.run_for(2.0)
    out1, in1 = counters(bench)
    assert g(bench, "dut.shunt.wh_rebase_count") == 1
    assert out1 - out0 < 5.0 and in1 - in0 < 5.0
    e = drive(bench, 30.0, 10.0)
    out2, _ = counters(bench)
    assert abs((out2 - out1) - e) <= 0.01 * e + 2.0

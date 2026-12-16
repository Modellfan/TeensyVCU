"""Issue #124: contactor telemetry must not use OpenInverter SDO identifiers."""

import pytest

from .conftest import boot, close_hv


@pytest.mark.parametrize("condition,payload", [
    ("open", "01 00 00 01 00 01 00 13"),
    ("closed", "04 00 00 03 00 03 00 1f"),
    ("loaded", "04 00 00 03 00 03 00 0f"),
    ("supply_lost", "07 01 00 01 00 01 00 11"),
])
def test_tc_can_08_contactor_telemetry_avoids_sdo(bench, condition, payload):
    """TC-CAN-08: standard 0x41F, DLC 8, 100 ms; unchanged states/DTC/flags.

    Golden payloads follow CAN_Message_Packing.md with the default timed strategy.
    Capture from boot, including transitions, so an old-ID compatibility copy or
    a startup-only SDO collision cannot hide outside the steady-state window.
    """
    sent = []
    bench.trace_listeners.append(sent.append)
    boot(bench)
    if condition in ("closed", "loaded"):
        close_hv(bench)
    if condition == "loaded":
        bench.set("hv.drive_power_kw", 30.0)
    elif condition == "supply_lost":
        bench.set("hv.coil_supply", False)
    bench.run_for(0.5)
    start = bench.t
    bench.run_for(2.0)

    bms_frames = [f for f in sent if f.bus == "vcu" and f.src == "dut"]
    assert bms_frames
    assert not [f for f in bms_frames if 0x580 <= f.id <= 0x67F]
    telemetry = [f for f in bms_frames if f.id == 0x41F and f.t > start]
    assert 19 <= len(telemetry) <= 21
    assert all(not f.ext and not f.rtr and not f.fd and f.dlc == 8 for f in telemetry)
    assert all(0.090 <= b.t - a.t <= 0.110 for a, b in zip(telemetry, telemetry[1:]))
    assert all(f.data == bytes.fromhex(payload) for f in telemetry)

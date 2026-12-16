"""Fixtures and helpers for the TeensyVCU SIL tests."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

import pytest

XIL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(XIL))
sys.path.insert(0, str(XIL / "xilbench"))

from teensy_bms.bench_setup import create_bench  # noqa: E402
from teensy_bms.firmware_build import build_firmware  # noqa: E402

# Enum values (src/)
BMS_INIT, BMS_OPERATING, BMS_SHUTDOWN, BMS_FAULT = 0, 1, 2, 3
CM_INIT, CM_OPEN, CM_CLOSING_PRE, CM_CLOSING_POS, CM_CLOSED, CM_OPENING_POS, CM_OPENING_PRE, CM_FAULT = range(8)
VS_STANDBY, VS_DRIVE, VS_CHARGE = 1, 6, 7


def xfail_bug(bug: str, text: str):
    """Mark a test that describes required behaviour the firmware does not show yet."""
    return pytest.mark.xfail(strict=True, reason=f"{bug}: {text} (see BUGS.md)")


@pytest.fixture(scope="session", autouse=True)
def firmware_lib():
    return build_firmware()


@pytest.fixture
def bench():
    b = create_bench("sil", bench={"speed": 0})
    yield b
    b.nodes["dut"].fw.close()


@pytest.fixture
def make_bench():
    made = []

    def _make(**over):
        b = create_bench("sil", bench={"speed": 0}, **over)
        made.append(b)
        return b

    yield _make
    for b in made:
        if "dut" in b.nodes and getattr(b.nodes["dut"], "fw", None):
            b.nodes["dut"].fw.close()


def g(bench, path):
    return bench.get(path)


def boot(bench, vehicle_state: int = VS_STANDBY, timeout: float = 5.0) -> None:
    bench.set("vcu.vehicle_state", vehicle_state)
    ok = bench.run_until(lambda: bench.get("dut.bms.state") == BMS_OPERATING, timeout)
    assert ok, f"BMS not OPERATING after boot: state={bench.get('dut.bms.state')}"


def close_hv(bench, timeout: float = 6.0) -> None:
    bench.set("vcu.close_contactors", True)
    ok = bench.run_until(lambda: bench.get("dut.contactor.state") == CM_CLOSED, timeout)
    assert ok, f"contactors not closed: manager={bench.get('dut.contactor.state')} dtc={bench.get('dut.contactor.dtc')}"


class Luts:
    """Direct access to the firmware lookup tables (shim/lut_hooks.cpp)."""

    def __init__(self, lib_path):
        from xilbench.dut.native import NativeFirmware

        self.fw = NativeFirmware(lib_path)
        L = self.fw._lib
        d = ctypes.c_double
        for n, args in {"tb_soc_from_ocv": [d, d], "tb_charge_peak_limit": [d], "tb_charge_cont_limit": [d],
                        "tb_discharge_peak_limit": [d], "tb_discharge_cont_limit": [d],
                        "tb_resistance_mohm": [d, d, ctypes.c_int]}.items():
            fn = getattr(L, n)
            fn.argtypes = args
            fn.restype = d
        L.tb_can_crc8.argtypes = [ctypes.c_char_p]
        L.tb_can_crc8.restype = ctypes.c_int
        # CoulombCounting hooks (shim/cc_hooks.cpp)
        i = ctypes.c_int
        L.tb_cc_init.argtypes = [d, d, d, i, d, d, i, d]
        L.tb_cc_init.restype = None
        L.tb_cc_step.argtypes = [d, d, i, d, d, d, i]
        L.tb_cc_step.restype = None
        L.tb_cc_get.argtypes = [i]
        L.tb_cc_get.restype = d
        self.L = L


@pytest.fixture(scope="session")
def luts(firmware_lib):
    lut = Luts(firmware_lib)
    yield lut
    lut.fw.close()

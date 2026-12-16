"""Lookup tables in src/utils (BMS-REQ-012, BMS-REQ-017, BUG-02).

The tables are read from the header files themselves, so every grid point of every table is
checked against the firmware's interpolation (shim/lut_hooks.cpp) without copying values into
the test. A table whose axis is not ascending, or whose rows/columns are swapped against its
axes, fails here.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

UTILS = Path(__file__).resolve().parents[3] / "src" / "utils"


def _arrays(header: str) -> dict[str, list]:
    """All `static const float name[..](..) = {...};` arrays of a header; 2D arrays as list of rows."""
    text = (UTILS / header).read_text(encoding="utf-8")
    out = {}
    for m in re.finditer(r"static const float (\w+)((?:\[\d+\])+) LUT_PROGMEM = \{(.*?)\n\};", text, re.S):
        body = m.group(3)
        if m.group(2).count("[") == 2:
            out[m.group(1)] = [[float(x) for x in r.split(",") if x.strip()] for r in re.findall(r"\{([^{}]*)\}", body)]
        else:
            out[m.group(1)] = [float(x) for x in body.replace("\n", " ").split(",") if x.strip()]
    return out


CUR = _arrays("current_limit_lookup.h")
SOC = _arrays("soc_lookup.h")
RES = _arrays("resistance_lookup.h")

AXES = {
    "current_limit_lookup.h:kCurrentLimitTemps": CUR["kCurrentLimitTemps"],
    "soc_lookup.h:kVoltageLevels": SOC["kVoltageLevels"],
    "soc_lookup.h:kTemperatureLevels": SOC["kTemperatureLevels"],
    "resistance_lookup.h:kResistanceSocLevels": RES["kResistanceSocLevels"],
    "resistance_lookup.h:kResistanceTemperatureLevels": RES["kResistanceTemperatureLevels"],
}


@pytest.mark.parametrize("name", sorted(AXES))
def test_tc_lut_01_axes_ascending(name):
    """TC-LUT-01: every interpolation axis is strictly ascending (Map2D/Map3D requirement)."""
    ax = AXES[name]
    assert all(b > a for a, b in zip(ax, ax[1:])), f"{name} not ascending: {ax}"


@pytest.mark.parametrize("fn,table", [
    ("tb_charge_peak_limit", "kChargeCurrentLimitPeak"),
    ("tb_charge_cont_limit", "kChargeCurrentLimitContinuous"),
    ("tb_discharge_peak_limit", "kDischargeCurrentLimitPeak"),
    ("tb_discharge_cont_limit", "kDischargeCurrentLimitContinuous"),
])
def test_tc_lut_02_current_limits_grid_and_midpoints(luts, fn, table):
    """TC-LUT-02: current limit(T) hits every table point, interpolates linearly between points and
    clamps to the end values outside the axis."""
    f = getattr(luts.L, fn)
    xs, ys = CUR["kCurrentLimitTemps"], CUR[table]
    for x, y in zip(xs, ys):
        assert f(x) == pytest.approx(y, abs=1e-3), f"{fn}({x})"
    for (x0, y0), (x1, y1) in zip(zip(xs, ys), zip(xs[1:], ys[1:])):
        assert f((x0 + x1) / 2) == pytest.approx((y0 + y1) / 2, abs=1e-3), f"{fn}({(x0 + x1) / 2})"
    assert f(xs[0] - 10) == pytest.approx(ys[0], abs=1e-3)
    assert f(xs[-1] + 10) == pytest.approx(ys[-1], abs=1e-3)


def _grid_check(f, x1s, x2s, table, what):
    for i, x1 in enumerate(x1s):
        for j, x2 in enumerate(x2s):
            assert f(x2, x1) == pytest.approx(table[i][j], abs=1e-3), f"{what}(T={x2}, {x1})"
    # cell centres: bilinear mean of the four corners
    for i in range(len(x1s) - 1):
        for j in range(len(x2s) - 1):
            x1 = (x1s[i] + x1s[i + 1]) / 2
            x2 = (x2s[j] + x2s[j + 1]) / 2
            exp = (table[i][j] + table[i + 1][j] + table[i][j + 1] + table[i + 1][j + 1]) / 4
            assert f(x2, x1) == pytest.approx(exp, abs=1e-3), f"{what}(T={x2}, {x1})"


def test_tc_lut_03_soc_from_ocv_grid(luts):
    """TC-LUT-03: SOC(OCV, T) hits every table point and interpolates bilinearly inside each cell."""
    _grid_check(luts.L.tb_soc_from_ocv, SOC["kVoltageLevels"], SOC["kTemperatureLevels"], SOC["kSocTable"], "SOC")


def test_tc_lut_04_soc_from_ocv_monotonic(luts):
    """TC-LUT-04: SOC(OCV) never falls with rising voltage and stays within 0..100 % (25 degC, 3.0..4.3 V)."""
    vs = [3.00 + 0.005 * k for k in range(261)]
    for t in (-25.0, 0.0, 25.0, 40.0):
        socs = [luts.L.tb_soc_from_ocv(t, v) for v in vs]
        assert all(0.0 <= s <= 100.0 for s in socs), t
        assert all(b >= a - 1e-6 for a, b in zip(socs, socs[1:])), t


@pytest.mark.parametrize("idx,table", [(0, "kResistanceTable413A"), (1, "kResistanceTable294A")])
def test_tc_lut_05_resistance_grid(luts, idx, table):
    """TC-LUT-05: R0(SOC, T) hits every table point and interpolates bilinearly inside each cell."""
    _grid_check(lambda t, soc: luts.L.tb_resistance_mohm(t, soc, idx),
                RES["kResistanceSocLevels"], RES["kResistanceTemperatureLevels"], RES[table], "R0")

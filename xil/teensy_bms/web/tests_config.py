"""Test tab configuration for the TeensyVCU dashboard.

Groups tests by requirement (mapping TC → REQ from TESTPLAN.md, titles from
REQUIREMENTS.md) and defines how a test is replayed live (fresh SIL bench).
"""

from __future__ import annotations

import re
from pathlib import Path

from xilbench.web.testrunner import TestConfig, tc_id

XIL = Path(__file__).resolve().parents[2]
REPO = XIL.parent


def _req_titles() -> dict[str, str]:
    path = REPO / "REQUIREMENTS.md"
    if not path.exists():
        return {}
    return dict(re.findall(r"^### (BMS-REQ-\d+) – (.+)$", path.read_text(encoding="utf-8"), re.M))


def _tc_to_req() -> dict[str, str]:
    path = REPO / "TESTPLAN.md"
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\|\s*(BMS-REQ-\d+)\s*\|([^|]*)\|", line)
        if not m:
            continue
        for tc in re.findall(r"TC-[A-Z]+-\d+", m.group(2)):
            out.setdefault(tc, m.group(1))
    return out


def build_test_config(report_dir: Path | None = None) -> TestConfig:
    titles = _req_titles()
    tc_req = _tc_to_req()
    order = [f"{r} – {t}" for r, t in sorted(titles.items())]

    def group_of(item: dict) -> str:
        req = tc_req.get(tc_id(item))
        if req:
            return f"{req} – {titles.get(req, '')}".rstrip(" –")
        if item["file"].startswith("xilbench/"):
            return "Bench framework (xilbench)"
        if "test_xil_paths" in item["file"]:
            return "Bench set-ups (SIL + external ECU, web API)"
        return item["file"]

    def fresh_bench(ctx, **overrides):
        return ctx.new_bench(**overrides)

    return TestConfig(
        cwd=str(XIL),
        paths=["teensy_bms/tests", "xilbench/tests"],
        pythonpath=[str(XIL), str(XIL / "xilbench")],
        group_of=group_of,
        group_order=order + ["Bench set-ups (SIL + external ECU, web API)", "Bench framework (xilbench)"],
        report_dir=str(report_dir or (XIL / "teensy_bms" / "build" / "reports")),
        title="TeensyVCU BMS – SIL test report",
        replay_fixtures={
            "bench": lambda ctx: fresh_bench(ctx),
            "make_bench": lambda ctx: (lambda **over: fresh_bench(ctx, **over)),
        },
    )

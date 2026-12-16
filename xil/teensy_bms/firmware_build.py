"""Host build of the TeensyVCU firmware (src/ is compiled unchanged)."""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE.parent / "xilbench"))

from xilbench.build import NativeBuildSpec, build  # noqa: E402
from xilbench.tasktrace import instrument_taskscheduler  # noqa: E402

SRC = REPO / "src"
PIO_LIBS = REPO / ".pio" / "libdeps" / "teensy41"


def spec(defines: dict | None = None, name: str = "teensy_bms_fw") -> NativeBuildSpec:
    include_dirs = [str(SRC)]
    real_scheduler = PIO_LIBS / "TaskScheduler" / "src"
    if real_scheduler.exists():
        # real library (faithful task timing), copied with trace hooks for the Task timing view
        traced = instrument_taskscheduler(real_scheduler, HERE / "build" / "TaskScheduler_traced")
        include_dirs.append(str(traced or real_scheduler))
    else:
        include_dirs.append(str(HERE.parent / "xilbench" / "xilbench" / "harness" / "libs" / "TaskScheduler"))
    return NativeBuildSpec(
        name=name,
        sources=[str(SRC / "**" / "*.cpp")],
        include_dirs=include_dirs,
        defines=defines or {},
        harness_libs=["ACAN_T4", "WDT_T4"],
        extra_sources=[str(HERE / "shim" / n) for n in ("probes.cpp", "lut_hooks.cpp", "cc_hooks.cpp")],
        build_dir=str(HERE / "build"),
        platform="teensy4",
    )


def build_firmware(force: bool = False, verbose: bool = False, defines: dict | None = None) -> Path:
    return build(spec(defines), force=force, verbose=verbose)


if __name__ == "__main__":
    print(build_firmware(force="--force" in sys.argv, verbose="-v" in sys.argv))

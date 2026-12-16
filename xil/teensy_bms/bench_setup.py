"""Builds the TeensyVCU bench from a configuration (TOML file or dict).

Topology (logical buses = Teensy CAN controllers):
    shunt   = can1  IVT-S shunt          (ISA_SHUNT_CAN)
    battery = can2  BMW i3 CMUs          (BATTERY_CAN)
    vcu     = can3  VCU <-> BMS          (BMS_CAN)

Every bus can stay virtual or be mapped to a hardware channel; every model can
be switched off. Typical setups:

    sil.toml           firmware on the PC, everything simulated
    sil_real_vcu.toml  firmware on the PC, real VCU (e.g. ZombieVerter) on vcu bus
    hil_gvret.toml     real Teensy, models talk through a GVRET adapter
    hil_canivore.toml  real Teensy, models talk through SLCAN/CANivore adapters
"""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "xilbench"))

from xilbench.backends import open_channel  # noqa: E402
from xilbench.bench import Bench  # noqa: E402
from xilbench.dut.nodes import ExternalDut, NativeDut, PinLink  # noqa: E402
from xilbench.scenario import ScenarioPlayer  # noqa: E402

from .models.bmw_i3_cmu import BmwI3Cmus  # noqa: E402
from .models.hv_circuit import HvCircuit  # noqa: E402
from .models.ivt_shunt import IvtShunt  # noqa: E402
from .models.pack import PackModel  # noqa: E402
from .models.vcu import VcuSim  # noqa: E402

BUS_INDEX = {"shunt": 0, "battery": 1, "vcu": 2}

# Pins from src/settings.h. Feedback inputs are active LOW (CONTACTOR_CLOSED_STATE).
PIN_LINKS = [
    PinLink(4, "pos_coil", "out"),
    PinLink(3, "pre_coil", "out"),
    PinLink(13, "led", "out"),
    PinLink(8, "pos_fb", "in", invert=True),
    PinLink(5, "pre_fb", "in", invert=True),
    PinLink(28, "neg_fb", "in", invert=True),
    PinLink(6, "supply_ok", "in", invert=True),
]

DEFAULT_CONFIG = {
    "bench": {"speed": 1.0, "tick_ms": 1.0},
    "buses": {b: {"bitrate": 500_000, "channel": "virtual"} for b in BUS_INDEX},
    "models": {"vcu": True, "shunt": True, "cmu": True},
    "pack": {"module_ids": [0, 1, 2, 3, 5, 6, 7], "soc": 60.0, "ambient_c": 20.0},
    "dut": {"kind": "native", "loop_period_us": 100, "defines": {}},
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load_config(path: str | Path | None = None, overrides: dict | None = None) -> dict:
    cfg = DEFAULT_CONFIG
    if path:
        p = Path(path)
        if not p.exists():
            p = HERE / "configs" / f"{path}.toml"
        cfg = _merge(cfg, tomllib.loads(p.read_text(encoding="utf-8")))
    if overrides:
        cfg = _merge(cfg, overrides)
    return cfg


def create_bench(config: str | Path | dict | None = None, **overrides) -> Bench:
    cfg = load_config(config, overrides) if not isinstance(config, dict) else _merge(DEFAULT_CONFIG, config)
    bench = Bench(tick_s=cfg["bench"]["tick_ms"] / 1000.0, name="TeensyVCU BMS")
    bench.speed = cfg["bench"]["speed"]
    bench.config = cfg

    for bus, bcfg in cfg["buses"].items():
        bench.add_bus(bus, bcfg.get("bitrate", 500_000), open_channel(bcfg.get("channel"), bcfg.get("bitrate", 500_000)))

    pcfg = cfg["pack"]
    pack = bench.add_node(PackModel(module_ids=pcfg["module_ids"], soc_pct=pcfg["soc"], ambient_c=pcfg["ambient_c"]))
    hv = bench.add_node(HvCircuit(pack))
    if cfg["models"].get("shunt", True):
        bench.add_node(IvtShunt(hv))
    if cfg["models"].get("cmu", True):
        bench.add_node(BmwI3Cmus(pack))
    if cfg["models"].get("vcu", True):
        bench.add_node(VcuSim())

    player = ScenarioPlayer(library={})
    player.load_dir(HERE / "scenarios")
    bench.add_node(player)

    dcfg = cfg["dut"]
    if dcfg["kind"] == "native":
        from .firmware_build import build_firmware

        defines = dcfg.get("defines") or {}
        lib = build_firmware(defines=defines)
        bench.add_node(NativeDut("dut", lambda: str(lib), BUS_INDEX, PIN_LINKS,
                                 loop_period_us=dcfg.get("loop_period_us", 100),
                                 boot_delay_ms=dcfg.get("boot_delay_ms", 300.0)))
    elif dcfg["kind"] == "external":
        bench.add_node(ExternalDut("dut", tuple(BUS_INDEX), serial_port=dcfg.get("serial")))
        bench.realtime_required = True
    # kind == "none": only models (e.g. replay or pure model tests)

    # Inputs are valid from t=0 (models computed once before the first firmware step)
    hv.step(0.0, 0.0)
    if "dut" in bench.nodes and dcfg["kind"] == "native":
        bench.nodes["dut"].boot()  # (re)boot now that the bench and input levels exist
    bench.log_event(f"bench created: dut={dcfg['kind']}, buses=" +
                    ", ".join(f"{b}={c.get('channel', 'virtual')}" for b, c in cfg["buses"].items()))
    return bench

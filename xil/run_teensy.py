"""Start the TeensyVCU bench with the web dashboard.

    python xil/run_teensy.py                       # SIL, everything simulated
    python xil/run_teensy.py --config sil_real_vcu --vcu gvret:COM7#0
    python xil/run_teensy.py --config hil_gvret --shunt gvret:COM7#0 --battery gvret:COM7#1 --vcu gvret:COM7#2

Bus options override the channel of the config: virtual | gvret:COMx#n |
gvret-tcp:host:port#n | slcan:COMx | canivore:<port number> | <python-can interface>:<channel>
"""

from __future__ import annotations

import argparse
import sys
import threading
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "xilbench"))

from teensy_bms.bench_setup import create_bench, load_config  # noqa: E402
from teensy_bms.web.layout import build_layout  # noqa: E402
from teensy_bms.web.sl_charts import chart_signals  # noqa: E402
from teensy_bms.web.sl_model import build_sl_model  # noqa: E402
from teensy_bms.web.tests_config import build_test_config  # noqa: E402
from xilbench.web.server import serve  # noqa: E402
from xilbench.runstore import RunStore  # noqa: E402
from xilbench.web.testrunner import BenchContext  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default="sil", help="config name in teensy_bms/configs or a .toml path")
    for bus in ("shunt", "battery", "vcu"):
        ap.add_argument(f"--{bus}", help=f"hardware channel for the {bus} bus")
    ap.add_argument("--no-vcu-model", action="store_true", help="disable the VCU emulation (real VCU connected)")
    ap.add_argument("--dut", choices=["native", "external", "none"], help="override DUT kind")
    ap.add_argument("--serial", help="serial port of the real Teensy console (dut=external)")
    ap.add_argument("--speed", type=float, help="real-time factor for pure SIL (0 = max)")
    ap.add_argument("--port", type=int, default=8050)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--paused", action="store_true", help="do not start the simulation automatically")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-tests", action="store_true", help="hide the Tests tab")
    ap.add_argument("--simulink", action="store_true", help="open the Simulink-style view in the browser")
    ap.add_argument("--record-dir", default=str(HERE / "recordings"),
                    help="folder for recorded runs (signals, CAN frames, task runs; not in git)")
    ap.add_argument("--no-record", action="store_true", help="keep recordings in memory only")
    args = ap.parse_args()

    over: dict = {"buses": {}, "models": {}, "dut": {}, "bench": {}}
    for bus in ("shunt", "battery", "vcu"):
        if getattr(args, bus):
            over["buses"][bus] = {"channel": getattr(args, bus)}
    if args.no_vcu_model:
        over["models"]["vcu"] = False
    if args.dut:
        over["dut"]["kind"] = args.dut
    if args.serial:
        over["dut"]["serial"] = args.serial
    if args.speed is not None:
        over["bench"]["speed"] = args.speed
    cfg = load_config(args.config, over)
    bench = create_bench(cfg)
    layout = build_layout(len(cfg["pack"]["module_ids"]))
    layout["simulink"] = build_sl_model(len(cfg["pack"]["module_ids"]), cfg["pack"]["module_ids"])  # /simulink
    state_sigs = chart_signals(layout["simulink"]["charts"])
    # every signal, parameter, CAN frame and task run of every run on disk (playback, re-run,
    # export); state machines every tick
    store = None if args.no_record else RunStore(args.record_dir)
    bench.enable_recorder(store=store).fast.update(state_sigs)
    url = f"http://{args.host}:{args.port}/"
    print(f"xilbench TeensyVCU: {url}   (Simulink-style view: {url}simulink)")
    if not args.no_browser:
        threading.Timer(1.5, lambda: webbrowser.open(url + ("simulink" if args.simulink else ""))).start()
    # Test tab: replays always use a fresh pure-SIL bench (same set-up as the pytest fixtures)
    def replay_bench(**over):
        b = create_bench("sil", bench={"speed": 1.0}, **over)
        b.enable_recorder(store=store).fast.update(state_sigs)
        return b

    # re-run of a recorded run ("continue from here"): same configuration as the live bench
    def same_bench():
        b = create_bench(cfg)
        b.enable_recorder(store=store).fast.update(state_sigs)
        return b

    ctx = BenchContext(bench, factory=replay_bench, same_factory=same_bench if store is not None else None)
    if any(getattr(n, "task_trace", None) is not None for n in bench.nodes.values()):
        layout["tabs"].append({"title": "Task timing", "panels": [{"type": "tasks", "title": "Scheduler trace (AUTOSAR-style)", "span": 12}]})
    if not args.no_tests:
        layout["tabs"].append({"title": "Tests", "panels": [{"type": "tests", "title": "SIL test suite", "span": 12}]})
    try:
        serve(ctx, layout, assets_dir=HERE / "teensy_bms" / "web", host=args.host, port=args.port,
              start=not args.paused, tests=None if args.no_tests else build_test_config())
    finally:
        ctx.bench.close()


if __name__ == "__main__":
    main()

"""Stand-alone simulated VCU as its own ECU process.

Joins any bus (vcan, socketcan, GVRET, SLCAN …), sends 0x437 and prints what the
BMS reports. Several such processes plus the BMS bench form a multi-ECU network:

    python xil/run_teensy.py --vcu vcan:car --no-vcu-model         # BMS (simulated Teensy)
    python xil/teensy_bms/tools/sim_vcu.py --bus vcan:car --state STANDBY --close
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

XIL = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(XIL))
sys.path.insert(0, str(XIL / "xilbench"))

from teensy_bms.models.vcu import VcuSim  # noqa: E402
from teensy_bms.protocol import CONTACTOR_MANAGER_STATES, VEHICLE_STATES  # noqa: E402
from xilbench.backends import open_channel  # noqa: E402
from xilbench.bench import Bench  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--bus", required=True, help="channel spec, e.g. vcan:car, socketcan:can0, gvret:COM7#2")
    ap.add_argument("--state", default="STANDBY", choices=list(VEHICLE_STATES))
    ap.add_argument("--close", action="store_true", help="request contactors closed")
    ap.add_argument("--duration", type=float, default=0, help="seconds, 0 = until Ctrl+C")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    bench = Bench(name="sim VCU")
    bench.add_bus("vcu", channel=open_channel(args.bus))
    vcu = bench.add_node(VcuSim())
    vcu.set_param("vehicle_state", VEHICLE_STATES[args.state])
    vcu.set_param("close_contactors", args.close)
    bench.start()
    t_end = time.time() + args.duration if args.duration else None
    try:
        while t_end is None or time.time() < t_end:
            time.sleep(1.0)
            if not args.quiet:
                lim = vcu.rx.get("limits", {})
                volt = vcu.rx.get("voltage", {})
                print(f"BMS alive={vcu.bms_alive()} pack={volt.get('pack_voltage')} V "
                      f"contactors={CONTACTOR_MANAGER_STATES.get(lim.get('contactor_state'), '-')} "
                      f"limits dis/chg={lim.get('max_discharge')}/{lim.get('max_charge')} A", flush=True)
    except KeyboardInterrupt:
        pass
    finally:
        bench.close()


if __name__ == "__main__":
    main()

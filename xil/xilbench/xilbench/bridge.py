"""Forward CAN frames between two channels in both directions.

Connects a virtual bus with real hardware or with a Linux SocketCAN network so
that several ECUs - simulated ones in different processes and real ones - share
one bus:

    python -m xilbench.bridge vcan:car gvret:COM7#0          # virtual bus <-> real bus
    python -m xilbench.bridge vcan:car cannelloni:192.168.1.5:20000
    python -m xilbench.bridge socketcan:can0 vcan:car        # on Linux / WSL

Options: --ids 437,41A  forward only these IDs (hex); --stats N  print counters every N s.
"""

from __future__ import annotations

import argparse
import time

from .backends import open_channel


def bridge(a_spec: str, b_spec: str, bitrate: int = 500_000, ids: set[int] | None = None,
           stats_every: float = 5.0, duration: float | None = None) -> dict:
    a = open_channel(a_spec, bitrate)
    b = open_channel(b_spec, bitrate)
    if a is None or b is None:
        raise SystemExit("both sides must be real channels (not 'virtual')")
    counts = {"a_to_b": 0, "b_to_a": 0}
    t_end = time.monotonic() + duration if duration else None
    t_stat = time.monotonic() + stats_every
    try:
        while t_end is None or time.monotonic() < t_end:
            moved = False
            for src, dst, key in ((a, b, "a_to_b"), (b, a, "b_to_a")):
                for f in src.poll():
                    if ids and f.id not in ids:
                        continue
                    dst.send(f)
                    counts[key] += 1
                    moved = True
            if not moved:
                time.sleep(0.0005)
            if stats_every and time.monotonic() >= t_stat:
                t_stat += stats_every
                print(f"{a.name} -> {b.name}: {counts['a_to_b']}   {b.name} -> {a.name}: {counts['b_to_a']}")
    except KeyboardInterrupt:
        pass
    finally:
        a.close()
        b.close()
    return counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--bitrate", type=int, default=500_000)
    ap.add_argument("--ids", help="comma separated hex IDs to forward (default: all)")
    ap.add_argument("--stats", type=float, default=5.0)
    args = ap.parse_args()
    ids = {int(x, 16) for x in args.ids.split(",")} if args.ids else None
    print(f"bridging {args.a} <-> {args.b} (Ctrl+C to stop)")
    bridge(args.a, args.b, args.bitrate, ids, args.stats)


if __name__ == "__main__":
    main()

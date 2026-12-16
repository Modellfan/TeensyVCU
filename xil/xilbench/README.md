# xilbench

A small, generic software-/hardware-in-the-loop bench for CAN-based ECUs written with the
Arduino framework (Teensy, ESP32, STM32duino …). Developed inside the TeensyVCU repository and
kept free of project knowledge so it can move to its own repository.

**What it gives you**
- Run the **unchanged firmware** on the PC as a DLL (`harness/`: Arduino core, Serial, String,
  EEPROM, ACAN_T4, WDT_T4, TaskScheduler fallback, Teensy 4 symbols) with virtual time.
- A **bench** of logical CAN buses and **nodes** (device models, DUT adapters, scenario player)
  with typed parameters for set points and fault injection.
- **Hardware channels** for HIL and mixed set-ups: GVRET (serial/TCP, multi-bus), SLCAN
  (CANable/CANivore, incl. CAN FD syntax), SocketCAN (direct on Linux, remote via socketcand or
  cannelloni), any python-can interface.
- **Multi-ECU buses**: `vcan:<name>` virtual bus over UDP multicast shared by any number of
  processes; `python -m xilbench.bridge A B` joins two channels (e.g. virtual ↔ real).
- **Test runner in the UI** (`web/testrunner.py`): run the project's pytest suite, group results,
  HTML report, live replay of single tests.
- A **web dashboard** driven by a JSON layout (schematic SVG bindings, tables, charts, heatmaps,
  CAN trace, console, auto-generated parameter controls).
- **pytest helpers**: deterministic fast-forward runs, `run_until`, fake GVRET device.

## Concepts

| Concept | Class | Notes |
|---|---|---|
| Bench | `bench.Bench` | 1 ms tick; `step`, `run_for`, `run_until`, `start()` (real-time thread), `get/set` by path `node.name` |
| Bus | `Bench.add_bus(name, bitrate, channel)` | frames go to all other nodes on the bus and, if a channel is attached, onto the wire |
| Node | `node.Node` | `buses`, `on_frame`, `step`, `signals`, `add_param` (kinds float/int/bool/enum/action, groups control/settings/faults) |
| DUT (SIL) | `dut.nodes.NativeDut` | firmware DLL; bus map logical → controller index; `PinLink`s between pins and `bench.io`; console; EEPROM kept across `power_cycle()`; boot delay |
| DUT (HIL) | `dut.nodes.ExternalDut` | real ECU; optional serial console |
| Channel | `backends.open_channel(spec)` | `virtual`, `gvret:COMx#n`, `gvret-tcp:host:port#n`, `slcan:COMx`, `canivore:n`, `vcan:name`, `socketcan:if`, `socketcand:host:port/if`, `cannelloni:host:port`, `<python-can iface>:<channel>` |
| Tests UI | `web.testrunner.TestConfig` → `serve(..., tests=cfg)` | pytest subprocess with `testing.pytest_events`; groups via `group_of(item)`; replay via `replay_fixtures` and a `BenchContext(bench, factory)` |
| Scenario | `scenario.ScenarioPlayer` | JSON steps `at/after`, `set`, `wait_until`, `log` |
| Web | `web.server.create_app(bench, layout, assets_dir)` | `/api/meta`, `/api/signals`, `/api/set`, `/api/sim`, `/api/console`, `/ws` |

## Using it for another ECU

1. **Build spec** – list the firmware sources and include dirs:
   ```python
   from xilbench.build import NativeBuildSpec, build
   spec = NativeBuildSpec(name="my_ecu", sources=["src/**/*.cpp"], include_dirs=["src"],
                          harness_libs=["ACAN_T4"], extra_sources=["xil/shim/probes.cpp"],
                          platform="teensy4", build_dir="xil/build")
   lib = build(spec)
   ```
   Missing Arduino functions or libraries → add a stub under `harness/arduino` or `harness/libs/<Lib>`
   (stubs talk to `harness/core/xil_core.h`).
2. **Probes** (optional) – `extern "C" void xil_project_register_probes()` with
   `xil::register_probe("name", []{ return value; })`.
3. **Models** – one `Node` per device; declare parameters for every fault you want to inject.
4. **Bench factory** – add buses (virtual or `open_channel(...)`), models and
   `NativeDut(name, lambda: lib, {"bus": controller_index}, pins=[PinLink(...)])`.
5. **Layout** – tabs/panels for the dashboard (see below); serve with `web.server.serve()`.
6. **Tests** – fixtures create a fresh bench per test; use `run_for`/`run_until`.

### Layout panels
```json
{"tabs": [{"title": "Overview", "panels": [
  {"type": "schematic", "src": "/assets/x.svg", "span": 8},
  {"type": "kv", "title": "State", "rows": [{"label": "BMS", "sig": "dut.bms.state",
       "enum": {"0": "INIT", "1": "OP"}, "good": [1], "bad": [2]},
       {"label": "DTC", "sig": "dut.bms.dtc", "bits": {"0": "CAN", "2": "PACK"}}]},
  {"type": "chart", "series": [{"sig": "pack.voltage", "label": "V"}], "window": 60},
  {"type": "heatmap", "pattern": "pack.m{r}.c{c}.v", "rows": 7, "cols": 12, "marker": "pack.m{r}.c{c}.bal"},
  {"type": "trace"}, {"type": "console", "node": "dut", "quick": [{"label": "help", "cmd": "h"}]},
  {"type": "params", "nodes": ["vcu"], "groups": ["control"]}, {"type": "events"}]}]}
```
SVG bindings: `data-sig` (+ `data-digits`, `data-unit`, `data-prefix`, `data-enum`) sets the
text; `data-on="a&&!b"` toggles class `on`; `data-state` + `data-map` sets `st-ok/st-warn/st-bad`.

## Virtual time model
- `xil_run_us(d)` runs `loop()` repeatedly, advancing 100 µs (configurable) per pass.
- `millis()/micros()` advance time by 1 ms when called > 20 000 times within one pass
  (busy-wait detection); `delay()` advances time directly. While time advances inside
  firmware code, the bench keeps all other nodes running through a callback.
- CAN TX is limited by the bit rate (frame length incl. ~15 % stuffing); RX buffers have the
  driver's size (ACAN_T4 default 256) and count drops.

## Limits
No instruction-level timing, interrupts, DMA, flash wear or analog behaviour. Hardware IO for
HIL (digital pins of a real ECU) needs an IO backend that does not exist yet.

## Licence
Inherits GPL-3.0 from the TeensyVCU repository while it lives there (owner decision pending).

## Further documents

- [../FABLE_REVIEW.md](../FABLE_REVIEW.md) – review of the bench (2026-11-14): bugs, usability, performance, architecture, proposal for reusable project packages.
- [MARKET_COMPARISON.md](MARKET_COMPARISON.md) – comparison with commercial and open-source SIL/HIL tools (2026-11-09).
- [HIL_INTERNAL_ACCESS.md](HIL_INTERNAL_ACCESS.md) – proposal: reading internal data of a real ECU (ESP32) in HIL via XCP.

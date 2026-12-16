# SIL / HIL bench for the TeensyVCU BMS (`xil/`)

Runs the **unchanged** firmware from `src/` on the PC (SIL), or the real Teensy (HIL), against
simulated devices: IVT-S shunt, BMW i3 CMUs, VCU, battery cells and the HV circuit with
contactors, precharge and DC link. A web dashboard shows the state while the simulation runs;
pytest runs the automated test suite.

```
xil/
├── xilbench/          generic framework (no BMS knowledge) - planned to move to its own repo
│   ├── xilbench/      bench, nodes, CAN backends, DUT adapters, web UI, C++ host harness
│   └── tests/         framework tests
├── teensy_bms/        project adapter for this firmware
│   ├── models/        pack, HV circuit, IVT-S, BMW i3 CMUs, VCU
│   ├── shim/          probes (read-only views on firmware internals), LUT test hooks
│   ├── configs/       sil, sil_real_vcu, hil_gvret, hil_canivore (TOML)
│   ├── scenarios/     drive_cycle, ac_charge, vcu_loss_while_driving (JSON)
│   ├── web/           dashboard layout + HV schematic
│   └── tests/         SIL test suite (TC-…, see TESTPLAN.md)
└── run_teensy.py      start bench + dashboard
```

## Quick start

Needs Python ≥ 3.11 (`fastapi uvicorn pyserial python-can`, optional `asammdf` for MDF4 export, `pytest httpx` for tests) and a
C++17 compiler: MinGW-w64 g++ (`winget install BrechtSanders.WinLibs.POSIX.UCRT`), clang++, or
`pip install ziglang`. The firmware DLL is (re)built automatically on first use.

```powershell
python xil/run_teensy.py                      # SIL, opens http://127.0.0.1:8050/
python -m pytest xil -q                       # all tests (~6 min)
python -m pytest xil -q -rxX                  # show which BUG-… each xfail documents
```

In the dashboard: **Overview → Drive the vehicle → scenario.play = drive_cycle**, or set
`vcu.vehicle_state`, `vcu.close_contactors`, `hv.drive_power_kw` by hand. Faults are injected
on the **Fault injection** tab, the Teensy console is on **Firmware console**.

## Set-ups

| Set-up | Firmware | Devices | Command |
|---|---|---|---|
| SIL | PC (DLL) | all simulated | `python xil/run_teensy.py` |
| SIL + real VCU | PC | VCU real (e.g. ZombieVerter) on an adapter, rest simulated | `python xil/run_teensy.py --config sil_real_vcu --vcu gvret:COM7#0` |
| HIL via GVRET | real Teensy | simulated, sent through one GVRET device with 3 buses | `python xil/run_teensy.py --config hil_gvret --shunt gvret:COM7#0 --battery gvret:COM7#1 --vcu gvret:COM7#2 --serial COM4` |
| HIL via CANivore/CANable | real Teensy | simulated, one SLCAN adapter per bus | `python xil/run_teensy.py --config hil_canivore --shunt canivore:21 --battery canivore:22 --vcu canivore:23` |
| Mixed | either | any bus virtual or real, any model on/off | combine `--shunt/--battery/--vcu`, `--no-vcu-model`, `--dut native|external|none` |

Channel strings: `virtual`, `gvret:COMx#bus`, `gvret-tcp:host:port#bus`, `slcan:COMx`,
`canivore:<port number>`, `vcan:<name>`, `socketcan:<if>` (Linux/WSL), `socketcand:host:port/<if>`,
`cannelloni:host:port`, `<python-can interface>:<channel>` (e.g. `pcan:PCAN_USBBUS1`),
options after `?` (e.g. `slcan:COM22?tty_baudrate=115200`). As soon as one bus is real, the
bench runs in real time. **HIL limitation:** the contactor coils and feedback inputs of a real
Teensy are not connected to the HV model yet (OPEN_QUESTIONS Q-21); in HIL the real Teensy sees
its own pins.

**Caution:** HIL configurations transmit on real CAN buses. Never connect the bench to a
vehicle bus with live HV unless that is intended.

## Several ECUs on one bus (SocketCAN / virtual bus)

Any bench bus can join a shared bus so that more ECUs - simulated ones in other processes and
real ones - take part:

| Goal | Channel |
|---|---|
| several processes on this PC / in the LAN (Windows or Linux) | `vcan:<name>` – UDP multicast, same name = same bus |
| Linux or WSL2 with SocketCAN (`can0`, `vcan0`, `slcan0`) | `socketcan:vcan0` |
| a Linux box's SocketCAN from Windows | `socketcand:<host>:29536/can0` (socketcand daemon) or `cannelloni:<host>:20000` (cannelloni daemon: `cannelloni -I can0 -R <pc-ip> -r 20000 -l 20000`) |
| join a virtual bus with real hardware | `python -m xilbench.bridge vcan:car gvret:COM7#2` (run from `xil/xilbench`) |

Example – simulated BMS plus a separate simulated VCU process on one virtual bus:

```powershell
python xil/run_teensy.py --vcu vcan:car --no-vcu-model
python xil/teensy_bms/tools/sim_vcu.py --bus vcan:car --state STANDBY --close
```
Covered by TC-XIL-03 (two processes). `socketcan`, `socketcand` and the cannelloni daemon were not
tested here (no Linux host); the cannelloni frame format follows the protocol description and is
only tested against the own implementation.

## Simulink-style view

`http://127.0.0.1:8050/simulink` (or `python xil/run_teensy.py --simulink`) shows the same bench
the way a Simulink test harness looks: toolstrip (Run/Pause/Step/Stop, stop time, pacing), model
canvas with blocks, signal lines and live port values (pan with drag, zoom with the wheel), block
parameter dialogs (masks) on double-click, dashboard blocks (scopes, lamps, switches, sliders,
displays) bound to signals, scope windows, a Test Sequence editor for the scenarios, Stateflow-style
charts of all firmware state machines (see below), a Simulation Data Inspector (runs from the
server recorder, signal tree, 1/2/4 plots, cursor, run comparison with absolute and relative
tolerance, CSV export), a Task Timing view (see below) and a Test Manager (test file → suites per requirement → cases, run, results,
"Run in harness" = live replay). The classic dashboard stays at `/`. The model layout comes from
`teensy_bms/web/sl_model.py`.

### State charts (Firmware internals)

All 9 state machines of the firmware (ContactorManager, Contactor x2, BMS, BatteryPack,
BatteryModule x7, CoulombCounting, Shunt, HVMonitor, vehicle state from the VCU) are drawn like
Stateflow charts: states with entry/during notes, superstates, default transition, guards in
`event[guard]{action}` syntax. The layout is computed by **ELK** (Eclipse Layout Kernel, `elkjs`,
vendored in `xilbench/xilbench/web/static/vendor/`, works offline). Live: active state (blue), last
transition (animated), transition counts, time in state, a 30 s state history strip, instance chips
for contactors and modules, and every transition in the Diagnostic Viewer with its exact time. State
signals are recorded every 1 ms tick, so short states are not missed. A transition seen at run time
but missing in the chart model is drawn in red ("not in model"); TC-XIL-06 checks the models against
the firmware. Chart definitions: `teensy_bms/web/sl_charts.py` (transitions read from `src/`).

### Task timing

Both UIs have a **Task timing** view in the style of AUTOSAR OS traces: one row per scheduler task
(sorted by period), activation marker, start delay, run bar, a CPU row, CPU load over the window and
a statistics table (runs, CET min/avg/max, start delay, period min/max, late runs, CPU share).
The build copies TaskScheduler into `teensy_bms/build/TaskScheduler_traced/` and wraps each callback
with a trace hook (`src/` stays unchanged). Activation, delay and period use the virtual firmware
clock; the core execution time (CET) is measured on the PC and is not Teensy timing (a factor maps
it to an estimate). Export as BTF for AUTOSAR timing tools: `/api/tasks/btf`.

### Recording, playback, continue from a time

`run_teensy.py` records every run to disk in `xil/recordings/` (not in git; `--record-dir`,
`--no-record`): every signal and parameter (about 800, stored on change: sampled every 20 ms, state
machines every 1 ms, parameter changes at their exact time), **every CAN frame**, every scheduler
task run, console lines, bench events, the external inputs (parameter sets, console commands) and
the start state (parameters, EEPROM). About 400 MB per hour (measured with the drive cycle: task
runs 175, signals 140, CAN frames 80 MB/h); the newest 50 runs / 5 GB are kept.
One run per start/reset; runs stay available after a restart.

- **Playback** (button *Playback* in both UIs): run selector, slider, play/pause with speed,
  ±1 s. The browser window then shows the recorded state at that time in every view (panels,
  CAN trace, console, state charts, Task timing, model port values); other windows stay live.
- **Export:** signals as CSV or MDF4 (`.mf4`, needs `asammdf`), CAN frames as BLF or ASC
  (python-can; channel = bus position + 1, see `meta.json`): `/api/record/export?fmt=…&run=…`.
- **Continue from here:** re-runs the recorded run from its start state with its recorded inputs
  up to the shown time on a fresh bench, compares every recorded signal with the original
  (Diagnostic Viewer: "identical (784 signals)" or the first difference) and makes it the live
  bench, paused at that time. The firmware memory is not saved; this works because the SIL bench
  is deterministic (virtual time, seeded models). Not possible for runs with real hardware.
  Re-running takes about 0.6 s per simulated second.

File format: `xilbench/xilbench/runstore.py`. Tests can use `bench.enable_recorder(store=folder)`.

## Tests tab

The dashboard has a **Tests** tab: all SIL tests grouped by requirement (mapping from
`TESTPLAN.md`), run all / a group / selected / failed ones, live progress, details per test incl.
the known bug (`xfail`), an HTML report (`teensy_bms/build/reports/`), and **Replay ▶**: the test
runs again on a fresh live bench at real time (or 0.5×–5×) so the other tabs show what happens.
Tests needing only lookup tables or parametrised tests cannot be replayed.

## How SIL works

1. `teensy_bms/firmware_build.py` compiles every `src/**/*.cpp` with g++ into a DLL, together
   with the harness (`xilbench/harness`): stubs for `Arduino.h`, `ACAN_T4`, `EEPROM`, `WDT_T4`,
   Teensy 4 reset flags. The real TaskScheduler from `.pio/libdeps` is used if present (a
   compatible fallback is included).
2. Python loads a private copy of the DLL per bench (fresh static state) and drives it through
   a C ABI (`xil_abi.h`): `xil_run_us()` runs `loop()` passes of 100 µs virtual time; CAN
   frames, pin levels, serial text and the EEPROM image cross the boundary.
3. Every 1 ms tick the bench steps all nodes: HV circuit → pack → shunt → CMUs → VCU →
   scenario → firmware. Blocking firmware code (`delay`, busy waits) calls back into Python so
   the devices keep running.
4. *Probes* (`teensy_bms/shim/probes.cpp`) expose firmware internals (states, DTCs, cell values,
   limits, SOC model) read-only for the UI and the tests.

Speed: about 1.5–2× real time on this PC (the 84-cell model dominates).

## Test results (2026-11-09)

`python -m pytest xil -q`: see the closing summary of the night run. All failures that are
expected because of known bugs are `xfail` with the `BUG-…` ID; an unexpected failure or an
XPASS means behaviour changed.

## Adding faults, scenarios, tests
- **Fault/parameter:** `self.add_param(name, default, group="faults", desc=...)` in a model; it
  appears in the UI automatically and can be set with `bench.set("node.param", value)`.
- **Scenario:** JSON list in `teensy_bms/scenarios/` with `at`/`after`, `set`, `wait_until`
  (expression over signal paths), `log`.
- **Test:** see `teensy_bms/tests/conftest.py` (`boot()`, `close_hv()`, `xfail_bug()`).

Model assumptions and limits: [teensy_bms/README.md](teensy_bms/README.md). Framework details and
how to use it for another ECU: [xilbench/README.md](xilbench/README.md).

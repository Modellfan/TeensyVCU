# Fable review – xilbench SIL/HIL bench

Review date: 2026-11-14 · Reviewer: Claude (Fable 5.2) · Reviewed state: working tree of
`xil/` (uncommitted), 7 900 lines Python, 4 400 lines JS/C++/CSS.

Scope: the bench application (`xil/xilbench`, `xil/teensy_bms`, both web UIs). The firmware in
`src/` is not part of this review; its findings are in `BUGS.md`.

## 1. Summary

The bench does its core job well: the unchanged firmware runs on the PC, 104 tests run in 5
minutes, runs are reproducible bit for bit, and the generic framework contains no project code.
It is not yet safe to leave running or to use with real hardware, and it is not yet reusable
for a second ECU without writing about 2 000 lines of adapter code by hand.

The five things to fix first:

| # | Problem | Evidence |
|---|---|---|
| 1 | The simulation thread dies silently when any model raises an exception; the UI keeps showing "Running". | XB-01, reproduced |
| 2 | The run store loses data and has no size limit inside a run. A server left running for 15 h wrote 4.1 GB; after it was killed the run is listed as 0 s long and its events, console and inputs are empty. | XB-02, XB-03, found in `xil/recordings/` |
| 3 | Real time is neither guaranteed nor reported. On the review laptop the bench reached 0.22× to 0.59× real time at setting 1×. In HIL this means late CAN frames with no warning. | XB-05, measured |
| 4 | The web API has no authentication and passes test IDs to pytest unchecked. Harmless on `127.0.0.1`, not acceptable once a bench with real contactors is reachable from the network. | XB-08, reproduced |
| 5 | A project is spread over 12 files and its topology is written three times (wiring, diagram, dashboard). This is the main obstacle to reuse and to AI-generated projects. | A2 in section 6 |

Section 7 proposes the reuse abstraction asked for: one project package per ECU, with a
standardised plant-model file format (time slices, CAN receive events, ports) from which the
diagram is generated.

## 2. Method and limits

What was done:

- Read: `bench.py`, `node.py`, `scenario.py`, `recorder.py`, `runstore.py`, `rerun.py`,
  `dut/`, `backends/`, `bridge.py`, `web/server.py`, `web/testrunner.py`, the C++ harness core,
  `teensy_bms/bench_setup.py`, parts of the five plant models and of both UIs.
- Ran probe scripts against the real bench: speed and profile, storage behaviour, fault
  injection into the loop, about 20 invalid API calls, a browser pass over both UIs at 1366 px and
  390 px (Playwright).
- Inspected the recording a real 15 h server run left behind.

What was not done:

- No hardware was connected. Findings about GVRET, SLCAN and python-can error handling come
  from reading the code and are marked "read, not run".
- No Linux run. No browser session longer than one minute.
- Speed numbers varied by a factor of up to ten between runs on the same machine without
  code changes (2.3× down to 0.2×). A pure Python loop varied by a factor of two in the same
  period, so part of this is the machine (clock throttling suspected, not verified). Shares
  between components were stable; absolute numbers are a range, not a benchmark.

## 3. Bugs

Severity: **high** = wrong results, data loss, or unsafe with hardware; **medium** = misleading
or fails in a plausible situation; **low** = cosmetic or rare.

| ID | Sev. | Finding | Evidence |
|---|---|---|---|
| XB-01 | high | Exception in a node kills the simulation thread silently | run |
| XB-02 | high | Run store: metadata and text logs are lost when the process is killed | run + real folder |
| XB-03 | high | No size limit inside a run; recording is on by default | real folder, 4.1 GB |
| XB-04 | high | Opening a large stored run blocks the simulation | measured, extrapolated |
| XB-05 | high | Real time not held, overruns not reported | measured |
| XB-06 | high | A rejected parameter set breaks "Continue from here" | run |
| XB-07 | high | Test replay and "Continue from here" replace the live bench for good | read |
| XB-08 | high (HIL) | No authentication; pytest option injection through the API | run |
| XB-09 | medium | `NaN` becomes the lower limit of a parameter (drive power: −150 kW) | run |
| XB-10 | medium | CAN trace and recording are not in time order | run |
| XB-11 | medium | `/api/sim` accepts anything | run |
| XB-12 | medium | Unknown runs are accepted silently by playback and the record API | run |
| XB-13 | medium | Diagnostic Viewer shows arrival time instead of event time | read + screenshot |
| XB-14 | medium | Hardware channels: busy loops and event floods on failure, no reconnect | read, not run |
| XB-15 | low | SLCAN error replies are never counted | read |
| XB-16 | medium | Playback re-opens the run three times per message | measured |
| XB-17 | low | Temporary files are never removed | found on disk |
| XB-18 | medium | Virtual bus over UDP accepts frames from any host and cannot detect loss | read |
| XB-19 | low | UI: mixed languages, dummy tabs, no confirmation for Reset/Stop | browser |

### High

**XB-01 – Simulation thread dies silently.** `Bench._loop` has no exception handling. A model
that raised `RuntimeError` in `step()` stopped time at 0.292 s; afterwards `bench.running` was
still `True`, the thread was dead, and no event was logged. A traceback appears only on the
server console. For an AI-written plant model this will be the most common failure.
Fix: catch in `_loop`, pause, log an error event with the node name, show a red state in both
UIs.

**XB-02 – Data loss in the run store.** `RunWriter` writes `meta.json` only in `flush()`, and
`flush()` is called only when something reads the run. The JSONL files use a 32 kB buffer.
After 8 s of simulation with no reader: `meta.json` says `t_last 0`, all counts 0;
`events.jsonl`, `console.jsonl` and `inputs.jsonl` are 0 bytes. The real 15 h run in
`xil/recordings/run-00001_20261109-182718` shows exactly this: 4.1 GB of binary data, listed as
"0.0 s", no events, no inputs. Without inputs that run cannot be re-run.
Fix: flush all files and metadata on a timer (for example every 2 s) and on pause.

**XB-03 – Unbounded run size.** The 5 GB / 50 runs limit is checked only when a new run is
created. One run grows without limit at about 280 MB/h idle and 400 MB/h driving; 62 % of the
15 h run is `tasks.bin` (2.56 GB). Recording is on by default, the folder is inside the
repository tree. Fix: split runs into segments (for example 10 minutes), prune old segments, make
task recording optional, show the disk use in the UI.

**XB-04 – Loading a stored run blocks the simulation.** `Recorder._run` reads the whole
`signals.bin` into Python arrays while holding the recorder lock; `Bench._tick` needs the same
lock for every sample. Measured: 57 ms for a 0.09 MB file, about 600 ms per MB. Extrapolated to
the 503 MB file of the 15 h run: about 5 minutes, during which the live simulation stands still,
plus several GB of memory. The extrapolation was not run. Fix: load outside the lock, read
with `numpy.frombuffer` or `mmap`, and index per segment.

**XB-05 – Real time not held and not reported.** `_loop` sleeps only when it is ahead and
resynchronises silently once it is more than 0.5 s behind. Measured at setting 1×: 0.22× to
0.59×; at maximum speed 0.35× to 2.3×. The UI shows "loop 100 %"
without saying what it means. With `realtime_required` (hardware attached) the models then send
a 10 ms message every 17 to 45 ms, which a real ECU reports as a timeout. Fix: count overruns
and lost time, show the achieved speed, turn the indicator red, and fail a HIL test whose run
had overruns. Section 5 covers the speed itself.

**XB-06 – Rejected input breaks re-runs.** `Bench.set` records the input before validating it.
`bench.set("vcu.vehicle_state", "NOPE")` raises `ValueError`, but the input is stored; the
re-run then raises the same error and fails. In the UI one wrong value typed into a field makes
"Continue from here" impossible for the rest of the run. Fix: log after success.

**XB-07 – The live bench is replaced for good.** `BenchContext.new_bench` (test replay) and
`swap` (continue from here) close the old bench, including its hardware channels. Afterwards the
server shows the new SIL bench until it is restarted; a HIL configuration is gone. The replay
button is offered in HIL mode as well. Read in the code, not run with hardware. Fix: keep the
live bench, show replays and re-runs as separate sessions (A8 in section 6), and refuse to swap a
bench that has hardware attached.

**XB-08 – No authentication, option injection.** `POST /api/tests/run` with
`{"nodeids": ["--version"]}` reached pytest as an option (exit 0, output "pytest 9.0.2"). Any
option works, including `-p module` and paths to other test files, so the API can run arbitrary
Python. `/api/set` and `/api/console` drive the bench, and the WebSocket has no origin check.
The server binds to `127.0.0.1` by default, which limits this to local processes and web pages
open on the same PC. With `--host 0.0.0.0` and a HIL bench, anyone on the network could close
contactors. Fix: accept only collected test IDs, add a token, check the `Origin` header, and
add an explicit "arm outputs" switch for hardware.

### Medium and low

**XB-09 – NaN and missing limits.** `Param.coerce` clamps with `max(min, v)`, which turns `NaN`
into the lower limit: `hv.drive_power_kw = "nan"` set −150 kW, `pack.soc_init = "nan"` set 0 %.
`int` parameters have no limits (`vcu.raw_state_override = 1e30` accepted). Fix: reject
non-finite values, apply limits to `int`.

**XB-10 – Frame order.** A node that answers inside `on_frame` gets its reply stored before the
request: 519 of 593 CMU polls had their status reply listed first. Frames from the firmware
carry firmware time, model frames carry tick time: 558 of 7 205 stored frames step backwards
in time, by up to 0.7 ms. `RunReader` uses binary search and assumes order, so a time window can
miss or include frames at its edges; BLF and ASC exports are not monotonic. Fix: queue frames
sent during delivery and append the trigger first; sort per tick before storing.

**XB-11 – `/api/sim`.** An unknown command returns 200. `speed: -5` is stored and runs at
maximum speed. `step` has no upper limit and blocks the request: 30 s took 67 s.

**XB-12 – Unknown runs.** `/api/playback` with run 999 returns `ok`; the window then shows an
empty playback with no message. `/api/record/data`, `/meta` and `/frames` return 200 with an
empty body for unknown runs.

**XB-13 – Diagnostic Viewer times.** `diag()` in `sl/sl.js:57` stamps each line with the
current simulation time, not the event's own `t`. After a page load all history lines show the
same time (screenshot: eight lines at 21.677). `S.events` is never trimmed.

**XB-14 – Hardware channel failures (read, not run).**
- GVRET over TCP: after the peer closes, `recv` returns `b""` at once and `_reader` loops
  without sleeping.
- SLCAN: a vanished port raises in every loop pass, also without sleeping.
- `Bench.send` logs one error event per failed frame, up to 1 000 per second, which also fills
  the event file of the run.
- Sends are blocking calls inside the simulation tick; a stalled adapter stalls the simulation.
- `_gvret_devices` keeps closed devices, so re-opening the same target in one process returns
  a dead device.
- There is no reconnect.

**XB-15 – SLCAN errors.** `line.strip("\x07\n")` removes the BEL character before
`line.startswith("\x07")` is tested, so the branch is dead.

**XB-16 – Playback cost.** Each playback message calls `store.reader()` three times; each call
parses `tables.jsonl` (13 ms measured) and re-reads the whole events and console files. That is
about 40 ms per message, five times a second per window, on the same interpreter as the
simulation.

**XB-17 – Temporary files.** Exports create `xil_export_*` folders that are never deleted. The
DLL copies in `%TEMP%/xilbench_dlls` stay after a kill (14 files found). On Linux they are never
removed, because the `unlink` is inside the Windows branch of `NativeFirmware.close`.

**XB-18 – Virtual bus.** `vcan:` binds to all interfaces and joins a multicast group without
any authentication (TTL 1 limits it to the local network). Packets have no sequence number, so
lost frames are invisible. Both matter once the firmware runs in its own process.

**XB-19 – UI details.** The replay banner in `app.js:20` is German, everything else English.
The "DEBUG" and "APPS" tabs in the Simulink view do nothing. Reset and Stop act without
confirmation. The playback state of a window stays on the server after the window is closed.

## 4. User review

Tried as three users: a developer debugging a firmware fault, a tester running the suite, and
someone opening the bench for the first time.

What works well:

- First render in 0.7 s (classic) and 1.2 s (Simulink view); no JavaScript errors in any view.
- The Overview answers "what state is the pack in" at a glance.
- Fault injection is complete and each parameter has a one-line description.
- Tests tab: known bugs are separated from real failures, and a test can be replayed live.
- State charts with the exact transition time are the fastest way to see why a contactor opened.

Friction, ordered by how much it costs the user:

1. **No health indicator.** A dead simulation thread, a simulation at 0.3× and a healthy one
   look the same except for "loop 100 %". The user needs one status field: OK, slow (with the
   achieved speed), or stopped by an error (with the reason).
2. **Two UIs with different features.** Scopes, Data Inspector and state charts exist only in
   the Simulink view; the console and fault tab only in the classic one. A new user does not
   know where to look. Decide on one main UI and link the rest.
3. **No list of active faults.** After a session the user cannot see which of the 40 fault
   parameters differ from their default, and there is no "clear all faults".
4. **Playback and live look alike.** The yellow bar marks playback, but Start, Step and Reset
   stay active and act on the live bench behind it.
5. **"Continue from here" replaces the simulation for all windows**, and the previous live run
   cannot be resumed (XB-07). The confirmation text says so, but the consequence is easy to miss.
6. **Data Inspector starts empty.** A default plot (pack voltage, current, contactor state)
   would show how it works.
7. **Parameter names are code names** (`pos_fb_stuck`). Fine for the developer, hard for anyone
   else; the description line helps, a readable label would be better.
8. **Keyboard and screen reader:** tabs are `div` elements and cannot be reached with the Tab
   key; 40 of 43 inputs on the fault tab have no associated label.
9. **Phone width (390 px):** the classic UI scrolls horizontally and the schematic is
   unreadable; the Simulink view fits but is not usable by touch.
10. **Errors are raw Python text:** setting an unknown node answers `'nope'`.

## 5. Performance

### Measurements

| What | Value |
|---|---|
| One 1 ms tick, idle pack | 430 µs to 1 800 µs (2.3× to 0.56× real time) |
| One tick while driving | about 1 500 µs |
| Share of the tick: shunt model | 37 % |
| Share: pack model | 26 % |
| Share: firmware (DLL, IO, CAN, task trace) | 18 % |
| Share: HV circuit model | 13 % |
| Share: bench itself | 3 % |
| Recorder (memory or disk) | +15 to 20 % |
| `Bench.signals()` | 2.5 ms for 802 entries |
| WebSocket | 21.5 kB per message, 100 to 150 kB/s per window |
| Full test suite | 104 tests in 294 s |
| Disk | 280 to 400 MB/h, 62 % of it task runs |
| `elk.bundled.js` | 1.57 MB, loaded with every Simulink page |

The plant models take about 80 % of the time, the firmware under 20 %. The profile shows why:
`interp()` in `pack.py` is called 440 times per tick, because the open-circuit voltage of all
84 cells is recomputed several times per millisecond by the pack, the HV circuit and the shunt.

### Proposals

Gains are estimates, not measurements.

1. **Compute the pack voltage once per tick and cache it.** The shunt and HV models then read
   a number. Expected: tick time roughly halved.
2. **Multi-rate plant.** Electrical values every 1 ms; open-circuit voltage, SOC and thermal
   values every 10 to 100 ms. This is the "time slice" concept of section 7 and removes most of
   the remaining pack cost.
3. **Vectorise the pack** with `numpy` (84 cells as arrays). Only worth it after 1 and 2.
4. **One call into the firmware per tick.** Today a tick makes about 30 `ctypes` calls (run,
   three CAN pops, serial read with a fresh 64 kB buffer, pins, task trace, 16 single probe
   reads for the state machines). A single `xil_step()` that returns one packed buffer removes
   most of the 18 %.
5. **Change detection in C for fast signals.** The harness can report "probe changed" itself
   instead of Python polling 16 probes every millisecond (10 % of the tick).
6. **Send only changes over the WebSocket.** Most of the 802 signals are constant parameters.
   Sending subscribed or changed signals cuts the 21 kB message to about 1 to 2 kB and removes
   five `signals()` calls per second per window.
7. **Real-time loop:** sleep until shortly before the deadline, then spin; count overruns.
   With the firmware in its own process (already planned), plant and firmware use two cores.
8. **Store:** segments, optional task recording, compression (`zstd` shrinks this kind of data
   strongly; not measured here).
9. **Tests in parallel.** Each test already loads its own DLL copy, so `pytest-xdist` should
   work; on four cores the suite would drop from 5 to about 2 minutes. Not tried.
10. **Load ELK only when the state-chart view opens**, and send cache headers for static files.

## 6. Architecture

### Strengths

- Clear split: nothing in `xilbench/` refers to the BMS; the project lives in `teensy_bms/`.
- The firmware is compiled unchanged; adapters stay outside `src/`.
- One channel interface for virtual, UDP, GVRET, SLCAN and python-can buses.
- Virtual time and seeded models make runs reproducible; a test proves it (TC-XIL-09).
- Known firmware bugs are strict `xfail` tests linked to bug IDs.

### Weaknesses and proposals

**A1 – One process.** Firmware, plant, recorder and web server share one interpreter. A
firmware crash (the firmware has open bugs with undefined behaviour) takes the whole bench down,
and everything competes for one core. → Firmware in its own process, as already agreed
(real time and lock-step).

**A2 – A project is scattered.** TeensyVCU needs 2 041 lines in 12 places: `bench_setup.py`,
`firmware_build.py`, `protocol.py`, five models, `layout.py`, `sl_model.py`, `sl_charts.py`,
`tests_config.py`, `probes.cpp`, configs, scenarios, `run_teensy.py`. The topology exists three
times: wired in `bench_setup.py`, drawn by hand with pixel coordinates in `sl_model.py`, and
again as dashboard panels. They can drift apart, and nothing checks them. → Section 7.

**A3 – Models are wired by object reference.** `HvCircuit(pack)`, `IvtShunt(hv)`,
`BmwI3Cmus(pack)` reach into each other. There are no ports, so the framework does not know the
connections, cannot draw them, and cannot replace one model by real hardware (a real shunt next
to a simulated pack). → Ports and connections, section 7.

**A4 – Fault injection is rewritten in every model.** `silent`, `crc_corrupt`,
`counter_frozen`, offsets and stuck feedbacks are hand-written five times. → Standard faults per
port type, supplied by the framework.

**A5 – Signals are an untyped dictionary.** 802 string keys without unit, type, range or
source. The UIs carry their own copies of units and enum texts; the MDF export has no units.
→ One signal catalogue built at start (name, unit, type, enum, source component), used by UI,
recorder, exports and checks.

**A6 – Tests are tied to SIL.** A rough text scan shows that more than half of the test
functions read firmware internals (`dut.*` probes) and about a quarter touch node objects or
the EEPROM directly; even the shared helpers `boot()` and `close_hv()` wait on internal state.
`run_for()` is not paced when hardware is attached. None of these tests can run on a HIL bench
as written. → Capability-based test interface, section 7.4.

**A7 – Locking.** The asynchronous WebSocket handler takes a blocking thread lock, HTTP
threads and the simulation share the recorder lock (XB-04). → The
simulation thread is the only writer; readers get snapshots through a queue or a lock-free
double buffer.

**A8 – One global bench.** Replay and re-run swap the single bench (XB-07). → Sessions: one
live bench plus any number of read-only run viewers and temporary benches, each with its own
ID in the URL.

**A9 – `Bench` does too much:** bus routing, loop and pacing, parameter access, events,
recorder hooks, run metadata. → Split into bus router, scheduler, parameter/signal registry and
session; this is also the cut needed for A1.

**A10 – Two front ends, shared nothing.** `app.js` and `sl.js` (1 500 lines) each have their
own helpers, WebSocket handling and formatting. → One shared core module, or one UI.

**A11 – Formats without a version.** The DLL interface and the run store have a version
number; layout, chart and scenario files do not.

**A12 – No security model for hardware** (XB-08). → Token, origin check, bind address policy,
and an explicit arming step before the bench may drive real outputs.

## 7. Reuse: one project package per ECU

Goal: the bench is a tool; an ECU project is a file. An AI agent reads an ECU repository and
writes the package (plant model, interfaces, tests); the bench loads it, checks it, draws it
and runs it in SIL or HIL without changes to the package.

### 7.1 The package

A folder, or the same folder zipped as `name.xilpkg`:

```
teensy_bms.xilpkg/
  project.toml          manifest: ECU, interfaces, plant instances, connections, variants
  interfaces/*.dbc      CAN databases, authoritative for encoding
  interfaces/e2e.py     counter and CRC functions the DBC cannot express
  plant/*.py            plant components (format in 7.2)
  tests/test_*.py       test cases (interface in 7.4)
  scenarios/*.json      stimulus sequences
  charts/*.json         optional: state machines of the ECU for the chart view
  views/diagram.json    optional: layout hints only (positions), never structure
  MODEL_CARD.md         assumptions, sources, validation status (7.5)
```

Started with `python -m xilbench run teensy_bms.xilpkg --variant sil` or opened in the UI.

`project.toml`, shortened:

```toml
[project]
name = "TeensyVCU BMS"
format = 1

[ecu]
framework = "arduino-teensy4"            # harness pack: Arduino core, FlexCAN, EEPROM
sources = "../src"
scheduler = "TaskScheduler"              # enables the task trace

[ecu.can]                                # logical buses of the ECU
shunt   = { controller = 0, bitrate = 500000, database = "ivt_s.dbc" }
battery = { controller = 1, bitrate = 500000, database = "bmw_i3_cmu.dbc" }
vcu     = { controller = 2, bitrate = 500000, database = "ZombieSlave_teensybms_dcdc_mvcu.dbc" }

[ecu.pins]
pos_coil = { pin = 4, dir = "out" }
pos_fb   = { pin = 8, dir = "in", active = "low" }

[plant.pack]
component = "plant/pack.py:Pack"
params = { modules = [0, 1, 2, 3, 5, 6, 7], capacity_ah = 94 }

[plant.hv]
component = "plant/hv_circuit.py:HvCircuit"

[plant.shunt]
component = "plant/ivt_shunt.py:IvtShunt"
can = "shunt"

[[connect]]
from = "pack.u_ocv"
to = "hv.u_batt"

[[connect]]
from = "hv.i_batt"
to = ["pack.i", "shunt.i"]

[[connect]]
from = "ecu.pos_coil"
to = "hv.pos_coil"

[variant.sil]
ecu = "native"                           # DLL in the bench process, lock-step

[variant.sil-process]
ecu = "process"                          # own process
can = { shunt = "vcan:shunt", battery = "vcan:battery", vcu = "vcan:vcu" }
pins = "ioframes:vcan:io"

[variant.hil]
ecu = "external"                         # real Teensy
can = { shunt = "gvret:COM7#0", battery = "gvret:COM7#1", vcu = "gvret:COM7#2" }
pins = "ioframes:gvret:COM7#3"           # IO board
internals = "none"                       # later "xcp:udp:..." (HIL_INTERNAL_ACCESS.md)
```

Plant components and tests never name a variant. Switching between SIL and HIL is a command
line option.

### 7.2 The plant-model file format

One Python file per component. It declares ports, parameters, time slices and CAN receive
events; the framework does scheduling, CAN coding, fault injection, recording and drawing.

```python
from xilbench.plant import Component, In, Out, Can, Param, every, on_can

class IvtShunt(Component):
    """Isabellenhuette IVT-S current and voltage sensor."""
    icon = "A/V"

    i  = In(unit="A", doc="battery current")
    u1 = In(unit="V")
    can = Can(database="ivt_s.dbc")              # bound to a bus in project.toml

    noise_a = Param(0.05, unit="A", min=0, max=20)
    silent  = Param(False, group="faults", doc="sensor stops sending")

    def reset(self):                             # all state is created here
        self.as_count = 0.0
        self.mode_run = True

    @every(ms=1)                                 # time slice
    def integrate(self, dt):
        self.as_count += self.i * dt

    @every(ms=10, phase_ms=3)                    # time slice with phase
    def send_current(self):
        if self.mode_run and not self.silent:
            value = self.i + self.rng.gauss(0, self.noise_a)
            self.can.send("IVT_Msg_Result_I", IVT_Result_I=round(value * 1000))

    @on_can(message="IVT_Msg_Command")           # CAN receive event, decoded by the DBC
    def on_command(self, msg):
        if msg["IVT_MuxID"] == 0x34:
            self.mode_run = bool(msg["IVT_Mode"])
```

Rules that make the file checkable and reproducible:

- **Ports only.** A component reads its `In` ports, writes its `Out` ports and uses its `Can`
  port. No references to other components.
- **Time slices.** `@every(ms, phase_ms)` on a fixed 1 ms base tick. Order inside a tick:
  CAN receive events in bus order, then time slices with the shortest period first, then the
  outputs are latched. Other components see the new outputs in the next tick. Two components
  that need each other's value in the same tick (pack and HV circuit) declare it with
  `@combinational`; the checker rejects loops.
- **Events.** `@on_can(message=…)` or `@on_can(id=…)` for raw frames, `@on_change("port")`
  for inputs, `@on_reset`.
- **Determinism.** Time comes from the bench (`self.t`, `dt`), random numbers from `self.rng`
  (seeded per component). No wall clock, threads, files or network. State is created in
  `reset()` only.
- **CAN through the database.** `can.send("Message", Signal=value)`; counters and CRCs come
  from `interfaces/e2e.py`. Raw frames remain possible for protocols without a DBC.
- **Standard faults come for free.** Every `Out` has stuck, offset, gain, noise and delay;
  every `Can` port has silent, drop message, corrupt CRC, frozen counter and wrong length.
  Components declare only physical faults (a welded contactor).

The existing `Node` class stays as the layer below, so the five current models keep working
while they are migrated one by one.

### 7.3 The diagram is generated

The block diagram is built from `project.toml`: one block per plant instance and one for the
ECU, ports from the component declarations, lines from `[[connect]]`, buses from `[ecu.can]`.
The layout is computed by ELK, which the state charts already use. `views/diagram.json` may fix
positions but cannot add or remove a line, so picture and simulation cannot disagree. Clicking
a block shows its parameters, ports and docstring; dashboards are generated from parameter and
signal metadata the same way, with an optional layout file for a hand-made overview.

This replaces `sl_model.py`, most of `layout.py` and the wiring half of `bench_setup.py`.

### 7.4 Interfaces between tool, plant and ECU

Four kinds of access, each with a SIL and a HIL implementation. The names follow the port
types of ASAM XIL, which is the usual vocabulary for this split.

| Port | Used for | SIL | HIL |
|---|---|---|---|
| Network | CAN frames per logical bus | virtual bus or `vcan:` | GVRET, SLCAN, python-can |
| Electrical | pins, analog values, supply | harness pins | IO board through IO frames |
| Model access | plant parameters and signals | direct | direct (the plant runs on the PC) |
| ECU internals | firmware variables, calibration | probes | XCP, or not available |
| Fault insertion | open, short, stuck, bus faults | standard faults | IO board, bus switch, or not available |

Tests use one fixture and declare what they need:

```python
@covers("BMS-REQ-012")
@requires("internals")                    # skipped on a bench without ECU internals
def test_precharge_timeout(rig):
    rig.plant.hv.dclink_short = True
    rig.can.vcu.send("ZombieSlave_VcuStatus", HVCM_ToBmsHvRequest=1)
    rig.wait(6.0)                         # virtual time in SIL, wall time in HIL
    assert rig.can.vcu.last("TeensyBMS_LimitsFault")["BMS_ContactorState"] == "FAULT"
    assert rig.ecu.read("contactor.dtc") & 0x10
```

A test that judges the ECU only through CAN and pins runs unchanged on both benches. The
existing tests should be split along this line: observable behaviour first, internals as an
extra check.

### 7.5 How an AI agent creates a package

1. **Read** the ECU repository: pin definitions, CAN IDs, DBC files, requirements.
2. **Write** `project.toml`, then one component per external device, then tests per requirement.
3. **Check** with `python -m xilbench check pkg`: schema, every input connected, units match,
   every CAN handler exists in the DBC, no forbidden imports, every signal a test uses exists,
   a 5 s dry run without the ECU, a second run that must be identical.
4. **Run** the tests in SIL and write the report.

Guardrails, because the same agent writes the model and the tests and can be wrong in both the
same way:

- **`MODEL_CARD.md`** lists every assumption with its source (datasheet page, DBC, code line)
  and marks guesses as guesses.
- **Expected values come from the requirement, not from the firmware code** (the oracle idea
  used in `esp32VCU/sil/tests/oracle.py`).
- **Validate the plant against a real log** where one exists: replay the recorded ECU frames
  and compare the model's answers with the recorded device frames.
- **A package is Python code.** Load it only after review, and run plant components with the
  import allow-list the checker enforces.
- **An owner review of interfaces and limits** before a package is used on HIL.

The agent needs a written contract: `xilbench/AGENT_GUIDE.md` with the format, one complete
example package, and the check list above.

### 7.6 Relation to standards

- **DBC** for networks, **MDF4 / BLF / ASC** for recordings, **BTF** for task traces: in use.
- **ASAM XIL** port names for the test interface (7.4): adopt the vocabulary, not the API.
- **SSP** (System Structure and Parameterization) describes exactly what `project.toml`
  holds: components, connections, parameters. An export would be possible later.
- **FMI 3.0** has clocks for periodic and triggered model parts, the same idea as time slices
  and CAN events. Importing an FMU as a plant component would allow reuse of
  Simulink or Modelica models; exporting is not needed now.
- **Vector SIL Kit** offers virtual CAN with time synchronisation between processes and is
  open source. It is the alternative to writing our own lock-step protocol for the separated
  firmware process; worth a short trial before building one.

### 7.7 Migration in steps

Effort: S = up to a day, M = several days, L = more than a week (estimates).

| Step | Content | Effort |
|---|---|---|
| 1 | Fix XB-01, 02, 03, 05, 06, 08 so the bench can be left running | M |
| 2 | `Component` class with ports, `@every`, `@on_can` on top of `Node`; migrate the shunt model as the first example | M |
| 3 | DBC-based `Can` port and `e2e.py`; add the Zombie-Slave DBC; test frames against the DBC | S |
| 4 | `project.toml` loader and `xilbench run`; move TeensyVCU into package form | M |
| 5 | Generated diagram and dashboards; delete `sl_model.py` | M |
| 6 | `xilbench check` and `AGENT_GUIDE.md` | M |
| 7 | `rig` fixture with capabilities; split tests into observable and internal | M |
| 8 | Firmware in its own process: real time first, then lock-step | L |
| 9 | Second project (esp32VCU) written by an agent as the proof of reuse | M |

Step 9 is the real test of the abstraction and should not come last in spirit: write its
`project.toml` on paper during step 4 to see what the format is missing.

## 8. Smaller review notes

- `Bench.frames_since` copies the 20 000-entry trace for every WebSocket message.
- `ScenarioPlayer` evaluates `wait_until` with `eval`. The expressions come from local files
  today; this must not become reachable through the API.
- The harness applies bit timing only to frames from the firmware. Model frames arrive
  instantly, so a bus load above 100 % is shown but has no effect.
- While a stored run is being written, playback of that run reaches back only one hour
  (`keep_s`), although the disk holds all of it.
- `NativeFirmware.serial_read` allocates a 64 kB buffer on every tick.
- `RunStore.prune` never deletes a run that is still being written, so XB-03 has no backstop.
- `teensy_bms/web/sl_charts.py` is maintained by hand from `src/`; TC-XIL-06 catches missing
  transitions but not wrong guards or labels.
- Test coverage of the bench itself: the store, playback and re-run have tests; the web UIs,
  the hardware back ends under failure, and long runs have none.

## 9. Questions for the owner

1. Should recording stay on by default once XB-03 is fixed, and what is an acceptable size
   limit (per run, in total)?
2. One UI or two? If one, which is the main one?
3. Is the bench ever meant to be reached from another device (tablet in the workshop)? That
   decides how much of XB-08 and A12 is needed.
4. Is a single-file package (`.xilpkg`) wanted, or is a folder in the ECU repository enough?
5. May plant components depend on `numpy`, or should they stay standard-library only?
6. Own lock-step protocol or a trial with SIL Kit first?
7. The 4.1 GB recording in `xil/recordings/` is evidence for XB-02 and XB-03 and otherwise
   useless. Delete it?

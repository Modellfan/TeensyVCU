# Requirements – xilbench (generic SIL/HIL bench)

Same conventions as the project `REQUIREMENTS.md` (IDs never reused; status draft → approved →
implemented → verified). Derived from the owner's request of 2026-11-08/09. **All draft.**

### XIL-REQ-001 – Unchanged firmware in SIL
- **Priority:** must · **Status:** draft
- **Requirement:** The bench must run the firmware sources of the ECU unchanged on the PC; only stubs/adapters outside the firmware tree are allowed.
- **Acceptance:** `git diff src/` is empty after setting up and running the SIL suite.
- **Implementation:** yes (C ABI + harness). **Evidence:** TeensyVCU SIL suite 2026-11-09, `src/` untouched.

### XIL-REQ-002 – Wrapped interfaces
- **Priority:** must · **Status:** draft
- **Requirement:** In SIL, every external interface of the firmware (CAN controllers, digital/analog pins, serial console, EEPROM, time) must be connected to the simulation, including fault injection at the interface (CAN init error, missing ACK/TX blocked, power loss, power cycle with EEPROM kept, erased EEPROM).
- **Acceptance:** each listed fault can be set from Python and from the UI and shows an effect in a test.
- **Implementation:** yes, analog inputs without a user so far. **Evidence:** TC-FLT-11, TC-PER-02, TC-CON-17.

### XIL-REQ-003 – Device models with fault injection
- **Priority:** must · **Status:** draft
- **Requirement:** All devices connected to the ECU must be emulated at CAN-frame level (incl. CRC/counters) with parameters for normal operation and for faults; physical behaviour (battery, HV circuit, contactors) must be modelled closely enough to test the ECU's control and protection logic.
- **Acceptance:** model assumptions documented; every fault parameter used by at least one test or documented as manual.
- **Implementation:** yes for TeensyVCU (see `xil/teensy_bms/README.md`).

### XIL-REQ-004 – HIL with real ECU
- **Priority:** must · **Status:** draft
- **Requirement:** The same models must be able to run against the real ECU through GVRET devices (serial or TCP) or USB CAN adapters (SLCAN/CANivore, python-can), selected per bus by configuration.
- **Acceptance:** with a real Teensy and adapters the BMS reaches OPERATING with simulated CMUs and shunt.
- **Implementation:** channels yes; **not tested with hardware**. Evidence (without hardware): GVRET protocol over TCP with a fake device (framework test `test_gvret_tcp_channel_roundtrip`), SLCAN codec tests.
- **Open:** Q-20 hardware available, Q-21 digital IO in HIL.

### XIL-REQ-005 – Simulated ECU against a real partner ECU
- **Priority:** must · **Status:** draft
- **Requirement:** The simulated firmware must be able to talk to a real ECU (e.g. a ZombieVerter VCU) on a selected bus while the other buses stay simulated; the corresponding model is switched off.
- **Acceptance:** with a real VCU the BMS executes its contactor requests and the VCU receives valid BMS frames.
- **Implementation:** yes. Evidence: TC-XIL-01 with a fake GVRET device; real VCU not tested.

### XIL-REQ-006 – Deterministic automated tests
- **Priority:** must · **Status:** draft
- **Requirement:** Pure SIL runs must be deterministic and faster than real time; tests start from a fresh firmware state.
- **Acceptance:** two runs of the suite give identical results; ≥ 1× real time.
- **Implementation:** yes (fixed seeds, private DLL copy per bench, ~1.5–2× real time).

### XIL-REQ-007 – Live visualisation
- **Priority:** must · **Status:** draft
- **Requirement:** A browser frontend must show the state during the simulation (HV schematic, ECU states/DTCs, cell values, charts, CAN trace, ECU console) and allow control and fault injection, generated from a project layout.
- **Acceptance:** all tabs render without errors at 1500×1000 and on a narrow window; parameter changes take effect.
- **Implementation:** yes. Evidence: TC-XIL-02 (API), screenshots 2026-11-09 (Chromium, no console errors).

### XIL-REQ-009 – Several ECUs on one bus
- **Priority:** must · **Status:** draft (owner request 2026-11-09)
- **Requirement:** A bench bus must be able to join a bus shared with other ECUs: a Linux SocketCAN interface (directly or remotely from Windows) and a virtual bus between several processes on Windows/Linux; two channels can be bridged.
- **Acceptance:** a simulated BMS and a separate VCU process on the same virtual bus exchange their messages (HV request → contactors closed, BMS frames received by the VCU); a frame sent by one member reaches all others but not itself.
- **Implementation:** `vcan:` (UDP multicast), `socketcan:`, `socketcand:`, `cannelloni:`, `xilbench.bridge`.
- **Evidence:** TC-XIL-03 and `xilbench/tests/test_udp_channels.py` passed 2026-11-09 (Windows). SocketCAN, socketcand and the real cannelloni daemon not tested (no Linux host).

### XIL-REQ-010 – Running tests from the UI
- **Priority:** should · **Status:** draft (owner request 2026-11-09)
- **Requirement:** The dashboard must list the test suite grouped by requirement, run all/groups/selected/failed tests with live status, show details including the known bug of expected failures, produce an HTML report and replay a single test live.
- **Acceptance:** run a group from the UI → statuses update while running; report downloadable; replay of TC-CON-01 shows the contactor sequence on the Overview tab and ends with "passed".
- **Evidence:** UI run 2026-11-09 (21 tests, replay TC-CON-01 passed, screenshots).

### XIL-REQ-011 – Simulink-style user interface
- **Priority:** could · **Status:** draft (owner request 2026-11-09)
- **Requirement:** In addition to the dashboard, a second UI must present the bench like a Simulink test harness: model canvas with blocks and signal lines with live values, block parameter dialogs, dashboard blocks, scope windows, test sequence editor, state charts of the firmware, data inspector with run comparison and a test manager.
- **Acceptance:** all views render without browser errors while a scenario runs; parameter changes from a block dialog take effect; a test started from the test manager replays on the canvas.
- **Evidence:** browser run 2026-11-09 (Chromium, no console errors, screenshots).

### XIL-REQ-012 – Task timing trace
- **Priority:** should · **Status:** draft (owner request 2026-11-09)
- **Requirement:** For firmware that uses a supported cooperative scheduler, the bench must record each task run (planned activation, start, end, host CET) without changing the firmware sources and show it AUTOSAR-style (Gantt per task, CPU load, statistics); export as BTF.
- **Acceptance:** all 13 TeensyVCU tasks appear with name and nominal period; measured periods equal the nominal ones in SIL; BTF export contains activate/start/terminate events.
- **Evidence:** TC-XIL-04 passed 2026-11-09; browser check of both UIs (screenshots).

### XIL-REQ-013 – Recording of all signals and parameters
- **Priority:** should · **Status:** draft (owner request 2026-11-09)
- **Requirement:** The bench must record every signal and parameter (numbers, booleans, strings) independent of an open browser, store changes only, capture parameter changes at their exact time, and export runs.
- **Acceptance:** recorded signal count equals `Bench.signals()`; a 1 ms parameter pulse is stored with 1 ms width; CSV export lossless.
- **Evidence:** TC-XIL-05 passed 2026-11-09; recorder overhead not measurable on a 10 s run.

### XIL-REQ-014 – State charts of all firmware state machines
- **Priority:** should · **Status:** draft (owner request 2026-11-09)
- **Requirement:** Every firmware state machine must be shown as a Stateflow-style chart with automatic layout, live active state, last transition and history; transitions observed at run time but missing in the chart model must be visible.
- **Acceptance:** 9 charts render without browser errors; in a boot/close/open/supply-loss cycle every observed transition is in the chart model.
- **Evidence:** TC-XIL-06 passed 2026-11-09; browser check (screenshots).

### XIL-REQ-015 – Persistent recording, playback and re-run
- **Priority:** should · **Status:** draft (owner request 2026-11-09)
- **Requirement:** The bench must store every run on disk by default (signals, all CAN frames, task runs, console, events, external inputs, start state), outside git. A run must be playable in the UIs at any time, exportable in standard formats, and re-runnable up to a chosen time to continue from there.
- **Acceptance:** stored frames equal the frames on the bus; values read back after a restart equal the live values; ASC/BLF readable by python-can, MDF4 by asammdf; playback sends the recorded state per browser window; a re-run (also after a reset with changed parameters and EEPROM) is identical in every recorded signal up to the branch time.
- **Evidence:** TC-XIL-07..09 passed 2026-11-09; browser check of both UIs incl. re-run of a re-run (identical, 784 signals).

### XIL-REQ-008 – Reusable for other ECUs
- **Priority:** should · **Status:** draft
- **Requirement:** The framework must contain no knowledge of a specific ECU; a new ECU needs only an adapter (build spec, probes, models, layout, tests).
- **Acceptance:** `grep -ri "bms\|teensyvcu\|ivt\|cmu" xil/xilbench/xilbench` finds only documentation examples.
- **Implementation:** yes.

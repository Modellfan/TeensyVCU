# Test plan – TeensyVCU BMS

Defines **how** the requirements in [REQUIREMENTS.md](REQUIREMENTS.md) are demonstrated. A requirement becomes `verified` only when its test cases passed with evidence (path, run, date) at the test level that the criterion needs.

State 2026-11-09: SIL suite run on the PC (Windows 11, g++ 16.2, Python 3.14). **No hardware test**: no Teensy, CAN adapter or battery was used.

## 1. Test levels

| Level | Code | Object | Tool |
|---|---|---|---|
| Build | B | firmware for Teensy 4.1 | `pio run -e teensy41` |
| Unit (host) | U | lookup tables and helpers of the real firmware code | `xil/teensy_bms/shim/lut_hooks.cpp`, pytest |
| SIL | S | whole firmware on the PC against device and physics models | `python -m pytest xil -q` |
| SIL + real ECU | S+R | firmware on the PC, a real VCU on one bus | `python xil/run_teensy.py --config sil_real_vcu` |
| HIL | H | real Teensy, devices emulated through CAN adapters | `python xil/run_teensy.py --config hil_gvret` |
| Bench | P | real Teensy, real IVT-S, CMUs, contactors (no HV or reduced HV) | console, CAN trace, multimeter |
| Vehicle | F | complete vehicle | trace, observation |

The xfail convention: a test that describes required behaviour the firmware does not show yet is marked `xfail(strict=True)` with its `BUG-…` ID. When the bug is fixed, the test passes, pytest reports XPASS as a failure, and the marker must be removed in the same change.

## 2. Mapping

| REQ | Test cases | Level | Result 2026-11-09 |
|---|---|---|---|
| BMS-REQ-001 | TC-CMU-01 poll sequence/CRC, TC-CMU-02 values = model, TC-CMU-03 absent ID, TC-CMU-04 no RX loss (7 modules), TC-CMU-05 8 modules | S | 2026-12-18: 5 passed |
| BMS-REQ-002 | TC-PROT-06 timeout, TC-PROT-07 CRC-only frames, TC-PROT-08 ID 4 CRC | S | 2026-12-18: 3 passed |
| BMS-REQ-003 | TC-PROT-04 implausible cell, TC-PROT-05 CMU over-temperature | S | passed |
| BMS-REQ-004 | TC-SYS-01, TC-SYS-02 (8 modules), TC-PROT-06 | S | passed |
| BMS-REQ-005 | TC-FLT-05 overcurrent, TC-FLT-06 status debounce, TC-FLT-07 U2 timeout, TC-SYS-03 no shunt | S | 3 passed; TC-FLT-07 xfail (BUG-33) |
| BMS-REQ-006 | TC-CON-11 voltage match, TC-FLT-08 frame order, TC-FLT-09 voltage match after that start-up | S | 2026-12-17: 3 passed |
| BMS-REQ-007 | TC-CON-01 sequence, TC-CON-11, TC-CON-12 timed + short, TC-CON-13 match + short | S | 3 passed; TC-CON-12 xfail (BUG-17) |
| BMS-REQ-008 | TC-CON-02 open sequence, TC-CON-03 no open under load, TC-CON-04 persisting load stays closed, then opens at ≤ 2 A, TC-FLT-04 shunt lost → never opens, opens when frames return at 0 A, TC-FLT-04b shunt recovered → gate uses live current, TC-FLT-04c overcurrent fault → gate stays (no opening under 450 A) | S | 2026-12-18: 6 passed |
| BMS-REQ-009 | TC-CON-05 welded, TC-CON-06 fails to close, TC-CON-07 negative lost while closed (coils stay on until open request), TC-CON-08 supply, TC-CON-09 close request with negative open → no precharge, FAULT after 1 s, TC-CON-09b negative closes within the wait, TC-CON-10 negative open at start-up is no fault (passed 2026-12-17), TC-CON-15 DTC accumulation, TC-CON-16 precharge relay, TC-CON-18 aux contact glitch while closed, TC-CON-19 no re-close without precharge after supply loss | S | 2026-12-16 (`sil/soc-soh`): 6 passed; TC-CON-15 xfail (BUG-16); TC-CON-19 xfail (BUG-42, 2026-12-17) |
| BMS-REQ-010 | TC-CON-01 command latency, TC-CON-20 no close in INIT, TC-CON-21 no close in FAULT, TC-CON-23 FAULT during precharge aborts the close (#127) | S | passed; TC-CON-20/-21/-23 2026-12-17 |
| BMS-REQ-011 | TC-VCU-01 CRC, TC-VCU-02 timeout flag, TC-VCU-03 range, TC-FLT-01 contactors stay closed on VCU loss | S | 2026-12-16 (`sil/soc-soh`): 3 passed; TC-VCU-03 xfail (BUG-20) |
| BMS-REQ-012 | TC-CAN-01 cycle/CRC/counter, TC-CAN-02 10 Hz, TC-CAN-03 voltage, TC-CAN-04 sign, TC-CAN-05 no sentinels, TC-CAN-06 / TC-CAN-07 oracle checks, TC-CAN-08 contactor telemetry outside SDO (added 2026-12-16; result below) | U/S | 2026-12-18: 7 passed |
| BMS-REQ-013 | TC-LIM-01 limits sent, TC-LIM-02 table (5 points), TC-LIM-03 cold derating, TC-LIM-04 voltage derating, TC-LIM-05 sent limit = chain, TC-LIM-06 ramp up ≤ 20 A/s / down at once, TC-LIM-07 high-temperature derating, TC-LIM-08 invalid cell data + limp home, TC-LIM-09 shutdown 0 A, TC-FLT-03 limp home; U: TC-LUT-01 axes ascending, TC-LUT-02 every point/midpoint of the four current-limit tables | U/S | 2026-12-16 (`sil/soc-soh`): all passed |
| BMS-REQ-014 | TC-PROT-01 over-voltage fault, TC-PROT-01b over-voltage warning + debounce + clear, TC-PROT-02 under-voltage warning, no fault, TC-PROT-02b 1.8 V still no fault | S | pass |
| BMS-REQ-015 | TC-PROT-03 over-temperature warning, TC-PROT-03b fault latched, TC-PROT-03c 0.5 s spike ignored | S | pass |
| BMS-REQ-016 | TC-FLT-02 pack fault keeps contactors closed, TC-FLT-03 limp home, TC-CON-09 latching until restart (BMS-DEC-017), TC-FLT-11 send error | S | 2026-12-16 (`sil/soc-soh`): 4 passed |
| BMS-REQ-017 | TC-SOC-01 initialisation, TC-SOC-02 counting, TC-SOC-03 power cycle, TC-SOC-04 BMS-only reset, TC-SOC-04b reset while driving restarts at the stored SOC, TC-SOC-05 OCV table (4 points); U: TC-SOC-06 shunt fault keeps the charge frame, TC-SOC-07 low-region correction, TC-SOC-08 over-estimate at low SOC, TC-SOC-09 mid-SOC drift, TC-SOC-10 anchor with cell relaxation, TC-LUT-03 SOC(OCV,T) every grid point and cell centre, TC-LUT-04 SOC(OCV) monotonic and within 0…100 %, S: TC-SOC-13 shunt restart (no SOC jump, anchor dropped) | U/S | 2026-12-16 (`sil/soc-soh`): S TC-SOC-01/-02/-03 passed, U TC-SOC-06…-12 passed (TC-SOC-11 rest 60 s, TC-SOC-12 small deviation left alone, TC-SOC-14 start-up rest after 30 s, TC-SOC-15 relaxing voltage not used), TC-SOC-05 and TC-LUT-03/-04 passed (BUG-02 fixed); 2026-12-19: TC-SOC-04/-04b passed |
| BMS-REQ-018 | U (`test_soh.py`, firmware `CoulombCounting` via `shim/cc_hooks.cpp`, one cycle in ms): TC-SOH-00 table precondition, TC-SOH-01 learning over 6 cycles (70 % pack), TC-SOH-02 no update without low anchor, TC-SOH-03 once per cycle, TC-SOH-04 over-estimated C corrected, TC-SOH-05 stale anchor cleared, TC-SOH-06 learning with physical cell OCV. A system-level run (S, ~20 min) is still open. | U | 2026-12-16 (`sil/soc-soh`): 7 passed (TC-SOH-06 after the BUG-02 fix) |
| BMS-REQ-019 | TC-PER-01 ring buffer, TC-PER-02 erased EEPROM, TC-SOC-03 | S | passed |
| BMS-REQ-020 | TC-BAL-01 start, TC-BAL-02 drive → PENDING and resume, TC-BAL-03 finished, TC-BAL-04 low cells → BLOCKED / balanced → FINISHED, TC-BAL-05 BMS FAULT → INHIBITED, TC-BAL-06 power-up in DRIVE → NOT_EVALUATED (#126) | S | passed 2026-12-17 |
| BMS-REQ-012 (#125) | TC-CAN-09 firmware info 0x421 | S | 2026-12-17: passed |
| BMS-REQ-026 | TC-NRG-01 out/in split, TC-NRG-02 frame 0x420, TC-NRG-03 BMS restart and receiver rule, TC-NRG-04 power frames missing, TC-NRG-05 shunt silent 2 s, TC-NRG-06 Wh counter overflow (both directions), TC-NRG-07 shunt restart jump | S | 2026-12-17: TC-NRG-01…07 passed |
| BMS-REQ-021 | TC-HMI-01 remaining energy, TC-HMI-02 time/sign | S | 2026-12-18: 2 passed |
| BMS-REQ-022 | TC-SYS-01 start-up, TC-CON-17 reset with HV on, TC-CON-22 shutdown withdrawn = new start (#127, BUG-43) | S | passed; TC-CON-22 2026-12-17; P open (real boot time) |
| BMS-REQ-023 | TC-XIL-02 console via API, TC-FLT-10 `cs` without fault, TC-FLT-10b `cs` refused with HV on | S | 2026-12-19: 3 passed |
| BMS-REQ-024 | TC-WDT-01 blocked loop → reset (needs watchdog model in the harness) | S/P | open |

Bench tests (`xil/xilbench/tests`, `xil/teensy_bms/tests/test_xil_paths.py`): framework routing, parameters, scenarios, SLCAN codec, GVRET over TCP, vcan/cannelloni channels and bridge, simulated BMS against an external VCU via GVRET (TC-XIL-01), web API (TC-XIL-02), BMS and a separate VCU process on a shared virtual bus (TC-XIL-03), task trace with nominal periods and BTF export (TC-XIL-04), recorder completeness and exact parameter pulses (TC-XIL-05), state chart models against observed firmware transitions (TC-XIL-06), run store with all frames and exports (TC-XIL-07), playback over the websocket (TC-XIL-08), re-run identical up to the branch time incl. reset start state (TC-XIL-09).

The dashboard's **Tests** tab runs the same suite (grouped by the table below) and can replay single tests live.

## 3. Run

2026-12-16 (#127, documentation only): owner policies supersede the forced-open,
mandatory-voltage-match-in-timed-mode and enabled-watchdog draft expectations.
TC-CON-04, TC-CON-09/-10/-12, TC-FLT-02/-04/-08/-09 and planned TC-WDT-01 need
oracle review in their respective implementation issues; this change does not
alter tests/xfails or mark firmware bugs fixed. TC-CON-16's precharge retention
is now intended. Historical results remain historical, not verification of the
new normal-negative-open, timeout and fault-recovery criteria. No tests run.

2026-12-16 (#122): BMS-REQ-012/-025 changed to U1 pack voltage and debounced
CMU-sum diagnostics. Pending functional cases: module loss leaves CAN voltage
at U1; partial startup, short/extended/remote/status-bad/negative/out-of-range U1,
U1 age boundary and recovery; mismatch threshold/debounce, negative feedback open,
module loss after first OPERATING, comparison loss and confirmed-DTC clearing.
The direct comparison also needs short staggered 50-V load-step cases, debounce
cancellation and persistent-offset recovery. CAN backlog and continuous wide
voltage swings remain limitations; numeric defaults were owner-approved but are not vehicle-validated.
Only target compilation is checked in this change; no SIL/hardware run per owner
request. Historic test results above do not verify these new criteria.
`platformio run -e teensy41` passed on 2026-12-16. Both downstream DBCs loaded in
cantools strict mode with the new DTC labels. These checks do not prove behaviour.

Issue #124 adds **TC-CAN-08** (`xil/teensy_bms/tests/test_contactor_telemetry.py`)
to BMS-REQ-012: real firmware transmission on the dedicated contactor telemetry ID,
standard frame/DLC, 100-ms cycle, exact state/DTC/flag payloads in OPEN, CLOSED,
loaded operation and supply-loss fault; no BMS traffic in either SDO identifier range,
including startup and transitions. This is separate from the 2026-11-09 results above.

2026-12-16 (#124): the targeted TC-CAN-08 run passed all 4 cases; the Teensy 4.1
PlatformIO build passed. The full SIL run was stopped at the owner's request;
there is no completed full-suite result for this change. No hardware was exercised.

```powershell
python -m pytest xil -q                 # everything (~6 min)
python -m pytest xil/teensy_bms/tests -q -k "con or prot"
python -m pytest xil -q -rxX            # list xfail/xpass with BUG reasons
```

Last full run (2026-11-09): see the final summary in the session report; numbers are repeated in `xil/README.md`.

## 4. Acceptance rules
- Protection functions (REQ-007…-016) need SIL **and** bench evidence (P) before `verified`.
- Before every flash into the vehicle: full SIL suite without unexpected failures; bench test of the contactor sequence (TC-CON-01/-02 on P).
- Hardware evidence (trace, photo, log) is referenced with date in the requirement.

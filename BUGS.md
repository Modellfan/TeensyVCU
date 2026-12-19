# Bug report – TeensyVCU BMS firmware

Review of `src/` at commit `78eabb9` **plus the uncommitted working-copy changes** in
`battery_manager.*`, `coulomb_counting.cpp` and `current.h` (state of 2026-11-09).
Every finding was checked against the code. Most were then reproduced on the new SIL
bench (`xil/`), which runs the unchanged firmware on the PC against simulated
CMUs, shunt, VCU and HV circuit.

**Re-check 2026-12-16** (branch `sil/soc-soh` = `origin/master` `136cb37` with PRs #78–#83 plus the
former working-copy changes as commit "WIP: persist coulomb state on shunt fault edge"): full SIL
suite re-run, bench adapted to the new BMS state `SHUTDOWN` and the 3000 ms precharge timeout.
SOC/SOH algorithm checked at unit level (`xil/teensy_bms/tests/test_soh.py`); new finding BUG-40.
On the same branch BUG-07, BUG-24 and BUG-40 were then fixed (Q-17, BMS-DEC-010/-011); their
tests are green and no longer `xfail`.

**GitHub:** every finding is also an issue (#85–#121, labels `bug` + `severity:*`), created 2026-11-09.

**Evidence column**
- `SIL TC-…` – reproduced by an automated test in `xil/teensy_bms/tests/`. Tests that show a
  bug are marked `xfail(strict=True)`: they describe the *required* behaviour, fail today and
  will turn red (XPASS) once the bug is fixed, so the marker must then be removed.
- `U TC-…` – unit-level test: the unchanged firmware function runs in the host DLL, driven by
  pytest through a test hook (`xil/teensy_bms/shim/`), e.g. `CoulombCounting` over a full cycle.
- `review` – found by code reading only (not reachable through external interfaces, or a
  design question).

Nothing has been verified on real hardware. Nothing in `src/` was changed.

## Overview

| ID | Severity | Topic | Evidence | Issue |
|---|---|---|---|---|
| BUG-01 | critical | Current limits sent to the VCU are always 0 A in normal operation | SIL TC-LIM-01, TC-LIM-05…-09 – **fixed (master), issue closed 2026-12-17** | [#85](https://github.com/Modellfan/TeensyVCU/issues/85) |
| BUG-02 | critical | All lookup tables use descending axes; the interpolation needs ascending axes | SIL TC-LIM-02/-03, TC-SOC-05; U TC-LUT-01…-05, TC-SOH-06 – **fixed (master), issue closed 2026-12-17** | [#86](https://github.com/Modellfan/TeensyVCU/issues/86) |
| BUG-03 | – **fixed (master, 2026-12-17)** | No cell over-/under-voltage or over-temperature protection (BMS-DEC-018) | SIL TC-PROT-01/-02/-03 (pass) | [#87](https://github.com/Modellfan/TeensyVCU/issues/87) |
| BUG-04 | – **by design** (BMS-DEC-013), issue closed 2026-12-17 | VCU communication loss: contactors stay closed is required; balancing keeps the last vehicle state (no cell bleeds outside STANDBY/CHARGE) | SIL TC-FLT-01 (passes as requirement) | [#88](https://github.com/Modellfan/TeensyVCU/issues/88) |
| BUG-05 | – issue closed 2026-12-17 | **Not a bug:** BMS FAULT keeps the contactors closed and allows 50 A is required (BMS-DEC-012/-013) | SIL TC-FLT-02/-03 (pass as requirement) | [#89](https://github.com/Modellfan/TeensyVCU/issues/89) |
| BUG-06 | – **fixed (master, 2026-12-18)** | Frozen current after a shunt fault: contactors can never open normally (waiting above 2 A itself is required, BMS-DEC-013) | SIL TC-FLT-04/-04b/-04c (pass), TC-CON-04 | [#90](https://github.com/Modellfan/TeensyVCU/issues/90) |
| BUG-07 | high | SOC is corrected from OCV only while soc_cc ≤ 20 %: fresh start stuck at 20 %, over-estimates and mid-SOC drift never corrected | SIL TC-SOC-01; U TC-SOC-08/-09 – **fixed (master), issue closed 2026-12-17** | [#91](https://github.com/Modellfan/TeensyVCU/issues/91) |
| BUG-08 | – **closed (master, 2026-12-18, BMS-DEC-020)**: docs follow the code (charge positive), HMI time fixed | Current/power sign on CAN contradicts the CAN documentation; HMI energy sign and time are swapped | SIL TC-CAN-04, TC-HMI-02 | [#92](https://github.com/Modellfan/TeensyVCU/issues/92) |
| BUG-09 | – **fixed (master, 2026-12-17)** | HV monitor latches FAULT on start-up frame order / open negative contactor | SIL TC-FLT-08/-09, TC-CON-09/-09b/-10 (pass) | [#93](https://github.com/Modellfan/TeensyVCU/issues/93) |
| BUG-10 | – **fixed (master, 2026-12-18)** | CMU frames of IDs missing in the CRC table (module 4) are accepted without CRC | SIL TC-PROT-08 | [#94](https://github.com/Modellfan/TeensyVCU/issues/94) |
| BUG-11 | – **fixed (master, 2026-12-18)** | A CMU sending only corrupt frames never times out | SIL TC-PROT-07 | [#95](https://github.com/Modellfan/TeensyVCU/issues/95) |
| BUG-12 | – **fixed (master, 2026-12-18)** | Sentinel values are sent on CAN when no module is OPERATING (e.g. 206 °C max temp) | SIL TC-CAN-05 | [#96](https://github.com/Modellfan/TeensyVCU/issues/96) |
| BUG-13 | – **fixed (master, 2026-12-18)** | Battery CAN reader takes 1 frame / 2 ms: overflows with 8 modules, marginal with 7 | SIL TC-CMU-05 | [#97](https://github.com/Modellfan/TeensyVCU/issues/97) |
| BUG-14 | – **fixed (master, 2026-12-19)** | Console command `cs` blocks the main loop and latches a shunt timeout fault | SIL TC-FLT-10 | [#98](https://github.com/Modellfan/TeensyVCU/issues/98) |
| BUG-15 | medium | `Contactor::setFeedbackDisabled(true)` maps output LOW to CLOSED | review | [#99](https://github.com/Modellfan/TeensyVCU/issues/99) |
| BUG-16 | medium | Contactor manager DTC is overwritten instead of accumulated | SIL TC-CON-15 | [#100](https://github.com/Modellfan/TeensyVCU/issues/100) |
| BUG-17 | medium | Timed precharge closes the positive contactor without checking the DC-link voltage; precharge relay stays closed | SIL TC-CON-12/-16 | [#101](https://github.com/Modellfan/TeensyVCU/issues/101) |
| BUG-18 | medium – **by design** (BMS-DEC-017) | Faults are latched until power cycle (shunt recovers since PR #83, BMS FAULT and SHUTDOWN stay latched) | SIL TC-CON-09/-10 | [#102](https://github.com/Modellfan/TeensyVCU/issues/102) |
| BUG-19 | low | Shunt "1 s average" filter is not an average | review | [#103](https://github.com/Modellfan/TeensyVCU/issues/103) |
| BUG-20 | medium | Vehicle state from the VCU is not range checked | SIL TC-VCU-03 | [#104](https://github.com/Modellfan/TeensyVCU/issues/104) |
| BUG-21 | – **closed (2026-12-18, BMS-DEC-020)**: docs changed to 10 Hz | 0x41D / 0x41E sent at 10 Hz, documented as 1 Hz | SIL TC-CAN-02 | [#105](https://github.com/Modellfan/TeensyVCU/issues/105) |
| BUG-22 | medium | `BMS::soc` is never written: remaining energy is always 0 Wh | SIL TC-HMI-01 – **fixed (master), issue closed 2026-12-17** | [#106](https://github.com/Modellfan/TeensyVCU/issues/106) |
| BUG-23 | low | Inconsistent capacity defaults (ECC document aligned with the code on `sil/soc-soh`) | review | [#107](https://github.com/Modellfan/TeensyVCU/issues/107) |
| BUG-24 | low | Capacity learning repeats every second with the same anchor | U TC-SOH-03 – **fixed (master), issue closed 2026-12-17** | [#108](https://github.com/Modellfan/TeensyVCU/issues/108) |
| BUG-25 | low | Module "data populated" check of the total voltage is always true | review | [#109](https://github.com/Modellfan/TeensyVCU/issues/109) |
| BUG-26 | low | Pack waits for exactly 7 operating modules (`==` instead of `>=`) | review, SIL TC-SYS-02 | [#110](https://github.com/Modellfan/TeensyVCU/issues/110) |
| BUG-27 | low | Contactor feedback inputs are not debounced in CLOSED/OPEN | review | [#111](https://github.com/Modellfan/TeensyVCU/issues/111) |
| BUG-28 | – **by design** (BMS-REQ-024), issue closed 2026-12-17 | Watchdog disabled; blocking risks remain (BUG-14) | review | [#112](https://github.com/Modellfan/TeensyVCU/issues/112) |
| BUG-29 | low | LED pin only configured with `DEBUG` | review | [#113](https://github.com/Modellfan/TeensyVCU/issues/113) |
| BUG-30 | low | `Map2D/Map3D::get*()` range checks are always true (`0 <= i < S`) | review | [#114](https://github.com/Modellfan/TeensyVCU/issues/114) |
| BUG-31 | low | `pack()` in `can_packer.cpp` is undefined for negative values | review | [#115](https://github.com/Modellfan/TeensyVCU/issues/115) |
| BUG-32 | low | Overcurrent limit is symmetric 409 A, charge peak is 270 A | review | [#116](https://github.com/Modellfan/TeensyVCU/issues/116) |
| BUG-33 | medium | Only the current frame is supervised for timeout; U1/U2/T/As can go stale | SIL TC-FLT-07 | [#117](https://github.com/Modellfan/TeensyVCU/issues/117) |
| BUG-34 | info | Several functions are empty stubs or dead code | review | [#118](https://github.com/Modellfan/TeensyVCU/issues/118) |
| BUG-35 | low | Code_Reference.md and other documentation are outdated | review | [#119](https://github.com/Modellfan/TeensyVCU/issues/119) |
| BUG-36 | low | Shunt result byte order relies on a manual `cs` configuration | review | [#120](https://github.com/Modellfan/TeensyVCU/issues/120) |
| BUG-37 | – **fixed (master, 2026-12-19)** | SOC jumps after a BMS-only reset (shunt As counter not rebased) | SIL TC-SOC-04 | [#121](https://github.com/Modellfan/TeensyVCU/issues/121) |
| BUG-38 | high | Contactor telemetry overlaps OpenInverter SDO node 1; fixed, owner approved 2026-12-16 | SIL TC-CAN-08 (see dated entry below) | [#124](https://github.com/Modellfan/TeensyVCU/issues/124) |
| BUG-39 | critical | CMU loss silently lowers reported pack voltage; U1 source/comparison prepared for review, vehicle cause still open | code inspection, target build; no new SIL | [#122](https://github.com/Modellfan/TeensyVCU/issues/122) |
| BUG-40 | medium | Capacity learning is gated by soc_cc: an over-estimated capacity is never corrected | U TC-SOH-04 – **fixed on `sil/soc-soh`** | – (not filed yet) |
| BUG-41 | medium | Shunt restart while the BMS runs: As counter jump is taken over (SOC jump, stale SOH anchor); every shunt fault edge writes the EEPROM | SIL TC-SOC-13 – **fixed on `sil/soc-soh`** | – (not filed yet) |
| BUG-42 | high – **accepted** (owner 2026-12-17) | Coil supply lost while closed: coils stay commanded, contactors re-close without precharge when the supply returns; 0x41C shows CLOSED meanwhile | SIL TC-CON-19 (xfail) | [#125](https://github.com/Modellfan/TeensyVCU/issues/125) (found there) |
| BUG-43 | medium – **fixed** | SHUTDOWN is latched until power cycle; if Kl.15v stays on (ignition, TCU/FOCCCI trigger) the BMS keeps charge 0 A / discharge 50 A in the next drive or charge | SIL TC-CON-22 | [#127](https://github.com/Modellfan/TeensyVCU/issues/127) |

Severity: **critical** = can damage the battery or lead to an unsafe vehicle state;
**high** = wrong function with safety or availability impact; **medium** = wrong or fragile
behaviour; **low** = cosmetic, robustness or maintainability; **info** = note.

---

## Critical

### BUG-39 – Vehicle module loss reduces reported pack voltage (#122)
- **Added:** 2026-12-16, separate from the historical review above.
- **Evidence:** #122 records one/two module-voltage deficits in vehicle logs. `BatteryPack::get_pack_voltage()` sums only OPERATING modules; `BMS::send_battery_status_message()` formerly transmitted that partial sum. This confirms the reporting mechanism, not the cause of the module faults.
- **Reporting fix:** U1 becomes CAN/HMI voltage source (owner confirmed); independent U1 quality and voltage-mismatch DTCs per BMS-DEC-008 and the CAN specification. Console shows U1 quality and the available-module sum. Diagnostic defaults were owner-approved 2026-12-16.
- **Status:** reporting/diagnostics implemented and owner-approved 2026-12-16; target build passed 2026-12-16, no new functional/hardware evidence. Issue stays open for CMU drop-out diagnosis, wiring and CAN load investigations. No SIL run per owner request.

### BUG-01 – Current limits are always 0 A in normal operation
- **Where:** `src/bms/battery_manager.cpp:26-27` (init 0), `:177-178` (only written in FAULT),
  `:412` `select_current_limit() {}` (stub); sent in 0x41C bytes 0-3 (`:572-577`).
- **What:** `max_charge_current` / `max_discharge_current` are only assigned in the FAULT branch
  (limp home 50 A / 0 A). The computed limits (`lookup_current_limits()`,
  `calculate_voltage_derate()`) never reach them.
- **Effect:** in OPERATING the VCU receives "0 A allowed" for charge and discharge. A VCU that
  respects the limit cannot drive or charge; a VCU that ignores it gets no protection.
  In FAULT the VCU suddenly receives 50 A discharge — more than in normal operation.
- **Evidence:** SIL TC-LIM-01 (0x41C max discharge = 0.0 A at 20 °C, OPERATING).
- **Fix:** implement the documented chain (`BMS Calculation.md`): temperature limit → voltage
  derating → RMS/EWMA limiter → min-select → limp-home → rate limiter, and write the result to
  `max_*_current`.

**Fixed on branch `sil/soc-soh` (2026-12-16, not yet on `master`).** Minimal chain per BMS-DEC-012 in `BMS::update_current_limits()`
(100 ms): continuous table (coldest sensor) × voltage derating × high-temperature derating
(hottest sensor, 45 → 60 °C) → 0 A with implausible cell data → limp home in FAULT → rate limiter
(up 20 A/s, down at once). SIL TC-LIM-01, TC-LIM-05…-09 pass. RMS/EMA limiter, dynamic voltage
limit and other consumers are still open (Q-16 rest).

### BUG-02 – Lookup tables are sorted descending, interpolation requires ascending axes
- **Where:** `src/utils/Map2D3D.h:83,157` ("X axis must be sorted in ascending order");
  `current_limit_lookup.h:16` (60 … −40 °C), `soc_lookup.h:16` (40, 25, −10, −25 °C),
  `resistance_lookup.h:37` (SOC 100 … 5 %).
- **What:** `Map2D::f()` returns `ys[0]` for every `x < xs[0]`. With a descending axis every
  temperature below 60 °C returns the 60 °C value and every value ≥ 60 °C returns the −40 °C
  value. `Map3D` first clamps to the wrong ends and then extrapolates.
- **Effect (measured on the real firmware code, `xil/teensy_bms/shim/lut_hooks.cpp`):**

  | Lookup | Input | Firmware result | Table value |
  |---|---|---|---|
  | charge continuous | −30 °C | **107 A** | 1.0 A |
  | charge continuous | −20 °C | **107 A** | 2.7 A |
  | charge continuous | 60 °C / 70 °C | **0.4 A** | 107 A / clamp |
  | discharge continuous | 60 °C | **33 A** | 223 A |
  | SOC(OCV) | 3.45 V, 25 °C | **−8.98 %** | 5.35 % |
  | SOC(OCV) | 3.40 V, any T | **−2.93 %** | 0 % |
  | SOC(OCV) | any voltage | temperature has no effect | – |
  | R0 | 25 °C, SOC 100/50/10 % | 0.50 mΩ for all | 0.69/0.68/1.81 mΩ |

  The temperature derating of charge current (lithium plating at low temperature) does not
  work. The SOC from OCV is wrong exactly in the low-SOC region where the coulomb counter
  takes its anchor (`coulomb_counting.cpp:218`).
- **Effect on SOH (U TC-SOH-06, 2026-12-16):** with the physical cell OCV a rest at true 15 %
  (3.53 V) reads 9.4 %; the low anchor is taken there and the capacity learned over a
  15 % → 90 % cycle ends at SOH 0.80 instead of 0.85. Below 3.50 V the table is not monotonic
  (3.40 V → −2.9 %, 3.45 V → −9.0 %, 3.50 V → +1.8 %).
- **Evidence:** SIL TC-LIM-02 (5 points), TC-LIM-03, TC-SOC-05 (4 points); U TC-SOH-06.
- **Fix:** sort the axes ascending (reverse rows/columns), or make `Map2D/Map3D` direction
  aware. Add a host unit test per table.

**Fixed on branch `sil/soc-soh` (2026-12-16, not yet on `master`).** The three headers keep their
values; only the order changed: temperature axis of the current limits and of SOC(OCV), SOC axis
of R0 now ascending, with rows/columns reversed to match. `Map2D3D.h` is unchanged. New U
TC-LUT-01…-05 (`test_luts.py`) read the tables from the headers and check every axis for ascending
order, every grid point, every interval/cell midpoint and the clamping; with the old tables 10 of
13 fail. TC-LIM-02/-03, TC-SOC-05 and TC-SOH-06 pass. Not changed by this fix: the table itself
gives 0 % at ≤ 3.40 V (cell data, not interpolation), and the R0 lookup is still fed by `BMS::soc`,
which is never written (BUG-22).

### BUG-03 – No cell voltage / temperature protection (fixed 2026-12-17, BMS-DEC-018)
- **Where:** `src/settings.h:89-102` defines `SAFETY_LIMIT_CHARGE 4.25`, `SAFETY_LIMIT_DISCHARGE 1.5`,
  `OPERATING_LIMIT_*`, `OPERATION_LIMIT_MAX_TEMP 60` – none of them is used anywhere.
  Only CMU plausibility (2.0 … 5.0 V, now 1.5 … 5.0 V, −40 … 80 °C) can trigger a fault.
- **Effect:** a cell at 4.30 V while charging, a cell at 2.5 V while driving or a module at
  65 °C causes no fault, no limit change and no contactor action. Charging only stops if the
  VCU/charger stops on its own. Current limits use only the *coldest* sensor
  (`battery_manager.cpp:278`), so a hot module never reduces the limit.
- **Evidence:** SIL TC-PROT-01, -02, -03.
- **Fix (2026-12-17, BMS-DEC-018):** debounced warnings (0x41C byte 6 bits 4-6) and a latched fault
  (DTC bit 7) for > 4.25 V and > 65 °C; under-voltage stays a warning; contactors stay closed (BMS-DEC-013).
- **Partly addressed on `sil/soc-soh` (BMS-DEC-012):** the sent limits now go to 0 A at the
  operating voltage limits (derating) and from 60 °C (hottest sensor). Still missing: warning/fault,
  debounce, contactor reaction; TC-PROT-01…-03 stay xfail for that part.

### BUG-04 – VCU communication loss has no reaction
- **Where:** `battery_manager.cpp:521-524` sets only `vcu_timeout = true`.
- **Effect:** the last contactor command stays active. If the VCU crashes while HV is on, the
  contactors remain closed indefinitely; the BMS keeps balancing based on a stale vehicle state.
- **Evidence:** SIL TC-FLT-01 (VCU silent 4 s → contactors still CLOSED).
- **Owner decision 2026-12-16 (BMS-DEC-013):** the contactors keep their state on VCU loss; the
  BMS only flags the timeout. TC-FLT-01 now checks that. Remaining finding: balancing keeps using
  the last vehicle state.

### BUG-05 – BMS FAULT does not open the contactors
**Closed 2026-12-16: not a bug, required behaviour (BMS-DEC-013, BMS-REQ-016).** Opening while driving destroys the motor; only the VCU opens.
- **Owner policy (#127, 2026-12-16):** 50-A discharge / 0-A charge limp home and no blanket hard-open reaction are intended (BMS-DEC-009/-013). Limit enforcement relies on the VCU; individual fault/recovery rules remain open (BUG-18).
- **Where:** `battery_manager.cpp:186-199` "Stay in fault until power cycle; keep contactors as-is";
  limp-home values `:177-178`.
- **Effect:** with all CMUs lost (no cell data at all) the contactors stay closed and the BMS
  even reports 50 A permitted discharge. Same for a shunt fault (no current measurement).
- **Evidence:** SIL TC-FLT-02 (xfail), TC-FLT-03 (characterisation: 50 A / 0 A in FAULT).
- **Open question:** which faults must open the contactors (immediately / when current is low /
  after a timeout)?
- **Owner decision 2026-12-16 (Q-10, BMS-DEC-012):** limp home stays as in `BMS Calculation.md`:
  in FAULT the discharge limit is at least 50 A, also without cell data; charge 0 A. Only the
  contactor part of this bug remains.

---

## High

### BUG-38 – Contactor telemetry overlaps OpenInverter SDO (issue #124)
- **Added:** 2026-12-16; this entry is separate from the historical 2026-11-09 review above.
- **Where:** `src/settings.h`, `BMS::send_contactor_telemetry_message()`; OpenInverter `libopeninv/src/cansdo.cpp` routes `0x600 + nodeId` to `ProcessSDO`.
- **Reproduction:** TC-CAN-08 failed on the original sender because actual BMS frames used `0x601`, inside the SDO request range (2026-12-16). Successful parameter writes from this payload have not been established.
- **Fix:** Move the telemetry identifier as specified in `CAN_Message_Packing.md` / BMS-DEC-007; preserve the 8-byte payload and 100-ms cycle, with no legacy duplicate. Add the previously missing diagnostic frame to the Zombie-Slave DBC and its esp32VCU copy. Preserve Zombie-Slave's SDO filters; no supplementary telemetry parser exists there.
- **Evidence after fix (2026-12-16):** TC-CAN-08: 4 passed (OPEN, CLOSED, loaded, supply loss); Teensy 4.1 PlatformIO build passed. Both DBCs loaded with cantools in strict mode; five reference payloads decoded and re-encoded correctly, and all pre-existing message definitions stayed unchanged.
- **Status:** fixed, owner reviewed and approved 2026-12-16. No hardware evidence or deployment; overall SIL result is recorded in TESTPLAN.md separately.

### BUG-06 – Opening decisions with frozen/unknown current (fixed 2026-12-18, BMS-DEC-019)
- **Owner policy update (2026-12-16):** Waiting above the current gate is intended; no forced-opening timeout is wanted (#127/BMS-REQ-008). The remaining issue is current validity / what to do when current is unavailable. Historical tests expecting forced opening need revised oracles.
- **Where:** `contactor_manager.cpp:185` `if (canOpenPositiveContactor())`, `:545-548`
  uses `param::current`, which freezes at the last value when the shunt faults (`current.h`
  only writes it on a valid frame).
- **Effect:** (a) a charger or inverter that does not stop keeps the contactors closed although
  the VCU asks to open; (b) after a shunt fault at 100 A the stored current stays 100 A and the
  contactors can never open in the normal path — only a new fault does.
- **Evidence:** SIL TC-CON-04, TC-FLT-04.
- **Status 2026-12-17:** effect (a) is required behaviour (BMS-DEC-013); TC-CON-04 now checks it and
  passes. Remaining: (b) treat a stale current as invalid and decide the opening on a shunt fault
  (TC-FLT-04). **Closed 2026-12-18 (BMS-DEC-019):** the gate uses the live current also during a
  shunt FAULT (overcurrent, temperature, TC-FLT-04c) and again after the shunt recovers (TC-FLT-04b);
  without a live current the BMS never opens by owner decision (by design, TC-FLT-04).

### BUG-07 – SOC starts at 0 % and the OCV correction stops at 20 %
**Fixed on branch `sil/soc-soh` (2026-12-16, not yet on `master`).** Regions decided by `soc_ocv`; outside the low region `b`
is corrected when OCV and count differ by > 5 % (until < 0.5 %). TC-SOC-01 (S, 60 % within 3 min),
TC-SOC-08/-09 pass; TC-SOC-12 checks that a 3 % deviation is left alone.
- **Where:** `persistent_data_storage.h:16` (`b_as = 0`), `coulomb_counting.cpp:77` (SOC from
  q, b, C), `:218` low-region update only when `soc_cc <= 0.2`.
- **What:** with an empty or invalid EEPROM (first start, new version `kVersion`, slot CRC
  error) `soc_cc = (q − 0) / C = 0`. The OCV correction runs only while `soc_cc ≤ 20 %`, so
  it raises SOC to just above 20 % and stops.
- **Evidence:** SIL TC-SOC-01: true SOC 60 %, `soc_ocv` = 59.6 %, `soc_cc` stays at 21.0 %
  (0x41D reports 20.99 %) for 300 s.
- **Same root cause, more cases (U TC-SOC-08/-09, 2026-12-16):** the gate is `soc_cc ≤ 20 %`, i.e.
  the *estimate*, not the OCV. An estimate that is too high is never corrected:
  - true 10 %, estimate 30 %, 120 s rest → soc_cc stays 30 % (soc_ocv 10 %). The BMS reports 30 %
    until the pack is empty; with BUG-03 (no cell undervoltage protection) this is the dangerous
    direction.
  - true 60 %, estimate 70 %, 10 min rest → soc_cc stays 70.0 % (soc_ocv 60.0 %). In the middle
    and high region the OCV is only used for capacity learning, never for the SOC.
  - an under-estimate inside the low region is corrected (U TC-SOC-07: 19 % → 15.4 % in 60 s).
- **Fix:** initialise SOC from OCV after rest when no valid persistent data exists, and gate the
  correction on the OCV (`soc_ocv`) instead of `soc_cc`; correct `b` whenever a valid OCV and the
  estimate disagree by more than X % (flat OCV region: larger X or lower gain). Q-17.

### BUG-08 – Sign conventions (closed 2026-12-18)
- **Where:** `current.h:191` flips the IVT-S sign so that *charge is positive*; 0x41A
  (`battery_manager.cpp:534`) and 0x41B power use this value. `CAN_Message_Packing.md` states
  "positive for discharge". `update_energy_metrics()` (`:241-269`) uses the same sign, so
  "time remaining" is time-to-full while discharging and vice versa.
- **Evidence:** SIL TC-CAN-04 (30 kW discharge → −48.7 A on CAN), TC-HMI-02 (driving at 30 kW
  → energy/hour −23.5 kWh, time 4445 s computed as time-to-full).
- **Closed 2026-12-18 (BMS-DEC-020):** charge positive (SAE J1939 SPN 5920) as in the code; CAN
  documentation and DBC follow; the HMI remaining time is now time to empty while discharging.

### BUG-09 – HV monitor latches FAULT during start-up (fixed 2026-12-17)
- **Where:** `src/bms/hv_monitor.h:48-52`. As soon as the shunt is OPERATING (first *current*
  frame) and `u_input_hvbox < 10 V`, the monitor enters FAULT – latched.
- **Effect:** (a) if the first I frame arrives before the first U1 frame (both cyclic, 10/20 ms),
  U1 is still 0 V → FAULT; (b) if the negative contactor is open at start-up, U1 is 0 V → FAULT.
  The HV monitor FAULT does not set a BMS DTC, but with precharge strategy VOLTAGE_MATCH every
  later close attempt ends in `DTC_COM_VOLTAGE_MONITOR_INVALID` → contactor FAULT.
  `param::hv_monitor_state` is also not updated in the shunt-fault branch (`:41-45`).
- **Evidence:** SIL TC-FLT-08 (frame order), TC-FLT-09 (consequence with VOLTAGE_MATCH).
- **Fix (2026-12-17):** U1 < 10 V only makes the HV monitor invalid (INIT) and recovers; FAULT only
  on a shunt fault. The contactor manager supervises the negative contactor only under HV demand: an
  open negative without demand is no fault; on a close request it waits up to 1 s
  (`CONTACTOR_NEGATIVE_WAIT_MS`) without precharging, then FAULT `DTC_COM_NEGATIVE_CONTACTOR_FAULT`.

### BUG-10 – CRC not checked for module 4 (and every ID missing in the table) (fixed 2026-12-18: 0x1x4 entries added, computed, not confirmed on a real CMU)
- **Where:** `CRC8BMW/crc8bmw_i3.h` (no entries 0x1x4), `crc8_sae_fast.h` `check_crc8_lookup_fast`:
  "ID is NOT found → skip CRC and return true".
- **Effect:** with an 8-module pack or a CMU re-addressed to ID 4, corrupt frames are accepted
  as valid cell data.
- **Note:** the xorout table is affine in the ID bits (checked for all 61 entries), so the
  missing values can be computed: 0x104 = 0x23, 0x124 = 0x1F, 0x134 = 0x01, 0x144 = 0x5B,
  0x154 = 0x45, 0x164 = 0x67, 0x174 = 0x79 (`xil/teensy_bms/protocol.py: i3_xorout()`).
- **Evidence:** SIL TC-PROT-08.

### BUG-11 – A CMU sending only corrupt frames never times out (fixed 2026-12-18: `lastUpdate` after the CRC check)
- **Where:** `module.cpp:62` `lastUpdate = millis();` before `:64` `if (!check_crc(msg)) return;`.
- **Effect:** the module stays OPERATING with frozen cell values; only the CRC counter grows
  (deliberately not a fault, commit 92d4573). Stale voltages are used for protection and SOC.
- **Evidence:** SIL TC-PROT-07.
- **Fix:** refresh `lastUpdate` only after a valid frame (per frame type ideally).

### BUG-12 – Sentinel values on CAN when no module is OPERATING (fixed 2026-12-18: raw 0, casts saturate; owner decision)
- **Where:** `pack.cpp:264-335` return 10.0 V / 0.0 V / 1000 °C / −50 °C when no module is
  OPERATING; `battery_manager.cpp:539-549` casts them to `uint8_t` (out of range → undefined,
  on ARM/x86 wrapped).
- **Evidence:** SIL TC-CAN-05: VCU receives cell min 4.88 V, cell max 0.00 V, temp min −24 °C,
  **temp max 206 °C**. Real log `test/cc/…` shows "Lowest Cell: 10.000V" in this state.
  Also: pack voltage silently drops by one module when a module faults (sum of OPERATING
  modules only).
- **Fix:** send a defined "invalid" value or 0 with a validity flag; saturate all casts.

### BUG-37 – SOC jumps after a BMS-only reset
- **Where:** `battery_manager.cpp:687-700` (`store_persistent_and_reset_q_as` rebases with a
  software offset in `Shunt_IVTS::resetAs()`), `current.h:285` uses the absolute IVT-S counter.
- **What:** after a store, the persistent `b_as` is relative to the shunt counter at that time.
  The offset lives only in RAM. If the Teensy resets (watchdog, USB, brown-out) while the
  IVT-S keeps its counter, `q` restarts at the absolute counter and SOC jumps by
  (counter at last store) / C.
- **Evidence:** SIL TC-SOC-04: 6000 As counted before the store → SOC 50.0 % → 47.7 % after reboot.
- **Open question:** is the shunt always powered together with the Teensy? Otherwise store
  the shunt counter itself (or reset the IVT-S counter by command).
- **Fixed 2026-12-19 (owner: solution B):** the first As counter value after the BMS start is the
  zero point (`current.h`). A reset restarts at the last stored SOC; charge counted since the last
  store is not recovered (TC-SOC-04b).

### BUG-40 – Capacity learning cannot correct an over-estimated capacity
**Fixed on branch `sil/soc-soh` (2026-12-16, not yet on `master`).** High anchor gated on `soc_ocv ≥ 80 %`; TC-SOH-04 passes.
- **Where:** `coulomb_counting.cpp:254` – the high anchor is taken only when `soc_cc ≥ 80 %`.
- **What:** `soc_cc = (q − b) / C`. If the stored capacity C is larger than the real one, `soc_cc`
  stays low at full charge and never reaches 80 %. Example: C = rated (`CoulombCounting::C_as_`
  default, or a value learned on a fresh pack), pack aged to 70 %: a full cycle 10 % → 100 % ends at
  soc_cc = 0.10 + 0.90 × 0.70 = 73 %, no capacity update, SOH stays 1.00. In general learning stops
  once C_est > 1.29 × C_true for a 10 % → 100 % cycle, and earlier for partial cycles
  (15 % → 90 %: C_est > 1.15 × C_true).
- **Effect:** SOH and remaining energy too high; low-SOC warning too late.
- **Evidence:** U TC-SOH-04 (xfail): SOH 1.000 after the cycle, soc_ocv 100 %, soc_cc 73 %.
- **Fix:** gate the high anchor on the OCV (`soc_ocv ≥ 80 %` with valid OCV), like the low anchor
  (BUG-07). Q-17.

---

### BUG-42 – Re-close without precharge after a coil supply loss
- **Where:** `contactor_manager.cpp` (fault while CLOSED keeps the coils on, BMS-DEC-013).
- **What:** the contactors are closed and the coil supply (pin 6) drops: both contactors open
  physically. The manager reports NO_POWER and POSITIVE_FAULT, the BMS goes to FAULT, but the coil
  outputs stay on and the state stays CLOSED (0x41C byte 4). When the supply returns, precharge and
  positive contactor close at the same moment, without a precharge sequence, onto a DC link that may
  have discharged.
- **Evidence:** SIL 2026-12-17 (found while checking #125): CLOSED, supply off 1 s → pre=0 pos=0,
  manager DTC 0x09, BMS FAULT, 0x41C state 4 / DTC 0x08; supply back → pre=1 pos=1 within 20 ms.
  TC-CON-19 (xfail).
- **Status:** accepted, not fixed in the BMS (owner, Q-37/Q-38, 2026-12-17). The SDU sinks the coils
  in parallel and never releases them, so the re-close happens with or without the BMS driver. The coil
  plus side is lost alone only by fuse S1, wiring after S1 or a 12-V dip
  (`documentation/FMEA_contactor_dropout.md`). TC-CON-19 stays xfail to document the risk.

## Medium

### BUG-43 – SHUTDOWN stays latched while the BMS keeps power
- **Where:** `battery_manager.cpp` `update_state_machine()`: 0x437 byte 1 = 1 -> SHUTDOWN, left only by
  a power cycle.
- **What:** Zombie-Slave sends byte 1 = 1 for 1 s (FORCE_VCU_SHUTDOWN) and then drops `vcu_out`. The
  BMS loses power only if nothing else holds Kl.15v. With the ignition switched on in that second, or
  the TCU/FOCCCI trigger holding relay R1, the BMS stays on in SHUTDOWN. Zombie-Slave goes SLEEP ->
  STANDBY -> READY/CHARGE as usual and the contactors close, but the BMS sends charge 0 A and discharge
  50 A: no charging, no regen, limp-home power.
- **Evidence:** SIL 2026-12-17 (scratch run): byte 1 = 1 for 1 s, then 0, vehicle CHARGE, close request
  -> BMS state SHUTDOWN, charge 0 A, discharge 50 A, contactors CLOSED after 8 s.
- **Fix (2026-12-17, owner decision #127):** when byte 1 returns to 0 the BMS goes SHUTDOWN -> INIT
  (normal start attempt). TC-CON-22 passed. Related: #102 (latched faults).

### BUG-13 – Battery CAN reader too slow for 8 modules (fixed 2026-12-18: up to 32 frames per call)
- **Where:** `comms_bms.cpp:78` 2 ms task, `pack.cpp:178` reads **one** frame per call.
- **Numbers:** 7 frames per module per poll, all modules every 104 ms: 7 modules = 0.47 frames/ms,
  8 modules = 0.54 frames/ms, reader = 0.5 frames/ms.
- **Evidence:** SIL TC-CMU-04 (7 modules: no loss), TC-CMU-05 (8 modules: RX buffer of 256 full
  after ~8 s, then ~50 frames/s lost; data ~0.5 s old). Any scheduler jitter on the Teensy
  reduces the margin for 7 modules too.
- **Fix:** read all pending frames per call (`while (receive())`) as done for the shunt.

### BUG-14 – Console command `cs` latches a shunt fault
- **Where:** `serial_console.cpp:787` → `current.h:378-581` blocks with `delay()` and busy waits
  (STORE up to ~1 s); the wait loop (`:434`) consumes and discards shunt result frames; the
  shunt itself is in STOP mode during configuration.
- **Effect:** after configuration `checkTimeout()` sees > 100 ms without a current frame →
  `SHUNT_DTC_TIMED_OUT` → shunt FAULT → BMS FAULT (latched). The scheduler (contactor
  supervision, CMU polling, VCU messages) is frozen meanwhile.
- **Evidence:** SIL TC-FLT-10 (IVT-S model with 5 ms command and 800 ms STORE answer delay).
- **Fix:** allow only with HV off and handle as a state ("configuring"), or reset the shunt
  timeout afterwards; non-blocking implementation.
- **Fixed 2026-12-19 (owner: solution B):** `cs` is refused unless the contactors are OPEN/INIT/FAULT;
  afterwards the shunt and CMU frame timeouts are restarted and `scheduler.startNow()` prevents the
  catch-up burst of missed tasks (it overflowed the battery CAN TX buffer → `DTC_PACK_CAN_SEND_ERROR`
  → pack FAULT). The call still blocks 1–2 s (no non-blocking rewrite).

### BUG-15 – Feedback bypass maps output LOW to CLOSED
- **Where:** `contactor.cpp:218` `digitalRead(_outputPin) == CONTACTOR_CLOSED_STATE ? CLOSED : OPEN`.
  `CONTACTOR_CLOSED_STATE` (LOW) describes the *feedback input*; the output is HIGH when closed.
- **Effect:** enabling the bypass reports an open contactor as CLOSED and vice versa.
  Currently not reachable: no console command calls `setFeedbackDisabled()` (the comment in
  `settings.h:65` mentions command `P`, which only prints).

### BUG-16 – Contactor manager DTC overwritten
- **Where:** `contactor_manager.cpp:235` `_dtc = dtc;`, called for every active cause in every cycle.
- **Effect:** only the last cause is visible (e.g. supply lost **and** negative open → only NEG_FAULT).
- **Evidence:** SIL TC-CON-15.

### BUG-17 – Timed precharge voltage-check limitations
- **Owner policy update (2026-12-16):** Keeping precharge closed during normal HV operation and retaining both selectable strategies are intended (#127/BMS-DEC-006). Timed-precharge limitations still need review, not an automatic switch of strategy.
- **Where:** `contactor_manager.cpp:240-248` (`TIMED_DELAY` is the default strategy).
- **Effect:** with a DC-link short or a defective precharge resistor the positive contactor
  closes after 2 s onto the full voltage difference (TC-CON-12). VOLTAGE_MATCH detects it
  (TC-CON-13). The precharge relay stays closed during the whole CLOSED state and for 2 s
  after the positive opened (TC-CON-16): any current after opening the positive flows through
  the resistor.
- **Open question:** shall the precharge relay open after the positive closed? Is TIMED_DELAY
  still wanted as default?

### BUG-18 – Faults are latched until power cycle
- **Where:** module (`module.cpp:190-208`), pack (`pack.cpp:233-237`), shunt, contactor manager,
  HV monitor, BMS (`battery_manager.cpp:197-199`).
- **Effect:** short events (one implausible CMU frame, the negative contactor not yet closed at
  boot – TC-CON-09, a feedback glitch) block the vehicle until the BMS is power cycled. There
  is no reset command, and no DTC history.
- **Evidence:** SIL TC-CON-09 (characterisation), TC-CON-10 (xfail).
- **Update 2026-12-16 (PR #83, #78):** the shunt now leaves FAULT when every status is clear,
  |I| ≤ peak, T ≤ max and data are live (`current.h` `maybeRecoverFromFault_`), and clears all its
  DTCs. The coulomb counter follows (WIP commit: FAULT → INIT → OPERATING). The BMS state itself
  stays FAULT, and the new state SHUTDOWN (VCU `ready_to_shutdown`) is also latched until reset.
- **Status (2026-12-17):** by design. Owner decision BMS-DEC-017: no recovery after a fault without a
  restart. TC-CON-10 now checks the separate rule that an open negative contactor without HV demand
  is no fault (BUG-09).

### BUG-20 – Vehicle state not range checked
- **Where:** `battery_manager.cpp:497-498`.
- **Evidence:** SIL TC-VCU-03 (byte 0 = 200 → state −56 taken over).
- **Practical relevance (2026-11-10):** the Zombie-Slave DBC (`Modellfan/Zombie-Slave`,
  `documentation/ZombieSlave_teensybms_dcdc_mvcu.dbc`, 0x437 `LVDU_VehicleState`) defines value
  10 = `FORCE_VCU_SHUTDOWN`, which the BMS enum does not know (ends at 9 `LIMP_HOME`).

### BUG-22 – `BMS::soc` is never written
- **Where:** declared `battery_manager.h:122`, read in `:253` (remaining energy) and `:297`
  (resistance lookup), never assigned. As a static object it is 0.
- **Evidence:** SIL TC-HMI-01: 0x41E remaining energy = 0 Wh at 50 % SOC.

**Fixed on branch `sil/soc-soh` (2026-12-16, not yet on `master`).** `BMS::soc` = coulomb counting SOC in % (`update_soc_coulomb_counting()`);
TC-HMI-01 passes. The R0 lookup now gets the real SOC (its value is still unused).

### BUG-41 – Shunt restart while the BMS runs
**Fixed on branch `sil/soc-soh` (2026-12-16, not yet on `master`).**
- **Where:** `current.h` As frame: `_as_As = as_abs − _as_offset_As` with the IVT-S absolute
  counter; `coulomb_counting.cpp` FAULT → INIT recovery (WIP commit); `battery_manager.cpp`
  snapshot on every shunt fault edge.
- **What:** after an IVT-S restart its counter starts at 0 again. The software counter took over
  the jump, so `soc_cc` jumped (to 0 or 100 %) and the low anchor's counter value became wrong
  for the next capacity update. Every new shunt fault edge stored to the EEPROM (wear when the
  fault comes and goes).
- **Fix:** an As change larger than 1000 A × Δt + 10 As between two frames is treated as a
  discontinuity: the software counter continues from its last value and `param::as_rebase_count`
  is incremented; the coulomb counter then drops its low anchor. The EEPROM snapshot on a shunt
  fault edge (WIP commit) is removed (owner decision 2026-12-16): detection works in RAM, the data
  are stored at shutdown as before. Charge that flowed while the shunt was down is lost (corrected by the OCV
  correction after the next rest).
- **Evidence:** SIL TC-SOC-13 (shunt restart at 15 % SOC: SOC change < 0.5 %, one rebase, anchor
  dropped or fresh).

### BUG-28 – Watchdog disabled by owner policy; blocking risks remain
- **Owner policy update (2026-12-16):** Disabled watchdog is confirmed policy (#127/BMS-REQ-024), because resetting drops coils under load. Do not enable it as a bug fix. Blocking-loop risks remain; no hardware fix or alternative monitor has been verified.
- **Where:** `main.cpp:89-95,109` commented out. A hanging loop (e.g. BUG-14) is not detected
  and the coils stay in their last state.

### BUG-33 – Only the current frame is supervised for timeout
- **Where:** `current.h:345-357`, `_last_valid_ms` only set for ID_I (`:193`).
- **Effect:** if U1/U2/T/As frames stop, stale values are used (voltage match for precharge,
  SOC via As counter, temperature).
- **Evidence:** SIL TC-FLT-07 (U2 silent 1 s → no fault).

---

## Low / info

- **BUG-19** `current.h:634`: `_cur_avg_A = alpha * _cur_A + (1 - alpha) * _last_cur_A` uses the
  previous *raw* value instead of the previous average – the "≈1 s EMA" is almost the raw
  current.
- **BUG-21** 0x41D/0x41E are sent in `Task100Ms` (10 Hz); the CAN documentation says 1 Hz
  (SIL TC-CAN-02). Decide which is right.
- **BUG-23** Capacity defaults: `PersistentData::C_as = 0.8 × 94 Ah` (`persistent_data_storage.h:17`),
  `param::C_as = 0.5 ×` (`coulomb_counting.cpp:9`), `CoulombCounting::C_as_ = 1.0 ×`
  (`coulomb_counting.h:64`). ECC constants differ from `Enhanced_Coulomb_Counting.md`:
  `b_frac` 1.5 vs 0.10, `b_step_max_frac` 0.01 vs 0.001, SOH clamp 1.5 vs 2.0, missing
  re-clamp of `b` after a capacity update.
- **BUG-24** **Fixed on branch `sil/soc-soh` (2026-12-16, not yet on `master`).** The low anchor is cleared after each capacity update, α = 0.25.
  Original finding: `coulomb_counting.cpp:248-270`: the capacity update runs every second while in the
  high region with the same anchor; with α = 0.1 it converges to one single measurement in
  ~30 s. Probably intended once per cycle. U TC-SOH-03: after one cycle C rises by
  0.3–0.5 % of rated per second during the high rest (0.800 → 0.826 in 8 s) and ends at the single
  measurement.
- **BUG-25** `module.cpp:281` checks `moduleVoltage != -50` but it is initialised to 0 – the
  total-voltage frame is never required before OPERATING.
- **BUG-26** `pack.cpp:208` `numModulesOperating == PACK_WAIT_FOR_NUM_MODULES`: works only
  because the count rises by one per call; use `>=`.
- **BUG-27** `contactor.cpp` OPEN/CLOSED states react to a single sample of the feedback input
  (no debounce); same for the negative contactor and supply inputs in `contactor_manager.cpp`.
- **BUG-29** `main.cpp:47` `pinMode(LED_BUILTIN, OUTPUT)` only under `DEBUG`; the blink task
  writes the pin anyway.
- **BUG-30** `Map2D3D.h:105-216` `0 <= i < S` is always true in C++.
- **BUG-31** `can_packer.cpp:52` `static_cast<uint64_t>(negative float)` is undefined; `pack()`
  ORs into the message, so callers must clear it first.
- **BUG-32** `current.h:199` faults at |I| > 409 A in both directions; the charge peak limit is
  270 A.
- **BUG-34** Dead code / stubs: `estimate_internal_resistance_online()` never called,
  `select_internal_resistance_used`, `calculate_rms_ema`, `calculate_dynamic_voltage_limit`,
  `select_current_limit`, `select_limp_home`, `rate_limit_current`, `Task10Ms`, monitor tasks,
  `print_debug`, `update_system_load`. `common_definition.h` (second `VERSION` 1.0) is not
  included anywhere. Several members are unused (`cell_available`, `open_circuite_voltage`,
  `energy_initial_Wh` only persisted).
- **BUG-35** `documentation/Code_Reference.md` describes the old ISA i-Pace shunt
  (`Shunt_ISA_iPace::update()`, 5 ms task, `getAmpereSeconds()`), functions that no longer
  exist (`update_soc_ocv_lut`, `correct_soc`) and misses ECC, HV monitor, persistence fields.
  `bms-functional-spec.md` belongs to another project (two BMW PHEV packs, pico-mcp2515).
- **BUG-36** `current.h:585-592` reads results little-endian; a factory-new IVT-S sends big-endian
  until `cs` was run once. There is no check, so a replaced shunt gives plausible-looking
  wrong values.

## Notes on test coverage

- Contactor behaviour that **works as intended** is covered by passing tests (TC-CON-01/-02/-03/
  -05/-06/-07/-08/-11/-13/-17), as are CMU communication, CRC of polls, persistence ring buffer,
  coulomb counting while driving, balancing start/stop and the debounced shunt status
  (uncommitted change in `current.h`, TC-FLT-06).
- Not reachable in SIL: real CAN timing/bus errors, EEPROM wear, flash timing, Teensy-specific
  start-up times (modelled as a 300 ms boot delay), electrical behaviour of the real contactors.

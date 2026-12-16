# Bug report – TeensyVCU BMS firmware

Review of `src/` at commit `78eabb9` **plus the uncommitted working-copy changes** in
`battery_manager.*`, `coulomb_counting.cpp` and `current.h` (state of 2026-11-09).
Every finding was checked against the code. Most were then reproduced on the new SIL
bench (`xil/`), which runs the unchanged firmware on the PC against simulated
CMUs, shunt, VCU and HV circuit.

**GitHub:** every finding is also an issue (#85–#121, labels `bug` + `severity:*`), created 2026-11-09.

**Evidence column**
- `SIL TC-…` – reproduced by an automated test in `xil/teensy_bms/tests/`. Tests that show a
  bug are marked `xfail(strict=True)`: they describe the *required* behaviour, fail today and
  will turn red (XPASS) once the bug is fixed, so the marker must then be removed.
- `review` – found by code reading only (not reachable through external interfaces, or a
  design question).

Nothing has been verified on real hardware. Nothing in `src/` was changed.

## Overview

| ID | Severity | Topic | Evidence | Issue |
|---|---|---|---|---|
| BUG-01 | critical | Current limits sent to the VCU are always 0 A in normal operation | SIL TC-LIM-01 | [#85](https://github.com/Modellfan/TeensyVCU/issues/85) |
| BUG-02 | critical | All lookup tables use descending axes; the interpolation needs ascending axes | SIL TC-LIM-02/-03, TC-SOC-05 | [#86](https://github.com/Modellfan/TeensyVCU/issues/86) |
| BUG-03 | critical | No cell over-/under-voltage or over-temperature protection | SIL TC-PROT-01/-02/-03 | [#87](https://github.com/Modellfan/TeensyVCU/issues/87) |
| BUG-04 | critical | VCU communication loss has no reaction | SIL TC-FLT-01 | [#88](https://github.com/Modellfan/TeensyVCU/issues/88) |
| BUG-05 | critical | BMS FAULT does not open the contactors, limp-home allows 50 A without cell data | SIL TC-FLT-02/-03 | [#89](https://github.com/Modellfan/TeensyVCU/issues/89) |
| BUG-06 | high | Contactors can stay closed forever while current > 2 A (no timeout, frozen current after shunt fault) | SIL TC-CON-04, TC-FLT-04 | [#90](https://github.com/Modellfan/TeensyVCU/issues/90) |
| BUG-07 | high | After a fresh start SOC is 0 % and the OCV correction stops at 20 % | SIL TC-SOC-01 | [#91](https://github.com/Modellfan/TeensyVCU/issues/91) |
| BUG-08 | high | Current/power sign on CAN contradicts the CAN documentation; HMI energy sign and time are swapped | SIL TC-CAN-04, TC-HMI-02 | [#92](https://github.com/Modellfan/TeensyVCU/issues/92) |
| BUG-09 | high | HV monitor latches FAULT on start-up frame order / open negative contactor | SIL TC-FLT-08/-09 | [#93](https://github.com/Modellfan/TeensyVCU/issues/93) |
| BUG-10 | high | CMU frames of IDs missing in the CRC table (module 4) are accepted without CRC | SIL TC-PROT-08 | [#94](https://github.com/Modellfan/TeensyVCU/issues/94) |
| BUG-11 | high | A CMU sending only corrupt frames never times out | SIL TC-PROT-07 | [#95](https://github.com/Modellfan/TeensyVCU/issues/95) |
| BUG-12 | high | Sentinel values are sent on CAN when no module is OPERATING (e.g. 206 °C max temp) | SIL TC-CAN-05 | [#96](https://github.com/Modellfan/TeensyVCU/issues/96) |
| BUG-13 | medium | Battery CAN reader takes 1 frame / 2 ms: overflows with 8 modules, marginal with 7 | SIL TC-CMU-05 | [#97](https://github.com/Modellfan/TeensyVCU/issues/97) |
| BUG-14 | medium | Console command `cs` blocks the main loop and latches a shunt timeout fault | SIL TC-FLT-10 | [#98](https://github.com/Modellfan/TeensyVCU/issues/98) |
| BUG-15 | medium | `Contactor::setFeedbackDisabled(true)` maps output LOW to CLOSED | review | [#99](https://github.com/Modellfan/TeensyVCU/issues/99) |
| BUG-16 | medium | Contactor manager DTC is overwritten instead of accumulated | SIL TC-CON-15 | [#100](https://github.com/Modellfan/TeensyVCU/issues/100) |
| BUG-17 | medium | Timed precharge closes the positive contactor without checking the DC-link voltage; precharge relay stays closed | SIL TC-CON-12/-16 | [#101](https://github.com/Modellfan/TeensyVCU/issues/101) |
| BUG-18 | medium | All faults are latched until power cycle, no recovery or reset path | SIL TC-CON-09/-10 | [#102](https://github.com/Modellfan/TeensyVCU/issues/102) |
| BUG-19 | low | Shunt "1 s average" filter is not an average | review | [#103](https://github.com/Modellfan/TeensyVCU/issues/103) |
| BUG-20 | medium | Vehicle state from the VCU is not range checked | SIL TC-VCU-03 | [#104](https://github.com/Modellfan/TeensyVCU/issues/104) |
| BUG-21 | low | 0x41D / 0x41E sent at 10 Hz, documented as 1 Hz | SIL TC-CAN-02 | [#105](https://github.com/Modellfan/TeensyVCU/issues/105) |
| BUG-22 | medium | `BMS::soc` is never written: remaining energy is always 0 Wh | SIL TC-HMI-01 | [#106](https://github.com/Modellfan/TeensyVCU/issues/106) |
| BUG-23 | low | Inconsistent capacity defaults; ECC constants differ from the documented algorithm | review | [#107](https://github.com/Modellfan/TeensyVCU/issues/107) |
| BUG-24 | low | Capacity learning repeats every second with the same anchor | review | [#108](https://github.com/Modellfan/TeensyVCU/issues/108) |
| BUG-25 | low | Module "data populated" check of the total voltage is always true | review | [#109](https://github.com/Modellfan/TeensyVCU/issues/109) |
| BUG-26 | low | Pack waits for exactly 7 operating modules (`==` instead of `>=`) | review, SIL TC-SYS-02 | [#110](https://github.com/Modellfan/TeensyVCU/issues/110) |
| BUG-27 | low | Contactor feedback inputs are not debounced in CLOSED/OPEN | review | [#111](https://github.com/Modellfan/TeensyVCU/issues/111) |
| BUG-28 | medium | Watchdog disabled | review | [#112](https://github.com/Modellfan/TeensyVCU/issues/112) |
| BUG-29 | low | LED pin only configured with `DEBUG` | review | [#113](https://github.com/Modellfan/TeensyVCU/issues/113) |
| BUG-30 | low | `Map2D/Map3D::get*()` range checks are always true (`0 <= i < S`) | review | [#114](https://github.com/Modellfan/TeensyVCU/issues/114) |
| BUG-31 | low | `pack()` in `can_packer.cpp` is undefined for negative values | review | [#115](https://github.com/Modellfan/TeensyVCU/issues/115) |
| BUG-32 | low | Overcurrent limit is symmetric 409 A, charge peak is 270 A | review | [#116](https://github.com/Modellfan/TeensyVCU/issues/116) |
| BUG-33 | medium | Only the current frame is supervised for timeout; U1/U2/T/As can go stale | SIL TC-FLT-07 | [#117](https://github.com/Modellfan/TeensyVCU/issues/117) |
| BUG-34 | info | Several functions are empty stubs or dead code | review | [#118](https://github.com/Modellfan/TeensyVCU/issues/118) |
| BUG-35 | low | Code_Reference.md and other documentation are outdated | review | [#119](https://github.com/Modellfan/TeensyVCU/issues/119) |
| BUG-36 | low | Shunt result byte order relies on a manual `cs` configuration | review | [#120](https://github.com/Modellfan/TeensyVCU/issues/120) |
| BUG-37 | high | SOC jumps after a BMS-only reset (shunt As counter not rebased) | SIL TC-SOC-04 | [#121](https://github.com/Modellfan/TeensyVCU/issues/121) |
| BUG-38 | high | Contactor telemetry overlaps OpenInverter SDO node 1; fixed, owner approved 2026-12-16 | SIL TC-CAN-08 (see dated entry below) | [#124](https://github.com/Modellfan/TeensyVCU/issues/124) |
| BUG-39 | critical | CMU loss silently lowers reported pack voltage; U1 source/comparison prepared for review, vehicle cause still open | code inspection, target build; no new SIL | [#122](https://github.com/Modellfan/TeensyVCU/issues/122) |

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
- **Evidence:** SIL TC-LIM-02 (5 points), TC-LIM-03, TC-SOC-05 (4 points).
- **Fix:** sort the axes ascending (reverse rows/columns), or make `Map2D/Map3D` direction
  aware. Add a host unit test per table.

### BUG-03 – No cell voltage / temperature protection
- **Where:** `src/settings.h:89-102` defines `SAFETY_LIMIT_CHARGE 4.25`, `SAFETY_LIMIT_DISCHARGE 1.5`,
  `OPERATING_LIMIT_*`, `OPERATION_LIMIT_MAX_TEMP 60` – none of them is used anywhere.
  Only CMU plausibility (2.0 … 5.0 V, −40 … 80 °C) can trigger a fault.
- **Effect:** a cell at 4.30 V while charging, a cell at 2.5 V while driving or a module at
  65 °C causes no fault, no limit change and no contactor action. Charging only stops if the
  VCU/charger stops on its own. Current limits use only the *coldest* sensor
  (`battery_manager.cpp:278`), so a hot module never reduces the limit.
- **Evidence:** SIL TC-PROT-01, -02, -03.
- **Fix:** add warning/fault thresholds with debounce for cell V and T, reduce the limits to 0
  (with warning on CAN), and open the contactors at the safety limits (see BUG-05).

### BUG-04 – VCU communication loss has no reaction
- **Where:** `battery_manager.cpp:521-524` sets only `vcu_timeout = true`.
- **Effect:** the last contactor command stays active. If the VCU crashes while HV is on, the
  contactors remain closed indefinitely; the BMS keeps balancing based on a stale vehicle state.
- **Evidence:** SIL TC-FLT-01 (VCU silent 4 s → contactors still CLOSED).
- **Open question:** required reaction (open when current < limit? after which time?).

### BUG-05 – Fault-state limit enforcement and per-fault reactions
- **Owner policy update (2026-12-16):** The owner confirmed 50-A discharge / 0-A charge limp-home and no blanket hard-open reaction (#127/BMS-DEC-009). Those behaviours are intended; the historical effect below does not mean they should be removed. Missing limit enforcement and individual fault/recovery rules remain open.
- **Where:** `battery_manager.cpp:186-199` "Stay in fault until power cycle; keep contactors as-is";
  limp-home values `:177-178`.
- **Effect:** with all CMUs lost (no cell data at all) the contactors stay closed and the BMS
  even reports 50 A permitted discharge. Same for a shunt fault (no current measurement).
- **Evidence:** SIL TC-FLT-02 (xfail), TC-FLT-03 (characterisation: 50 A / 0 A in FAULT).
- **Open question:** which faults must open the contactors (immediately / when current is low /
  after a timeout), and is limp home wanted without cell data?

---

## High

### BUG-38 – Contactor telemetry overlaps OpenInverter SDO (issue #124)
- **Added:** 2026-12-16; this entry is separate from the historical 2026-11-09 review above.
- **Where:** `src/settings.h`, `BMS::send_contactor_telemetry_message()`; OpenInverter `libopeninv/src/cansdo.cpp` routes `0x600 + nodeId` to `ProcessSDO`.
- **Reproduction:** TC-CAN-08 failed on the original sender because actual BMS frames used `0x601`, inside the SDO request range (2026-12-16). Successful parameter writes from this payload have not been established.
- **Fix:** Move the telemetry identifier as specified in `CAN_Message_Packing.md` / BMS-DEC-007; preserve the 8-byte payload and 100-ms cycle, with no legacy duplicate. Add the previously missing diagnostic frame to the Zombie-Slave DBC and its esp32VCU copy. Preserve Zombie-Slave's SDO filters; no supplementary telemetry parser exists there.
- **Evidence after fix (2026-12-16):** TC-CAN-08: 4 passed (OPEN, CLOSED, loaded, supply loss); Teensy 4.1 PlatformIO build passed. Both DBCs loaded with cantools in strict mode; five reference payloads decoded and re-encoded correctly, and all pre-existing message definitions stayed unchanged.
- **Status:** fixed, owner reviewed and approved 2026-12-16. No hardware evidence or deployment; overall SIL result is recorded in TESTPLAN.md separately.

### BUG-06 – Opening decisions with frozen/unknown current
- **Owner policy update (2026-12-16):** Waiting above the current gate is intended; no forced-opening timeout is wanted (#127/BMS-REQ-008). The remaining issue is current validity / what to do when current is unavailable. Historical tests expecting forced opening need revised oracles.
- **Where:** `contactor_manager.cpp:185` `if (canOpenPositiveContactor())`, `:545-548`
  uses `param::current`, which freezes at the last value when the shunt faults (`current.h`
  only writes it on a valid frame).
- **Effect:** (a) a charger or inverter that does not stop keeps the contactors closed although
  the VCU asks to open; (b) after a shunt fault at 100 A the stored current stays 100 A and the
  contactors can never open in the normal path — only a new fault does.
- **Evidence:** SIL TC-CON-04, TC-FLT-04.
- **Fix:** timeout for "open requested but current high" (warning, then forced open or
  escalation), treat stale current as invalid, decide the safe action on shunt fault.

### BUG-07 – SOC starts at 0 % and the OCV correction stops at 20 %
- **Where:** `persistent_data_storage.h:16` (`b_as = 0`), `coulomb_counting.cpp:77` (SOC from
  q, b, C), `:218` low-region update only when `soc_cc <= 0.2`.
- **What:** with an empty or invalid EEPROM (first start, new version `kVersion`, slot CRC
  error) `soc_cc = (q − 0) / C = 0`. The OCV correction runs only while `soc_cc ≤ 20 %`, so
  it raises SOC to just above 20 % and stops.
- **Evidence:** SIL TC-SOC-01: true SOC 60 %, `soc_ocv` = 59.6 %, `soc_cc` stays at 21.0 %
  (0x41D reports 20.99 %) for 300 s.
- **Fix:** initialise SOC from OCV after rest when no valid persistent data exists (or when
  OCV and CC disagree by more than X % after a long rest).

### BUG-08 – Sign conventions
- **Where:** `current.h:191` flips the IVT-S sign so that *charge is positive*; 0x41A
  (`battery_manager.cpp:534`) and 0x41B power use this value. `CAN_Message_Packing.md` states
  "positive for discharge". `update_energy_metrics()` (`:241-269`) uses the same sign, so
  "time remaining" is time-to-full while discharging and vice versa.
- **Evidence:** SIL TC-CAN-04 (30 kW discharge → −48.7 A on CAN), TC-HMI-02 (driving at 30 kW
  → energy/hour −23.5 kWh, time 4445 s computed as time-to-full).
- **Fix:** decide one convention (open question), then align code, DBC and documentation.

### BUG-09 – HV monitor latches FAULT during start-up
- **Where:** `src/bms/hv_monitor.h:48-52`. As soon as the shunt is OPERATING (first *current*
  frame) and `u_input_hvbox < 10 V`, the monitor enters FAULT – latched.
- **Effect:** (a) if the first I frame arrives before the first U1 frame (both cyclic, 10/20 ms),
  U1 is still 0 V → FAULT; (b) if the negative contactor is open at start-up, U1 is 0 V → FAULT.
  The HV monitor FAULT does not set a BMS DTC, but with precharge strategy VOLTAGE_MATCH every
  later close attempt ends in `DTC_COM_VOLTAGE_MONITOR_INVALID` → contactor FAULT.
  `param::hv_monitor_state` is also not updated in the shunt-fault branch (`:41-45`).
- **Evidence:** SIL TC-FLT-08 (frame order), TC-FLT-09 (consequence with VOLTAGE_MATCH).
- **Fix:** require valid U1 frames before judging, debounce, do not latch.

### BUG-10 – CRC not checked for module 4 (and every ID missing in the table)
- **Where:** `CRC8BMW/crc8bmw_i3.h` (no entries 0x1x4), `crc8_sae_fast.h` `check_crc8_lookup_fast`:
  "ID is NOT found → skip CRC and return true".
- **Effect:** with an 8-module pack or a CMU re-addressed to ID 4, corrupt frames are accepted
  as valid cell data.
- **Note:** the xorout table is affine in the ID bits (checked for all 61 entries), so the
  missing values can be computed: 0x104 = 0x23, 0x124 = 0x1F, 0x134 = 0x01, 0x144 = 0x5B,
  0x154 = 0x45, 0x164 = 0x67, 0x174 = 0x79 (`xil/teensy_bms/protocol.py: i3_xorout()`).
- **Evidence:** SIL TC-PROT-08.

### BUG-11 – A CMU sending only corrupt frames never times out
- **Where:** `module.cpp:62` `lastUpdate = millis();` before `:64` `if (!check_crc(msg)) return;`.
- **Effect:** the module stays OPERATING with frozen cell values; only the CRC counter grows
  (deliberately not a fault, commit 92d4573). Stale voltages are used for protection and SOC.
- **Evidence:** SIL TC-PROT-07.
- **Fix:** refresh `lastUpdate` only after a valid frame (per frame type ideally).

### BUG-12 – Sentinel values on CAN when no module is OPERATING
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

---

## Medium

### BUG-13 – Battery CAN reader too slow for 8 modules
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
- **Open question:** which faults may heal automatically, which need a reset (VCU command?).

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
- **BUG-24** `coulomb_counting.cpp:248-270`: the capacity update runs every second while in the
  high region with the same anchor; with α = 0.1 it converges to one single measurement in
  ~30 s. Probably intended once per cycle.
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

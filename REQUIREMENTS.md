# Requirements – TeensyVCU BMS

This is the **target state** of the BMS firmware on the Teensy 4.1. Only requirements live here, no implementation tasks and no architecture reasoning (→ `DECISIONS.md`).

## Conventions
- Stable IDs `BMS-REQ-001` …; IDs are never reused.
- Status: `draft` (proposal), `approved` (confirmed by the owner), `implemented` (in code), `verified` (acceptance criterion demonstrably checked, evidence named).
- Every requirement describes **what**, not **how**. CAN bit layouts are in `documentation/CAN_Message_Packing.md`.
- At least one checkable acceptance criterion per requirement. Open assumptions are marked; questions refer to `OPEN_QUESTIONS.md` (`Q-…`), defects to `BUGS.md` (`BUG-…`).
- "SIL" evidence = automated test on the PC bench (`xil/teensy_bms/tests`, run 2026-11-09). SIL evidence alone never makes a hardware criterion `verified`.

**Source:** derived retroactively on 2026-11-09 from `src/` (commit 78eabb9 + uncommitted changes), `documentation/*.md` and the SIL findings. **All entries are `draft`** until the owner confirms them. Numbers taken from the code are marked "(code)" so that they can be confirmed or changed.

## System context
The Teensy 4.1 is the battery management system of an EV conversion with a BMW i3 battery (7 modules × 12 cells, 94 Ah Samsung SDI NMC, about 300 V nominal; Q-02). It
- polls the BMW i3 cell monitoring units (CMUs) on CAN 2 (`can2`, battery bus),
- reads an Isabellenhütte IVT-S current/voltage sensor on CAN 1 (`can1`, shunt bus),
- talks to the vehicle control unit (VCU, e.g. ZombieVerter; Q-04) on CAN 3 (`can3`, vehicle bus),
- drives the precharge and positive contactor coils and reads their auxiliary contacts; the negative contactor is switched outside the BMS and only read back (Q-03),
- stores learned values in EEPROM and offers a USB serial console.

```
        CAN1 500k             CAN2 500k                 CAN3 500k
IVT-S ───────────┐   BMW i3 CMU x7 ───┐        VCU ─────────────┐
                 ▼                    ▼                         ▼
              ┌────────────── Teensy 4.1 BMS ─────────────────────┐
              │ pins 3/4 coil out · 5/8 aux in · 28 neg in · 6 supply │
              └──────────────────────────────────────────────────────┘
```

## Requirements

### Cell monitoring

### BMS-REQ-001 – Acquisition of cell voltages and temperatures
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must acquire all 12 cell voltages, 4 module temperatures, the module total voltage and the CMU internal temperature of every installed module at least every 110 ms by polling the BMW i3 CMUs on the battery bus.
- **Acceptance:** Given a pack with all CMUs present; when the BMS runs for 10 s; then every cell value seen by the firmware differs from the CMU value by ≤ 1 mV and each module is polled every 104 ms ± 5 ms (8 polls × 13 ms, code).
- **Implementation:** `pack.cpp request_data()/read_message()`, `module.cpp`. The reader drains up to 32 frames per 2-ms call (BUG-13 fixed 2026-12-18).
- **Evidence (2026-12-18, master):** SIL TC-CMU-01, -02, -04, -05 (8 modules, 20 s, no RX loss) passed.
- **Open:** Q-02 module count/IDs; Q-25 real CMU timing (model assumption).

### BMS-REQ-002 – Integrity and supervision of CMU data
- **Type:** functional / safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must accept CMU data only from frames with a valid CRC and must declare a module faulty (`TIMED_OUT`) when no valid frame of that module arrived for more than 300 ms (code). CRC failures are counted per module.
- **Acceptance:** (a) a CMU that stops sending → module FAULT with `TIMED_OUT` within 400 ms; (b) a CMU that sends only frames with wrong CRC → no value is taken over and the module faults within 400 ms; (c) applies to every module ID 0…7.
- **Implementation:** yes (2026-12-18). The timeout is refreshed only by frames with a valid CRC (BUG-11); the CRC table covers all module IDs 0…7, the ID-4 values are computed, not yet seen on a real CMU (BUG-10). A CMU that never sends a valid frame stays INIT and is never used.
- **Evidence (2026-12-18, master):** SIL TC-PROT-06, -07, -08 passed.
- **Open:** Q-12 whether CRC errors alone shall ever lead to a fault (commit 92d4573 decided "no").

### BMS-REQ-003 – Plausibility of CMU data
- **Type:** safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must declare a module faulty when a cell voltage is outside 2.00…5.00 V, a temperature is outside −40…80 °C, the module total deviates by more than 5 V from the sum of the cells, the CMU reports an internal error, or the CMU internal temperature exceeds 70 °C (all values code).
- **Acceptance:** each condition, injected on one module, leads to module FAULT with the matching DTC bit within 300 ms; a module only becomes OPERATING after all cell voltages, temperatures **and** the total voltage were received.
- **Implementation:** yes, except the total-voltage condition for OPERATING (BUG-25).
- **Evidence:** SIL TC-PROT-04, TC-PROT-05 passed.

### BMS-REQ-004 – Pack state
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** The pack is OPERATING when at least the configured number of modules (7, code) are OPERATING and none is faulty; any module fault sets the pack to FAULT.
- **Acceptance:** start with 7 CMUs → pack OPERATING ≤ 1 s after the first poll answer; a module fault → pack FAULT within 50 ms.
- **Implementation:** yes (`==` compare, BUG-26).
- **Evidence:** SIL TC-SYS-01, TC-PROT-06 passed.

### Current and voltage measurement

### BMS-REQ-005 – Current and voltage measurement (IVT-S)
- **Type:** functional / safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must read current (10 ms), U1 battery side, U2 DC-link side, temperature, power, charge and energy from the IVT-S. It must declare the sensor faulty when (a) no current frame arrived for 100 ms, (b) any measured value is older than 3 × its cycle time, (c) a result frame reports an error status in 5 consecutive frames, (d) |I| > 409 A, (e) sensor temperature > 70 °C (values code).
- **Acceptance:** each of (a)–(e) injected → shunt FAULT with matching DTC; single error frames (< 5) do not fault.
- **Implementation:** (a), (c), (d), (e) yes; (b) missing (BUG-33). Result byte order must have been configured with `cs` (BUG-36).
- **Evidence:** SIL TC-FLT-05, TC-FLT-06 passed; TC-FLT-07 fails.
- **Open:** Q-05 sign convention; Q-18 shunt supply.

### BMS-REQ-006 – DC-link voltage comparison (HV monitor)
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must provide the information "DC link precharged" = |U1 − U2| ≤ 5 V (code), based on valid, fresh U1/U2 values. A missing measurement makes the information invalid but must not block the function permanently.
- **Acceptance:** start-up with any order of the first shunt frames → HV monitor OPERATING within 1 s; U1 < 10 V because the negative contactor is open → information invalid, recovers when the contactor closes. An open negative contactor without HV demand is normal and must not latch a fault (owner decision #127, 2026-12-16).
- **Implementation:** yes (BUG-09 fixed): U1 < 10 V → invalid (INIT), recovers; FAULT only on a shunt fault.
- **Evidence (2026-12-17, master):** SIL TC-CON-11, TC-FLT-08, TC-FLT-09, TC-CON-10 passed.

### Contactors

### BMS-REQ-007 – Closing sequence with precharge
- **Type:** functional / safety · **Priority:** must · **Status:** draft (strategy/relay policy confirmed in #127)
- **Requirement:** Close precharge before positive. Retain the selectable, persistent TIMED_DELAY and VOLTAGE_MATCH strategies; only VOLTAGE_MATCH requires the configured U1/U2 voltage criterion and match timeout. The precharge contactor stays closed during normal HV operation (owner decision 2026-12-16). Proposed close-readiness gates remain subject to the startup decision in BMS-REQ-022.
- **Acceptance:** TIMED_DELAY uses its configured delay; VOLTAGE_MATCH closes positive only after voltage match and faults on match timeout. Both keep precharge closed while positive is closed. No default-strategy change is authorised by #127.
- **Implementation/evidence:** existing selectable strategies and relay retention; historical TC-CON-01/-11/-13/-16 cover parts. TC-CON-12 expects a voltage check in timed mode and needs reassessment against this policy; no new run.
- **Open:** Q-13 real precharge parameters and consequences of timed precharge without a voltage check (#101).

### BMS-REQ-008 – Opening sequence
- **Type:** functional / safety · **Priority:** must · **Status:** draft (owner confirmed no-forced-opening policy in #127)
- **Requirement:** On an open request, wait until measured |I| is within the configured opening limit (default 2 A), then open positive and precharge in the existing sequence (precharge 2 s later). No elapsed timeout may force opening under load (owner decision 2026-12-16). Without a live current (no current frame without status error for 100 ms) the positive never opens (BMS-DEC-019); a shunt FAULT with a live current (e.g. overcurrent) keeps the 2-A gate.
- **Acceptance:** An open request with persistent current above the limit leaves positive closed, regardless of wait duration. Once current is within the limit, positive opens within 0.2 s, precharge 2 s later. Shunt silent while closed: positive stays closed after the open request (5 s), opens when frames return at 0 A; after the shunt recovers the gate uses the live current again; shunt FAULT for overcurrent (450 A) → stays closed, no break under load.
- **Implementation:** yes; invalid current handled per BMS-DEC-019 (BUG-06 fixed 2026-12-18).
- **Evidence (2026-12-18, master):** SIL TC-CON-02/-03/-04, TC-FLT-04, -04b, -04c passed.

### BMS-REQ-009 – Contactor supervision
- **Type:** safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must supervise the auxiliary contacts of the precharge and positive contactors, the negative contactor input and the coil supply input. It must detect: contactor closed at start-up, unexpected open/close, not closed within 1 s, not opened within 1 s (welded), coil supply missing and unexpected negative-contactor loss during HV demand. Negative open without HV demand must not latch a fault and must permit a subsequent start (#127); with the negative contactor on Kl.15v (BMS-DEC-006) it should be closed whenever the BMS is powered, so an open negative points to a wiring or contactor fault. All detected fault causes are reported (not only the last one). Faults during closing, opening or while open switch both coils off. A fault detected while the contactors are closed keeps the coils on, is reported (contactor DTC, BMS FAULT) and the contactors open only on the VCU's open request; afterwards the manager stays in FAULT (owner decision 2026-12-16, BMS-DEC-013). Feedback changes are debounced (100 ms, code).
- **Acceptance:** fails to close, welded (on opening), supply lost while open → manager FAULT with the matching DTC within 1.2 s, coils off; negative open or aux contact glitch while closed → DTC and BMS FAULT within 0.5 s, coils stay on, open request → coils off, manager FAULT; two simultaneous causes → both bits set. Boot with negative feedback open and no HV demand → no latched fault, a later start remains possible.
- **Implementation:** hold-on-fault while closed yes on `sil/soc-soh`; negative contactor supervised only under HV demand, a close request waits up to 1 s for it without precharging, then FAULT (BUG-09 fixed 2026-12-17); DTC overwritten outside CLOSED (BUG-16); debounce only during transitions (BUG-27); bypass mapping wrong (BUG-15).
- **Evidence (2026-12-16, `sil/soc-soh`):** SIL TC-CON-05/-06/-07/-08/-18 passed; TC-CON-15 fails (xfail BUG-16). 2026-12-17 (master): TC-CON-09/-09b/-10 passed (negative open without demand, close request with negative open).

### BMS-REQ-010 – Source of contactor commands
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** The contactor target state follows the RequestContactorClose bit of the last valid VCU frame 0x437. A close is started or continued only while the BMS is OPERATING; in INIT, FAULT and SHUTDOWN the BMS never closes and waits until it is OPERATING (owner, #127, 2026-12-17). Contactors that are already closed stay closed until the VCU requests opening (BMS-DEC-013). Console commands `c`/`o` are for bench use only (Q-10: shall they be blocked in the vehicle?).
- **Acceptance:** close bit 1 with the BMS OPERATING → closing starts ≤ 150 ms after the frame (VCU cycle 100 ms + 20 ms task); close bit 1 in INIT → no coil on, closing starts after OPERATING; close bit 1 in FAULT or SHUTDOWN → no coil on; FAULT during precharge → positive coil never on, precharge off.
- **Evidence:** SIL TC-CON-01, TC-CON-20…23 passed 2026-12-17.

### Vehicle communication

### BMS-REQ-011 – Reception of the VCU command
- **Type:** interface / safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must accept 0x437 only with DLC 8, valid CRC and a VehicleOperatingMode within the defined range (−1…9). If no valid frame arrives for 300 ms (code), the BMS must flag a VCU timeout; the contactors keep their state, also at low current (owner decision 2026-12-16, BMS-DEC-013; supersedes the VCU-timeout part of #127 / BMS-DEC-009).
- **Acceptance:** wrong CRC → ignored; mode 200 → ignored; VCU silent → timeout flag ≤ 400 ms, contactors stay closed.
- **Implementation:** CRC and DLC yes; range check missing (BUG-20).
- **Evidence (2026-12-16, `sil/soc-soh`):** SIL TC-VCU-01, TC-VCU-02, TC-FLT-01 passed; TC-VCU-03 fails (xfail BUG-20).

### BMS-REQ-012 – BMS status messages
- **Type:** interface · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must send 0x41A…0x41E with the content, scaling, sign convention (charge positive, BMS-DEC-020), CRC and 4-bit counter of `CAN_Message_Packing.md`; 0x41A…0x41E every 100 ms (BMS-DEC-020). Pack voltage comes from IVT-S U1 (owner decision 2026-12-16, #122), independent of CMU availability. Other unavailable values are sent as defined "not available" values, never wrapped numbers.
- **Acceptance:** 2 s trace: cycle times ± 10 %, all CRCs valid, counters continuous; pack voltage matches the latest accepted U1 within CAN quantisation (0.1 V), including after module loss; with all CMUs silent no temperature > 127 °C or cell voltage > max.
- **U1 validity (implemented, owner approved 2026-12-16):** Accept only status-good, standard data frames with nonnegative U1 within the documented CAN range; retain the last accepted value (initial 0) and flag it invalid when unavailable, status/range invalid or older than 100 ms (owner-approved default). No CMU fallback. HMI power uses the same source and skips samples while U1 is invalid. No new automatic fault reaction is specified here.
- **#122 evidence:** code inspection and target build only; no new SIL/hardware evidence. Existing TC-CAN-03 checks normal voltage, but does not prove module-loss or U1-validity behaviour.
- **Implementation:** content/CRC/counter, sign and cycle yes (BUG-08/-21 closed 2026-12-18 by BMS-DEC-020); without any OPERATING module cell voltages and temperatures are sent as raw 0 (BUG-12 fixed 2026-12-18, owner), all casts saturate.
- **Evidence:** SIL TC-CAN-01, TC-CAN-03 passed; TC-CAN-02, TC-CAN-02, TC-CAN-04, TC-CAN-05 passed 2026-12-18.
- **Issue #124 extension (implemented, owner reviewed and approved 2026-12-16):** Supplementary contactor telemetry must use the dedicated identifier and unchanged payload defined in `CAN_Message_Packing.md`, outside OpenInverter SDO request/reply identifiers. No copy may be sent on the old SDO-conflicting identifier.
- **Additional acceptance:** From boot through OPEN, CLOSED, loaded operation and coil-supply fault, telemetry is standard Classical CAN, DLC 8, every 100 ms ± 10 ms; states, DTCs and flags retain their documented encoding. No BMS-originated frame uses the SDO ranges 0x580–0x5FF or 0x600–0x67F. Test: TC-CAN-08. Overall requirement remains draft; vehicle integration is not verified.
- **Issue #125 extension (implemented 2026-12-17, owner chose the info frame):** The BMS must send its firmware version and the git commit of the build once per second as defined in `CAN_Message_Packing.md` (0x421). 0x41C byte 4 is the contactor manager's sequence state; its meaning is documented there (not the contact positions).
- **#125 acceptance:** 0x421 every 1000 ms ± 10 %, DLC 8, version equal to `src/version.h`; a build without git information flags the hash as unknown. Test: TC-CAN-09 passed (SIL, 2026-12-17). Git hash on the target checked only by build output, not on the vehicle.
- **Issue #124 evidence (2026-12-16):** `python -m pytest xil/teensy_bms/tests/test_contactor_telemetry.py -q --tb=short`: 4 passed. Target build `platformio run -e teensy41`: passed. Hardware reception not tested.

### Limits and protection

### BMS-REQ-013 – Charge and discharge current limits
- **Type:** functional / safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must compute the permitted charge and discharge current from the cell temperature (continuous-current tables in `current_limit_lookup.h`, coldest sensor), derate it by cell voltage (discharge 3.5→2.7 V, charge 4.0→4.15 V) and by the hottest sensor (100 % up to 45 °C, 0 A from 60 °C), report 0 A when the cell data are implausible, set charge to 0 A in FAULT, INIT and SHUTDOWN and discharge to 0 A in INIT/SHUTDOWN, take a new value at once on a state change and otherwise limit the rise to 20 A/s, never send a discharge limit below 50 A (limp-home floor, in every state), and send the result in 0x41C every 100 ms (BMS-DEC-012). An RMS limiter (`Operating Current Limiter.tex`) is a later extension.
- **Acceptance:** 20 °C, mid SOC → sent limits = table × derating 0.5 s after start-up; −20 °C → continuous charge ≤ 2.7 A; lowest cell 3.1 V → discharge derated to 50 % within 0.3 s, recovery ≤ 20 A/s; hottest sensor 52.5 °C → limits halved, ≥ 60 °C → charge 0 A, discharge 50 A; all CMUs lost → FAULT with 50 A / 0 A; shutdown → 50 A / 0 A within 0.3 s.
- **Implementation:** yes on `sil/soc-soh` (BUG-01, BUG-02 fixed); RMS limiter and dynamic voltage limit not implemented.
- **Evidence (2026-12-16, branch `sil/soc-soh`):** SIL TC-LIM-01…-09, TC-FLT-03 passed; U TC-LUT-01/-02 passed.

### BMS-REQ-014 – Cell voltage protection
- **Type:** safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must report a cell above 4.15 V or below 2.70 V for 1 s as a warning on CAN, with the limit in that direction at 0 A (discharge: 50 A floor). A cell above 4.25 V for 1 s is a fault (DTC, BMS FAULT, charge 0 A, discharge at the 50 A floor). Under-voltage is never a fault, so that the pack can still be charged; only a reading below 1.5 V counts as implausible (CMU fault, Q-39). The BMS does not open the contactors; the VCU must react (BMS-DEC-013). Levels and signals: BMS-DEC-018.
- **Acceptance:** one cell at 4.30 V while charging → charge 0 A, DTC bit 7, BMS FAULT, contactors stay closed; 4.20 V → warning only, cleared below 4.15 V, not before 1 s; one cell at 2.5 V → discharge 50 A and warning, no fault.
- **Implementation:** yes (BMS-DEC-018, #87).
- **Evidence (2026-12-17, master):** SIL TC-PROT-01, -01b, -02, -02b passed.

### BMS-REQ-015 – Temperature protection
- **Type:** safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must reduce the permitted currents to 0 A (discharge: 50 A floor) above 60 °C at the hottest sensor and below the charge temperature limit (Q-08), report a warning on CAN above 60 °C for 1 s, and a fault above 65 °C for 1 s (BMS-DEC-018).
- **Acceptance:** one module at 63 °C → charge 0 A, discharge 50 A, warning, no fault; 68 °C for > 1 s → DTC bit 7 and BMS FAULT, latched after cooling; a 0.5 s spike → nothing.
- **Implementation:** yes for high temperature (BMS-DEC-018, #87); undertemperature only via the charge table (Q-08).
- **Evidence (2026-12-17, master):** SIL TC-PROT-03, -03b, -03c passed.

### BMS-REQ-016 – Fault reaction and safe state
- **Type:** safety · **Priority:** must · **Status:** draft
- **Requirement:** For every fault the BMS must report it (DTC, BMS FAULT) and set the limits (charge 0 A, discharge at least the 50 A limp-home floor, also without cell data). The BMS never opens the contactors on its own because of a fault: opening while driving destroys the motor; the contactors open only on the VCU's open request (owner decision 2026-12-16, BMS-DEC-013). A fault is left only by a restart of the BMS; there is no automatic recovery and no reset command (owner, BMS-DEC-017).
- **Acceptance:** all CMUs silent while closed → BMS FAULT, 50 A / 0 A, contactors stay closed; no timer forces opening under load; after the cause is gone the BMS stays in FAULT until a restart.
- **Implementation:** yes; all faults latched until restart (BMS-DEC-017).
- **Evidence (2026-12-16, `sil/soc-soh`):** SIL TC-FLT-01/-02/-03, TC-CON-07/-18 passed; TC-CON-09 (latching) passed.

### State of charge and health

### BMS-REQ-017 – State of charge
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must estimate the SOC by coulomb counting with OCV correction after rest. Rest means |I| < 10 A continuously for ≥ 60 s, in every vehicle state in which the BMS runs (BMS-DEC-010), with settled cell voltages (≤ 2 mV change per 30 s); right after start-up a settled voltage counts after 30 s (BMS-DEC-014). Without valid stored data, the SOC must be initialised from OCV after the first rest. The SOC must stay consistent across BMS resets independent of the shunt (Q-18).
- **Acceptance:** OCV not used before 60 s of rest, used after 60 s (TC-SOC-11); after start-up with a settled voltage used after 30 s (TC-SOC-14); a voltage still relaxing after a load is not used (TC-SOC-15); coulomb counting error ≤ 5 % of the counted charge; fresh start at true 60 % → SOC 55…65 % after 60 s rest; BMS-only reset → SOC change < 0.5 %.
- **Implementation:** counting yes; OCV correction in the low region and, elsewhere, when OCV and count differ by > 5 % (BUG-07 fixed on `sil/soc-soh`, BMS-DEC-011); OCV table evaluation fixed on `sil/soc-soh` (BUG-02); no jump after a BMS-only reset: the first shunt counter value after the start is the zero point, charge counted since the last store is not recovered (BUG-37 fixed 2026-12-19, owner chose this simple solution). Since the WIP commit the counter follows the shunt counter during a shunt fault and resumes after recovery; a shunt restart (counter jump) is not integrated and drops the SOH low anchor (BUG-41, fixed on `sil/soc-soh`).
- **Evidence (2026-12-16, branch `sil/soc-soh`):** SIL TC-SOC-01, -02, -03 passed; U TC-SOC-06…-12, -14, -15, TC-LUT-03/-04 passed; SIL TC-SOC-05 passed after the BUG-02 fix; SIL TC-SOC-13 (shunt restart) passed; TC-SOC-04 and -04b passed 2026-12-19 (master).

### BMS-REQ-018 – State of health / capacity learning
- **Type:** functional · **Priority:** should · **Status:** draft
- **Requirement:** The BMS must learn the usable capacity from two OCV anchors (low region: OCV SOC ≤ 20 %, high region: OCV SOC ≥ 80 %), update it once per cycle with a weight of 25 % (BMS-DEC-011, `Enhanced_Coulomb_Counting.md`) and report SOH = C / C_rated in 0x41D.
- **Acceptance:** simulated pack with 70 % capacity, estimate 80 %, cycles 15 % → 90 % with rests → SOH 0.775 ± 0.005 after one cycle and 0.70 ± 0.02 after 6 cycles; capacity changes at most once per cycle; an estimate at 100 % moves towards a 70 % pack in one cycle; no update without both anchors. (Changed 2026-12-16 with Q-17; before: 85 % pack, ± 0.05 after one cycle.)
- **Implementation:** yes (branch `sil/soc-soh`); capacity defaults still inconsistent (BUG-23); low anchor correct with the real OCV table since the BUG-02 fix.
- **Evidence (2026-12-16, unit level only):** U TC-SOH-00…-06 passed (TC-SOH-06 with the physical cell OCV after the BUG-02 fix). No system-level cycle yet.

### BMS-REQ-019 – Persistence
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must store the learned values (b, C, SOH, anchors, flags) and the configuration (precharge strategy, open current limit) power-fail safe (record CRC, sequence number, 16-slot ring, code) on every transition to STANDBY, on a shunt fault and on a console change; after a power cycle the latest valid record is used, otherwise defaults.
- **Acceptance:** 20 writes → latest value after power cycle; erased EEPROM → defaults.
- **Implementation:** yes.
- **Evidence:** SIL TC-PER-01, TC-PER-02, TC-SOC-03 passed.

### BMS-REQ-020 – Cell balancing
- **Type:** functional · **Priority:** should · **Status:** draft
- **Requirement:** In STANDBY and CHARGE, with the BMS OPERATING, cell delta > 50 mV, lowest cell > 3.6 V and hottest sensor < 50 °C (code), the BMS must request balancing to lowest + 30 mV; it must stop in other vehicle states and whenever the BMS is not OPERATING (FAULT, SHUTDOWN). It must report the balancing status in 0x41D as one of six values (NOT_EVALUATED, BALANCING, FINISHED, BLOCKED, PENDING, INHIBITED, defined in `CAN_Message_Packing.md`, #126).
- **Acceptance:** unbalanced pack in STANDBY → BALANCING within 2 s, only cells above the target bleed; DRIVE → no cell bleeds and PENDING within 2 s, back in STANDBY → BALANCING again; balanced pack → FINISHED; unbalanced pack with lowest cell ≤ 3.6 V → no balancing, BLOCKED; BMS FAULT while balancing → no cell bleeds and INHIBITED within 2 s; power-up in DRIVE → NOT_EVALUATED until STANDBY.
- **Implementation:** yes.
- **Evidence:** SIL TC-BAL-01…06 passed 2026-12-17 (`master` working tree, six-state status).
- **Open:** Q-26.

### BMS-REQ-021 – Energy values for the driver display
- **Type:** functional · **Priority:** could · **Status:** draft
- **Requirement:** The BMS must send average energy per hour (charge positive, BMS-DEC-020), remaining energy (SOC × learned capacity) and remaining time (to empty when discharging, to full when charging) in 0x41E.
- **Acceptance:** 30 kW discharge for 90 s → energy/hour ≈ −30 kWh/h (discharge negative), time to empty = remaining energy / power ± 5 %; remaining energy at 50 % ≈ 14.5 kWh ± 10 %.
- **Implementation:** yes; remaining time direction fixed 2026-12-18 (BUG-08).
- **Evidence (2026-12-18, master):** SIL TC-HMI-01, TC-HMI-02 passed.

### BMS-REQ-026 – Energy counters for the trip computer (#123)
- **Type:** interface · **Priority:** should · **Status:** implemented (owner decision 2026-12-16 in #123, changed 2026-12-17: no storage in the BMS)
- **Requirement:** The BMS must count the energy at the shunt separately for discharge (energy out) and for charge including regen (energy in), from BMS start, without losing energy when single shunt frames are lost, and send both on the vehicle bus once per second as defined in `CAN_Message_Packing.md`. The counters must never decrease while the BMS runs and must not be reset on request. The BMS does not store them; after a restart they start at 0. The receiver computes trip values from differences and detects a restart by a decreasing counter.
- **Acceptance:** 30 kW discharge for 60 s → energy out grows by the shunt energy ± 1 %, energy in stays constant; regen → only energy in grows (± 1 %). 0x420 every 1000 ms ± 10 %, valid CRC, continuous counter, values truncated to 0.01 kWh. After a BMS restart both counters start at 0, and a receiver following the documented rule still sums the whole trip (± 1 % + 20 Wh). Missing power frames or a 2-s silence of the shunt lose no energy (± 1 % + 2 Wh). The shunt's Wh counter passing its 32-bit limit in either direction changes nothing; a shunt restart (counter jump) adds no energy.
- **Evidence (2026-12-17, `master` working tree):** SIL TC-NRG-01…07 passed (`xil/teensy_bms/tests/test_energy_counters.py`). Vehicle reception by the mVCU not tested.

### Operation and diagnostics

### BMS-REQ-022 – Start-up
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** After power-on the BMS must keep the contactors open, send its status messages within 500 ms and reach OPERATING within 2 s when all devices are present (both times are proposals, not specified anywhere yet). An open negative contactor without HV demand must not latch a fault. A shutdown request (0x437 byte 1) puts the BMS into SHUTDOWN; when the request is withdrawn while the BMS still has power, this counts as a normal start attempt: SHUTDOWN → INIT → OPERATING (owner, #127, BUG-43). Power path and wake sources: Q-03 (BMS and IVT-S on Kl.15v). Reset behaviour while HV is on remains open; no automatic reconnect after reset is approved here.
- **Acceptance:** Nominal startup: first status within 500 ms and OPERATING within 2 s (both proposed times). Shutdown request for 1 s, then withdrawn → OPERATING again, normal limits, contactors close on request (TC-CON-22, passed 2026-12-17). Negative open without HV demand must not latch a fault, and later HV demand must remain possible. Reset-with-HV criteria await the reset decision.
- **Implementation:** nominal startup exists; an open negative contactor without HV demand is no fault (BUG-09 fixed 2026-12-17, TC-CON-10). Physical power/wake/shutdown behaviour is not established by SIL.
- **Evidence:** historical SIL TC-SYS-01/TC-CON-17 observations only; no new run or proof of the revised/reset criteria. Not measured on hardware.

### BMS-REQ-023 – Diagnostic console
- **Type:** diagnostics · **Priority:** should · **Status:** draft
- **Requirement:** The BMS must offer a USB serial console with status output (pack, module, contactors, shunt, BMS, persistent data, boot diagnostics) and parameter changes. Commands that block or change the HV state must not disturb running supervision (Q-10 whether `c`/`o`/`b` are allowed in the vehicle).
- **Acceptance:** each command of `h` answers within 100 ms; `cs` does not cause a fault and is refused while the contactors are closed or switching (BUG-14).
- **Evidence:** SIL TC-XIL-02 (help), TC-CON-11 (`E 9 1`), TC-PER-01 passed; TC-FLT-10/-10b passed 2026-12-19 (BUG-14 fixed).

### BMS-REQ-024 – Watchdog policy
- **Type:** safety · **Priority:** must · **Status:** implemented (owner policy confirmed #127, 2026-12-16; not hardware-verified)
- **Requirement:** Keep the watchdog disabled on the current hardware: a watchdog reset would drop the contactor coils and could open under load. This supersedes the earlier draft 150-ms watchdog-reset requirement.
- **Acceptance:** No watchdog initialisation/feed is enabled in the production setup. Re-enabling requires a new owner-reviewed decision accounting for coil behaviour under load.
- **Evidence:** code inspection of `src/main.cpp` (2026-12-16), watchdog setup/feed remain commented out. No SIL/hardware run or approved replacement hang-detection mechanism.

### BMS-REQ-025 – Diagnose U1 versus CMU voltage sum (#122)
- **Type:** diagnostics · **Priority:** must · **Status:** implemented (owner reviewed and approved 2026-12-16; not functionally verified)
- **Requirement:** Compare U1 against the sum of OPERATING CMU module voltages and report a dedicated DTC for sustained disagreement. Preserve the comparison after CMU loss once a complete pack was available; suppress it during initial partial population or when U1/negative-contactor prerequisites are unavailable.
- **Acceptance:** No mismatch before first pack OPERATING. With valid U1 and negative feedback closed, an absolute U1-to-available-CMU-sum difference above tolerance continuously for the debounce time sets the DTC within the next 100-ms task. A shorter excursion does not. A valid difference within tolerance clears it and cancels pending timing. Missing prerequisites cancel pending timing but preserve a confirmed mismatch. Module loss changes the diagnostic sum, not the transmitted U1 voltage. Numeric defaults and timing rationale are in the CAN specification / settings.
- **Reaction:** Diagnostic bits alone do not change BMS state, limits or contactor commands; receiver DTC policies are documented in the CAN interface.
- **Evidence:** not functionally verified; no SIL run at owner's request. Threshold, debounce, invalid-value and clearing policies were owner-approved 2026-12-16; vehicle validation remains open.

## Not covered (scope question Q-29)
Battery heating/cooling control, charger communication, insulation monitoring, multiple parallel packs (described in the old `bms-functional-spec.md` of another project) – no requirement until the owner confirms the scope.

## Test environment
Requirements for the SIL/HIL bench are kept with the generic framework: `xil/xilbench/REQUIREMENTS.md` (`XIL-REQ-…`).

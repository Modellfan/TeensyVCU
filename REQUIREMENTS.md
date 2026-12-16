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
- **Implementation:** `pack.cpp request_data()/read_message()`, `module.cpp`. Reader takes one frame per 2 ms (BUG-13: too slow for 8 modules).
- **Evidence:** SIL TC-CMU-01, TC-CMU-02, TC-CMU-04 passed; TC-CMU-05 (8 modules) fails (BUG-13).
- **Open:** Q-02 module count/IDs; Q-25 real CMU timing (model assumption).

### BMS-REQ-002 – Integrity and supervision of CMU data
- **Type:** functional / safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must accept CMU data only from frames with a valid CRC and must declare a module faulty (`TIMED_OUT`) when no valid frame of that module arrived for more than 300 ms (code). CRC failures are counted per module.
- **Acceptance:** (a) a CMU that stops sending → module FAULT with `TIMED_OUT` within 400 ms; (b) a CMU that sends only frames with wrong CRC → no value is taken over and the module faults within 400 ms; (c) applies to every module ID 0…7.
- **Implementation:** partly. (a) works; (b) fails because the timeout is refreshed before the CRC check (BUG-11); (c) IDs missing in the CRC table are not checked (BUG-10).
- **Evidence:** SIL TC-PROT-06 passed; TC-PROT-07 and TC-PROT-08 fail.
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
- **Implementation:** latches FAULT (BUG-09).
- **Evidence:** SIL TC-CON-11 passed (normal case); TC-FLT-08 fails.

### Contactors

### BMS-REQ-007 – Closing sequence with precharge
- **Type:** functional / safety · **Priority:** must · **Status:** draft (strategy/relay policy confirmed in #127)
- **Requirement:** Close precharge before positive. Retain the selectable, persistent TIMED_DELAY and VOLTAGE_MATCH strategies; only VOLTAGE_MATCH requires the configured U1/U2 voltage criterion and match timeout. The precharge contactor stays closed during normal HV operation (owner decision 2026-12-16). Proposed close-readiness gates remain subject to the startup decision in BMS-REQ-022.
- **Acceptance:** TIMED_DELAY uses its configured delay; VOLTAGE_MATCH closes positive only after voltage match and faults on match timeout. Both keep precharge closed while positive is closed. No default-strategy change is authorised by #127.
- **Implementation/evidence:** existing selectable strategies and relay retention; historical TC-CON-01/-11/-13/-16 cover parts. TC-CON-12 expects a voltage check in timed mode and needs reassessment against this policy; no new run.
- **Open:** Q-13 real precharge parameters and consequences of timed precharge without a voltage check (#101).

### BMS-REQ-008 – Opening sequence
- **Type:** functional / safety · **Priority:** must · **Status:** draft (owner confirmed no-forced-opening policy in #127)
- **Requirement:** On an open request, wait until measured |I| is within the configured opening limit (default 2 A), then open positive and precharge in the existing sequence (precharge 2 s later). No elapsed timeout may force opening under load (owner decision 2026-12-16).
- **Acceptance:** An open request with persistent current above the limit leaves positive closed, regardless of wait duration. Once current is within the limit, positive opens within 0.2 s, precharge 2 s later.
- **Implementation:** current gate exists. Handling an invalid/frozen current after shunt failure remains open (#90); no forced-opening timeout is required.
- **Evidence:** historical TC-CON-02/-03 cover the normal gate/sequence. TC-CON-04's forced-opening oracle conflicts with the confirmed policy and needs revision; TC-FLT-04 needs a current-validity decision. No new run.

### BMS-REQ-009 – Contactor supervision
- **Type:** safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must supervise the auxiliary contacts of the precharge and positive contactors, the negative contactor input and the coil supply input. It must detect: contactor closed at start-up, unexpected open/close, not closed within 1 s, not opened within 1 s (welded), coil supply missing and unexpected negative-contactor loss during HV demand. Negative open without HV demand is normal (STANDBY/ERROR/SLEEP), must not latch a fault, and must permit a subsequent start. Report all fault causes (not only the last one); reaction is fault-specific per BMS-REQ-016, not a blanket coils-off rule. Feedback changes are debounced (100 ms, code).
- **Acceptance:** Unexpected faults are reported with matching DTCs within 1.2 s; simultaneous causes retain both bits. Boot with negative feedback open and no HV demand must not latch a fault, and a subsequent start must remain possible. Fault reactions during HV demand require the individual fault decision; historical coils-off behaviour is not blanket approval.
- **Implementation:** negative-open handling is currently unconditional and violates the normal-open policy (#102). DTC overwritten (BUG-16); debounce only during transitions (BUG-27); bypass mapping wrong (BUG-15).
- **Evidence:** SIL TC-CON-05/-06/-07/-08 passed; TC-CON-15 fails.

### BMS-REQ-010 – Source of contactor commands
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** The contactor target state follows the RequestContactorClose bit of the last valid VCU frame 0x437. Console commands `c`/`o` are for bench use only (Q-10: shall they be blocked in the vehicle?).
- **Acceptance:** close bit 1 → closing starts ≤ 150 ms after the frame (VCU cycle 100 ms + 20 ms task).
- **Evidence:** SIL TC-CON-01 passed.

### Vehicle communication

### BMS-REQ-011 – Reception of the VCU command
- **Type:** interface / safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must accept 0x437 only with DLC 8, valid CRC and a VehicleOperatingMode within the defined range (−1…9). If no valid frame arrives for 300 ms (code), the BMS must flag a VCU timeout **and** withdraw the HV close request and go to idle without hard opening under load; opening may occur only at low current (owner decision #127). The precise observable meaning of idle and current-invalid behaviour remain open in Q-09/Q-14.
- **Acceptance:** Wrong CRC is ignored; undefined mode 200 is ignored. VCU silence sets timeout within 400 ms. While current exceeds the opening limit, contactors remain closed; when it is within the limit the opening request is executed. No forced-opening timer. Exact idle semantics remain open.
- **Implementation:** CRC and DLC yes; range check missing (BUG-20); no reaction to timeout (BUG-04).
- **Evidence:** SIL TC-VCU-01, TC-VCU-02 passed; TC-VCU-03, TC-FLT-01 fail.

### BMS-REQ-012 – BMS status messages
- **Type:** interface · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must send 0x41A…0x41E with the content, scaling, sign convention (Q-05), CRC and 4-bit counter of `CAN_Message_Packing.md`; 0x41A…0x41C every 100 ms, 0x41D/0x41E every 1000 ms (Q-06). Pack voltage comes from IVT-S U1 (owner decision 2026-12-16, #122), independent of CMU availability. Other unavailable values are sent as defined "not available" values, never wrapped numbers.
- **Acceptance:** 2 s trace: cycle times ± 10 %, all CRCs valid, counters continuous; pack voltage matches the latest accepted U1 within CAN quantisation (0.1 V), including after module loss; with all CMUs silent no temperature > 127 °C or cell voltage > max.
- **U1 validity (implemented, owner approved 2026-12-16):** Accept only status-good, standard data frames with nonnegative U1 within the documented CAN range; retain the last accepted value (initial 0) and flag it invalid when unavailable, status/range invalid or older than 100 ms (owner-approved default). No CMU fallback. HMI power uses the same source and skips samples while U1 is invalid. No new automatic fault reaction is specified here.
- **#122 evidence:** code inspection and target build only; no new SIL/hardware evidence. Existing TC-CAN-03 checks normal voltage, but does not prove module-loss or U1-validity behaviour.
- **Implementation:** content/CRC/counter yes; sign (BUG-08), cycle of 0x41D/0x41E (BUG-21) and sentinel values (BUG-12) deviate.
- **Evidence:** SIL TC-CAN-01, TC-CAN-03 passed; TC-CAN-02, TC-CAN-04, TC-CAN-05 fail.
- **Issue #124 extension (implemented, owner reviewed and approved 2026-12-16):** Supplementary contactor telemetry must use the dedicated identifier and unchanged payload defined in `CAN_Message_Packing.md`, outside OpenInverter SDO request/reply identifiers. No copy may be sent on the old SDO-conflicting identifier.
- **Additional acceptance:** From boot through OPEN, CLOSED, loaded operation and coil-supply fault, telemetry is standard Classical CAN, DLC 8, every 100 ms ± 10 ms; states, DTCs and flags retain their documented encoding. No BMS-originated frame uses the SDO ranges 0x580–0x5FF or 0x600–0x67F. Test: TC-CAN-08. Overall requirement remains draft; vehicle integration is not verified.
- **Issue #124 evidence (2026-12-16):** `python -m pytest xil/teensy_bms/tests/test_contactor_telemetry.py -q --tb=short`: 4 passed. Target build `platformio run -e teensy41`: passed. Hardware reception not tested.

### Limits and protection

### BMS-REQ-013 – Charge and discharge current limits
- **Type:** functional / safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must compute the permitted charge and discharge current from the cell temperature (tables in `current_limit_lookup.h`: coldest sensor for low-temperature limits; **proposal, not in code:** hottest sensor for high-temperature limits), derate it by cell voltage (discharge 3.5→2.7 V, charge 4.0→4.15 V, code), apply the RMS limiter of `Operating Current Limiter.tex` (Q-16) and send the result in 0x41C every 100 ms.
- **Acceptance:** 20 °C, mid SOC → discharge > 0 and charge > 0 A as per table; −20 °C → continuous charge ≤ 2.7 A; lowest cell 3.1 V → discharge derated to 50 %; values change smoothly (rate limit, Q-16).
- **Implementation:** not effective: never sent (BUG-01); tables evaluated wrongly (BUG-02); only coldest sensor used.
- **Evidence:** SIL TC-LIM-04 (derating formula) passed; TC-LIM-01/-02/-03 fail.

### BMS-REQ-014 – Cell voltage protection
- **Type:** safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must react to cell voltages beyond the operating limits (4.15 V / 2.70 V, code) with a warning and a 0 A limit in the affected direction, and beyond the safety limits (4.25 V / 1.5 V… Q-07) with a fault and opening of the contactors. Thresholds are debounced (Q-07).
- **Acceptance:** one cell at 4.30 V while charging → charge limit 0 A and fault, contactors open within the defined time; one cell at 2.5 V → discharge limit 0 A and warning.
- **Implementation:** missing (BUG-03).
- **Evidence:** SIL TC-PROT-01, TC-PROT-02 fail.

### BMS-REQ-015 – Temperature protection
- **Type:** safety · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must reduce the permitted currents to 0 A above 60 °C (OPERATION_LIMIT_MAX_TEMP, code) and below the charge temperature limit (Q-08), and react with a fault beyond the safety limits.
- **Acceptance:** one module at 65 °C → both limits 0 A and warning on CAN.
- **Implementation:** missing (BUG-03).
- **Evidence:** SIL TC-PROT-03 fails.

### BMS-REQ-016 – Fault reaction and safe state
- **Type:** safety · **Priority:** must · **Status:** draft
- **Requirement:** For every fault the BMS must define and execute a reaction (Q-10): limits, contactor state (open immediately / when current is low / after timeout), and recovery (automatic, by VCU command, power cycle; Q-12). Retain the existing limp-home limits of 50 A discharge / 0 A charge on BMS FAULT (owner decision #127). Fault-specific recovery and exceptions remain to be decided individually; this does not approve hard opening under load.
- **Acceptance:** BMS FAULT advertises the confirmed limp-home limits. Fault-specific reactions/recovery must be checked against an agreed table; no blanket opening reaction is approved for CMU/shunt faults. No timer may force opening under load.
- **Implementation:** BMS FAULT currently retains contactors and advertises 50 A / 0 A; these values are intended. Missing enforcement remains #89, and recovery needs per-fault review (#102). Historical BUG-05/-18 descriptions are not a confirmed universal fault table.
- **Evidence:** SIL TC-FLT-03 (characterisation) passed; TC-FLT-02, TC-CON-10 fail.

### State of charge and health

### BMS-REQ-017 – State of charge
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must estimate the SOC by coulomb counting with OCV correction after rest (current < 10 A for > 15 s, code). Without valid stored data, the SOC must be initialised from OCV after the first rest. The SOC must stay consistent across BMS resets independent of the shunt (Q-18).
- **Acceptance:** coulomb counting error ≤ 5 % of the counted charge; fresh start at true 60 % → SOC 55…65 % after 60 s rest; BMS-only reset → SOC change < 0.5 %.
- **Implementation:** counting yes; initialisation missing (BUG-07); OCV table wrong (BUG-02); reset jump (BUG-37).
- **Evidence:** SIL TC-SOC-02, TC-SOC-03 passed; TC-SOC-01, TC-SOC-04, TC-SOC-05 fail.

### BMS-REQ-018 – State of health / capacity learning
- **Type:** functional · **Priority:** should · **Status:** draft
- **Requirement:** The BMS must learn the usable capacity from two OCV anchors (low region ≤ 20 %, high region ≥ 80 %) per cycle as described in `Enhanced_Coulomb_Counting.md` and report SOH = C / C_rated in 0x41D.
- **Acceptance:** simulated pack with 85 % capacity, one full cycle 15 % → 90 % with rests → SOH 0.85 ± 0.05 after the cycle; no update without both anchors.
- **Implementation:** yes, with deviating constants (BUG-23) and repeated updates (BUG-24).
- **Evidence:** none yet (planned TC-SOH-01).
- **Open:** Q-17.

### BMS-REQ-019 – Persistence
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** The BMS must store the learned values (b, C, SOH, anchors, flags) and the configuration (precharge strategy, open current limit) power-fail safe (record CRC, sequence number, 16-slot ring, code) on every transition to STANDBY, on a shunt fault and on a console change; after a power cycle the latest valid record is used, otherwise defaults.
- **Acceptance:** 20 writes → latest value after power cycle; erased EEPROM → defaults.
- **Implementation:** yes.
- **Evidence:** SIL TC-PER-01, TC-PER-02, TC-SOC-03 passed.

### BMS-REQ-020 – Cell balancing
- **Type:** functional · **Priority:** should · **Status:** draft
- **Requirement:** In STANDBY and CHARGE, with the BMS OPERATING, cell delta > 50 mV, lowest cell > 3.6 V and hottest sensor < 50 °C (code), the BMS must request balancing to lowest + 30 mV; it must stop in other vehicle states and report idle / active / finished in 0x41D.
- **Acceptance:** unbalanced pack in STANDBY → balancing active within 2 s, only cells above the target bleed; DRIVE → balancing off within 2 s; balanced pack → status "finished".
- **Implementation:** yes.
- **Evidence:** SIL TC-BAL-01/-02/-03 passed.
- **Open:** Q-26.

### BMS-REQ-021 – Energy values for the driver display
- **Type:** functional · **Priority:** could · **Status:** draft
- **Requirement:** The BMS must send average energy per hour (sign per Q-05), remaining energy (SOC × learned capacity) and remaining time (to empty when discharging, to full when charging) in 0x41E.
- **Acceptance:** 30 kW discharge for 90 s → energy/hour ≈ +30 kWh/h (direction per Q-05), time to empty plausible; remaining energy at 50 % ≈ 14.5 kWh ± 10 %.
- **Implementation:** wrong (BUG-08, BUG-22).
- **Evidence:** SIL TC-HMI-01, TC-HMI-02 fail.

### Operation and diagnostics

### BMS-REQ-022 – Start-up
- **Type:** functional · **Priority:** must · **Status:** draft
- **Requirement:** After power-on the BMS must keep the contactors open, send its status messages within 500 ms and reach OPERATING within 2 s when all devices are present (both times are proposals, not specified anywhere yet). An open negative contactor without HV demand must not latch a fault. Wake/power wiring, shutdown order and reset behaviour while HV is on remain open under #127/Q-03; no automatic reconnect after reset is approved here.
- **Acceptance:** Nominal startup: first status within 500 ms and OPERATING within 2 s (both proposed times). Negative open without HV demand must not latch a fault, and later HV demand must remain possible. Reset-with-HV criteria await the reset decision.
- **Implementation:** nominal startup exists, but unconditional negative-open faults violate the confirmed normal-open rule (#93/#102). Physical power/wake/shutdown behaviour is not established by SIL.
- **Evidence:** historical SIL TC-SYS-01/TC-CON-17 observations only; no new run or proof of the revised/reset criteria. Not measured on hardware.

### BMS-REQ-023 – Diagnostic console
- **Type:** diagnostics · **Priority:** should · **Status:** draft
- **Requirement:** The BMS must offer a USB serial console with status output (pack, module, contactors, shunt, BMS, persistent data, boot diagnostics) and parameter changes. Commands that block or change the HV state must not disturb running supervision (Q-10 whether `c`/`o`/`b` are allowed in the vehicle).
- **Acceptance:** each command of `h` answers within 100 ms; `cs` does not cause a fault (BUG-14).
- **Evidence:** SIL TC-XIL-02 (help), TC-CON-11 (`E 9 1`), TC-PER-01 passed; TC-FLT-10 fails.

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

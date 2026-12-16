# Proposal – complete, current documentation for TeensyVCU

Status: **proposal** for the owner (2026-11-09). Part A is the target structure, part B the
fate of today's files, part C a ready-to-use first draft of the reference chapters that can be
derived from the code without decisions. Chapters that depend on open decisions are marked
with the question ID.

## A. Target structure

```
README.md                    1 page: what, hardware, quick build/flash, quick SIL, links
REQUIREMENTS.md              target behaviour (BMS-REQ)            – exists (draft)
DECISIONS.md                 architecture decisions (BMS-DEC/XIL-DEC) – exists (proposed)
TESTPLAN.md                  test levels, REQ↔TC, acceptance rules   – exists
BUGS.md                      findings with evidence                  – exists
AGENTS.md / CLAUDE.md        working rules for agents                – exists
docs/
  01_system_overview.md      vehicle context, HV topology, buses, block diagram
  02_hardware.md             Teensy pinout, CAN transceivers, contactor driver, inputs, supply,
                             IVT-S wiring, CMU harness, connector list (photos/schematic links)
  03_software_architecture.md  layers, tasks & timing, data flow, globals/param namespaces,
                             start-up sequence, memory/persistence
  04_state_machines.md       BMS, pack, module, shunt, HV monitor, contactor manager, contactor
                             (mermaid diagrams + transition tables incl. timeouts)
  05_can_interfaces.md       one chapter per bus; message catalogue; signal tables;
                             CRC/counter rules; timing; replaces CAN_Message_Packing.md
  dbc/                       bms_vcu.dbc, ivt_s.dbc, bmw_i3_cmu.dbc (generated from 05, used by tests)
  06_battery_management.md   cell monitoring, protection thresholds (Q-07/-08), current limit
                             chain (BMS Calculation + limiter), SOC/ECC, SOH, balancing, HMI values
  07_contactor_control.md    precharge strategies, sequences with timing diagram, supervision,
                             fault handling, safe state (Q-09…-13)
  08_diagnostics.md          DTC catalogue per component, console reference, boot diagnostics,
                             how to read a fault in the field
  09_parameters.md           every compile-time constant (settings.h) and persistent value with
                             unit, range, default, owner of the value
  10_build_flash_debug.md    PlatformIO envs, upload, debugger (debugger.md), test firmwares
                             (at24c, cc), versioning
  11_test_bench.md           short version of xil/README.md + how to run HIL on the bench
  12_commissioning.md        first start checklist: shunt `cs`, CMU check, contactor dry run
                             without HV, precharge check with reduced voltage, limits check
  13_safety_concept.md       hazards (over-charge, over-discharge, over-temperature, welded
                             contactor, loss of communication), measures, residual risks
  changelog.md               per firmware version: behaviour changes, persistent version bumps
```

Principles: one fact in one place (signal layouts only in 05 + DBC; numbers only in 09 with
links); every chapter names the code it describes (`file:symbol`) and the REQ IDs it
explains; diagrams as mermaid in Markdown (render on GitHub/VS Code); generated parts (DTC
tables, parameter list, probe list) can be checked by a small script against the code.

## B. Existing files

| File | Proposal | Reason |
|---|---|---|
| `README.md` | rewrite (1 page) | currently only legacy note and I²C pins |
| `bms-functional-spec.md` | **remove or move to `docs/archive/`** | describes another project (two BMW PHEV packs, pico-mcp2515) |
| `debugger.md` | merge into `10_build_flash_debug.md` | – |
| `documentation/Code_Reference.md` | replace by 03 + 04 | outdated (ISA i-Pace shunt, removed functions), BUG-35 |
| `documentation/CAN_Message_Packing.md` | becomes `05_can_interfaces.md` + DBC | add CMU and IVT-S buses, sign convention after Q-05 |
| `documentation/BMS Calculation.md` | part of 06 | keep diagram, mark implemented vs. planned blocks |
| `documentation/Operating Current Limiter.tex` | keep, link from 06 | maths of the RMS limiter (not implemented yet) |
| `documentation/Enhanced_Coulomb_Counting.md` | part of 06 | align constants with code (BUG-23) |
| `documentation/SWC_state_machine.md` | archive or adopt in 04 | generic AUTOSAR-like template, not implemented |
| `documentation/energy_management.drawio`, `src/bms/bms_state.drawio` (empty) | export as SVG into docs or delete empty file | – |
| `test/at24c/RESULTS.md` | keep, link from 10 | – |

Language: proposal English (repository language). Decision Q-01.

## C. Draft reference chapters (derived from code, 2026-11-09)

### C.1 Tasks and timing (`src/comms_bms.cpp`, `src/main.cpp`)

| Period | Function | Does |
|---|---|---|
| every loop pass | `loop()` | `scheduler.execute()`, `serial_console()`, read **all** shunt frames → `Shunt_IVTS::DecodeCAN` |
| 2 ms | `handle_battery_CAN_messages` | read **one** CMU frame, module timeouts, pack state machine |
| 2 ms | `BMS::Task2Ms` | read one VCU frame (0x437), VCU timeout flag |
| 10 ms | `task10ms` | shunt timeout (100 ms), HV monitor |
| 10 ms | `BMS::Task10Ms` | empty |
| 13 ms | `poll_battery_for_data` | send poll 0x080+n to the next module (8 slots → 104 ms per module) |
| 20 ms | `update_contactors` | contactor manager + both contactor state machines |
| 100 ms | `BMS::Task100Ms` | BMS state machine, send 0x41A…0x41E |
| 1000 ms | `BMS::Task1000Ms` | coulomb counting, energy metrics, current-limit lookups, voltage derating, balancing |
| 1000 ms | LED blink, debug/monitor stubs | – |

Start-up order in `setup()`: Serial → scheduler → LED → load monitor → `BMS::initialize`
(EEPROM load, contactor strategy/limit, CAN3) → shunt init + CAN1 → contactor manager init
(reads all inputs; faults latch here) → pack init + CAN2 → poll task → BMS tasks → console.

### C.2 State machines

```mermaid
stateDiagram-v2
    direction LR
    state "BMS" as B {
      [*] --> INIT
      INIT --> OPERATING: pack OPERATING ∧ shunt OPERATING ∧ contactors ∉ {INIT,FAULT}
      INIT --> FAULT: pack/shunt/contactor FAULT
      OPERATING --> FAULT: pack/shunt/contactor FAULT
      FAULT --> FAULT: latched (limits 50 A dis / 0 A chg)
    }
```

```mermaid
stateDiagram-v2
    [*] --> INIT
    INIT --> OPEN: inputs ok at start
    INIT --> FAULT: neg open ∨ no coil supply ∨ contactor closed at start
    OPEN --> CLOSING_PRECHARGE: target CLOSED / precharge coil on
    CLOSING_PRECHARGE --> CLOSING_POSITIVE: precharge feedback closed
    CLOSING_PRECHARGE --> OPENING_PRECHARGE: target OPEN
    CLOSING_POSITIVE --> CLOSED: positive feedback closed (after 2 s or |U1-U2| ≤ 5 V)
    CLOSING_POSITIVE --> OPENING_POSITIVE: target OPEN
    CLOSED --> OPENING_POSITIVE: target OPEN ∧ |I| ≤ limit (2 A)
    OPENING_POSITIVE --> OPENING_PRECHARGE: positive feedback open
    OPENING_PRECHARGE --> OPEN: 2 s later precharge open
    OPEN --> FAULT: any supervision fault
    CLOSED --> FAULT: any supervision fault
    FAULT --> FAULT: coils off, latched
```

Module: INIT → OPERATING (all cells, temps received, no CMU error) → FAULT (CMU error, internal
> 70 °C, implausible, timeout 300 ms) – latched. Pack: INIT → OPERATING (7 modules) → FAULT
(any module fault, CAN send/init error) – latched. Shunt: INIT → OPERATING (first current
frame) → FAULT (timeout 100 ms, |I| > 409 A, T > 70 °C, 5 status errors) – latched. HV monitor:
INIT ↔ OPERATING (follows shunt) → FAULT (shunt fault or U1 < 10 V) – latched.

### C.3 DTC catalogue

| Component | Bit | Name | Set when |
|---|---|---|---|
| BMS (0x41C byte 5) | 0 | CAN_SEND_ERROR | `tryToSend` on CAN3 failed (not a fault) |
| | 1 | CAN_INIT_ERROR | CAN3 begin failed |
| | 2 | PACK_FAULT | pack FAULT |
| | 3 | CONTACTOR_FAULT | contactor manager FAULT |
| | 4 | SHUNT_FAULT | shunt FAULT |
| Pack | 0/1/2 | CAN_SEND_ERROR / CAN_INIT_ERROR / MODULE_FAULT | poll send failed / CAN2 begin failed / any module FAULT |
| Module | 0…6 | INTERNAL_ERROR, TEMP_TOO_HIGH, VOLT_IMPLAUSIBLE, TEMP_IMPLAUSIBLE, TIMED_OUT, MODULE_VOLT_IMPLAUSIBLE, CRC_ERROR (never set) | see BMS-REQ-002/-003 |
| Contactor manager | 0…5 | NO_POWER, NEG_FAULT, PRECHARGE_FAULT, POSITIVE_FAULT, MATCH_TIMEOUT, VOLT_MON_INVALID | supply input high, neg input high, child FAULT, voltage match not within 2 s, HV monitor not OPERATING within 2 s |
| Contactor | 0…4 | INIT_CLOSED, UNEXPECTED_CLOSED, UNEXPECTED_OPEN, OPEN_TIMEOUT, CLOSE_TIMEOUT | feedback at start / without command / timeout 1 s |
| Shunt | 0…11 | CAN_INIT_ERROR, TEMP_TOO_HIGH, MAX_CURRENT_EXCEEDED, TIMED_OUT, I/U1/U2/U3/T/W/As/Wh status | see BMS-REQ-005 |
| HV monitor | 0 | INVALID_IN_VOLTAGE | U1 < 10 V while shunt OPERATING |

### C.4 Parameters (`src/settings.h`, persistent data)

| Name | Value | Unit | Used by |
|---|---|---|---|
| CELLS_PER_MODULE / TEMPS_PER_MODULE / MODULES_PER_PACK | 12 / 4 / 8 | – | pack, module |
| PACK_WAIT_FOR_NUM_MODULES | 7 | – | pack INIT → OPERATING |
| PACK_ALIVE_TIMEOUT | 300 | ms | module timeout |
| CMU_MAX_INTERNAL_WARNING_TEMPERATURE | 70 | °C | module fault |
| CMU_MIN/MAX_PLAUSIBLE_VOLTAGE | 2.0 / 5.0 | V | module plausibility |
| CMU_MIN/MAX_PLAUSIBLE_TEMPERATURE | −40 / 80 | °C | module plausibility |
| CMU_MAX_DELTA_MODULE_CELL_VOLTAGE | 5.0 | V | module sum check |
| CMU_CRC_ERROR_THRESHOLD | 3 | – | **unused** |
| ISA_SHUNT_TIMEOUT / ISA_SHUNT_MAX_TEMPERATURE | 100 / 70 | ms / °C | shunt |
| BMS_MAX_DISCHARGE_PEAK_CURRENT | 409 | A | shunt overcurrent (both directions) |
| CONTACTOR_TIMELOOP / TIMEOUT / DEBOUNCE | 20 / 1000 / 100 | ms | contactors |
| CONTACTOR_PRCHG_TIME | 2000 | ms | timed precharge, precharge open delay |
| CONTACTOR_PRECHARGE_MATCH_TIMEOUT_MS | 2000 | ms | voltage match |
| HV_MONITOR_VOLTAGE_MATCH_TOLLERANCE / MIN_INPUT_VOLTAGE | 5 / 10 | V | HV monitor |
| BMS_VCU_TIMEOUT | 300 | ms | VCU timeout flag |
| BMS_LIMP_HOME_DISCHARGE/CHARGE_CURRENT | 50 / 0 | A | FAULT limits |
| SAFETY_LIMIT_CHARGE / DISCHARGE | 4.25 / 1.5 | V | **unused** (BUG-03) |
| OPERATING_LIMIT_CHARGE / DISCHARGE | 4.15 / 2.7 | V | derating cut-off |
| V_MIN_DERATE / V_MAX_DERATE | 3.5 / 4.0 | V | derating start |
| OPERATION_LIMIT_MAX/MIN_TEMP | 60 / −40 | °C | **unused** |
| BALANCE_DELTA_V / MIN_VOLTAGE / MAX_TEMP / OFFSET_V | 0.05 / 3.6 / 50 / 0.03 | V/°C | balancing |
| BMS_OCV_CURRENT_THRESHOLD / SETTLE_TIME | 10 / 1000 | A / ms | **unused** (ECC uses CC_REST_* 10 A / 15 s) |
| BMS_INITIAL_CAPACITY_AH / _WH | 94 / 28980 | Ah / Wh | defaults |
| Persistent (version 13, 16 slots) | energy_initial_Wh, measured_capacity_Wh, b_as, C_as, soh, have_low_anchor, q_low_as, soc_low_anchor, was_above_high_set, contactor_precharge_strategy, contactor_positive_open_current_limit_A | – | console `P` / `E idx value` |

### C.5 Console reference (`src/serial_console.cpp`)

`h`/`?` help · `c` close request · `o` open request · `cs` configure IVT-S (blocking, BUG-14) ·
`s` contactor status · `p` pack status · `mX` module X · `B` BMS status incl. ECC and limits ·
`i` shunt status · `b` toggle balancing (overridden every second by the balancing logic) ·
`vX.XX` balancing target (overridden likewise) · `u` uptime/boot flags · `r` crash report ·
`P` persistent data · `E idx value` change persistent value (stores immediately and rebases the
shunt counter).

### C.6 Open items before the documentation can be final
Q-01 language, Q-03 system context (negative contactor, supplies), Q-05 sign convention, Q-07/-08
protection thresholds, Q-09…-13 fault reactions — these decide the content of chapters 01, 05,
06, 07 and 13.

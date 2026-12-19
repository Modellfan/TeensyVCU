# Technical decisions – TeensyVCU BMS

Only **significant** architecture and technology decisions. No task lists, no repetition of requirements.

Status: `proposed`, `accepted` (confirmed by the owner, or existing implementation knowingly continued), `superseded`. Entries marked "(existing)" were reconstructed from code and git history on 2026-11-09 and still need the owner's confirmation of the reasoning.

## Firmware

## BMS-DEC-001 – Platform Teensy 4.1 with three FlexCAN controllers (existing)
- **Status:** accepted (existing)
- **Requirements:** BMS-REQ-001, -005, -011
- **Decision:** Teensy 4.1 (i.MX RT1062), Arduino framework via PlatformIO, ACAN_T4 driver, one CAN controller per bus: can1 = IVT-S, can2 = BMW i3 CMUs, can3 = VCU, all 500 kbit/s. Pins in `src/settings.h`.
- **Consequences:** buses are electrically separated, so CMU traffic cannot disturb the vehicle bus. The reader drains up to 32 frames per 2-ms call (BUG-13 fixed 2026-12-18).

## BMS-DEC-002 – Cooperative scheduling with TaskScheduler (existing)
- **Status:** accepted (existing)
- **Requirements:** BMS-REQ-001, -005, -008, -012
- **Decision:** one `loop()` with TaskScheduler tasks (2 ms CAN read, 10 ms shunt timeout/HV monitor, 13 ms CMU poll, 20 ms contactors, 100 ms state machine and messages, 1000 ms SOC/limits/balancing); shunt frames are read in every loop pass.
- **Consequences:** any blocking call stops all supervision; the only one, console `cs`, is allowed only with the contactors open and restarts the frame timeouts and the scheduler timing afterwards (BUG-14, 2026-12-19); there is no watchdog (BUG-28). Timing is reproducible on the PC (the real TaskScheduler compiles on the host).

## BMS-DEC-003 – IVT-S U3 shunt with results little-endian and sign "charge positive" (existing)
- **Status:** accepted (existing) – sign convention under review (Q-05)
- **Requirements:** BMS-REQ-005, -012
- **Decision:** IVT-S default IDs 0x521…0x528, cyclic results configured once by console `cs` (little-endian payload); the firmware flips the sign so that charge current is positive; the As counter is rebased in software (`resetAs()`).
- **Consequences:** this charge-positive sign is the CAN convention (BMS-DEC-020); after a BMS start the first As counter value is the zero point (BUG-37, 2026-12-19), so a BMS-only reset restarts at the stored SOC and loses only the charge counted since the last store.

## BMS-DEC-004 – BMW i3 CMU protocol with learned per-ID CRC table (existing)
- **Status:** accepted (existing)
- **Requirements:** BMS-REQ-001, -002
- **Decision:** CRC-8/SAE-J1850 over the 7 data bytes with a per-ID final XOR from a learned table; IDs not in the table are not checked; CRC errors are counted but are not a fault (commit 92d4573); only a valid frame refreshes the module timeout (BUG-11, 2026-12-18), so a CMU sending only corrupt frames times out.
- **Consequences:** the table is affine in the ID bits; the ID-4 values (0x1x4) were computed and added (BUG-10, 2026-12-18), they are not confirmed on a real CMU.

## BMS-DEC-005 – Enhanced coulomb counting with persistent offset model (existing)
- **Status:** accepted (existing)
- **Requirements:** BMS-REQ-017, -018, -019
- **Decision:** model q = b + C·SOC, OCV anchors below 20 % and above 80 % SOC, values stored rebased to the shunt counter in a 16-slot EEPROM ring with record CRC and version 13.
- **Consequences:** no SOC without stored data (BUG-07, fixed by BMS-DEC-011); constants deviated from the documented pseudocode (document aligned 2026-12-16).

## BMS-DEC-010 – OCV rest criterion: |I| < 10 A for 60 s in every vehicle state
- **Status:** accepted (owner, 2026-12-16; resolves Q-34)
- **Requirements:** BMS-REQ-017, -018
- **Decision:** the OCV counts as valid after 60 s with |I| < 10 A (was 15 s). The current threshold stays 10 A. The rest timer runs in every vehicle state in which the BMS is powered; there is no OCV from the time the vehicle is off.
- **Alternatives:** 15 s (OCV still relaxing: anchor 1–4 % off in the model); 120–300 s or < 2 A (more accurate, but rarely reached with the vehicle switched on, so the SOC would hardly ever be corrected); only STANDBY/CHARGE (fewer chances).
- **Consequences:** fewer, better OCV samples; residual relaxation error remains (cell relaxation not measured, pack model R1/τ assumed). Revisit with a measured relaxation log.

## BMS-DEC-011 – SOC/SOH learning driven by the measured OCV
- **Status:** accepted (owner, 2026-12-16; resolves Q-17)
- **Requirements:** BMS-REQ-017, -018
- **Decision:** the low/high regions and the low anchor use the OCV SOC (`soc_ocv`), not the counted SOC. Outside the low region the offset `b` is corrected only when OCV and count differ by more than 5 % (until < 0.5 %). The capacity is updated once per cycle (anchor cleared after the update) with weight α = 0.25. Constants stay as in the code (`b_frac` 1.5, step 1 % of C per second); the ECC document follows the code.
- **Alternatives:** gating on `soc_cc` as in the original pseudocode (a wrong estimate never corrects itself, BUG-07/-38); update every second (one bad OCV sample overwrites C, BUG-24); α = 0.1 (robust but ~20 cycles to follow a change); correcting `b` at any deviation (SOC jitter in the flat middle of the OCV curve).
- **Consequences:** fresh start and drifted SOC are corrected after a rest; SOC can jump by up to a few % when a correction runs (rate ≤ 1 % of C per second). The quality of every correction now depends fully on the OCV table (BUG-02, fixed on `sil/soc-soh`, was a precondition) and on the rest criterion (BMS-DEC-010).

## BMS-DEC-012 – Current limit chain, minimal version
- **Status:** accepted (owner, 2026-12-16; resolves Q-08, Q-16 and the limp-home part of Q-10)
- **Requirements:** BMS-REQ-013
- **Decision:** every 100 ms: continuous-current table from the coldest sensor × cell-voltage derating × high-temperature derating from the hottest sensor (100 % up to 45 °C, linear to 0 A at 60 °C) → 0 A when the cell data are implausible (pack not OPERATING, temperature outside −40…80 °C, cell voltage outside 0.5…5 V) → state selection (OPERATING: chain; FAULT: charge 0 A; INIT/SHUTDOWN: 0 A) → rate limiter (on a state change the new value at once; within a state a lower limit at once, a higher limit with ≤ 20 A/s) → discharge = max(…, 50 A) in every state (hard limp-home floor, owner decision 2026-12-16, resolves Q-36) → 0x41C. The continuous (not peak) table is sent.
- **Alternatives:** the full chain of `BMS Calculation.md` with the RMS/EMA limiter (`Operating Current Limiter.tex`) and the dynamic voltage limit from R0 (more parameters still open); sending peak limits (no thermal limit over time without the RMS limiter); limp home only with valid cell data, or no limp home (safer, but no limp-home drive without cell data).
- **Consequences:** the VCU gets usable limits for the first time, right after start-up. The VCU may always draw 50 A discharge, also with empty cells (2.7 V), above 60 °C or without cell data (owner accepts this risk). Peak power is limited to the continuous value until the RMS limiter exists. Sentinel values of the pack helpers can no longer reach the table.

## BMS-DEC-014 – OCV only from settled voltages; start-up rest
- **Status:** accepted (owner, 2026-12-16; result of the state-of-the-art comparison, `documentation/Enhanced_Coulomb_Counting.md`)
- **Requirements:** BMS-REQ-017, -018
- **Decision:** in addition to BMS-DEC-010 the OCV counts only when the cell voltages have settled: the mean of the newest 5 and of the oldest 5 samples of a 30 s window (lowest and highest cell, 1 Hz) differ by ≤ 2 mV. Right after start-up, as long as no current ≥ 10 A has flowed, a settled voltage over the first 30 s means a long rest while the BMS was off, and the OCV counts after 30 s instead of 60 s. Not done: an age limit for the low anchor (Q-35, owner: not wanted) and separate OCV tables for charge and discharge (no measured data).
- **Alternatives:** start-up rest from the Teensy RTC (needs a coin cell at VBAT; off-time known exactly); a longer fixed rest time (fewer corrections).
- **Consequences:** a relaxing voltage after a load (model: ~90 s after 100 A) no longer gives a wrong anchor; a BMS restart during a short stop is not taken for a long rest if the voltage still moves. With CMU noise above ~2 mV the OCV would never count: check the noise on the vehicle before relying on it.

## BMS-DEC-013 – The BMS never opens the contactors on its own because of a fault
- **Status:** accepted (owner, 2026-12-16; resolves Q-09, the contactor part of Q-10 and Q-14)
- **Requirements:** BMS-REQ-009, -011, -014, -016
- **Decision:** BMS faults (cell data lost, cell voltage/temperature limits, shunt fault, VCU timeout) and contactor faults detected while the contactors are closed are reported (DTC, BMS FAULT, limits per BMS-DEC-012); the coils stay on. The contactors open only on the VCU's open request (normal opening, current check); after a fault while closed the manager then goes to FAULT and does not close again. Faults during closing, opening or while open still switch the coils off.
- **Alternatives:** open on safety limits or after a timeout when the current is low (protects the cells, but opening while the motor turns destroys the motor/inverter); open outside DRIVE only.
- **Consequences:** the cell protection relies on the VCU reacting to the fault and the limits; the BMS has no last-resort isolation of its own. A stuck or crashed VCU leaves the contactors closed. Welded contactors are still detected on opening.

## BMS-DEC-015 – Energy counters since BMS start, not stored (#123)
- **Status:** accepted (owner, 2026-12-17)
- **Requirements:** BMS-REQ-026
- **Decision:** the amount comes from the IVT-S Wh counter (absolute, 100 ms): the change since the previous Wh frame, taken modulo 2^32 so the signed 32-bit counter may wrap. The power frames (20 ms) integrated within that interval only split it: the change is shared in the ratio of their charged and discharged parts, all to one side if they show one direction only; both parts stay ≥ 0 and their difference equals the change. A change larger than 650 kW × interval + 10 Wh is a shunt restart and is not counted (only the power-frame energy of that interval is). Without Wh frames for 1 s the power frames are counted alone and the next Wh frame becomes a new reference. Totals in double precision, never reset. The BMS sends both in the new frame 0x420 (1 Hz, 2 × uint24 in 0.01 kWh, counter, CRC). Nothing is written to EEPROM; the mVCU keeps the trip state and detects a BMS restart by a decreasing counter.
- **Alternatives:** power frames alone (simpler, but every lost frame loses its energy); the Wh counter alone split by the sign of its change (up to 1 Wh in the wrong counter at every direction change); store the totals in the EEPROM record (survives restarts, but a power loss between two saves loses energy, the record layout needs a migration, and more flash writes); periodic saves (flash wear); extend 0x41E (no free bytes).
- **Consequences:** no persistence code and no EEPROM format change. A restart is missed only if both counters after the restart already exceed their last values before the mVCU sees a frame; the energy of the BMS start-up seconds before the first frame is included in the new counters. The receiver contract is part of `CAN_Message_Packing.md`; the mVCU must implement it (tracked in Modellfan/esp32VCU#46, umbrella eBoxster#58). 0x420 is free on the local BMS/mVCU sources (only the unused VW PQ codec in esp32VCU names it); no full vehicle-bus audit.

## BMS-DEC-020 – CAN sign convention and cycle of 0x41D/0x41E (#92, #105)
- **Status:** accepted (owner, 2026-12-18; answers Q-05, Q-06)
- **Requirements:** BMS-REQ-012, -021
- **Decision:** current, power and averaged energy per hour on CAN are positive for charge and negative for discharge, as in SAE J1939 SPN 5920 (HV battery current) and as the firmware already sends; the documentation and DBC follow the code. 0x41D and 0x41E stay at 10 Hz (documentation changed from 1 Hz).
- **Alternatives:** discharge positive (would break the Zombie-Slave charge-done check `actualCurrent < charge_done_current`); 0x41D/0x41E at 1 Hz (esp32VCU marks them stale after 500 ms; BMS state would reach the receivers later).
- **Consequences:** the HMI remaining time was swapped (time to full while discharging) and is fixed. esp32VCU comments "+ discharge" in `battery_messages.h` are wrong and must follow. Bus load on the separate battery bus stays 2 frames per 100 ms higher than documented before.

## BMS-DEC-019 – Opening without a valid current (#90, BUG-06)
- **Status:** accepted (owner, 2026-12-18; answers the open part of Q-14)
- **Requirements:** BMS-REQ-008, -016
- **Decision:** the current is valid while current frames without status error arrive (at most 100 ms old), independent of the shunt state: a shunt FAULT for overcurrent or temperature still has a live current and the 2-A gate applies (owner, 2026-12-18: opening under a measured high current must never happen). With a valid current the 2-A gate applies without a time limit. Without a valid current the BMS never opens (owner, 2026-12-18: "never open is the safe state in a fault"): the contactors open when the measurement returns at ≤ 2 A, or with Kl.15v. The BMS state stays FAULT (BMS-DEC-017).
- **Alternatives:** validity = shunt OPERATING (rejected: after an overcurrent fault it would open under the measured current); open 1 s after the request without a valid current (rejected by the owner: opening without knowing the current); open at once; substitute current from the VCU (new CAN signal, changes in Zombie-Slave).
- **Consequences:** after a complete loss of the current measurement the contactors stay closed until the measurement returns or Kl.15v goes off; the latter can open under load if the VCU has not stopped it. The BMS reports the fault (DTC shunt fault, BMS FAULT).

## BMS-DEC-018 – Cell protection: warning and fault levels, CAN signals (#87)
- **Status:** accepted (owner, 2026-12-17; answers Q-07, Q-08 high-temperature part)
- **Requirements:** BMS-REQ-014, -015, -016
- **Decision:** evaluated every 100 ms while the pack is OPERATING, each level debounced 1 s:

  | Level | Condition | Reaction |
  |---|---|---|
  | over-voltage warning | highest cell > 4.15 V | 0x41C byte 6 bit 4; charge 0 A (existing derating) |
  | over-voltage fault | highest cell > 4.25 V | DTC bit 7 `DTC_BMS_CELL_LIMIT`, BMS FAULT |
  | under-voltage warning | lowest cell < 2.70 V | 0x41C byte 6 bit 5; discharge at the 50 A floor (existing) |
  | over-temperature warning | hottest sensor > 60 °C | 0x41C byte 6 bit 6; 0 A / 50 A (existing) |
  | over-temperature fault | hottest sensor > 65 °C | DTC bit 7, BMS FAULT |

  Warnings clear when the condition is gone; faults are latched (BMS-DEC-017). Under-voltage is never a fault: a latched fault would forbid closing and therefore recharging the pack. The contactors stay closed (BMS-DEC-013).
- **Alternatives:** warning bits in a new frame (more bus load, receivers need a new ID); under-voltage fault at 2.5 V (blocks recharging until a restart); fault at 4.20 V (too close to the 4.15 V charge end).
- **Consequences:** receivers (Zombie-Slave, esp32VCU) must decode byte 6 bits 4-6 and DTC bit 7; until then Zombie-Slave sees only the nonzero DTC. The 1-s debounce is not confirmed against the cell datasheet. Undertemperature (charging below 0 °C) stays with the table (Q-08); bit 7 of byte 6 is reserved for it. The CMU plausibility limit for cell voltage is lowered from 2.0 V to 1.5 V (`SAFETY_LIMIT_DISCHARGE`, Q-39): only below 1.5 V does a reading count as implausible (module FAULT → BMS FAULT); between 1.5 and 2.7 V the pack stays chargeable.

## BMS-DEC-017 – A BMS fault is left only by a restart
- **Status:** accepted (owner, 2026-12-17; final, not to be asked again)
- **Requirements:** BMS-REQ-016, -009, -022
- **Decision:** BMS FAULT and contactor-manager FAULT are latched. There is no automatic recovery, no recovery by VCU command and no reset command; only a restart of the BMS (power cycle) leaves FAULT. Not affected: the shunt's internal recovery (BMS state stays FAULT) and the withdrawn shutdown request (SHUTDOWN is not a fault, BUG-43).
- **Alternatives:** recovery per fault (Q-12), recovery after the cause is gone, reset by VCU command.
- **Consequences:** BUG-18 (#102) is closed by design. Short events that are reported as faults block HV until the next restart, so the fault detection itself must not trigger on normal states (e.g. negative contactor open without HV demand, BUG-09/#93).

## BMS-DEC-016 – Firmware version in a 1-Hz info frame (#125)
- **Status:** accepted (owner, 2026-12-17)
- **Requirements:** BMS-REQ-012
- **Decision:** the version number is defined once in `src/version.h` (replaces the two conflicting `VERSION` macros 1.0/2.0) and raised by hand for releases; the PlatformIO pre-script adds the git commit (8 hex digits) and a dirty flag at build time. Sent in 0x421 at 1 Hz without counter/CRC; the serial console prints the same.
- **Alternatives:** version from a git tag (no tags exist yet; the script can be changed later); only the git hash (no readable release number); console only (receivers cannot show it); extend 0x41E (no free bytes).
- **Consequences:** every release must raise `src/version.h`; the SIL build has no git information and reports the hash as unknown. Receivers (Zombie-Slave, mVCU) need the new frame in their DBC/decoder to display it.

## BMS-DEC-006 – Contactor control: BMS switches precharge and positive, negative is external (existing)
- **Status:** accepted (existing) – reasoning to be confirmed (Q-03)
- **Requirements:** BMS-REQ-007…-010
- **Decision:** BMS drives precharge and positive coils (active HIGH) and reads all auxiliary contacts (active LOW); the negative contactor and the coil supply are only monitored. The negative contactor coil is on Kl.15v (owner, 2026-12-17; corrects the #127 note "condition_out"): it is closed whenever Kl.15v is on (relay R1 via Zombie-Slave `vcu_out`, or the ignition), i.e. in every Zombie-Slave state except SLEEP, and opens only when Kl.15v goes off, together with the BMS supply. Precharge strategy selectable (timed 2 s / voltage match) and persisted; default timed.
- **Consequences:** the BMS cannot isolate the pack completely on its own. Coil plus is on fuse S1 from Kl.15v (relay or ignition, same rail as the BMS); coil minus runs through the BMS low-side driver and in parallel through the SDU low-side driver (owner, 2026-12-17): a contactor opens only when both release, so while the SDU is active the BMS cannot open it. The SDU never releases its drivers (owner, Q-38); a re-close without precharge after a coil supply loss (BUG-42) is accepted (see `documentation/FMEA_contactor_dropout.md`). Negative open without HV demand is normal and must not latch a fault (implemented 2026-12-17, BUG-09); a close request waits up to 1 s for the negative contactor without precharging, then FAULT. The precharge relay remains closed throughout normal HV operation by owner choice. Physical BMS/IVT supply and wake wiring remain open (Q-03).

## BMS-DEC-007 – Move contactor telemetry out of the SDO identifier range
- **Status:** accepted (owner reviewed and approved, 2026-12-16)
- **Requirements:** BMS-REQ-012; BUG-38 / GitHub #124.
- **Context:** The former contactor telemetry identifier overlaps OpenInverter's SDO request for node 1. Local `libopeninv/src/cansdo.cpp` routes that identifier to `ProcessSDO`; this proves conflicting routing, not that a telemetry payload successfully writes a parameter.
- **Decision:** Use the next identifier in the BMS status block, as specified in `CAN_Message_Packing.md`. Retain payload and period and send no old-ID compatibility copy. The local TeensyVCU, Zombie-Slave, esp32VCU and libopeninv sources showed no competing sender on the selected identifier; this is not a complete vehicle-bus allocation audit.
- **Alternatives:** Changing the SDO node ID would move the conflict and require device configuration changes. Disabling SDO filters would break diagnostics and would not remove the BMS's conflicting transmission.
- **Consequences:** Update diagnostic DBCs/receivers together with the sender. Zombie-Slave's SDO registrations remain unchanged; its BMS parser has no consumer for the supplementary telemetry, so adding an unused hardware filter or new control behaviour is unnecessary. Actual vehicle reception remains to be checked.

## BMS-DEC-008 – U1 pack-voltage source with separate CMU cross-check (#122)
- **Status:** accepted (owner reviewed and approved, 2026-12-16)
- **Requirements:** BMS-REQ-012, -025; BUG-39.
- **Decision:** Use IVT-S U1 for CAN pack voltage and HMI power. Keep the existing available-module sum for diagnostics; compare after first pack OPERATING, even if modules later fault. U1 has independent status/range/freshness checks. Retain the last accepted numeric value with explicit invalid DTC rather than transmit an undocumented sentinel or fall back to a partial CMU sum. Defaults and DTC semantics live in the CAN specification / settings.
- **Alternatives:** The old available-module sum under-reports physical series voltage on CMU loss. A CMU fallback reintroduces that failure. A new numeric sentinel would require every consumer to change its numeric decoder.
- **Consequences:** No new BMS control reaction from these bits; downstream software may treat any DTC as a fault (Zombie-Slave already does). Missing comparison inputs reset pending debounce but preserve a confirmed mismatch until agreement can actually be checked. Fresh zero volts is a valid raw U1 measurement, separate from HV-monitor precharge validity. U2 remains the DC-link/precharge measurement and is not expected to match before precharge.
- **Timing:** Use a direct absolute comparison with tolerance and a configurable debounce timer. Nominal CMU staggering is much shorter than the configured debounce. A history buffer would add state and tuning complexity without resolving CAN backlog; it is unnecessary for this diagnostic. Continuous load changes can still cause disagreement; tuning requires vehicle review. Raising tolerance above an entire module voltage would hide the reported symptom.
- **Limits:** This addresses voltage reporting/diagnostics, not why the vehicle loses CMUs. Wiring, CAN reader throughput and other channels' freshness (#117) remain open. No SIL/hardware verification for this change at the owner's request.

## BMS-DEC-009 – Owner power-sequence and fault policies (#127)
- **Status:** accepted owner policies; documentation transfer prepared for review, 2026-12-16.
- **Source:** [owner answers in #127](https://github.com/Modellfan/TeensyVCU/issues/127#issuecomment-7776553882).
- **Requirements:** BMS-REQ-006…-011, -016, -022, -024.
- **Decision:** On VCU timeout only flag it; the contactors keep their state (changed during the `sil/soc-soh` merge 2026-12-16, see BMS-DEC-013; the #127 answer "go idle, open at low current" is superseded). Never add a timeout that hard-opens under load. Keep the existing default 2-A opening gate and 50-A discharge / 0-A charge limp-home. Choose fault recovery individually. Retain selectable precharge strategies and the permanently closed precharge relay during HV operation. Keep the watchdog off because reset drops the coils. The 12-V undervoltage interlock belongs to Zombie-Slave LVDU ([#58](https://github.com/Modellfan/Zombie-Slave/issues/58)), not this BMS.
- **Consequences:** Earlier draft forced-opening/watchdog-reset proposals are superseded. These policies do not constitute a complete fault table or power sequence; the unconditional negative-open fault was fixed separately (BUG-09, 2026-12-17). No firmware change is made by this documentation transfer.
- **Added 2026-12-17 (owner, #127):** the BMS closes only while OPERATING (never in INIT, FAULT, SHUTDOWN); a withdrawn shutdown request is a normal start attempt (SHUTDOWN → INIT). BMS and IVT-S are on Kl.15v; power path and wake sources in Q-03.
- **Open:** exact idle behaviour; safe handling of unknown current; startup close prerequisites, fault-specific recovery, and reset/shutdown sequencing. The current shutdown bit stores data/sets state but does not itself establish that contactors are open.

## Test infrastructure

## XIL-DEC-001 – SIL by compiling the unchanged firmware for the PC
- **Status:** proposed (implemented 2026-11-09)
- **Requirements:** XIL-REQ-001, -002
- **Context:** bugs in protection logic, timing and CAN encoding can only be found reliably when the real code runs against realistic devices.
- **Options:** A: compile `src/` with g++ as a DLL against stubs of Arduino/ACAN_T4/EEPROM and drive it from Python through a small C ABI (time, CAN queues, pins, serial, EEPROM, probes); B: re-implement the logic in Python (no evidence for the real code); C: QEMU/Renode emulation of the i.MX RT1062 (exact, but no ready Teensy 4.1 model, slow, much effort).
- **Decision:** A. `src/` is compiled unchanged; the real TaskScheduler from `.pio/libdeps` is used when present. Virtual time: 100 µs per `loop()` pass, busy waits and `delay()` advance time and keep the models running.
- **Consequences:** no instruction timing, interrupt or flash behaviour; Teensy start-up is modelled as a 300 ms boot delay. One DLL copy per instance gives fresh static state per test. About 1.5–2× real time on this PC.

## XIL-DEC-002 – Python models and a generic bench framework
- **Status:** proposed
- **Requirements:** XIL-REQ-003…-008
- **Decision:** devices (IVT-S, BMW i3 CMUs, VCU) and physics (cells, thermal, HV circuit with contactors, precharge, DC link) are Python nodes with declared parameters (set points and fault injections). The framework `xil/xilbench` knows nothing about this BMS; the project adapter is `xil/teensy_bms`. The framework is a separate Python package with its own README/requirements so it can move to its own repository.
- **Consequences:** model accuracy is limited (assumptions listed in `xil/teensy_bms/README.md`); every new ECU needs its own adapter (build spec, probes, models, layout).

## XIL-DEC-003 – Hardware CAN access through channel strings (GVRET, SLCAN, python-can)
- **Status:** proposed
- **Requirements:** XIL-REQ-004, -005
- **Decision:** every logical bus is either virtual or mapped to a hardware channel: `gvret:COMx#n` / `gvret-tcp:host:port#n` (own implementation, multi-bus), `slcan:COMx` / `canivore:<n>` (own SLCAN implementation compatible with the CANivore tool, incl. CAN FD frame syntax), any python-can interface (`pcan:…`, `kvaser:…`). As soon as one bus uses hardware the bench runs in real time.
- **Consequences:** the same configuration file switches between SIL, HIL (real Teensy) and mixed set-ups (simulated Teensy against a real VCU). Digital IO of the real Teensy (contactor coils/feedback) is not yet connected in HIL (Q-21).

## XIL-DEC-004 – Web dashboard generated from a layout
- **Status:** proposed
- **Requirements:** XIL-REQ-007
- **Decision:** FastAPI + WebSocket (5 Hz), static vanilla-JS page without build step; the project supplies a layout (tabs with panels: schematic SVG with data bindings, tables, charts, heatmaps, CAN trace, console, parameter/fault controls).
- **Consequences:** no CDN at run time (works offline); charts are simple canvas plots. Exception, vendored locally: elkjs 0.9.3 (EPL-2.0) for the layout of the state charts (XIL-DEC-007).

## XIL-DEC-005 – Task trace by instrumenting a copy of the scheduler library
- **Status:** proposed (implemented 2026-11-09)
- **Requirements:** XIL-REQ-012
- **Context:** an AUTOSAR-style timing view needs start and end of every task run; `src/` must stay unchanged.
- **Options:** A: copy TaskScheduler at build time and wrap the callback call in `Scheduler::execute()` with hooks into the harness; B: wrap callbacks via macros in `src/` (changes the firmware); C: sample `millis()` per loop pass (no task identity).
- **Decision:** A. Text patch in `xilbench/tasktrace.py`; if the library layout is unknown the original library is used and the view stays empty. Task names come from the DLL symbol table (`nm`).
- **Consequences:** activation and period follow the real scheduler in virtual time; CET is host time, not target timing. Target timing needs measurements on hardware (Q-33).

## XIL-DEC-006 – Server-side change-based recorder
- **Status:** proposed (implemented 2026-11-09)
- **Requirements:** XIL-REQ-013
- **Decision:** the bench samples all signals every 20 ms and stores only changes; parameter sets are stored at their exact time; selected signals (state machines) are read every 1 ms tick through single-probe reads. In memory (5 runs, 1 h each), CSV export.
- **Consequences:** complete and independent of the browser. Extended to disk storage, playback and re-runs by XIL-DEC-008.

## XIL-DEC-007 – State charts laid out with ELK
- **Status:** proposed (implemented 2026-11-09)
- **Requirements:** XIL-REQ-014
- **Options:** A: elkjs (layered layout with hierarchy, edge labels, spline routing); B: dagre (no superstates, no longer maintained); C: Mermaid state diagrams (fixed styling, no live animation); D: hand-placed coordinates (previous version, does not scale).
- **Decision:** A, rendered as own SVG in Stateflow style. Chart models live in the project adapter (`teensy_bms/web/sl_charts.py`).
- **Consequences:** 1.6 MB vendored file; chart models must follow `src/` – TC-XIL-06 finds observed transitions missing in the model.

## XIL-DEC-008 – Run store on disk, playback from the recording, re-run instead of snapshots
- **Status:** proposed (implemented 2026-11-09)
- **Requirements:** XIL-REQ-015
- **Context:** results must be rewindable; the owner wants all signals and CAN frames recorded by default, not in git.
- **Options:** A: own append-only files per run (fixed-size binary records + JSONL), export to MDF4/BLF/ASC on demand; B: write MDF4 directly (needs asammdf at run time, no append after a crash); C: SQLite (slower inserts, larger files). For "continue from t": D: re-run from the start state with the recorded inputs; E: snapshot the firmware memory (DLL data/bss, heap, harness state; fragile, DLL-specific).
- **Decision:** A and D. Records are in time order, so windows are found by binary search; playback is server-side per browser window over the existing websocket (same message format, so every view works unchanged).
- **Consequences:** about 400 MB/h (drive cycle: task runs 175, signals 140, CAN 80 MB/h), limit 50 runs / 5 GB; standard formats via export. Re-runs need a deterministic bench: all models must reset to the same state (shunt noise is reseeded on reset, bus load is reset), inputs must go through `Bench.set` / `write_console` (test code that changes nodes directly is not recorded; the comparison then reports the first difference). Runs with real hardware are marked not reproducible. Re-run time grows with the branch time (~0.6 s per simulated second).

# Open questions – to be decided step by step

Collected during the night run 2026-11-08/09. Order = suggested order for tomorrow: the first
blocks unblock most of the others. Each question: context → options → **my recommendation**.
Answers go into `REQUIREMENTS.md` / `DECISIONS.md` (status → approved/accepted).

---

Owner answers transferred on 2026-12-16 from
[#127](https://github.com/Modellfan/TeensyVCU/issues/127#issuecomment-7776553882).
Answered policy and remaining hardware/behaviour questions are distinguished below.

## Block 1 – Ground rules (5 min)

**Q-01 Documentation language.** The repository is English; the RE-light skills and the other
projects (esp32VCU, …) are German. → (a) English everywhere (skills stay German), (b) German
like the other projects. **Recommendation: (a)**, because code, comments and existing docs are English.

**Q-31 How do we proceed with fixes?** Nothing in `src/` was changed and nothing is committed.
→ (a) branch `xil-bench` with everything from tonight as one commit, then one branch/PR per bug
group; (b) commit to master. **Recommendation: (a)**; first PR = bench + docs only.

**Q-22 Name, place and licence of the generic framework** (`xil/xilbench`). → name ok?
own repo `Modellfan/xilbench` now or later? licence: GPL-3.0 (like TeensyVCU) or MIT (like
canivore-py-test-tool)? **Recommendation:** keep in this repo until the API settled (2–3 weeks),
then move; MIT if you want to reuse it in non-GPL projects.

## Block 2 – System facts the models and requirements depend on (10 min)

**Q-02 Pack configuration.** Model: 7 modules, CMU IDs 0,1,2,3,5,6,7 (no ID 4), derived from
the CRC table and `PACK_WAIT_FOR_NUM_MODULES 7`. Correct? Will an 8th module ever come? (BUG-13 fixed 2026-12-18; an
8-module pack is read without loss in SIL.)

**Q-03 Negative contactor and supplies – answered (2026-12-17).** From the fuse box schematic
(rev 1.0, 2025-04-10) and Zombie-Slave `include/lvdu.h`:
- BMS (fuse S5 "FU_BMS"), contactor coil plus (S1 "FU_Contactor") and Zombie-Slave (S16 "FU_sVCU")
  are all on **Kl.15v** = relay R1 or ignition Kl.X through diode U18. R1 is driven by Zombie-Slave
  `vcu_out` (SG_VCU_Out), SG_TCU_Trig or SG_FOCCCI_Trig.
- `vcu_out` is on in every vehicle state except SLEEP. Power-down: STANDBY for 10 s without balancing
  (or 12 V low, or ERROR with ignition off) -> FORCE_VCU_SHUTDOWN: 0x437 byte 1 = 1 for
  `LVDU_force_vcu_shutdown_delay` (1000 ms) -> SLEEP: `vcu_out` off. Kl.15v and the BMS stay powered if
  the ignition is on or the TCU/FOCCCI trigger holds R1.
- Wake: ignition, TCU or FOCCCI trigger switch Kl.15v on; Zombie-Slave goes SLEEP -> STANDBY at once and
  holds R1 through `vcu_out`.
- Coil minus runs through the BMS and in parallel through the SDU low-side driver (owner); the
  emergency switch only puts the SDU into emergency mode.
- IVT-S: same supply as the BMS (owner, 2026-12-17).
- Negative contactor coil: on Kl.15v (owner, 2026-12-17), not on `condition_out` as noted in #127.
  `condition_out` (SG_Cond) switches relays R4-R6: 12Vext, pumps, valves, thermal control, DC/DC,
  charger.

**Q-04 VCU.** Is the partner a ZombieVerter with a custom BMS module for 0x437/0x41A…0x41E?
Which firmware/branch? Does it react to the limits in 0x41C? (Today they are 0 A, BUG-01 – does
the car still drive, i.e. the VCU ignores them?)

**Q-25 Real CMU behaviour.** Can you record a battery-bus trace (ASC/CSV, start-up + 10 s run,
ideally with balancing) with the CANivore tool? Then I validate the CMU model (answer timing,
start-up frames, counters).

## Block 3 – Interface conventions (5 min)

**Q-05 Sign convention on CAN – decided 2026-12-18 → BMS-DEC-020 (charge positive, SAE J1939; documentation follows the code).** Code: charge positive (IVT-S sign flipped). Documentation:
discharge positive. → (a) change code to "discharge positive" (as documented), (b) change the
documentation. **Recommendation: (a)** only if the VCU side is adapted at the same time —
which side is cheaper to change?

**Q-06 Cycle time of 0x41D/0x41E – decided 2026-12-18 → BMS-DEC-020 (10 Hz, documentation follows the code).** Documented 1 Hz, sent 10 Hz. **Recommendation:** follow
the documentation (1 Hz) unless the VCU display needs 10 Hz.

**Q-24 DBC.** Shall I generate `docs/dbc/bms_vcu.dbc` (and IVT-S, CMU) from the documentation,
for SavvyCAN and the ZombieVerter side? **Recommendation:** yes.

## Block 4 – Safety reactions (the important block, 20–30 min)

**Q-07 Cell voltage limits and reactions – decided 2026-12-17 → BMS-DEC-018.** Proposal accepted with fault 4.25 V and no under-voltage fault (warning only). Original proposal:
| Level | Charge side | Discharge side | Reaction |
|---|---|---|---|
| derate | 4.00 → 4.15 V | 3.50 → 2.70 V | linear (exists) |
| warning | > 4.15 V for 1 s | < 2.70 V for 1 s | limit 0 A in that direction, warning bit on CAN |
| fault | > 4.20 V for 1 s | < 2.50 V for 2 s | fault, open contactors (when current low / after T) |
Datasheet values (Samsung SDI 94 Ah): please confirm the safety limits (settings.h has 4.25 / 1.5 V).

**Q-08 Temperature limits.** *Partly decided 2026-12-16 → BMS-DEC-012: hottest sensor derates 45 → 60 °C to 0 A; 2026-12-17 → BMS-DEC-018: warning > 60 °C, fault > 65 °C. Open: charging below 0 °C only per table?* Charging below 0 °C: limit from table only, or forbidden? High
temperature: derate from 45 °C, 0 A at 60 °C, fault at 65 °C? Use hottest sensor for high-T
limits (proposal in BMS-REQ-013)?

**Q-09 VCU timeout – decided 2026-12-16 → BMS-DEC-013.** Flag only; the contactors keep their
state, also at low current (owner decision during the `sil/soc-soh` merge; supersedes the
idle/open-at-low-current answer in #127). The earlier forced-open proposal is withdrawn.

**Q-10 Fault reactions – partially answered.** Contactor part decided → BMS-DEC-013: the BMS
never opens on a fault, only the VCU opens. Limp home decided → BMS-DEC-012 / #127: ≥ 50 A
discharge in FAULT also without cell data, 0 A charge. Still open: individual fault
recovery/exceptions, closing prerequisites (close requests only in BMS OPERATING?) and
console-command permissions in the vehicle.

**Q-11 Opening under load – answered.** Retain the current gate (default 2 A);
never force opening merely because a timer elapsed (BMS-REQ-008, BMS-DEC-009).
The earlier forced-open proposal is withdrawn; stale/unknown current remains Q-14.

**Q-12 Fault latching/reset – answered (owner, 2026-12-17).** No recovery after a fault without a
restart (BMS-DEC-017). Final; not to be asked again.

**Q-13 Precharge – policy answered, hardware facts open.** Strategies remain
selectable/persistent; precharge stays closed during normal HV operation
(BMS-DEC-006/-009). Still open: real resistor rating, DC-link capacitance,
load enables during precharge and review of timed-precharge limitations (#101).

**Q-14 Shunt fault/current invalidity – decided 2026-12-18 → BMS-DEC-019** (without a live current the BMS never opens). While closed the BMS does not
open on a shunt fault (BMS-DEC-013; limits per BMS-DEC-012). Still open: how to release a VCU
open request when the measured current is frozen or unavailable (#90, BUG-06). The former
proposal to open after 2 s is withdrawn (no forced opening under load).

## Block 5 – Estimation and display (10 min)

**Q-15 SOC initialisation.** Proposal: if no valid persistent data or |SOC_cc − SOC_ocv| > 10 %
after ≥ 30 min rest (or at start-up after the shunt's first 15 s rest): set SOC from OCV.

**Q-16 Current limit chain.** *Decided 2026-12-16 → BMS-DEC-012: minimal chain now, continuous limits in 0x41C, ramp up 20 A/s; RMS/EMA limiter and dynamic voltage limit later.* Implement the full chain from `BMS Calculation.md` +
`Operating Current Limiter.tex` now, or first a minimal version (table × derating, min with
limp-home, rate limit)? Send continuous or peak limits in 0x41C?

**Q-17 ECC constants.** *Decided 2026-12-16 → BMS-DEC-011: code constants, once per cycle with α = 0.25, regions on soc_ocv, mid correction > 5 %.* Code (b_frac 1.5, step 0.01, SOH ≤ 1.5) or documentation (0.10, 0.001,
≤ 2.0)? Capacity update once per cycle instead of every second? If once per cycle with α = 0.1,
the BMS-REQ-018 acceptance (SOH 0.85 ± 0.05 after one cycle) must change (e.g. after N cycles).
Gate the anchors on soc_ocv instead of soc_cc (BUG-07, BUG-40)?

**Q-34 Rest criterion for OCV.** *Decided 2026-12-16 → BMS-DEC-010 (60 s, 10 A, every state); a relaxation log is still welcome.* |I| < 10 A for 15 s (code). With the pack model's relaxation
(0.4 mΩ, τ 20 s, not measured) the low anchor after a 100 A discharge dips to 12.6 % at true
15 % and recovers to 13.7 % after 60 s (U TC-SOC-10). Real i3 cells relax over minutes. Measure the
relaxation once on the car (voltage log after a drive) and choose rest time / threshold from it?

**Q-18 Shunt counter across BMS resets – decided 2026-12-19 (owner): not stored.** The first
counter value after the BMS start is the zero point (BUG-37); charge since the last store is lost.

**Q-19 HMI values.** Remaining energy = SOC × learned capacity Wh? Time = to empty when
discharging, to full when charging? Average window 60 s ok?

**Q-26 Balancing.** Conditions ok (STANDBY/CHARGE, ΔV > 50 mV, min cell > 3.6 V, T < 50 °C,
target = min + 30 mV)? Should balancing run while the car sleeps (BMS powered?)

**Q-27 Watchdog – answered.** Keep it disabled on current hardware because a reset
drops the contactor coils (BMS-REQ-024, BMS-DEC-009, #112). The old enable/150-ms
proposal is superseded; no replacement hang-detection mechanism is approved.

**Q-28 Store frequency.** Persist on every STANDBY transition (today) – fine, or additionally
every N minutes while driving?

## Block 6 – Bench and hardware (10 min)

**Q-20 HIL hardware.** Which adapters do you have for the bench: GVRET device (which one, how
many buses: e.g. a second Teensy/ESP32RET/WiCAN), CANable/CANivore (COM ports), PCAN? Then I
add a ready config file.

**Q-21 Digital IO in HIL.** For the real Teensy the contactor coils/feedback must be closed in
a loop with the HV model. Options: (a) real contactors on the bench (no HV) and only observe;
(b) small IO board (ESP32/Teensy with GVRET + GPIO, or USB-GPIO) driven by the bench —
reads coil outputs, drives feedback inputs; (c) skip, observe via CAN only.
**Recommendation: (b)** with a second Teensy running GVRET + a tiny GPIO command extension.

**Q-23 CI.** Run the SIL suite in GitHub Actions (windows-latest or ubuntu with g++)?
**Recommendation:** yes, ubuntu; ~6 min.

**Q-29 Scope.** Heater control, charger communication, insulation monitoring, parallel packs
(from the old functional spec of another project): in scope? If not, archive `bms-functional-spec.md`.

**Q-30 Documentation proposal.** Approve the structure in `DOCUMENTATION_PROPOSAL.md`? Then I
write chapters 03, 04, 05 (+ DBC), 08, 09 first (no open decisions needed).

**Q-32 ESP32 in HIL.** Proposal in `xil/xilbench/HIL_INTERNAL_ACCESS.md` (XCP, transport chosen by
board). Which ESP32 variant/board (Ethernet PHY?), Arduino or ESP-IDF, which ECU, may the bench write
(calibration), CANape/INCA available or Python only?
**Recommendation:** XCP on Ethernet/UDP (XCPlite) + pyXCP; XCP on SxI over USB as fallback.

**Q-33 Target timing.** Measure the CET of a few tasks once on the real Teensy (GPIO toggle + scope,
or cycle counter over serial) to calibrate the CET factor of the Task timing view?

---

**Q-35 Age of the SOH low anchor.** *Decided 2026-12-16: no age limit (owner).* The low anchor (rest ≤ 20 %) has no maximum age. Between
the low and the high anchor shunt offset and balancing current (not seen by the shunt) add up;
a published method limits the time between the two rest points. Drop the anchor after e.g. 7 days?

**Q-36 Limp-home floor outside FAULT.** *Decided 2026-12-16 → BMS-DEC-012: hard floor in every state.* `BMS Calculation.md` draws the 50 A limp-home floor without
a state condition. BMS-DEC-012 applies it only in FAULT, because in OPERATING it would override
the voltage derating at empty cells (2.7 V → still 50 A). Confirm.

**Q-37 Coil supply lost while closed (BUG-42) – answered.** Keep the current behaviour (owner,
2026-12-17): the SDU sinks the coils in parallel and never releases them (Q-38), so a BMS-side release
would not prevent the re-close. The manager leaves FAULT only by a BMS restart. Analysis:
`documentation/FMEA_contactor_dropout.md`.

**Q-38 SDU contactor drivers after a drop-out – answered.** The SDU never releases its contactor
drivers (owner, 2026-12-17).

**Q-39 Deeply discharged cell below 2.0 V – decided 2026-12-17 (owner): plausibility limit lowered to 1.5 V; recorded in BMS-DEC-018.** Under-voltage is only a warning (BMS-DEC-018) so that
the pack stays chargeable. A cell below 2.0 V (`CMU_MIN_PLAUSIBLE_VOLTAGE`) is however treated as
an implausible reading: module FAULT → BMS FAULT, latched (BMS-DEC-017), no closing until a restart,
and after the restart again FAULT. Keep it so (a cell this low should not be charged without a
manual check), or lower the plausibility limit to e.g. 1.5 V (`SAFETY_LIMIT_DISCHARGE`)?

## Review findings that need no decision (FYI)
- The uncommitted changes in `current.h`, `coulomb_counting.cpp`, `battery_manager.*` work as
  intended in SIL (debounced shunt status: TC-FLT-06; the snapshot on shunt fault was removed again on `sil/soc-soh`, BUG-41).
- Contactor sequencing, welded/fail-to-close detection, supply/negative supervision, CMU
  timeout/plausibility, persistence ring buffer and balancing behave as coded and passed SIL.

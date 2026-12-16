# Open questions – to be decided step by step

Collected during the night run 2026-11-08/09. Order = suggested order for tomorrow: the first
blocks unblock most of the others. Each question: context → options → **my recommendation**.
Answers go into `REQUIREMENTS.md` / `DECISIONS.md` (status → approved/accepted).

---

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
the CRC table and `PACK_WAIT_FOR_NUM_MODULES 7`. Correct? Will an 8th module ever come? (affects
BUG-13 urgency).

**Q-03 Negative contactor and supplies.** Who switches the negative contactor (ignition relay,
VCU, BMS hardware)? Is it closed whenever the Teensy runs? Is the IVT-S powered from the same
supply as the Teensy (affects BUG-37)? What drives the coil supply input (pin 6)?

**Q-04 VCU.** Is the partner a ZombieVerter with a custom BMS module for 0x437/0x41A…0x41E?
Which firmware/branch? Does it react to the limits in 0x41C? (Today they are 0 A, BUG-01 – does
the car still drive, i.e. the VCU ignores them?)

**Q-25 Real CMU behaviour.** Can you record a battery-bus trace (ASC/CSV, start-up + 10 s run,
ideally with balancing) with the CANivore tool? Then I validate the CMU model (answer timing,
start-up frames, counters).

## Block 3 – Interface conventions (5 min)

**Q-05 Sign convention on CAN.** Code: charge positive (IVT-S sign flipped). Documentation:
discharge positive. → (a) change code to "discharge positive" (as documented), (b) change the
documentation. **Recommendation: (a)** only if the VCU side is adapted at the same time —
which side is cheaper to change?

**Q-06 Cycle time of 0x41D/0x41E.** Documented 1 Hz, sent 10 Hz. **Recommendation:** follow
the documentation (1 Hz) unless the VCU display needs 10 Hz.

**Q-24 DBC.** Shall I generate `docs/dbc/bms_vcu.dbc` (and IVT-S, CMU) from the documentation,
for SavvyCAN and the ZombieVerter side? **Recommendation:** yes.

## Block 4 – Safety reactions (the important block, 20–30 min)

**Q-07 Cell voltage limits and reactions.** Proposal:
| Level | Charge side | Discharge side | Reaction |
|---|---|---|---|
| derate | 4.00 → 4.15 V | 3.50 → 2.70 V | linear (exists) |
| warning | > 4.15 V for 1 s | < 2.70 V for 1 s | limit 0 A in that direction, warning bit on CAN |
| fault | > 4.20 V for 1 s | < 2.50 V for 2 s | fault, open contactors (when current low / after T) |
Datasheet values (Samsung SDI 94 Ah): please confirm the safety limits (settings.h has 4.25 / 1.5 V).

**Q-08 Temperature limits.** *Partly decided 2026-12-16 → BMS-DEC-012: hottest sensor derates 45 → 60 °C to 0 A. Open: fault at 65 °C? charging below 0 °C only per table?* Charging below 0 °C: limit from table only, or forbidden? High
temperature: derate from 45 °C, 0 A at 60 °C, fault at 65 °C? Use hottest sensor for high-T
limits (proposal in BMS-REQ-013)?

**Q-09 Reaction to VCU timeout.** *Decided 2026-12-16 → BMS-DEC-013: flag only, contactors keep their state.* Proposal: after 300 ms timeout → limits 0 A; if current
< 2 A open contactors after 1 s; while current flows keep closed max. 5 s, then open anyway.
Acceptable while driving at speed?

**Q-10 Fault reaction table.** *Contactor part decided 2026-12-16 → BMS-DEC-013: the BMS never opens on a fault, only the VCU opens.* Which faults open the contactors and how? Proposal:
CMU lost / implausible → open when current < 2 A or after 5 s; shunt fault → open after 2 s
(current unknown); contactor fault → coils already off; HV monitor fault → no close allowed.
*Limp home decided 2026-12-16 → BMS-DEC-012: as in `BMS Calculation.md`, ≥ 50 A discharge in FAULT also without cell data, 0 A charge.* Is limp home (50 A without cell data) wanted at all? Close requests only in BMS OPERATING?
Console `c`/`o`/`b`/`v` disabled when a VCU is present?

**Q-11 Open request under load.** Today: never opens while |I| > 2 A. Proposal: warning after
2 s, forced open after 10 s (contactor rated break current?).

**Q-12 Fault latching and reset.** Which faults may heal automatically (e.g. VCU timeout, HV
monitor U1 missing, negative contactor not yet closed at start)? Reset by VCU command (new bit
in 0x437) or power cycle only? Should CRC errors become a fault above a rate
(`CMU_CRC_ERROR_THRESHOLD` = 3 exists but is unused)?

**Q-13 Precharge.** Default strategy VOLTAGE_MATCH instead of TIMED_DELAY? Open the precharge
relay after the positive closed? Real values: precharge resistor (Ω, W), DC-link capacitance,
inverter/DC-DC enable during precharge (model assumes none)?

**Q-14 Shunt fault while HV is on.** *Decided 2026-12-16 → BMS-DEC-013: no opening by the BMS; limits per BMS-DEC-012.* What should happen with the frozen current value (BUG-06)?
Proposal: treat current as invalid → limits 0 A, open after 2 s.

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

**Q-18 Shunt counter across BMS resets.** Store the IVT-S absolute As counter with the record
(fixes BUG-37) – ok?

**Q-19 HMI values.** Remaining energy = SOC × learned capacity Wh? Time = to empty when
discharging, to full when charging? Average window 60 s ok?

**Q-26 Balancing.** Conditions ok (STANDBY/CHARGE, ΔV > 50 mV, min cell > 3.6 V, T < 50 °C,
target = min + 30 mV)? Should balancing run while the car sleeps (BMS powered?)

**Q-27 Watchdog.** Enable WDT3 with 150 ms? Coils are then switched off by the reset.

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

## Review findings that need no decision (FYI)
- The uncommitted changes in `current.h`, `coulomb_counting.cpp`, `battery_manager.*` work as
  intended in SIL (debounced shunt status: TC-FLT-06; the snapshot on shunt fault was removed again on `sil/soc-soh`, BUG-41).
- Contactor sequencing, welded/fail-to-close detection, supply/negative supervision, CMU
  timeout/plausibility, persistence ring buffer and balancing behave as coded and passed SIL.

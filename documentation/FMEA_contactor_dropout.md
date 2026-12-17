# FMEA: contactors drop out while closed (BUG-42, Q-37)

Scope: the contactor manager is CLOSED (HV on). BMS-DEC-013 keeps the coils on after any fault while
closed. This FMEA lists what can make the contactors drop out (or make the BMS believe they did), what
the current firmware does, and what the proposed rule changes. State machine:
[diagrams/contactor_manager.png](diagrams/contactor_manager.png).

## Coil circuit (owner, 2026-12-17)

```
Kl.15v ──fuse S1 15 A "FU_Contactor"──┬── pin 6 sense (BMS)
                                        │
                                   [ coil ]
                                        │
                          ┌─────────────┴─────────────┐
                   BMS low-side driver         SDU low-side driver
                   (Teensy pin 4 / pin 3)      (Tesla inverter output)
                          └──────────── GND ──────────┘
```

- Coil plus: fuse box schematic (owner, `Schematic_FuseBox`, rev 1.0, 2025-04-10): fuse S1 15 A
  "FU_Contactor" is fed from Kl.15v. Kl.15v = relay R1 (driven by SG_VCU_Out / SG_TCU_Trig /
  SG_FOCCCI_Trig) **or** ignition Kl.X through diode U18. The BMS is on the same Kl.15v through its own
  fuse S5 5 A "FU_BMS" (BMS connector pin 14; coil supply on pin 13). A relay failure alone does not
  interrupt the coils. Losing Kl.15v as a whole also switches the Teensy off (its driver releases, no
  re-close by the BMS). So the coil plus side is lost **alone** only by a blown S1, the wiring or
  connectors after S1, or a 12-V dip that the Teensy survives.
- Coil minus runs through the BMS low-side driver **and** in parallel through the SDU low-side driver.
  A contactor opens only when **both** release. While driving the SDU holds the contactor, so it can
  never drop because of the BMS alone. This applies to the positive contactor; the comment in
  Zombie-Slave `lvdu.h` ("the inverter can hold the precharge relay") and `allowExternalControl` on the
  precharge contactor in the firmware indicate the same for the precharge.
- The emergency switch only puts the SDU into its emergency mode; it does not open the contactors and
  does not touch the coil supply. Whether the SDU releases its drivers in that mode is not known.

Inputs the BMS has: pin 6 coil supply sense, pin 8 positive aux, pin 5 precharge aux, pin 28 negative
aux, shunt current I, shunt voltages U1 (pack) and U2 (HV box output / DC link). The BMS cannot see the
state of the SDU drivers.

## Table

Ratings 1-10 are estimates without field data: **S** severity, **O** occurrence, **D** detection
(1 = detected at once). RPN = S x O x D. "Today" = firmware 6e19bc3.

| # | Cause | What the BMS sees | Effect today | S | O | D | RPN | Effect with proposal |
|---|---|---|---|---|---|---|---|---|
| 1 | Fuse S1 blown, wire or connector after S1 open (permanent) | pin 6 missing, positive and precharge aux open, I -> 0 | HV lost (unavoidable). If the supply returns while the BMS (or the SDU) still sinks, the contactors close at once without precharge | 7 | 3 | 3 | 63 | BMS releases; no re-close **if the SDU has released too** |
| 2 | Intermittent contact after S1 (fuse holder, connector at the battery box, vibration) | pin 6 and aux toggle | Re-close without precharge each time the contact returns, possibly under load: inrush into a partly discharged DC link, arcing, welding; can repeat | 9 | 3 | 3 | **81** | One interruption from the BMS side; SDU behaviour decides (Q-38) |
| 3 | 12-V dip below the holding voltage (DC/DC fault, weak 12-V battery, load step) | as 1, short | Re-close without precharge when 12 V recovers; the inverter has discharged the DC link within milliseconds | 8 | 3 | 4 | **96** | as 1 |
| 4 | Common coil wire or contactor connector open (between coil and the junction of both drivers) | pin 6 present, positive aux open; precharge is externally controlled and shows OPEN without a fault | as 2 when the contact returns | 9 | 2 | 3 | 54 | as 1; the rule uses the aux contacts, not pin 6 |
| 5 | Positive coil open, precharge still closed | positive aux open, precharge aux closed, load current through the precharge resistor, U1 - U2 large | Precharge stays closed: precharge resistor overheats under load | 8 | 2 | 3 | 48 | BMS releases both; precharge opens only if the SDU releases it as well |
| 6 | Pin 6 sense wire broken (supply actually present) | pin 6 missing, aux closed, current flows | FAULT reported, coils on, driving continues (correct) | 6 | 2 | 5 | 60 | Unchanged: pin 6 alone never switches coils off |
| 7 | Positive aux contact or its wire broken (contactor actually closed) | positive aux open, U1 = U2, current may flow | FAULT reported, coils on (correct) | 9 | 2 | 4 | 72 | Unchanged while current flows; at standstill the BMS releases, the SDU still holds while active |
| 8 | SDU releases its driver unexpectedly (SDU fault, emergency mode) | nothing, BMS still sinks | Contactor stays closed (redundancy works) | 2 | 3 | 9 | 54 | Unchanged |
| 9 | BMS releases unexpectedly (Teensy reset, firmware) | - | While the SDU is active: contactor stays closed. In CHARGE / SDU off: contactor opens, possibly under charge current | 6 | 2 | 3 | 36 | Unchanged |

The "Effect with proposal" column shows the rule that was considered; it lowers causes 1-5 only if the
SDU also releases its driver. The SDU never does (Q-38), so the proposal was not taken (see Decision).

## Root cause

The BMS holds its driver after a fault because opening under load destroys the motor/inverter
(BMS-DEC-013). That reason is gone when the contactor has already opened physically: holding the driver
then does not keep HV on, it only arms an uncontrolled re-close when the supply or wire returns. With
the parallel SDU driver the same applies to the SDU: it must not keep sinking after a drop-out either.
While driving, the parallel driver also means that the BMS releasing its driver cannot open the
contactor, so BMS-DEC-013 is backed by the hardware.

## Decision (owner, 2026-12-17)

**Keep the current behaviour; FAULT is left only by a BMS restart.** The SDU never releases its
contactor drivers (Q-38), so a BMS-side release after a drop-out would not prevent the re-close. BUG-42
is accepted. The risk is limited by the wiring: the coil plus side is lost alone only by fuse S1, wiring
after S1 or a 12-V dip.

Considered and not taken (would need an SDU that releases its drivers):

1. **Contactor really open** = positive aux open (debounced 100 ms) and (|I| <= 2 A or U1 - U2 > 20 V)
   -> release both BMS drivers, manager FAULT, no automatic re-close; pin 6 alone only reports.
2. **Automatic re-precharge when the supply returns**: the BMS does not know whether the inverter still
   draws current; precharging into a running inverter overloads the precharge resistor (see the LVDU
   note in Zombie-Slave `lvdu.h`).
3. **Switch off on pin 6 alone**: a broken sense wire would drop the contactors as soon as the SDU
   releases.

## Residual risk

- Re-close without precharge after a supply return (causes 1-4), accepted.
- Arcing when the contactors drop out under load cannot be prevented by the firmware (hardware cause).

## Verification

SIL TC-CON-19 (xfail BUG-42, accepted) shows the BMS side of causes 1/3: after the supply returns the
BMS drivers are still on. The SIL HV model has no SDU driver.

# Final CAN Message Packing (8 bytes, Classical CAN)

The following tables describe the structure of all CAN messages exchanged between the BMS and VCU.

Sign convention used by the BMS on CAN:
- Current and power are positive for charge and negative for discharge (SAE J1939 SPN 5920 convention, BMS-DEC-020).
- The energy counters in 0x420 are both unsigned (one per direction).

## MSG1: `BMS_VOLTAGE` (0x41A, 10 Hz)

| Byte | Signal | Type | Scaling/Offset | Range | Notes |
|-----|--------|------|---------------|-------|-------|
| 0-1 | Pack Voltage | `uint16` | V x 10 | 0-6500 | 0-650.0 V, 0.1 V resolution |
| 2-3 | Pack Current | `uint16` | (A x 10) + 5000 | 0-10000 | -500 A to +500 A (positive = charge, negative = discharge) |
| 4 | Min Cell Voltage | `uint8` | V x 50 | 0-255 | 0-5.10 V |
| 5 | Max Cell Voltage | `uint8` | V x 50 | 0-255 | 0-5.10 V |
| 6 | Counter (4-bit) | `uint8` | lower 4 bits only | 0-15 | bits 7-4 always 0 |
| 7 | CRC8 | `uint8` |  |  |  |

Without any OPERATING module bytes 4 and 5 are 0 (BUG-12); the BMS is then in FAULT with
`DTC_BMS_PACK_FAULT`. All values saturate at their range, they never wrap.

Pack Voltage is the IVT-S **U1** input measurement (`param::u_input_hvbox`),
independent of how many CMUs are OPERATING (#122, BMS-DEC-008). The last accepted
U1 is retained on invalid/stale input (initially 0); `PACK_VOLTAGE_INVALID` in
0x41C byte 5 marks that value unusable. There is no CMU-sum fallback.
U1 quality requires a standard data frame of at least 6 bytes, all U1 status
error/OCS flags clear, range 0..650 V and age <=100 ms. Fresh 0 V is a valid
measurement; this is separate from the HV monitor's minimum/precharge criteria.
The 100-ms CAN transmission period stays unchanged.

## MSG2: `BMS_CELL_TEMP` (0x41B, 10 Hz)

| Byte | Signal | Type | Scaling/Offset | Range | Notes |
|-----|--------|------|---------------|-------|-------|
| 0 | Min Cell Temp | `uint8` | (degC) + 40 | 0-167 | -40 degC to +127 degC |
| 1 | Max Cell Temp | `uint8` | (degC) + 40 | 0-167 | -40 degC to +127 degC |
| 2 | Balancing Target Voltage | `uint8` | V x 50 | 0-255 | 0-5.10 V, 0 V when balancing inactive |
| 3 | Cell Voltage Delta | `uint8` | V x 500 | 0-255 | 0-0.51 V (2 mV resolution; highest minus lowest cell) |
| 4-5 | Pack Power | `uint16` | (kW x 100) + 30000 | 0-50000 | -300 kW to +200 kW (positive = charge, negative = discharge) |
| 6 | Counter (4-bit) | `uint8` | lower 4 bits only | 0-15 | bits 7-4 always 0 |
| 7 | CRC8 | `uint8` |  |  |  |

Without any OPERATING module bytes 0, 1 and 3 are 0 (raw 0 = -40 degC, owner 2026-12-18, BUG-12);
validity is given by `DTC_BMS_PACK_FAULT` / BMS FAULT, not by the value.

## MSG3: `BMS_LIMITS_FAULT` (0x41C, 10 Hz)

| Byte | Signal | Type | Scaling/Offset | Range | Notes |
|-----|--------|------|---------------|-------|-------|
| 0-1 | Max Discharge Current | `uint16` | A x 10 | 0-65535 | 0-6553.5 A (magnitude, always positive) |
| 2-3 | Max Charge Current | `uint16` | A x 10 | 0-65535 | 0-6553.5 A (magnitude, always positive) |
| 4 | Contactor State | `uint8` | enum | 0-7 | 0=INIT,1=OPEN,2=CLOSING_PRE,3=CLOSING_POS,4=CLOSED,5=OPENING_POS,6=OPENING_PRE,7=FAULT (state only) |
| 5 | Fault Code | `uint8` | bitfield | 0-255 | BMS DTC flags (`BMS::DTC_BMS`) |
| 6 | Counter (4-bit) + cell warnings | `uint8` | bits 3-0 counter, bits 6-4 flags | | see byte 6 table below (BMS-DEC-018) |
| 7 | CRC8 | `uint8` |  |  |  |

Current firmware transmits `BMS::dtc` in MSG3 byte 5. The bit mapping is:

| Bit | Name | Description |
|-----|------|-------------|
| 0 | `DTC_BMS_CAN_SEND_ERROR` | A CAN transmit error occurred. |
| 1 | `DTC_BMS_CAN_INIT_ERROR` | BMS CAN initialization failed. |
| 2 | `DTC_BMS_PACK_FAULT` | Battery pack reported fault. |
| 3 | `DTC_BMS_CONTACTOR_FAULT` | Contactor manager entered FAULT state. |
| 4 | `DTC_BMS_SHUNT_FAULT` | Shunt/current measurement reported fault. |
| 5 | `DTC_BMS_PACK_VOLTAGE_MISMATCH` | Absolute U1-to-CMU-sum difference >10 V continuously for >=5 s. Clears on a valid comparison within 10 V. |
| 6 | `DTC_BMS_PACK_VOLTAGE_INVALID` | No accepted U1, latest U1 status/range invalid, or last accepted U1 older than 100 ms. Clears on valid U1. |
| 7 | `DTC_BMS_CELL_LIMIT` | A cell above 4.25 V or a temperature sensor above 65 °C for 1 s; BMS FAULT, latched until restart. The warning bits in byte 6 show which limit (BMS-DEC-018). |

Byte 6 (BMS-DEC-018, #87):

| Bit | Name | Description |
|-----|------|-------------|
| 3-0 | Counter | 4-bit message counter |
| 4 | Over-voltage warning | highest cell > 4.15 V for 1 s; charge limit 0 A |
| 5 | Under-voltage warning | lowest cell < 2.70 V for 1 s; discharge limit at the 50 A floor; never a fault |
| 6 | Over-temperature warning | hottest sensor > 60 °C for 1 s; charge 0 A, discharge 50 A floor |
| 7 | (reserved) | transmit as 0 |

Warnings clear when the condition is gone. They are evaluated only while the cell data are valid
(pack OPERATING); without cell data all warning bits are 0.

Voltage comparison runs every 100 ms after the pack first reaches OPERATING and
only while U1 is valid and the negative contactor feedback is closed. Later CMU
faults do not disable it: the available-module sum may be incomplete or zero,
while U1 remains the pack-voltage source. Missing prerequisites cancel a pending
debounce but do not clear a confirmed mismatch.

The module poll interval is 13 ms over eight possible addresses (104 ms per
round); the reader takes one CAN frame per 2 ms and U1 is configured at 20 ms.
The diagnostic uses a direct absolute difference with configurable tolerance
and debounce: owner-approved defaults are 10 V and 5 s (2026-12-16). A matching sample cancels the
pending timer and clears the mismatch. No history buffer or extra sampling task
is used. The longer debounce tolerates short staggered load transients, but does
not synchronise acquisition or guarantee immunity to continuously changing load
or CAN backlog. Vehicle validation remains pending.

Bits 5/6 alone do not change the BMS state, limits or contactor commands. Existing
receiver policy still applies: Zombie-Slave treats any nonzero BMS DTC as a fault
and sets `BMS_DataValid` false; new diagnostics are therefore not neutral to its
data-validity/error reporting. Receivers must inspect bit 6 before using voltage.

Notes:
- Byte 4 is the contactor manager's **sequence state**, not the contact positions (#125):
  `CLOSING_POSITIVE` includes the precharge wait (precharge contactor already closed),
  `OPENING_PRECHARGE` includes the wait before the precharge contactor opens. After a fault while
  CLOSED the state stays `CLOSED` until the VCU requests opening (BMS-DEC-013); the fault is in byte 5
  bit 3 and the real feedback in `0x41F` byte 7. Displays of contact positions should use `0x41F`.
- Byte 4 value `7` means the contactor manager state machine is in `FAULT`.
- Byte 5 bit `0x08` (`DTC_BMS_CONTACTOR_FAULT`) is a BMS-level fault flag and is not a per-contactor diagnostic bit.

## MSG4: `BMS_SOC_SOH` (0x41D, 10 Hz)

| Byte | Signal | Type | Scaling/Offset | Range | Notes |
|-----|--------|------|---------------|-------|-------|
| 0-1 | SOC | `uint16` | % x 100 | 0-10000 | 0-100.00 % |
| 2-3 | SOH | `uint16` | % x 100 | 0-10000 | 0-100.00 % |
| 4 | Balancing Status | `uint8` | enum | 0-5 | 0=NOT_EVALUATED, 1=BALANCING, 2=FINISHED, 3=BLOCKED, 4=PENDING, 5=INHIBITED (see below) |
| 5 | BMS Status | `uint8` | enum | 0-2 | 0=INIT, 1=OPERATING, 2=FAULT |
| 6 | Counter (4-bit) | `uint8` | lower 4 bits only | 0-15 | bits 7-4 always 0 |
| 7 | CRC8 | `uint8` |  |  |  |

Balancing Status (evaluated every 1 s in `BMS::update_balancing()`, #126):

![Balancing status state diagram](diagrams/balancing_status.png)

| Value | Name | Meaning |
|---|---|---|
| 0 | NOT_EVALUATED | Since BMS start the pack was not yet evaluated in STANDBY/CHARGE. |
| 1 | BALANCING | Target set, cells above the target bleed. Only this value keeps the car awake (Zombie-Slave). |
| 2 | FINISHED | Last evaluation found the pack balanced. |
| 3 | BLOCKED | Balancing needed, but lowest cell too low or pack too hot. |
| 4 | PENDING | Balancing was interrupted because the vehicle left STANDBY/CHARGE; resumes there. |
| 5 | INHIBITED | BMS FAULT or SHUTDOWN; no cell bleeds. |

- **needed**: cell delta > 50 mV. **balanced**: cell delta <= 50 mV.
- **cells ok**: lowest cell > 3.6 V and hottest sensor < 50 degC; otherwise BLOCKED.
- **modules done**: no CMU reports a bleeding cell any more. While a module bleeds, the voltages are
  not evaluated and the status stays 1; if the pack is still unbalanced, a new target is set (stays 1).
- Outside STANDBY/CHARGE no cell bleeds and the values 0, 2, 3 and 5 are kept (last result); only 1 changes to 4.
- During BMS INIT the value is kept (0 after power-up). From 5 the status returns to the evaluation once the
  BMS is OPERATING again and the vehicle is in STANDBY/CHARGE.
- Diagram source: `diagrams/balancing_status.mmd` (render instructions in `diagrams/README.md`).


## MSG5: `BMS_HMI` (0x41E, 10 Hz)

| Byte | Signal | Type | Scaling/Offset | Range | Notes |
|-----|--------|------|---------------|-------|-------|
| 0-1 | Averaged Energy per Hour | `int16` | kWh x 100 | -32768-32767 | charge positive, discharge negative (BMS-DEC-020); exponential average |
| 2-3 | Remaining Time | `uint16` | seconds | 0-65535 | time to empty when discharging, time to full when charging |
| 4-5 | Remaining Energy | `uint16` | Wh | 0-65535 | energy left |
| 6 | Counter (4-bit) | `uint8` | lower 4 bits only | 0-15 | bits 7-4 always 0 |
| 7 | CRC8 | `uint8` |  |  |  |

## Extra section: explicit contactor telemetry mirrored from serial console (`BMS_CONTACTOR_TELEMETRY`, 0x41F, 10 Hz)

Standard 11-bit CAN identifier, DLC 8, period 100 ms. This replaces the old
`0x601` identifier (issue #124, BMS-DEC-007), which overlaps the OpenInverter SDO
request for node 1. Payload and cycle remain unchanged; the BMS does not send a
compatibility copy on `0x601`. SDO filters on other ECUs must retain their SDO IDs.
Diagnostic receivers must use `0x41F`; historical `0x601` logs need the old mapping.
The Zombie-Slave DBC and its esp32VCU copy describe this supplementary frame;
the existing Zombie-Slave BMS parser still consumes only `0x41A` through `0x41E`.

This message explicitly publishes the same contactor values printed by serial console command `s` (`print_contactor_status()`):
- Manager state
- Manager DTC
- Precharge strategy
- Negative contactor closed
- Contactor supply available
- Positive contactor state
- Positive contactor feedback
- Positive contactor DTC
- Precharge contactor state
- Precharge contactor feedback
- Precharge contactor DTC
- Positive contactor can open (current-dependent)

Enums are byte-aligned (not sub-byte packed). Bools are packed into a single
bitfield byte. This telemetry frame intentionally has no alive counter and no
CRC byte.

| Byte | Signal | Type | Encoding |
|-----|--------|------|----------|
| 0 | Manager state | enum (`uint8`) | `Contactormanager::State` (`0..7`) |
| 1 | Manager DTC | bitfield (`uint8`) | `Contactormanager::DTC_COM` |
| 2 | Precharge strategy | enum (`uint8`) | `0=TIMED_DELAY`, `1=VOLTAGE_MATCH` |
| 3 | Positive contactor state | enum (`uint8`) | `Contactor::State` (`0..5`) |
| 4 | Positive contactor DTC | bitfield (`uint8`) | `Contactor::DTC_CON` |
| 5 | Precharge contactor state | enum (`uint8`) | `Contactor::State` (`0..5`) |
| 6 | Precharge contactor DTC | bitfield (`uint8`) | `Contactor::DTC_CON` |
| 7 bit0 | Negative contactor closed | bool | `0=false`, `1=true` |
| 7 bit1 | Contactor supply available | bool | `0=false`, `1=true` |
| 7 bit2 | Positive contactor feedback | bool | `0=open`, `1=closed` |
| 7 bit3 | Precharge contactor feedback | bool | `0=open`, `1=closed` |
| 7 bit4 | Positive contactor can open | bool | `0=no`, `1=yes`; live \|I\| ≤ limit; always 0 without a live current (no valid current frame for 100 ms, BMS-DEC-019) |
| 7 bit7:5 | reserved |  | transmit `0` |

## MSG6: `BMS_ENERGY_COUNTERS` (0x420, 1 Hz)

Energy at the shunt since the BMS started, for the mVCU trip computer (issue #123,
BMS-REQ-026, BMS-DEC-015). Standard 11-bit identifier, DLC 8, period 1000 ms.

| Byte | Signal | Type | Scaling/Offset | Range | Notes |
|-----|--------|------|---------------|-------|-------|
| 0-2 | Energy Discharged | `uint24` | kWh x 100 | 0-16777215 | energy taken from the battery since BMS start, 0.01 kWh |
| 3-5 | Energy Charged | `uint24` | kWh x 100 | 0-16777215 | energy put into the battery (charger and regen) since BMS start, 0.01 kWh |
| 6 | Counter (4-bit) | `uint8` | lower 4 bits only | 0-15 | bits 7-4 always 0 |
| 7 | CRC8 | `uint8` |  |  |  |

- Source: the IVT-S Wh counter (0x528, every 100 ms) gives the amount; the IVT-S power frames
  (0x526, every 20 ms) only split each 100-ms change into discharged and charged energy. Lost
  frames lose no energy: the next Wh frame contains it. The counters never decrease while the BMS
  runs and have no reset command. Net energy = Energy Discharged - Energy Charged. The sign
  convention of #92 does not apply.
- The IVT-S Wh counter is a signed 32-bit value; its change is taken modulo 2^32, so passing
  +-2^31 is counted normally. A change larger than possible at 650 kW (plus 10 Wh) is a shunt
  restart and is not counted. Without Wh frames for 1 s the power frames are used alone.
- Values are truncated to 0.01 kWh and wrap modulo 2^24 (167,772.16 kWh).
- **Not stored:** after a BMS restart both counters start at 0 again. The receiver keeps the trip
  state: it adds the change of each counter since the last frame; if either counter is
  lower than the last received value, the BMS has restarted and the new value is the change.

## MSG7: `BMS_FIRMWARE_INFO` (0x421, 1 Hz)

Firmware version and git commit of the running BMS firmware (#125, BMS-DEC-016). Standard 11-bit
identifier, DLC 8, period 1000 ms. Static information: no counter and no CRC.

| Byte | Signal | Type | Encoding |
|-----|--------|------|----------|
| 0 | Version major | `uint8` | `src/version.h` |
| 1 | Version minor | `uint8` | `src/version.h` |
| 2 | Version patch | `uint8` | `src/version.h` |
| 3-6 | Git commit | `uint32` big endian | first 8 hex digits of the commit hash (bytes read in order give the hex string) |
| 7 bit0 | Git dirty | bool | 1 = built with uncommitted changes to tracked files |
| 7 bit1 | Git unknown | bool | 1 = built without git information (bytes 3-6 are 0), e.g. SIL |
| 7 bit7:2 | reserved |  | transmit `0` |

## VCU to BMS (`BMS_VCU`, 0x437)

All signals below are unsigned unless otherwise noted.

| Byte | Signal | Type | Value/Range | Notes |
|-----|--------|------|-------------|-------|
| 0 | VehicleOperatingMode | `uint8` | enum |  |
| 1 | RequestBMSShutdown | `uint8` | 0/1 | boolean as `uint8` |
| 2 | RequestContactorClose | `uint8` | 0/1 | boolean as `uint8` |
| 3 | reserved |  |  |  |
| 4-5 | reserved |  |  |  |
| 6 | Counter (4-bit) | `uint8` | lower 4 bits only | bits 7-4 always 0 |
| 7 | CRC8 | `uint8` |  |  |

`VehicleOperatingMode` matches `BMS::VehicleState` (byte values shown):

| Value | Name |
|-------|------|
| 255 | `STATE_INVALID` (-1) |
| 0 | `STATE_SLEEP` |
| 1 | `STATE_STANDBY` |
| 2 | `STATE_HV_CONNECTING` |
| 3 | `STATE_HV_DISCONNECTING` |
| 4 | `STATE_READY` |
| 5 | `STATE_CONDITIONING` |
| 6 | `STATE_DRIVE` |
| 7 | `STATE_CHARGE` |
| 8 | `STATE_ERROR` |
| 9 | `STATE_LIMP_HOME` |

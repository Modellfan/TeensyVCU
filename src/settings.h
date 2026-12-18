#ifndef SETTINGS_H
#define SETTINGS_H

// #define DEBUG
#define CMU_IMPLAUSIBLE_DEBUG

//---------------------------------------------------------------------------------------------------------------------------------------------
//CMU and pack settings
//---------------------------------------------------------------------------------------------------------------------------------------------
#define CELLS_PER_MODULE 12                        // The number of cells in each module
#define TEMPS_PER_MODULE  4                        // The number of temperature sensors in each module
#define MODULES_PER_PACK  8                        // The number of possible  modules in each pack

//CMU Settings
#define CMU_MAX_INTERNAL_WARNING_TEMPERATURE 70.00f
#define CMU_MAX_DELTA_MODULE_CELL_VOLTAGE 5.00f
#define CMU_MIN_PLAUSIBLE_VOLTAGE 1.50f // = SAFETY_LIMIT_DISCHARGE; deeper cells stay chargeable (Q-39)
#define CMU_MAX_PLAUSIBLE_VOLTAGE 5.00f
#define BATTERY_CAN_MAX_FRAMES_PER_CALL 32 // CMU frames read per 2-ms call (BUG-13); 8 modules need ~1.1 per call
#define CMU_MAX_PLAUSIBLE_TEMPERATURE 80.00f
#define CMU_MIN_PLAUSIBLE_TEMPERATURE -40.00f
#define CMU_CRC_ERROR_THRESHOLD 3                    

//Pack Setting
#define BATTERY_CAN can2
#define PACK_WAIT_FOR_NUM_MODULES 7
#define PACK_ALIVE_TIMEOUT 300 

//---------------------------------------------------------------------------------------------------------------------------------------------
// Shunt Settings
//---------------------------------------------------------------------------------------------------------------------------------------------
#define ISA_SHUNT_CAN can1
#define ISA_SHUNT_TIMEOUT 100 //Timeout in ms, when no new message is recieved 
#define ISA_SHUNT_MAX_TEMPERATURE 70
// U1 is the pack-voltage source. Defaults approved 2026-12-16; vehicle validation pending.
#define ISA_SHUNT_U1_TIMEOUT_MS 100UL
#define BMS_PACK_VOLTAGE_MAX_V 650.0f // Existing 0x41A signal range.
#define BMS_PACK_VOLTAGE_MISMATCH_V 10.0f
#define BMS_PACK_VOLTAGE_MISMATCH_TIME_MS 5000UL

//---------------------------------------------------------------------------------------------------------------------------------------------
// Contactor Manager Settings
//---------------------------------------------------------------------------------------------------------------------------------------------
#define CONTACTOR_TIMELOOP 20
#define CONTACTOR_TIMEOUT 1000
#define CONTACTOR_DEBOUNCE 100 //Debounce should be bigger than time loop

#define CONTACTOR_CLOSED_STATE LOW

#define CONTACTOR_PRECHARGE_STRATEGY_TIMED_DELAY 0
#define CONTACTOR_PRECHARGE_STRATEGY_VOLTAGE_MATCH 1
#define CONTACTOR_PRECHARGE_STRATEGY_DEFAULT CONTACTOR_PRECHARGE_STRATEGY_TIMED_DELAY

#define CONTACTOR_PRECHARGE_MATCH_TIMEOUT_MS 3000UL
// Close request with the negative contactor still open (it is on Kl.15v and may close slightly after
// the BMS starts): wait this long before the request becomes a fault; no precharge meanwhile (BUG-09).
#define CONTACTOR_NEGATIVE_WAIT_MS 1000UL

#define CONTACTOR_POWER_SUPPLY_IN_PIN 6

#define CONTACTOR_NEG_IN_PIN 28
#define CONTACTOR_POS_IN_PIN 8
#define CONTACTOR_POS_OUT_PIN 4
#define CONTACTOR_PRCHG_IN_PIN 5
#define CONTACTOR_PRCHG_OUT_PIN 3

#define CONTACTOR_PRCHG_TIME 2000 //Time for the precharge contactor to be closed before positive contactor

// Default current threshold (A) below which the positive contactor is allowed to open.
// This can be overridden via persistent data.
#define CONTACTOR_POSITIVE_OPEN_CURRENT_DEFAULT_A 2.0f

// Contactor feedback evaluation can be disabled at runtime through the
// persistent data interface (see serial console command 'P').

//---------------------------------------------------------------------------------------------------------------------------------------------
//BMS software module settings
//---------------------------------------------------------------------------------------------------------------------------------------------
#define BMS_CAN can3

#define BMS_VCU_MSG_ID 0x437
#define BMS_MSG_VOLTAGE 0x41A
#define BMS_MSG_CELL_TEMP 0x41B
#define BMS_MSG_LIMITS 0x41C
#define BMS_MSG_SOC 0x41D
#define BMS_MSG_HMI 0x41E
// Keep BMS telemetry outside OpenInverter SDO request/reply identifiers.
#define BMS_MSG_CONTACTOR_TELEMETRY 0x41F
// Energy counters since BMS start, 1 Hz (BMS-REQ-026, BMS-DEC-015)
#define BMS_MSG_ENERGY_COUNTERS 0x420
// Firmware version and git commit, 1 Hz, no counter/CRC (#125, BMS-DEC-016)
#define BMS_MSG_FIRMWARE_INFO 0x421
#define BMS_VCU_TIMEOUT 300

#define BMS_ENERGY_AVG_WINDOW_SEC 60.0f
#define BMS_ENERGY_MIN_VALID_POWER_W 1000.0f
#define BMS_INITIAL_CAPACITY_WH (345.0f * 7.0f * 12.0f)
#define BMS_INITIAL_CAPACITY_AH 94.0f

// Enhanced Coulomb Counting constants live in bms/coulomb_counting.h

//BMW i3 Specs from Samsung SDI document
#define SAFETY_LIMIT_CHARGE 4.25
#define SAFETY_LIMIT_DISCHARGE 1.5

#define OPERATING_LIMIT_CHARGE 4.15
#define OPERATING_LIMIT_DISCHARGE 2.7

#define SAFETY_LIMIT_MAX_STORAGE_TEMP 80
#define SAFETY_LIMIT_MIN_STORAGE_TEMP -40

#define SAFETY_LIMIT_MAX_OPERATION_TEMP 80
#define SAFETY_LIMIT_MIN_OPERATION_TEMP -40

#define OPERATION_LIMIT_MAX_TEMP 60
#define OPERATION_LIMIT_MIN_TEMP -40

// Default current limit used in limp home mode when the BMS detects a fault
#define BMS_LIMP_HOME_DISCHARGE_CURRENT 50.0f
#define BMS_LIMP_HOME_CHARGE_CURRENT    0.0f

// Current limit chain (BMS-REQ-013, BMS-DEC-012)
// High-temperature derating with the hottest sensor: 100 % up to START, linear to 0 A at END.
#define BMS_HIGH_TEMP_DERATE_START_C 45.0f
#define BMS_HIGH_TEMP_DERATE_END_C   60.0f
// Rate limiter: a lower limit takes effect at once, a higher limit rises with at most this rate.
#define BMS_CURRENT_LIMIT_RAMP_UP_A_PER_S 20.0f
// Plausible cell data for the limit calculation; outside -> limit 0 A (limp home in FAULT).
#define BMS_LIMIT_CELL_V_VALID_MIN 0.5f
#define BMS_LIMIT_CELL_V_VALID_MAX 5.0f

// Cell protection (BMS-REQ-014/-015, BMS-DEC-018, #87). Warnings go to 0x41C byte 6 bits 4-6, the
// faults set DTC_BMS_CELL_LIMIT and BMS FAULT (latched until restart, BMS-DEC-017).
// Undervoltage is never a fault: a latched fault would block recharging the pack.
#define CELL_WARN_OVERVOLTAGE_V      OPERATING_LIMIT_CHARGE     // > 4.15 V
#define CELL_WARN_UNDERVOLTAGE_V     OPERATING_LIMIT_DISCHARGE  // < 2.70 V
#define CELL_WARN_OVERTEMP_C         OPERATION_LIMIT_MAX_TEMP   // > 60 degC (hottest sensor)
#define CELL_FAULT_OVERVOLTAGE_V     SAFETY_LIMIT_CHARGE        // > 4.25 V
#define CELL_FAULT_OVERTEMP_C        65.0f                      // > 65 degC (hottest sensor)
#define CELL_PROTECTION_DEBOUNCE_MS  1000UL

// Internal resistance online estimation parameters
#define IR_ESTIMATION_CURRENT_STEP_THRESHOLD 1.0f
#define IR_ESTIMATION_ALPHA 0.1f

// Voltage thresholds for current derating
#define V_MIN_DERATE 3.5f //based on SOC
#define V_MIN_CUTOFF OPERATING_LIMIT_DISCHARGE
#define V_MAX_DERATE 4.0f //based on SOC
#define V_MAX_CUTOFF OPERATING_LIMIT_CHARGE

// Maximum absolute pack current (A) for valid OCV-based SOC estimation
#define BMS_OCV_CURRENT_THRESHOLD 10.0f
// Minimum time (ms) that pack current must stay below the OCV threshold
// before an OCV-based SOC update is considered valid
#define BMS_OCV_CURRENT_SETTLE_TIME_MS 1000UL

// Maximum allowable instantaneous pack discharge current (A)
#define BMS_MAX_DISCHARGE_PEAK_CURRENT 409.0f

// -----------------------------------------------------------------------------
// Balancing Settings
// -----------------------------------------------------------------------------
#define BALANCE_DELTA_V      0.05f   // Minimum delta between cells to start balancing (V)
#define BALANCE_MIN_VOLTAGE  3.6f     // Do not balance below this cell voltage (V)
#define BALANCE_MAX_TEMP     50.0f    // Do not balance above this temperature (°C)
#define BALANCE_OFFSET_V     0.03f   // Offset added to lowest cell voltage for target (V)







//Archive

// Battery

// // Official min pack voltage = 269V. 269 / 6 / 16 = 2.8020833333V
// #define CELL_EMPTY_VOLTAGE 2.9

// // Official max pack voltage = 398V. 398 / 6 / 16 = 4.1458333333V
// #define CELL_FULL_VOLTAGE 4.0

// #define CELL_UNDER_TEMPERATURE_FAULT_THRESHOLD 0    // degrees
// #define CELL_OVER_TEMPERATURE_WARNING_THRESHOLD 55  // degrees
// #define CELL_OVER_TEMPERATURE_FAULT_THRESHOLD 65    // degrees

// #define CHARGE_THROTTLE_TEMP_LOW  45                // Start throttling charge current when battery sensors above this temperature
// #define CHARGE_THROTTLE_TEMP_HIGH 65                // Top of the throttling scale. Limit current to CHARGE_CURRENT_MIN at and above this temperature
// #define CHARGE_CURRENT_MAX 125                      // ~50kw
// #define CHARGE_CURRENT_MIN 8                        // ~3.3kw

// #define BALANCE_INTERVAL 1200                       // number of seconds between balancing sessions

// #define WATCHDOG_TIMEOUT 150 // Set the watchdog timeout in milliseconds


#endif

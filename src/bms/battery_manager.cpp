#include <ACAN_T4.h>
#include <Arduino.h>

#include "bms/battery_manager.h"
#include "bms/current.h"
#include "bms/contactor_manager.h"
#include "utils/can_packer.h"
#include "utils/can_crc.h"
#include "utils/current_limit_lookup.h"
#include "utils/soc_lookup.h"
#include "utils/resistance_lookup.h"
#include "version.h"

#include <algorithm>
#include "serial_console.h"
#include <cmath>
#include <algorithm>

// #define DEBUG

BMS::BMS(BatteryPack &_batteryPack, Shunt_IVTS &_shunt, Contactormanager &_contactorManager)
    : batteryPack(_batteryPack),
      shunt(_shunt),
      contactorManager(_contactorManager)
{
    state = INIT;
    dtc = DTC_BMS_NONE;
    moduleToBeMonitored = 0;
    max_charge_current = 0.0f;
    max_discharge_current = 0.0f;
    current_limit_peak_discharge = 0.0f;
    current_limit_rms_discharge = 0.0f;
    current_limit_peak_charge = 0.0f;
    current_limit_rms_charge = 0.0f;
    current_limit_rms_derated_discharge = 0.0f;
    current_limit_rms_derated_charge = 0.0f;
    limit_cell_data_valid = false;
    high_temp_derate = 0.0f;
    current_limit_selected_discharge = 0.0f;
    current_limit_selected_charge = 0.0f;
    current_limit_last_ms = 0U;
    current_limit_final = 0.0f;
    current_limit_last_state = INIT;
    ready_to_shutdown = false;
    vcu_hv_request = false;
    vehicle_state = STATE_SLEEP;
    last_vehicle_state = STATE_SLEEP;
    msg1_counter = 0;
    msg2_counter = 0;
    msg3_counter = 0;
    msg4_counter = 0;
    msg5_counter = 0;
    vcu_counter = 0;
    last_vcu_msg = 0;
    vcu_timeout = false;
    balancing_status = BALANCING_NOT_EVALUATED;
    ocv_current_settle_start_ms = 0U;
    avg_energy_per_hour = 0.0f;
    remaining_wh = 0.0f;
    time_remaining_s = 0.0f;
    avg_power_w = 0.0f;
    last_instantaneous_power_w = 0.0f;
}

void BMS::initialize()
{
    persistent_storage.begin();
    apply_persistent_data(persistent_storage.load());

    // Set up CAN port
    ACAN_T4_Settings settings(500 * 1000); // 500 kbit/s
    settings.mTransmitBufferSize = 800;
    const uint32_t errorCode = ACAN_T4::BMS_CAN.begin(settings);

#ifdef DEBUG
    Serial.print("Bitrate prescaler: ");
    Serial.println(settings.mBitRatePrescaler);
    Serial.print("Propagation Segment: ");
    Serial.println(settings.mPropagationSegment);
    Serial.print("Phase segment 1: ");
    Serial.println(settings.mPhaseSegment1);
    Serial.print("Phase segment 2: ");
    Serial.println(settings.mPhaseSegment2);
    Serial.print("RJW: ");
    Serial.println(settings.mRJW);
    Serial.print("Triple Sampling: ");
    Serial.println(settings.mTripleSampling ? "yes" : "no");
    Serial.print("Actual bitrate: ");
    Serial.print(settings.actualBitRate());
    Serial.println(" bit/s");
    Serial.print("Exact bitrate ? ");
    Serial.println(settings.exactBitRate() ? "yes" : "no");
    Serial.print("Distance from wished bitrate: ");
    Serial.print(settings.ppmFromWishedBitRate());
    Serial.println(" ppm");
    Serial.print("Sample point: ");
    Serial.print(settings.samplePointFromBitStart());
    Serial.println("%");
#endif

    if (0 == errorCode)
    {
        Serial.println("BMS CAN ok");
    }
    else
    {
        Serial.print("Error BMS CAN: 0x");
        Serial.println(errorCode, HEX);
        dtc = static_cast<DTC_BMS>(dtc | DTC_BMS_CAN_INIT_ERROR);
    }
}

// ###############################################################################################################################################################################
//   Runnables
// ###############################################################################################################################################################################

void BMS::Task2Ms() { read_message(); }

void BMS::Task10Ms()
{
}

void BMS::Task100Ms()
{
    update_pack_voltage_diagnostics();
    update_cell_protection();
    update_state_machine();
    apply_contactor_request();
    update_current_limits();
    send_battery_status_message();
}

void BMS::Task1000Ms()
{
    //SOC & SOE function
    update_soc_coulomb_counting();

    //HMI function
    update_energy_metrics();

    //Current limiting function: see update_current_limits() (100 ms)
    lookup_internal_resistance_table();

    //Balance control function
    update_balancing();

    //Energy counters for the trip computer (BMS-REQ-026)
    send_energy_counter_message();

    //Firmware version for the receivers (#125)
    send_firmware_info_message();
}

void BMS::Monitor100Ms()
{
    send_contactor_telemetry_message();
}

// ###############################################################################################################################################################################
//   BMS State Machine
// ###############################################################################################################################################################################

// Use U1 as pack voltage and cross-check it against the available CMU sum.
// CMUs are polled sequentially (104 ms per round), so load changes can produce
// temporary differences. Set the mismatch DTC only after the configured tolerance
// is exceeded continuously for the debounce time; agreement clears it.
// Compare only after the pack was operating, with valid U1 and negative feedback
// closed. Missing prerequisites cancel the timer but preserve a confirmed DTC.
// U1 validity has its own DTC; these diagnostics alone do not control contactors.
void BMS::update_pack_voltage_diagnostics()
{
    const bool u1_valid = is_pack_voltage_valid();
    if (u1_valid)
        dtc = static_cast<DTC_BMS>(dtc & ~DTC_BMS_PACK_VOLTAGE_INVALID);
    else
        dtc = static_cast<DTC_BMS>(dtc | DTC_BMS_PACK_VOLTAGE_INVALID);

    // Wait for the first complete pack; retain comparison after a module drops out.
    if (batteryPack.getState() == BatteryPack::OPERATING)
        cmu_voltage_reference_ready = true;

    if (!u1_valid || !cmu_voltage_reference_ready ||
        !contactorManager.isNegativeContactorClosed())
    {
        voltage_mismatch_pending = false;
        return; // An unavailable comparison cannot clear a confirmed mismatch.
    }

    const float difference = std::fabs(get_pack_voltage() - batteryPack.get_pack_voltage());
    if (difference <= BMS_PACK_VOLTAGE_MISMATCH_V)
    {
        voltage_mismatch_pending = false;
        dtc = static_cast<DTC_BMS>(dtc & ~DTC_BMS_PACK_VOLTAGE_MISMATCH);
        return;
    }

    const uint32_t now = millis();
    if (!voltage_mismatch_pending)
    {
        voltage_mismatch_pending = true;
        voltage_mismatch_start_ms = now;
    }
    if (static_cast<uint32_t>(now - voltage_mismatch_start_ms) >=
        BMS_PACK_VOLTAGE_MISMATCH_TIME_MS)
        dtc = static_cast<DTC_BMS>(dtc | DTC_BMS_PACK_VOLTAGE_MISMATCH);
    // These diagnostic bits alone do not command contactors or change BMS state.
}

bool BMS::Debounce::update(bool condition, uint32_t now, uint32_t delay_ms)
{
    if (!condition)
    {
        active = false;
        return false;
    }
    if (!active)
    {
        active = true;
        since_ms = now;
    }
    return static_cast<uint32_t>(now - since_ms) >= delay_ms;
}

// Cell voltage and temperature protection (BMS-REQ-014/-015, BMS-DEC-018, #87). The current limits
// already reach 0 A at the warning thresholds (BMS-DEC-012); this adds the reports. Only valid cell
// data (pack OPERATING) are evaluated.
void BMS::update_cell_protection()
{
    const uint32_t now = millis();
    const bool valid = batteryPack.getState() == BatteryPack::OPERATING;
    const float v_max = batteryPack.get_highest_cell_voltage();
    const float v_min = batteryPack.get_lowest_cell_voltage();
    const float t_max = batteryPack.get_highest_temperature();

    uint8_t warnings = 0;
    if (warn_ov_.update(valid && v_max > CELL_WARN_OVERVOLTAGE_V, now, CELL_PROTECTION_DEBOUNCE_MS))
        warnings |= CELL_WARN_OVERVOLTAGE;
    if (warn_uv_.update(valid && v_min < CELL_WARN_UNDERVOLTAGE_V, now, CELL_PROTECTION_DEBOUNCE_MS))
        warnings |= CELL_WARN_UNDERVOLTAGE;
    if (warn_ot_.update(valid && t_max > CELL_WARN_OVERTEMP_C, now, CELL_PROTECTION_DEBOUNCE_MS))
        warnings |= CELL_WARN_OVERTEMP;
    cell_warnings = warnings;

    // Undervoltage is never a fault: it would be latched and block recharging (owner, #87).
    if (fault_ov_.update(valid && v_max > CELL_FAULT_OVERVOLTAGE_V, now, CELL_PROTECTION_DEBOUNCE_MS) ||
        fault_ot_.update(valid && t_max > CELL_FAULT_OVERTEMP_C, now, CELL_PROTECTION_DEBOUNCE_MS))
    {
        cell_limit_fault = true; // latched; the BMS FAULT is left only by a restart (BMS-DEC-017)
    }
}

void BMS::update_state_machine()
{
    BatteryPack::STATE_PACK pack_state = batteryPack.getState();
    Contactormanager::State contactor_state = contactorManager.getState();
    ShuntState shunt_state = param::state;

    if (ready_to_shutdown && state != SHUTDOWN)
    {
        store_persistent_and_reset_q_as();
        // TODO: analyse if task should also be stoped.
        state = SHUTDOWN; // limits: update_current_limits() (charge 0 A, discharge 50 A floor)
        return;
    }

    // A contactor fault while closed keeps the contactors closed (BMS-DEC-013) but is a fault.
    const bool contactor_fault =
        (contactor_state == Contactormanager::FAULT) || contactorManager.isFaultPending();

    // Transition to fault state whenever a critical component reports a fault.
    // A BMS FAULT never opens the contactors (BMS-REQ-016, BMS-DEC-013).
    if (pack_state == BatteryPack::FAULT ||
        contactor_fault ||
        shunt_state == ShuntState::FAULT ||
        cell_limit_fault)
    {
        if (cell_limit_fault)
        {
            dtc = static_cast<DTC_BMS>(dtc | DTC_BMS_CELL_LIMIT);
        }
        if (pack_state == BatteryPack::FAULT)
        {
            dtc = static_cast<DTC_BMS>(dtc | DTC_BMS_PACK_FAULT);
        }
        if (contactor_fault)
        {
            dtc = static_cast<DTC_BMS>(dtc | DTC_BMS_CONTACTOR_FAULT);
        }
        if (shunt_state == ShuntState::FAULT)
        {
            dtc = static_cast<DTC_BMS>(dtc | DTC_BMS_SHUNT_FAULT);
        }
        state = FAULT; // limits: update_current_limits(); contactors stay as they are (BMS-DEC-013)
        return;
    }

    switch (state)
    {
    case INIT:
        if (pack_state == BatteryPack::OPERATING &&
            shunt_state == ShuntState::OPERATING &&
            contactor_state != Contactormanager::INIT &&
            contactor_state != Contactormanager::FAULT)
        {
            state = OPERATING;
        }
        break;

    case OPERATING:
        break;

    case SHUTDOWN:
        // The BMS kept its power (ignition or another wake source held Kl.15v): the shutdown request
        // has been withdrawn, so this is a normal start attempt (owner, #127, BUG-43).
        if (!ready_to_shutdown)
        {
            state = INIT;
        }
        break;

    case FAULT:
        // Stay in fault until power cycle; keep contactors as-is
        break;
    }
}

// ###############################################################################################################################################################################
//   Battery Management Functions
// ###############################################################################################################################################################################

// Contactors close only while the BMS is OPERATING (owner, #127, BMS-REQ-010): in INIT, FAULT and
// SHUTDOWN a close is never started or continued, whatever requested it (VCU or console). Contactors
// that are already closed stay closed (BMS-DEC-013); they open only on the VCU's open request.
// Without valid VCU frames the last target is kept (BMS-REQ-011), so bench console commands work.
void BMS::apply_contactor_request()
{
    // The VCU's open request always passes, in every BMS state.
    if (!vcu_timeout && !vcu_hv_request)
    {
        contactorManager.open();
        return;
    }
    if (state != OPERATING)
    {
        if (contactorManager.getState() != Contactormanager::CLOSED)
        {
            contactorManager.open();
        }
        return;
    }
    if (!vcu_timeout)
    {
        contactorManager.close();
    }
}

void BMS::update_soc_coulomb_counting()
{
    const float lowest_v = batteryPack.get_lowest_cell_voltage();
    const float highest_v = batteryPack.get_highest_cell_voltage();
    const float avg_temp = batteryPack.get_average_temperature();

    coulomb_counting.update(lowest_v, highest_v, avg_temp);
    soc_coulomb_counting =
        std::clamp(param::soc_cc * 100.0f, 0.0f, 100.0f);
    // Corrected SOC in percent (BUG-22): today the coulomb counting SOC; used for the
    // remaining energy (0x41E) and the R0 lookup.
    soc = soc_coulomb_counting;
}

void BMS::update_energy_metrics() //FOr HMI
{
    static unsigned long last_sample_ms = 0;
    const unsigned long now_ms = millis();

    if (last_sample_ms == 0)
    {
        last_sample_ms = now_ms;
        return;
    }

    const unsigned long delta_ms = now_ms - last_sample_ms;
    last_sample_ms = now_ms;

    if (delta_ms == 0 || !is_pack_voltage_valid())
    {
        return;
    }

    const float dt = static_cast<float>(delta_ms) / 1000.0f;

    const float voltage = get_pack_voltage();
    const float current = param::current;
    const float power_w = voltage * current; // instantaneous power
    last_instantaneous_power_w = power_w;

    float alpha = dt / BMS_ENERGY_AVG_WINDOW_SEC;
    if (alpha > 1.0f)
    {
        alpha = 1.0f;
    }
    avg_power_w = alpha * power_w + (1.0f - alpha) * avg_power_w;
    avg_energy_per_hour = avg_power_w / 1000.0f; // convert W to kWh/h, sign preserved

    // TODO: replace SOC proxy with real SoE once available
    remaining_wh = (soc / 100.0f) * measured_capacity_Wh;

    const float available_wh = remaining_wh;
    const float deficit_wh = measured_capacity_Wh - remaining_wh;

    // Sign convention: charge positive, discharge negative (SAE J1939 SPN 5920, BMS-DEC-020).
    if (avg_power_w > BMS_ENERGY_MIN_VALID_POWER_W)
    {
        time_remaining_s = (deficit_wh * 3600.0f) / avg_power_w; // charging: time to full
    }
    else if (avg_power_w < -BMS_ENERGY_MIN_VALID_POWER_W)
    {
        time_remaining_s = (available_wh * 3600.0f) / -avg_power_w; // discharging: time to empty
    }
    else
    {
        time_remaining_s = 0.0f;
    }
}

void BMS::lookup_current_limits()
{
    // Use the coldest cell temperature of the pack as conservative limit.
    // Assumption: The coldest cell determines the safe current limits for both
    // charging and discharging operations.
    //ToDO: Limit Current , when temperature too high
    float temperature = batteryPack.get_lowest_temperature();

    // Lookup tables defined in utils/current_limit_lookup.h
    float discharge_peak = DISCHARGE_PEAK_CURRENT_LIMIT(temperature);
    float discharge_cont = DISCHARGE_CONT_CURRENT_LIMIT(temperature);
    float charge_peak = CHARGE_PEAK_CURRENT_LIMIT(temperature);
    float charge_cont = CHARGE_CONT_CURRENT_LIMIT(temperature);

    // Store results separately for charge and discharge
    current_limit_peak_discharge = discharge_peak; // default discharge limit
    current_limit_rms_discharge = discharge_cont;
    current_limit_peak_charge = charge_peak;
    current_limit_rms_charge = charge_cont;
}

void BMS::lookup_internal_resistance_table()
{
    // Use pack average temperature for resistance lookup
    const float avg_temp = batteryPack.get_average_temperature();
    const float soc_percent = soc;

    const float ir_mohm = RESISTANCE_FROM_SOC_TEMP(avg_temp, soc_percent, 0);
    internal_resistance_table = ir_mohm / 1000.0f; // convert mΩ to Ω
}

void BMS::estimate_internal_resistance_online()
{
    const float current_threshold = IR_ESTIMATION_CURRENT_STEP_THRESHOLD;
    const float alpha = IR_ESTIMATION_ALPHA;

    static bool first_run = true;
    static float last_pack_current = 0.0f;
    static float last_cell_voltage[CELLS_PER_MODULE * MODULES_PER_PACK] = {0};

    // Gather current and voltages
    pack_current = param::current;

    for (int i = 0; i < CELLS_PER_MODULE * MODULES_PER_PACK; ++i)
    {
        float v;
        if (batteryPack.get_cell_voltage(i, v))
        {
            cell_voltage[i] = v;
        }
        else
        {
            cell_voltage[i] = 0.0f;
        }
    }

    if (first_run)
    {
        last_pack_current = pack_current;
        for (int i = 0; i < CELLS_PER_MODULE * MODULES_PER_PACK; ++i)
        {
            last_cell_voltage[i] = cell_voltage[i];
            internal_resistance_estimated_cells[i] = 0.0f;
        }
        first_run = false;
        return;
    }

    float deltaI = pack_current - last_pack_current;

    if (std::fabs(deltaI) > current_threshold)
    {
        for (int i = 0; i < CELLS_PER_MODULE * MODULES_PER_PACK; ++i)
        {
            float deltaV = cell_voltage[i] - last_cell_voltage[i];
            float ir_sample = (deltaI != 0.0f) ? deltaV / deltaI : 0.0f;
            internal_resistance_estimated_cells[i] =
                alpha * ir_sample + (1.0f - alpha) * internal_resistance_estimated_cells[i];
        }
    }

    last_pack_current = pack_current;
    for (int i = 0; i < CELLS_PER_MODULE * MODULES_PER_PACK; ++i)
    {
        last_cell_voltage[i] = cell_voltage[i];
    }

    // Compute average pack internal resistance from estimated cell values
    float sum_ir = 0.0f;
    for (int i = 0; i < CELLS_PER_MODULE * MODULES_PER_PACK; ++i)
    {
        sum_ir += internal_resistance_estimated_cells[i];
    }
    internal_resistance_estimated =
        sum_ir / static_cast<float>(CELLS_PER_MODULE * MODULES_PER_PACK);
}

void BMS::select_internal_resistance_used() {}

void BMS::calculate_voltage_derate()
{
    // Derate discharge current using the lowest cell voltage in the pack
    float low_voltage = batteryPack.get_lowest_cell_voltage();

    float discharge_derate = 1.0f;
    // Gradually reduce discharge capability as cells approach the minimum cutoff
    if (low_voltage < V_MIN_DERATE && low_voltage > V_MIN_CUTOFF)
    {
        discharge_derate = (low_voltage - V_MIN_CUTOFF) / (V_MIN_DERATE - V_MIN_CUTOFF);
    }
    else if (low_voltage <= V_MIN_CUTOFF)
    {
        discharge_derate = 0.0f; // Below cutoff, no discharge allowed
    }

    current_limit_rms_derated_discharge = current_limit_rms_discharge * discharge_derate;

    // Derate charge current using the highest cell voltage in the pack
    float high_voltage = batteryPack.get_highest_cell_voltage();

    float charge_derate = 1.0f;
    // Limit charging as cells get close to the maximum voltage threshold
    if (high_voltage > V_MAX_DERATE && high_voltage < V_MAX_CUTOFF)
    {
        charge_derate = (V_MAX_CUTOFF - high_voltage) / (V_MAX_CUTOFF - V_MAX_DERATE);
    }
    else if (high_voltage >= V_MAX_CUTOFF)
    {
        charge_derate = 0.0f; // Above cutoff, charging not allowed
    }

    current_limit_rms_derated_charge = current_limit_rms_charge * charge_derate;
}



void BMS::calculate_rms_ema() {}

void BMS::calculate_dynamic_voltage_limit() {}

// Current limit chain, minimal version (BMS-REQ-013, BMS-DEC-012):
// table (coldest sensor) x voltage derating x high-temperature derating (hottest sensor)
// -> invalid cell data: 0 A -> state selection -> rate limiter (only while the state stays
// the same) -> discharge never below the limp-home current, in every state (owner decision).
// RMS/EMA limiter, dynamic voltage limit and other consumers are not implemented yet.
void BMS::update_current_limits()
{
    lookup_current_limits();
    calculate_voltage_derate();
    select_current_limit();
    select_limp_home();
    rate_limit_current();
}

void BMS::select_current_limit()
{
    const float t_min = batteryPack.get_lowest_temperature();
    const float t_max = batteryPack.get_highest_temperature();
    const float v_min = batteryPack.get_lowest_cell_voltage();
    const float v_max = batteryPack.get_highest_cell_voltage();

    // The pack helpers return sentinels (1000 degC, 10 V, 0 V, -50 degC) when no module
    // delivers data; those must never select a table value.
    limit_cell_data_valid = (batteryPack.getState() == BatteryPack::OPERATING) &&
                            (t_min >= SAFETY_LIMIT_MIN_OPERATION_TEMP) &&
                            (t_max <= SAFETY_LIMIT_MAX_OPERATION_TEMP) &&
                            (t_min <= t_max) &&
                            (v_min >= BMS_LIMIT_CELL_V_VALID_MIN) &&
                            (v_max <= BMS_LIMIT_CELL_V_VALID_MAX) &&
                            (v_min <= v_max);

    if (t_max <= BMS_HIGH_TEMP_DERATE_START_C)
    {
        high_temp_derate = 1.0f;
    }
    else if (t_max >= BMS_HIGH_TEMP_DERATE_END_C)
    {
        high_temp_derate = 0.0f;
    }
    else
    {
        high_temp_derate = (BMS_HIGH_TEMP_DERATE_END_C - t_max) /
                           (BMS_HIGH_TEMP_DERATE_END_C - BMS_HIGH_TEMP_DERATE_START_C);
    }

    if (limit_cell_data_valid)
    {
        current_limit_selected_discharge = current_limit_rms_derated_discharge * high_temp_derate;
        current_limit_selected_charge = current_limit_rms_derated_charge * high_temp_derate;
    }
    else
    {
        current_limit_selected_discharge = 0.0f;
        current_limit_selected_charge = 0.0f;
    }
}

void BMS::select_limp_home()
{
    switch (state)
    {
    case OPERATING:
        break;
    case FAULT:
        // No charging in FAULT; the discharge floor is applied in rate_limit_current().
        current_limit_selected_charge = BMS_LIMP_HOME_CHARGE_CURRENT;
        break;
    default: // INIT, SHUTDOWN
        current_limit_selected_discharge = 0.0f;
        current_limit_selected_charge = 0.0f;
        break;
    }
}

void BMS::rate_limit_current()
{
    const uint32_t now = millis();
    const float dt_s = (current_limit_last_ms == 0U) ? 0.0f
                                                     : static_cast<float>(now - current_limit_last_ms) / 1000.0f;
    current_limit_last_ms = now;
    const float step = BMS_CURRENT_LIMIT_RAMP_UP_A_PER_S * dt_s;

    if (state != current_limit_last_state)
    {
        // State change (e.g. start-up into OPERATING): take the new value at once.
        current_limit_final = current_limit_selected_discharge;
        max_charge_current = current_limit_selected_charge;
        current_limit_last_state = state;
    }
    else
    {
        // In operation lower limits take effect at once, higher limits ramp up.
        current_limit_final = std::min(current_limit_selected_discharge, current_limit_final + step);
        max_charge_current = std::min(current_limit_selected_charge, max_charge_current + step);
    }

    // Owner decision (BMS-DEC-012): the discharge limit sent to the VCU is never below the
    // limp-home current, in every state and whatever the other limits say.
    max_discharge_current = std::max(current_limit_final, BMS_LIMP_HOME_DISCHARGE_CURRENT);
}

void BMS::update_balancing()
{
    // Balancing needs valid cell data. Before the first OPERATING nothing is evaluated; after it
    // (FAULT, SHUTDOWN) balancing is switched off and reported as inhibited (#126).
    if (state != OPERATING)
    {
        batteryPack.set_balancing_active(false);
        if (state != INIT)
            balancing_status = BALANCING_INHIBITED;
        return;
    }

    // Check if any module is currently balancing. Cell voltages are unreliable
    // during balancing, so we only evaluate the target voltage when no module is
    // active. This avoids using wrong voltage readings while balancing.
    bool any_balancing = batteryPack.get_any_module_balancing();

    // Balancing is allowed in standby or charge vehicle states
    bool vehicle_ok = (vehicle_state == STATE_CHARGE) ||
                      (vehicle_state == STATE_STANDBY);

    if (!vehicle_ok)
    {
        // Vehicle state does not allow balancing: outputs off. An interrupted balancing is
        // pending until the next STANDBY/CHARGE; other results are kept (last evaluation).
        batteryPack.set_balancing_active(false);
        if (balancing_status == BALANCING_ACTIVE)
            balancing_status = BALANCING_PENDING;
        return;
    }

    if (any_balancing)
    {
        // Modules are bleeding, measurements may be inaccurate: keep the current request.
        return;
    }

    const float lowestV = batteryPack.get_lowest_cell_voltage();
    const float cellDelta = batteryPack.get_delta_cell_voltage();
    const bool temp_ok = batteryPack.get_highest_temperature() < BALANCE_MAX_TEMP;

    if (cellDelta <= BALANCE_DELTA_V)
    {
        // Balanced, whatever the voltage and temperature.
        batteryPack.set_balancing_active(false);
        balancing_status = BALANCING_FINISHED;
    }
    else if (temp_ok && lowestV > BALANCE_MIN_VOLTAGE)
    {
        batteryPack.set_balancing_voltage(lowestV + BALANCE_OFFSET_V);
        batteryPack.set_balancing_active(true);
        balancing_status = BALANCING_ACTIVE;
    }
    else
    {
        // Needed but blocked (cells too low or too hot).
        batteryPack.set_balancing_active(false);
        balancing_status = BALANCING_BLOCKED;
    }
}

// ###############################################################################################################################################################################
//   CAN Messaging
// ###############################################################################################################################################################################

// Read messages into modules and check alive
void BMS::read_message()
{
    CANMessage msg;

    if (ACAN_T4::BMS_CAN.receive(msg))
    {
        if (msg.id == BMS_VCU_MSG_ID && msg.len == 8)
        {
            uint8_t tmp[8];
            memcpy(tmp, msg.data, 8);
            tmp[7] = 0; // crc byte cleared
            uint8_t crc = can_crc8(tmp);

            if (crc == msg.data[7])
            {
                const int8_t raw_vehicle_state = static_cast<int8_t>(msg.data[0]);
                const VehicleState new_vehicle_state = static_cast<VehicleState>(raw_vehicle_state);
                const bool transitioned_to_standby = (new_vehicle_state == STATE_STANDBY) && (last_vehicle_state != STATE_STANDBY);

                vehicle_state = new_vehicle_state;
                if (transitioned_to_standby)
                {
                    store_persistent_and_reset_q_as();
                }
                last_vehicle_state = new_vehicle_state;

                ready_to_shutdown = msg.data[1];
                vcu_hv_request = (msg.data[2] != 0);

                vcu_counter = msg.data[6] & 0x0F;
                last_vcu_msg = millis();
                vcu_timeout = false;
                apply_contactor_request();
            }
        }
    }

    if ((millis() - last_vcu_msg) > BMS_VCU_TIMEOUT)
    {
        vcu_timeout = true;
    }
}

void BMS::send_battery_status_message()
{
    CANMessage msg;

    msg.id = BMS_MSG_VOLTAGE;
    msg.len = 8;
    // Last good U1 (initially zero); invalid/stale data is flagged in 0x41C byte 5.
    uint16_t pack_v = static_cast<uint16_t>(std::clamp(get_pack_voltage() * 10.0f, 0.0f, 65535.0f));
    uint16_t pack_i = static_cast<uint16_t>(std::clamp((param::current * 10.0f) + 5000.0f, 0.0f, 65535.0f));
    // Without any OPERATING module the pack getters return sentinels: send 0 (owner, BUG-12);
    // the invalidity is reported by DTC_BMS_PACK_FAULT / BMS FAULT.
    const bool cell_data_valid = batteryPack.has_valid_cell_data();
    auto to_u8 = [](float v) { return static_cast<uint8_t>(std::clamp(v, 0.0f, 255.0f)); };
    msg.data[0] = pack_v & 0xFF;
    msg.data[1] = pack_v >> 8;
    msg.data[2] = pack_i & 0xFF;
    msg.data[3] = pack_i >> 8;
    msg.data[4] = cell_data_valid ? to_u8(batteryPack.get_lowest_cell_voltage() * 50.0f) : 0;
    msg.data[5] = cell_data_valid ? to_u8(batteryPack.get_highest_cell_voltage() * 50.0f) : 0;
    msg.data[6] = msg1_counter & 0x0F;
    msg.data[7] = 0;
    msg.data[7] = can_crc8(msg.data);
    send_message(&msg);
    msg1_counter = (msg1_counter + 1) & 0x0F;

    msg.id = BMS_MSG_CELL_TEMP;
    uint8_t minT = cell_data_valid ? to_u8(batteryPack.get_lowest_temperature() + 40.0f) : 0;
    uint8_t maxT = cell_data_valid ? to_u8(batteryPack.get_highest_temperature() + 40.0f) : 0;
    float balancingTargetVoltage = batteryPack.get_balancing_active()
                                       ? batteryPack.get_balancing_voltage()
                                       : 0.0f;
    balancingTargetVoltage =
        std::clamp(balancingTargetVoltage, 0.0f, 5.1f);
    uint8_t balancingTarget = static_cast<uint8_t>(balancingTargetVoltage * 50.0f);
    const float cellDeltaScaled = cell_data_valid ? batteryPack.get_delta_cell_voltage() * 500.0f : 0.0f;
    uint8_t cellDelta = static_cast<uint8_t>(std::clamp(cellDeltaScaled, 0.0f, 255.0f));
    uint16_t packPower = static_cast<uint16_t>(std::clamp((param::power / 1000.0f) * 100.0f + 30000.0f, 0.0f, 65535.0f));
    msg.data[0] = minT;
    msg.data[1] = maxT;
    msg.data[2] = balancingTarget;
    msg.data[3] = cellDelta;
    msg.data[4] = packPower & 0xFF;
    msg.data[5] = packPower >> 8;
    msg.data[6] = msg2_counter & 0x0F;
    msg.data[7] = 0;
    msg.data[7] = can_crc8(msg.data);
    send_message(&msg);
    msg2_counter = (msg2_counter + 1) & 0x0F;

    msg.id = BMS_MSG_LIMITS;
    uint16_t maxD = (uint16_t)(max_discharge_current * 10.0f);
    uint16_t maxC = (uint16_t)(max_charge_current * 10.0f);
    msg.data[0] = maxD & 0xFF;
    msg.data[1] = maxD >> 8;
    msg.data[2] = maxC & 0xFF;
    msg.data[3] = maxC >> 8;
    msg.data[4] = static_cast<uint8_t>(contactorManager.getState());
    msg.data[5] = static_cast<uint8_t>(dtc);
    msg.data[6] = static_cast<uint8_t>((msg3_counter & 0x0F) | ((cell_warnings & 0x07) << 4)); // BMS-DEC-018
    msg.data[7] = 0;
    msg.data[7] = can_crc8(msg.data);
    send_message(&msg);
    msg3_counter = (msg3_counter + 1) & 0x0F;

    msg.id = BMS_MSG_SOC;
    const float soc_cc_percent = std::clamp(param::soc_cc * 100.0f, 0.0f, 100.0f);
    uint16_t soc16 = static_cast<uint16_t>(soc_cc_percent * 100.0f);
    const float soh_percent = std::clamp(param::soh * 100.0f, 0.0f, 100.0f);
    uint16_t soh16 = static_cast<uint16_t>(soh_percent * 100.0f);
    msg.data[0] = soc16 & 0xFF;
    msg.data[1] = soc16 >> 8;
    msg.data[2] = soh16 & 0xFF;
    msg.data[3] = soh16 >> 8;
    msg.data[4] = static_cast<uint8_t>(balancing_status);
    msg.data[5] = state;
    msg.data[6] = msg4_counter & 0x0F;
    msg.data[7] = 0;
    msg.data[7] = can_crc8(msg.data);
    send_message(&msg);
    msg4_counter = (msg4_counter + 1) & 0x0F;

    msg.id = BMS_MSG_HMI;
    const float clamped_energy = std::clamp(avg_energy_per_hour, -327.67f, 327.67f);
    const int16_t energy = static_cast<int16_t>(clamped_energy * 100.0f);
    const float clamped_time = std::clamp(time_remaining_s, 0.0f, 65535.0f);
    const uint16_t time_left = static_cast<uint16_t>(clamped_time);
    const float clamped_wh = std::clamp(remaining_wh, 0.0f, 65535.0f);
    const uint16_t wh_left = static_cast<uint16_t>(clamped_wh);
    msg.data[0] = static_cast<uint8_t>(energy & 0xFF);
    msg.data[1] = static_cast<uint8_t>((energy >> 8) & 0xFF);
    msg.data[2] = static_cast<uint8_t>(time_left & 0xFF);
    msg.data[3] = static_cast<uint8_t>(time_left >> 8);
    msg.data[4] = static_cast<uint8_t>(wh_left & 0xFF);
    msg.data[5] = static_cast<uint8_t>(wh_left >> 8);
    msg.data[6] = msg5_counter & 0x0F;
    msg.data[7] = 0;
    msg.data[7] = can_crc8(msg.data);
    send_message(&msg);

    msg5_counter = (msg5_counter + 1) & 0x0F;
}

void BMS::send_contactor_telemetry_message()
{
    CANMessage msg;
    msg.id = BMS_MSG_CONTACTOR_TELEMETRY;
    msg.len = 8;

    msg.data[0] = static_cast<uint8_t>(contactorManager.getState());
    msg.data[1] = static_cast<uint8_t>(contactorManager.getDTC());
    msg.data[2] = static_cast<uint8_t>(contactorManager.getPrechargeStrategy());
    msg.data[3] = static_cast<uint8_t>(contactorManager.getPositiveState());
    msg.data[4] = static_cast<uint8_t>(contactorManager.getPositiveDTC());
    msg.data[5] = static_cast<uint8_t>(contactorManager.getPrechargeState());
    msg.data[6] = static_cast<uint8_t>(contactorManager.getPrechargeDTC());
    msg.data[7] = (contactorManager.isNegativeContactorClosed() ? 1U : 0U) |
                  ((contactorManager.isContactorVoltageAvailable() ? 1U : 0U) << 1) |
                  ((contactorManager.getPositiveInputPin() ? 1U : 0U) << 2) |
                  ((contactorManager.getPrechargeInputPin() ? 1U : 0U) << 3) |
                  ((contactorManager.canOpenPositiveContactor() ? 1U : 0U) << 4);
    send_message(&msg);
}

// 0x420: energy counters since BMS start, unsigned 24 bit each in 0.01 kWh, wrapping modulo 2^24.
// Not stored: after a BMS restart both start at 0 again; the receiver detects the restart by a
// decreasing counter (BMS-DEC-015). Truncated, so the value never runs ahead of the energy.
void BMS::send_energy_counter_message()
{
    const auto to_raw24 = [](double wh) -> uint32_t {
        if (!(wh > 0.0))
            return 0U;
        const double units = std::floor(wh / 10.0);
        return static_cast<uint32_t>(std::fmod(units, 16777216.0));
    };
    const uint32_t discharged = to_raw24(get_energy_discharged_Wh());
    const uint32_t charged = to_raw24(get_energy_charged_Wh());

    CANMessage msg;
    msg.id = BMS_MSG_ENERGY_COUNTERS;
    msg.len = 8;
    msg.data[0] = static_cast<uint8_t>(discharged & 0xFF);
    msg.data[1] = static_cast<uint8_t>((discharged >> 8) & 0xFF);
    msg.data[2] = static_cast<uint8_t>((discharged >> 16) & 0xFF);
    msg.data[3] = static_cast<uint8_t>(charged & 0xFF);
    msg.data[4] = static_cast<uint8_t>((charged >> 8) & 0xFF);
    msg.data[5] = static_cast<uint8_t>((charged >> 16) & 0xFF);
    msg.data[6] = msg_energy_counter & 0x0F;
    msg.data[7] = 0;
    msg.data[7] = can_crc8(msg.data);
    send_message(&msg);
    msg_energy_counter = (msg_energy_counter + 1) & 0x0F;
}

// 0x421: firmware version and git commit (#125, BMS-DEC-016). Static information: no counter/CRC.
void BMS::send_firmware_info_message()
{
    const uint32_t hash = static_cast<uint32_t>(FW_GIT_HASH);
    CANMessage msg;
    msg.id = BMS_MSG_FIRMWARE_INFO;
    msg.len = 8;
    msg.data[0] = FW_VERSION_MAJOR;
    msg.data[1] = FW_VERSION_MINOR;
    msg.data[2] = FW_VERSION_PATCH;
    msg.data[3] = static_cast<uint8_t>(hash >> 24); // big endian: reads like the hex hash
    msg.data[4] = static_cast<uint8_t>(hash >> 16);
    msg.data[5] = static_cast<uint8_t>(hash >> 8);
    msg.data[6] = static_cast<uint8_t>(hash);
    msg.data[7] = (FW_GIT_DIRTY ? 0x01U : 0x00U) | (FW_GIT_HASH_KNOWN ? 0x00U : 0x02U);
    send_message(&msg);
}

void BMS::send_message(CANMessage *frame)
{
    if (ACAN_T4::BMS_CAN.tryToSend(*frame))
    {
        // Serial.println("Send ok");
    }
    else
    {
        dtc = static_cast<DTC_BMS>(dtc | DTC_BMS_CAN_SEND_ERROR);
        // Serial.println("Send nok");
    }
}

// ###############################################################################################################################################################################
//   Storing Persistent Values
// ###############################################################################################################################################################################

void BMS::apply_persistent_data(const PersistentDataStorage::PersistentData &data)
{
    const float q_as_ref = param::as;
    const float b_as_runtime = data.b_as + q_as_ref;
    const float q_low_as_runtime = data.q_low_as + q_as_ref;

    energy_initial_Wh = data.energy_initial_Wh;
    measured_capacity_Wh = data.measured_capacity_Wh;
    coulomb_counting.initialise(b_as_runtime,
                                data.C_as,
                                data.soh,
                                data.have_low_anchor != 0U,
                                q_low_as_runtime,
                                data.soc_low_anchor,
                                data.was_above_high_set != 0U);
    contactorManager.setPrechargeStrategy(
        static_cast<Contactormanager::PrechargeStrategy>(data.contactor_precharge_strategy));
    contactorManager.setPositiveOpenCurrentLimit(data.contactor_positive_open_current_limit_A);
}

PersistentDataStorage::PersistentData BMS::collect_persistent_data() const
{
    const float q_as_ref = param::q_as;

    PersistentDataStorage::PersistentData data;
    data.energy_initial_Wh = energy_initial_Wh;
    data.measured_capacity_Wh = measured_capacity_Wh;
    data.b_as = coulomb_counting.b_as() - q_as_ref;
    data.C_as = coulomb_counting.C_as();
    data.soh = coulomb_counting.soh();
    data.have_low_anchor = static_cast<uint8_t>(coulomb_counting.have_low_anchor());
    data.q_low_as = coulomb_counting.q_low_as() - q_as_ref;
    data.soc_low_anchor = coulomb_counting.soc_low_anchor();
    data.was_above_high_set = static_cast<uint8_t>(coulomb_counting.was_above_high_set());
    data.contactor_precharge_strategy =
        static_cast<uint8_t>(contactorManager.getPrechargeStrategy());
    data.contactor_positive_open_current_limit_A =
        contactorManager.getPositiveOpenCurrentLimit();
    return data;
}

void BMS::store_persistent_and_reset_q_as()
{
    // Ensure q_as param reflects the latest shunt counter before rebasing.
    update_soc_coulomb_counting();

    const PersistentDataStorage::PersistentData data = collect_persistent_data();
    persistent_storage.save(data);

    // Reset shunt charge counter after persisting so runtime q frame restarts at zero.
    shunt.resetAs();

    // Re-apply the same persistent data in the new q_as frame (q_as == 0).
    apply_persistent_data(data);
}

PersistentDataStorage::PersistentData BMS::get_persistent_data() const
{
    return collect_persistent_data();
}

void BMS::update_persistent_data(const PersistentDataStorage::PersistentData &data)
{
    apply_persistent_data(data);
    store_persistent_and_reset_q_as();
}

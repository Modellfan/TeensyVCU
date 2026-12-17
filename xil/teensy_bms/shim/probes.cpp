// TeensyVCU probes: read-only views on firmware internals for the SIL bench.
// Only public getters and globals are used; the firmware is not modified.
#include "xil_abi.h"

#include "comms_bms.h"
#include "bms/hv_monitor.h"
#include "bms/coulomb_counting.h"

#include <string>

namespace
{
double b(bool v) { return v ? 1.0 : 0.0; }

void reg(const std::string &name, xil::ProbeFn fn)
{
    // Names must outlive the registry; leak intentionally (one-time setup).
    xil::register_probe((new std::string(name))->c_str(), std::move(fn));
}
} // namespace

extern "C" void xil_project_register_probes(void)
{
    // ---- BMS ----
    reg("bms.state", [] { return (double)battery_manager.get_state(); });
    reg("bms.dtc", [] { return (double)battery_manager.get_dtc(); });
    reg("bms.cell_warnings", [] { return (double)battery_manager.get_cell_warnings(); });
    reg("bms.pack_voltage", [] { return battery_manager.get_pack_voltage(); });
    reg("bms.pack_voltage_valid", [] { return b(battery_manager.is_pack_voltage_valid()); });
    reg("bms.vehicle_state", [] { return (double)battery_manager.get_vehicle_state(); });
    reg("bms.ready_to_shutdown", [] { return b(battery_manager.get_ready_to_shutdown()); });
    reg("bms.vcu_timeout", [] { return b(battery_manager.get_vcu_timeout()); });
    reg("bms.max_charge_current", [] { return battery_manager.get_max_charge_current(); });
    reg("bms.max_discharge_current", [] { return battery_manager.get_max_discharge_current(); });
    reg("bms.soc", [] { return battery_manager.get_soc(); });
    reg("bms.soc_coulomb_counting", [] { return battery_manager.get_soc_coulomb_counting(); });
    reg("bms.limit_peak_discharge", [] { return battery_manager.get_current_limit_peak_discharge(); });
    reg("bms.limit_rms_discharge", [] { return battery_manager.get_current_limit_rms_discharge(); });
    reg("bms.limit_peak_charge", [] { return battery_manager.get_current_limit_peak_charge(); });
    reg("bms.limit_rms_charge", [] { return battery_manager.get_current_limit_rms_charge(); });
    reg("bms.limit_rms_derated_discharge", [] { return battery_manager.get_current_limit_rms_derated_discharge(); });
    reg("bms.limit_rms_derated_charge", [] { return battery_manager.get_current_limit_rms_derated_charge(); });
    reg("bms.limit_selected_discharge", [] { return battery_manager.get_current_limit_selected_discharge(); });
    reg("bms.limit_selected_charge", [] { return battery_manager.get_current_limit_selected_charge(); });
    reg("bms.high_temp_derate", [] { return battery_manager.get_high_temp_derate(); });
    reg("bms.limit_cell_data_valid", [] { return b(battery_manager.is_limit_cell_data_valid()); });
    reg("shunt.as_rebase_count", [] { return (double)param::as_rebase_count; });
    reg("bms.balancing_status", [] { return (double)battery_manager.get_balancing_status(); });
    reg("bms.energy_discharged_wh", [] { return battery_manager.get_energy_discharged_Wh(); });
    reg("bms.energy_charged_wh", [] { return battery_manager.get_energy_charged_Wh(); });
    reg("shunt.wh_rebase_count", [] { return (double)shunt.energy_wh_rebase_count(); });

    // ---- Coulomb counting ----
    reg("cc.soc_cc", [] { return param::soc_cc; });
    reg("cc.soc_ocv", [] { return param::soc_ocv; });
    reg("cc.ocv_valid", [] { return b(param::ocv_valid); });
    reg("cc.b_as", [] { return param::b_as; });
    reg("cc.C_as", [] { return param::C_as; });
    reg("cc.soh", [] { return param::soh; });
    reg("cc.q_as", [] { return param::q_as; });
    reg("cc.have_low_anchor", [] { return b(param::have_low_anchor); });
    reg("cc.q_low_as", [] { return param::q_low_as; });
    reg("cc.soc_low_anchor", [] { return param::soc_low_anchor; });
    reg("cc.was_above_high_set", [] { return b(param::was_above_high_set); });
    reg("cc.state", [] { return (double)param::coulomb_state; });

    // ---- Pack ----
    reg("pack.state", [] { return (double)batteryPack.getState(); });
    reg("pack.dtc", [] { return (double)batteryPack.getDTC(); });
    reg("pack.voltage", [] { return batteryPack.get_pack_voltage(); });
    reg("pack.cell_min", [] { return batteryPack.get_lowest_cell_voltage(); });
    reg("pack.cell_max", [] { return batteryPack.get_highest_cell_voltage(); });
    reg("pack.cell_delta", [] { return batteryPack.get_delta_cell_voltage(); });
    reg("pack.temp_min", [] { return batteryPack.get_lowest_temperature(); });
    reg("pack.temp_max", [] { return batteryPack.get_highest_temperature(); });
    reg("pack.temp_avg", [] { return batteryPack.get_average_temperature(); });
    reg("pack.balancing_active", [] { return b(batteryPack.get_balancing_active()); });
    reg("pack.balancing_voltage", [] { return batteryPack.get_balancing_voltage(); });
    reg("pack.any_module_balancing", [] { return b(batteryPack.get_any_module_balancing()); });

    for (int m = 0; m < MODULES_PER_PACK; ++m)
    {
        const std::string p = "module" + std::to_string(m) + ".";
        reg(p + "state", [m] { return (double)batteryPack.modules[m].getState(); });
        reg(p + "dtc", [m] { return (double)batteryPack.modules[m].getDTC(); });
        reg(p + "crc_failures", [m] { return (double)batteryPack.modules[m].get_crc_failure_count(); });
        reg(p + "voltage", [m] { return batteryPack.modules[m].get_voltage(); });
        reg(p + "temp_internal", [m] { return batteryPack.modules[m].get_internal_temperature(); });
        for (int c = 0; c < CELLS_PER_MODULE; ++c)
        {
            reg(p + "cell" + std::to_string(c), [m, c] { return batteryPack.modules[m].get_cell_voltage(c); });
            reg(p + "bal" + std::to_string(c), [m, c] { return b(batteryPack.modules[m].get_balancing(c)); });
        }
        for (int t = 0; t < TEMPS_PER_MODULE; ++t)
            reg(p + "temp" + std::to_string(t), [m, t] { return batteryPack.modules[m].get_temperature(t); });
    }

    // ---- Contactors ----
    reg("contactor.state", [] { return (double)contactor_manager.getState(); });
    reg("contactor.dtc", [] { return (double)contactor_manager.getDTC(); });
    reg("contactor.positive_state", [] { return (double)contactor_manager.getPositiveState(); });
    reg("contactor.positive_dtc", [] { return (double)contactor_manager.getPositiveDTC(); });
    reg("contactor.precharge_state", [] { return (double)contactor_manager.getPrechargeState(); });
    reg("contactor.precharge_dtc", [] { return (double)contactor_manager.getPrechargeDTC(); });
    reg("contactor.negative_closed", [] { return b(contactor_manager.isNegativeContactorClosed()); });
    reg("contactor.supply_ok", [] { return b(contactor_manager.isContactorVoltageAvailable()); });
    reg("contactor.precharge_strategy", [] { return (double)contactor_manager.getPrechargeStrategy(); });
    reg("contactor.open_current_limit", [] { return contactor_manager.getPositiveOpenCurrentLimit(); });

    // ---- Shunt / HV monitor ----
    reg("shunt.state", [] { return (double)param::state; });
    reg("shunt.dtc", [] { return (double)param::dtc; });
    reg("shunt.current", [] { return param::current; });
    reg("shunt.current_avg", [] { return param::current_avg; });
    reg("shunt.u1", [] { return param::u_input_hvbox; });
    reg("shunt.u2", [] { return param::u_output_hvbox; });
    reg("shunt.u3", [] { return param::u3; });
    reg("shunt.temp", [] { return param::temp; });
    reg("shunt.power", [] { return param::power; });
    reg("shunt.as", [] { return param::as; });
    reg("shunt.wh", [] { return param::wh; });
    reg("hvmon.state", [] { return (double)param::hv_monitor_state; });
    reg("hvmon.dtc", [] { return (double)param::hv_monitor_dtc; });
    reg("hvmon.voltage_matched", [] { return b(param::voltage_matched); });
}

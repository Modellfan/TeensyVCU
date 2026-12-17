"""Dashboard layout for the TeensyVCU bench (consumed by the generic xilbench UI)."""

from __future__ import annotations

from ..protocol import (BALANCING_STATUS, BMS_DTC_BITS, CONTACTOR_DTC_BITS, CONTACTOR_MANAGER_DTC_BITS, CONTACTOR_MANAGER_STATES,
                        CONTACTOR_STATES, MODULE_DTC_BITS, MODULE_STATES, PACK_DTC_BITS, SHUNT_DTC_BITS,
                        VEHICLE_STATES)

BMS3 = {"0": "INIT", "1": "OPERATING", "2": "FAULT"}
BMS4 = {"0": "INIT", "1": "OPERATING", "2": "SHUTDOWN", "3": "FAULT"}  # BMS::STATE_BMS
VS = {str(v): k for k, v in VEHICLE_STATES.items()}


def _e(d: dict) -> dict:
    return {str(k): v for k, v in d.items()}


def build_layout(n_model_modules: int = 7, fw_modules: int = 8) -> dict:
    ok_bad = {"good": [1], "bad": [2]}
    bms_status = {"type": "kv", "title": "BMS (firmware)", "span": 4, "rows": [
        {"label": "BMS state", "sig": "dut.bms.state", "enum": BMS4, "good": [1], "bad": [3]},
        {"label": "BMS DTC", "sig": "dut.bms.dtc", "bits": _e(BMS_DTC_BITS)},
        {"label": "Pack state", "sig": "dut.pack.state", "enum": BMS3, **ok_bad},
        {"label": "Pack DTC", "sig": "dut.pack.dtc", "bits": _e(PACK_DTC_BITS)},
        {"label": "Shunt state", "sig": "dut.shunt.state", "enum": BMS3, **ok_bad},
        {"label": "Shunt DTC", "sig": "dut.shunt.dtc", "bits": _e(SHUNT_DTC_BITS)},
        {"label": "HV monitor", "sig": "dut.hvmon.state", "enum": BMS3, **ok_bad},
        {"label": "Voltage matched", "sig": "dut.hvmon.voltage_matched", "enum": {"0": "no", "1": "yes"}},
        {"label": "Vehicle state (rx)", "sig": "dut.bms.vehicle_state", "enum": VS},
        {"label": "VCU timeout", "sig": "dut.bms.vcu_timeout", "enum": {"0": "no", "1": "TIMEOUT"}, "bad": [1], "good": [0]},
        {"label": "Max discharge", "sig": "dut.bms.max_discharge_current", "digits": 1, "unit": "A"},
        {"label": "Max charge", "sig": "dut.bms.max_charge_current", "digits": 1, "unit": "A"},
        {"label": "SOC (cc)", "sig": "dut.cc.soc_cc", "digits": 4},
        {"label": "Balancing active", "sig": "dut.pack.balancing_active", "enum": {"0": "no", "1": "yes"}},
        {"label": "Balancing target", "sig": "dut.pack.balancing_voltage", "digits": 3, "unit": "V"},
    ]}
    contactors = {"type": "kv", "title": "Contactors", "span": 4, "rows": [
        {"label": "Manager state", "sig": "dut.contactor.state", "enum": _e(CONTACTOR_MANAGER_STATES), "good": [4], "bad": [7], "warn": [2, 3, 5, 6]},
        {"label": "Manager DTC", "sig": "dut.contactor.dtc", "bits": _e(CONTACTOR_MANAGER_DTC_BITS)},
        {"label": "Positive", "sig": "dut.contactor.positive_state", "enum": _e(CONTACTOR_STATES), "good": [3], "bad": [5]},
        {"label": "Positive DTC", "sig": "dut.contactor.positive_dtc", "bits": _e(CONTACTOR_DTC_BITS)},
        {"label": "Precharge", "sig": "dut.contactor.precharge_state", "enum": _e(CONTACTOR_STATES), "good": [3], "bad": [5]},
        {"label": "Precharge DTC", "sig": "dut.contactor.precharge_dtc", "bits": _e(CONTACTOR_DTC_BITS)},
        {"label": "Strategy", "sig": "dut.contactor.precharge_strategy", "enum": {"0": "TIMED_DELAY", "1": "VOLTAGE_MATCH"}},
        {"label": "Coil out pos / pre", "sig": "io.pos_coil", "enum": {"0": "off", "1": "ON"}},
        {"label": "", "sig": "io.pre_coil", "enum": {"0": "off", "1": "ON"}},
        {"label": "Pos opened under load", "sig": "hv.pos_break_under_load", "digits": 0},
        {"label": "Max break current pos", "sig": "hv.pos_max_break_a", "digits": 1, "unit": "A"},
        {"label": "Precharge energy", "sig": "hv.e_precharge_j", "digits": 0, "unit": "J"},
        {"label": "Precharge overheat", "sig": "hv.precharge_overheat", "enum": {"0": "no", "1": "YES"}, "bad": [1], "good": [0]},
    ]}
    vcu_view = {"type": "kv", "title": "VCU view (CAN 0x41A-0x41E, 0x420)", "span": 4, "rows": [
        {"label": "BMS frames alive", "sig": "vcu.bms_alive", "enum": {"0": "NO", "1": "yes"}, "good": [1], "bad": [0]},
        {"label": "Pack voltage", "sig": "vcu.rx.voltage.pack_voltage", "digits": 1, "unit": "V"},
        {"label": "Pack current", "sig": "vcu.rx.voltage.pack_current", "digits": 1, "unit": "A"},
        {"label": "Cell min / max", "sig": "vcu.rx.voltage.cell_min", "digits": 2, "unit": "V"},
        {"label": "", "sig": "vcu.rx.voltage.cell_max", "digits": 2, "unit": "V"},
        {"label": "Temp min / max", "sig": "vcu.rx.temp.temp_min", "digits": 0, "unit": "°C"},
        {"label": "", "sig": "vcu.rx.temp.temp_max", "digits": 0, "unit": "°C"},
        {"label": "Max discharge", "sig": "vcu.rx.limits.max_discharge", "digits": 1, "unit": "A"},
        {"label": "Max charge", "sig": "vcu.rx.limits.max_charge", "digits": 1, "unit": "A"},
        {"label": "Contactor state", "sig": "vcu.rx.limits.contactor_state", "enum": _e(CONTACTOR_MANAGER_STATES)},
        {"label": "DTC", "sig": "vcu.rx.limits.dtc", "bits": _e(BMS_DTC_BITS)},
        {"label": "SOC / SOH", "sig": "vcu.rx.soc.soc", "digits": 2, "unit": "%"},
        {"label": "", "sig": "vcu.rx.soc.soh", "digits": 2, "unit": "%"},
        {"label": "Balancing status", "sig": "vcu.rx.soc.balancing_status", "enum": _e(BALANCING_STATUS)},
        {"label": "Energy out / in (0x420)", "sig": "vcu.rx.energy.energy_discharged_kwh", "digits": 2, "unit": "kWh"},
        {"label": "", "sig": "vcu.rx.energy.energy_charged_kwh", "digits": 2, "unit": "kWh"},
        {"label": "CRC / counter errors", "sig": "vcu.crc_errors", "digits": 0},
        {"label": "", "sig": "vcu.counter_errors", "digits": 0},
    ]}
    overview = {"title": "Overview", "panels": [
        {"type": "schematic", "title": "High-voltage circuit", "subtitle": "model state, firmware values marked fw",
         "src": "/assets/hv_schematic.svg", "span": 8},
        {"type": "params", "title": "Drive the vehicle", "span": 4, "nodes": ["vcu", "hv", "scenario"], "groups": ["control"]},
        bms_status, contactors, vcu_view,
        {"type": "chart", "title": "Voltages", "span": 6, "window": 60, "series": [
            {"sig": "pack.voltage", "label": "pack (model)"}, {"sig": "hv.v_dc", "label": "DC link (model)"},
            {"sig": "dut.shunt.u1", "label": "U1 (fw)"}, {"sig": "dut.shunt.u2", "label": "U2 (fw)"}]},
        {"type": "chart", "title": "Current and limits", "span": 6, "window": 60, "series": [
            {"sig": "pack.current_a", "label": "pack current (model, +dis)"},
            {"sig": "dut.shunt.current", "label": "shunt (fw, +chg)"},
            {"sig": "dut.bms.max_discharge_current", "label": "max discharge"},
            {"sig": "dut.bms.max_charge_current", "label": "max charge"}]},
        {"type": "events", "title": "Events", "span": 12},
    ]}

    temps = {"type": "kv", "title": "Module temperatures (model)", "span": 4, "rows": [
        {"label": f"module {m}", "sig": f"pack.m{m}.temp", "digits": 1, "unit": "°C"} for m in range(n_model_modules)]}
    fw_modules_kv = {"type": "kv", "title": "Modules (firmware)", "span": 4, "rows": []}
    for m in range(fw_modules):
        fw_modules_kv["rows"] += [
            {"label": f"module {m} state", "sig": f"dut.module{m}.state", "enum": _e(MODULE_STATES), **ok_bad},
            {"label": f"module {m} DTC", "sig": f"dut.module{m}.dtc", "bits": _e(MODULE_DTC_BITS)},
        ]
    battery = {"title": "Battery", "panels": [
        {"type": "heatmap", "title": "Cell voltages - model", "subtitle": "dot = balancing", "span": 6,
         "pattern": "pack.m{r}.c{c}.v", "marker": "pack.m{r}.c{c}.bal", "rows": n_model_modules, "cols": 12,
         "rowLabel": "mod {r}", "unit": "V", "minSpan": 0.01},
        {"type": "heatmap", "title": "Cell voltages - firmware", "subtitle": "row = CMU id", "span": 6,
         "pattern": "dut.module{r}.cell{c}", "marker": "dut.module{r}.bal{c}", "rows": fw_modules, "cols": 12,
         "rowLabel": "id {r}", "unit": "V", "minSpan": 0.01, "ignoreZero": True},
        {"type": "heatmap", "title": "Cell SOC - model", "span": 6, "pattern": "pack.m{r}.c{c}.soc",
         "rows": n_model_modules, "cols": 12, "rowLabel": "mod {r}", "unit": "%", "digits": 1, "minSpan": 1},
        temps, fw_modules_kv,
        {"type": "chart", "title": "Cell min / max", "span": 6, "window": 120, "series": [
            {"sig": "pack.cell_v_min", "label": "min (model)"}, {"sig": "pack.cell_v_max", "label": "max (model)"},
            {"sig": "dut.pack.cell_min", "label": "min (fw)"}, {"sig": "dut.pack.cell_max", "label": "max (fw)"}]},
        {"type": "params", "title": "Pack and CMU", "span": 6, "nodes": ["pack", "cmu"], "groups": ["control", "settings"]},
    ]}
    soc = {"title": "Shunt & SOC", "panels": [
        {"type": "kv", "title": "Shunt (firmware view)", "span": 4, "rows": [
            {"label": "Current", "sig": "dut.shunt.current", "digits": 2, "unit": "A"},
            {"label": "Current avg", "sig": "dut.shunt.current_avg", "digits": 2, "unit": "A"},
            {"label": "U1 / U2", "sig": "dut.shunt.u1", "digits": 2, "unit": "V"},
            {"label": "", "sig": "dut.shunt.u2", "digits": 2, "unit": "V"},
            {"label": "Temperature", "sig": "dut.shunt.temp", "digits": 1, "unit": "°C"},
            {"label": "Power", "sig": "dut.shunt.power", "digits": 0, "unit": "W"},
            {"label": "As counter", "sig": "dut.shunt.as", "digits": 1, "unit": "As"},
            {"label": "Wh counter", "sig": "dut.shunt.wh", "digits": 1, "unit": "Wh"},
            {"label": "Shunt run mode (model)", "sig": "shunt.run", "enum": {"0": "STOP", "1": "RUN"}},
            {"label": "Last command (model)", "sig": "shunt.last_command"},
        ]},
        {"type": "kv", "title": "Coulomb counting (firmware)", "span": 4, "rows": [
            {"label": "SOC cc", "sig": "dut.cc.soc_cc", "digits": 4},
            {"label": "SOC OCV", "sig": "dut.cc.soc_ocv", "digits": 4},
            {"label": "OCV valid", "sig": "dut.cc.ocv_valid", "enum": {"0": "no", "1": "yes"}},
            {"label": "b_as", "sig": "dut.cc.b_as", "digits": 0, "unit": "As"},
            {"label": "C_as", "sig": "dut.cc.C_as", "digits": 0, "unit": "As"},
            {"label": "SOH", "sig": "dut.cc.soh", "digits": 3},
            {"label": "q_as", "sig": "dut.cc.q_as", "digits": 0, "unit": "As"},
            {"label": "low anchor", "sig": "dut.cc.have_low_anchor", "enum": {"0": "no", "1": "yes"}},
            {"label": "was above high", "sig": "dut.cc.was_above_high_set", "enum": {"0": "no", "1": "yes"}},
            {"label": "BMS soc (unused member)", "sig": "dut.bms.soc", "digits": 3},
        ]},
        {"type": "kv", "title": "Current limits (firmware internals)", "span": 4, "rows": [
            {"label": "Peak discharge", "sig": "dut.bms.limit_peak_discharge", "digits": 1, "unit": "A"},
            {"label": "RMS discharge", "sig": "dut.bms.limit_rms_discharge", "digits": 1, "unit": "A"},
            {"label": "Derated discharge", "sig": "dut.bms.limit_rms_derated_discharge", "digits": 1, "unit": "A"},
            {"label": "Peak charge", "sig": "dut.bms.limit_peak_charge", "digits": 1, "unit": "A"},
            {"label": "RMS charge", "sig": "dut.bms.limit_rms_charge", "digits": 1, "unit": "A"},
            {"label": "Derated charge", "sig": "dut.bms.limit_rms_derated_charge", "digits": 1, "unit": "A"},
            {"label": "Sent max discharge", "sig": "dut.bms.max_discharge_current", "digits": 1, "unit": "A"},
            {"label": "Sent max charge", "sig": "dut.bms.max_charge_current", "digits": 1, "unit": "A"},
            {"label": "Coldest sensor (fw)", "sig": "dut.pack.temp_min", "digits": 1, "unit": "°C"},
        ]},
        {"type": "chart", "title": "SOC: firmware vs. model", "span": 8, "window": 300, "series": [
            {"sig": "dut.cc.soc_cc", "label": "soc_cc (fw, 0..1)"}, {"sig": "pack.soc_frac", "label": "true SOC (model, 0..1)"},
            {"sig": "dut.cc.soc_ocv", "label": "soc_ocv (fw)"}]},
        {"type": "params", "title": "Shunt", "span": 4, "nodes": ["shunt"], "groups": ["control", "settings"]},
    ]}
    can = {"title": "CAN", "panels": [
        {"type": "trace", "title": "Trace", "subtitle": "blue = firmware TX, amber = hardware RX", "span": 12},
        {"type": "kv", "title": "Firmware CAN controller", "span": 6, "rows": [
            {"label": f"{b} rx dropped", "sig": f"dut.can.{b}.rx_dropped", "digits": 0} for b in ("shunt", "battery", "vcu")] + [
            {"label": f"{b} tx rejected", "sig": f"dut.can.{b}.tx_rejected", "digits": 0} for b in ("shunt", "battery", "vcu")]},
        {"type": "kv", "title": "Cycle times seen by the VCU", "span": 6, "rows": [
            {"label": f"0x{i:03X}", "sig": f"vcu.period_ms.{i:03X}", "digits": 1, "unit": "ms"} for i in range(0x41A, 0x41F)]},
    ]}
    fw = {"title": "Firmware console", "panels": [
        {"type": "console", "title": "Serial console (Teensy USB serial)", "node": "dut", "span": 8, "quick": [
            {"label": "help", "cmd": "h"}, {"label": "BMS", "cmd": "B"}, {"label": "contactors", "cmd": "s"},
            {"label": "pack", "cmd": "p"}, {"label": "shunt", "cmd": "i"}, {"label": "persistent", "cmd": "P"}]},
        {"type": "params", "title": "ECU", "span": 4, "nodes": ["dut"], "open": True},
    ]}
    faults = {"title": "Fault injection", "panels": [
        {"type": "params", "title": f"{n} faults", "span": 6, "nodes": [n], "groups": ["faults"], "open": True}
        for n in ("hv", "cmu", "pack", "shunt", "vcu", "dut")
    ] + [{"type": "params", "title": "Scenarios", "span": 6, "nodes": ["scenario"], "groups": ["control"]}]}
    return {"tabs": [overview, battery, soc, can, fw, faults]}

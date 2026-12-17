"""Simulink-style harness model of the TeensyVCU bench (drawn by xilbench /simulink).

Blocks map to bench nodes (their parameters become the block mask), lines carry a
signal path for the live value label, dashboard blocks bind to signals without
wires, and charts show firmware state machines (Stateflow-like animation).
"""

from __future__ import annotations

from .sl_charts import build_charts

from ..protocol import CONTACTOR_MANAGER_STATES, VEHICLE_STATES

VS = {str(v): k for k, v in VEHICLE_STATES.items()}


def build_sl_model(n_modules: int = 7, module_ids: list[int] | None = None) -> dict:
    blocks = [
        {"id": "seq", "type": "testseq", "title": "Test Sequence", "node": "scenario", "x": 40, "y": 60, "w": 150, "h": 90,
         "out": ["VehicleState", "HVRequest"], "desc": "Scenario player (JSON steps in teensy_bms/scenarios). Double-click: Test Sequence editor."},
        {"id": "vcu", "type": "plant", "title": "VCU", "subtitle": "ZombieVerter role", "node": "vcu", "x": 300, "y": 50, "w": 180, "h": 110,
         "in": ["VehicleState", "HVRequest"], "out": ["CAN3"], "icon": "ECU",
         "desc": "Vehicle control unit emulation: sends BMS_VCU 0x437 every 100 ms, decodes 0x41A-0x41E and 0x420."},
        {"id": "shunt", "type": "plant", "title": "IVT-S Shunt", "subtitle": "Isabellenhütte", "node": "shunt", "x": 300, "y": 250, "w": 180, "h": 110,
         "in": ["I_batt", "U1", "U2"], "out": ["CAN1"], "icon": "A/V",
         "desc": "Current/voltage sensor: results 0x521-0x528 (little endian), commands 0x411/0x511."},
        {"id": "cmu", "type": "plant", "title": f"BMW i3 CMU ×{n_modules}", "subtitle": "cell monitoring", "node": "cmu", "x": 300, "y": 430, "w": 180, "h": 100,
         "in": ["Cells"], "out": ["CAN2"], "icon": "CMU",
         "desc": "Answers polls 0x080+id with 7 frames (CRC-8/SAE J1850, per-ID xorout)."},
        {"id": "dut", "type": "dut", "title": "TeensyVCU BMS", "subtitle": "Firmware SIL (src/ unchanged)", "node": "dut",
         "x": 660, "y": 40, "w": 250, "h": 600,
         "in": ["CAN3", "CAN1", "CAN2", "pos_fb", "pre_fb", "neg_fb", "supply_ok"], "out": ["pos_coil", "pre_coil", "LED"],
         "desc": "Teensy 4.1 firmware compiled for the PC (model reference style). Double-click: block parameters; 'Look under mask' shows the firmware state machines.",
         "show": [["BMS", "dut.bms.state", {"0": "INIT", "1": "OPERATING", "2": "SHUTDOWN", "3": "FAULT"}],
                  ["Contactors", "dut.contactor.state", {k: v for k, v in ((str(a), b) for a, b in CONTACTOR_MANAGER_STATES.items())}],
                  ["Pack V", "dut.pack.voltage", None], ["I", "dut.shunt.current", None], ["SOC cc", "dut.cc.soc_cc", None],
                  ["max dis", "dut.bms.max_discharge_current", None], ["max chg", "dut.bms.max_charge_current", None],
                  ["firmware t", "dut.fw_time", None]]},
        {"id": "pack", "type": "plant", "title": f"Battery Pack {n_modules}×12", "subtitle": "94 Ah NMC, thermal", "node": "pack",
         "x": 40, "y": 440, "w": 170, "h": 100, "in": ["I_batt"], "out": ["Cells"], "icon": "BAT",
         "desc": "Per cell: SOC, OCV(SOC), R0(SOC,T), RC branch; lumped thermal model per module; balancing bleed."},
        {"id": "hv", "type": "plant", "title": "HV Circuit", "subtitle": "contactors · precharge · DC link", "node": "hv",
         "x": 300, "y": 660, "w": 230, "h": 170,
         "in": ["pos_coil", "pre_coil", "P_load"], "out": ["I_batt", "U_batt", "U_dc", "pos_fb", "pre_fb", "neg_fb", "supply_ok"],
         "icon": "HV", "desc": "Battery – negative (external) – positive ∥ precharge+R – DC link C – load. Contactor mechanics with fault injection.",
         "params": None},
        {"id": "load", "type": "source", "title": "Inverter / Charger", "subtitle": "constant power load", "node": "hv",
         "x": 40, "y": 700, "w": 170, "h": 90, "out": ["P_load"], "icon": "M",
         "params": ["drive_power_kw", "charge_current_a", "aux_power_kw", "load_min_voltage"],
         "desc": "Load on the DC link (part of the HV circuit node)."},
    ]
    lines = [
        {"from": "seq.VehicleState", "to": "vcu.VehicleState", "sig": "vcu.vehicle_state", "enum": VS},
        {"from": "seq.HVRequest", "to": "vcu.HVRequest", "sig": "vcu.close_contactors", "enum": {"0": "open", "1": "close"}},
        {"from": "vcu.CAN3", "to": "dut.CAN3", "bus": True, "label": "CAN3  0x437 ⇄ 0x41A..41E", "sig": "bus.vcu.load_pct", "unit": "% load"},
        {"from": "shunt.CAN1", "to": "dut.CAN1", "bus": True, "label": "CAN1  0x521..528", "sig": "bus.shunt.load_pct", "unit": "% load"},
        {"from": "cmu.CAN2", "to": "dut.CAN2", "bus": True, "label": "CAN2  0x080+n ⇄ 0x1x0..1x7", "sig": "bus.battery.load_pct", "unit": "% load"},
        {"from": "pack.Cells", "to": "cmu.Cells", "bus": True, "label": f"cells {n_modules * 12}×", "sig": "pack.cell_v_min", "unit": "V min"},
        {"from": "hv.pos_fb", "to": "dut.pos_fb", "sig": "io.pos_fb", "midX": 600},
        {"from": "hv.pre_fb", "to": "dut.pre_fb", "sig": "io.pre_fb", "midX": 610},
        {"from": "hv.neg_fb", "to": "dut.neg_fb", "sig": "io.neg_fb", "midX": 620},
        {"from": "hv.supply_ok", "to": "dut.supply_ok", "sig": "io.supply_ok", "midX": 630},
        {"from": "dut.pos_coil", "to": "hv.pos_coil", "sig": "io.pos_coil", "viaY": 880, "outX": 940, "inX": 270},
        {"from": "dut.pre_coil", "to": "hv.pre_coil", "sig": "io.pre_coil", "viaY": 900, "outX": 955, "inX": 255},
        {"from": "load.P_load", "to": "hv.P_load", "sig": "hv.i_load", "unit": "A"},
        {"from": "hv.I_batt", "to": "pack.I_batt", "sig": "hv.i_batt", "unit": "A", "viaY": 610, "outX": 560, "inX": 20},
        {"from": "hv.I_batt", "to": "shunt.I_batt", "sig": "hv.i_batt", "unit": "A", "viaY": 215, "outX": 560, "inX": 270, "hideValue": True},
        {"from": "hv.U_batt", "to": "shunt.U1", "sig": "hv.v_batt", "unit": "V", "viaY": 222, "outX": 570, "inX": 262, "hideValue": True},
        {"from": "hv.U_dc", "to": "shunt.U2", "sig": "hv.v_dc", "unit": "V", "viaY": 229, "outX": 580, "inX": 254},
    ]
    dashboard = [
        {"type": "scope", "title": "Scope: Voltages", "x": 980, "y": 40, "w": 200, "h": 110,
         "sigs": ["pack.voltage", "hv.v_dc", "dut.shunt.u1", "dut.shunt.u2"]},
        {"type": "scope", "title": "Scope: Current & limits", "x": 1200, "y": 40, "w": 200, "h": 110,
         "sigs": ["pack.current_a", "dut.shunt.current", "dut.bms.max_discharge_current", "dut.bms.max_charge_current"]},
        {"type": "scope", "title": "Scope: Cells", "x": 980, "y": 170, "w": 200, "h": 110,
         "sigs": ["pack.cell_v_min", "pack.cell_v_max", "dut.pack.cell_min", "dut.pack.cell_max"]},
        {"type": "scope", "title": "Scope: SOC", "x": 1200, "y": 170, "w": 200, "h": 110,
         "sigs": ["dut.cc.soc_cc", "pack.soc_frac", "dut.cc.soc_ocv"]},
        {"type": "lamp", "title": "BMS", "sig": "dut.bms.state", "x": 980, "y": 320, "map": {"1": "ok", "2": "off", "3": "bad", "0": "off"}},
        {"type": "lamp", "title": "Pack", "sig": "dut.pack.state", "x": 1060, "y": 320, "map": {"1": "ok", "2": "bad", "0": "off"}},
        {"type": "lamp", "title": "Shunt", "sig": "dut.shunt.state", "x": 1140, "y": 320, "map": {"1": "ok", "2": "bad", "0": "off"}},
        {"type": "lamp", "title": "Contactors", "sig": "dut.contactor.state", "x": 1220, "y": 320,
         "map": {"4": "ok", "7": "bad", "1": "off", "2": "warn", "3": "warn", "5": "warn", "6": "warn"}},
        {"type": "lamp", "title": "VCU timeout", "sig": "dut.bms.vcu_timeout", "x": 1300, "y": 320, "map": {"1": "bad", "0": "off"}},
        {"type": "switch", "title": "HV request", "param": "vcu.close_contactors", "x": 980, "y": 420},
        {"type": "switch", "title": "VCU transmit", "param": "vcu.transmit", "x": 1080, "y": 420},
        {"type": "switch", "title": "Neg. contactor", "param": "hv.neg_closed", "x": 1180, "y": 420},
        {"type": "slider", "title": "Drive power [kW]", "param": "hv.drive_power_kw", "min": -100, "max": 200, "x": 980, "y": 510, "w": 200},
        {"type": "slider", "title": "Charge current [A]", "param": "hv.charge_current_a", "min": 0, "max": 100, "x": 1200, "y": 510, "w": 200},
        {"type": "display", "title": "max discharge [A]", "sig": "dut.bms.max_discharge_current", "x": 980, "y": 590},
        {"type": "display", "title": "max charge [A]", "sig": "dut.bms.max_charge_current", "x": 1100, "y": 590},
        {"type": "display", "title": "SOC cc", "sig": "dut.cc.soc_cc", "x": 1220, "y": 590},
        {"type": "display", "title": "DTC", "sig": "dut.bms.dtc", "x": 1320, "y": 590, "digits": 0},
    ]
    charts = build_charts(module_ids if module_ids is not None else list(range(n_modules)))
    return {"name": "TeensyVCU_BMS_harness", "width": 1440, "height": 940, "blocks": blocks, "lines": lines,
            "dashboard": dashboard, "charts": charts, "chart_block": "dut", "seq_block": "seq",
            "solver": "FixedStepDiscrete · 1 ms · firmware loop 100 µs"}

"""Firmware state machines for the Stateflow-style view (/simulink).

Transitions are read from the sources named in ``source`` (review 2026-11-09). Labels use
Stateflow syntax ``event[guard]{action}``. ``groups`` are parent states (superstates); a
transition from a group leaves any of its children. Transitions that are observed at run time
but not listed here are shown in red by the UI ("not in model"), unless the chart is ``open``.
"""

from __future__ import annotations


def _sm(names, desc=None):
    desc = desc or {}
    return [{"v": i, "name": n, "desc": desc.get(n, [])} for i, n in enumerate(names)]


def _t(a, b, label=""):
    return {"from": a, "to": b, "label": label}


def build_charts(module_ids: list[int] | None = None) -> list[dict]:
    """*module_ids*: populated CMU slots (the firmware has a state machine per slot)."""
    module_ids = [0, 1, 2, 3, 5, 6, 7] if module_ids is None else list(module_ids)
    n_modules = len(module_ids)
    INIT, OPEN, CL_PRE, CL_POS, CLOSED, OP_POS, OP_PRE, FAULT = range(8)
    contactor_manager = {
        "id": "contactor_manager", "title": "ContactorManager", "sig": "dut.contactor.state",
        "source": "src/bms/contactor_manager.cpp", "default": INIT, "direction": "DOWN",
        "states": _sm(["INIT", "OPEN", "CLOSING_PRECHARGE", "CLOSING_POSITIVE", "CLOSED", "OPENING_POSITIVE",
                       "OPENING_PRECHARGE", "FAULT"],
                      {"FAULT": ["du: pos.open(); pre.open()", "latched"], "CLOSING_PRECHARGE": ["en: pre.close()"],
                       "OPENING_POSITIVE": ["en: pos.open()"]}),
        "groups": [{"name": "SUPERVISED", "children": [INIT, OPEN, CL_PRE, CL_POS, CLOSED, OP_POS, OP_PRE]}],
        "transitions": [
            _t(INIT, OPEN, "initialise()[no fault]"),
            _t(OPEN, CL_PRE, "[target==CLOSED]"),
            _t(CL_PRE, CL_POS, "[pre==CLOSED]"),
            _t(CL_PRE, OP_PRE, "[target==OPEN]"),
            _t(CL_POS, CLOSED, "[precharge done]{pos.close()} [pos==CLOSED]"),
            _t(CL_POS, OP_POS, "[target==OPEN]"),
            _t(CL_POS, FAULT, "[precharge timeout]"),
            _t(CLOSED, OP_POS, "[target==OPEN && canOpenPositive]"),
            _t(OP_POS, OP_PRE, "[pos==OPEN]"),
            _t(OP_PRE, OPEN, "[t>PRCHG_TIME]{pre.open()} [pre==OPEN]"),
            _t("SUPERVISED", FAULT, "[pos|pre FAULT || neg open || no supply]"),
        ],
    }
    C_INIT, C_OPEN, C_CLOSING, C_CLOSED, C_OPENING, C_FAULT = range(6)
    contactor = {
        "id": "contactor", "title": "Contactor", "source": "src/bms/contactor.cpp", "default": C_INIT, "direction": "DOWN",
        "instances": [{"label": "precharge (external)", "sig": "dut.contactor.precharge_state"},
                      {"label": "positive", "sig": "dut.contactor.positive_state"}],
        "states": _sm(["INIT", "OPEN", "CLOSING", "CLOSED", "OPENING", "FAULT"],
                      {"CLOSING": ["en: coil ON"], "OPENING": ["en: coil OFF"], "FAULT": ["du: coil OFF", "latched"]}),
        "transitions": [
            _t(C_INIT, C_OPEN, "initialise()[fb open || fb disabled]"),
            _t(C_INIT, C_CLOSED, "[fb closed && external]"),
            _t(C_INIT, C_FAULT, "[fb closed]{INIT_CLOSED}"),
            _t(C_OPEN, C_CLOSING, "close()"),
            _t(C_OPEN, C_CLOSED, "[fb closed && external] || close()[fb disabled]"),
            _t(C_OPEN, C_FAULT, "[fb closed]{UNEXPECTED_CLOSED}"),
            _t(C_CLOSING, C_CLOSED, "[t>debounce && fb closed]"),
            _t(C_CLOSING, C_OPENING, "open()"),
            _t(C_CLOSING, C_FAULT, "[t>timeout]{CLOSE_TIMEOUT}"),
            _t(C_CLOSED, C_OPENING, "open()"),
            _t(C_CLOSED, C_OPEN, "[fb open && external] || open()[fb disabled]"),
            _t(C_CLOSED, C_FAULT, "[fb open]{UNEXPECTED_OPEN}"),
            _t(C_OPENING, C_OPEN, "[t>debounce && fb open]"),
            _t(C_OPENING, C_CLOSING, "close()"),
            _t(C_OPENING, C_FAULT, "[t>timeout]{OPEN_TIMEOUT}"),
        ],
    }
    I, O, F = 0, 1, 2
    # BMS enum: INIT, OPERATING, SHUTDOWN, FAULT (SHUTDOWN added in PR #78)
    bms = {
        "id": "bms", "title": "BMS", "sig": "dut.bms.state", "source": "src/bms/battery_manager.cpp", "default": I,
        "states": _sm(["INIT", "OPERATING", "SHUTDOWN", "FAULT"],
                      {"SHUTDOWN": ["en: store persistent, limits = 0", "latched until reset"],
                       "FAULT": ["en: limp-home limits", "latched"]}),
        "groups": [{"name": "RUN", "children": [0, 1]}, {"name": "ANY", "children": [0, 1, 3]}],
        "transitions": [
            _t(0, 1, "[pack==OPERATING && shunt==OPERATING && cm!=INIT && cm!=FAULT]"),
            _t("ANY", 2, "[VCU ready_to_shutdown]"),
            _t("RUN", 3, "[pack|cm|shunt FAULT]{dtc |= ...}"),
            _t(2, 3, "[pack|cm|shunt FAULT]"),
        ],
    }
    pack = {
        "id": "pack", "title": "BatteryPack", "sig": "dut.pack.state", "source": "src/bms/battery i3/pack.cpp",
        "default": I,
        "states": _sm(["INIT", "OPERATING", "FAULT"], {"FAULT": ["latched"]}),
        "transitions": [_t(I, O, f"[{n_modules} modules OPERATING]"), _t(I, F, "[module FAULT]"),
                        _t(O, F, "[module FAULT]")],
    }
    module = {
        "id": "module", "title": "BatteryModule (CMU)", "source": "src/bms/battery i3/module.cpp", "default": I,
        "instances": [{"label": f"M{m}", "sig": f"dut.module{m}.state"} for m in module_ids],
        "states": _sm(["INIT", "OPERATING", "FAULT"], {"INIT": ["no timeout"], "FAULT": ["du: collect DTCs", "latched"]}),
        "transitions": [
            _t(I, O, "[data populated && !cmuError]"),
            _t(O, F, "[cmuError || T_int>max || !plausible || alive timeout]"),
        ],
    }
    cc = {
        "id": "coulomb", "title": "CoulombCounting", "sig": "dut.cc.state", "source": "src/bms/coulomb_counting.cpp",
        "default": I,
        "states": _sm(["INIT", "OPERATING", "FAULT"], {"FAULT": ["du: track charge frame"]}),
        "groups": [{"name": "ACTIVE", "children": [I, O]}],
        "transitions": [
            _t(I, O, "[persistent loaded && C>0]"),
            _t(O, I, "load()[C==0]"),
            _t("ACTIVE", F, "[shunt==FAULT]"),
            _t(F, I, "[shunt!=FAULT]{restart timing}"),
        ],
    }
    shunt = {
        "id": "shunt", "title": "Shunt (IVT-S)", "sig": "dut.shunt.state", "source": "src/bms/current.h", "default": I,
        "states": _sm(["INIT", "OPERATING", "FAULT"], {"FAULT": ["en: dtc set"]}),
        "transitions": [
            _t(I, O, "[first valid current frame]"),
            _t(F, O, "[all status ok && |I|<=peak && T<=max && live data]{dtc = 0}"),
            _t(O, F, "[|I|>peak || T>max || timeout || status faults>=limit]"),
            _t(I, F, "[status faults>=limit]"),
        ],
    }
    hvmon = {
        "id": "hvmon", "title": "HVMonitor", "sig": "dut.hvmon.state", "source": "src/bms/hv_monitor.h", "default": I,
        "states": _sm(["INIT", "OPERATING", "FAULT"],
                      {"OPERATING": ["du: voltage_matched = |U1-U2|<=5 V"], "FAULT": ["latched"]}),
        "groups": [{"name": "MONITOR", "children": [I, O]}],
        "transitions": [
            _t(I, O, "[shunt==OPERATING]"),
            _t(O, I, "[shunt!=OPERATING]"),
            _t("MONITOR", F, "[shunt==FAULT || (shunt==OPERATING && U1<10 V)]"),
        ],
    }
    vehicle = {
        "id": "vehicle", "title": "Vehicle state (from VCU)", "sig": "dut.bms.vehicle_state",
        "source": "src/bms/battery_manager.cpp (VCU message byte 0)", "default": 0,
        "open": True,  # every change is commanded by the VCU: drawn as observed, not as an error
        "states": [{"v": v, "name": n, "desc": []} for v, n in enumerate(
            ["SLEEP", "STANDBY", "HV_CONNECTING", "HV_DISCONNECTING", "READY", "CONDITIONING", "DRIVE", "CHARGE",
             "ERROR", "LIMP_HOME"])] + [{"v": -1, "name": "INVALID", "desc": []}],
        "transitions": [],
    }
    return [contactor_manager, contactor, bms, pack, module, cc, shunt, hvmon, vehicle]


def chart_signals(charts: list[dict]) -> list[str]:
    """State signals of all charts (recorded every tick for exact transition times)."""
    out: list[str] = []
    for ch in charts:
        out += [ch["sig"]] if "sig" in ch else [i["sig"] for i in ch.get("instances", [])]
    return out

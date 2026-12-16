# teensy_bms – xilbench adapter for the TeensyVCU BMS

| Part | File | Content |
|---|---|---|
| Build | `firmware_build.py` | `src/**/*.cpp` + probes + LUT hooks → `build/teensy_bms_fw.dll` |
| Bench | `bench_setup.py` | buses shunt/battery/vcu = can1/can2/can3, models, pins, configs |
| Protocols | `protocol.py` | CAN CRC of BMS↔VCU (port of `can_crc8`), BMW i3 CRC incl. derived xorout, IVT-S frames, decoders, enum/DTC tables |
| Models | `models/` | `PackModel`, `HvCircuit`, `IvtShunt`, `BmwI3Cmus`, `VcuSim` |
| Probes | `shim/probes.cpp` | ~330 read-only firmware values (`dut.*` signals) |
| Unit hooks | `shim/lut_hooks.cpp` | firmware lookup tables and `can_crc8` callable from tests |
| UI | `web/layout.py`, `web/hv_schematic.svg` | dashboard tabs |
| Tests | `tests/` | SIL suite, see `TESTPLAN.md` |

## Signals (selection)
- `dut.*` firmware: `bms.state/dtc/max_*_current/limit_*`, `cc.soc_cc/soc_ocv/b_as/C_as/soh`,
  `pack.*`, `module<id>.state/dtc/cell<n>/temp<n>/bal<n>/crc_failures`, `contactor.*`, `shunt.*`,
  `hvmon.*`, `can.<bus>.rx_dropped/tx_rejected`.
- Models: `pack.voltage/current_a/cell_v_min/max/soc_avg/m<i>.c<j>.v`, `hv.v_dc/v_batt/i_batt/
  pos_closed/pre_closed/p_precharge_w/t_precharge_c/pos_break_under_load`, `shunt.as_counter`,
  `cmu.m<i>.polls`, `vcu.rx.<msg>.<signal>`, `vcu.crc_errors`.
- `io.*` digital lines: `pos_coil`, `pre_coil` (firmware outputs), `pos_fb`, `pre_fb`, `neg_fb`,
  `supply_ok` (1 = closed / present; the pins are active LOW).

## Model assumptions (please review – Q-25 and others)

| Topic | Assumption | Source |
|---|---|---|
| Pack | 7 modules, CMU IDs 0,1,2,3,5,6,7 (ID 4 absent), 12 cells each | CRC table has no ID 4; `PACK_WAIT_FOR_NUM_MODULES 7`; logs show ~318 V at 3.77 V/cell |
| Cell | 94 Ah, ±1 % capacity and SOC spread (seed 1), OCV from the firmware SOC table (25 °C column), below 3.40 V linear to 3.30 V at 0 % | `soc_lookup.h` |
| Resistance | R0(SOC, T) from the 294 A table (sorted ascending), ±5 % per cell, RC branch 0.4 mΩ / 20 s, 0.8 mΩ interconnect | `resistance_lookup.h`, assumption |
| Thermal | one lump per module, 25.2 kJ/K, 4 W/K to ambient, NTCs −0.5/0/+0.3/+0.8 K, CMU internal = module + 5 K | assumption |
| Balancing | 0.12 A per cell (≈ 33 Ω at 4 V) when requested and cell > target + 5 mV; stops 1 s after the last poll | assumption |
| CMU protocol | answers every valid poll with 7 frames; during start-up polls (byte 3 = 0) only the status frame; 4-bit counter at bits 52-55 | `module.cpp`, assumption (no real trace) |
| IVT-S | already configured (`cs` done): cyclic I 10 ms, U1/U2/U3/W 20 ms, T/As/Wh 100 ms, little-endian, RUN; raw current positive = discharge; command answers after 5 ms, STORE after 800 ms | `current.h`, IVT-S datasheet values as remembered |
| HV circuit | precharge resistor 50 Ω, DC link 1000 µF, discharge resistor 50 kΩ, positive path 0.2 mΩ; contactors close in 15 ms, open in 8 ms; load = constant power above 150 V | assumption (Q-13) |
| Negative contactor | closed by default (parameter `hv.neg_closed`), outside BMS control | `contactor_manager.cpp` |
| Teensy boot | 300 ms from reset to `setup()`, outputs low meanwhile | Teensyduino start-up delay |
| VCU | 0x437 every 100 ms with valid CRC/counter | `CAN_Message_Packing.md` |

## Not modelled
CAN bus errors/arbitration, real Teensy timing and interrupts, IVT-S status details beyond the
status nibble, CMU balancing hardware details, insulation monitoring, charger protocol, inverter
behaviour beyond a constant-power load.

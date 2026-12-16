# BMS calculation chain (current limits, SOC, resistance)

Solid blocks are implemented (branch `sil/soc-soh`, 2026-12-16); dashed grey blocks are planned and
not in the code yet. The current limit chain runs every 100 ms (`BMS::update_current_limits()`),
the SOC and the R0 lookup every 1 s. Decisions: BMS-DEC-011 (SOC/SOH), BMS-DEC-012 (current limits);
BMS-DEC-013 (a fault never opens the contactors); open: RMS limiter (`Operating Current Limiter.tex`).

:::mermaid
flowchart TD

  %% Inputs
  A1["Sensor inputs:<br>cell_voltage[], cell_temp[], pack_current, dt"]

  %% SOC
  A3["Coulomb counting with OCV correction<br>fn: update_soc_coulomb_counting()<br>(BMS-DEC-010/-011)"]

  %% Table lookups
  B1["Continuous current limits<br>from coldest temperature<br>fn: lookup_current_limits()"]
  B2["R0 table lookup<br>from temperature and SOC<br>fn: lookup_internal_resistance_table()<br>(result not used yet)"]

  %% IR estimation (planned)
  C1["IR online estimation<br>fn: estimate_internal_resistance_online()<br>(exists, not called)"]
  C2["Select maximum IR<br>fn: select_internal_resistance_used()"]

  %% RMS (planned)
  E1["RMS / EMA calculation<br>with soft clamp<br>fn: calculate_rms_ema()"]

  %% Dynamic voltage limit (planned)
  F1["Dynamic voltage limit<br>fn: calculate_dynamic_voltage_limit()"]
  G1{"Select minimum:<br>limit_rms_ema, limit_voltage_dynamic<br>fn: select_current_limit()"}

  %% Derating (implemented)
  D1["Piecewise linear voltage derating<br>discharge 3.5 → 2.7 V, charge 4.0 → 4.15 V<br>fn: calculate_voltage_derate()"]
  D2["High temperature derating<br>hottest sensor 45 → 60 °C to 0 A<br>fn: select_current_limit()"]

  %% Other consumers (planned)
  F2["Discharge path: detract other consumers<br>fn: calculate_other_consumers()"]

  %% Validity (implemented)
  LH2{"Cell data plausible?<br>pack OPERATING, T −40…80 °C, V 0.5…5 V<br>No: 0 A<br>fn: select_current_limit()"}

  %% State selection / limp home (implemented)
  ST{"BMS state<br>fn: select_limp_home()"}
  OP["OPERATING:<br>chain value"]
  LHSel["FAULT:<br>discharge = chain, charge = 0 A"]
  Z0["INIT / SHUTDOWN:<br>0 A"]

  %% Rate limiter (implemented)
  RL["Rate limiter<br>state change: new value at once<br>same state: down at once, up ≤ 20 A/s<br>fn: rate_limit_current()"]

  %% Limp-home floor (implemented)
  LH["Limp-home floor, every state<br>discharge = max(value, 50 A)<br>charge unchanged"]

  %% Watchdog (planned)
  D3["Current limit watchdog<br>fn: monitor_current_limit()"]

  %% Output
  H1["Output: max_discharge_current, max_charge_current<br>CAN 0x41C; soc, soh (0x41D), remaining energy (0x41E)"]

  %% Connections
  A1 -- "As counter, cell_voltage min/max, avg temp" --> A3
  A3 -- "soc (BMS::soc, %)" --> B2
  A3 -- "soc_cc, soh, soc_ocv" --> H1
  A1 -- "lowest cell temp" --> B1
  A1 -- "avg cell temp" --> B2

  B1 -- "chg/dis continuous limit (today: direct)" --> D1
  B1 -. "chg/dis rms + peak (planned)" .-> E1
  A1 -. "pack_current, dt" .-> E1
  E1 -. "chg/dis limit ema" .-> G1
  B2 -. "internal_resistance_table" .-> C2
  A1 -. "cell_voltage, pack_current" .-> C1
  C1 -. "internal_resistance_estimated" .-> C2
  C2 -. "internal_resistance_used" .-> F1
  F1 -. "current_limit_voltage_dynamic" .-> G1
  G1 -. "stage 1 (planned)" .-> D1

  A1 -- "lowest / highest cell voltage" --> D1
  D1 -- "limit_rms_derated" --> D2
  A1 -- "highest cell temp" --> D2
  D2 -- "derated limit" --> LH2
  D2 -. "stage 3 (planned)" .-> F2
  F2 -. "stage 4" .-> LH2
  A1 -- "cell data validity" --> LH2

  LH2 -- "limit_selected" --> ST
  ST --> OP
  ST --> LHSel
  ST --> Z0
  OP --> RL
  LHSel --> RL
  Z0 --> RL
  RL -- "current_limit_final, max_charge_current" --> LH
  LH -- "max_*_current" --> H1
  RL -. "current_limit_final" .-> D3
  A1 -. "pack_current" .-> D3
  D3 -. "current_limit_hit" .-> H1

  classDef planned fill:#f2f2f2,stroke:#999,stroke-dasharray: 5 5,color:#666
  classDef done fill:#e8f4ea,stroke:#2e7d32,color:#1b1b1b
  class C1,C2,E1,F1,G1,F2,D3 planned
  class A3,B1,B2,D1,D2,LH2,ST,OP,LHSel,Z0,RL,LH,H1 done
:::

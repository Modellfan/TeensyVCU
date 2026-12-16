# Market comparison: SIL / HIL test environments

Status: 2026-11-09. Desk research only (vendor pages, documentation, papers); none of the
commercial tools was tested hands-on. Prices are not published by most vendors ("on request").
Purpose: place `xilbench` among existing tools and decide what to adopt, connect to or copy.

## 1. Terms

- **vECU levels** (used by dSPACE, Synopsys, Vector, ETAS; details differ per vendor):
  L0 = model only, L1 = application code with simulated RTE/OS, L2 = plus simulated basic
  software, L3 = production basic software, only MCAL/hardware replaced, L4 = target binary on
  an instruction-set simulator.
- **xilbench** compiles the unchanged firmware incl. the real scheduler (TaskScheduler) for
  the PC; only the Arduino core and the peripheral drivers (ACAN_T4, WDT, EEPROM) are replaced.
  That is closest to **L3** for a non-AUTOSAR Arduino firmware. No instruction-level timing (L4).

## 2. Products and building blocks

### 2.1 Commercial vECU / SIL platforms

| Product | What it is | Strengths | Weak points for this project |
|---|---|---|---|
| **dSPACE VEOS** (+ SCALEXIO for HIL) | PC simulation platform for vECUs, plant models, bus simulation; same artifacts in SIL and HIL | Mature SIL→HIL continuity, FMI-compliant V-ECUs, ASM model libraries (incl. battery) | Price, AUTOSAR/Simulink-centred, Windows tool chain |
| **Vector vVIRTUALtarget + CANoe / CANoe4SW** | Builds vECUs (AUTOSAR Classic), runs them in CANoe; vTESTstudio for test design; SIL Kit for coupling | Best bus analysis/simulation (DBC, CAN, Ethernet), CI server editions, FMI 3.0 export | Licences per seat, AUTOSAR (MICROSAR) focus; "basic" variant only for MICROSAR BSW |
| **ETAS VECU-BUILDER + COSYM** | vECUs as FMI 2.0/3.0 FMUs; COSYM co-simulates models and vECUs, virtual CAN/LIN/FlexRay, INCA connection | FMU portability, calibration via INCA/XCP | ETAS tool chain, price |
| **Synopsys Silver** | SIL environment for vECUs L1–L3, now also POSIX-style ECUs; deterministic | Determinism, wide integration (Python API), MICROSAR inside Silver | Price, enterprise focus |
| **MathWorks Simulink Test / Simulink Real-Time + Speedgoat** | Test harness, test sequence, test manager, data inspector; real-time HIL on Speedgoat | Model-based workflow, ASAM XIL support, power HIL | Needs the firmware as model or S-function; C++ Arduino code is not the natural fit |

### 2.2 HIL hardware platforms with BMS focus

| Product | Notes |
|---|---|
| **dSPACE SCALEXIO Battery HIL** | Cell voltage emulation (vendor states precision down to 300 µV), up to 1500 V system voltage, ASM battery models |
| **Typhoon HIL BMS Testbed** | Real-time simulation plus "Smart Cell Emulator", 16 to 256 cells per vendor |
| **NI VeriStand + PXI** | Configuration-based real-time test system, logging, stimulus, Simulink and FMI 3.0 models, NI-XNET CAN |
| **Speedgoat + Simulink Real-Time** | CAN, power HIL, FPGA-based power electronics models |

These are the route for testing the real board with emulated cell voltages and HV. They
replace the BMW i3 modules, not the CAN-level simulation that xilbench does.

### 2.3 Open-source building blocks

| Tool | Use | Relation to xilbench |
|---|---|---|
| **Vector SIL Kit** (MIT) | Library to couple SIL participants (CAN, Ethernet, FlexRay, LIN), adapters for SocketCAN, FMU importer; used inside CANoe and vVIRTUALtarget | Candidate adapter: connect xilbench buses to CANoe/Silver users without a licence on our side |
| **Renode** (Antmicro) | Instruction-level emulator of MCUs, multi-node CAN, SocketCAN bridge, Robot Framework tests | L4 path. No confirmed Teensy 4.1 / i.MX RT1062 platform found; a third-party RT1060 emulator (rt1060-rs) exists |
| **QEMU** | Emulator, used by VEOS for POSIX ECUs | Not useful for Teensy (no RT1062 machine) |
| **python-can, cantools** | CAN interfaces; DBC/ARXML encoding | xilbench uses python-can; cantools is the planned DBC layer |
| **pyXCP** | XCP master in Python (CAN, Ethernet, USB, SxI) | Planned access to internal data in HIL, see [HIL_INTERNAL_ACCESS.md](HIL_INTERNAL_ACCESS.md) |
| **FMPy / FMI** | Run FMUs | Optional: import plant FMUs or export the bench as FMU |
| **pytest-embedded (+ Wokwi)** | pytest plugin for embedded targets; Wokwi simulates ESP32 boards (online, on-premises for enterprise) | Same idea (pytest drives the DUT); ESP32 only, no CAN/HV world |
| **PlatformIO `native` + ArduinoFake** | Unit tests of single modules on the host | Complements xilbench (unit level); Teensy libraries are not faked |

### 2.4 Timing analysis / OS trace (for the task timing view)

| Tool | Data source | Notes |
|---|---|---|
| **Vector TA Tool Suite** | Imports BTF / ASAM MDF traces from debuggers | AUTOSAR timing analysis, response times, load |
| **GLIWA T1** | Instrumentation on the target | CET, GET, DT metrics, timing supervision; ISO 26262 ASIL-D certified target part |
| **iSYSTEM / TASKING winIDEA, Lauterbach TRACE32, PLS UDE** | Hardware trace (ARTI, ORTI) | Gantt chart of tasks/ISRs/runnables, export BTF or MDF4 |
| **Percepio Tracealyzer** | RTOS trace recorder | Subscription; free academic licences |
| **SEGGER SystemView** | RTOS events via RTT/UART/JTAG | Free for non-commercial use; ESP-IDF supports it over JTAG |

The xilbench task timing view follows these tools: one row per task sorted by period, an
activation marker, ready time (start delay), running time (core execution time, CET), CPU
load, and a statistics table (CET min/avg/max, start delay, period min/max). The export uses
**BTF** so traces can be opened in such tools. Difference: in SIL the CET is measured on the
PC, not on the Teensy.

## 3. Comparison against xilbench

| Criterion | Commercial SIL (VEOS, CANoe, Silver, COSYM) | xilbench (this repo) |
|---|---|---|
| Firmware in the loop | vECU L1–L3 (AUTOSAR focus), L4 in some | Unchanged Arduino C++ incl. real scheduler (≈ L3) |
| Plant models | Large libraries (battery, e-drive), FMI | Simple Python models (pack, contactor circuit, IVT-S, CMU, VCU) |
| Bus simulation | DBC/ARXML driven, all bus systems | CAN; protocol code in Python, DBC planned |
| Test authoring | vTESTstudio, Simulink Test, Python APIs, ASAM XIL | pytest, scenario JSON, test sequence view |
| GUI | Mature, configurable panels | Two web UIs (dashboard, Simulink style) |
| HIL path | Vendor HIL hardware | GVRET, SLCAN, CANivore, python-can, SocketCAN, vcan |
| Several ECUs | Yes | Yes (virtual bus, SocketCAN, bridge, external ECU) |
| Timing analysis | Via TA/T1 tool chains | Task timing view in SIL (virtual timing, host CET), BTF export |
| Recording | MDF4, measurement data management | All signals and parameters on change, CSV export |
| Standards | FMI, SIL Kit, ASAM XIL, MDF4, A2L/XCP | None yet (BTF export only) |
| CI | Server editions (licensed) | pytest, runs anywhere with g++ and Python |
| Cost | Five-digit range per seat is common (not published) | Free |

## 4. Conclusions

1. **Keep xilbench** for this project: no commercial tool runs an Arduino/Teensy firmware
   unchanged with a real scheduler at low cost; the AUTOSAR-oriented tools would need a port.
2. **Adopt standards where they connect us to others** (in this order):
   - DBC as the single source for CAN signals (cantools) – also planned in the documentation.
   - MDF4 export of the recorder (asammdf) next to CSV, so CANape/asammdf GUI can open runs.
   - XCP via pyXCP for internal data in HIL (see HIL_INTERNAL_ACCESS.md).
   - Optional: SIL Kit adapter as a further channel type, to couple with CANoe/Silver users.
   - Optional: FMU import for better plant models (FMPy).
3. **Do not chase L4 for the Teensy** now: no maintained i.MX RT1062 emulator was found.
   Target timing comes from measurements on hardware (see the CET factor in the task view).
4. **Real BMS hardware tests with cell emulation** need a battery HIL (dSPACE, Typhoon, NI,
   or a smaller cell emulator). That is a separate budget decision, not a software gap.

## Sources

- dSPACE SIL: https://www.dspace.com/en/inc/home/applicationfields/foo/sil_testing.cfm ·
  https://www.dspace.com/en/inc/home/news/engineers-insights/sil-introduction.cfm
- dSPACE BMS HIL: https://dspace.com/en/inc/home/applicationfields/stories/electricaldrive/hil_bms.cfm ·
  https://www.automotivepowertraintechnologyinternational.com/news/testing/dspace-introduces-high-power-battery-emulation-system-for-bms-development.html
- Synopsys Silver: https://www.synopsys.com/blogs/chip-design/virtualizing-posix-style-ecus-deterministic-sil-simulation.html ·
  https://www.synopsys.com/verification/virtual-prototyping/silver.html
- Vector: https://www.vector.com/en/product/vvirtualtarget/ · https://www.vector.com/silkit/ ·
  https://www.vector.com/en/product/vteststudio/ · https://www.vector.com/en/product/canoe4sw/ ·
  https://www.vector.com/en/industries/automotive/magazine/success-story-hitachi-astemo-bsw-test-efficiency-achieved-with-virtual-engine-ecu/
- ETAS COSYM / VECU-BUILDER: https://www.macnica.co.jp/en/business/semiconductor/manufacturers/etas/products/143710/ ·
  https://neweagle.net/wp-content/uploads/Raptor-Innovation-Summit-2025-Simulation-Driven-Engineering-Faster-Iterations-Smarter-Development.pdf
- NI: https://www.ni.com/en/solutions/transportation/hardware-in-the-loop/ecu-virtualization-journey.html ·
  https://ni.com/docs/en-US/bundle/veristand/page/new-features.html
- MathWorks: https://www.mathworks.com/products/simulink-real-time.html · https://www.mathworks.com/discovery/virtual-ecu.html
- Typhoon HIL: https://www.typhoon-hil.com/solutions/e-mobility/battery-management-system
- Renode: https://antmicro.com/platforms/renode · https://antmicro.com/blog/2024/11/demonstrating-can-support-in-renode ·
  https://github.com/renode/renode · rt1060-rs: https://awesome.ecosyste.ms/projects/github.com%2Fajsb85%2Frt1060-rs
- python-can / cantools: https://python-can.readthedocs.io/en/main/interfaces/virtual.html · https://pypi.org/project/cantools/
- pyXCP: https://pyxcp.readthedocs.io/en/stable/README.html · XCPlite: https://github.com/vectorgrp/XCPlite
- pytest-embedded / Wokwi: https://docs.espressif.com/projects/pytest-embedded/en/latest/ · https://pypi.org/project/pytest-embedded-wokwi
- PlatformIO native testing: https://community.platformio.org/t/using-native-platform-with-arduinofake-and-arduino-platform-libraries/12071
- Timing tools: https://www.isystem.com/downloads/winIDEA/help/autosar.html ·
  https://www.isystem.com/media/news-insights/posts/isystem-vector-timing-bundle.html ·
  https://www2.lauterbach.com/download/pdf/application-briefs/appbrief_os_and_rte_profiling.pdf ·
  https://www.iar.com/blog/getting-the-least-out-of-gliwa-t1-with-iar ·
  https://percepio.com/tracealyzer/licensing/ · https://www.segger.com/news/seggers-systemview-now-available-under-friendly-licensing/
- BTF: https://btfdoc.readthedocs.io/en/master/btf_spec.html · https://archive.eclipse.org/app4mc/documents/misc/BTF_Specification_2.2.0.pdf
- AUTOSAR timing analysis: https://www.autosar.org/fileadmin/standards/R22-11/FO/AUTOSAR_TR_TimingAnalysis.pdf

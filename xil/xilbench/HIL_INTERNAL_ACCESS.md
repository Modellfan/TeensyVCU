# Proposal: access to internal data of an ESP32 ECU in HIL

Status: proposal 2026-11-09, not implemented. Open points are listed at the end (Q-32).

## 1. Goal

In SIL a test reads firmware internals through probes (`dut.bms.state`,
`dut.shunt.current_a`, …). In HIL the same test should run against the real ECU. So we need a
channel that:

1. reads named internal values with an ECU time stamp, periodically and consistent per task,
2. writes parameters / fault switches (calibration) – only on the bench, locked in the vehicle,
3. keeps the ECU timing intact (little CPU, no blocking),
4. needs no change in the test code: the test uses the same probe names as in SIL.

## 2. Options

| # | Channel | Throughput (order of magnitude) | Time stamps / consistency | Effort ECU | Effort host | Rating |
|---|---|---|---|---|---|---|
| 1 | **Serial console (text)** – commands like `get bms.state` | UART 921 600 Bd ≈ 90 kB/s, but text and parsing cost much more | none, values from different moments | small (often exists) | parser per command | Good for humans, poor for tests |
| 2 | **Own binary probe protocol** over UART / USB-CDC (COBS frames + CRC, "subscribe list at rate") | UART ≈ 90 kB/s; USB-CDC higher (not measured) | ECU time stamp per frame, one snapshot per frame | medium (probe table + framing) | small | Fast to build, but a private standard |
| 3 | **XCP on SxI** (UART / USB-CDC) | as 2 | DAQ lists with ECU time stamps, triggered by events (e.g. per task) | medium (XCP slave with serial transport) | pyXCP supports SxI | Standard over a cable |
| 4 | **XCP on Ethernet (UDP)** – Wi-Fi or Ethernet PHY | Wi-Fi: high, but jitter in the ms range and losses; Ethernet: high and stable | as 3, plus host can tolerate network jitter thanks to ECU time stamps | medium; Vector XCPlite has an ESP32 FreeRTOS/lwIP demo | pyXCP, CANape, asammdf | **Recommended** |
| 5 | **XCP on CAN** (ESP32 TWAI, classic CAN only) | 500 kbit/s ≈ 4000 frames/s total | as 3 | medium | pyXCP via python-can (GVRET/CANivore) | Works with existing CAN tools; loads the bus → own debug bus or low rate |
| 6 | **JTAG application tracing** (ESP-IDF app_trace, SEGGER SystemView) | high | OS events, task timing | small (ESP-IDF component) | OpenOCD + SystemView | For **timing**, not for test values |
| 7 | MQTT / WebSocket telemetry | – | – | – | – | Cloud dashboards, not for tests |

Notes:
- XCP = ASAM MCD-1 XCP. Measurement (DAQ) and calibration are defined, and tools exist on both
  sides (pyXCP in Python, CANape / INCA commercial, asammdf for MDF4 files).
- The variables are addressed by memory address. An **A2L** file describes name, address and
  type. The addresses come from the ELF file (symbol table + DWARF debug info). A small script
  (pyelftools) can generate the A2L for exactly the names of the SIL probe list, so SIL and
  HIL share the names.
- Wi-Fi in a high-voltage vehicle: fine on the bench; in the vehicle only read access and only if
  EMC and safety allow it. Writes (calibration) need a lock (build flag or seed & key).

## 3. Recommendation

**XCP as the single protocol, transport depends on the board:**

1. **Ethernet/UDP** if the ESP32 board has an Ethernet PHY (e.g. LAN8720 on boards like
   WT32-ETH01 or ESP32-POE): stable, fast, no impact on the vehicle CAN. On the bench, Wi-Fi
   works too (ECU time stamps hide the jitter).
2. **SxI over USB-CDC/UART** if there is no network: same protocol, same A2L, only a different
   transport.
3. **XCP on CAN** only as a fallback, on its own bus or at low rates.

Keep the serial console for humans (logs, manual commands); tests do not depend on it.
For **task timing on the real ECU**: either XCP DAQ events per task (cycle time and
time stamps come for free) or SystemView over JTAG. The xilbench task view can then show
target timing next to the SIL timing.

## 4. Integration into xilbench

```
tests (probe names) ──► Bench.signals()
                          ├─ SIL : NativeDut      → probes in the DLL
                          └─ HIL : XcpProbeSource → pyXCP → ECU (DAQ lists)
                                         ▲
                                  A2L generated from ELF for the probe list
```

- New node `XcpProbeSource` (generic, `xilbench/dut/xcp.py`): connects with pyXCP, sets up DAQ
  lists from a probe list, delivers values with ECU time stamps as signals of `dut.*`,
  writes calibration values through `params` (only if unlocked).
- New tool `xilbench/tools/elf2a2l.py`: ELF + probe list → A2L (pyelftools).
- ECU side: XCPlite (Ethernet) or a small SxI transport; events in each task (`XcpEvent(n)`).
- Same tests: a test that reads `dut.bms.state` runs in SIL and HIL. Tests that need fault
  injection inside the ECU are marked SIL-only.

Effort estimate: ECU integration 1–2 days (if ESP-IDF/Arduino and lwIP are available),
host node + A2L script 2–3 days, plus tests on the real board.

## 5. Open points (→ OPEN_QUESTIONS.md Q-32)

- Which ESP32 variant (classic, S3, C6) and which board – is there an Ethernet PHY?
- Framework: Arduino-ESP32 or ESP-IDF? (XCPlite demo is ESP-IDF + FreeRTOS; Arduino-ESP32 is
  built on ESP-IDF, but this was not tried.)
- Which ECU is it (function, CAN buses), and may it be written to (calibration) on the bench?
- Is CANape / INCA available, or Python only (pyXCP + asammdf)?

## Sources

- XCPlite (incl. `esp32_freertos_demo`): https://github.com/vectorgrp/XCPlite
- pyXCP transports (Ethernet, CAN, USB, SxI): https://pyxcp.readthedocs.io/en/stable/README.html
- ESP-IDF application level tracing and SystemView: https://docs.espressif.com/projects/esp-idf/en/latest/esp32/api-guides/tracing/index.html ·
  https://docs.espressif.com/projects/esp-idf/en/latest/esp32c3/api-guides/tracing/sysview.html
- ESP32 TWAI (classic CAN only): https://docs.ineltek.com/docs/two-wire-automotive-interface-twai-can/
- A2L / XCP introduction: https://www.csselectronics.com/pages/a2l-file-asap2-intro-xcp-on-can-bus
- XCP overview: https://en.wikipedia.org/wiki/XCP_(protocol)

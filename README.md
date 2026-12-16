TeensyVCU
=========

Battery management system for an EV conversion with a BMW i3 battery (7 × 12 cells), running on
a Teensy 4.1: BMW i3 CMU polling (CAN2), Isabellenhütte IVT-S shunt (CAN1), VCU interface
(CAN3), precharge/positive contactor control, coulomb counting with OCV correction, balancing,
persistent learned values in EEPROM, USB serial console.

Build and flash: PlatformIO environment `teensy41` (`pio run -e teensy41 -t upload`).

Documents
---------

| File | Content |
|---|---|
| [REQUIREMENTS.md](REQUIREMENTS.md) | target behaviour (BMS-REQ, all draft) |
| [DECISIONS.md](DECISIONS.md) | architecture decisions |
| [TESTPLAN.md](TESTPLAN.md) | test levels and requirement ↔ test mapping |
| [BUGS.md](BUGS.md) | review findings with evidence |
| [OPEN_QUESTIONS.md](OPEN_QUESTIONS.md) | decisions needed from the owner |
| [DOCUMENTATION_PROPOSAL.md](DOCUMENTATION_PROPOSAL.md) | proposed documentation structure + drafted reference chapters |
| [documentation/](documentation/) | CAN message layout, algorithms (to be restructured, see proposal) |
| [AGENTS.md](AGENTS.md) | working rules (RE-light) |

SIL / HIL bench
---------------

`xil/` runs the unchanged firmware on the PC against simulated shunt, CMUs, VCU, cells and HV
circuit, or drives a real Teensy through GVRET / SLCAN (CANivore) / python-can adapters, with a
live web dashboard and a pytest suite:

```powershell
python xil/run_teensy.py        # dashboard at http://127.0.0.1:8050/
python -m pytest xil -q         # automated tests
```

Details: [xil/README.md](xil/README.md).

Legacy branch note
------------------

The `legacy` branch is the code base from before the change from a Jaguar I-Pace ISA shunt
to a voltage-sensing shunt ISA IVT-S U3 and before usage of an AI agent.

I2C (AT24C)
-----------

On Teensy 4.1, the default `Wire` bus uses:
- SDA: pin 18
- SCL: pin 19

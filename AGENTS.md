# Agent instructions – RE-Light (TeensyVCU BMS)

## Documentation sources
- `README.md`: project goal, hardware, build, structure.
- `REQUIREMENTS.md`: binding target behaviour of the BMS firmware (`BMS-REQ-…`).
- `DECISIONS.md`: reasons and consequences of significant technical decisions (`BMS-DEC-…`, `XIL-DEC-…`).
- `TESTPLAN.md`: test cases per requirement, test levels, rules for `verified`.
- `BUGS.md`: open findings (`BUG-…`) with evidence; linked from requirements and tests.
- `OPEN_QUESTIONS.md`: questions that need a decision by the owner (`Q-…`).
- `documentation/CAN_Message_Packing.md` (+ DBC files once created): CAN signal definitions, authoritative for encoding/decoding.
- `xil/README.md`: SIL/HIL bench; `xil/xilbench/` is the generic framework (planned to move to its own repository).
- `SUB_AGENTS.md`: roles and output formats when delegating.

Read only the sections needed for the task. Do not create further spec, proposal, plan or task files unless the user asks for them.

## Working rules
1. **Small changes:** fix typos, refactorings without behaviour change and small bugs without the RE process. Update documents only when a statement changes.
2. **New or changed system behaviour:** use `$re-refine` (`/re-refine`). Map to existing BMS-REQ IDs or add new IDs. Write observable acceptance criteria. Never invent confirmed requirements.
3. **Architecture decisions:** record only significant decisions in `DECISIONS.md`: interfaces, CAN messages, persistence, timing, pin assignment, safety and hardware limits, test infrastructure.
4. **Before risky or larger changes:** use `$re-review` (`/re-review`) and check dependencies, contradictions, impact and testability. Mark uncertain points as open instead of presenting them as settled.
5. **Implementation:** confirmed requirements and decisions are authoritative. Verify affected acceptance criteria with suitable tests (SIL first: `python -m pytest xil -q`) or state honestly which checks were not done.
6. **Keep documentation current:** update only affected sections. No duplicated details between README, requirements, decisions and CAN documentation.
7. **Closing report:** changed behaviour, affected REQ/DEC/BUG IDs, tests run (with result), open questions.
8. **Bug fixes:** when a `BUG-…` is fixed, remove the `xfail` marker of its SIL test(s) in the same change and update `BUGS.md` and the requirement status.

## Project-specific limits
- **Battery and HV safety:** the firmware controls HV contactors of a lithium-ion pack. Changes to contactor sequencing, protection thresholds, current limits or fault reactions need a SIL test and `$re-review` before flashing. Never flash untested firmware to the vehicle.
- **Hardware access:** flashing (`pio run -t upload`), serial commands to the connected Teensy and any traffic on real CAN buses (HIL configs) only on explicit instruction of the user. Reading the serial monitor is allowed.
- **Pins:** check `src/settings.h` before using new pins.
- **`src/` and SIL:** the SIL bench compiles `src/` unchanged. Do not add simulation code to `src/`; adapters belong in `xil/`.

## Delegation
- The supervisor owns integration and decides what is written to the repository.
- Use `SUB_AGENTS.md` when research, requirements analysis, architecture checks or reviews can be delegated independently.
- Reviewers only read and return findings. No parallel writes to the same files.
- Sub-agents must not silently make product or architecture decisions.

## Definition of done
A behaviour change is done when implementation and affected acceptance criteria are checked, relevant documents are current, and anything not checkable is named explicitly. Set `verified` only with real evidence (test path, run date; hardware evidence for hardware criteria).

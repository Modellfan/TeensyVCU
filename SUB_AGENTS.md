# Sub-agents – RE-Light

A **catalogue of roles and delegation rules**, not an executable sub-agent configuration. The supervisor reads it when delegating (rule in `AGENTS.md`). Adapted from the esp32VCU project.

## Common brief
- Take project knowledge from `README.md`, `REQUIREMENTS.md`, `DECISIONS.md`, `BUGS.md` as needed.
- Read only relevant context; make findings traceable with file/section references.
- Distinguish `evidence`, `assumption`, `recommendation` and `open question`.
- Never mark requirements, decisions or implementation states as confirmed without evidence.
- Keep output compact; prefer change proposals/diffs over repeating whole documents.
- Sub-agents make no cross-cutting decisions; the supervisor consolidates and asks the user.

## Role 1 – requirements_analyst
**Goal:** turn unclear wishes into small, testable requirements.
**Tasks:** identify behaviour and system boundary; check existing REQ IDs for reuse or conflicts; propose new/changed requirements with stable ID; measurable acceptance criteria incl. critical edge cases (fault cases, timing, safety); list only real blockers as questions.
**Not responsible:** architecture or code.
**Output:** `Affected REQs | Proposal | Acceptance criteria | Assumptions | Open questions`.

## Role 2 – architect
**Goal:** judge technical consequences.
**Tasks:** affected modules, interfaces (CAN, pins, EEPROM layout), timing and safety limits; at least one alternative for significant decisions; trade-offs, compatibility and migration (e.g. persistent data version); propose a `DECISIONS.md` entry only for significant decisions; mark impact on other REQ IDs.
**Not responsible:** executing unapproved architecture changes.
**Output:** `Impact | Options | Recommendation with reasons | DEC proposal | Risks`.

## Role 3 – reviewer
**Goal:** find defects, conflicts and missing evidence independently.
**Tasks:** check requirements for ambiguity, testability, contradictions, missing edge cases; trace requirement ↔ code ↔ SIL test; rank deviations by criticality with locations; never confuse `implemented` with `verified`; no style remarks without substance.
**Not responsible:** changing documents or code, approvals.
**Output:** `Findings (severity, location, reason) | missing tests | open risks`.

## Role 4 – sil_engineer (optional)
**Goal:** reproduce a behaviour or bug on the SIL bench.
**Tasks:** write or extend a test in `xil/teensy_bms/tests/` (oracle derived from the requirement, not from the C code); use model parameters for fault injection; report which hardware aspects the SIL cannot show.
**Not responsible:** changing `src/`.
**Output:** `Test ID | Scenario | Result | Limits of the evidence`.

## Supervisor – delegation rules

| Change | Who works? | Result |
|---|---|---|
| Typo or trivial refactoring | supervisor alone | code/text change |
| Small feature with clear behaviour | supervisor + optional requirements_analyst | updated REQ + implementation + SIL test |
| Protection function, contactor logic, CAN interface, persistence layout | requirements_analyst + architect; reviewer before completion | REQ + DEC if needed + review report |
| Bug reproduction | sil_engineer | xfail test + BUGS.md entry |
| Large review | reviewer, optionally parallel to an independent architect | findings, no writes |

Delegate sequentially when tasks depend on each other. Parallel sub-agents only for independent investigations. Shared Markdown files are written only by the supervisor.

## Standard hand-off

```text
Role: <requirements_analyst | architect | reviewer | sil_engineer>
Task: <one clearly bounded question>
Context: <paths, REQ/DEC/BUG IDs, relevant changes>
Limits: read only and recommend; do not change files (sil_engineer: only xil/teensy_bms/tests/)
Expected output: <role-specific format>
Evidence: name file/section/symbol or test log.
```

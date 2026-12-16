@AGENTS.md

## Notes for Claude Code
- `$re-refine` and `$re-review` in `AGENTS.md` are the skills `/re-refine` and `/re-review` (`.claude/skills/`). `.agents/skills/` holds the same skills for Codex. The skill texts are in German (copied unchanged from the other projects).
- PlatformIO is not on the PATH. Firmware build for the target: `pio run -e teensy41` (via the PlatformIO IDE or `%USERPROFILE%\.platformio\penv\Scripts\pio.exe`).
- Host build and SIL tests need only g++ (MinGW-w64, installed via WinGet) and Python 3.11+: `python -m pytest xil -q` (about 6 min). The firmware DLL is rebuilt automatically when `src/` changes.
- Dashboard: `python xil/run_teensy.py` → http://127.0.0.1:8050/

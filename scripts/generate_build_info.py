import subprocess
from datetime import datetime, timezone

from SCons.Script import Import

Import("env")

now = datetime.now(timezone.utc)
timestamp = now.strftime("%Y-%m-%d %H:%M:%S %Z") or now.isoformat()

env.Append(BUILD_FLAGS=[f'-DBUILD_TIMESTAMP="{timestamp}"'])


def _git(*args):
    return subprocess.run(["git", *args], cwd=env.subst("$PROJECT_DIR"), capture_output=True,
                          text=True, check=True).stdout.strip()


# Git commit for the firmware version frame 0x421 (src/version.h, #125). Without git the
# firmware reports the hash as unknown.
try:
    commit = _git("rev-parse", "--short=8", "HEAD")
    dirty = 1 if _git("status", "--porcelain", "--untracked-files=no") else 0
    env.Append(BUILD_FLAGS=[f"-DFW_GIT_HASH=0x{commit}UL", f"-DFW_GIT_DIRTY={dirty}"])
    print(f"Firmware git commit {commit}{' (dirty)' if dirty else ''}")
except (OSError, subprocess.CalledProcessError) as exc:
    print(f"Firmware git commit unknown: {exc}")

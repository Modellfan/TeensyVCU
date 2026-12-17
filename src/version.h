#ifndef VERSION_H
#define VERSION_H

// Firmware version, the only place it is defined (#125, BMS-DEC-016). Raise it for every release
// that is flashed to the vehicle. Sent in 0x421 and printed on the serial console.
#define FW_VERSION_MAJOR 2
#define FW_VERSION_MINOR 0
#define FW_VERSION_PATCH 0

// Git commit of the build, set by scripts/generate_build_info.py (first 8 hex digits of the
// commit hash, dirty = tracked files differ from that commit). Builds without git (e.g. the SIL
// bench) report the hash as unknown.
#ifdef FW_GIT_HASH
#define FW_GIT_HASH_KNOWN 1
#else
#define FW_GIT_HASH 0x00000000UL
#define FW_GIT_HASH_KNOWN 0
#endif
#ifndef FW_GIT_DIRTY
#define FW_GIT_DIRTY 0
#endif

#endif // VERSION_H

"""CAN protocol helpers for the TeensyVCU bench.

Sources (firmware, read 2026-11-09):
* BMS <-> VCU:  documentation/CAN_Message_Packing.md, src/bms/battery_manager.cpp, src/utils/can_crc.h
* BMW i3 CMU:   src/bms/battery i3/module.cpp, pack.cpp, CRC8BMW/crc8bmw_i3.h
* IVT-S shunt:  src/bms/current.h
"""

from __future__ import annotations

import re
import struct
from functools import lru_cache
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# --------------------------------------------------------------------------- BMS <-> VCU
BMS_VCU_MSG_ID = 0x437
BMS_MSG_VOLTAGE = 0x41A
BMS_MSG_CELL_TEMP = 0x41B
BMS_MSG_LIMITS = 0x41C
BMS_MSG_SOC = 0x41D
BMS_MSG_HMI = 0x41E
BMS_MSG_ENERGY_COUNTERS = 0x420
BMS_MSG_FIRMWARE_INFO = 0x421

VEHICLE_STATES = {
    "INVALID": -1, "SLEEP": 0, "STANDBY": 1, "HV_CONNECTING": 2, "HV_DISCONNECTING": 3, "READY": 4,
    "CONDITIONING": 5, "DRIVE": 6, "CHARGE": 7, "ERROR": 8, "LIMP_HOME": 9,
}
BMS_STATES = {0: "INIT", 1: "OPERATING", 2: "SHUTDOWN", 3: "FAULT"}
BALANCING_STATUS = {0: "NOT_EVALUATED", 1: "BALANCING", 2: "FINISHED", 3: "BLOCKED", 4: "PENDING", 5: "INHIBITED"}
CONTACTOR_MANAGER_STATES = {0: "INIT", 1: "OPEN", 2: "CLOSING_PRECHARGE", 3: "CLOSING_POSITIVE", 4: "CLOSED",
                            5: "OPENING_POSITIVE", 6: "OPENING_PRECHARGE", 7: "FAULT"}
CONTACTOR_STATES = {0: "INIT", 1: "OPEN", 2: "CLOSING", 3: "CLOSED", 4: "OPENING", 5: "FAULT"}
MODULE_STATES = {0: "INIT", 1: "OPERATING", 2: "FAULT"}
SHUNT_STATES = {0: "INIT", 1: "OPERATING", 2: "FAULT"}

BMS_DTC_BITS = {0: "CAN_SEND_ERROR", 1: "CAN_INIT_ERROR", 2: "PACK_FAULT", 3: "CONTACTOR_FAULT", 4: "SHUNT_FAULT",
                5: "PACK_VOLTAGE_MISMATCH", 6: "PACK_VOLTAGE_INVALID"}
PACK_DTC_BITS = {0: "CAN_SEND_ERROR", 1: "CAN_INIT_ERROR", 2: "MODULE_FAULT"}
MODULE_DTC_BITS = {0: "INTERNAL_ERROR", 1: "TEMP_TOO_HIGH", 2: "VOLT_IMPLAUSIBLE", 3: "TEMP_IMPLAUSIBLE",
                   4: "TIMED_OUT", 5: "MODULE_VOLT_IMPLAUSIBLE", 6: "CRC_ERROR"}
CONTACTOR_MANAGER_DTC_BITS = {0: "NO_POWER", 1: "NEG_FAULT", 2: "PRECHARGE_FAULT", 3: "POSITIVE_FAULT",
                              4: "MATCH_TIMEOUT", 5: "VOLT_MON_INVALID"}
CONTACTOR_DTC_BITS = {0: "INIT_CLOSED", 1: "UNEXPECTED_CLOSED", 2: "UNEXPECTED_OPEN", 3: "OPEN_TIMEOUT",
                      4: "CLOSE_TIMEOUT"}
SHUNT_DTC_BITS = {0: "CAN_INIT_ERROR", 1: "TEMP_TOO_HIGH", 2: "MAX_CURRENT_EXCEEDED", 3: "TIMED_OUT",
                  4: "I_STATUS", 5: "U1_STATUS", 6: "U2_STATUS", 7: "U3_STATUS", 8: "T_STATUS", 9: "W_STATUS",
                  10: "AS_STATUS", 11: "WH_STATUS"}


def bits_to_names(value: int, table: dict[int, str]) -> list[str]:
    return [name for bit, name in table.items() if int(value) & (1 << bit)]


def _crc32_word(crc: int, word: int) -> int:
    crc ^= word
    for _ in range(32):
        crc = ((crc << 1) ^ 0x04C11DB7) & 0xFFFFFFFF if crc & 0x80000000 else (crc << 1) & 0xFFFFFFFF
    return crc


def can_crc8(data8: bytes) -> int:
    """Port of can_crc8() in src/utils/can_crc.h (CRC-32 of two LE words, low byte).
    The caller must zero byte 7 before calling, as the firmware does."""
    d = bytes(data8[:8]).ljust(8, b"\0")
    w0, w1 = struct.unpack("<II", d)
    crc = _crc32_word(0xFFFFFFFF, w0)
    crc = _crc32_word(crc, w1)
    return crc & 0xFF


def seal_bms_frame(payload7: bytes) -> bytes:
    """Return 8 bytes with byte 7 = can_crc8 over bytes 0..6 and byte 7 = 0."""
    b = bytearray(bytes(payload7[:7]).ljust(7, b"\0") + b"\0")
    b[7] = can_crc8(bytes(b))
    return bytes(b)


def check_bms_frame(data: bytes) -> bool:
    if len(data) != 8:
        return False
    tmp = bytearray(data)
    tmp[7] = 0
    return can_crc8(bytes(tmp)) == data[7]


def encode_vcu_command(vehicle_state: int, shutdown: bool, close_contactors: bool, counter: int) -> bytes:
    payload = bytes([vehicle_state & 0xFF, int(bool(shutdown)), int(bool(close_contactors)), 0, 0, 0, counter & 0x0F])
    return seal_bms_frame(payload)


def decode_bms_frame(can_id: int, d: bytes) -> dict | None:
    """Decode the BMS status frames with counter and CRC per CAN_Message_Packing.md."""
    if len(d) != 8:
        return None
    out: dict = {"crc_ok": check_bms_frame(d), "counter": d[6] & 0x0F}
    if can_id == BMS_MSG_VOLTAGE:
        out.update(pack_voltage=struct.unpack_from("<H", d, 0)[0] / 10.0,
                   pack_current=(struct.unpack_from("<H", d, 2)[0] - 5000) / 10.0,
                   cell_min=d[4] / 50.0, cell_max=d[5] / 50.0)
    elif can_id == BMS_MSG_CELL_TEMP:
        out.update(temp_min=d[0] - 40, temp_max=d[1] - 40, balancing_target=d[2] / 50.0, cell_delta=d[3] / 500.0,
                   pack_power_kw=(struct.unpack_from("<H", d, 4)[0] - 30000) / 100.0)
    elif can_id == BMS_MSG_LIMITS:
        out.update(max_discharge=struct.unpack_from("<H", d, 0)[0] / 10.0,
                   max_charge=struct.unpack_from("<H", d, 2)[0] / 10.0,
                   contactor_state=d[4], dtc=d[5],
                   warn_overvoltage=(d[6] >> 4) & 1, warn_undervoltage=(d[6] >> 5) & 1,
                   warn_overtemp=(d[6] >> 6) & 1)
    elif can_id == BMS_MSG_SOC:
        out.update(soc=struct.unpack_from("<H", d, 0)[0] / 100.0, soh=struct.unpack_from("<H", d, 2)[0] / 100.0,
                   balancing_status=d[4], bms_state=d[5])
    elif can_id == BMS_MSG_HMI:
        out.update(energy_per_hour_kwh=struct.unpack_from("<h", d, 0)[0] / 100.0,
                   time_remaining_s=struct.unpack_from("<H", d, 2)[0],
                   remaining_wh=struct.unpack_from("<H", d, 4)[0])
    elif can_id == BMS_MSG_ENERGY_COUNTERS:
        out.update(energy_discharged_kwh=int.from_bytes(d[0:3], "little") / 100.0,
                   energy_charged_kwh=int.from_bytes(d[3:6], "little") / 100.0)
    else:
        return None
    return out


def decode_firmware_info(d: bytes) -> dict | None:
    """0x421 firmware version and git commit (no counter/CRC, CAN_Message_Packing.md)."""
    if len(d) != 8:
        return None
    # numeric values only: the bench records every rx field as a signal
    return {"major": d[0], "minor": d[1], "patch": d[2], "git_hash": int.from_bytes(d[3:7], "big"),
            "git_dirty": d[7] & 0x01, "git_unknown": (d[7] >> 1) & 0x01}


# --------------------------------------------------------------------------- BMW i3 CMU
def crc8_sae(data: bytes, init: int = 0xFF) -> int:
    c = init
    for b in data:
        c ^= b
        for _ in range(8):
            c = ((c << 1) ^ 0x1D) & 0xFF if c & 0x80 else (c << 1) & 0xFF
    return c


@lru_cache(maxsize=1)
def i3_xorout_table() -> dict[int, int]:
    """Per-ID xorout values from the firmware's learned table."""
    path = REPO / "src" / "bms" / "battery i3" / "CRC8BMW" / "crc8bmw_i3.h"
    txt = path.read_text(encoding="utf-8", errors="ignore")
    return {int(a, 16): int(b, 16) for a, b in re.findall(r"\{0x([0-9A-Fa-f]+),\s*0x([0-9A-Fa-f]+)\}", txt)}


@lru_cache(maxsize=None)
def i3_xorout(can_id: int) -> int:
    """xorout for any ID. The table is affine in the ID bits (verified for all
    entries), so missing IDs (e.g. module 4) are derived: x(i) = x(a)^x(b)^x(a^b^i)."""
    tab = i3_xorout_table()
    if can_id in tab:
        return tab[can_id]
    ids = list(tab)
    for a in ids:
        for b in ids:
            c = a ^ b ^ can_id
            if c in tab:
                return tab[a] ^ tab[b] ^ tab[c]
    raise KeyError(hex(can_id))


def i3_seal(can_id: int, payload7: bytes) -> bytes:
    p = bytes(payload7[:7]).ljust(7, b"\0")
    return p + bytes([crc8_sae(p) ^ i3_xorout(can_id)])


def i3_check(can_id: int, data: bytes) -> bool:
    return len(data) == 8 and crc8_sae(data[:7]) ^ i3_xorout(can_id) == data[7]


def firmware_poll_crc(can_id: int, data7: bytes, module_index: int) -> int:
    """BatteryPack::getcheck(): CRC over [id_hi, id_lo, d0..d6] with finalxor[module]."""
    finalxor = [0xCF, 0xF5, 0xBB, 0x81, 0x27, 0x1D, 0x53, 0x69, 0x02, 0x38, 0x76, 0x4C]
    return crc8_sae(bytes([(can_id >> 8) & 0xFF, can_id & 0xFF]) + bytes(data7[:7])) ^ finalxor[module_index]


def put_bits(buf: int, value: int, start: int, length: int) -> int:
    mask = ((1 << length) - 1) << start
    return (buf & ~mask) | ((int(value) << start) & mask)


# --------------------------------------------------------------------------- IVT-S
IVT_RESULT_IDS = {"I": 0x521, "U1": 0x522, "U2": 0x523, "U3": 0x524, "T": 0x525, "W": 0x526, "As": 0x527, "Wh": 0x528}
IVT_CMD_ID = 0x411
IVT_RESP_ID = 0x511


def ivt_result(mux: int, counter: int, status_nibble: int, value: int, little_endian: bool = True) -> bytes:
    """IVT-S result frame: DB0 mux, DB1 status|counter, DB2..5 value (6 bytes)."""
    v = int(value) & 0xFFFFFFFF
    raw = struct.pack("<I", v) if little_endian else struct.pack(">I", v)
    return bytes([mux & 0xFF, ((status_nibble & 0x0F) << 4) | (counter & 0x0F)]) + raw

// xilbench: Teensy 4.x (i.MX RT1062) symbols that the Teensy core normally
// provides through Arduino.h. Force-included for Teensy 4 projects.
#pragma once

#include "Arduino.h"

#ifndef __IMXRT1062__
#define __IMXRT1062__ 1
#endif
#ifndef ARDUINO_TEENSY41
#define ARDUINO_TEENSY41 1
#endif
#ifndef TEENSYDUINO
#define TEENSYDUINO 159
#endif

// System Reset Controller status register (always "power-on" on the host)
static uint32_t xil_src_srsr = 0x00000001u;
#define SRC_SRSR xil_src_srsr
#define SRC_SRSR_IPP_RESET_B ((uint32_t)(1u << 0))
#define SRC_SRSR_LOCKUP_SYSRESETREQ ((uint32_t)(1u << 1))
#define SRC_SRSR_CSU_RESET_B ((uint32_t)(1u << 2))
#define SRC_SRSR_IPP_USER_RESET_B ((uint32_t)(1u << 3))
#define SRC_SRSR_WDOG_RST_B ((uint32_t)(1u << 4))
#define SRC_SRSR_JTAG_RST_B ((uint32_t)(1u << 5))
#define SRC_SRSR_JTAG_SW_RST ((uint32_t)(1u << 6))
#define SRC_SRSR_WDOG3_RST_B ((uint32_t)(1u << 7))
#define SRC_SRSR_TEMPSENSE_RST_B ((uint32_t)(1u << 8))

class XilCrashReportClass : public Printable
{
public:
    explicit operator bool() const { return false; }
    size_t printTo(Print &p) const override { return p.print("No crash data (host simulation)\n"); }
    void clear() {}
};
static XilCrashReportClass CrashReport;

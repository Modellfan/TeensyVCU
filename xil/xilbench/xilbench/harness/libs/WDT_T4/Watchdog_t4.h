// xilbench host stub of tonton81/WDT_T4. The watchdog never fires on the host;
// feed() calls are counted so tests can check that the firmware feeds it.
#pragma once

#include "Arduino.h"

typedef void (*watchdog_class_ptr)();

typedef struct WDT_timings_t
{
    double trigger = 5;
    double timeout = 10;
    double window = 0;
    uint8_t pin = 0;
    watchdog_class_ptr callback = nullptr;
} WDT_timings_t;

typedef enum
{
    WDT1,
    WDT2,
    WDT3,
    EWM
} WDT_DEV_TABLE;

template <WDT_DEV_TABLE _device>
class WDT_T4
{
public:
    void begin(WDT_timings_t config)
    {
        started_ = true;
        config_ = config;
    }
    void callback(watchdog_class_ptr handler) { config_.callback = handler; }
    void feed() { ++feeds_; }
    void reset() {}
    bool started() const { return started_; }
    unsigned long feeds() const { return feeds_; }

private:
    bool started_ = false;
    unsigned long feeds_ = 0;
    WDT_timings_t config_{};
};

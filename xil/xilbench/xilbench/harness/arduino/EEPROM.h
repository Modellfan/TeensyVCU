// xilbench host stub of the Arduino/Teensy EEPROM library.
// The image lives in the xilbench core and can be saved/restored from Python,
// which allows power-cycle tests with persistent data.
#pragma once

#include <cstring>
#include "Arduino.h"
#include "../core/xil_core.h"

class EEPROMClass
{
public:
    uint8_t read(int idx) const { return in_range(idx, 1) ? xil::eeprom()[idx] : 0; }
    void write(int idx, uint8_t v)
    {
        if (in_range(idx, 1))
            xil::eeprom()[idx] = v;
    }
    void update(int idx, uint8_t v) { write(idx, v); }
    uint16_t length() const { return static_cast<uint16_t>(xil::eeprom_size()); }

    template <typename T>
    T &get(int idx, T &t) const
    {
        if (in_range(idx, sizeof(T)))
            std::memcpy(&t, xil::eeprom() + idx, sizeof(T));
        return t;
    }
    template <typename T>
    const T &put(int idx, const T &t)
    {
        if (in_range(idx, sizeof(T)))
            std::memcpy(xil::eeprom() + idx, &t, sizeof(T));
        return t;
    }

private:
    static bool in_range(int idx, size_t n) { return idx >= 0 && static_cast<size_t>(idx) + n <= xil::eeprom_size(); }
};

static EEPROMClass EEPROM;

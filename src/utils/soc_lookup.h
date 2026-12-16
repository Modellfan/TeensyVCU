#ifndef SOC_LOOKUP_H
#define SOC_LOOKUP_H

#ifdef ARDUINO
#include <Arduino.h>
#endif

#include "utils/Map2D3D.h"

#ifdef ARDUINO
#define LUT_PROGMEM PROGMEM
#else
#define LUT_PROGMEM
#endif

// All axes must be sorted ascending: Map2D/Map3D interpolate only ascending axes (BUG-02).
static const float kTemperatureLevels[4] LUT_PROGMEM = {
  -25, -10, 25, 40
};

static const float kVoltageLevels[17] LUT_PROGMEM = {
  3.350, 3.400, 3.450, 3.500, 3.550, 3.600, 3.650, 3.700, 3.750, 3.800,
  3.850, 3.900, 3.950, 4.000, 4.050, 4.100, 4.150
};

static const float kSocTable[17][4] LUT_PROGMEM = {
  {0.000, 0.000, 0.000, 0.000},
  {0.000, 0.000, 0.000, 0.880},
  {3.000, 3.780, 5.350, 9.650},
  {10.120, 10.480, 11.190, 14.000},
  {16.220, 16.510, 17.140, 18.170},
  {26.330, 26.560, 26.500, 26.360},
  {41.360, 44.320, 42.570, 42.500},
  {53.730, 53.630, 53.200, 53.150},
  {59.760, 59.880, 59.870, 60.000},
  {66.960, 67.100, 67.210, 67.350},
  {73.260, 73.370, 73.520, 73.570},
  {78.880, 78.990, 79.200, 79.150},
  {83.880, 83.980, 84.170, 84.180},
  {88.740, 88.830, 89.030, 89.110},
  {93.110, 93.190, 93.360, 93.420},
  {97.310, 97.390, 97.560, 97.580},
  {100.000, 100.000, 100.000, 100.000}
};

inline float socFromOcvTemp(float temperature, float ocv) {
    static Map3D<17, 4, float, float> map;
    static bool initialized = false;
    if (!initialized) {
#ifdef ARDUINO
        map.setX1s_P(kVoltageLevels);
        map.setX2s_P(kTemperatureLevels);
        map.setYs_P(&kSocTable[0][0]);
#else
        map.setX1s(kVoltageLevels);
        map.setX2s(kTemperatureLevels);
        map.setYs(&kSocTable[0][0]);
#endif
        initialized = true;
    }
    return map.f(ocv, temperature);
}

#define SOC_FROM_OCV_TEMP(t, ocv) socFromOcvTemp((t), (ocv))

#endif // SOC_LOOKUP_H

#ifndef CURRENT_LIMIT_LOOKUP_H
#define CURRENT_LIMIT_LOOKUP_H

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
static const float kCurrentLimitTemps[18] LUT_PROGMEM = {
  -40, -30, -25, -20, -15, -10, -5, 0, 5, 10, 15, 20, 25, 30, 35, 40, 50, 60
};

static const float kChargeCurrentLimitPeak[18] LUT_PROGMEM = {
  1, 10, 22, 33, 62, 125, 185, 237, 270, 270, 270, 270, 270, 270, 270, 270, 270, 270
};

static const float kChargeCurrentLimitContinuous[18] LUT_PROGMEM = {
  0.4, 1.0, 1.7, 2.7, 4.3, 7.2, 12, 18, 24, 32, 41, 51, 61, 73, 84, 96, 107, 107
};

static const float kDischargeCurrentLimitPeak[18] LUT_PROGMEM = {
  409, 409, 409, 409, 409, 409, 409, 409, 409, 409, 409, 409, 409, 409, 409, 409, 409, 409
};

static const float kDischargeCurrentLimitContinuous[18] LUT_PROGMEM = {
  33, 46, 57, 62, 74, 77, 93, 108, 124, 136, 153, 166, 180, 196, 210, 223, 223, 223
};

inline float chargePeakCurrentLimit(float temperature) {
    static Map2D<18, float, float> map;
    static bool initialized = false;
    if (!initialized) {
#ifdef ARDUINO
        map.setXs_P(kCurrentLimitTemps);
        map.setYs_P(kChargeCurrentLimitPeak);
#else
        map.setXs(kCurrentLimitTemps);
        map.setYs(kChargeCurrentLimitPeak);
#endif
        initialized = true;
    }
    return map.f(temperature);
}

inline float chargeContinuousCurrentLimit(float temperature) {
    static Map2D<18, float, float> map;
    static bool initialized = false;
    if (!initialized) {
#ifdef ARDUINO
        map.setXs_P(kCurrentLimitTemps);
        map.setYs_P(kChargeCurrentLimitContinuous);
#else
        map.setXs(kCurrentLimitTemps);
        map.setYs(kChargeCurrentLimitContinuous);
#endif
        initialized = true;
    }
    return map.f(temperature);
}

inline float dischargePeakCurrentLimit(float temperature) {
    static Map2D<18, float, float> map;
    static bool initialized = false;
    if (!initialized) {
#ifdef ARDUINO
        map.setXs_P(kCurrentLimitTemps);
        map.setYs_P(kDischargeCurrentLimitPeak);
#else
        map.setXs(kCurrentLimitTemps);
        map.setYs(kDischargeCurrentLimitPeak);
#endif
        initialized = true;
    }
    return map.f(temperature);
}

inline float dischargeContinuousCurrentLimit(float temperature) {
    static Map2D<18, float, float> map;
    static bool initialized = false;
    if (!initialized) {
#ifdef ARDUINO
        map.setXs_P(kCurrentLimitTemps);
        map.setYs_P(kDischargeCurrentLimitContinuous);
#else
        map.setXs(kCurrentLimitTemps);
        map.setYs(kDischargeCurrentLimitContinuous);
#endif
        initialized = true;
    }
    return map.f(temperature);
}

#define CHARGE_PEAK_CURRENT_LIMIT(t) chargePeakCurrentLimit(t)
#define CHARGE_CONT_CURRENT_LIMIT(t) chargeContinuousCurrentLimit(t)
#define DISCHARGE_PEAK_CURRENT_LIMIT(t) dischargePeakCurrentLimit(t)
#define DISCHARGE_CONT_CURRENT_LIMIT(t) dischargeContinuousCurrentLimit(t)

#endif // CURRENT_LIMIT_LOOKUP_H

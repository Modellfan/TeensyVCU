// Test hooks: drive a separate instance of the firmware's CoulombCounting
// (src/bms/coulomb_counting.cpp, unchanged) with chosen inputs, so pytest can
// check SOC / capacity learning over a full cycle in milliseconds instead of
// simulating hours of pack current (TC-SOH-01..03, BMS-REQ-018).
//
// The instance shares the param:: globals with the firmware, so use these hooks
// only on a firmware library that is not running the BMS loop (luts fixture).
#include "xil_abi.h"
#include "xil_core.h"

#include "bms/coulomb_counting.h"
#include "bms/current.h"

namespace
{
CoulombCounting g_cc;
}

XIL_API void tb_cc_init(double b_as, double C_as, double soh, int have_low_anchor, double q_low_as,
                        double soc_low_anchor, int was_above_high_set, double as_now)
{
    param::as = static_cast<float>(as_now);
    param::state = ShuntState::OPERATING;
    g_cc = CoulombCounting();
    g_cc.initialise(static_cast<float>(b_as), static_cast<float>(C_as), static_cast<float>(soh),
                    have_low_anchor != 0, static_cast<float>(q_low_as), static_cast<float>(soc_low_anchor),
                    was_above_high_set != 0);
}

// One CoulombCounting::update() call after dt_ms of virtual time (the firmware calls it from Task1000Ms).
XIL_API void tb_cc_step(double as_count, double current_a, int shunt_state, double v_min, double v_max,
                        double temp_c, int dt_ms)
{
    param::as = static_cast<float>(as_count);
    param::current = static_cast<float>(current_a);
    param::state = static_cast<ShuntState>(shunt_state);
    xil::advance_us(static_cast<uint64_t>(dt_ms) * 1000ULL);
    g_cc.update(static_cast<float>(v_min), static_cast<float>(v_max), static_cast<float>(temp_c));
}

XIL_API double tb_cc_get(int what)
{
    switch (what)
    {
    case 0: return param::soc_cc;
    case 1: return param::b_as;
    case 2: return param::C_as;
    case 3: return param::soh;
    case 4: return param::have_low_anchor ? 1.0 : 0.0;
    case 5: return param::q_low_as;
    case 6: return param::soc_low_anchor;
    case 7: return param::was_above_high_set ? 1.0 : 0.0;
    case 8: return param::ocv_valid ? 1.0 : 0.0;
    case 9: return param::soc_ocv;
    case 10: return static_cast<double>(static_cast<int>(param::coulomb_state));
    case 11: return param::q_as;
    default: return 0.0;
    }
}

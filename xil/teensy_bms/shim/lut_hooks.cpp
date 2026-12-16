// Test hooks: expose the firmware's lookup tables and helpers (unchanged
// headers from src/utils) so pytest can check them point by point.
#include "xil_abi.h"

#include "utils/current_limit_lookup.h"
#include "utils/resistance_lookup.h"
#include "utils/soc_lookup.h"
#include "utils/can_crc.h"

XIL_API double tb_soc_from_ocv(double temp_c, double ocv) { return socFromOcvTemp((float)temp_c, (float)ocv); }
XIL_API double tb_charge_peak_limit(double t) { return chargePeakCurrentLimit((float)t); }
XIL_API double tb_charge_cont_limit(double t) { return chargeContinuousCurrentLimit((float)t); }
XIL_API double tb_discharge_peak_limit(double t) { return dischargePeakCurrentLimit((float)t); }
XIL_API double tb_discharge_cont_limit(double t) { return dischargeContinuousCurrentLimit((float)t); }
XIL_API double tb_resistance_mohm(double t, double soc, int current_index)
{
    return resistanceFromSocTemp((float)t, (float)soc, current_index);
}
XIL_API int tb_can_crc8(const uint8_t *bytes) { return can_crc8(bytes); }

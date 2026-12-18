#include "bms/current.h"

namespace param {
float current = 0.0f;
uint32_t current_valid_ms = 0;
bool current_status_ok = false;
float u_input_hvbox = 0.0f;
float u_output_hvbox = 0.0f;
float u3 = 0.0f;
float temp = 0.0f;
float power = 0.0f;
float as = 0.0f;
uint32_t as_rebase_count = 0;
float wh = 0.0f;
float current_avg = 0.0f;
float current_dA_per_s = 0.0f;
ShuntState state = ShuntState::INIT;
ShuntDTC dtc = SHUNT_DTC_NONE;
}

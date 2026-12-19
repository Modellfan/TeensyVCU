#pragma once

#include <Arduino.h>
#include <ACAN_T4.h> // for CANMessage
#include <cmath>
#include "settings.h"

// Uncomment to enable printing of received CAN frames for the shunt.
//#define SHUNT_CAN_DEBUG
// If you already have a CAN print helper, define SHUNT_CAN_PRINT(msg) before including this header.

enum class ShuntState : uint8_t
{
  INIT,
  OPERATING,
  FAULT
};

enum ShuntDTC : uint16_t
{
  SHUNT_DTC_NONE = 0,
  SHUNT_DTC_CAN_INIT_ERROR = 1 << 0,
  SHUNT_DTC_TEMPERATURE_TOO_HIGH = 1 << 1,
  SHUNT_DTC_MAX_CURRENT_EXCEEDED = 1 << 2,
  SHUNT_DTC_TIMED_OUT = 1 << 3,
  SHUNT_DTC_STATUS_I_ERROR = 1 << 4,
  SHUNT_DTC_STATUS_U1_ERROR = 1 << 5,
  SHUNT_DTC_STATUS_U2_ERROR = 1 << 6,
  SHUNT_DTC_STATUS_U3_ERROR = 1 << 7,
  SHUNT_DTC_STATUS_T_ERROR = 1 << 8,
  SHUNT_DTC_STATUS_W_ERROR = 1 << 9,
  SHUNT_DTC_STATUS_AS_ERROR = 1 << 10,
  SHUNT_DTC_STATUS_WH_ERROR = 1 << 11,
};

static constexpr uint8_t SHUNT_STATUS_CONSECUTIVE_FAULT_LIMIT = 5;

// Plausibility of the IVT-S absolute As counter between two As frames: a change larger than
// SHUNT_AS_JUMP_MAX_A * dt + SHUNT_AS_JUMP_MARGIN_AS cannot come from current flow (e.g. the
// shunt restarted and its counter began at 0 again). Such a jump is not integrated.
static constexpr float SHUNT_AS_JUMP_MAX_A = 1000.0f;
static constexpr float SHUNT_AS_JUMP_MARGIN_AS = 10.0f;

// Energy counters (BMS-REQ-026, BMS-DEC-015). The amount comes from the IVT-S Wh counter (absolute,
// so lost frames lose no energy); the W frames (20 ms) only decide how the change of each Wh interval
// (100 ms) is split into discharged and charged energy.
// W frames further apart than this are not integrated into the split (W cyclic every 20 ms).
static constexpr uint32_t SHUNT_ENERGY_MAX_GAP_MS = 100U;
// A Wh change larger than this power over the time since the last Wh frame plus the margin cannot
// come from energy flow (e.g. the shunt restarted and its counter began at 0 again): not counted.
static constexpr float SHUNT_WH_JUMP_MAX_W = SHUNT_AS_JUMP_MAX_A * BMS_PACK_VOLTAGE_MAX_V;
static constexpr float SHUNT_WH_JUMP_MARGIN_WH = 10.0f;
// W frames integrated without any accepted Wh frame: after this many the W energy is counted
// directly (Wh channel missing or faulty) and the next Wh frame becomes a new reference.
static constexpr uint16_t SHUNT_WH_MISSING_W_FRAMES = 50U; // 1 s

namespace param
{
  extern float current;
  extern uint32_t current_valid_ms; // millis() of the last current frame without system error, 0 = none
  extern bool current_status_ok;    // last current frame had no status error
  extern float u_input_hvbox;
  extern float u_output_hvbox;
  extern float u3;
  extern float temp;
  extern float power;
  extern float as;
  extern uint32_t as_rebase_count; // incremented on every implausible As counter jump
  extern float wh;
  extern float current_avg;
  extern float current_dA_per_s;
  extern ShuntState state;
  extern ShuntDTC dtc;
}

// The measured current is valid while current frames without status error keep arriving
// (at most ISA_SHUNT_TIMEOUT old), independent of the shunt state: a shunt FAULT for overcurrent or
// temperature still delivers a live current (BMS-DEC-019, BUG-06).
inline bool shuntCurrentValid()
{
  return param::current_valid_ms != 0U && param::current_status_ok &&
         static_cast<uint32_t>(millis() - param::current_valid_ms) <= ISA_SHUNT_TIMEOUT;
}

// -----------------------------------------------------------------------------
//  Single-header IVT-S ISA shunt class
//  - Call initialise() in setup()
//  - Call DecodeCAN(msg) for each received CAN frame
//  - Use getters to read latest values
// -----------------------------------------------------------------------------
class Shunt_IVTS
{
public:
  // Basic state
  using STATE = ShuntState;
  using DTC = ShuntDTC;

  // Status nibble (DB1[7:4]) + counter (DB1[3:0]) from result frames
  struct StatusBits
  {
    bool ocs = false;                         // open circuit sense
    bool this_out_of_range_or_me_err = false; // this result out-of-range / meas error
    bool any_me_err = false;                  // any result has meas error
    bool system_err = false;                  // system error
    uint8_t counter = 0;                      // cyclic counter 0..15
  };

  enum class StatusChannel : uint8_t
  {
    I = 0,
    U1,
    U2,
    U3,
    T,
    W,
    As,
    Wh,
    COUNT
  };

  Shunt_IVTS() = default;

  // Call once at startup
  void initialise()
  {
    _state = STATE::INIT;
    _last_valid_ms = 0;
    _u1_received = false;
    _u1_status_valid = false;
    _last_u1_ms = 0;
    _first_current = true;
    _prev_ms = millis();
    _dtc = SHUNT_DTC_NONE;

    _cur_A = 0.0f;
    _u1_V = 0.0f;
    _u2_V = 0.0f;
    _u3_V = 0.0f;
    _temp_C = 0.0f;
    _power_W = 0.0f;
    _as_As = 0.0f;
    _wh_Wh = 0.0f;
    _as_offset_As = 0.0f;
    _wh_offset_Wh = 0.0f;
    _have_as_abs = false;
    _last_as_abs = 0.0f;
    _last_as_ms = 0;
    // The energy counters are not cleared here: they count from BMS start and are never reset.
    _have_w = false;
    _last_w_ms = 0;
    _have_wh_ref = false;

    _cur_avg_A = 0.0f;
    _cur_dA_per_s = 0.0f;
    _last_cur_A = 0.0f;

    _st_I = StatusBits{};
    _st_U1 = StatusBits{};
    _st_U2 = StatusBits{};
    _st_U3 = StatusBits{};
    _st_T = StatusBits{};
    _st_W = StatusBits{};
    _st_As = StatusBits{};
    _st_Wh = StatusBits{};
    for (uint8_t i = 0; i < static_cast<uint8_t>(StatusChannel::COUNT); ++i)
    {
      _status_fault_streak[i] = 0U;
    }

    param::current = 0.0f;
    param::current_valid_ms = 0;
    param::current_status_ok = false;
    param::u_input_hvbox = 0.0f;
    param::u_output_hvbox = 0.0f;
    param::u3 = 0.0f;
    param::temp = 0.0f;
    param::power = 0.0f;
    param::as = 0.0f;
    param::wh = 0.0f;
    param::current_avg = 0.0f;
    param::current_dA_per_s = 0.0f;
    param::state = _state;
    param::dtc = _dtc;

    Serial.println("IVT-S shunt initialised (CAN handled externally)");
  }

  // ---------------------------------------------------------------------------
  // Call this from your external CAN receive loop for every received message
  // ---------------------------------------------------------------------------
  void DecodeCAN(const CANMessage &m)
  {
    // Optional raw CAN frame logging (easy to comment out via SHUNT_CAN_DEBUG define).
#ifdef SHUNT_CAN_DEBUG
#if defined(SHUNT_CAN_PRINT)
    SHUNT_CAN_PRINT(m);
#else
    shuntPrintCanMessage_(m);
#endif
#endif

    // Constants: IVT-S default result CAN IDs (node address 0)
    static constexpr uint32_t ID_I = 0x521;
    static constexpr uint32_t ID_U1 = 0x522;
    static constexpr uint32_t ID_U2 = 0x523;
    static constexpr uint32_t ID_U3 = 0x524;
    static constexpr uint32_t ID_T = 0x525;
    static constexpr uint32_t ID_W = 0x526;
    static constexpr uint32_t ID_As = 0x527;
    static constexpr uint32_t ID_Wh = 0x528;

    // Only IVT-S result frames have DLC 6; ignore others quickly
    if (m.len < 6)
    {
      return;
    }

    const uint8_t b1 = m.data[1]; // DB1 = status + counter

    // Reference implementation treats bytes[5..2] as a 32-bit value.
    const int32_t raw = readS32_le(m.data);

    const uint32_t now = millis();

    switch (m.id)
    {
    case ID_I:
    { // Current [1 mA / LSB]
      _st_I = parseStatus_(b1);
      handleStatusFault_(_st_I, SHUNT_DTC_STATUS_I_ERROR, StatusChannel::I);
      param::current_status_ok = !hasStatusError_(_st_I);
      if (!_st_I.system_err)
      {
        // Flip IVT-S sign so discharge is negative and charge is positive.
        _cur_A = -raw / 1000.0f;
        param::current = _cur_A;
        param::current_valid_ms = (now == 0U) ? 1U : now;
        _last_valid_ms = now;
        if (_state == STATE::INIT)
        {
          _state = STATE::OPERATING;
          param::state = _state;
        }
        if (std::fabs(_cur_A) > BMS_MAX_DISCHARGE_PEAK_CURRENT)
        {
          setDtcFlag_(SHUNT_DTC_MAX_CURRENT_EXCEEDED);
          _state = STATE::FAULT;
          param::state = _state;
        }
        else
        {
          maybeRecoverFromFault_();
        }
        onCurrentUpdate_(now);
      }
    }
    break;

    case ID_U1:
    { // Voltage 1 [1 mV / LSB]
      _st_U1 = parseStatus_(b1);
      handleStatusFault_(_st_U1, SHUNT_DTC_STATUS_U1_ERROR, StatusChannel::U1);
      const float voltage = raw / 1000.0f;
      _u1_status_valid = !m.ext && !m.rtr && !_st_U1.ocs && !hasStatusError_(_st_U1) &&
                         voltage >= 0.0f && voltage <= BMS_PACK_VOLTAGE_MAX_V;
      if (_u1_status_valid)
      {
        _u1_V = voltage;
        _last_u1_ms = now;
        _u1_received = true;
        param::u_input_hvbox = _u1_V;
        maybeRecoverFromFault_();
      }
    }
    break;

    case ID_U2:
    { // Voltage 2 [1 mV / LSB]
      _st_U2 = parseStatus_(b1);
      handleStatusFault_(_st_U2, SHUNT_DTC_STATUS_U2_ERROR, StatusChannel::U2);
      if (!_st_U2.system_err)
      {
        _u2_V = raw / 1000.0f;
        param::u_output_hvbox = _u2_V;
        maybeRecoverFromFault_();
      }
    }
    break;

    case ID_U3:
    { // Voltage 3 [1 mV / LSB]
      _st_U3 = parseStatus_(b1);
      handleStatusFault_(_st_U3, SHUNT_DTC_STATUS_U3_ERROR, StatusChannel::U3);
      if (!_st_U3.system_err)
      {
        _u3_V = raw / 1000.0f;
        param::u3 = _u3_V;
        maybeRecoverFromFault_();
      }
    }
    break;

    case ID_T:
    { // Temperature [0.1 C / LSB]
      _st_T = parseStatus_(b1);
      handleStatusFault_(_st_T, SHUNT_DTC_STATUS_T_ERROR, StatusChannel::T);
      if (!_st_T.system_err)
      {
        _temp_C = raw / 10.0f;
        param::temp = _temp_C;
        if (_temp_C > ISA_SHUNT_MAX_TEMPERATURE)
        {
          setDtcFlag_(SHUNT_DTC_TEMPERATURE_TOO_HIGH);
          _state = STATE::FAULT;
          param::state = _state;
        }
        else
        {
          maybeRecoverFromFault_();
        }
      }
    }
    break;

    case ID_W:
    { // Power [1 W / LSB]
      _st_W = parseStatus_(b1);
      handleStatusFault_(_st_W, SHUNT_DTC_STATUS_W_ERROR, StatusChannel::W);
      if (!_st_W.system_err)
      {
        // Keep sign convention aligned with current decode.
        _power_W = -static_cast<float>(raw);
        param::power = _power_W;
        integrateEnergy_(now);
        maybeRecoverFromFault_();
      }
    }
    break;

    case ID_As:
    { // Charge [1 As / LSB]
      _st_As = parseStatus_(b1);
      handleStatusFault_(_st_As, SHUNT_DTC_STATUS_AS_ERROR, StatusChannel::As);
      if (!_st_As.system_err)
      {
        // IVT-S provides an absolute counter. Convert to a software-relative
        // counter so resetAs() can re-zero without requiring a hardware reset.
        const float as_abs = -static_cast<float>(raw);
        if (_have_as_abs)
        {
          const float dt_s = static_cast<float>(now - _last_as_ms) / 1000.0f;
          const float max_change = SHUNT_AS_JUMP_MAX_A * dt_s + SHUNT_AS_JUMP_MARGIN_AS;
          if (std::fabs(as_abs - _last_as_abs) > max_change)
          {
            // Counter discontinuity (shunt restart): continue the software counter from its
            // last value instead of taking over the jump.
            _as_offset_As = as_abs - _as_As;
            param::as_rebase_count++;
          }
        }
        else
        {
          // First counter value after the BMS start is the zero point: the persistent data were
          // stored with q = 0, and the shunt may have kept counting during a BMS-only reset
          // (BUG-37). Charge counted between the last store and the reset is not recovered.
          _as_offset_As = as_abs - _as_As;
        }
        _have_as_abs = true;
        _last_as_abs = as_abs;
        _last_as_ms = now;
        _as_As = as_abs - _as_offset_As;
        param::as = _as_As;
        maybeRecoverFromFault_();
      }
    }
    break;

    case ID_Wh:
    { // Energy [1 Wh / LSB]
      _st_Wh = parseStatus_(b1);
      handleStatusFault_(_st_Wh, SHUNT_DTC_STATUS_WH_ERROR, StatusChannel::Wh);
      if (!_st_Wh.system_err)
      {
        // IVT-S provides an absolute counter. Convert to software-relative form.
        const float wh_abs = -static_cast<float>(raw);
        _wh_Wh = wh_abs - _wh_offset_Wh;
        param::wh = _wh_Wh;
        countEnergy_(raw, now);
        maybeRecoverFromFault_();
      }
    }
    break;

    default:
      // Ignore non-IVT-S messages
      break;
    }
  }

  // ---------------------------------------------------------------------------
  // Getters
  // ---------------------------------------------------------------------------
  STATE state() const { return _state; }
  DTC dtc() const { return _dtc; }

  // Main measured values
  float current_A() const { return _cur_A; }
  float u1_V() const { return _u1_V; }
  bool u1_valid() const
  {
    return _u1_received && _u1_status_valid &&
           static_cast<uint32_t>(millis() - _last_u1_ms) <= ISA_SHUNT_U1_TIMEOUT_MS;
  }
  float u2_V() const { return _u2_V; }
  float u3_V() const { return _u3_V; }
  float temp_C() const { return _temp_C; }
  float power_W() const { return _power_W; }
  float as_As() const { return _as_As; } // current counter from IVT-S
  float wh_Wh() const { return _wh_Wh; } // energy counter from IVT-S
  // Energy since BMS start from the W frames, never reset (BMS-REQ-026). Discharged: energy taken
  // from the battery; charged: energy put into it (charger and regen).
  double energy_discharged_Wh() const { return _e_discharged_Wh; }
  double energy_charged_Wh() const { return _e_charged_Wh; }
  // Wh counter changes not counted because they were implausible (shunt restart)
  uint32_t energy_wh_rebase_count() const { return _wh_rebase_count; }

  // Filtered current + derivative (your convenience values)
  float current_avg_A() const { return _cur_avg_A; }
  float current_dA_per_s() const { return _cur_dA_per_s; }
  float last_current_A() const { return _last_cur_A; }

  // Status per channel
  StatusBits status_I() const { return _st_I; }
  StatusBits status_U1() const { return _st_U1; }
  StatusBits status_U2() const { return _st_U2; }
  StatusBits status_U3() const { return _st_U3; }
  StatusBits status_T() const { return _st_T; }
  StatusBits status_W() const { return _st_W; }
  StatusBits status_As() const { return _st_As; }
  StatusBits status_Wh() const { return _st_Wh; }

  // Optionally call this from your main loop to implement a timeout fault.
  // If now - last_valid_ms > timeout_ms and state == OPERATING => FAULT.
  void checkTimeout(uint32_t timeout_ms)
  {
    if (_state == STATE::OPERATING && timeout_ms > 0)
    {
      uint32_t now = millis();
      if ((_last_valid_ms > 0) && (now - _last_valid_ms > timeout_ms))
      {
        setDtcFlag_(SHUNT_DTC_TIMED_OUT);
        _state = STATE::FAULT;
        param::state = _state;
      }
    }
  }

  void setDtcFlag(ShuntDTC flag)
  {
    setDtcFlag_(flag);
  }

  void resetAs()
  {
    _as_offset_As += _as_As;
    _as_As = 0.0f;
    param::as = 0.0f;
  }

  void resetWh()
  {
    _wh_offset_Wh += _wh_Wh;
    _wh_Wh = 0.0f;
    param::wh = 0.0f;
  }

  // configure_shunt() blocks and discards result frames: restart the frame timeout afterwards so
  // the gap is not taken as a shunt failure (BUG-14).
  void restartTimeout()
  {
    if (_last_valid_ms > 0)
    {
      _last_valid_ms = millis();
    }
  }

  bool configure_shunt()
  {
    Serial.println("IVT-S shunt config: start");
    // ---------------- IVT-S defaults / protocol IDs ----------------
    static constexpr uint32_t IVT_CMD_ID = 0x411;  // IVT_Msg_Command (default)
    static constexpr uint32_t IVT_RESP_ID = 0x511; // IVT_Msg_Response (default)

    // Command mux bytes (DB0)
    static constexpr uint8_t CMD_STORE = 0x32;        // STORE
    static constexpr uint8_t CMD_SET_MODE = 0x34;     // SET_MODE
    static constexpr uint8_t CMD_SET_CFG_BASE = 0x20; // Set Config Result: 0x2n (n=0..7)

    // Response mux bytes (DB0) - used for stricter ACK matching
    static constexpr uint8_t RESP_STORE = 0xB2;    // response to STORE
    static constexpr uint8_t RESP_SET_MODE = 0xB4; // response to SET_MODE
    // Set Config Result responses are 0xA0..0xA7 (one per result index)
    static constexpr uint8_t RESP_SET_CFG_BASE = 0xA0;

    // Set Config Result DB1 encoding
    static constexpr uint8_t MODE_CYCLIC = 0x02;                // low nibble
    static constexpr uint8_t FLAG_LITTLE_ENDIAN_RESULTS = 0x40; // bit6: affects RESULT PAYLOAD (DB2..DB5 of result frames)

    // ---------------- Helpers ----------------

    // Big Endian encoder for command/config fields.
    // IVT-S rule: command/config fields are Big Endian unless explicitly stated otherwise.
    auto put_u16_be_cmd = [](uint8_t &hi, uint8_t &lo, uint16_t value)
    {
      hi = static_cast<uint8_t>((value >> 8) & 0xFF); // MSB first
      lo = static_cast<uint8_t>(value & 0xFF);        // LSB second
    };

    // Send a command and (optionally) wait for a matching response.
    // - Enforces >=2ms gap between consecutive commands (delay(2)).
    // - Can optionally verify the response muxbyte (DB0) to ensure it's the ACK for *this* command.
    auto send_cmd = [&](const uint8_t data[8],
                        bool wait_resp,
                        uint32_t timeout_ms,
                        uint8_t expected_resp_mux /* 0xFF = don't care */) -> bool
    {
      CANMessage tx;
      tx.id = IVT_CMD_ID;
      tx.len = 8;
      for (uint8_t i = 0; i < 8; ++i)
        tx.data[i] = data[i];

      if (!ACAN_T4::ISA_SHUNT_CAN.tryToSend(tx))
      {
        return false;
      }

      if (wait_resp)
      {
        const uint32_t start = millis();
        CANMessage rx;

        while ((millis() - start) < timeout_ms)
        {
          if (ACAN_T4::ISA_SHUNT_CAN.receive(rx))
          {
            if (rx.id != IVT_RESP_ID || rx.len < 1)
            {
              continue;
            }

            // If you want strict pairing, check DB0 muxbyte.
            if (expected_resp_mux != 0xFF)
            {
              if (rx.data[0] != expected_resp_mux)
              {
                continue; // response is for some other request/result; ignore
              }
            }

            // Got the expected response (or any response if expected_resp_mux == 0xFF).
            break;
          }
        }

        if ((millis() - start) >= timeout_ms)
        {
          return false;
        }
      }

      // Protocol requirement: consecutive commands not faster than 2ms
      delay(2);
      return true;
    };

    // SET_MODE:
    // DB0 = 0x34
    // DB1 = actual mode (0=STOP, 1=RUN)
    // DB2 = startup mode (0=STOP, 1=RUN)  (persisted only after STORE)
    auto set_mode = [&](uint8_t actual_mode, uint8_t startup_mode) -> bool
    {
      uint8_t data[8] = {0}; // unused bytes must be 0x00
      data[0] = CMD_SET_MODE;
      data[1] = actual_mode;
      data[2] = startup_mode;
      return send_cmd(data, true, 600, RESP_SET_MODE);
    };

    // Set Config Result for a specific result index:
    // DB0 = 0x2n
    // DB1 = flags + mode (cyclic)
    // DB2..DB3 = interval in ms (COMMAND FIELD => BIG ENDIAN)
    auto set_config_result = [&](uint8_t result_index, uint16_t interval_ms) -> bool
    {
      uint8_t data[8] = {0};
      data[0] = static_cast<uint8_t>(CMD_SET_CFG_BASE + (result_index & 0x0F));

      // NOTE:
      // - MODE_CYCLIC configures cyclic transmission for that result message.
      // - FLAG_LITTLE_ENDIAN_RESULTS affects only the RESULT PAYLOAD byte order (DB2..DB5) of result frames,
      //   not the command/config encoding.
      data[1] = static_cast<uint8_t>(FLAG_LITTLE_ENDIAN_RESULTS | MODE_CYCLIC);

      // Measurement interval is a command/config field => BIG ENDIAN
      put_u16_be_cmd(data[2], data[3], interval_ms);

      // Expect response mux 0xA0..0xA7 for result index 0..7
      const uint8_t expected = static_cast<uint8_t>(RESP_SET_CFG_BASE + (result_index & 0x0F));
      return send_cmd(data, true, 600, expected);
    };

    // STORE:
    // DB0 = 0x32, rest 0. Only allowed in STOP mode.
    // Can take up to ~1000ms; no other commands allowed during store.
    auto store_to_eeprom = [&]() -> bool
    {
      uint8_t data[8] = {0};
      data[0] = CMD_STORE;
      return send_cmd(data, true, 1500, RESP_STORE);
    };

    // ---------------- Configuration sequence ----------------
    // 1) Force STOP before configuring (config allowed only in STOP mode),
    //    BUT set STARTUP to RUN so STORE will persist RUN-on-boot.
    Serial.println("IVT-S shunt config: step 1/4 STOP mode (startup=RUN)");
    if (!set_mode(/*actual*/ 0x00, /*startup*/ 0x01))
    { // <- CHANGED (startup 0x01)
      Serial.println("IVT-S shunt config: step 1/4 FAILED");
      return false;
    }
    Serial.println("IVT-S shunt config: step 1/4 OK");

    // 2) Configure all 8 result messages to cyclic with datasheet default intervals:
    // idx: 0=I,1=U1,2=U2,3=U3,4=T,5=W,6=As,7=Wh
    struct Item
    {
      uint8_t idx;
      uint16_t ms;
    };
    constexpr Item items[] = {
        {0, 10},  // I
        {1, 20},  // U1
        {2, 20},  // U2
        {3, 20},  // U3
        {4, 100}, // T
        {5, 20},  // W
        {6, 100}, // As
        {7, 100}, // Wh
    };

    Serial.println("IVT-S shunt config: step 2/4 set cyclic results");
    for (const auto &it : items)
    {
      Serial.print("IVT-S shunt config: result idx ");
      Serial.print(it.idx);
      Serial.print(" interval ");
      Serial.print(it.ms);
      Serial.println(" ms");
      if (!set_config_result(it.idx, it.ms))
      {
        Serial.print("IVT-S shunt config: step 2/4 FAILED at idx ");
        Serial.println(it.idx);
        return false;
      }
    }
    Serial.println("IVT-S shunt config: step 2/4 OK");

    // 3) Persist configuration + startup mode to EEPROM.
    //    STORE is only allowed in STOP mode, and now it will store startup=RUN.
    Serial.println("IVT-S shunt config: step 3/4 store to EEPROM");
    if (!store_to_eeprom())
    {
      Serial.println("IVT-S shunt config: step 3/4 FAILED");
      return false;
    }
    Serial.println("IVT-S shunt config: step 3/4 OK");

    // 4) Switch to RUN (startup already persisted as RUN).
    Serial.println("IVT-S shunt config: step 4/4 RUN mode");
    if (!set_mode(/*actual*/ 0x01, /*startup*/ 0x01))
    {
      Serial.println("IVT-S shunt config: step 4/4 FAILED");
      return false;
    }
    Serial.println("IVT-S shunt config: step 4/4 OK");

    Serial.println("IVT-S shunt config: complete");
    return true;
  }

private:
  // Read 32-bit signed value from data[2..5] in Little-Endian
  static int32_t readS32_le(const uint8_t *d)
  {
    return static_cast<int32_t>(
        (static_cast<uint32_t>(d[5]) << 24) |
        (static_cast<uint32_t>(d[4]) << 16) |
        (static_cast<uint32_t>(d[3]) << 8) |
        (static_cast<uint32_t>(d[2])));
  }

  // Parse DB1 into status bits
  static StatusBits parseStatus_(uint8_t b1)
  {
    StatusBits s;
    s.counter = static_cast<uint8_t>(b1 & 0x0F);
    uint8_t hi = static_cast<uint8_t>(b1 >> 4);
    s.ocs = (hi & 0x01) != 0;
    s.this_out_of_range_or_me_err = (hi & 0x02) != 0;
    s.any_me_err = (hi & 0x04) != 0;
    s.system_err = (hi & 0x08) != 0;
    return s;
  }

  // Called for every accepted W frame: rectangle rule with the new power over the time since the
  // previous accepted W frame, kept per Wh interval for the split. Power is positive for charge
  // (BMS-DEC-003).
  void integrateEnergy_(uint32_t now_ms)
  {
    if (_have_w)
    {
      const uint32_t dt_ms = now_ms - _last_w_ms;
      if (dt_ms <= SHUNT_ENERGY_MAX_GAP_MS)
      {
        const double e_Wh = static_cast<double>(_power_W) * static_cast<double>(dt_ms) / 3.6e6;
        if (e_Wh > 0.0)
          _w_charged_iv_Wh += e_Wh;
        else
          _w_discharged_iv_Wh -= e_Wh;
        if (_w_iv_frames < 0xFFFFU)
          _w_iv_frames++;
      }
    }
    _have_w = true;
    _last_w_ms = now_ms;

    // No usable Wh frames: count the W energy itself; the next Wh frame is a new reference.
    if (_w_iv_frames >= SHUNT_WH_MISSING_W_FRAMES)
    {
      flushWEnergy_();
      _have_wh_ref = false;
    }
  }

  void flushWEnergy_()
  {
    _e_charged_Wh += _w_charged_iv_Wh;
    _e_discharged_Wh += _w_discharged_iv_Wh;
    _w_charged_iv_Wh = 0.0;
    _w_discharged_iv_Wh = 0.0;
    _w_iv_frames = 0;
  }

  // Called for every accepted Wh frame with the raw IVT-S counter (signed 32 bit, 1 Wh, discharge
  // positive). The change is taken modulo 2^32, so the counter passing +-2^31 is a normal change.
  void countEnergy_(int32_t raw_wh, uint32_t now_ms)
  {
    if (!_have_wh_ref)
    {
      // W energy before the reference is not part of any Wh change: count it from W.
      flushWEnergy_();
      _have_wh_ref = true;
      _wh_ref_raw = raw_wh;
      _wh_ref_ms = now_ms;
      return;
    }

    const int32_t delta_raw =
        static_cast<int32_t>(static_cast<uint32_t>(raw_wh) - static_cast<uint32_t>(_wh_ref_raw));
    const double d_Wh = -static_cast<double>(delta_raw); // charge positive
    const double dt_s = static_cast<double>(now_ms - _wh_ref_ms) / 1000.0;
    const double max_Wh = static_cast<double>(SHUNT_WH_JUMP_MAX_W) * dt_s / 3600.0 +
                          static_cast<double>(SHUNT_WH_JUMP_MARGIN_WH);
    _wh_ref_raw = raw_wh;
    _wh_ref_ms = now_ms;

    if (std::fabs(d_Wh) > max_Wh)
    {
      // Counter discontinuity (shunt restart): keep only what the W frames saw.
      _wh_rebase_count++;
      flushWEnergy_();
      return;
    }

    // Split the change in the ratio the W frames saw in this interval. One direction only: all of
    // it goes to that counter. Both parts stay >= 0 and their difference equals the change.
    const double w_in = _w_charged_iv_Wh;
    const double w_out = _w_discharged_iv_Wh;
    const double sum = w_in + w_out;
    double add_in = 0.0;
    double add_out = 0.0;
    if (sum <= 0.0)
    {
      if (d_Wh > 0.0)
        add_in = d_Wh;
      else
        add_out = -d_Wh;
    }
    else
    {
      const double e = d_Wh - (w_in - w_out);
      add_in = w_in * (1.0 + e / sum);
      add_out = w_out * (1.0 - e / sum);
      if (add_in < 0.0)
      {
        add_in = 0.0;
        add_out = -d_Wh;
      }
      else if (add_out < 0.0)
      {
        add_out = 0.0;
        add_in = d_Wh;
      }
    }
    _e_charged_Wh += add_in;
    _e_discharged_Wh += add_out;
    _w_charged_iv_Wh = 0.0;
    _w_discharged_iv_Wh = 0.0;
    _w_iv_frames = 0;
  }

  // Called whenever we get a new current value
  void onCurrentUpdate_(uint32_t now_ms)
  {
    uint32_t dt_ms = now_ms - _prev_ms;
    _prev_ms = now_ms;

    if (_first_current)
    {
      _first_current = false;
      _last_cur_A = _cur_A;
      _cur_avg_A = _cur_A;
      _cur_dA_per_s = 0.0f;
      param::current_avg = _cur_avg_A;
      param::current_dA_per_s = _cur_dA_per_s;
      return;
    }

    // Avoid divide-by-zero; treat extremely small dt as 1ms
    if (dt_ms == 0)
      dt_ms = 1;

    const float dt_s = dt_ms / 1000.0f;

    // Exponential moving average with ~1s time constant
    float alpha = dt_s / 1.0f;
    if (alpha > 1.0f)
      alpha = 1.0f;
    _cur_avg_A = alpha * _cur_A + (1.0f - alpha) * _last_cur_A;

    // Derivative (A/s)
    _cur_dA_per_s = (_cur_A - _last_cur_A) / dt_s;

    _last_cur_A = _cur_A;
    param::current_avg = _cur_avg_A;
    param::current_dA_per_s = _cur_dA_per_s;
  }

  void setDtcFlag_(ShuntDTC flag)
  {
    _dtc = static_cast<ShuntDTC>(_dtc | flag);
    param::dtc = _dtc;
  }

  static bool hasStatusError_(const StatusBits &status)
  {
    return status.this_out_of_range_or_me_err ||
           status.any_me_err ||
           status.system_err;
  }

  bool recoveryConditionsMet_() const
  {
    const bool current_ok = std::fabs(_cur_A) <= BMS_MAX_DISCHARGE_PEAK_CURRENT;
    const bool temperature_ok = _temp_C <= ISA_SHUNT_MAX_TEMPERATURE;
    const bool status_ok = !hasStatusError_(_st_I) &&
                           !hasStatusError_(_st_U1) &&
                           !hasStatusError_(_st_U2) &&
                           !hasStatusError_(_st_U3) &&
                           !hasStatusError_(_st_T) &&
                           !hasStatusError_(_st_W) &&
                           !hasStatusError_(_st_As) &&
                           !hasStatusError_(_st_Wh);
    const bool has_live_data = _last_valid_ms > 0;
    return current_ok && temperature_ok && status_ok && has_live_data;
  }

  void maybeRecoverFromFault_()
  {
    if (_state == STATE::FAULT && recoveryConditionsMet_())
    {
      _state = STATE::OPERATING;
      _dtc = SHUNT_DTC_NONE;
      param::state = _state;
      param::dtc = _dtc;
    }
  }

  void handleStatusFault_(const StatusBits &status, ShuntDTC flag, StatusChannel channel)
  {
    const uint8_t idx = static_cast<uint8_t>(channel);
    if (idx >= static_cast<uint8_t>(StatusChannel::COUNT))
    {
      return;
    }

    if (hasStatusError_(status))
    {
      if (_status_fault_streak[idx] < 0xFFU)
      {
        _status_fault_streak[idx]++;
      }

      if (_status_fault_streak[idx] >= SHUNT_STATUS_CONSECUTIVE_FAULT_LIMIT)
      {
        setDtcFlag_(flag);
        _state = STATE::FAULT;
        param::state = _state;
      }
    }
    else
    {
      // Healing path: any valid frame for this message clears its streak.
      _status_fault_streak[idx] = 0U;
    }
  }

  // Local CAN print helper used when no external print hook is provided.
  static void shuntPrintCanMessage_(const CANMessage &m)
  {
    Serial.print("CAN 0x");
    Serial.print(m.id, HEX);
    Serial.print(" [");
    Serial.print(m.len);
    Serial.print("] ");
    for (uint8_t i = 0; i < m.len; ++i)
    {
      if (i > 0)
        Serial.print(' ');
      if (m.data[i] < 0x10)
        Serial.print('0');
      Serial.print(m.data[i], HEX);
    }
    Serial.println();
  }

private:
  // State
  STATE _state = STATE::INIT;
  uint32_t _last_valid_ms = 0;
  uint32_t _last_u1_ms = 0;
  bool _u1_received = false;
  bool _u1_status_valid = false;
  ShuntDTC _dtc = SHUNT_DTC_NONE;

  // Measurements (latest)
  float _cur_A = 0.0f;
  float _u1_V = 0.0f;
  float _u2_V = 0.0f;
  float _u3_V = 0.0f;
  float _temp_C = 0.0f;
  float _power_W = 0.0f;
  float _as_As = 0.0f;
  float _wh_Wh = 0.0f;
  float _as_offset_As = 0.0f;
  float _wh_offset_Wh = 0.0f;
  bool _have_as_abs = false;   // As counter plausibility (shunt restart detection)
  float _last_as_abs = 0.0f;
  uint32_t _last_as_ms = 0;
  double _e_discharged_Wh = 0.0; // energy counters since BMS start (BMS-REQ-026)
  double _e_charged_Wh = 0.0;
  bool _have_w = false;
  uint32_t _last_w_ms = 0;
  double _w_discharged_iv_Wh = 0.0; // W energy in the current Wh interval (split only)
  double _w_charged_iv_Wh = 0.0;
  uint16_t _w_iv_frames = 0;
  bool _have_wh_ref = false;
  int32_t _wh_ref_raw = 0;
  uint32_t _wh_ref_ms = 0;
  uint32_t _wh_rebase_count = 0;

  // Filtered / derived values
  float _cur_avg_A = 0.0f;
  float _cur_dA_per_s = 0.0f;
  float _last_cur_A = 0.0f;
  uint32_t _prev_ms = 0;
  bool _first_current = true;

  // Last status of each result channel
  StatusBits _st_I;
  StatusBits _st_U1;
  StatusBits _st_U2;
  StatusBits _st_U3;
  StatusBits _st_T;
  StatusBits _st_W;
  StatusBits _st_As;
  StatusBits _st_Wh;
  uint8_t _status_fault_streak[static_cast<uint8_t>(StatusChannel::COUNT)] = {0};
};

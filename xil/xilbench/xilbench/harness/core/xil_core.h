// xilbench host harness - generic core shared by all stubs.
//
// The firmware under test is compiled unchanged for the PC. Stubs for the
// Arduino core and peripheral libraries call into this core, which owns the
// virtual clock, CAN queues, GPIO levels, serial buffers and EEPROM image.
// Python drives the core through the C ABI in xil_abi.h.
#pragma once

#include <cstddef>
#include <cstdint>

namespace xil
{
constexpr int kMaxBus = 8;
constexpr int kMaxPins = 128;
constexpr int kMaxSerial = 4;
constexpr size_t kEepromSize = 4284; // Teensy 4.1 emulated EEPROM size

struct Frame
{
    uint32_t id = 0;
    uint8_t ext = 0;
    uint8_t rtr = 0;
    uint8_t len = 0;
    uint8_t fd = 0;
    uint8_t data[64] = {0};
    uint64_t t_us = 0;
};

// ---- time ----
uint64_t now_us();
// Advance virtual time; invokes the yield callback once per elapsed millisecond
// so the Python models can keep running while firmware code blocks.
void advance_us(uint64_t us);
// Called from millis()/micros(). Detects busy-wait loops inside one loop() pass
// and advances time so they terminate.
void spin_tick();

// ---- CAN ----
void can_configure(int bus, uint32_t bitrate, uint32_t rx_size, uint32_t tx_size);
uint32_t can_begin_error(int bus);
bool can_rx_pop(int bus, Frame &f);
bool can_tx_push(int bus, const Frame &f); // false when the TX buffer is full
uint32_t can_tx_pending(int bus);

// ---- GPIO ----
enum PinMode
{
    PIN_UNSET = -1,
    PIN_INPUT = 0,
    PIN_OUTPUT = 1,
    PIN_INPUT_PULLUP = 2,
    PIN_INPUT_PULLDOWN = 3,
};
void pin_mode(int pin, int mode);
void pin_write(int pin, int level);
int pin_read(int pin);
int analog_read(int pin);
void analog_write(int pin, int value);

// ---- serial ----
void serial_out(int port, const char *s, size_t n);
int serial_in_available(int port);
int serial_in_peek(int port);
int serial_in_read(int port);

// ---- EEPROM ----
uint8_t *eeprom();
size_t eeprom_size();
} // namespace xil

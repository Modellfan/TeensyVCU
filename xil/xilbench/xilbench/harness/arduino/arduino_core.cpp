// xilbench host stub of the Arduino core - implementation.
#include "Arduino.h"
#include "../core/xil_core.h"

#include <random>

XilSerial Serial(0);
XilSerial SerialUSB1(1);
XilSerial SerialUSB2(2);
XilSerial Serial1(3);

uint32_t millis()
{
    xil::spin_tick();
    return static_cast<uint32_t>(xil::now_us() / 1000u);
}

uint32_t micros()
{
    xil::spin_tick();
    return static_cast<uint32_t>(xil::now_us());
}

void delay(uint32_t ms) { xil::advance_us(static_cast<uint64_t>(ms) * 1000u); }
void delayMicroseconds(uint32_t us) { xil::advance_us(us); }
void yield() {}

void pinMode(uint8_t pin, uint8_t mode) { xil::pin_mode(pin, mode); }
void digitalWrite(uint8_t pin, uint8_t level) { xil::pin_write(pin, level); }
int digitalRead(uint8_t pin) { return xil::pin_read(pin); }
int analogRead(uint8_t pin) { return xil::analog_read(pin); }
void analogWrite(uint8_t pin, int value) { xil::analog_write(pin, value); }

static std::mt19937 &rng()
{
    static std::mt19937 r(12345); // deterministic for reproducible runs
    return r;
}
long random(long max) { return max > 0 ? static_cast<long>(rng()() % static_cast<unsigned long>(max)) : 0; }
long random(long min, long max) { return max > min ? min + random(max - min) : min; }

int XilSerial::available() { return xil::serial_in_available(port_); }
int XilSerial::peek() { return xil::serial_in_peek(port_); }
int XilSerial::read() { return xil::serial_in_read(port_); }

size_t XilSerial::write(uint8_t c)
{
    const char ch = static_cast<char>(c);
    xil::serial_out(port_, &ch, 1);
    return 1;
}

size_t XilSerial::write(const uint8_t *buf, size_t n)
{
    xil::serial_out(port_, reinterpret_cast<const char *>(buf), n);
    return n;
}

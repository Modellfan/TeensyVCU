// xilbench host stub of the Arduino core (subset used by typical ECU firmware).
// Time, GPIO and Serial are backed by the xilbench core (xil_core.h).
#pragma once

#include <cctype>
#include <cmath>
#include <cstdarg>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "WString.h"

typedef uint8_t byte;
typedef bool boolean;
typedef uint8_t u_int8_t;
typedef uint16_t u_int16_t;
typedef uint32_t u_int32_t;
typedef uint64_t u_int64_t;

#define HIGH 1
#define LOW 0
#define INPUT 0
#define OUTPUT 1
#define INPUT_PULLUP 2
#define INPUT_PULLDOWN 3
#define LED_BUILTIN 13

#define DEC 10
#define HEX 16
#define OCT 8
#define BIN 2

#define PROGMEM
#define F(x) (x)
#define PSTR(x) (x)
#define memcpy_P memcpy
#define pgm_read_byte(addr) (*(const uint8_t *)(addr))
#define pgm_read_word(addr) (*(const uint16_t *)(addr))
#define pgm_read_float(addr) (*(const float *)(addr))

#ifndef lowByte
#define lowByte(w) ((uint8_t)((w) & 0xff))
#define highByte(w) ((uint8_t)((w) >> 8))
#endif
#define bitRead(value, bit) (((value) >> (bit)) & 0x01)
#define bitSet(value, bit) ((value) |= (1UL << (bit)))
#define bitClear(value, bit) ((value) &= ~(1UL << (bit)))
#define bit(b) (1UL << (b))

template <typename T, typename L, typename H>
inline T constrain(T x, L lo, H hi) { return x < lo ? lo : (x > hi ? hi : x); }

uint32_t millis();
uint32_t micros();
void delay(uint32_t ms);
void delayMicroseconds(uint32_t us);
void yield();
void pinMode(uint8_t pin, uint8_t mode);
void digitalWrite(uint8_t pin, uint8_t level);
int digitalRead(uint8_t pin);
int analogRead(uint8_t pin);
void analogWrite(uint8_t pin, int value);
inline void noInterrupts() {}
inline void interrupts() {}
long random(long max);
long random(long min, long max);
inline long map(long x, long in_min, long in_max, long out_min, long out_max)
{
    return (x - in_min) * (out_max - out_min) / (in_max - in_min) + out_min;
}

// ---------------------------------------------------------------------------
// Print / Printable
// ---------------------------------------------------------------------------
class Print;

class Printable
{
public:
    virtual ~Printable() = default;
    virtual size_t printTo(Print &p) const = 0;
};

class Print
{
public:
    virtual ~Print() = default;
    virtual size_t write(uint8_t c) = 0;
    virtual size_t write(const uint8_t *buf, size_t n)
    {
        for (size_t i = 0; i < n; ++i)
            write(buf[i]);
        return n;
    }
    size_t write(const char *s) { return s ? write(reinterpret_cast<const uint8_t *>(s), strlen(s)) : 0; }

    size_t print(const char *s) { return write(s); }
    size_t print(char c) { return write(static_cast<uint8_t>(c)); }
    size_t print(const String &s) { return write(s.c_str()); }
    size_t print(unsigned char v, int base = DEC) { return printNumber(static_cast<unsigned long long>(v), base); }
    size_t print(int v, int base = DEC) { return printSigned(v, base); }
    size_t print(unsigned int v, int base = DEC) { return printNumber(v, base); }
    size_t print(long v, int base = DEC) { return printSigned(v, base); }
    size_t print(unsigned long v, int base = DEC) { return printNumber(v, base); }
    size_t print(long long v, int base = DEC) { return printSigned(v, base); }
    size_t print(unsigned long long v, int base = DEC) { return printNumber(v, base); }
    size_t print(double v, int digits = 2)
    {
        char buf[64];
        snprintf(buf, sizeof(buf), "%.*f", digits, v);
        return write(buf);
    }
    size_t print(const Printable &p) { return p.printTo(*this); }

    size_t println() { return write("\r\n"); }
    template <typename T>
    size_t println(const T &v)
    {
        size_t n = print(v);
        return n + println();
    }
    template <typename T>
    size_t println(const T &v, int fmt)
    {
        size_t n = print(v, fmt);
        return n + println();
    }

    int printf(const char *fmt, ...)
    {
        char buf[1024];
        va_list args;
        va_start(args, fmt);
        int n = vsnprintf(buf, sizeof(buf), fmt, args);
        va_end(args);
        write(buf);
        return n;
    }

private:
    size_t printNumber(unsigned long long v, int base)
    {
        char buf[72];
        if (base == HEX)
            snprintf(buf, sizeof(buf), "%llX", v);
        else if (base == OCT)
            snprintf(buf, sizeof(buf), "%llo", v);
        else if (base == BIN)
        {
            int i = 70;
            buf[71] = '\0';
            do
            {
                buf[i--] = static_cast<char>('0' + (v & 1));
                v >>= 1;
            } while (v && i >= 0);
            return write(&buf[i + 1]);
        }
        else
            snprintf(buf, sizeof(buf), "%llu", v);
        return write(buf);
    }
    size_t printSigned(long long v, int base)
    {
        if (base == DEC && v < 0)
        {
            size_t n = write("-");
            return n + printNumber(static_cast<unsigned long long>(-v), base);
        }
        return printNumber(static_cast<unsigned long long>(v), base);
    }
};

// ---------------------------------------------------------------------------
// Serial ports
// ---------------------------------------------------------------------------
class XilSerial : public Print
{
public:
    explicit XilSerial(int port) : port_(port) {}
    void begin(unsigned long) {}
    void end() {}
    int available();
    int peek();
    int read();
    void flush() {}
    explicit operator bool() const { return true; }
    size_t write(uint8_t c) override;
    size_t write(const uint8_t *buf, size_t n) override;
    using Print::write;

private:
    int port_;
};

extern XilSerial Serial;
extern XilSerial SerialUSB1;
extern XilSerial SerialUSB2;
extern XilSerial Serial1;

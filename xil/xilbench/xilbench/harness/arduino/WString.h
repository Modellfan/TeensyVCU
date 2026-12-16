// xilbench host stub of the Arduino String class (subset).
#pragma once

#include <cstdio>
#include <cstdlib>
#include <string>

class String
{
public:
    String() = default;
    String(const char *s) : s_(s ? s : "") {}
    String(const std::string &s) : s_(s) {}
    explicit String(char c) : s_(1, c) {}
    explicit String(int v, int base = 10) : s_(fmt_int(v, base)) {}
    explicit String(unsigned int v, int base = 10) : s_(fmt_uint(v, base)) {}
    explicit String(long v, int base = 10) : s_(fmt_int(v, base)) {}
    explicit String(unsigned long v, int base = 10) : s_(fmt_uint(v, base)) {}
    explicit String(float v, int digits = 2) : s_(fmt_float(v, digits)) {}
    explicit String(double v, int digits = 2) : s_(fmt_float(v, digits)) {}

    unsigned int length() const { return static_cast<unsigned int>(s_.size()); }
    const char *c_str() const { return s_.c_str(); }
    void remove(unsigned int index)
    {
        if (index < s_.size())
            s_.erase(index);
    }
    void remove(unsigned int index, unsigned int count)
    {
        if (index < s_.size())
            s_.erase(index, count);
    }
    int indexOf(char c) const
    {
        auto p = s_.find(c);
        return p == std::string::npos ? -1 : static_cast<int>(p);
    }
    String substring(unsigned int from) const { return String(from < s_.size() ? s_.substr(from) : std::string()); }
    String substring(unsigned int from, unsigned int to) const
    {
        if (from >= s_.size() || to <= from)
            return String();
        return String(s_.substr(from, to - from));
    }
    long toInt() const { return std::strtol(s_.c_str(), nullptr, 10); }
    float toFloat() const { return std::strtof(s_.c_str(), nullptr); }
    void trim()
    {
        const char *ws = " \t\r\n";
        s_.erase(0, s_.find_first_not_of(ws));
        auto e = s_.find_last_not_of(ws);
        s_.erase(e == std::string::npos ? 0 : e + 1);
    }
    char operator[](unsigned int i) const { return i < s_.size() ? s_[i] : '\0'; }

    String &operator+=(const String &o)
    {
        s_ += o.s_;
        return *this;
    }
    String &operator+=(const char *o)
    {
        s_ += (o ? o : "");
        return *this;
    }
    String &operator+=(char c)
    {
        s_ += c;
        return *this;
    }
    bool operator==(const String &o) const { return s_ == o.s_; }
    bool operator==(const char *o) const { return s_ == (o ? o : ""); }
    bool operator!=(const String &o) const { return s_ != o.s_; }
    friend String operator+(const String &a, const String &b) { return String(a.s_ + b.s_); }
    friend String operator+(const String &a, const char *b) { return String(a.s_ + (b ? b : "")); }
    friend String operator+(const char *a, const String &b) { return String(std::string(a ? a : "") + b.s_); }

private:
    static std::string fmt_int(long v, int base)
    {
        char b[40];
        if (base == 16)
            std::snprintf(b, sizeof(b), "%lX", v);
        else
            std::snprintf(b, sizeof(b), "%ld", v);
        return b;
    }
    static std::string fmt_uint(unsigned long v, int base)
    {
        char b[40];
        if (base == 16)
            std::snprintf(b, sizeof(b), "%lX", v);
        else
            std::snprintf(b, sizeof(b), "%lu", v);
        return b;
    }
    static std::string fmt_float(double v, int digits)
    {
        char b[64];
        std::snprintf(b, sizeof(b), "%.*f", digits, v);
        return b;
    }
    std::string s_;
};

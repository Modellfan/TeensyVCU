// xilbench host harness - core implementation and C ABI.
#include "xil_core.h"
#include "xil_abi.h"

#include <chrono>
#include <cstring>
#include <deque>
#include <string>
#include <utility>
#include <vector>

void setup();
void loop();

namespace
{
struct CanBus
{
    uint32_t bitrate = 500000;
    uint32_t rx_size = 256;
    uint32_t tx_size = 16;
    uint32_t begin_error = 0;
    bool tx_blocked = false;
    std::deque<xil::Frame> rx;   // host -> firmware (controller receive buffer)
    std::deque<xil::Frame> tx;   // firmware software TX buffer
    std::deque<xil::Frame> wire; // frames already on the bus, waiting for the host
    double bit_budget = 0.0;
    uint32_t rx_dropped = 0;
    uint32_t tx_rejected = 0;
    uint32_t rx_count = 0;
    uint32_t tx_count = 0;
};

struct Pin
{
    int mode = xil::PIN_UNSET;
    int out = 0;      // latch written by firmware
    int in = -1;      // externally driven level, -1 = floating
    int analog_in = 0;
    int analog_out = 0;
};

struct SerialPort
{
    std::string out;
    std::deque<char> in;
};

uint64_t g_now_us = 0;
uint32_t g_loop_period_us = 100;
uint32_t g_spin_calls = 0;
uint32_t g_spin_limit = 20000;
bool g_in_yield = false;
xil_yield_cb_t g_yield_cb = nullptr;
uint64_t g_last_yield_ms = 0;

CanBus g_bus[xil::kMaxBus];
Pin g_pin[xil::kMaxPins];
SerialPort g_serial[xil::kMaxSerial];
uint8_t g_eeprom[xil::kEepromSize];
bool g_eeprom_init = false;

std::vector<std::pair<std::string, xil::ProbeFn>> &probe_store()
{
    static std::vector<std::pair<std::string, xil::ProbeFn>> p;
    return p;
}

bool g_probes_registered = false;

// ---- task trace (filled by an instrumented scheduler, see xilbench/tasktrace.py)
struct TaskEvent
{
    uint64_t task, callback, t_start_us, t_end_us, planned_ms, interval, host_ns;
};
struct OpenTask
{
    TaskEvent ev;
    uint64_t host_start_ns;
    uint64_t yield_ns_at_start;
};
std::vector<TaskEvent> g_task_events;
std::vector<OpenTask> g_task_stack;
bool g_task_trace_on = true;
uint32_t g_task_dropped = 0;
uint64_t g_yield_host_ns = 0; // host time spent in Python models, excluded from task CET
constexpr size_t kMaxTaskEvents = 200000;

uint64_t host_ns()
{
    using namespace std::chrono;
    return static_cast<uint64_t>(duration_cast<nanoseconds>(steady_clock::now().time_since_epoch()).count());
}

// Probes are registered lazily so they are readable before setup() too.
std::vector<std::pair<std::string, xil::ProbeFn>> &probes()
{
    if (!g_probes_registered)
    {
        g_probes_registered = true;
        xil_project_register_probes();
    }
    return probe_store();
}

bool valid_bus(int b) { return b >= 0 && b < xil::kMaxBus; }
bool valid_pin(int p) { return p >= 0 && p < xil::kMaxPins; }
bool valid_port(int p) { return p >= 0 && p < xil::kMaxSerial; }

// Approximate frame length on the wire incl. ~15 % stuffing.
double frame_bits(const xil::Frame &f)
{
    const double base = f.ext ? 67.0 : 47.0;
    return (base + 8.0 * f.len) * 1.15;
}

void drain_tx(uint64_t dt_us)
{
    for (auto &b : g_bus)
    {
        if (b.tx.empty())
        {
            b.bit_budget = 0.0;
            continue;
        }
        if (b.tx_blocked)
        {
            continue; // nobody acknowledges: frames stay in the buffer
        }
        b.bit_budget += static_cast<double>(b.bitrate) * static_cast<double>(dt_us) / 1e6;
        while (!b.tx.empty() && b.bit_budget >= frame_bits(b.tx.front()))
        {
            b.bit_budget -= frame_bits(b.tx.front());
            xil::Frame f = b.tx.front();
            f.t_us = g_now_us;
            b.tx.pop_front();
            b.wire.push_back(f);
            b.tx_count++;
        }
    }
}

void call_yield()
{
    const uint64_t ms = g_now_us / 1000;
    if (g_yield_cb && !g_in_yield && ms != g_last_yield_ms)
    {
        g_last_yield_ms = ms;
        g_in_yield = true;
        const uint64_t h0 = g_task_stack.empty() ? 0 : host_ns();
        g_yield_cb(g_now_us);
        if (!g_task_stack.empty())
            g_yield_host_ns += host_ns() - h0;
        g_in_yield = false;
    }
}
} // namespace

namespace xil
{
uint64_t now_us() { return g_now_us; }

void advance_us(uint64_t us)
{
    // Advance in 100 us slices so TX draining and the yield callback see
    // realistic timing while firmware code blocks (delay(), busy waits).
    while (us > 0)
    {
        const uint64_t step = us > 100 ? 100 : us;
        g_now_us += step;
        us -= step;
        drain_tx(step);
        call_yield();
    }
}

void spin_tick()
{
    if (++g_spin_calls > g_spin_limit)
    {
        g_spin_calls = 0;
        advance_us(1000);
    }
}

void can_configure(int bus, uint32_t bitrate, uint32_t rx_size, uint32_t tx_size)
{
    if (!valid_bus(bus))
        return;
    g_bus[bus].bitrate = bitrate;
    g_bus[bus].rx_size = rx_size;
    g_bus[bus].tx_size = tx_size;
}

uint32_t can_begin_error(int bus) { return valid_bus(bus) ? g_bus[bus].begin_error : 0xFFFFFFFFu; }

bool can_rx_pop(int bus, Frame &f)
{
    if (!valid_bus(bus) || g_bus[bus].rx.empty())
        return false;
    f = g_bus[bus].rx.front();
    g_bus[bus].rx.pop_front();
    return true;
}

bool can_tx_push(int bus, const Frame &f)
{
    if (!valid_bus(bus))
        return false;
    CanBus &b = g_bus[bus];
    // +1: the FlexCAN transmit mailbox in front of the software buffer
    if (b.tx.size() >= static_cast<size_t>(b.tx_size) + 1u)
    {
        b.tx_rejected++;
        return false;
    }
    Frame c = f;
    c.t_us = g_now_us;
    b.tx.push_back(c);
    return true;
}

uint32_t can_tx_pending(int bus) { return valid_bus(bus) ? static_cast<uint32_t>(g_bus[bus].tx.size()) : 0; }

void pin_mode(int pin, int mode)
{
    if (valid_pin(pin))
        g_pin[pin].mode = mode;
}

void pin_write(int pin, int level)
{
    if (valid_pin(pin))
        g_pin[pin].out = level ? 1 : 0;
}

int pin_read(int pin)
{
    if (!valid_pin(pin))
        return 0;
    const Pin &p = g_pin[pin];
    if (p.mode == PIN_OUTPUT)
        return p.out;
    if (p.in >= 0)
        return p.in;
    if (p.mode == PIN_INPUT_PULLUP)
        return 1;
    return 0;
}

int analog_read(int pin) { return valid_pin(pin) ? g_pin[pin].analog_in : 0; }

void analog_write(int pin, int value)
{
    if (valid_pin(pin))
        g_pin[pin].analog_out = value;
}

void serial_out(int port, const char *s, size_t n)
{
    if (!valid_port(port))
        return;
    std::string &o = g_serial[port].out;
    o.append(s, n);
    if (o.size() > (1u << 20)) // keep at most 1 MiB if nobody reads
        o.erase(0, o.size() - (1u << 19));
}

int serial_in_available(int port) { return valid_port(port) ? static_cast<int>(g_serial[port].in.size()) : 0; }

int serial_in_peek(int port)
{
    if (!valid_port(port) || g_serial[port].in.empty())
        return -1;
    return static_cast<unsigned char>(g_serial[port].in.front());
}

int serial_in_read(int port)
{
    if (!valid_port(port) || g_serial[port].in.empty())
        return -1;
    const int c = static_cast<unsigned char>(g_serial[port].in.front());
    g_serial[port].in.pop_front();
    return c;
}

uint8_t *eeprom()
{
    if (!g_eeprom_init)
    {
        std::memset(g_eeprom, 0xFF, sizeof(g_eeprom)); // erased flash
        g_eeprom_init = true;
    }
    return g_eeprom;
}

size_t eeprom_size() { return kEepromSize; }

void register_probe(const char *name, ProbeFn fn) { probe_store().emplace_back(name, std::move(fn)); }
} // namespace xil

// ============================================================================
// C ABI
// ============================================================================
XIL_API int xil_abi_version(void) { return 1; }

XIL_API void xil_setup(void)
{
    xil::eeprom();
    probes();
    g_spin_calls = 0;
    setup();
}

XIL_API void xil_run_us(uint64_t duration_us)
{
    const uint64_t end = g_now_us + duration_us;
    while (g_now_us < end)
    {
        g_spin_calls = 0;
        loop();
        const uint64_t remaining = end - g_now_us;
        if (remaining == 0)
            break;
        xil::advance_us(remaining < g_loop_period_us ? remaining : g_loop_period_us);
    }
}

XIL_API void xil_set_loop_period_us(uint32_t us) { g_loop_period_us = us ? us : 1; }
XIL_API uint64_t xil_time_us(void) { return g_now_us; }
XIL_API void xil_set_time_us(uint64_t t) { g_now_us = t; }
XIL_API void xil_set_yield_cb(xil_yield_cb_t cb) { g_yield_cb = cb; }
XIL_API void xil_set_spin_limit(uint32_t calls) { g_spin_limit = calls ? calls : 1; }

XIL_API int xil_can_push(int bus, uint32_t id, int ext, int rtr, int len, const uint8_t *data)
{
    if (!valid_bus(bus))
        return -2;
    CanBus &b = g_bus[bus];
    if (b.rx.size() >= b.rx_size)
    {
        b.rx_dropped++;
        return -1;
    }
    xil::Frame f;
    f.id = id;
    f.ext = ext ? 1 : 0;
    f.rtr = rtr ? 1 : 0;
    f.len = static_cast<uint8_t>(len < 0 ? 0 : (len > 64 ? 64 : len));
    if (data)
        std::memcpy(f.data, data, f.len);
    f.t_us = g_now_us;
    b.rx.push_back(f);
    b.rx_count++;
    return 0;
}

XIL_API int xil_can_pop(int bus, uint32_t *id, int *ext, int *rtr, int *len, uint8_t *data, uint64_t *t_us)
{
    if (!valid_bus(bus) || g_bus[bus].wire.empty())
        return 0;
    const xil::Frame f = g_bus[bus].wire.front();
    g_bus[bus].wire.pop_front();
    *id = f.id;
    *ext = f.ext;
    *rtr = f.rtr;
    *len = f.len;
    std::memcpy(data, f.data, f.len);
    *t_us = f.t_us;
    return 1;
}

XIL_API void xil_can_stats(int bus, uint32_t *rx_dropped, uint32_t *tx_rejected, uint32_t *rx_count, uint32_t *tx_count)
{
    if (!valid_bus(bus))
        return;
    *rx_dropped = g_bus[bus].rx_dropped;
    *tx_rejected = g_bus[bus].tx_rejected;
    *rx_count = g_bus[bus].rx_count;
    *tx_count = g_bus[bus].tx_count;
}

XIL_API void xil_can_set_begin_error(int bus, uint32_t code)
{
    if (valid_bus(bus))
        g_bus[bus].begin_error = code;
}

XIL_API void xil_can_set_tx_blocked(int bus, int blocked)
{
    if (valid_bus(bus))
        g_bus[bus].tx_blocked = blocked != 0;
}

XIL_API uint32_t xil_can_bitrate(int bus) { return valid_bus(bus) ? g_bus[bus].bitrate : 0; }

XIL_API int xil_pin_mode(int pin) { return valid_pin(pin) ? g_pin[pin].mode : -1; }
XIL_API int xil_pin_output(int pin) { return valid_pin(pin) ? g_pin[pin].out : 0; }

XIL_API void xil_pin_set_input(int pin, int level)
{
    if (valid_pin(pin))
        g_pin[pin].in = level < 0 ? -1 : (level ? 1 : 0);
}

XIL_API void xil_analog_set_input(int pin, int value)
{
    if (valid_pin(pin))
        g_pin[pin].analog_in = value;
}

XIL_API int xil_analog_output(int pin) { return valid_pin(pin) ? g_pin[pin].analog_out : 0; }

XIL_API int xil_serial_read(int port, char *buf, int maxlen)
{
    if (!valid_port(port) || maxlen <= 0)
        return 0;
    std::string &o = g_serial[port].out;
    const int n = static_cast<int>(o.size() < static_cast<size_t>(maxlen) ? o.size() : static_cast<size_t>(maxlen));
    std::memcpy(buf, o.data(), n);
    o.erase(0, n);
    return n;
}

XIL_API void xil_serial_write(int port, const char *buf, int len)
{
    if (!valid_port(port))
        return;
    for (int i = 0; i < len; ++i)
        g_serial[port].in.push_back(buf[i]);
}

XIL_API int xil_eeprom_size(void) { return static_cast<int>(xil::kEepromSize); }

XIL_API void xil_eeprom_get(uint8_t *buf, int len)
{
    const int n = len < static_cast<int>(xil::kEepromSize) ? len : static_cast<int>(xil::kEepromSize);
    std::memcpy(buf, xil::eeprom(), n);
}

XIL_API void xil_eeprom_set(const uint8_t *buf, int len)
{
    const int n = len < static_cast<int>(xil::kEepromSize) ? len : static_cast<int>(xil::kEepromSize);
    std::memcpy(xil::eeprom(), buf, n);
}

XIL_API int xil_probe_count(void) { return static_cast<int>(probes().size()); }

XIL_API const char *xil_probe_name(int index)
{
    if (index < 0 || index >= static_cast<int>(probes().size()))
        return "";
    return probes()[index].first.c_str();
}

XIL_API double xil_probe_read(int index)
{
    if (index < 0 || index >= static_cast<int>(probes().size()))
        return 0.0;
    return probes()[index].second();
}

XIL_API void xil_probe_read_all(double *out, int n)
{
    const int count = static_cast<int>(probes().size());
    for (int i = 0; i < n && i < count; ++i)
        out[i] = probes()[i].second();
}

// ---- task trace -------------------------------------------------------------
extern "C" void xil_task_begin(const void *task, const void *callback, unsigned long planned_ms, unsigned long interval)
{
    if (!g_task_trace_on)
        return;
    OpenTask o;
    o.ev.task = reinterpret_cast<uintptr_t>(task);
    o.ev.callback = reinterpret_cast<uintptr_t>(callback);
    o.ev.t_start_us = g_now_us;
    o.ev.t_end_us = 0;
    o.ev.planned_ms = planned_ms;
    o.ev.interval = interval;
    o.ev.host_ns = 0;
    o.yield_ns_at_start = g_yield_host_ns;
    o.host_start_ns = host_ns();
    g_task_stack.push_back(o);
}

extern "C" void xil_task_end(const void *task)
{
    if (g_task_stack.empty())
        return;
    OpenTask o = g_task_stack.back();
    g_task_stack.pop_back();
    if (o.ev.task != reinterpret_cast<uintptr_t>(task))
        return;
    const uint64_t raw = host_ns() - o.host_start_ns;
    const uint64_t in_models = g_yield_host_ns - o.yield_ns_at_start;
    o.ev.host_ns = raw > in_models ? raw - in_models : 0;
    o.ev.t_end_us = g_now_us;
    if (g_task_events.size() >= kMaxTaskEvents)
    {
        g_task_dropped++;
        return;
    }
    g_task_events.push_back(o.ev);
}

XIL_API void xil_task_trace_enable(int on)
{
    g_task_trace_on = on != 0;
    if (!g_task_trace_on)
        g_task_events.clear();
}

// Copies up to max events (7 x uint64 each: task, callback, t_start_us, t_end_us,
// planned_ms, interval, host_ns) and removes them from the buffer.
XIL_API int xil_task_trace_read(uint64_t *out, int max)
{
    const int n = static_cast<int>(g_task_events.size() < static_cast<size_t>(max) ? g_task_events.size() : static_cast<size_t>(max));
    for (int i = 0; i < n; ++i)
    {
        const TaskEvent &e = g_task_events[i];
        uint64_t *o = out + 7 * i;
        o[0] = e.task;
        o[1] = e.callback;
        o[2] = e.t_start_us;
        o[3] = e.t_end_us;
        o[4] = e.planned_ms;
        o[5] = e.interval;
        o[6] = e.host_ns;
    }
    g_task_events.erase(g_task_events.begin(), g_task_events.begin() + n);
    return n;
}

XIL_API uint32_t xil_task_trace_dropped(void) { return g_task_dropped; }

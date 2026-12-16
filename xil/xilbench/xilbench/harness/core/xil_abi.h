// xilbench C ABI - the only interface Python uses to drive a host-compiled
// firmware. Keep it plain C so ctypes (or any other FFI) can load it.
#pragma once

#include <stdint.h>

#ifdef _WIN32
#define XIL_API extern "C" __declspec(dllexport)
#else
#define XIL_API extern "C" __attribute__((visibility("default")))
#endif

typedef void (*xil_yield_cb_t)(uint64_t now_us);

// Lifecycle
XIL_API int xil_abi_version(void);
XIL_API void xil_setup(void);                    // runs the sketch setup()
XIL_API void xil_run_us(uint64_t duration_us);   // runs loop() passes, advancing time
XIL_API void xil_set_loop_period_us(uint32_t us); // virtual time per loop() pass
XIL_API uint64_t xil_time_us(void);
XIL_API void xil_set_time_us(uint64_t t);        // only before xil_setup()
XIL_API void xil_set_yield_cb(xil_yield_cb_t cb);
XIL_API void xil_set_spin_limit(uint32_t calls);

// CAN (bus index = controller index, e.g. Teensy can1 -> 0)
XIL_API int xil_can_push(int bus, uint32_t id, int ext, int rtr, int len, const uint8_t *data);
XIL_API int xil_can_pop(int bus, uint32_t *id, int *ext, int *rtr, int *len, uint8_t *data, uint64_t *t_us);
XIL_API void xil_can_stats(int bus, uint32_t *rx_dropped, uint32_t *tx_rejected, uint32_t *rx_count, uint32_t *tx_count);
XIL_API void xil_can_set_begin_error(int bus, uint32_t code);
XIL_API void xil_can_set_tx_blocked(int bus, int blocked); // simulate bus-off / no ACK
XIL_API uint32_t xil_can_bitrate(int bus);

// GPIO
XIL_API int xil_pin_mode(int pin);
XIL_API int xil_pin_output(int pin);           // level written by the firmware
XIL_API void xil_pin_set_input(int pin, int level); // level the firmware reads; -1 = floating
XIL_API void xil_analog_set_input(int pin, int value);
XIL_API int xil_analog_output(int pin);

// Serial (port 0 = Serial, 1 = SerialUSB1, ...)
XIL_API int xil_serial_read(int port, char *buf, int maxlen);   // firmware -> host
XIL_API void xil_serial_write(int port, const char *buf, int len); // host -> firmware

// EEPROM
XIL_API int xil_eeprom_size(void);
XIL_API void xil_eeprom_get(uint8_t *buf, int len);
XIL_API void xil_eeprom_set(const uint8_t *buf, int len);

// Probes: named read-only views on firmware internals, registered by the project
XIL_API int xil_probe_count(void);
XIL_API const char *xil_probe_name(int index);
XIL_API void xil_probe_read_all(double *out, int n);
XIL_API double xil_probe_read(int index);

// Task trace (only filled when the scheduler is instrumented, see xilbench.tasktrace)
XIL_API void xil_task_trace_enable(int on);
XIL_API int xil_task_trace_read(uint64_t *out, int max); // 7 x uint64 per event
XIL_API uint32_t xil_task_trace_dropped(void);
// Called by the instrumented scheduler around each task callback
extern "C" void xil_task_begin(const void *task, const void *callback, unsigned long planned_ms, unsigned long interval);
extern "C" void xil_task_end(const void *task);

// Project hook (provided by the project's probe file or the default stub)
#ifdef __cplusplus
#include <functional>
namespace xil
{
using ProbeFn = std::function<double()>;
void register_probe(const char *name, ProbeFn fn);
} // namespace xil
extern "C" void xil_project_register_probes(void);
#endif

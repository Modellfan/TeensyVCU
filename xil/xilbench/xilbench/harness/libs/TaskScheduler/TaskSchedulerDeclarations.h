// xilbench fallback for arkhipenko/TaskScheduler (subset, cooperative, ms resolution).
// Used only when the real library is not available (e.g. fresh clone without
// .pio/libdeps). Semantics follow the real library: a task runs on the first
// execute() pass after enable(), afterwards at previous + interval (catch-up).
#pragma once

#include "Arduino.h"

extern "C" void xil_task_begin(const void *task, const void *callback, unsigned long planned_ms, unsigned long interval);
extern "C" void xil_task_end(const void *task);

#define TASK_FOREVER (-1)
#define TASK_ONCE 1
#define TASK_IMMEDIATE 0
#define TASK_MILLISECOND 1UL
#define TASK_SECOND 1000UL
#define TASK_MINUTE 60000UL

typedef void (*TaskCallback)();
typedef bool (*TaskOnEnable)();
typedef void (*TaskOnDisable)();

class Scheduler;

class Task
{
public:
    Task(unsigned long aInterval = 0, long aIterations = 0, TaskCallback aCallback = nullptr,
         Scheduler *aScheduler = nullptr, bool aEnable = false, TaskOnEnable aOnEnable = nullptr,
         TaskOnDisable aOnDisable = nullptr);
    bool enable()
    {
        iEnabled = true;
        iRunCounter = 0;
        iIterationsLeft = iIterations;
        iPrevious = millis() - iInterval; // run on next pass
        return true;
    }
    bool enableDelayed(unsigned long d = 0)
    {
        enable();
        iPrevious = millis() - iInterval + d;
        return true;
    }
    bool disable()
    {
        bool was = iEnabled;
        iEnabled = false;
        return was;
    }
    bool isEnabled() const { return iEnabled; }
    void setInterval(unsigned long i) { iInterval = i; }
    unsigned long getInterval() const { return iInterval; }
    void setIterations(long n) { iIterations = iIterationsLeft = n; }
    unsigned long getRunCounter() const { return iRunCounter; }
    void setCallback(TaskCallback cb) { iCallback = cb; }
    void restart() { enable(); }
    void forceNextIteration() { iPrevious = millis() - iInterval; }

    // internal
    bool tryRun(unsigned long now)
    {
        if (!iEnabled || now - iPrevious < iInterval)
            return false;
        iPrevious += iInterval ? iInterval : (now - iPrevious);
        if (iIterationsLeft == 0)
        {
            iEnabled = false;
            return false;
        }
        if (iIterationsLeft > 0)
            --iIterationsLeft;
        ++iRunCounter;
        if (iCallback)
        {
            xil_task_begin(this, (const void *)iCallback, iPrevious, iInterval); // xilbench task trace
            iCallback();
            xil_task_end(this);
        }
        if (iIterationsLeft == 0)
            iEnabled = false;
        return true;
    }
    Task *iNext = nullptr;

private:
    unsigned long iInterval;
    long iIterations;
    long iIterationsLeft;
    TaskCallback iCallback;
    bool iEnabled = false;
    unsigned long iPrevious = 0;
    unsigned long iRunCounter = 0;
};

class Scheduler
{
public:
    Scheduler() = default;
    void init() { iFirst = nullptr; }
    void addTask(Task &t)
    {
        t.iNext = nullptr;
        if (!iFirst)
        {
            iFirst = &t;
            return;
        }
        Task *p = iFirst;
        while (p->iNext)
        {
            if (p == &t)
                return;
            p = p->iNext;
        }
        if (p != &t)
            p->iNext = &t;
    }
    void deleteTask(Task &t)
    {
        Task **pp = &iFirst;
        while (*pp)
        {
            if (*pp == &t)
            {
                *pp = t.iNext;
                return;
            }
            pp = &(*pp)->iNext;
        }
    }
    void startNow() {}
    void enableAll()
    {
        for (Task *p = iFirst; p; p = p->iNext)
            p->enable();
    }
    void disableAll()
    {
        for (Task *p = iFirst; p; p = p->iNext)
            p->disable();
    }
    bool execute()
    {
        bool idle = true;
        const unsigned long now = millis();
        for (Task *p = iFirst; p; p = p->iNext)
            if (p->tryRun(now))
                idle = false;
        return idle;
    }

private:
    Task *iFirst = nullptr;
};

inline Task::Task(unsigned long aInterval, long aIterations, TaskCallback aCallback, Scheduler *aScheduler,
                  bool aEnable, TaskOnEnable, TaskOnDisable)
    : iInterval(aInterval), iIterations(aIterations), iIterationsLeft(aIterations), iCallback(aCallback)
{
    if (aScheduler)
        aScheduler->addTask(*this);
    if (aEnable)
        enable();
}

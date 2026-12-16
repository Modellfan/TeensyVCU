// xilbench host stub of pierremolinaro/ACAN_T4 (classic CAN subset).
// can1/can2/can3 map to xilbench bus indices 0/1/2.
#pragma once

#include "Arduino.h"
#include "../../core/xil_core.h"

class CANMessage
{
public:
    uint32_t id = 0;
    bool ext = false;
    bool rtr = false;
    uint8_t idx = 0;
    uint8_t len = 0;
    union {
        uint64_t data64;
        int64_t data_s64;
        uint32_t data32[2];
        int32_t data_s32[2];
        float dataFloat[2];
        uint16_t data16[4];
        int16_t data_s16[4];
        int8_t data_s8[8];
        uint8_t data[8] = {0, 0, 0, 0, 0, 0, 0, 0};
    };
};

typedef enum
{
    kStandard,
    kExtended
} tFrameFormat;
typedef enum
{
    kData,
    kRemote
} tFrameKind;
typedef void (*ACANCallBackRoutine)(const CANMessage &inMessage);

class ACAN_T4_Settings
{
public:
    explicit ACAN_T4_Settings(const uint32_t inWhishedBitRate, const uint32_t /*inTolerancePPM*/ = 1000)
        : mWhishedBitRate(inWhishedBitRate)
    {
        // Values ACAN_T4 computes for 500 kbit/s at 60 MHz CAN clock
        mBitRatePrescaler = 6;
        mPropagationSegment = 5;
        mPhaseSegment1 = 7;
        mPhaseSegment2 = 7;
        mRJW = 4;
    }
    uint32_t mWhishedBitRate;
    uint16_t mBitRatePrescaler = 1;
    uint8_t mPropagationSegment = 1;
    uint8_t mPhaseSegment1 = 1;
    uint8_t mPhaseSegment2 = 1;
    uint8_t mRJW = 1;
    bool mTripleSampling = false;
    bool mBitSettingOk = true;
    bool mListenOnlyMode = false;
    bool mSelfReceptionMode = false;
    bool mLoopBackMode = false;
    uint8_t mTxPin = 255;
    uint8_t mRxPin = 255;
    uint16_t mReceiveBufferSize = 256;
    uint16_t mTransmitBufferSize = 16;

    uint32_t actualBitRate() const { return mWhishedBitRate; }
    bool exactBitRate() const { return true; }
    uint32_t ppmFromWishedBitRate() const { return 0; }
    uint32_t samplePointFromBitStart() const { return 75; }
    uint32_t CANBitSettingConsistency() const { return 0; }
};

class ACANPrimaryFilter
{
public:
    ACANPrimaryFilter(const ACANCallBackRoutine cb = nullptr) : mCallBackRoutine(cb) {}
    ACANCallBackRoutine mCallBackRoutine;
};

class ACAN_T4
{
public:
    explicit ACAN_T4(int bus) : bus_(bus) {}

    uint32_t begin(const ACAN_T4_Settings &s, const ACANPrimaryFilter * = nullptr, const uint32_t = 0)
    {
        xil::can_configure(bus_, s.mWhishedBitRate, s.mReceiveBufferSize, s.mTransmitBufferSize);
        tx_size_ = s.mTransmitBufferSize;
        return xil::can_begin_error(bus_);
    }
    void end() {}

    bool tryToSend(const CANMessage &m)
    {
        xil::Frame f;
        f.id = m.id;
        f.ext = m.ext;
        f.rtr = m.rtr;
        f.len = m.len > 8 ? 8 : m.len;
        for (int i = 0; i < f.len; ++i)
            f.data[i] = m.data[i];
        const bool ok = xil::can_tx_push(bus_, f);
        const uint32_t pending = xil::can_tx_pending(bus_);
        if (pending > peak_)
            peak_ = pending;
        return ok;
    }

    bool available() { return false; } // not used by the firmware under test

    bool receive(CANMessage &m)
    {
        xil::Frame f;
        if (!xil::can_rx_pop(bus_, f))
            return false;
        m.id = f.id;
        m.ext = f.ext != 0;
        m.rtr = f.rtr != 0;
        m.len = f.len > 8 ? 8 : f.len;
        m.data64 = 0;
        for (int i = 0; i < m.len; ++i)
            m.data[i] = f.data[i];
        return true;
    }

    uint32_t transmitBufferSize() const { return tx_size_; }
    uint32_t transmitBufferCount() const { return xil::can_tx_pending(bus_); }
    uint32_t transmitBufferPeakCount() const { return peak_; }

    static ACAN_T4 can1;
    static ACAN_T4 can2;
    static ACAN_T4 can3;

private:
    int bus_;
    uint32_t tx_size_ = 16;
    uint32_t peak_ = 0;
};

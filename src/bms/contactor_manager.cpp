#include <Arduino.h>
#include "settings.h"
#include <ACAN_T4.h>
#include "bms/contactor_manager.h"
#include "bms/contactor.h"
#include "bms/hv_monitor.h"
#include "utils/can_packer.h"
#include <cmath>

Contactormanager::Contactormanager() :
    _prechargeContactor(CONTACTOR_PRCHG_OUT_PIN,
                        CONTACTOR_PRCHG_IN_PIN,
                        CONTACTOR_DEBOUNCE,
                        CONTACTOR_TIMEOUT,
                        true),
    _positiveContactor(CONTACTOR_POS_OUT_PIN,
                       CONTACTOR_POS_IN_PIN,
                       CONTACTOR_DEBOUNCE,
                       CONTACTOR_TIMEOUT)
{
    _currentState = INIT;
    _targetState = OPEN;
    _prechargeStrategy = PrechargeStrategy::TIMED_DELAY;
    _dtc = DTC_COM_NONE;
    _positiveOpenCurrentLimit_A = CONTACTOR_POSITIVE_OPEN_CURRENT_DEFAULT_A;
}

void Contactormanager::initialise()
{
    pinMode(CONTACTOR_POWER_SUPPLY_IN_PIN, INPUT_PULLUP);
    pinMode(CONTACTOR_NEG_IN_PIN, INPUT_PULLUP);

    _negativeContactor_closed = (digitalRead(CONTACTOR_NEG_IN_PIN) == CONTACTOR_CLOSED_STATE);
    _contactorVoltage_available = (digitalRead(CONTACTOR_POWER_SUPPLY_IN_PIN) == CONTACTOR_CLOSED_STATE);

    _prechargeContactor.initialise();
    _positiveContactor.initialise();

    if (_positiveContactor.getState() == Contactor::FAULT)
    {
        enterFaultState(DTC_COM_POSITIVE_CONTACTOR_FAULT);
    }

    if (_prechargeContactor.getState() == Contactor::FAULT)
    {
        enterFaultState(DTC_COM_PRECHARGE_CONTACTOR_FAULT);
    }

    // An open negative contactor without HV demand is no fault (BMS-REQ-009/-022, BUG-09).

    if (_contactorVoltage_available == false)
    {
        enterFaultState(DTC_COM_NO_CONTACTOR_POWER_SUPPLY);
    }

    if (_currentState == INIT) // If no fault state set until here

    {
        _currentState = OPEN;
    }
}

void Contactormanager::close()
{
    _targetState = CLOSED;
}

void Contactormanager::open()
{
    _targetState = OPEN;
}

Contactormanager::State Contactormanager::getState()
{
    return _currentState;
}

void Contactormanager::update()
{
    // While the contactors are closed a fault must not switch the coils off (opening while
    // driving destroys the motor, BMS-DEC-013): the fault is reported and the contactors open
    // only on the VCU's open request.
    setHoldOnFault_(_currentState == CLOSED);

    // Update state of each contactor
    _positiveContactor.update(); // In case of an fault eg timeout we want to keep the opening order
    _prechargeContactor.update();
    _negativeContactor_closed = (digitalRead(CONTACTOR_NEG_IN_PIN) == CONTACTOR_CLOSED_STATE);
    _contactorVoltage_available = (digitalRead(CONTACTOR_POWER_SUPPLY_IN_PIN) == CONTACTOR_CLOSED_STATE);

    // Determine state based on state of individual contactors
    if (_positiveContactor.getState() == Contactor::FAULT)
    {
        reportFault_(DTC_COM_POSITIVE_CONTACTOR_FAULT);
    }

    if (_prechargeContactor.getState() == Contactor::FAULT)
    {
        reportFault_(DTC_COM_PRECHARGE_CONTACTOR_FAULT);
    }

    // The negative contactor is supervised only under HV demand (BMS-REQ-009, BUG-09); a close
    // request while it is open is handled in the OPEN state.
    const bool hvSequenceActive = _currentState == CLOSING_PRECHARGE ||
                                  _currentState == CLOSING_POSITIVE ||
                                  _currentState == CLOSED;
    if (_negativeContactor_closed == false && hvSequenceActive)
    {
        reportFault_(DTC_COM_NEGATIVE_CONTACTOR_FAULT);
    }

    if (_contactorVoltage_available == false)
    {
        reportFault_(DTC_COM_NO_CONTACTOR_POWER_SUPPLY);
    }

    switch (_currentState)
    {
    case INIT:
        break;

    case OPEN:
        if (_targetState == CLOSED)
        {
            if (_negativeContactor_closed == false)
            {
                // No precharge against an open negative contactor; fault if it does not close.
                if (!_negativeWaitActive)
                {
                    _negativeWaitActive = true;
                    _negativeWaitStart = millis();
                }
                else if (millis() - _negativeWaitStart > CONTACTOR_NEGATIVE_WAIT_MS)
                {
                    _negativeWaitActive = false;
                    enterFaultState(DTC_COM_NEGATIVE_CONTACTOR_FAULT);
                }
                break;
            }
            _negativeWaitActive = false;
            _prechargeContactor.close();
            _currentState = CLOSING_PRECHARGE;
        }
        else
        {
            _negativeWaitActive = false;
        }
        break;

    case CLOSING_PRECHARGE:
        if (_targetState == CLOSED)
        {
            if (_prechargeContactor.getState() == Contactor::CLOSED)
            {
                _lastPreChangeTime = millis(); // Not directly close positive but wait
                _currentState = CLOSING_POSITIVE;
            }
        }
        else if (_targetState == OPEN)
        {
            _prechargeContactor.open();
            _currentState = OPENING_PRECHARGE;
        }
        break;

    case CLOSING_POSITIVE:
        if (_targetState == CLOSED)
        {
            bool faultTriggered = false;

            switch (_prechargeStrategy)
            {
            case PrechargeStrategy::TIMED_DELAY:
                faultTriggered = handleClosingPositiveTimedDelay();
                break;
            case PrechargeStrategy::VOLTAGE_MATCH:
                faultTriggered = handleClosingPositiveVoltageMatch();
                break;
            default:
                faultTriggered = handleClosingPositiveTimedDelay();
                break;
            }

            if (faultTriggered || _currentState == FAULT)
            {
                break;
            }

            if (_positiveContactor.getState() == Contactor::CLOSED)
            {
                _currentState = CLOSED;
            }
        }
        else if (_targetState == OPEN)
        {
   
                _positiveContactor.open();
                _currentState = OPENING_POSITIVE;
          
        }
        break;

    case CLOSED:
        if (_targetState == CLOSED)
        {
        }
        else if (_targetState == OPEN)
        {
            if (canOpenPositiveContactor())
            {
                if (_faultWhileClosed)
                {
                    // Open request after a fault while closed: coils off, stay in FAULT.
                    enterFaultState(_dtc);
                }
                else
                {
                    _positiveContactor.open();
                    _currentState = OPENING_POSITIVE;
                }
            }
        }
        break;
    case OPENING_POSITIVE:
        if (_targetState == CLOSED)
        {
            // Opening procedure is never interrupted for closing again
        }
        else if (_targetState == OPEN)
        {
            if (_positiveContactor.getState() == Contactor::OPEN)
            {
                _lastPreChangeTime = millis(); // Not directly open precharge but wait
                _currentState = OPENING_PRECHARGE;
            }
        }
        break;
    case OPENING_PRECHARGE:
        if (_targetState == CLOSED)
        {
            // Opening procedure is never interrupted for closing again
        }
        else if (_targetState == OPEN)
        {
            if (millis() - _lastPreChangeTime > CONTACTOR_PRCHG_TIME) // This is the precharge delay criteria for opening
            {
                _prechargeContactor.open();
            }

            if (_prechargeContactor.getState() == Contactor::OPEN)
            {
                _currentState = OPEN;
            }
        }
        break;
    case FAULT:
        _positiveContactor.open();
        _prechargeContactor.open();
        break;
    }
}

void Contactormanager::reportFault_(DTC_COM dtc)
{
    if (_currentState == CLOSED)
    {
        _dtc = static_cast<DTC_COM>(_dtc | dtc);
        _faultWhileClosed = true;
        return;
    }
    enterFaultState(dtc);
}

void Contactormanager::setHoldOnFault_(bool hold)
{
    _positiveContactor.setHoldOnFault(hold);
    _prechargeContactor.setHoldOnFault(hold);
}

void Contactormanager::enterFaultState(DTC_COM dtc)
{
    setHoldOnFault_(false);
    _positiveContactor.open();
    _prechargeContactor.open();
    _dtc = dtc;
    _currentState = FAULT;
    _targetState = OPEN;
}

bool Contactormanager::handleClosingPositiveTimedDelay()
{
    if (millis() - _lastPreChangeTime > CONTACTOR_PRCHG_TIME)
    {
        _positiveContactor.close();
    }

    return false;
}

bool Contactormanager::handleClosingPositiveVoltageMatch()
{
    const unsigned long now = millis();
    const unsigned long elapsed = now - _lastPreChangeTime;

    //Error, if not HV Monitor is in operating for too long
    if (param::hv_monitor_state != HVMonitorState::OPERATING)
    {
        if (elapsed > CONTACTOR_PRECHARGE_MATCH_TIMEOUT_MS)
        {
            enterFaultState(DTC_COM_VOLTAGE_MONITOR_INVALID);
            return true;
        }
        return false;
    }

    if (param::voltage_matched)
    {
        _positiveContactor.close();
        return false;
    }

    //Error if HV Monitor is Operating but still timed out
    if (elapsed > CONTACTOR_PRECHARGE_MATCH_TIMEOUT_MS)
    {
        enterFaultState(DTC_COM_PRECHARGE_VOLTAGE_TIMEOUT);
        return true;
    }

    return false;
}

const char *Contactormanager::getCurrentStateString()
{
    switch (_currentState)
    {
    case INIT:
        return "INIT";
    case OPEN:
        return "OPEN";
    case CLOSING_PRECHARGE:
        return "CLOSING_PRECHARGE";
    case CLOSING_POSITIVE:
        return "CLOSING_POSITIVE";
    case CLOSED:
        return "CLOSED";
    case OPENING_POSITIVE:
        return "OPENING_POSITIVE";
    case OPENING_PRECHARGE:
        return "OPENING_PRECHARGE";
    case FAULT:
        return "FAULT";
    default:
        return "UNKNOWN STATE";
    }
}

const char *Contactormanager::getTargetStateString()
{
    switch (_targetState)
    {
    case INIT:
        return "INIT";
    case OPEN:
        return "OPEN";
    case CLOSING_PRECHARGE:
        return "CLOSING_PRECHARGE";
    case CLOSING_POSITIVE:
        return "CLOSING_POSITIVE";
    case CLOSED:
        return "CLOSED";
    case OPENING_POSITIVE:
        return "OPENING_POSITIVE";
    case OPENING_PRECHARGE:
        return "OPENING_PRECHARGE";
    case FAULT:
        return "FAULT";
    default:
        return "UNKNOWN STATE";
    }
}

String Contactormanager::getDTCString()
{
    String errorString = "";

    if (_dtc == DTC_COM_NONE)
    {
        errorString = "None";
    }
    else
    {
        bool hasError = false;

        if (_dtc & DTC_COM_NO_CONTACTOR_POWER_SUPPLY)
        {
            errorString += "DTC_COM_NO_CONTACTOR_POWER_SUPPLY, ";
            hasError = true;
        }
        if (_dtc & DTC_COM_NEGATIVE_CONTACTOR_FAULT)
        {
            errorString += "DTC_COM_NEGATIVE_CONTACTOR_FAULT, ";
            hasError = true;
        }
        if (_dtc & DTC_COM_PRECHARGE_CONTACTOR_FAULT)
        {
            errorString += "DTC_COM_PRECHARGE_CONTACTOR_FAULT, ";
            hasError = true;
        }
        if (_dtc & DTC_COM_POSITIVE_CONTACTOR_FAULT)
        {
            errorString += "DTC_COM_POSITIVE_CONTACTOR_FAULT, ";
            hasError = true;
        }
        if (_dtc & DTC_COM_PRECHARGE_VOLTAGE_TIMEOUT)
        {
            errorString += "DTC_COM_PRECHARGE_VOLTAGE_TIMEOUT, ";
            hasError = true;
        }
        if (_dtc & DTC_COM_VOLTAGE_MONITOR_INVALID)
        {
            errorString += "DTC_COM_VOLTAGE_MONITOR_INVALID, ";
            hasError = true;
        }
        if (hasError)
        {
            // Remove the trailing comma and space
            errorString.remove(errorString.length() - 2);
        }
    }
    return errorString;
}

Contactormanager::DTC_COM Contactormanager::getDTC() { return _dtc; }

Contactor::State Contactormanager::getPositiveState() const
{
    return _positiveContactor.getState();
}

Contactor::DTC_CON Contactormanager::getPositiveDTC() const
{
    return _positiveContactor.getDTC();
}

bool Contactormanager::getPositiveInputPin() const
{
    return _positiveContactor.getInputPin();
}

Contactor::State Contactormanager::getPrechargeState() const
{
    return _prechargeContactor.getState();
}

Contactor::DTC_CON Contactormanager::getPrechargeDTC() const
{
    return _prechargeContactor.getDTC();
}

bool Contactormanager::getPrechargeInputPin() const
{
    return _prechargeContactor.getInputPin();
}

bool Contactormanager::isNegativeContactorClosed() const
{
    return _negativeContactor_closed;
}

bool Contactormanager::isContactorVoltageAvailable() const
{
    return _contactorVoltage_available;
}

void Contactormanager::setPrechargeStrategy(PrechargeStrategy strategy)
{
    switch (strategy)
    {
    case PrechargeStrategy::TIMED_DELAY:
    case PrechargeStrategy::VOLTAGE_MATCH:
        _prechargeStrategy = strategy;
        break;
    default:
        _prechargeStrategy = PrechargeStrategy::TIMED_DELAY;
        break;
    }
}

Contactormanager::PrechargeStrategy Contactormanager::getPrechargeStrategy() const
{
    return _prechargeStrategy;
}

void Contactormanager::setPositiveOpenCurrentLimit(float limit_A)
{
    if (!(limit_A >= 0.0f))
    {
        limit_A = 0.0f;
    }
    _positiveOpenCurrentLimit_A = limit_A;
}

float Contactormanager::getPositiveOpenCurrentLimit() const
{
    return _positiveOpenCurrentLimit_A;
}

bool Contactormanager::canOpenPositiveContactor() const
{
    // The positive opens only at a live, measured |I| within the limit, without a time limit, also
    // during a shunt FAULT with live current (e.g. overcurrent, BMS-REQ-008). Without a live current
    // (no current frame without status error for 100 ms: param::current is frozen) it never opens:
    // the contactors open when the measurement returns or with Kl.15v (owner, BMS-DEC-019, BUG-06).
    if (!shuntCurrentValid())
    {
        return false;
    }
    return std::fabs(param::current) <= _positiveOpenCurrentLimit_A;
}



# SPDX-License-Identifier: GPL-3.0-only
"""Gamepad Pmod reader, adapted from psychogenic/gamepad-pmod."""
import time
import rp2
from machine import Pin
from rp2 import PIO, StateMachine
from ttboard.demoboard import DemoBoard
from ttboard.mode import RPMode

_tt = DemoBoard.get()
_GP_CLOCK = 0
_GP_LATCH = 0
_BUTTONS = ("B", "Y", "SELECT", "START", "UP", "DOWN", "LEFT", "RIGHT", "A", "X", "L", "R")


def _number(name):
    raw = getattr(_tt.pins, name).raw_pin
    return int(raw.id()) if hasattr(raw, "id") else int(raw)


def _program(clock, latch):
    global _GP_CLOCK, _GP_LATCH
    _GP_CLOCK, _GP_LATCH = clock, latch

    @rp2.asm_pio(in_shiftdir=PIO.SHIFT_LEFT)
    def reader():
        wrap_target()
        push(noblock)
        label("poll")
        jmp(pin, "send")
        mov(x, isr)
        mov(isr, null)
        in_(pins, 1)
        mov(y, isr)
        mov(isr, x)
        jmp(not_y, "poll")
        mov(x, isr)
        mov(isr, null)
        in_(pins, 2)
        mov(y, isr)
        mov(isr, x)
        set(x, 1)
        jmp(x_not_y, "high")
        set(x, 0)
        label("high")
        in_(x, 1)
        wait(0, gpio, _GP_CLOCK)
        jmp("poll")
        label("send")
        push(noblock)
        wait(0, gpio, _GP_LATCH)
        mov(isr, null)
        wrap()
    return reader


def _controller(value):
    present = value != 0xfff
    return {"present": present, "raw": value,
            "pressed": [_BUTTONS[index] for index in range(12) if present and value & (1 << (11 - index))]}


def gamepad_sample(frames=3, timeout_ms=5000):
    frames, timeout_ms = int(frames), int(timeout_ms)
    if frames < 1 or frames > 120 or timeout_ms < 100 or timeout_ms > 120000:
        raise ValueError("invalid sample request")
    program, sm, result = None, None, None
    failures = []
    try:
        latch, clock, data = (_number("ui_in4"), _number("ui_in5"), _number("ui_in6"))
        _tt.mode = RPMode.SAFE
        program = _program(clock, latch)
        sm = StateMachine(6, program, in_base=Pin(clock, Pin.IN), jmp_pin=Pin(latch, Pin.IN))
        packets = []
        deadline = time.ticks_add(time.ticks_ms(), timeout_ms)
        sm.active(1)
        while len(packets) < frames + 1 and time.ticks_diff(deadline, time.ticks_ms()) > 0:
            if sm.rx_fifo():
                packets.append(sm.get() & 0xffffff)
            else:
                time.sleep_ms(1)
        values = packets[1:] if len(packets) > 1 else []
        result = {"pins": {"latch": latch, "clock": clock, "data": data},
                  "timed_out": len(values) < frames,
                  "frames": [{"raw": value, "controllers": [_controller(value & 0xfff), _controller((value >> 12) & 0xfff)]} for value in values]}
    except BaseException as error:
        failures.append(error)
    finally:
        for action in ((lambda: sm.active(0)) if sm is not None else None,
                       (lambda: rp2.PIO(1).remove_program(program)) if program is not None else None,
                       lambda: setattr(_tt, "mode", RPMode.SAFE)):
            if action is not None:
                try:
                    action()
                except BaseException as error:
                    failures.append(error)
    if len(failures) == 1:
        raise failures[0]
    if failures:
        raise OSError("Gamepad cleanup failed: " + "; ".join(str(error) for error in failures))
    return result

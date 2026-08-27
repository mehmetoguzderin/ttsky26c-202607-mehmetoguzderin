# SPDX-License-Identifier: GPL-3.0-only
"""Stream and verify CH32V003 firmware through Gamepad Pmod IO4.

Derived from psychogenic/pico_ch32v003_prog at
commit df9b2fb429f879ec89247e714ef0fc484f3d07f3.
"""
import sys
import time
import gc
import micropython
import machine
import rp2
from machine import Pin
from ttboard.demoboard import DemoBoard
from ttboard.mode import RPMode

WCH_DM_PART, WCH_DM_CFGR, WCH_DM_SHDWCFGR = 0x7f, 0x7d, 0x7e
OUTSTA, DM_CTRL, DMDATA0, DMDATA1 = 0x5aa50400, 0x10, 0x04, 0x05
DMABSTRACTCS, DMCOMMAND, DMABSTRACTAUTO = 0x16, 0x17, 0x18
DMPROGBUF0, DMPROGBUF1, DMPROGBUF2, DMPROGBUF3 = 0x20, 0x21, 0x22, 0x23
CR_PAGE_PG, CR_BUF_RST, CR_STRT_SET, FLASH_CTLR_MER = 0x00010000, 0x00080000, 0x40, 0x0004
FLASH_STATR_WRPRTERR = 0x10
PIO0_BASE, SM1_EXECCTRL, SIDE_PINDIR = 0x50200000, 0xe4, 29
_FLASH_BASE, _MAX_IMAGE = 0x08000000, 16 * 1024
_tt = DemoBoard.get()


def _raise_failures(failures):
    if len(failures) == 1:
        raise failures[0]
    if failures:
        raise OSError("Gamepad programming and cleanup failed: " + "; ".join(str(error) for error in failures))


@rp2.asm_pio(set_init=rp2.PIO.OUT_HIGH, out_init=rp2.PIO.OUT_HIGH,
             sideset_init=rp2.PIO.OUT_HIGH, autopush=True)
def _singlewire():
    wrap_target()
    label("start")
    set(pins, 1).side(1)
    pull().side(1)[1]
    set(pins, 0).side(1)
    out(y, 24).side(1)
    set(pins, 1).side(1)[2]
    set(y, 0).side(1)
    label("addr")
    set(pins, 0).side(1)
    out(x, 1).side(1)
    jmp(x_not_y, "addr_zero").side(1)
    nop().side(1)[7]
    label("addr_zero")
    set(pins, 1).side(1)
    jmp(not_osre, "addr").side(1)[3]
    jmp(x_not_y, "write").side(1)
    set(pins, 1).side(1)
    set(x, 31).side(1)
    label("read")
    set(pins, 0).side(1)
    set(pins, 1).side(1)
    set(pins, 0).side(0)[8]
    in_(pins, 1).side(0)
    set(pins, 1).side(1)
    jmp(x_dec, "read").side(0)[1]
    set(pins, 1).side(1)[6]
    jmp("start").side(1)[10]
    label("write")
    pull().side(1)[1]
    label("write_loop")
    set(pins, 0).side(1)
    out(x, 1).side(1)
    jmp(x_not_y, "data_zero").side(1)
    nop().side(1)[7]
    label("data_zero")
    set(pins, 1).side(1)[2]
    jmp(not_osre, "write_loop").side(1)[2]
    set(pins, 1).side(1)[6]
    jmp("start").side(1)[10]
    wrap()


def _raw_pin():
    raw = _tt.pins.ui_in3.raw_pin
    return raw if hasattr(raw, "init") else Pin(raw)


class _CH32:
    def __init__(self):
        self.pin, self.sm = None, None
        try:
            self.pin = _raw_pin()
            self.pin.init(Pin.IN, pull=Pin.PULL_UP)
            self.sm = rp2.StateMachine(1, _singlewire, freq=12000000,
                                       sideset_base=self.pin, out_base=self.pin,
                                       set_base=self.pin, in_base=self.pin)
            self.sm.active(0)
            machine.mem32[PIO0_BASE + SM1_EXECCTRL] |= 1 << SIDE_PINDIR
            self.mode, self.pointer, self.delay = 0, 0, 60
        except BaseException as setup_error:
            failures = [setup_error]
            if self.sm is not None:
                try:
                    self.sm.active(0)
                except BaseException as error:
                    failures.append(error)
            if self.pin is not None:
                try:
                    self.pin.init(Pin.IN, pull=Pin.PULL_UP)
                except BaseException as error:
                    failures.append(error)
            _raise_failures(failures)

    def close(self):
        failures = []
        try:
            self.sm.active(0)
        except BaseException as error:
            failures.append(error)
        try:
            self.pin.init(Pin.IN, pull=Pin.PULL_UP)
        except BaseException as error:
            failures.append(error)
        _raise_failures(failures)

    def write_reg(self, address, data):
        self.sm.put((address << 1) + 1)
        self.sm.put(data)
        self.sm.active(1)
        time.sleep_us(self.delay)
        self.sm.active(0)

    def read_reg(self, address):
        self.sm.put(address << 1)
        self.sm.active(1)
        time.sleep_us(self.delay)
        self.sm.active(0)
        deadline = time.ticks_add(time.ticks_ms(), 250)
        while not self.sm.rx_fifo():
            if time.ticks_diff(deadline, time.ticks_ms()) <= 0:
                raise OSError("programmer response timed out")
        return self.sm.get()

    def enter(self):
        self.write_reg(WCH_DM_SHDWCFGR, OUTSTA)
        self.write_reg(WCH_DM_CFGR, OUTSTA)
        for value in (0x80000001, 0x80000003, 0x80000001, 0x80000001, 0x80000001):
            self.write_reg(DM_CTRL, value)
        self.write_reg(DMDATA0, 0x40022010)
        self.write_reg(DMCOMMAND, 0x0023100c)
        self.write_reg(DMDATA0, CR_PAGE_PG | 0x00040000)
        self.write_reg(DMCOMMAND, 0x0023100d)
        self.write_reg(DMDATA0, 0xe00000f4)
        self.write_reg(DMCOMMAND, 0x00231008)
        self.write_reg(DMDATA0, 0xe00000f8)
        self.write_reg(DMCOMMAND, 0x00231009)
        self.write_reg(DMABSTRACTCS, 7 << 8)
        self.write_reg(DMABSTRACTAUTO, 0)
        self.mode, self.pointer = 0, 0

    def done(self):
        for _ in range(400):
            status = self.read_reg(DMABSTRACTCS)
            if status & (7 << 8):
                raise OSError("CH32 abstract command error 0x%x" % status)
            if not status & (1 << 12):
                return
        raise OSError("CH32 abstract command timed out")

    def write_word(self, address, data):
        if self.mode != 1:
            self.write_reg(DMPROGBUF0, 0x408c4008)
            self.write_reg(DMPROGBUF1, 0x9002c188)
            self.write_reg(DMABSTRACTAUTO, 1)
            self.mode = 1
        self.write_reg(DMDATA1, address)
        self.write_reg(DMDATA0, data)
        self.done()

    def flash_word(self, address, data):
        if address != self.pointer or self.mode != 3:
            self.write_reg(DMDATA1, address)
            self.pointer = address
        if self.mode != 3:
            self.write_reg(DMPROGBUF0, 0x408c4008)
            self.write_reg(DMPROGBUF1, 0x0591c188)
            self.write_reg(DMPROGBUF2, 0xc08cc214)
            self.write_reg(DMPROGBUF3, 0x90029002)
            self.write_reg(DMABSTRACTAUTO, 1)
            self.mode = 3
        self.write_reg(DMDATA0, data)
        self.pointer += 4
        self.done()

    def read_word(self, address):
        if self.mode != 2:
            self.write_reg(DMPROGBUF0, 0x41084008)
            self.write_reg(DMPROGBUF1, 0x9002c088)
            self.write_reg(DMABSTRACTAUTO, 0)
            self.mode = 2
        self.write_reg(DMDATA0, address)
        self.write_reg(DMCOMMAND, (1 << 18) | (1 << 21))
        self.done()
        return self.read_reg(DMDATA1)

    def wait_flash(self):
        status = 1
        for _ in range(400):
            status = self.read_word(0x4002200c)
            if not status & 1:
                break
        self.write_word(0x4002200c, 0)
        if status & FLASH_STATR_WRPRTERR:
            raise OSError("CH32 flash protection error")
        if status & 1:
            raise OSError("CH32 flash timed out")

    def unlock(self):
        if self.read_word(0x40022010) & 0x8080:
            for address, value in ((0x40022004, 0x45670123), (0x40022004, 0xcdef89ab),
                                   (0x40022008, 0x45670123), (0x40022008, 0xcdef89ab),
                                   (0x40022024, 0x45670123), (0x40022024, 0xcdef89ab)):
                self.write_word(address, value)
            if self.read_word(0x40022010) & 0x8080:
                raise OSError("CH32 flash could not be unlocked")

    def erase(self):
        self.write_word(0x40022010, 0)
        self.write_word(0x40022010, FLASH_CTLR_MER)
        self.write_word(0x40022010, CR_STRT_SET | FLASH_CTLR_MER)
        self.wait_flash()
        self.write_word(0x40022010, 0)

    def write64(self, address, data):
        self.write_word(0x40022010, CR_PAGE_PG)
        self.write_word(0x40022010, CR_BUF_RST | CR_PAGE_PG)
        self.write_word(0x40022014, address)
        self.wait_flash()
        for index in range(16):
            self.flash_word(address + index * 4, int.from_bytes(data[index * 4:index * 4 + 4], "little"))
        self.write_word(0x40022010, CR_PAGE_PG | CR_STRT_SET)
        self.wait_flash()

    def reset(self):
        for value in (0x80000001, 0x80000001, 0x00000001, 0x40000001):
            self.write_reg(DM_CTRL, value)


def _read_exact(count):
    data = bytearray()
    while len(data) < count:
        block = sys.stdin.buffer.read(count - len(data))
        if not block:
            raise OSError("binary transfer ended early")
        data.extend(block)
    return data


def gamepad_receive_and_program(total):
    total = int(total)
    if total < 1 or total > _MAX_IMAGE:
        raise ValueError("gamepad firmware must be 1..16384 bytes")
    _tt.mode = RPMode.SAFE
    programmer, result = None, None
    written, interrupt_disabled = 0, False
    failures = []
    try:
        programmer = _CH32()
        programmer.enter()
        programmer.enter()
        part = programmer.read_reg(WCH_DM_PART)
        programmer.unlock()
        programmer.erase()
        micropython.kbd_intr(-1)
        interrupt_disabled = True
        print("__TT_BINARY_READY__")
        try:
            sys.stdout.flush()
        except (AttributeError, OSError):
            pass
        while written < total:
            count = min(64, total - written)
            block = _read_exact(count)
            if count < 64:
                block.extend(b"\xff" * (64 - count))
            address = _FLASH_BASE + written
            programmer.write64(address, block)
            for index in range(16):
                expected = int.from_bytes(block[index * 4:index * 4 + 4], "little")
                if programmer.read_word(address + index * 4) != expected:
                    raise OSError("gamepad verify failed at 0x%08x" % (address + index * 4))
            written += count
            gc.collect()
        programmer.reset()
        result = {"part": "0x%08x" % part, "size": written, "verified": True}
    except BaseException as error:
        failures.append(error)
    if interrupt_disabled:
        try:
            micropython.kbd_intr(3)
        except BaseException as error:
            failures.append(error)
    if programmer is not None:
        try:
            programmer.close()
        except BaseException as error:
            failures.append(error)
    try:
        _tt.mode = RPMode.SAFE
    except BaseException as error:
        failures.append(error)
    _raise_failures(failures)
    return result

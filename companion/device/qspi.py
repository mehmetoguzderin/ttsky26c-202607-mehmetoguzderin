# SPDX-License-Identifier: Apache-2.0
"""QSPI Pmod flash/PSRAM service for TinyTapeout raw REPL."""
import sys
import time
import micropython
from machine import Pin
try:
    import ubinascii as binascii
except ImportError:
    import binascii
from ttboard.demoboard import DemoBoard
from ttboard.mode import RPMode

_tt = DemoBoard.get()
_PAGE = 256
_SECTOR = 4096
_LIMIT = 16 * 1024 * 1024
_FLASH_JEDEC = b"\xef\x40\x18"


def _raw(index):
    return getattr(_tt.pins, "uio%d" % index).raw_pin


def _pin(index, mode, value=None):
    raw = _raw(index)
    pin = raw if hasattr(raw, "init") else Pin(raw)
    if value is None:
        pin.init(mode)
    else:
        try:
            pin.init(mode, value=value)
        except TypeError:
            pin.init(mode)
            pin.value(value)
    return pin


class _Bus:
    def __init__(self):
        _tt.mode = RPMode.SAFE
        self.cs = [_pin(0, Pin.OUT, 1), _pin(6, Pin.OUT, 1), _pin(7, Pin.OUT, 1)]
        self.mosi = _pin(1, Pin.OUT, 0)
        self.miso = _pin(2, Pin.IN)
        self.clk = _pin(3, Pin.OUT, 0)
        self.extra = [_pin(4, Pin.IN), _pin(5, Pin.IN)]

    def select(self, device):
        for pin in self.cs:
            pin.value(1)
        self.clk.value(0)
        self.cs[device].value(0)

    def release(self):
        for pin in self.cs:
            pin.value(1)
        self.clk.value(0)

    def transfer(self, output, read=True):
        result = bytearray(len(output)) if read else None
        for pos, value in enumerate(output):
            incoming = 0
            for bit in (0x80, 0x40, 0x20, 0x10, 8, 4, 2, 1):
                self.mosi.value(1 if value & bit else 0)
                self.clk.value(1)
                incoming = (incoming << 1) | self.miso.value()
                self.clk.value(0)
            if read:
                result[pos] = incoming
        return result

    def command(self, device, prefix, read=0, data=None):
        self.select(device)
        try:
            self.transfer(prefix, False)
            if data is not None:
                self.transfer(data, False)
                return None
            return self.transfer(bytes(read), True) if read else bytearray()
        finally:
            self.release()


class _Memory:
    def __init__(self, bus, device=0):
        self.bus, self.device = bus, device

    @staticmethod
    def address(value):
        return bytes(((value >> 16) & 255, (value >> 8) & 255, value & 255))

    def command(self, value):
        self.bus.command(self.device, bytes((value,)))

    def read(self, offset, length):
        return self.bus.command(self.device, b"\x03" + self.address(offset), int(length))

    def write(self, offset, data):
        self.bus.command(self.device, b"\x02" + self.address(offset), data=data)


class _Flash(_Memory):
    def status(self):
        return self.bus.command(0, b"\x05", 1)[0]

    def status2(self):
        return self.bus.command(0, b"\x35", 1)[0]

    def ready(self, timeout_ms=120000):
        deadline = time.ticks_add(time.ticks_ms(), timeout_ms)
        while self.status() & 1:
            if time.ticks_diff(deadline, time.ticks_ms()) <= 0:
                raise OSError("flash timed out")
            time.sleep_ms(1)
        if self.status2() & 0x80:
            raise OSError("flash operation is suspended; refusing to modify or reset it")

    def identify(self):
        jedec = self.bus.command(0, b"\x9f", 3)
        if jedec != _FLASH_JEDEC:
            raise OSError("expected W25Q128JV JEDEC ef4018, got " + binascii.hexlify(jedec).decode())
        code = jedec[2] if len(jedec) == 3 else 0
        capacity = (1 << code) if 16 <= code <= 24 else None
        return {"jedec": binascii.hexlify(jedec).decode(), "capacity": min(capacity, _LIMIT) if capacity else None}

    def erase_sector(self, offset):
        self.ready()
        self.command(0x06)
        self.bus.command(0, b"\x20" + self.address(offset))
        self.ready()

    def program(self, offset, data, verify=True):
        data = memoryview(data)
        done = 0
        while done < len(data):
            self.ready()
            room = _PAGE - ((offset + done) & (_PAGE - 1))
            block = bytes(data[done:done + min(room, len(data) - done)])
            self.command(0x06)
            self.write(offset + done, block)
            self.ready()
            if verify and self.read(offset + done, len(block)) != block:
                raise OSError("flash verify failed at 0x%06x" % (offset + done))
            done += len(block)


def _range(offset, length):
    offset, length = int(offset), int(length)
    if offset < 0 or length < 0 or offset + length > _LIMIT:
        raise ValueError("range exceeds 24-bit flash address space")
    return offset, length


def _prepare():
    return _Bus()


def qspi_close():
    failures = []
    for index in range(8):
        try:
            _pin(index, Pin.IN)
        except BaseException as error:
            failures.append(error)
    try:
        _tt.mode = RPMode.SAFE
    except BaseException as error:
        failures.append(error)
    if len(failures) == 1:
        raise failures[0]
    if failures:
        raise OSError("QSPI cleanup failed: " + "; ".join(str(error) for error in failures))
    return {"safe": True}


def _complete(result, failures, restore_interrupt=False):
    if restore_interrupt:
        try:
            micropython.kbd_intr(3)
        except BaseException as error:
            failures.append(error)
    try:
        qspi_close()
    except BaseException as error:
        failures.append(error)
    if len(failures) == 1:
        raise failures[0]
    if failures:
        raise OSError("QSPI operation and cleanup failed: " + "; ".join(str(error) for error in failures))
    return result


def _edge_copy(flash, offset, length):
    first = offset & ~(_SECTOR - 1)
    end = offset + length
    last = (end + _SECTOR - 1) & ~(_SECTOR - 1)
    prefix = flash.read(first, offset - first) if offset > first else b""
    suffix = flash.read(end, last - end) if end < last else b""
    return first, last, prefix, suffix


def qspi_detect():
    failures, result = [], None
    try:
        bus = _prepare()
        flash = _Flash(bus)
        result = flash.identify()
        result["pins"] = {"flash_cs": 0, "mosi": 1, "miso": 2, "clock": 3, "psram_a_cs": 6, "psram_b_cs": 7}
    except BaseException as error:
        failures.append(error)
    return _complete(result, failures)


def qspi_read(offset, length):
    offset, length = _range(offset, min(int(length), 4096))
    failures, result = [], None
    try:
        bus = _prepare()
        flash = _Flash(bus); flash.identify()
        data = flash.read(offset, length)
        result = {"offset": offset, "length": len(data), "data": binascii.b2a_base64(data).decode().strip()}
    except BaseException as error:
        failures.append(error)
    return _complete(result, failures)


def qspi_erase(offset, length):
    offset, length = _range(offset, length)
    if not length:
        return {"offset": offset, "length": 0}
    failures, result = [], None
    try:
        bus = _prepare()
        flash = _Flash(bus)
        flash.identify()
        first, last, prefix, suffix = _edge_copy(flash, offset, length)
        for address in range(first, last, _SECTOR):
            flash.erase_sector(address)
        if prefix:
            flash.program(first, prefix)
        if suffix:
            flash.program(offset + length, suffix)
        result = {"offset": offset, "length": length, "sectors": (last - first) // _SECTOR, "preserved": len(prefix) + len(suffix)}
    except BaseException as error:
        failures.append(error)
    return _complete(result, failures)


def _read_exact(count):
    data = bytearray()
    while len(data) < count:
        block = sys.stdin.buffer.read(count - len(data))
        if not block:
            raise OSError("binary transfer ended early")
        data.extend(block)
    return data


def qspi_receive(offset, total):
    offset, total = _range(offset, total)
    if total <= 0:
        raise ValueError("binary must not be empty")
    received, interrupt_disabled = 0, False
    failures, result = [], None
    try:
        bus = _prepare()
        flash = _Flash(bus)
        flash.identify()
        first, last, prefix, suffix = _edge_copy(flash, offset, total)
        for address in range(first, last, _SECTOR):
            flash.erase_sector(address)
        if prefix:
            flash.program(first, prefix)
        if suffix:
            flash.program(offset + total, suffix)
        micropython.kbd_intr(-1)
        interrupt_disabled = True
        print("__TT_BINARY_READY__")
        try:
            sys.stdout.flush()
        except (AttributeError, OSError):
            pass
        while received < total:
            block = _read_exact(min(_PAGE, total - received))
            flash.program(offset + received, block)
            received += len(block)
        result = {"offset": offset, "size": received, "verified": True, "preserved": len(prefix) + len(suffix)}
    except BaseException as error:
        failures.append(error)
    return _complete(result, failures, interrupt_disabled)


def qspi_psram_test(chip="A", length=4096):
    raise RuntimeError("direct PSRAM test disabled: software GPIO cannot guarantee the 8 us CE-low limit")

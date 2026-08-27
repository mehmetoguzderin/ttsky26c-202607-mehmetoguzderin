# SPDX-License-Identifier: Apache-2.0
"""Optional dedicated break-before-make Pmod selector controller."""
import sys
import time
from machine import Pin

SELECT_PIN = 0       # 0 = ASIC, 1 = FPGA
OUTPUT_ENABLE_PIN = 1  # active-low; fit an external pull-up
_SETTLE_MS = 10
select = Pin(SELECT_PIN, Pin.OUT, value=0)
enable_n = Pin(OUTPUT_ENABLE_PIN, Pin.OUT, value=1)
target = "SAFE"


def report(token=None):
    print("TARGET", target, token if token is not None else "")


def apply(value, token=None):
    global target
    value = value.upper()
    enable_n.value(1)
    time.sleep_ms(_SETTLE_MS)
    if value == "SAFE":
        target = value
    elif value in ("ASIC", "FPGA"):
        select.value(1 if value == "FPGA" else 0)
        time.sleep_ms(_SETTLE_MS)
        enable_n.value(0)
        target = value
    else:
        raise ValueError("expected SAFE, ASIC, FPGA, or STATUS")
    report(token)


def process(line):
    global target
    parts = line.strip().upper().split()
    command = parts[0] if parts else ""
    token = parts[1] if len(parts) == 2 and parts[1].isdigit() else None
    try:
        if command == "SAFE" and len(parts) == 1:
            apply(command)
        elif len(parts) != 2 or token is None:
            raise ValueError("expected COMMAND TOKEN")
        elif command == "STATUS":
            report(token)
        else:
            apply(command, token)
        flush = getattr(sys.stdout, "flush", None)
        if flush:
            flush()
    except Exception as error:
        # A lost acknowledgement makes the physical route state ambiguous.
        # Disconnect it before attempting any further serial reporting.
        enable_n.value(1)
        target = "SAFE"
        print("ERROR", token if token is not None else "-", error)
        flush = getattr(sys.stdout, "flush", None)
        if flush:
            flush()


def serve():
    global target
    primary = None
    try:
        print("TARGET SAFE")
        while True:
            line = sys.stdin.readline()
            if not line:
                time.sleep_ms(10)
                continue
            process(line)
    except BaseException as error:
        primary = error

    failures = []
    try:
        enable_n.value(1)
    except BaseException as error:
        failures.append(error)
    target = "SAFE"
    try:
        report()
        flush = getattr(sys.stdout, "flush", None)
        if flush:
            flush()
    except BaseException as error:
        failures.append(error)
    if primary is not None and failures:
        raise OSError("Selector service failed: %s; SAFE shutdown failed: %s" %
                      (primary, "; ".join(str(error) for error in failures)))
    if failures:
        raise OSError("Selector SAFE shutdown failed: " + "; ".join(str(error) for error in failures))
    if primary is not None:
        raise primary


serve()

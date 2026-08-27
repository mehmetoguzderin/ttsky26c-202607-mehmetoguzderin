# SPDX-License-Identifier: Apache-2.0
"""Small raw-REPL API used by the browser companion."""
import os
import sys
import machine
import micropython
try:
    import uerrno as errno
except ImportError:
    import errno
try:
    import ujson as json
except ImportError:
    import json
try:
    import ubinascii as binascii
except ImportError:
    import binascii
try:
    import uhashlib as hashlib
except ImportError:
    try:
        import hashlib
    except ImportError:
        hashlib = None
from ttboard.demoboard import DemoBoard
from ttboard.mode import RPMode

tt = DemoBoard.get()


def _error_code(error):
    return getattr(error, "errno", error.args[0] if error.args else None)


def _missing(error):
    return _error_code(error) == errno.ENOENT


def _remove_if_exists(path):
    try:
        os.remove(path)
    except OSError as error:
        if not _missing(error):
            raise


def _flush():
    try:
        sys.stdout.flush()
    except (AttributeError, OSError):
        pass


def cp_json(value):
    print("__TT_JSON__" + json.dumps(value))
    _flush()
    return value


def _text(value):
    try:
        return str(value)
    except Exception:
        return "unknown"


def _attempt(failures, action):
    try:
        action()
    except BaseException as error:
        failures.append(error)


def _raise_failures(failures, message):
    if len(failures) == 1:
        raise failures[0]
    if failures:
        raise OSError(message + ": " + "; ".join(_text(error) for error in failures))


def _version():
    for path in ("/VERSION", "VERSION"):
        try:
            with open(path, "r") as handle:
                return handle.read().strip()
        except OSError as error:
            if not _missing(error):
                raise
    for name in ("version", "fw_version", "firmware_version"):
        if hasattr(tt, name):
            return _text(getattr(tt, name))
    return "unknown"


def _enabled():
    try:
        enabled = tt.shuttle.enabled
        return getattr(enabled, "name", _text(enabled)) if enabled else None
    except AttributeError:
        return None


def _timing_sensitive_project():
    return _enabled() == "tt_um_ttsky26c_vga_qspi"


def _control_mode():
    default = getattr(tt, "default_mode", RPMode.ASIC_RP_CONTROL)
    manual = getattr(RPMode, "ASIC_MANUAL_INPUTS", RPMode.ASIC_RP_CONTROL)
    return default if default in (RPMode.ASIC_RP_CONTROL, manual) else RPMode.ASIC_RP_CONTROL


def cp_probe():
    board = {}
    for name in ("demoboard_version", "board_version", "board_type", "carrier", "chip"):
        if hasattr(tt, name):
            board[name] = _text(getattr(tt, name))
    return {
        "firmware": _version(), "board": board, "project": _enabled(),
        "mode": _text(getattr(tt, "mode", "unknown")),
        "default_mode": _text(getattr(tt, "default_mode", "unknown")),
        "has_bitstreams": cp_exists("/bitstreams"), "bridge": 1,
    }


def cp_safe():
    failures = []
    def reset_and_clock():
        tt.reset_project(True)
        tt.clock_project_once()
    _attempt(failures, reset_and_clock)
    _attempt(failures, lambda: tt.clock_project_stop())
    _attempt(failures, lambda: setattr(tt.uio_oe_pico, "value", 0))
    _attempt(failures, lambda: setattr(tt, "mode", RPMode.SAFE))
    _raise_failures(failures, "Project SAFE transition failed")
    return {"safe": True}


def _rollback_to_safe(primary, message):
    try:
        cp_safe()
    except BaseException as safe_error:
        raise OSError("%s: %s; SAFE rollback failed: %s" %
                      (message, _text(primary), _text(safe_error)))
    raise primary


def cp_release():
    try:
        tt.mode = _control_mode()
        tt.reset_project(True)
        tt.clock_project_once()
        tt.reset_project(False)
    except BaseException as release_error:
        try:
            cp_safe()
        except BaseException as safe_error:
            raise OSError("Project release failed: %s; SAFE rollback failed: %s" %
                          (_text(release_error), _text(safe_error)))
        raise
    return {"released": True}


def cp_enable(name, clock_hz=0):
    clock_hz = int(clock_hz)
    if name == "tt_um_ttsky26c_vga_qspi" and clock_hz not in (0, 25175000):
        raise ValueError("tt_um_ttsky26c_vga_qspi requires exactly 25175000 Hz")
    cp_safe()
    try:
        tt.mode = _control_mode()
        tt.reset_project(True)
        design = getattr(tt.shuttle, name, None)
        if design is None and hasattr(tt.shuttle, "get"):
            design = tt.shuttle.get(name)
        if design is not None and hasattr(design, "enable"):
            design.enable()
        elif hasattr(tt.shuttle, "enable"):
            tt.shuttle.enable(name)
        else:
            raise ValueError("project not present on this shuttle")
        tt.clock_project_once()
        if clock_hz:
            tt.clock_project_PWM(clock_hz)
        tt.reset_project(False)
    except BaseException as enable_error:
        try:
            cp_safe()
        except BaseException as safe_error:
            raise OSError("Project enable failed: %s; SAFE rollback failed: %s" %
                          (_text(enable_error), _text(safe_error)))
        raise
    return {"project": _enabled(), "clock_hz": int(clock_hz)}


def cp_projects(limit=512):
    values = []
    try:
        candidates = tt.shuttle.projects.all
    except AttributeError:
        try:
            candidates = tt.shuttle.designs
            candidates = candidates.values() if hasattr(candidates, "values") else candidates
        except AttributeError:
            candidates = ()
    for design in candidates:
        name = getattr(design, "name", None)
        if name:
            values.append(name)
        if len(values) >= int(limit):
            break
    return {"enabled": _enabled(), "projects": values}


def cp_clock(hz):
    hz = int(hz)
    if _timing_sensitive_project() and hz not in (0, 25175000):
        raise ValueError("tt_um_ttsky26c_vga_qspi requires exactly 25175000 Hz")
    if not hz:
        cp_safe()
        return {"clock_hz": 0, "safe": True}
    try:
        tt.clock_project_PWM(hz)
    except BaseException as clock_error:
        _rollback_to_safe(clock_error, "Project clock update failed")
    return {"clock_hz": hz}


def cp_tick(count=1):
    count = int(count)
    if count < 1 or count > 100000:
        raise ValueError("invalid tick count")
    if _timing_sensitive_project():
        raise ValueError("manual ticks are unsafe for tt_um_ttsky26c_vga_qspi")
    try:
        for _ in range(count):
            tt.clock_project_once()
    except BaseException as tick_error:
        _rollback_to_safe(tick_error, "Project clock tick failed")
    return {"ticks": count}


def cp_reset(held):
    held = bool(held)
    try:
        if not held:
            tt.reset_project(True)
            tt.clock_project_once()
        tt.reset_project(held)
    except BaseException as reset_error:
        _rollback_to_safe(reset_error, "Project reset update failed")
    return {"reset": held}


def cp_io(ui, uio, oe):
    cp_safe()
    try:
        tt.mode = _control_mode()
        tt.ui_in.value = int(ui) & 0xff
        # Set output data before enabling any RP2040-driven bidirectional pin.
        tt.uio_in.value = int(uio) & 0xff
        tt.uio_oe_pico.value = int(oe) & 0xff
        return cp_ports()
    except BaseException as io_error:
        try:
            cp_safe()
        except BaseException as safe_error:
            raise OSError("Manual I/O failed: %s; SAFE rollback failed: %s" %
                          (_text(io_error), _text(safe_error)))
        raise


def cp_ports():
    def value(name):
        try:
            return int(getattr(tt, name).value)
        except (AttributeError, TypeError, ValueError):
            try:
                return int(getattr(tt, name))
            except (AttributeError, TypeError, ValueError):
                return None
    result = {name: value(name) for name in ("ui_in", "uo_out", "uio_in", "uio_out")}
    result["uio_oe"] = value("uio_oe_pico")
    return result


def cp_exists(path):
    try:
        os.stat(path)
        return True
    except OSError as error:
        if not _missing(error):
            raise
        return False


def cp_stat(path):
    stat = os.stat(path)
    return {"path": path, "size": stat[6], "mode": stat[0]}


def cp_list(path="/"):
    result = []
    for entry in os.ilistdir(path):
        name, kind = entry[0], entry[1]
        child = (path.rstrip("/") + "/" + name) or "/"
        result.append({"name": name, "path": child, "directory": bool(kind & 0x4000),
                       "size": None if kind & 0x4000 else os.stat(child)[6]})
    result.sort(key=lambda item: (not item["directory"], item["name"]))
    return result


def cp_walk(path="/", depth=8, limit=256):
    depth, limit = int(depth), int(limit)
    if depth < 0 or depth > 32 or limit < 1 or limit > 1024:
        raise ValueError("invalid walk bounds")
    files, truncated = [], False
    def visit(current, remaining):
        nonlocal truncated
        if remaining < 0:
            truncated = True
            return
        for item in cp_list(current):
            if item["directory"]:
                visit(item["path"], remaining - 1)
            else:
                if len(files) >= limit:
                    truncated = True
                    return
                files.append({"path": item["path"], "size": item["size"]})
            if truncated:
                return
    if cp_exists(path):
        mode = os.stat(path)[0]
        if mode & 0x4000:
            visit(path, int(depth))
        else:
            files.append(cp_stat(path))
    return {"files": files, "truncated": truncated}


def _mkdirs(path):
    parent = path.rsplit("/", 1)[0]
    current = ""
    for part in parent.split("/"):
        if not part:
            continue
        current += "/" + part
        try:
            os.mkdir(current)
        except OSError as error:
            if _error_code(error) != errno.EEXIST:
                raise


def cp_read(path, offset=0, length=4096):
    with open(path, "rb") as handle:
        handle.seek(int(offset))
        data = handle.read(int(length))
    return {"offset": int(offset), "length": len(data),
            "data": binascii.b2a_base64(data).decode().strip()}


def _read_exact(count):
    data = bytearray()
    stream = sys.stdin.buffer
    while len(data) < count:
        chunk = stream.read(count - len(data))
        if not chunk:
            raise OSError("binary transfer ended early")
        data.extend(chunk)
    return data


def cp_receive(path, total):
    total = int(total)
    if total < 0 or total > 32 * 1024 * 1024:
        raise ValueError("invalid file size")
    _mkdirs(path)
    partial = path + ".part"
    digest = None
    received, interrupt_disabled = 0, False
    failures = []
    try:
        micropython.kbd_intr(-1)
        interrupt_disabled = True
        print("__TT_BINARY_READY__")
        _flush()
        with open(partial, "wb") as handle:
            while received < total:
                block = _read_exact(min(4096, total - received))
                written = handle.write(block)
                if written != len(block):
                    raise OSError("binary file write ended early")
                received += len(block)
        if os.stat(partial)[6] != total:
            raise OSError("binary file size differs after write")
        if hashlib and hasattr(hashlib, "sha256"):
            digest = hashlib.sha256()
            with open(partial, "rb") as handle:
                while True:
                    block = handle.read(4096)
                    if not block:
                        break
                    digest.update(block)
        _remove_if_exists(path)
        os.rename(partial, path)
        if os.stat(path)[6] != total:
            raise OSError("installed file size differs after rename")
    except BaseException as error:
        failures.append(error)
    if failures:
        _attempt(failures, lambda: _remove_if_exists(partial))
    if interrupt_disabled:
        _attempt(failures, lambda: micropython.kbd_intr(3))
    _raise_failures(failures, "Binary receive and cleanup failed")
    return {"path": path, "size": received,
            "sha256": (binascii.hexlify(digest.digest()).decode() if digest else None)}


def cp_remove(path):
    os.remove(path)
    return {"removed": path}


def cp_hil(source):
    scope = {"tt": tt, "machine": machine, "result": None}
    exec(source, scope)
    return scope.get("result") if scope.get("result") is not None else {"ok": True, "ports": cp_ports()}


def cp_factory_test():
    test = getattr(tt, "factory_test", None)
    if not callable(test):
        raise RuntimeError("factory test is not exposed by this firmware")
    return test()


def cp_reset_board():
    cp_safe()
    print("__TT_RESETTING__")
    _flush()
    machine.reset()
    raise OSError("board reset returned unexpectedly")

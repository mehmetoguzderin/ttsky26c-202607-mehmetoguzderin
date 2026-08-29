#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Deterministic builder, validator, and localhost server."""
from __future__ import annotations

import argparse
import ast
import binascii
import functools
import hashlib
import http.client
import http.server
import json
import os
from pathlib import Path
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse

COMPANION = Path(__file__).resolve().parents[1]
REPOSITORY = COMPANION.parent
DEFAULT_OUTPUT = COMPANION / "dist"
COPY_TREES = ((COMPANION / "src", Path(".")), (COMPANION / "device", Path("payloads")),
              (COMPANION / "hardware", Path("hardware")), (COMPANION / "legal", Path("legal")))
COPY_FILES = ((COMPANION / "README.md", Path("README.md")),)
REQUIRED = ("index.html", "app.css", "app.js", "project.json", "lib/preview.js", "lib/session.js",
            "payloads/bridge.py", "payloads/qspi.py", "payloads/gamepad_reader.py",
            "payloads/gamepad_program.py", "hardware/selector/main.py", "legal/THIRD_PARTY.md")
REMOTE_URL = re.compile(r"(?i)(?:(?:https?|wss?|ftp):)?//[a-z0-9]")
LICENSE_URL_EXEMPTIONS = {
    "legal/LICENSES/Apache-2.0.txt",
    "legal/LICENSES/GPL-3.0.txt",
}
JSON_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
QUALIFICATION_SCHEMA = "hardware/qualification.schema.json"


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def source_files():
    values = []
    for source, destination in COPY_TREES:
        for path in source.rglob("*"):
            if path.is_file() and "__pycache__" not in path.parts:
                values.append((path, destination / path.relative_to(source)))
    values.extend(COPY_FILES)
    return sorted(values, key=lambda item: item[1].as_posix())


def copy_sources(output: Path) -> dict[str, str]:
    hashes = {}
    for source, relative in source_files():
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        hashes[relative.as_posix()] = digest(target)
    return hashes


def safe_output_path(output: Path) -> Path:
    """Resolve and constrain build output before any destructive operation."""
    resolved = output.expanduser().resolve()
    repository = REPOSITORY.resolve()
    generated = COMPANION / "dist"
    temporary = Path(tempfile.gettempdir()).resolve()

    if resolved == repository or resolved in repository.parents:
        raise ValueError(f"refusing unsafe companion output path: {resolved}")

    in_generated = resolved == generated or generated in resolved.parents
    in_repository = resolved == repository or repository in resolved.parents
    if in_repository and not in_generated:
        raise ValueError(f"refusing unsafe companion output path: {resolved}")

    in_temporary_child = temporary != temporary.parent and temporary in resolved.parents
    if not (in_generated or in_temporary_child):
        raise ValueError(
            f"refusing unsafe companion output path: {resolved}; "
            f"use {generated} or a child of {temporary}"
        )
    return resolved


def validate_project_assets() -> None:
    project = json.loads((COMPANION / "src/project.json").read_text(encoding="utf-8"))
    if project.get("clockHz") != 25_175_000:
        raise RuntimeError("project.json clockHz must be exactly 25175000")
    if (COMPANION / "src/demo-config.bin").read_bytes()[:5] != b"TTD1\x2a":
        raise RuntimeError("demo-config.bin must contain TTD1 followed by color 0x2a")


def build(output: Path = DEFAULT_OUTPUT) -> Path:
    validate_project_assets()
    output = safe_output_path(output)
    with tempfile.TemporaryDirectory(prefix="tt-companion-build-") as temporary:
        stage = Path(temporary) / "site"
        stage.mkdir()
        hashes = copy_sources(stage)
        source_hash = hashlib.sha256()
        for name, value in sorted(hashes.items()):
            source_hash.update(name.encode() + b"\0" + value.encode() + b"\n")
        manifest = {"schema": 1, "source_sha256": source_hash.hexdigest(), "files": hashes}
        (stage / "build.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        missing = [name for name in REQUIRED if not (stage / name).is_file()]
        if missing:
            raise RuntimeError("build missing: " + ", ".join(missing))
        if output.exists():
            shutil.rmtree(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(stage, output)
    return output


def tree_hashes(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): digest(path) for path in sorted(root.rglob("*")) if path.is_file()}


def expected_source_hashes() -> dict[str, str]:
    pairs = source_files()
    names = [relative.as_posix() for _, relative in pairs]
    if len(names) != len(set(names)):
        duplicates = sorted({name for name in names if names.count(name) > 1})
        raise RuntimeError(f"companion sources collide in the build: {duplicates}")
    return {relative.as_posix(): digest(source) for source, relative in pairs}


def manifest_source_hash(hashes: dict[str, str]) -> str:
    value = hashlib.sha256()
    for name, file_hash in sorted(hashes.items()):
        value.update(name.encode() + b"\0" + file_hash.encode() + b"\n")
    return value.hexdigest()


def validate_build(site: Path) -> None:
    expected = expected_source_hashes()
    actual = tree_hashes(site)
    expected_files = set(expected) | {"build.json"}
    if set(actual) != expected_files:
        raise RuntimeError(
            "companion build file set differs: "
            f"missing={sorted(expected_files - set(actual))}, extra={sorted(set(actual) - expected_files)}"
        )
    symlinks = sorted(path.relative_to(site).as_posix() for path in site.rglob("*") if path.is_symlink())
    if symlinks:
        raise RuntimeError(f"companion build contains symlinks: {symlinks}")
    observed_files = {name: actual[name] for name in expected}
    if observed_files != expected:
        changed = sorted(name for name in expected if observed_files.get(name) != expected[name])
        raise RuntimeError(f"companion build differs from its sources: {changed}")
    try:
        manifest = json.loads((site / "build.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError(f"companion build manifest is invalid: {error}") from error
    if not isinstance(manifest, dict) or set(manifest) != {"schema", "source_sha256", "files"}:
        raise RuntimeError("companion build manifest has an unexpected structure")
    if isinstance(manifest.get("schema"), bool) or manifest.get("schema") != 1:
        raise RuntimeError("companion build manifest schema is not 1")
    if manifest.get("files") != expected:
        raise RuntimeError("companion build manifest file hashes are incorrect")
    if manifest.get("source_sha256") != manifest_source_hash(expected):
        raise RuntimeError("companion build manifest source hash is incorrect")


def validate_no_remote_urls(site: Path) -> None:
    for path in sorted(item for item in site.rglob("*") if item.is_file()):
        relative = path.relative_to(site).as_posix()
        if relative in LICENSE_URL_EXEMPTIONS:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if relative == QUALIFICATION_SCHEMA:
            try:
                schema = json.loads(text)
            except json.JSONDecodeError as error:
                raise RuntimeError(f"companion qualification schema is invalid: {error}") from error
            if not isinstance(schema, dict) or schema.get("$schema") != JSON_SCHEMA_DIALECT:
                raise RuntimeError("companion qualification schema has an unexpected dialect")
            # The dialect URI is a JSON Schema identifier, not a runtime fetch.
            # Remove only that parsed top-level value before enforcing the
            # companion's otherwise absolute offline-URL policy.
            schema["$schema"] = "draft-2020-12"
            text = json.dumps(schema, sort_keys=True)
        match = REMOTE_URL.search(text)
        if match:
            line = text.count("\n", 0, match.start()) + 1
            raise RuntimeError(f"companion build contains a remote URL: {relative}:{line}")


def test_loopback_server(site: Path) -> None:
    expected_headers = {
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "serial=(self)",
        "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'",
    }
    handler = functools.partial(Handler, directory=str(site))
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, name="tt-companion-http-test", daemon=True)
        thread.start()
        try:
            targets = [("/", site / "index.html")]
            targets.extend(("/" + urllib.parse.quote(name, safe="/"), site / name)
                           for name in sorted(tree_hashes(site)))
            for request_path, expected in targets:
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    connection.request("GET", request_path)
                    response = connection.getresponse()
                    body = response.read()
                    if response.status != 200:
                        raise RuntimeError(f"companion server returned {response.status} for {request_path}")
                    if body != expected.read_bytes():
                        raise RuntimeError(f"companion server returned incorrect bytes for {request_path}")
                    wrong = {name: (response.getheader(name), value) for name, value in expected_headers.items()
                             if response.getheader(name) != value}
                    if wrong:
                        raise RuntimeError(f"companion server security headers differ for {request_path}: {wrong}")
                finally:
                    connection.close()
        finally:
            server.shutdown()
            thread.join(timeout=5)
        if thread.is_alive():
            raise RuntimeError("companion loopback server did not stop")


def run(command: list[str]) -> None:
    subprocess.run(command, cwd=REPOSITORY, check=True)


def validate_payloads() -> None:
    expected = {
        "qspi.py": {"qspi_detect", "qspi_read", "qspi_erase", "qspi_receive", "qspi_psram_test", "qspi_close"},
        "gamepad_reader.py": {"gamepad_sample"},
        "gamepad_program.py": {"gamepad_receive_and_program"},
        "bridge.py": {"cp_safe", "cp_release", "cp_receive", "cp_walk", "cp_hil", "cp_reset_board"},
    }
    for name, functions in expected.items():
        path = COMPANION / "device" / name
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        present = {node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
        missing = functions - present
        if missing:
            raise RuntimeError(f"{name} missing payload API: {sorted(missing)}")
        if name == "bridge.py":
            safety = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "cp_safe")
            safety_calls = [getattr(node.func, "id", None) for node in ast.walk(safety) if isinstance(node, ast.Call)]
            if safety_calls.count("_attempt") != 4 or "_raise_failures" not in safety_calls:
                raise RuntimeError("bridge.py cp_safe must attempt and report every safety action")
            release = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "cp_release")
            if not any(isinstance(node, ast.ExceptHandler) and
                       any(isinstance(call, ast.Call) and getattr(call.func, "id", None) == "cp_safe" for call in ast.walk(node))
                       for node in ast.walk(release)):
                raise RuntimeError("bridge.py cp_release must roll back to SAFE on failure")
            enable = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "cp_enable")
            if not any(isinstance(node, ast.ExceptHandler) and
                       any(isinstance(call, ast.Call) and getattr(call.func, "id", None) == "cp_safe" for call in ast.walk(node))
                       for node in ast.walk(enable)):
                raise RuntimeError("bridge.py cp_enable must roll back to SAFE on failure")
            manual_io = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "cp_io")
            if not any(isinstance(node, ast.ExceptHandler) and
                       any(isinstance(call, ast.Call) and getattr(call.func, "id", None) == "cp_safe" for call in ast.walk(node))
                       for node in ast.walk(manual_io)):
                raise RuntimeError("bridge.py cp_io must roll back to SAFE on failure")
            for function in ("cp_clock", "cp_tick", "cp_reset"):
                control = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == function)
                if not any(isinstance(call, ast.Call) and getattr(call.func, "id", None) == "_rollback_to_safe"
                           for call in ast.walk(control)):
                    raise RuntimeError(f"bridge.py {function} must roll back to SAFE on failure")
        if name == "qspi.py":
            close = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "qspi_close")
            if any(isinstance(node, ast.Pass) for node in ast.walk(close)) or not any(isinstance(node, ast.Raise) for node in ast.walk(close)):
                raise RuntimeError("qspi.py qspi_close must attempt every cleanup and propagate failures")
        cleanup = {"bridge.py": {"cp_receive": {"_remove_if_exists", "kbd_intr"}},
                   "qspi.py": {"qspi_receive": {"kbd_intr", "_complete"}},
                   "gamepad_program.py": {"gamepad_receive_and_program": {"kbd_intr", "close"}}}.get(name, {})
        for function, required in cleanup.items():
            definition = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == function)
            calls = {getattr(node.func, "id", getattr(node.func, "attr", None)) for node in ast.walk(definition) if isinstance(node, ast.Call)}
            missing_cleanup = required - calls
            if missing_cleanup:
                raise RuntimeError(f"{name} {function} lacks cleanup: {sorted(missing_cleanup)}")
            aggregator = "_complete" if name == "qspi.py" else "_raise_failures"
            if aggregator not in calls:
                raise RuntimeError(f"{name} {function} must aggregate primary and cleanup failures")
        if name == "qspi.py":
            for node in tree.body:
                call = node.value if isinstance(node, ast.Expr) else None
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == "_prepare":
                    raise RuntimeError("qspi.py must not acquire pins during import")
        if name == "gamepad_reader.py":
            sample = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "gamepad_sample")
            if any(isinstance(node, ast.Pass) for node in ast.walk(sample)) or not any(isinstance(node, ast.Raise) for node in ast.walk(sample)):
                raise RuntimeError("gamepad_reader.py must report state-machine, PIO, and SAFE cleanup failures")
    reader = (COMPANION / "device/gamepad_reader.py").read_text()
    programmer = (COMPANION / "device/gamepad_program.py").read_text()
    qspi = (COMPANION / "device/qspi.py").read_text()
    for token in ("ui_in4", "ui_in5", "ui_in6", "DemoBoard.get"):
        if token not in reader:
            raise RuntimeError(f"gamepad reader lacks {token}")
    for token in ("ui_in3", "__TT_BINARY_READY__", "verified"):
        if token not in programmer:
            raise RuntimeError(f"gamepad programmer lacks {token}")
    bridge = (COMPANION / "device/bridge.py").read_text()
    for token in ("def _control_mode", "ASIC_MANUAL_INPUTS", "uio_oe_pico", "tt.shuttle.projects", "__TT_RESETTING__"):
        if token not in bridge:
            raise RuntimeError(f"bridge lacks current firmware compatibility token {token}")
    if '"truncated": truncated' not in bridge:
        raise RuntimeError("bridge cp_walk must report traversal truncation")
    for token in ("_pin(0", "_pin(6", "_pin(7", "__TT_BINARY_READY__", "preserved", "_FLASH_JEDEC"):
        if token not in qspi:
            raise RuntimeError(f"QSPI payload lacks {token}")
    psram = next(node for node in ast.parse(qspi).body
                  if isinstance(node, ast.FunctionDef) and node.name == "qspi_psram_test")
    if not psram.body or not isinstance(psram.body[0], ast.Raise):
        raise RuntimeError("unsafe software-timed PSRAM test must fail closed")
    for path in (COMPANION / "src/app.js", COMPANION / "src/lib/session.js"):
        if ".catch(() => {})" in path.read_text():
            raise RuntimeError(f"{path.name} must not discard operation or safety failures")
    if 'if (!results.equal) throw new Error("ASIC and FPGA HIL results differ")' not in (COMPANION / "src/app.js").read_text():
        raise RuntimeError("ASIC/FPGA HIL comparison must fail closed")


def test_bridge_safety() -> None:
    path = COMPANION / "device/bridge.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = {"_text", "_attempt", "_raise_failures", "_control_mode", "_enabled",
             "_timing_sensitive_project", "cp_safe", "_rollback_to_safe",
             "cp_release", "cp_enable", "cp_clock", "cp_tick", "cp_reset", "cp_io", "cp_ports"}
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]

    class Mode:
        SAFE, ASIC_RP_CONTROL, ASIC_MANUAL_INPUTS = "safe", "control", "manual"

    class Board:
        default_mode = Mode.ASIC_RP_CONTROL

        def __init__(self, failures):
            self.events, self.failures, self._mode = [], failures, None
            self.shuttle = self
            self.enabled = None
            board = self
            class OutputEnable:
                @property
                def value(self):
                    return 0
                @value.setter
                def value(self, value):
                    board.event(f"oe:{value}")
            self.uio_oe_pico = OutputEnable()
            class InputValue:
                def __init__(self, name):
                    self.name = name
                    self._value = 0

                @property
                def value(self):
                    return self._value

                @value.setter
                def value(self, value):
                    board.event(f"{self.name}:{value}")
                    self._value = value
            self.ui_in = InputValue("ui")
            self.uio_in = InputValue("uio")
            self.uo_out = InputValue("uo")
            self.uio_out = InputValue("uio_out")

        def event(self, value):
            self.events.append(value)
            if value in self.failures:
                raise OSError(self.failures[value])

        @property
        def mode(self):
            return self._mode

        @mode.setter
        def mode(self, value):
            self.event(f"mode:{value}")
            self._mode = value

        def reset_project(self, held):
            self.event(f"reset:{held}")

        def clock_project_stop(self):
            self.event("clock:stop")

        def clock_project_once(self):
            self.event("clock:once")

        def clock_project_PWM(self, frequency):
            self.event(f"clock:{frequency}")

    board = Board({"reset:True": "reset failed", "clock:stop": "clock stop failed"})
    namespace = {"tt": board, "RPMode": Mode}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)
    try:
        namespace["cp_safe"]()
    except OSError as error:
        if not all(message in str(error) for message in ("reset failed", "clock stop failed")):
            raise RuntimeError("cp_safe lost an aggregated hardware failure") from error
    else:
        raise RuntimeError("cp_safe reported success after a hardware failure")
    if board.events != ["reset:True", "clock:stop", "oe:0", "mode:safe"]:
        raise RuntimeError(f"cp_safe did not attempt every safety action: {board.events}")

    board = Board({"clock:once": "clock release failed", "oe:0": "OE rollback failed"})
    namespace["tt"] = board
    try:
        namespace["cp_release"]()
    except OSError as error:
        if not all(message in str(error) for message in ("clock release failed", "OE rollback failed")):
            raise RuntimeError("cp_release lost release or SAFE rollback failure") from error
    else:
        raise RuntimeError("cp_release reported success after a release failure")
    expected = ["mode:control", "reset:True", "clock:once", "reset:True", "clock:once", "clock:stop", "oe:0", "mode:safe"]
    if board.events != expected:
        raise RuntimeError(f"cp_release did not complete SAFE rollback: {board.events}")

    board = Board({})
    def fail_enable_clock():
        board.event("design:enable")
        board.failures["clock:once"] = "enable clock failed"
    design = type("Design", (), {"enable": lambda self: fail_enable_clock()})()
    board.demo = design
    namespace["tt"] = board
    try:
        namespace["cp_enable"]("demo", 0)
    except OSError as error:
        if "enable clock failed" not in str(error):
            raise RuntimeError("cp_enable lost its primary failure") from error
    else:
        raise RuntimeError("cp_enable reported success after a release failure")
    expected = ["reset:True", "clock:once", "clock:stop", "oe:0", "mode:safe", "mode:control", "reset:True", "design:enable",
                "clock:once", "reset:True", "clock:once", "clock:stop", "oe:0", "mode:safe"]
    if board.events != expected:
        raise RuntimeError(f"cp_enable did not complete SAFE rollback: {board.events}")

    board = Board({})
    board.demo = type("Design", (), {"enable": lambda self: board.event("design:enable")})()
    namespace["tt"] = board
    namespace["cp_enable"]("demo", 0)
    expected = ["reset:True", "clock:once", "clock:stop", "oe:0", "mode:safe", "mode:control", "reset:True",
                "design:enable", "clock:once", "reset:False"]
    if board.events != expected:
        raise RuntimeError(f"cp_enable violated reset-active selection ordering: {board.events}")

    board = Board({"uio:34": "manual data failed"})
    namespace["tt"] = board
    try:
        namespace["cp_io"](17, 34, 255)
    except OSError as error:
        if "manual data failed" not in str(error):
            raise RuntimeError("cp_io lost its primary failure") from error
    else:
        raise RuntimeError("cp_io reported success after a partial I/O update")
    expected = ["reset:True", "clock:once", "clock:stop", "oe:0", "mode:safe", "mode:control", "ui:17", "uio:34",
                "reset:True", "clock:once", "clock:stop", "oe:0", "mode:safe"]
    if board.events != expected:
        raise RuntimeError(f"cp_io did not complete SAFE rollback: {board.events}")

    board = Board({"clock:once": "reset clock failed", "oe:0": "reset OE rollback failed"})
    namespace["tt"] = board
    try:
        namespace["cp_reset"](False)
    except OSError as error:
        if not all(message in str(error) for message in ("reset clock failed", "reset OE rollback failed")):
            raise RuntimeError("cp_reset lost its primary or SAFE rollback failure") from error
    else:
        raise RuntimeError("cp_reset reported success after a partial reset update")
    expected = ["reset:True", "clock:once", "reset:True", "clock:once", "clock:stop", "oe:0", "mode:safe"]
    if board.events != expected:
        raise RuntimeError(f"cp_reset did not complete SAFE rollback: {board.events}")

    board = Board({})
    board.enabled = type("Enabled", (), {"name": "tt_um_ttsky26c_oguz"})()
    namespace["tt"] = board
    try:
        namespace["cp_clock"](12000000)
    except ValueError as error:
        if "exactly 25175000 Hz" not in str(error):
            raise RuntimeError("timing-sensitive clock rejection was unclear") from error
    else:
        raise RuntimeError("timing-sensitive project accepted the wrong clock")
    try:
        namespace["cp_tick"](1)
    except ValueError as error:
        if "manual ticks are unsafe" not in str(error):
            raise RuntimeError("timing-sensitive tick rejection was unclear") from error
    else:
        raise RuntimeError("timing-sensitive project accepted a manual clock tick")
    namespace["cp_clock"](0)
    expected = ["reset:True", "clock:once", "clock:stop", "oe:0", "mode:safe"]
    if board.events != expected:
        raise RuntimeError(f"clock stop did not use the reset-edge SAFE sequence: {board.events}")


def test_bridge_receive_short_write() -> None:
    path = COMPANION / "device/bridge.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = {"_text", "_attempt", "_raise_failures", "cp_receive"}
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    payload = b"short-write-must-fail"
    interrupts = []

    class MicroPython:
        @staticmethod
        def kbd_intr(value):
            interrupts.append(value)

    class ShortWriter:
        def __init__(self, handle):
            self.handle = handle

        def __enter__(self):
            self.handle.__enter__()
            return self

        def __exit__(self, *args):
            return self.handle.__exit__(*args)

        def write(self, block):
            written = max(0, len(block) - 1)
            self.handle.write(block[:written])
            return written

    with tempfile.TemporaryDirectory(prefix="tt-companion-short-write-") as temporary:
        destination = Path(temporary) / "installed.bin"
        destination.write_bytes(b"original")
        real_open = open

        def fake_open(filename, mode="r", *args, **kwargs):
            handle = real_open(filename, mode, *args, **kwargs)
            return ShortWriter(handle) if mode == "wb" else handle

        namespace = {
            "open": fake_open,
            "os": os,
            "micropython": MicroPython,
            "hashlib": hashlib,
            "binascii": binascii,
            "_mkdirs": lambda _path: None,
            "_read_exact": lambda count: payload[:count],
            "_remove_if_exists": lambda filename: Path(filename).unlink(missing_ok=True),
            "_flush": lambda: None,
        }
        exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)
        try:
            namespace["cp_receive"](str(destination), len(payload))
        except OSError as error:
            if "write ended early" not in str(error):
                raise RuntimeError("cp_receive lost its short-write failure") from error
        else:
            raise RuntimeError("cp_receive reported success after a short VFS write")
        if destination.read_bytes() != b"original":
            raise RuntimeError("cp_receive replaced the destination after a short VFS write")
        if destination.with_suffix(destination.suffix + ".part").exists():
            raise RuntimeError("cp_receive retained a partial file after a short VFS write")
        if interrupts != [-1, 3]:
            raise RuntimeError(f"cp_receive did not restore keyboard interrupts: {interrupts}")


def test_gamepad_cleanup() -> None:
    path = COMPANION / "device/gamepad_reader.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names = {"_number", "_program", "_controller", "gamepad_sample"}
    globals_needed = {"_GP_CLOCK", "_GP_LATCH", "_BUTTONS"}
    body = [node for node in tree.body if
            isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id in globals_needed
                                                 for target in node.targets) or
            isinstance(node, ast.FunctionDef) and node.name in names]
    events = []

    class Mode:
        SAFE = "safe"

    class Board:
        def __init__(self):
            self.pins = type("Pins", (), {name: type("BoardPin", (), {"raw_pin": index})()
                                         for index, name in enumerate(("ui_in4", "ui_in5", "ui_in6"), 4)})()
            self.safety = 0

        @property
        def mode(self):
            return Mode.SAFE

        @mode.setter
        def mode(self, value):
            events.append("safe")
            self.safety += 1
            if self.safety > 1:
                raise OSError("SAFE failed")

    class PIO:
        SHIFT_LEFT = 0

        def __init__(self, index):
            self.index = index

        def remove_program(self, program):
            events.append("remove")
            raise OSError("remove failed")

    class Pin:
        IN = 0

        def __init__(self, *args):
            pass

    class StateMachine:
        def __init__(self, *args, **kwargs):
            pass

        def active(self, value):
            events.append(f"active:{value}")
            if not value:
                raise OSError("stop failed")

    class Time:
        ticks_ms = staticmethod(lambda: 0)
        ticks_add = staticmethod(lambda left, right: left + right)
        ticks_diff = staticmethod(lambda left, right: 0)

    rp2 = type("RP2", (), {"PIO": PIO, "asm_pio": staticmethod(lambda **kwargs: lambda function: function)})
    namespace = {"_tt": Board(), "RPMode": Mode, "rp2": rp2, "PIO": PIO, "Pin": Pin,
                 "StateMachine": StateMachine, "time": Time}
    exec(compile(ast.Module(body=body, type_ignores=[]), str(path), "exec"), namespace)
    try:
        namespace["gamepad_sample"](1, 100)
    except OSError as error:
        if not all(message in str(error) for message in ("stop failed", "remove failed", "SAFE failed")):
            raise RuntimeError("gamepad cleanup lost a hardware failure") from error
    else:
        raise RuntimeError("gamepad sample reported success after cleanup failures")
    if events[-3:] != ["active:0", "remove", "safe"]:
        raise RuntimeError(f"gamepad cleanup did not attempt every action: {events}")


def test_qspi_cleanup() -> None:
    path = COMPANION / "device/qspi.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    complete = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "_complete")
    events = []

    class MicroPython:
        @staticmethod
        def kbd_intr(value):
            events.append(f"kbd:{value}")
            raise OSError("interrupt restore failed")

    def close():
        events.append("close")
        raise OSError("pin cleanup failed")

    namespace = {"micropython": MicroPython, "qspi_close": close}
    exec(compile(ast.Module(body=[complete], type_ignores=[]), str(path), "exec"), namespace)
    try:
        namespace["_complete"](None, [OSError("read failed")], True)
    except OSError as error:
        if not all(message in str(error) for message in ("read failed", "interrupt restore failed", "pin cleanup failed")):
            raise RuntimeError("QSPI cleanup lost a primary or cleanup failure") from error
    else:
        raise RuntimeError("QSPI cleanup reported success after multiple failures")
    if events != ["kbd:3", "close"]:
        raise RuntimeError(f"QSPI cleanup did not attempt every action: {events}")
    events.clear()
    try:
        namespace["_complete"](None, [KeyboardInterrupt()], False)
    except BaseException as error:
        if "pin cleanup failed" not in str(error):
            raise RuntimeError("QSPI interrupt cleanup lost its cleanup failure") from error
    else:
        raise RuntimeError("QSPI cleanup swallowed KeyboardInterrupt")
    if events != ["close"]:
        raise RuntimeError("KeyboardInterrupt bypassed QSPI cleanup")


def test_qspi_identity() -> None:
    path = COMPANION / "device/qspi.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    body = [node for node in tree.body if
            isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and
            target.id in {"_LIMIT", "_FLASH_JEDEC"} for target in node.targets) or
            isinstance(node, ast.ClassDef) and node.name in {"_Memory", "_Flash"} or
            isinstance(node, ast.FunctionDef) and node.name == "qspi_psram_test"]
    fake_time = type("FakeTime", (), {
        "ticks_ms": staticmethod(lambda: 0),
        "ticks_add": staticmethod(lambda value, delta: value + delta),
        "ticks_diff": staticmethod(lambda left, right: left - right),
        "sleep_ms": staticmethod(lambda _value: None),
    })
    namespace = {"binascii": binascii, "time": fake_time}
    exec(compile(ast.Module(body=body, type_ignores=[]), str(path), "exec"), namespace)

    class Bus:
        def __init__(self, jedec):
            self.jedec = jedec

        def command(self, *_args, **_kwargs):
            return self.jedec

    exact = namespace["_Flash"](Bus(b"\xef\x40\x18")).identify()
    if exact != {"jedec": "ef4018", "capacity": 16 * 1024 * 1024}:
        raise RuntimeError(f"exact flash JEDEC was not accepted: {exact}")
    try:
        namespace["_Flash"](Bus(b"\x00\x00\x00")).identify()
    except OSError as error:
        if "expected W25Q128JV JEDEC ef4018" not in str(error):
            raise RuntimeError("wrong flash rejection was unclear") from error
    else:
        raise RuntimeError("wrong flash JEDEC was accepted")

    class StatusBus:
        def __init__(self, suspended):
            self.suspended = suspended

        def command(self, _device, prefix, _read=0, **_kwargs):
            if prefix == b"\x05":
                return b"\x00"
            if prefix == b"\x35":
                return b"\x80" if self.suspended else b"\x00"
            return bytearray()

    namespace["_Flash"](StatusBus(False)).ready()
    try:
        namespace["_Flash"](StatusBus(True)).ready()
    except OSError as error:
        if "suspended" not in str(error):
            raise RuntimeError("suspended flash rejection was unclear") from error
    else:
        raise RuntimeError("suspended flash was treated as safe to modify")
    try:
        namespace["qspi_psram_test"]()
    except RuntimeError as error:
        if "8 us CE-low limit" not in str(error):
            raise RuntimeError("disabled PSRAM test rejection was unclear") from error
    else:
        raise RuntimeError("software-timed PSRAM test did not fail closed")


def test_gamepad_program_cleanup() -> None:
    path = COMPANION / "device/gamepad_program.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and
                 node.name in {"_raise_failures", "gamepad_receive_and_program"}]
    events = []

    class Board:
        def __init__(self):
            self.safe_count = 0

        @property
        def mode(self):
            return "safe"

        @mode.setter
        def mode(self, value):
            self.safe_count += 1
            events.append("safe")
            if self.safe_count > 1:
                raise OSError("SAFE cleanup failed")

    class Programmer:
        def enter(self):
            events.append("program")
            raise OSError("program failed")

        def close(self):
            events.append("close")
            raise OSError("programmer close failed")

    namespace = {"_MAX_IMAGE": 16384, "_tt": Board(), "RPMode": type("Mode", (), {"SAFE": "safe"}),
                 "_CH32": Programmer}
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)
    try:
        namespace["gamepad_receive_and_program"](1)
    except OSError as error:
        if not all(message in str(error) for message in ("program failed", "programmer close failed", "SAFE cleanup failed")):
            raise RuntimeError("gamepad programming cleanup lost a failure") from error
    else:
        raise RuntimeError("gamepad programming reported success after multiple failures")
    if events != ["safe", "program", "close", "safe"]:
        raise RuntimeError(f"gamepad programming did not attempt every cleanup: {events}")


def test_selector_protocol() -> None:
    path = COMPANION / "hardware/selector/main.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in {"report", "apply", "process", "serve"}]
    outputs = []

    class Pin:
        def __init__(self, value):
            self.values = [value]

        def value(self, value=None):
            if value is None:
                return self.values[-1]
            self.values.append(value)

    class Stdout:
        def __init__(self):
            self.fail_once = False

        def flush(self):
            if self.fail_once:
                self.fail_once = False
                raise OSError("selector report failed")

    class Stdin:
        def readline(self):
            raise KeyboardInterrupt("selector input interrupted")

    stdout = Stdout()
    namespace = {
        "target": "SAFE", "select": Pin(0), "enable_n": Pin(1), "_SETTLE_MS": 10,
        "time": type("Time", (), {"sleep_ms": staticmethod(lambda _delay: None)}),
        "sys": type("Sys", (), {"stdout": stdout, "stdin": Stdin()}),
        "print": lambda *values: outputs.append(" ".join(str(value) for value in values).rstrip()),
    }
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(path), "exec"), namespace)

    namespace["process"]("ASIC 7")
    if outputs[-1] != "TARGET ASIC 7" or namespace["target"] != "ASIC" or namespace["enable_n"].value() != 0:
        raise RuntimeError("selector did not echo the correlated ASIC command")
    namespace["process"]("SAFE")
    if outputs[-1] != "TARGET SAFE" or namespace["target"] != "SAFE" or namespace["enable_n"].value() != 1:
        raise RuntimeError("selector plain emergency SAFE command failed")
    namespace["process"]("FPGA")
    if not outputs[-1].startswith("ERROR - expected COMMAND TOKEN") or namespace["enable_n"].value() != 1:
        raise RuntimeError("selector accepted an uncorrelated active command")
    stdout.fail_once = True
    namespace["process"]("FPGA 8")
    if namespace["target"] != "SAFE" or namespace["enable_n"].value() != 1 or "selector report failed" not in outputs[-1]:
        raise RuntimeError("selector did not fail SAFE after losing an active-route acknowledgement")
    namespace["apply"]("ASIC", "9")
    try:
        namespace["serve"]()
    except KeyboardInterrupt as error:
        if "selector input interrupted" not in str(error):
            raise RuntimeError("selector shutdown lost the input failure") from error
    else:
        raise RuntimeError("selector service unexpectedly returned after an input interrupt")
    if namespace["target"] != "SAFE" or namespace["enable_n"].value() != 1:
        raise RuntimeError("selector service exit did not deassert output enable")


def test_output_path_safety() -> None:
    sentinel = COMPANION / "tools/companion.py"
    sentinel_hash = digest(sentinel)
    removed = []
    real_rmtree = shutil.rmtree

    def observe_rmtree(path, *args, **kwargs):
        removed.append(Path(path).resolve())
        raise AssertionError(f"unsafe output reached rmtree: {path}")

    with tempfile.TemporaryDirectory(prefix="tt-companion-unsafe-alias-") as temporary:
        alias = Path(temporary) / "companion-source-alias"
        alias.symlink_to(COMPANION, target_is_directory=True)
        shutil.rmtree = observe_rmtree
        try:
            unsafe = (Path(REPOSITORY.anchor), REPOSITORY.parent, REPOSITORY, COMPANION,
                      COMPANION / "src", alias)
            for path in unsafe:
                try:
                    build(path)
                except ValueError as error:
                    if "unsafe companion output path" not in str(error):
                        raise RuntimeError(f"unsafe output rejection was unclear for {path}: {error}") from error
                else:
                    raise RuntimeError(f"unsafe companion output was accepted: {path}")
        finally:
            shutil.rmtree = real_rmtree

    if removed:
        raise RuntimeError(f"unsafe companion outputs reached deletion: {removed}")
    if digest(sentinel) != sentinel_hash:
        raise RuntimeError("unsafe companion output changed a source file")

    if safe_output_path(DEFAULT_OUTPUT) != DEFAULT_OUTPUT:
        raise RuntimeError("default companion dist output was rejected")

    with tempfile.TemporaryDirectory(prefix="tt-companion-safe-output-") as temporary:
        expected = Path(temporary) / "child" / "dist"
        expected.mkdir(parents=True)
        (expected / "stale.txt").write_text("replace me\n", encoding="utf-8")
        actual = build(expected)
        if actual != expected.resolve():
            raise RuntimeError(f"companion build returned the wrong safe output: {actual}")
        if (actual / "stale.txt").exists():
            raise RuntimeError("companion build did not replace an existing safe output")
        validate_build(actual)


def test() -> None:
    validate_project_assets()
    with tempfile.TemporaryDirectory(prefix="tt-companion-pycompile-") as compiled:
        for index, path in enumerate(sorted(COMPANION.rglob("*.py"))):
            if "dist" not in path.parts and "__pycache__" not in path.parts:
                py_compile.compile(str(path), cfile=str(Path(compiled) / f"{index}.pyc"), doraise=True)
    validate_payloads()
    test_bridge_safety()
    test_bridge_receive_short_write()
    test_gamepad_cleanup()
    test_qspi_cleanup()
    test_qspi_identity()
    test_gamepad_program_cleanup()
    test_selector_protocol()
    test_output_path_safety()
    javascript = sorted((COMPANION / "src").rglob("*.js")) + [COMPANION / "tools/js-test.mjs"]
    for path in javascript:
        run(["node", "--check", str(path)])
    run(["node", str(COMPANION / "tools/js-test.mjs")])
    with tempfile.TemporaryDirectory(prefix="tt-companion-test-a-") as first, tempfile.TemporaryDirectory(prefix="tt-companion-test-b-") as second:
        a, b = build(Path(first) / "dist"), build(Path(second) / "dist")
        validate_build(a)
        validate_build(b)
        if tree_hashes(a) != tree_hashes(b):
            raise RuntimeError("companion build is not deterministic")
        validate_no_remote_urls(a)
        schema_path = b / QUALIFICATION_SCHEMA
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        schema["$id"] = "https://example.invalid/must-be-rejected"
        schema_path.write_text(json.dumps(schema, sort_keys=True) + "\n", encoding="utf-8")
        try:
            validate_no_remote_urls(b)
        except RuntimeError as error:
            if "remote URL" not in str(error):
                raise
        else:
            raise RuntimeError("qualification schema remote URL bypassed the offline audit")
        test_loopback_server(a)
    print("Companion tests passed")


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "serial=(self)")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'")
        super().end_headers()

    def log_message(self, format, *args):
        print(format % args)


def serve(host: str, port: int, output: Path) -> None:
    site = build(output)
    handler = functools.partial(Handler, directory=str(site))
    with http.server.ThreadingHTTPServer((host, port), handler) as server:
        address, actual = server.server_address[:2]
        shown = "127.0.0.1" if address in ("0.0.0.0", "::") else address
        print(f"http://{shown}:{actual}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(description=__doc__)
    commands = value.add_subparsers(dest="command")
    build_cmd = commands.add_parser("build")
    build_cmd.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    commands.add_parser("test")
    serve_cmd = commands.add_parser("serve")
    serve_cmd.add_argument("--host", default="127.0.0.1")
    serve_cmd.add_argument("--port", type=int, default=8000)
    serve_cmd.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return value


def main() -> int:
    args = parser().parse_args()
    command = args.command or "serve"
    if command == "build":
        print(build(args.output))
    elif command == "test":
        test()
    else:
        serve(args.host, args.port, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

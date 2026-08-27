#!/usr/bin/env python3
"""Generate one proof-gated, deterministic Tiny Tapeout Verilog artifact."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
DEFAULT_OUTPUT = SRC / "generated.v"
BUILD = ROOT / "build" / "generated"
GDS_BUILD = ROOT / "build" / "gds"
LIBRELANE_ENV = Path("/opt/librelane/env")
TT_TOOLS = Path("/opt/tt")
PDK_VERSION = "8afc8346a57fe1ab7934ba5a6056ea8b43078e71"
OFFICIAL_PRECHECK_PDK_VERSION = "0536d02d875c8f67dd7cca3902ac457e62f20005"
LIBRELANE_VERSION = "3.0.5"
PINNED_PRECHECK_PY_SHA256 = "373d64678888bab22b38bbb3751ecb04293d76a4c2a960766f1825f6e85a8c6a"
PINNED_PRECHECK_MAGIC_DRC_SHA256 = "00a24f87644296c58afbb9866be0fbd509c5ed90a0c1c93f02358203179a45a0"
TT_TILE_ALLOCATION = "1x1"
TT_DIE_BBOX_DBU = (0, 0, 161000, 111520)
TT_CORE_AREA_UM2 = Decimal("16493.3")
VSRC_POINTS_PER_NET = 80
VSRC_MODEL = {
    "VPWR": {
        "x_dbu": (19080, 57950, 96820, 135690),
        "y_dbu": tuple(range(5440, 108801, 5440)),
        "size_dbu": 1600,
        "voltage": Decimal("1.8"),
    },
    "VGND": {
        "x_dbu": (22380, 61250, 100120, 138990),
        "y_dbu": tuple(range(2720, 106081, 5440)),
        "size_dbu": 1600,
        "voltage": Decimal("0.0"),
    },
}
# Limit static rail loss to 5% of the nominal 1.8 V supply.
IR_DROP_LIMIT_V = 0.09
ASIC_UTILIZATION_LIMIT_PCT = 90.0
ASIC_PLACEMENT_DENSITY_LIMIT_PCT = 90.0
WIRE_LENGTH_THRESHOLD_UM = 440.0
FPGA_DEVICE_LOGIC_CELLS = 5280
# Reject 15% LUT or 20% packed-LC use and close P&R 10% above the board clock.
FPGA_LUT4_LIMIT = 792
FPGA_LOGIC_CELL_LIMIT = 1056
FPGA_MAPPED_CELL_TYPES = frozenset(
    {
        "$scopeinfo",
        "SB_CARRY",
        "SB_DFF",
        "SB_DFFE",
        "SB_DFFESR",
        "SB_DFFESS",
        "SB_DFFSR",
        "SB_DFFSS",
        "SB_IO",
        "SB_LUT4",
    }
)
FPGA_TARGET_CLOCK_HZ = 25_175_000
FPGA_TARGET_CLOCK_MHZ = 25.175
FPGA_PLACEMENT_CLOCK_MHZ = 27.6925
FPGA_PLACEMENT_SEED = 4
OSS_CAD_RELEASE = "2026-07-31"
CIRCT_RELEASE = "1.154.0"
BOOTSTRAP_MARKER = "// bootstrap: first native generation commit removes this line.\n"
SUPPORTED_ARCHES = ("amd64", "arm64")
REQUIRED_TOOLS = (
    "yosys", "yosys-abc", "nextpnr-ice40", "iverilog", "vvp", "verilator", "slang",
    "verible-verilog-format", "verible-verilog-syntax", "circt-verilog", "firtool",
    "eqy", "sby", "bitwuzla", "icepack", "iceunpack", "make", "g++", "actionlint",
)
FORMAT_FLAGS = ("--failsafe_success=false", "--verify_convergence", "--column_limit=100", "--indentation_spaces=2", "--wrap_spaces=4")
PORTS = {
    "ui_in": ("input", 8), "uo_out": ("output", 8),
    "uio_in": ("input", 8), "uio_out": ("output", 8),
    "uio_oe": ("output", 8), "ena": ("input", 1),
    "clk": ("input", 1), "rst_n": ("input", 1),
}
TEXT_SUFFIXES = {
    ".c", ".cc", ".cpp", ".css", ".h", ".hpp", ".html", ".js", ".json",
    ".lef", ".loc", ".md", ".mjs", ".py", ".sdc", ".sh", ".sv", ".tcl", ".toml", ".txt",
    ".v", ".yaml", ".yml",
}
TEXT_NAMES = {".gitattributes", ".gitignore", "Dockerfile", "LICENSE", "Makefile"}
SKIP_DIRS = {".git", "build", "runs", "tt_submission", "__pycache__"}
MARKDOWN_INLINE_LINK = re.compile(
    r"!?\[[^\]\n]*\]\(\s*(?:<(?P<angle>[^>\n]+)>|(?P<plain>[^\s)]+))"
)
MARKDOWN_REFERENCE_LINK = re.compile(
    r"^\s*\[[^\]\n]+\]:\s*(?:<(?P<angle>[^>\n]+)>|(?P<plain>\S+))",
    re.M,
)
MARKDOWN_HTML_LINK = re.compile(
    r"\b(?:href|src)\s*=\s*(?:\"(?P<double>[^\"]+)\"|'(?P<single>[^']+)')",
    re.I,
)
GITHUB_WORKFLOW_BADGE = re.compile(
    r"\.\./\.\./actions/workflows/(?P<workflow>[^/]+)/(?:badge\.svg)"
)


class GenerateError(RuntimeError):
    pass


@dataclass
class Candidate:
    recipe: str
    path: Path
    metrics: dict[str, int | float | None] = field(default_factory=dict)
    rejected: str | None = None

    @property
    def data(self) -> bytes:
        return self.path.read_bytes()


@dataclass
class Command:
    returncode: int
    stdout: str
    stderr: str


# Keep this diagnostic-shaped: version, copyright, and help text commonly contain
# the bare words "warning" and "error". Tools with unprefixed diagnostics need a
# tool-specific check at their call site rather than a broader generic expression.
DIAGNOSTIC_LINE = re.compile(
    r"""(?ix)^\s*(?:
        %(?:[A-Z]+warning|warn(?:ing)?|err(?:or)?|fatal)(?:-[A-Z0-9_-]+)?\s*:
      | ABC:\s+(?:warning|error|fatal)\s*:
      | \[(?:[A-Z]+warning|warn(?:ing)?|err(?:or)?|fatal)(?:\s+[^\]]+)?\]\s*:?
      | (?:[A-Z]+warning|warnings?|warn|errors?|err|fatal(?:\s+error)?)\s*:
      | (?:[^:\s]+(?:\[\d+\])?|.+?:\d+(?::\d+)?)\s*:\s*
        (?:[A-Z]+warning|warn(?:ing)?|err(?:or)?|fatal)(?:\[[^\]]+\])?\s*:
      | [1-9]\d*\s+(?:warnings?|errors?)\b
    )"""
)
ZERO_DIAGNOSTIC_SUMMARY = re.compile(
    r"(?ix)^\s*(?:warnings|errors)\s*:\s*0(?:\s+unique\s+messages?,\s*0\s+total)?"
    r"(?:\s*,\s*(?:warnings|errors)\s*:\s*0)*\s*$"
)
ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
TT_DIAGNOSTIC_LINE = re.compile(
    r"^(?:"
    r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} - (?:\S+\s+- )?(?:WARNING|ERROR|CRITICAL)\s+- "
    r"|\s*\[\d{2}:\d{2}:\d{2}\]\s+(?:(?:WARNING|ERROR|CRITICAL)\b|\[(?:W|E|C)\]\s+))"
)

EXPECTED_SKY130_PRECHECKS = (
    "Magic DRC",
    "KLayout FEOL",
    "KLayout BEOL",
    "KLayout offgrid",
    "KLayout pin label overlapping drawing",
    "KLayout zero area",
    "KLayout Checks",
    "Pin check",
    "Boundary check",
    "Power pin check",
    "Layer check",
    "Cell name check",
    "urpm/nwell check",
    "Analog pin check",
    "Verilog syntax check",
)
EXPECTED_STA_CORNERS = (
    "max_ff_n40C_1v95", "max_ss_100C_1v60", "max_tt_025C_1v80",
    "min_ff_n40C_1v95", "min_ss_100C_1v60", "min_tt_025C_1v80",
    "nom_ff_n40C_1v95", "nom_ss_100C_1v60", "nom_tt_025C_1v80",
)
EXPECTED_RAW_SDF_FORM_COUNTS = {
    "INTERCONNECT": 3373,
    "IOPATH": 3350,
    "TIMINGCHECK": 129,
}
PHYSICAL_SIGNOFF_STA_REPORTS = (
    "checks.rpt",
    "clock.rpt",
    "skew.max.rpt",
    "skew.min.rpt",
    "tns.max.rpt",
    "tns.min.rpt",
    "wns.max.rpt",
    "wns.min.rpt",
    "ws.max.rpt",
    "ws.min.rpt",
)
EXPECTED_CAPTURE_FORBIDDEN_CELLS = (
    "sky130_fd_sc_hd__fill_1",
    "sky130_fd_sc_hd__fill_2",
    "sky130_fd_sc_hd__tapvpwrvgnd_1",
)
EXPECTED_LVS_METRICS = (
    "design__lvs_device_difference__count",
    "design__lvs_error__count",
    "design__lvs_net_difference__count",
    "design__lvs_property_fail__count",
    "design__lvs_unmatched_device__count",
    "design__lvs_unmatched_net__count",
    "design__lvs_unmatched_pin__count",
)
EXPECTED_NETGEN_RECORD_COUNT = 90
EXPECTED_NETGEN_PINS_ONLY_RECORD_COUNT = 4
EXPECTED_NETGEN_FULL_RECORD_COUNT = 86
EXPECTED_FILL_STATE_INFINITY_KEYS = frozenset(
    {
        "timing__setup_r2r__ws__corner:nom_ff_n40C_1v95",
        "timing__setup_r2r__ws__corner:nom_ss_100C_1v60",
    }
)
EXPECTED_SIGNOFF_STATE_INFINITY_KEYS = frozenset(
    {
        "timing__setup_r2r__ws__corner:max_ff_n40C_1v95",
        "timing__setup_r2r__ws__corner:max_tt_025C_1v80",
        "timing__setup_r2r__ws__corner:min_ff_n40C_1v95",
        "timing__setup_r2r__ws__corner:min_tt_025C_1v80",
        "timing__setup_r2r__ws__corner:nom_ff_n40C_1v95",
        "timing__setup_r2r__ws__corner:nom_tt_025C_1v80",
    }
)
EXPECTED_NETGEN_SETUP_SHA256 = (
    "fcd7d950615e4b11736a79b7dabd32b62a52620e895d58c2de83dd220623ecd6"
)
EXPECTED_SKY130A_NETGEN_SETUP_SHA256 = (
    "7a33f3f54fab57a9d9b0887ac7b7b64ce6c454110e8b7f01f3cfb90a1282dc94"
)
EXPECTED_CELL_SPICE_MODELS = (
    ("sky130_ef_sc_hd__decap_12.spice", "49eea8a3c34b711f5478a02a78e3fd320b49a26c0b112aa37f7602dec243bb45"),
    ("sky130_ef_sc_hd__decap_20_12.spice", "16cbd703907bc9fa6305096b03a56df5b45676a10b750029020d01fa5c23e61d"),
    ("sky130_ef_sc_hd__decap_40_12.spice", "bee36bd2b699f22619c0a89ebccc722e6effba8282acbc78454c9ebe3fb7bd45"),
    ("sky130_ef_sc_hd__decap_60_12.spice", "400ce52f6717d6f9f1fe74f605afc6237e2d8da1c3d9d238e1db072929de77b7"),
    ("sky130_ef_sc_hd__decap_80_12.spice", "e3cf5e051bd68edfcdc709658c5e665a2ee0c15a512ff6b3c3b5827cb6c6dfdf"),
    ("sky130_ef_sc_hd__fill_12.spice", "d3dadeb38a2ce6ce283ea3df64d4335a311c666dc0983d63410c055c5f20e826"),
    ("sky130_ef_sc_hd__fill_2.spice", "caffc2733596544d3fd0e7025dec66ee0d5b0a68d2182f8af78f937f1885fe54"),
    ("sky130_ef_sc_hd__fill_4.spice", "12e0296ced1ff4e95760c9ade64a0c9f76ff917ec3d4328a46df5f1fd3bf1398"),
    ("sky130_ef_sc_hd__fill_8.spice", "5e3ec66c5c8cdcba35f718a978167cdea8c35ab4e58d56e4b93e0cf3e87b82f6"),
    ("sky130_fd_sc_hd.spice", "304da9725492089107bb20840a4020558b028487d300f8df79bbbad5332aaa99"),
)

# These are the five unmodified open_pdks views which an earlier revision of
# this project shadowed locally.  Keep their PDK-relative identities and bytes
# explicit so neither a project overlay nor a self-consistent resolved.json
# rewrite can masquerade as the pinned stock inputs.
EXPECTED_STOCK_TECH_LEFS = {
    "max_*": (
        "sky130A/libs.ref/sky130_fd_sc_hd/techlef/sky130_fd_sc_hd__max.tlef",
        "14f7e9f499076bd9b4c0f307bff8c9361ef0bfbb95a432464787b2d66a3e5c94",
    ),
    "min_*": (
        "sky130A/libs.ref/sky130_fd_sc_hd/techlef/sky130_fd_sc_hd__min.tlef",
        "19aaf83af18d588cca915eff29cc656e75cc0614b67fd3730d097a47362f5363",
    ),
    "nom_*": (
        "sky130A/libs.ref/sky130_fd_sc_hd/techlef/sky130_fd_sc_hd__nom.tlef",
        "5de46c6f7c2cf82599b93d30a6459465f770f63c85b36182c672782219938519",
    ),
}
EXPECTED_STOCK_CELL_LEFS = (
    (
        "sky130A/libs.ref/sky130_fd_sc_hd/lef/sky130_ef_sc_hd.lef",
        "46d4bfbcc9acbf3456e647827fcf4f401fae850e3f2debbe80e10874243972a1",
    ),
    (
        "sky130A/libs.ref/sky130_fd_sc_hd/lef/sky130_fd_sc_hd.lef",
        "3a3ea4e9d0973402702764d897659e52fe3d413eb48c306cd811de40a75264fa",
    ),
)

# Every PDK file path supplied by the pinned sky130A configuration to
# LibreLane 3.0.5.  The manifest below binds the configuration pointer, the
# PDK-relative path, file size, and file hash for all 934 resolved inputs.  It
# deliberately excludes the absolute root prefix so the same evidence works in
# the official action mount and in local containers.
STOCK_PDK_RESOLVED_PATH_KEYS = (
    "CELL_BB_VERILOG_MODELS",
    "CELL_CDLS",
    "CELL_GDS",
    "CELL_LEFS",
    "CELL_MAGLEFS",
    "CELL_MAGS",
    "CELL_SPICE_MODELS",
    "CELL_VERILOG_MODELS",
    "FP_TRACKS_INFO",
    "KLAYOUT_DEF_LAYER_MAP",
    "KLAYOUT_DRC_RUNSET",
    "KLAYOUT_PROPERTIES",
    "KLAYOUT_TECH",
    "LIB",
    "MAGICRC",
    "MAGIC_PDK_SETUP",
    "MAGIC_TECH",
    "NETGEN_SETUP",
    "PNR_EXCLUDED_CELL_FILE",
    "RCX_RULESETS",
    "SYNTH_CSA_MAP",
    "SYNTH_EXCLUDED_CELL_FILE",
    "SYNTH_FA_MAP",
    "SYNTH_LATCH_MAP",
    "SYNTH_RCA_MAP",
    "SYNTH_TRISTATE_MAP",
    "TECH_LEFS",
)
EXPECTED_STOCK_PDK_INPUT_COUNT = 934
EXPECTED_STOCK_PDK_INPUT_MANIFEST_SHA256 = (
    "5778ef257574fb87ae9421f2476b30c66fc2d75ca14611705c0504ef4a3572f7"
)

# These optional model/view extension points are all empty in the untouched
# Tiny Tapeout configuration.  Any non-null value would add project-controlled
# physical or simulation inputs alongside the PDK.
STOCK_RESOLVED_EMPTY_INPUT_KEYS = (
    "EXTRA_CDLS",
    "EXTRA_GDS",
    "EXTRA_LEFS",
    "EXTRA_LIBS",
    "EXTRA_SITES",
    "EXTRA_SPEFS",
    "EXTRA_SPICE_MODELS",
    "EXTRA_VERILOG_MODELS",
    "MACROS",
    "PAD_CDLS",
    "PAD_GDS",
    "PAD_LEFS",
    "PAD_LIBS",
    "PAD_SPICE_MODELS",
    "PAD_VERILOG_MODELS",
    "SPICE_MODELS",
)
SOURCE_FORBIDDEN_STOCK_PDK_KEYS = frozenset(
    {
        "PDK",
        "PDK_ROOT",
        "STD_CELL_LIBRARY",
        "STD_CELL_LIBRARY_OPT",
        "CELL_LEF",
        "FP_DEF_TEMPLATE",
        "INSERT_ECO_DIODES",
        "PDN_CFG",
        "STA_EXTRA_CORNER_TCL_FILE",
        "SYNTH_EXTRA_MAPPING_FILE",
        "TECH_LEF",
        "meta",
        *STOCK_PDK_RESOLVED_PATH_KEYS,
        *STOCK_RESOLVED_EMPTY_INPUT_KEYS,
    }
)
EXPECTED_NETGEN_MIXED_FORMAT_WARNING = (
    "Warning:  A case-insensitive file has been read and so the\t"
    "verilog file must be treated case-insensitive to match."
)
EXPECTED_NETGEN_NAMESPACE_WARNINGS = (
    "Warning: netgen command 'format' use fully-qualified name '::netgen::format'",
    "Warning: netgen command 'global' use fully-qualified name '::netgen::global'",
)
EXPECTED_MAGIC_CALMA_WARNING = "Warning: Calma reading is not undoable!  I hope that's OK."
EXPECTED_MAGIC_RLIMIT_WARNING = (
    "WARNING: RLIMIT_NOFILE is above 1024 and Tcl_Version<9 this may cause runtime issues "
    "[rlim_cur=1048576]"
)
EXPECTED_MAGIC_FREE_WARNING = "freeMagic called with NULL argument."
EXPECTED_MAGIC_FEEDBACK = (
    (
        "UNKNOWN.UNKNOWN0",
        "device missing 1 terminal;\n connecting remainder to node VGND",
    ),
    (
        "UNKNOWN.UNKNOWN1",
        "device missing 1 terminal;\n connecting remainder to node VPWR",
    ),
    ("UNKNOWN.UNKNOWN2", "Could not determine device boundary"),
)
STA_TIMING_FAMILIES = (
    "timing__setup__ws", "timing__setup__tns",
    "timing__hold__ws", "timing__hold__tns",
)


def environment() -> dict[str, str]:
    env = os.environ.copy()
    env.update({
        "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "UTC",
        "SOURCE_DATE_EPOCH": "0", "PYTHONHASHSEED": "0", "NO_COLOR": "1",
    })
    return env


def audit_diagnostics(command: Sequence[str], result: Command,
                      extra: re.Pattern[str] | None = None) -> None:
    output = ANSI_ESCAPE.sub("", result.stdout + "\n" + result.stderr)
    diagnostics = [line for line in output.splitlines()
                   if (DIAGNOSTIC_LINE.search(line) or extra and extra.search(line))
                   and not ZERO_DIAGNOSTIC_SUMMARY.search(line)]
    if diagnostics:
        detail = "\n".join(diagnostics)[-3000:]
        raise GenerateError(f"command emitted diagnostics: {' '.join(command)}\n{detail}")


def audit_native_precheck_diagnostics(
    result: Command, output: Path, top: str
) -> dict[str, object]:
    """Archive and exactly classify the two pinned Magic precheck diagnostics."""

    if output.is_symlink() or not output.is_dir() or output.resolve() != output.absolute():
        raise GenerateError("native precheck diagnostic output directory is invalid")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", top):
        raise GenerateError(f"native precheck diagnostic top is invalid: {top!r}")
    if any(token in result.stdout + result.stderr for token in ("\x00", "\r", "\x1b")):
        raise GenerateError("native precheck output contains noncanonical control characters")

    stdout_path = output / "stdout.log"
    stderr_path = output / "stderr.log"
    if any(path.exists() or path.is_symlink() for path in (stdout_path, stderr_path)):
        raise GenerateError("native precheck diagnostic output unexpectedly exists")
    stdout_path.write_text(result.stdout, encoding="utf-8", newline="\n")
    stderr_path.write_text(result.stderr, encoding="utf-8", newline="\n")
    stdout_lines = result.stdout.splitlines()
    stderr_lines = result.stderr.splitlines()
    specs = (
        {
            "context_after": [
                "Library written using GDS-II Release 3.0",
                f"Library name: {top}",
            ],
            "context_before": ['Loading "magic_drc.tcl" from command line.'],
            "disposition": "accepted-pinned-magic-gds-read-undo-diagnostic",
            "line": 19,
            "stream": "stdout",
            "text": EXPECTED_MAGIC_CALMA_WARNING,
        },
    )
    accepted_indices: list[int] = []
    records: list[dict[str, object]] = []
    for spec in specs:
        literal = str(spec["text"])
        positions = [index for index, line in enumerate(stdout_lines) if line == literal]
        if positions != [int(spec["line"]) - 1] or literal in stderr_lines:
            raise GenerateError(
                f"native precheck expected diagnostic identity changed: {literal!r}"
            )
        index = positions[0]
        before = list(spec["context_before"])
        after = list(spec["context_after"])
        if (
            stdout_lines[index - len(before):index] != before
            or stdout_lines[index + 1:index + 1 + len(after)] != after
        ):
            raise GenerateError(
                f"native precheck expected diagnostic context changed: {literal!r}"
            )
        accepted_indices.append(index)
        records.append(dict(spec))
    if accepted_indices != sorted(accepted_indices):
        raise GenerateError("native precheck expected diagnostic order changed")

    filtered_stdout = "\n".join(
        line for index, line in enumerate(stdout_lines) if index not in accepted_indices
    )
    residual = filtered_stdout + "\n" + "\n".join(stderr_lines)
    unexpected = _gds_diagnostic_candidate_lines(residual)
    if unexpected:
        raise GenerateError(
            f"native precheck emitted unexpected diagnostics: {unexpected!r}"
        )
    audit_diagnostics(
        ["native-precheck"],
        Command(result.returncode, filtered_stdout, "\n".join(stderr_lines)),
        TT_DIAGNOSTIC_LINE,
    )

    def identity(path: Path) -> dict[str, int | str]:
        return {
            "artifact": path.name,
            "bytes": path.stat().st_size,
            "sha256": hash_bytes(path.read_bytes()),
        }

    return {
        "diagnostics": records,
        "schema": 1,
        "status": "accepted-exact",
        "stderr": identity(stderr_path),
        "stdout": identity(stdout_path),
        "unexpected_count": 0,
    }


def run(command: Sequence[str], *, timeout: int = 120, check: bool = False, audit: bool = False,
        cwd: Path = ROOT, env: dict[str, str] | None = None) -> Command:
    try:
        result = subprocess.run(
            list(command), cwd=cwd, env=environment() if env is None else env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
        )
    except subprocess.TimeoutExpired as exc:
        raise GenerateError(f"timeout after {timeout}s: {' '.join(command)}") from exc
    observed = Command(result.returncode, result.stdout, result.stderr)
    if check and observed.returncode:
        detail = (observed.stderr or observed.stdout).strip()[-3000:]
        raise GenerateError(f"command failed: {' '.join(command)}\n{detail}")
    if audit and not observed.returncode:
        audit_diagnostics(command, observed)
    return observed


def read_text(path: Path) -> str:
    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf") or b"\x00" in data:
        raise GenerateError(f"noncanonical text: {path.relative_to(ROOT)}")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise GenerateError(f"invalid UTF-8: {path.relative_to(ROOT)}") from exc


def _microns_to_dbu(value: Decimal, path: Path, line_number: int) -> int:
    scaled = value * 1000
    if not scaled.is_finite() or scaled != scaled.to_integral_value():
        raise GenerateError(
            f"{path.relative_to(ROOT)}:{line_number}: value is not on the 1 nm DEF grid"
        )
    return int(scaled)


def validate_wire_length_config(config: dict[str, Any]) -> float:
    raw_threshold = config.get("WIRE_LENGTH_THRESHOLD")
    if (isinstance(raw_threshold, bool) or
            not isinstance(raw_threshold, (int, float)) or
            not math.isfinite(raw_threshold) or
            float(raw_threshold) != WIRE_LENGTH_THRESHOLD_UM):
        raise GenerateError(
            f"WIRE_LENGTH_THRESHOLD must be exactly {WIRE_LENGTH_THRESHOLD_UM:g} um"
        )
    return float(raw_threshold)


def validate_placement_density_config(config: dict[str, Any]) -> float:
    raw_density = config.get("PL_TARGET_DENSITY_PCT")
    try:
        density = (
            raw_density
            if isinstance(raw_density, Decimal)
            else Decimal(str(raw_density))
        )
    except (InvalidOperation, ValueError):
        density = Decimal("NaN")
    if (
        isinstance(raw_density, bool)
        or not isinstance(raw_density, (int, float, Decimal))
        or not density.is_finite()
        or density <= 0
        or density > Decimal(str(ASIC_PLACEMENT_DENSITY_LIMIT_PCT))
    ):
        raise GenerateError(
            "PL_TARGET_DENSITY_PCT must be finite, positive, and no greater than "
            f"{ASIC_PLACEMENT_DENSITY_LIMIT_PCT:g}%"
        )
    return float(density)


def load_source_config() -> dict[str, Any]:
    """Load src/config.json once, rejecting ambiguous or non-finite JSON."""

    text = read_text(SRC / "config.json")
    try:
        def config_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
            result: dict[str, Any] = {}
            for key, value in pairs:
                if key in result and key != "//":
                    raise GenerateError(
                        f"src/config.json duplicates semantic key {key!r}"
                    )
                result[key] = value
            return result

        config = json.loads(
            text,
            object_pairs_hook=config_pairs,
            parse_float=Decimal,
            parse_int=Decimal,
            parse_constant=lambda token: (_ for _ in ()).throw(
                GenerateError(f"src/config.json contains non-finite number {token}")
            ),
        )
    except json.JSONDecodeError as exc:
        raise GenerateError(f"src/config.json is malformed: {exc}") from exc
    if not isinstance(config, dict):
        raise GenerateError("src/config.json must be a JSON object")
    return config


def validate_source_stock_pdk_config(config: dict[str, Any]) -> None:
    """Forbid project-owned PDK views, models, setup files, and flow plugins."""

    forbidden = sorted(set(config) & SOURCE_FORBIDDEN_STOCK_PDK_KEYS)
    if forbidden:
        raise GenerateError(
            "src/config.json must not override or extend the pinned stock PDK/flow: "
            + ", ".join(forbidden)
        )

    injected: list[str] = []

    def inspect(value: object, pointer: tuple[str, ...]) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                folded = key.casefold()
                child_pointer = (*pointer, key)
                if (
                    folded in {"flow", "meta", "step"}
                    or "plugin" in folded
                    or "substitut" in folded
                ):
                    injected.append(".".join(child_pointer))
                inspect(child, child_pointer)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                inspect(child, (*pointer, str(index)))

    inspect(config, ())
    if injected:
        raise GenerateError(
            "src/config.json must not inject LibreLane plugins or substituted steps: "
            + ", ".join(sorted(injected))
        )


def source_placement_density() -> float:
    """Read the source density without binary-float rounding at the hard boundary."""

    text = read_text(SRC / "config.json")
    matches = re.findall(r'^\s*"PL_TARGET_DENSITY_PCT"\s*:', text, re.M)
    if len(matches) != 1:
        raise GenerateError(
            "src/config.json must define PL_TARGET_DENSITY_PCT exactly once"
        )
    config = load_source_config()
    validate_source_stock_pdk_config(config)
    return validate_placement_density_config(config)


def _resolved_host_path(value: str, description: str) -> Path:
    """Map an absolute resolved path into this checkout without trusting its root."""

    lexical = Path(value)
    if not lexical.is_absolute() or ".." in lexical.parts:
        raise GenerateError(f"{description} is not a canonical absolute path: {value!r}")
    if lexical.parts[:2] == ("/", "workspace"):
        return ROOT.joinpath(*lexical.parts[2:])
    return lexical


def _stock_pdk_relative_path(
    value: object,
    declared_root: Path,
    expected_root: Path,
    description: str,
) -> tuple[Path, Path]:
    if not isinstance(value, str):
        raise GenerateError(f"{description} is not an absolute PDK file path")
    declared = Path(value)
    if not declared.is_absolute() or ".." in declared.parts:
        raise GenerateError(f"{description} is not a canonical absolute PDK file path")
    try:
        relative = declared.relative_to(declared_root)
    except ValueError as exc:
        raise GenerateError(f"{description} escapes the exact pinned PDK root") from exc
    if not relative.parts or relative.parts[0] != "sky130A":
        raise GenerateError(f"{description} is not a sky130A PDK input")
    host = _resolved_host_path(value, description)
    expected = expected_root / relative
    if host != expected:
        raise GenerateError(f"{description} does not use the exact pinned PDK root")
    if host.is_symlink() or not host.is_file() or host.stat().st_size == 0:
        raise GenerateError(f"{description} is missing, empty, or a symlink: {host}")
    try:
        host.resolve().relative_to(expected_root.resolve())
    except ValueError as exc:
        raise GenerateError(f"{description} resolves outside the exact pinned PDK root") from exc
    return relative, host


def stock_pdk_input_manifest(
    resolved: dict[str, Any], expected_root: Path, description: str
) -> dict[str, int | str]:
    """Hash every resolved stock-PDK input independent of the root mount prefix."""

    declared_root_value = resolved.get("PDK_ROOT")
    if not isinstance(declared_root_value, str):
        raise GenerateError(f"{description} PDK_ROOT is malformed")
    declared_root = Path(declared_root_value)
    records: list[dict[str, object]] = []
    controlled_pointers: set[tuple[str, ...]] = set()

    def collect(value: object, pointer: tuple[str, ...]) -> None:
        if isinstance(value, str):
            relative, path = _stock_pdk_relative_path(
                value,
                declared_root,
                expected_root,
                f"{description} {'.'.join(pointer)}",
            )
            data = path.read_bytes()
            records.append(
                {
                    "bytes": len(data),
                    "config_path": list(pointer),
                    "pdk_path": relative.as_posix(),
                    "sha256": hash_bytes(data),
                }
            )
            controlled_pointers.add(pointer)
            return
        if isinstance(value, list):
            children = (
                sorted(value)
                if pointer == ("CELL_LEFS",)
                and all(isinstance(child, str) for child in value)
                else value
            )
            for index, child in enumerate(children):
                collect(child, (*pointer, str(index)))
            return
        if isinstance(value, dict):
            for key in sorted(value):
                collect(value[key], (*pointer, key))
            return
        raise GenerateError(
            f"{description} {'.'.join(pointer)} has a non-path value in the stock PDK inventory"
        )

    for key in STOCK_PDK_RESOLVED_PATH_KEYS:
        if key not in resolved:
            raise GenerateError(f"{description} lacks stock PDK input key {key}")
        collect(resolved[key], (key,))

    # A new resolved key pointing into the PDK is an unreviewed PDK input even
    # if its bytes happen to be stock.  Conversely, selected keys cannot point
    # elsewhere because collect() rejects anything outside declared_root.
    observed_pointers: set[tuple[str, ...]] = set()

    def scan(value: object, pointer: tuple[str, ...]) -> None:
        if isinstance(value, str):
            path = Path(value)
            try:
                relative = path.relative_to(declared_root)
            except ValueError:
                return
            if relative.parts:
                observed_pointers.add(pointer)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                scan(child, (*pointer, str(index)))
        elif isinstance(value, dict):
            for key, child in value.items():
                scan(child, (*pointer, key))

    scan(resolved, ())
    unexpected = sorted(observed_pointers - controlled_pointers)
    if unexpected:
        raise GenerateError(
            f"{description} has unreviewed resolved PDK inputs: "
            + ", ".join(".".join(pointer) for pointer in unexpected)
        )

    encoded = json.dumps(
        records, ensure_ascii=True, separators=(",", ":"), sort_keys=True
    ).encode("ascii")
    return {
        "count": len(records),
        "manifest_sha256": hash_bytes(encoded),
    }


def validate_resolved_stock_pdk_config(
    resolved: dict[str, Any], expected_pdk_root: Path, description: str
) -> dict[str, int | str]:
    """Prove resolved.json uses only the exact fetched sky130A stock inputs."""

    expected_root = _resolved_host_path(str(expected_pdk_root), f"{description} expected PDK root")
    if (
        expected_root.name != PDK_VERSION
        or expected_root.parent.name != "versions"
        or expected_root.parent.parent.name != "sky130"
        or expected_root.parent.parent.parent.name != "ciel"
    ):
        raise GenerateError(f"{description} expected PDK root is not the pinned Ciel version")
    declared_root_value = resolved.get("PDK_ROOT")
    if not isinstance(declared_root_value, str):
        raise GenerateError(f"{description} PDK_ROOT is malformed")
    declared_root = Path(declared_root_value)
    observed_root = _resolved_host_path(declared_root_value, f"{description} PDK_ROOT")
    if observed_root != expected_root or observed_root.is_symlink() or not observed_root.is_dir():
        raise GenerateError(f"{description} does not use the exact fetched PDK_ROOT")
    if resolved.get("PDK") != "sky130A":
        raise GenerateError(f"{description} PDK must be exactly sky130A")
    if (
        resolved.get("STD_CELL_LIBRARY") != "sky130_fd_sc_hd"
        or resolved.get("STD_CELL_LIBRARY_OPT") is not None
    ):
        raise GenerateError(f"{description} standard-cell library selection changed")
    expected_meta = {
        "flow": None,
        "librelane_version": LIBRELANE_VERSION,
        "step": None,
        "substituting_steps": None,
        "version": 1,
    }
    if resolved.get("meta") != expected_meta:
        raise GenerateError(
            f"{description} must use the exact stock LibreLane flow without substituted steps"
        )
    nonempty = [key for key in STOCK_RESOLVED_EMPTY_INPUT_KEYS if resolved.get(key) is not None]
    if nonempty:
        raise GenerateError(
            f"{description} adds project-controlled PDK/model inputs: {nonempty}"
        )
    sources = expected_root / "sky130A" / "SOURCES"
    if (
        sources.is_symlink()
        or not sources.is_file()
        or sources.read_bytes() != f"open_pdks {PDK_VERSION}\n".encode("ascii")
    ):
        raise GenerateError(f"{description} sky130A SOURCES does not match the pinned open_pdks tree")

    tech = resolved.get("TECH_LEFS")
    if not isinstance(tech, dict) or set(tech) != set(EXPECTED_STOCK_TECH_LEFS):
        raise GenerateError(f"{description} TECH_LEFS inventory is not exact stock sky130A")
    for corner, (expected_relative, expected_hash) in EXPECTED_STOCK_TECH_LEFS.items():
        relative, path = _stock_pdk_relative_path(
            tech[corner], declared_root, expected_root, f"{description} TECH_LEFS[{corner!r}]"
        )
        if relative.as_posix() != expected_relative or hash_bytes(path.read_bytes()) != expected_hash:
            raise GenerateError(f"{description} TECH_LEFS[{corner!r}] is not the exact stock view")

    cell_lefs = resolved.get("CELL_LEFS")
    if (
        not isinstance(cell_lefs, list)
        or len(cell_lefs) != len(EXPECTED_STOCK_CELL_LEFS)
        or any(not isinstance(value, str) for value in cell_lefs)
    ):
        raise GenerateError(f"{description} CELL_LEFS inventory is not exact stock sky130A")
    for index, (value, (expected_relative, expected_hash)) in enumerate(
        zip(sorted(cell_lefs), EXPECTED_STOCK_CELL_LEFS)
    ):
        relative, path = _stock_pdk_relative_path(
            value, declared_root, expected_root, f"{description} CELL_LEFS[{index}]"
        )
        if relative.as_posix() != expected_relative or hash_bytes(path.read_bytes()) != expected_hash:
            raise GenerateError(f"{description} CELL_LEFS[{index}] is not the exact stock view")

    manifest = stock_pdk_input_manifest(resolved, expected_root, description)
    if manifest != {
        "count": EXPECTED_STOCK_PDK_INPUT_COUNT,
        "manifest_sha256": EXPECTED_STOCK_PDK_INPUT_MANIFEST_SHA256,
    }:
        raise GenerateError(
            f"{description} resolved stock-PDK input manifest changed: {manifest}"
        )
    return manifest


def validate_resolved_floorplan_settings(
    config: dict[str, Any], expected_density: float, description: str
) -> float:
    density = validate_placement_density_config(config)
    if density != expected_density:
        raise GenerateError(
            f"{description} resolved PL_TARGET_DENSITY_PCT {density:g}% differs "
            f"from the validated source target {expected_density:g}%"
        )
    die_area = config.get("DIE_AREA")
    expected_die_area = tuple(Decimal(value) / 1000 for value in TT_DIE_BBOX_DBU)
    try:
        observed_die_area = tuple(
            value if isinstance(value, Decimal) else Decimal(str(value))
            for value in die_area
        ) if isinstance(die_area, list) else ()
    except (InvalidOperation, ValueError):
        observed_die_area = ()
    if (
        type(die_area) is not list
        or len(die_area) != 4
        or any(
            isinstance(value, bool)
            or not isinstance(value, (int, float, Decimal))
            for value in die_area
        )
        or len(observed_die_area) != 4
        or any(not value.is_finite() for value in observed_die_area)
        or observed_die_area != expected_die_area
    ):
        raise GenerateError(
            f"{description} resolved DIE_AREA must be exactly "
            f"{' '.join(f'{value:g}' for value in expected_die_area)} um for "
            f"the {TT_TILE_ALLOCATION} allocation"
        )
    return density


def validate_resolved_floorplan_config(
    run_root: Path,
    expected_density: float,
    expected_pdk_root: Path,
    description: str,
) -> tuple[float, dict[str, int | str]]:
    resolved_path = run_root / "resolved.json"
    def reject_duplicate(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise GenerateError(
                    f"{description} resolved configuration duplicates key {key!r}"
                )
            result[key] = value
        return result

    resolved = json.loads(
        read_text(resolved_path),
        object_pairs_hook=reject_duplicate,
        parse_float=Decimal,
        parse_int=Decimal,
        parse_constant=lambda token: (_ for _ in ()).throw(
            GenerateError(
                f"{description} resolved configuration contains non-finite number {token}"
            )
        ),
    )
    if not isinstance(resolved, dict):
        raise GenerateError(f"{description} resolved configuration must be a JSON object")
    stock_pdk = validate_resolved_stock_pdk_config(resolved, expected_pdk_root, description)
    density = validate_resolved_floorplan_settings(resolved, expected_density, description)
    return density, stock_pdk


def stock_pdk_attestation(manifest: dict[str, int | str]) -> dict[str, object]:
    """Serialize the exact producer-side stock-input decision into the GDS report."""

    return {
        "critical_views": {
            "CELL_LEFS": [
                {"pdk_path": path, "sha256": digest}
                for path, digest in EXPECTED_STOCK_CELL_LEFS
            ],
            "TECH_LEFS": {
                corner: {"pdk_path": path, "sha256": digest}
                for corner, (path, digest) in sorted(EXPECTED_STOCK_TECH_LEFS.items())
            },
        },
        "librelane_version": LIBRELANE_VERSION,
        "pdk": "sky130A",
        "pdk_source": "open_pdks",
        "pdk_version": PDK_VERSION,
        "resolved_input_count": manifest["count"],
        "resolved_input_manifest_sha256": manifest["manifest_sha256"],
        "schema": 1,
        "status": "exact-stock",
    }


def validate_wire_length_metrics(
        metrics: dict[str, Any], description: str) -> dict[str, float]:
    config = json.loads(read_text(SRC / "config.json"))
    threshold = validate_wire_length_config(config)
    raw_maximum = metrics.get("route__wirelength__max")
    if (isinstance(raw_maximum, bool) or
            not isinstance(raw_maximum, (int, float)) or
            not math.isfinite(raw_maximum) or
            raw_maximum < 0):
        raise GenerateError(
            f"{description} route__wirelength__max must be finite and nonnegative"
        )
    maximum = float(raw_maximum)
    if maximum >= threshold:
        raise GenerateError(
            f"{description} maximum routed wire length {maximum:g} um reaches the "
            f"{threshold:g} um threshold"
        )
    return {
        "max_wire_length_um": maximum,
        "wire_length_threshold_um": threshold,
    }


def validate_vsrc_model() -> dict[str, set[tuple[int, int, int, Decimal]]]:
    if project_tile_allocation() != TT_TILE_ALLOCATION:
        raise GenerateError(
            f"IR-drop source model requires the {TT_TILE_ALLOCATION} allocation"
        )
    config = json.loads(read_text(SRC / "config.json"))
    validate_wire_length_config(config)
    source_placement_density()
    if type(config.get("RUN_IRDROP_REPORT")) not in (bool, int) or int(config["RUN_IRDROP_REPORT"]) != 1:
        raise GenerateError("RUN_IRDROP_REPORT must be enabled")
    configured = config.get("VSRC_LOC_FILES")
    expected_config = {net: f"dir::vsrc/{net}.loc" for net in VSRC_MODEL}
    if configured != expected_config:
        raise GenerateError(f"VSRC_LOC_FILES must be exactly {expected_config}")

    parsed: dict[str, set[tuple[int, int, int, Decimal]]] = {}
    for net, model in VSRC_MODEL.items():
        path = SRC / "vsrc" / f"{net}.loc"
        source_text = read_text(path)
        records: list[tuple[int, int, int, Decimal]] = []
        for line_number, line in enumerate(source_text.splitlines(), 1):
            fields = [field.strip() for field in line.split(",")]
            if len(fields) != 4 or any(not field for field in fields):
                raise GenerateError(
                    f"{path.relative_to(ROOT)}:{line_number}: expected four CSV fields"
                )
            try:
                x, y, size, voltage = (Decimal(field) for field in fields)
            except InvalidOperation as exc:
                raise GenerateError(
                    f"{path.relative_to(ROOT)}:{line_number}: invalid decimal value"
                ) from exc
            if any(not value.is_finite() for value in (x, y, size, voltage)):
                raise GenerateError(
                    f"{path.relative_to(ROOT)}:{line_number}: values must be finite"
                )
            record = (
                _microns_to_dbu(x, path, line_number),
                _microns_to_dbu(y, path, line_number),
                _microns_to_dbu(size, path, line_number),
                voltage,
            )
            x_dbu, y_dbu, size_dbu, _ = record
            die_x0, die_y0, die_x1, die_y1 = TT_DIE_BBOX_DBU
            if (
                size_dbu <= 0
                or x_dbu - size_dbu // 2 < die_x0
                or y_dbu - size_dbu // 2 < die_y0
            ):
                raise GenerateError(f"{path.relative_to(ROOT)}:{line_number}: source is outside the die")
            if x_dbu + size_dbu // 2 > die_x1 or y_dbu + size_dbu // 2 > die_y1:
                raise GenerateError(f"{path.relative_to(ROOT)}:{line_number}: source is outside the die")
            records.append(record)

        unique = set(records)
        if len(records) != VSRC_POINTS_PER_NET or len(unique) != VSRC_POINTS_PER_NET:
            raise GenerateError(
                f"{path.relative_to(ROOT)} must contain exactly "
                f"{VSRC_POINTS_PER_NET} unique source records"
            )
        expected = {
            (x, y, int(model["size_dbu"]), model["voltage"])
            for x in model["x_dbu"]
            for y in model["y_dbu"]
        }
        if len(expected) != VSRC_POINTS_PER_NET:
            raise GenerateError(f"internal {net} source model has the wrong point count")
        if unique != expected:
            missing = sorted(expected - unique)
            extra = sorted(unique - expected)
            raise GenerateError(
                f"{path.relative_to(ROOT)} differs from the Tiny Tapeout power-interface model: "
                f"missing={missing[:3]}, extra={extra[:3]}"
            )
        canonical = "".join(
            f"{Decimal(x) / 1000:.2f},{Decimal(y) / 1000:.2f},"
            f"{Decimal(int(model['size_dbu'])) / 1000:.1f},{model['voltage']}\n"
            for x in model["x_dbu"]
            for y in model["y_dbu"]
        )
        if source_text != canonical:
            raise GenerateError(f"{path.relative_to(ROOT)} is not in canonical source-model order")
        parsed[net] = unique
    return parsed


def stage_vsrc_model(project: Path) -> None:
    validate_vsrc_model()
    target = project / "src" / "vsrc"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(SRC / "vsrc", target)


def _def_net_block(section: str, net: str, description: str) -> str:
    match = re.search(
        rf"^\s*-\s+{re.escape(net)}\b(?P<body>.*?)(?=^\s*-\s+\S|\Z)",
        section,
        re.M | re.S,
    )
    if not match:
        raise GenerateError(f"final DEF has no {description} block for {net}")
    return match.group(0)


def validate_vsrc_against_def(def_path: Path) -> None:
    records = validate_vsrc_model()
    text = read_text(def_path)
    pins = re.search(r"^PINS\s+\d+\s*;(?P<body>.*?)^END PINS\s*$", text, re.M | re.S)
    special = re.search(
        r"^SPECIALNETS\s+\d+\s*;(?P<body>.*?)^END SPECIALNETS\s*$", text, re.M | re.S
    )
    if not pins or not special:
        raise GenerateError("final DEF is missing PINS or SPECIALNETS")

    for net, model in VSRC_MODEL.items():
        pin = _def_net_block(pins.group("body"), net, "pin")
        fixed = re.search(r"\+\s+FIXED\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+N\s*;", pin)
        if not fixed:
            raise GenerateError(f"final DEF {net} pin is not fixed in the expected N orientation")
        origin_x, origin_y = (int(value) for value in fixed.groups())
        rectangles = {
            (origin_x + int(x0), origin_y + int(y0), origin_x + int(x1), origin_y + int(y1))
            for x0, y0, x1, y1 in re.findall(
                r"\+\s+LAYER\s+met4\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+"
                r"\(\s*(-?\d+)\s+(-?\d+)\s*\)",
                pin,
            )
        }
        size = int(model["size_dbu"])
        expected_x = set(model["x_dbu"])
        if len(rectangles) != 4 or {((x0 + x1) // 2) for x0, _, x1, _ in rectangles} != expected_x:
            raise GenerateError(f"final DEF {net} met4 BTerm stripes do not match the source model")
        if any(x1 - x0 != size for x0, _, x1, _ in rectangles):
            raise GenerateError(f"final DEF {net} BTerm width does not match the source size")

        routed = _def_net_block(special.group("body"), net, "special-net")
        rail_y = {
            int(y0)
            for x0, y0, x1, y1 in re.findall(
                r"(?:\+\s+ROUTED|\bNEW)\s+met1\s+480\s+\+\s+SHAPE\s+FOLLOWPIN\s+"
                r"\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)",
                routed,
            )
            if y0 == y1
        }
        if rail_y != set(model["y_dbu"]):
            raise GenerateError(f"final DEF {net} met1 rails do not match the source model")
        centers = {(x, y) for x, y, _, _ in records[net]}
        if centers != {(x, y) for x in expected_x for y in rail_y}:
            raise GenerateError(f"{net} sources are not exactly the BTerm/rail intersections")
        if any(
            not any(x0 <= x <= x1 and y0 <= y <= y1 for x0, y0, x1, y1 in rectangles)
            for x, y in centers
        ):
            raise GenerateError(f"{net} source lies outside its final DEF BTerm")


def normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return "\n".join(line.rstrip(" \t") for line in text.split("\n")).rstrip("\n") + "\n"


def normalize_emitted(text: str) -> str:
    text = normalize(text)
    text = re.sub(r"\A/\*\s*Generated by Yosys.*?\*/\s*", "", text, flags=re.I | re.S)
    text = re.sub(r"\A(?://.*(?:CIRCT|firtool).*\n)+", "", text, flags=re.I)
    text = re.sub(r"/(?:[^/\s;]+/)+[^/\s;]+\.v:(\d+)", r"source.v:\1", text)
    text = normalize(text)
    root = str(ROOT.resolve()).replace("\\", "/")
    if root in text or re.search(r"(?:/home/|/tmp/|[A-Za-z]:\\\\)", text):
        raise GenerateError("emitted Verilog contains a host-specific path")
    return text


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def validate_librelane_netgen_setup(path: Path) -> str:
    """Require the exact Netgen driver setup shipped by pinned LibreLane."""

    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise GenerateError("stock LibreLane Netgen setup is missing, empty, or a symlink")
    observed = hash_bytes(path.read_bytes())
    if observed != EXPECTED_NETGEN_SETUP_SHA256:
        raise GenerateError(
            "stock LibreLane Netgen setup changed: "
            f"observed={observed}, expected={EXPECTED_NETGEN_SETUP_SHA256}"
        )
    return observed


def artifact_records(root: Path, paths: Sequence[Path]) -> dict[str, dict[str, int | str]]:
    records: dict[str, dict[str, int | str]] = {}
    for path in sorted(paths):
        if path.is_symlink() or not path.is_file():
            raise GenerateError(f"release evidence is not a regular file: {path}")
        name = path.relative_to(root).as_posix()
        if name in records:
            raise GenerateError(f"duplicate release evidence path: {name}")
        data = path.read_bytes()
        records[name] = {"bytes": len(data), "sha256": hash_bytes(data)}
    return records


def audit_stock_lvs_diagnostics(log: Path) -> dict[str, object]:
    """Accept only the diagnostics emitted by pinned stock Netgen.LVS."""

    text = read_text(log)
    observed = _gds_diagnostic_candidate_lines(text)
    expected = [
        *EXPECTED_NETGEN_NAMESPACE_WARNINGS,
        EXPECTED_NETGEN_MIXED_FORMAT_WARNING,
        EXPECTED_NETGEN_MIXED_FORMAT_WARNING,
    ]
    if observed != expected:
        raise GenerateError(
            "stock LVS warning signature changed: "
            f"observed={observed!r}"
        )
    if any(text.count(line + "\n") != expected.count(line) for line in set(expected)):
        raise GenerateError("stock LVS expected diagnostic count changed")
    filtered = "\n".join(
        line
        for line in text.splitlines()
        if line not in set(expected)
    )
    audit_diagnostics(
        [str(log)], Command(0, filtered, ""), TT_DIAGNOSTIC_LINE
    )
    return {
        "disposition": "accepted-pinned-stock-netgen-diagnostics",
        "expected_count": len(expected),
        "expected_lines": expected,
        "log_sha256": hash_bytes(log.read_bytes()),
        "unexpected_count": 0,
    }


def _gds_diagnostic_candidate_lines(text: str) -> list[str]:
    """Return every warning-bearing or pinned Magic auxiliary diagnostic line."""

    candidates: list[str] = []
    for line in text.splitlines():
        if ZERO_DIAGNOSTIC_SUMMARY.fullmatch(line):
            continue
        if (
            re.search(r"(?i)\b(?:warnings?|errors?|fatals?|critical)\s*:", line)
            or re.fullmatch(r"[^\n:]+:\s*[1-9]\d*\s+warnings?", line) is not None
            or re.fullmatch(r"Total of [1-9]\d* warnings\.", line) is not None
            or line == EXPECTED_MAGIC_FREE_WARNING
            or re.match(r"(?i)^(?:error|fatal|critical)\b", line) is not None
        ):
            candidates.append(line)
    return candidates


def validate_magic_extraction_feedback(
    extraction_directory: Path, top: str
) -> tuple[dict[str, object], tuple[Path, Path]]:
    """Bind Magic's three expected extraction summaries to structured feedback."""

    lexical_directory = extraction_directory.absolute()
    if extraction_directory.is_symlink() or not extraction_directory.is_dir():
        raise GenerateError("Magic.SpiceExtraction feedback directory is invalid or symlinked")
    extraction_directory = lexical_directory
    text_path = extraction_directory / "feedback.txt"
    xml_path = extraction_directory / "feedback.xml"
    for path in (text_path, xml_path):
        if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size < 65536:
            raise GenerateError("Magic.SpiceExtraction feedback is missing, invalid, or a symlink")

    feedback_text = read_text(text_path)
    position = 0
    boxes: list[tuple[int, int, int, int]] = []
    for _, description in EXPECTED_MAGIC_FEEDBACK:
        match = re.match(
            r"box (-?\d+) (-?\d+) (-?\d+) (-?\d+)\n",
            feedback_text[position:],
        )
        if match is None:
            raise GenerateError("Magic.SpiceExtraction text feedback schema changed")
        box = tuple(int(value) for value in match.groups())
        if not (box[0] < box[2] and box[1] < box[3]):
            raise GenerateError("Magic.SpiceExtraction feedback has an invalid box")
        boxes.append(box)
        position += match.end()
        command = f'feedback add "{description}" pale\n'
        if not feedback_text.startswith(command, position):
            raise GenerateError("Magic.SpiceExtraction text feedback content changed")
        position += len(command)
    if position != len(feedback_text):
        raise GenerateError("Magic.SpiceExtraction text feedback has extra content")

    feedback_xml = read_text(xml_path)
    upper_xml = feedback_xml.upper()
    if "\r" in feedback_xml or any(
        token in upper_xml for token in ("<!DOCTYPE", "<!ENTITY", "<![CDATA[", "<!--")
    ):
        raise GenerateError("Magic.SpiceExtraction XML feedback has unsafe declarations")
    xml_without_declaration = re.sub(
        r"\A<\?xml\s+version=(['\"])1\.0\1\s+encoding=(['\"])utf-?8\2\?>\n?",
        "",
        feedback_xml,
        count=1,
        flags=re.IGNORECASE,
    )
    if "<?" in xml_without_declaration or "<!" in xml_without_declaration:
        raise GenerateError("Magic.SpiceExtraction XML feedback has unexpected declarations")
    try:
        root = ET.fromstring(feedback_xml)
    except ET.ParseError as exc:
        raise GenerateError("Magic.SpiceExtraction XML feedback is malformed") from exc
    if (
        root.tag != "report-database"
        or root.attrib
        or [child.tag for child in root] != ["cells", "categories", "items"]
        or any(child.attrib for child in root)
        or any(
            element.tail not in (None, "")
            or (len(element) and element.text not in (None, ""))
            for element in root.iter()
        )
    ):
        raise GenerateError("Magic.SpiceExtraction XML feedback root schema changed")
    cells, categories, items = list(root)
    if (
        cells.attrib
        or len(cells) != 1
        or cells[0].tag != "cell"
        or cells[0].attrib
        or len(cells[0]) != 1
        or cells[0][0].tag != "name"
        or cells[0][0].attrib
        or len(cells[0][0])
        or cells[0][0].text != top
    ):
        raise GenerateError("Magic.SpiceExtraction XML feedback cell identity changed")
    if len(categories) != len(EXPECTED_MAGIC_FEEDBACK) or len(items) != len(
        EXPECTED_MAGIC_FEEDBACK
    ):
        raise GenerateError("Magic.SpiceExtraction XML feedback count changed")

    polygon_pattern = re.compile(
        r"polygon: \(([-0-9.]+),([-0-9.]+);([-0-9.]+),([-0-9.]+);"
        r"([-0-9.]+),([-0-9.]+);([-0-9.]+),([-0-9.]+)\)"
    )
    category_records: list[dict[str, object]] = []
    for index, ((expected_name, description), category, item, box) in enumerate(
        zip(EXPECTED_MAGIC_FEEDBACK, categories, items, boxes, strict=True)
    ):
        if (
            category.tag != "category"
            or category.attrib
            or [child.tag for child in category] != ["name", "description"]
            or any(child.attrib or len(child) for child in category)
            or category[0].text != expected_name
            or category[1].text != description
        ):
            raise GenerateError(
                f"Magic.SpiceExtraction XML feedback category {index} changed"
            )
        if (
            item.tag != "item"
            or item.attrib
            or [child.tag for child in item]
            != ["cell", "category", "visited", "multiplicity", "values"]
            or any(child.attrib for child in item)
            or item[0].text != top
            or item[1].text != f"'{expected_name}'"
            or item[2].text != "false"
            or item[3].text != "1"
            or any(len(child) for child in item[:4])
            or len(item[4]) != 2
            or [child.tag for child in item[4]] != ["value", "value"]
            or any(child.attrib or len(child) for child in item[4])
            or item[4][1].text != "text: 'None'"
        ):
            raise GenerateError(
                f"Magic.SpiceExtraction XML feedback item {index} changed"
            )
        polygon = polygon_pattern.fullmatch(item[4][0].text or "")
        if polygon is None:
            raise GenerateError(
                f"Magic.SpiceExtraction XML feedback polygon {index} changed"
            )
        try:
            coordinates = tuple(Decimal(value) for value in polygon.groups())
        except InvalidOperation as exc:
            raise GenerateError(
                f"Magic.SpiceExtraction XML feedback polygon {index} is invalid"
            ) from exc
        x0, y0, x1, y1 = (Decimal(value) / 200 for value in box)
        expected_coordinates = (x0, y0, x1, y0, x1, y1, x0, y1)
        if coordinates != expected_coordinates:
            raise GenerateError(
                f"Magic.SpiceExtraction text/XML feedback box {index} differs"
            )
        die_x0, die_y0, die_x1, die_y1 = (
            Decimal(value) / 1000 for value in TT_DIE_BBOX_DBU
        )
        if not all(
            die_x0 <= x <= die_x1 and die_y0 <= y <= die_y1
            for x, y in zip(coordinates[0::2], coordinates[1::2], strict=True)
        ):
            raise GenerateError(
                f"Magic.SpiceExtraction feedback polygon {index} lies outside the die"
            )
        category_records.append(
            {
                "description": description,
                "item_count": 1,
                "multiplicity": 1,
                "name": expected_name,
            }
        )

    artifacts = artifact_records(extraction_directory, (text_path, xml_path))
    report = {
        "artifacts": [
            {"path": name, **record} for name, record in sorted(artifacts.items())
        ],
        "categories": category_records,
        "category_count": len(category_records),
        "item_count": len(items),
        "status": "accepted-exact",
        "top": top,
        "total_multiplicity": sum(
            int(record["multiplicity"]) for record in category_records
        ),
    }
    if report["total_multiplicity"] != 3:
        raise GenerateError("Magic.SpiceExtraction feedback total differs from its log")
    return report, (text_path, xml_path)


def _expected_gds_step_diagnostics(
    run_directory: Path, top: str
) -> list[tuple[Path, dict[str, object], tuple[str, ...]]]:
    lexical_run = run_directory.absolute()
    if run_directory.is_symlink() or not run_directory.is_dir():
        raise GenerateError("LibreLane run directory has a symlinked or invalid path")
    run_directory = lexical_run
    boundary = f"CIF file read error: Warning:  Cell {top} boundary was redefined."
    specifications = (
        (
            r"[1-9][0-9]*-magic-drc",
            "magic-drc.log",
            "Magic.DRC",
            {"MAGIC_DRC_USE_GDS": True},
            (
                (EXPECTED_MAGIC_RLIMIT_WARNING, "accepted-pinned-magic-runtime-limit"),
                (EXPECTED_MAGIC_CALMA_WARNING, "accepted-pinned-magic-gds-read"),
                (boundary, "accepted-pinned-top-boundary-redefinition"),
            ),
        ),
        (
            r"[1-9][0-9]*-magic-spiceextraction",
            "magic-spiceextraction.log",
            "Magic.SpiceExtraction",
            {
                "MAGIC_EXT_ABSTRACT": False,
                "MAGIC_EXT_ABSTRACT_CELLS": None,
                "MAGIC_EXT_SHORT_RESISTOR": False,
                "MAGIC_EXT_UNIQUE": "all",
                "MAGIC_EXT_USE_GDS": True,
            },
            (
                (EXPECTED_MAGIC_RLIMIT_WARNING, "accepted-pinned-magic-runtime-limit"),
                (EXPECTED_MAGIC_CALMA_WARNING, "accepted-pinned-magic-gds-read"),
                (boundary, "accepted-pinned-top-boundary-redefinition"),
                (
                    EXPECTED_MAGIC_FREE_WARNING,
                    "accepted-pinned-magic-feedback-allocation-diagnostic",
                ),
                (
                    "sky130_fd_sc_hd__decap_3: 2 warnings",
                    "accepted-pinned-pdk-cell-extraction-summary",
                ),
                (
                    "sky130_fd_sc_hd__diode_2: 1 warning",
                    "accepted-pinned-pdk-cell-extraction-summary",
                ),
                ("Total of 3 warnings.", "accepted-pinned-magic-extraction-total"),
            ),
        ),
        (
            r"[1-9][0-9]*-netgen-lvs",
            "netgen-lvs.log",
            "Netgen.LVS",
            {
                "LVS_FLATTEN_CELLS": None,
                "LVS_IGNORE_CELLS": None,
                "LVS_INCLUDE_MARCO_NETLISTS": False,
            },
            (
                (
                    EXPECTED_NETGEN_NAMESPACE_WARNINGS[0],
                    "accepted-pinned-netgen-namespace-advisory",
                ),
                (
                    EXPECTED_NETGEN_NAMESPACE_WARNINGS[1],
                    "accepted-pinned-netgen-namespace-advisory",
                ),
                (
                    EXPECTED_NETGEN_MIXED_FORMAT_WARNING,
                    "accepted-pinned-netgen-format-transition",
                ),
                (
                    EXPECTED_NETGEN_MIXED_FORMAT_WARNING,
                    "accepted-pinned-netgen-format-transition",
                ),
            ),
        ),
    )
    validated: list[tuple[Path, dict[str, object], tuple[str, ...]]] = []
    for directory_pattern, filename, step_id, expected_config, expected in specifications:
        directories = sorted(
            path
            for path in run_directory.iterdir()
            if path.is_dir() and re.fullmatch(directory_pattern, path.name)
        )
        if len(directories) != 1:
            raise GenerateError(
                f"expected exactly one {step_id} diagnostic source, found {directories!r}"
            )
        directory = directories[0]
        if directory.is_symlink():
            raise GenerateError(f"{step_id} diagnostic source directory is a symlink")
        config_path = directory / "config.json"
        log = directory / filename
        if (
            config_path.is_symlink()
            or not config_path.is_file()
            or log.is_symlink()
            or not log.is_file()
            or log.stat().st_size == 0
        ):
            raise GenerateError(f"{step_id} diagnostic source is missing, empty, or a symlink")
        try:
            config = json.loads(config_path.read_bytes())
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GenerateError(f"{step_id} diagnostic source has malformed configuration") from exc
        meta = config.get("meta") if isinstance(config, dict) else None
        if (
            not isinstance(meta, dict)
            or meta.get("librelane_version") != "3.0.5"
            or meta.get("step") != step_id
        ):
            raise GenerateError(f"{step_id} diagnostic source identity changed")
        if any(
            key not in config
            or type(config[key]) is not type(value)
            or config[key] != value
            for key, value in expected_config.items()
        ):
            raise GenerateError(f"{step_id} diagnostic source configuration changed")
        expected_literals = tuple(literal for literal, _ in expected)
        text = read_text(log)
        observed = _gds_diagnostic_candidate_lines(text)
        if observed != list(expected_literals):
            raise GenerateError(
                f"{step_id} diagnostic signature changed: observed={observed!r}"
            )
        if step_id in {"Magic.DRC", "Magic.SpiceExtraction"}:
            gds_read_preamble = (
                EXPECTED_MAGIC_CALMA_WARNING
                + "\nLibrary written using GDS-II Release 3.0\n"
                + f"Library name: {top}\n"
            )
            if text.count(gds_read_preamble) != 1:
                raise GenerateError(f"{step_id} GDS-read diagnostic context changed")
        if step_id == "Magic.SpiceExtraction":
            decap_feedback = (
                "Extracting sky130_fd_sc_hd__decap_3 into "
                "sky130_fd_sc_hd__decap_3.ext:\n"
                + EXPECTED_MAGIC_FREE_WARNING
                + "\nsky130_fd_sc_hd__decap_3: 2 warnings\n"
                "Extracting sky130_fd_sc_hd__fill_1 into "
                "sky130_fd_sc_hd__fill_1.ext:\n"
            )
            diode_feedback = (
                "Extracting sky130_fd_sc_hd__diode_2 into "
                "sky130_fd_sc_hd__diode_2.ext:\n"
                "sky130_fd_sc_hd__diode_2: 1 warning\n"
                f"Extracting {top} into {top}.ext:\n"
                "Total of 3 warnings.\nexttospice finished.\n"
            )
            def extraction_progress(endpoint: str) -> str:
                return (
                    rf"(?:Extracting (?!{re.escape(endpoint)} into )"
                    r"(sky130_fd_sc_hd__[A-Za-z0-9_$]+) into \1\.ext:\n)*"
                )

            decap_anchor = (
                "Extracting sky130_fd_sc_hd__fill_1 into "
                "sky130_fd_sc_hd__fill_1.ext:\n"
            )
            decap_feedback = re.escape(decap_feedback).replace(
                re.escape(decap_anchor),
                extraction_progress("sky130_fd_sc_hd__fill_1")
                + re.escape(decap_anchor),
            )
            diode_anchor = f"Extracting {top} into {top}.ext:\n"
            diode_feedback = re.escape(diode_feedback).replace(
                re.escape(diode_anchor),
                extraction_progress(top) + re.escape(diode_anchor),
            )
            if (
                text.count(decap_anchor) != 1
                or text.count(diode_anchor) != 1
                or len(re.findall(decap_feedback, text)) != 1
                or len(re.findall(diode_feedback, text)) != 1
            ):
                raise GenerateError(
                    "Magic.SpiceExtraction diagnostic context changed"
                )
        expected_set = set(expected_literals)
        filtered = "\n".join(
            line for line in text.splitlines() if line not in expected_set
        )
        audit_diagnostics(
            [log.relative_to(run_directory).as_posix()],
            Command(0, filtered, ""),
            TT_DIAGNOSTIC_LINE,
        )
        record = {
            "artifact": filename,
            "diagnostics": [
                {"count": 1, "disposition": disposition, "literal": literal}
                for literal, disposition in expected
            ],
            "expected_count": len(expected),
            "run_path": log.relative_to(run_directory).as_posix(),
            "sha256": hash_bytes(log.read_bytes()),
            "step": step_id,
            "unexpected_count": 0,
        }
        validated.append((log, record, expected_literals))
    return validated


def audit_expected_harden_diagnostics(
    run_directory: Path, harden_log: Path, top: str
) -> tuple[list[tuple[Path, dict[str, object], tuple[str, ...]]], dict[str, object]]:
    sources = _expected_gds_step_diagnostics(run_directory, top)
    lexical_harden = harden_log.absolute()
    if harden_log.is_symlink() or not harden_log.is_file() or harden_log.stat().st_size == 0:
        raise GenerateError("aggregate hardening log is missing, empty, or a symlink")
    harden_log = lexical_harden
    aggregate = ANSI_ESCAPE.sub("", read_text(harden_log))
    completion_markers = (
        "Check for Routing DRC errors clear",
        "Check for Magic DRC errors clear",
        "Check for KLayout DRC errors clear",
        "Check for LVS errors clear",
        "No setup violations found",
        "No hold violations found",
        "Flow complete",
    )
    missing_markers = [marker for marker in completion_markers if marker not in aggregate]
    if missing_markers:
        raise GenerateError(
            "aggregate hardening log is missing stock-flow completion evidence: "
            + ", ".join(missing_markers)
        )

    def literal(value: str) -> str:
        return re.escape(value)

    timestamp = r"\[\d{2}:\d{2}:\d{2}\]"

    def rich(
        first: str, source: str, *continuations: str
    ) -> tuple[re.Pattern[str], ...]:
        return (
            re.compile(
                rf"{timestamp} WARNING  {literal(first)}\s+{literal(source)}"
            ),
            *(re.compile(literal(" " * 20 + line)) for line in continuations),
        )

    def plain(*lines: str) -> tuple[re.Pattern[str], ...]:
        return tuple(re.compile(literal(line)) for line in lines)

    aggregate_renderings: list[tuple[str, tuple[re.Pattern[str], ...]]] = [
        (
            "ABC: Error: The network is combinational.",
            plain("ABC: Error: The network is combinational."),
        ),
        (
            "Bterm VPWR is declared as a 'POWER' pin. It will be ignored.",
            rich(
                "Bterm VPWR is declared as a 'POWER' pin. It will",
                "odb.py:71",
                "be ignored.",
            ),
        ),
        (
            "Bterm VGND is declared as a 'GROUND' pin. It will be ignored.",
            rich(
                "Bterm VGND is declared as a 'GROUND' pin. It will",
                "odb.py:71",
                "be ignored.",
            ),
        ),
        (
            "[RSZ-0020] found 2 floating nets.",
            rich("[RSZ-0020] found 2 floating nets.", "openroad.py:314"),
        ),
    ]
    for layer in (
        "mcon",
        "mcon",
        "via",
        "via",
        "via2",
        "via2",
        "via3",
        "via3",
        "via4",
        "via4",
    ):
        aggregate_renderings.append(
            (
                "[DRT-0349] LEF58_ENCLOSURE with no CUTCLASS is not supported. "
                f"Skipping for layer {layer}",
                rich(
                    "[DRT-0349] LEF58_ENCLOSURE with no CUTCLASS",
                    "openroad.py:314",
                    f"is not supported. Skipping for layer {layer}",
                ),
            )
        )
    magic_rlimit = plain(
        "WARNING: RLIMIT_NOFILE is above 1024 and Tcl_Version<9 this may cause runtime",
        "issues [rlim_cur=1048576]",
    )
    calma = plain(EXPECTED_MAGIC_CALMA_WARNING)
    cif_scale = plain(
        "CIF file read warning: CIF style sky130(): units rescaled by factor of 5 / 1"
    )
    cif_offgrid = plain(
        "CIF file read warning: Input off lambda grid by 2/5; snapped to grid."
    )
    for _ in range(2):
        aggregate_renderings.extend(
            (
                (EXPECTED_MAGIC_RLIMIT_WARNING, magic_rlimit),
                (EXPECTED_MAGIC_CALMA_WARNING, calma),
                (
                    "CIF style sky130(): units rescaled by factor of 5 / 1",
                    cif_scale,
                ),
                ("Input off lambda grid by 2/5; snapped to grid.", cif_offgrid),
            )
        )
    aggregate_renderings.append(
        (
            f"Cell '{top}' has (12) input pin(s) without antenna gate information. "
            "They might not be connected to a gate.",
            rich(
                f"Cell '{top}' has (12) input",
                "odb.py:71",
                "pin(s) without antenna gate information. They",
                "might not be connected to a gate.",
            ),
        )
    )
    boundary = f"CIF file read error: Warning:  Cell {top} boundary was redefined."
    boundary_rendering = plain(
        f"CIF file read error: Warning:  Cell {top} boundary was",
        "redefined.",
    )
    aggregate_renderings.extend(
        (
            (EXPECTED_MAGIC_RLIMIT_WARNING, magic_rlimit),
            (EXPECTED_MAGIC_CALMA_WARNING, calma),
            (boundary, boundary_rendering),
            (EXPECTED_MAGIC_RLIMIT_WARNING, magic_rlimit),
            (EXPECTED_MAGIC_CALMA_WARNING, calma),
            (boundary, boundary_rendering),
            (EXPECTED_MAGIC_FREE_WARNING, plain(EXPECTED_MAGIC_FREE_WARNING)),
            (
                "sky130_fd_sc_hd__decap_3: 2 warnings",
                plain("sky130_fd_sc_hd__decap_3: 2 warnings"),
            ),
            (
                "sky130_fd_sc_hd__diode_2: 1 warning",
                plain("sky130_fd_sc_hd__diode_2: 1 warning"),
            ),
            ("Total of 3 warnings.", plain("Total of 3 warnings.")),
            (
                EXPECTED_NETGEN_NAMESPACE_WARNINGS[0],
                plain(EXPECTED_NETGEN_NAMESPACE_WARNINGS[0]),
            ),
            (
                EXPECTED_NETGEN_NAMESPACE_WARNINGS[1],
                plain(EXPECTED_NETGEN_NAMESPACE_WARNINGS[1]),
            ),
        )
    )
    mixed_rendering = plain(
        "Warning:  A case-insensitive file has been read and so the      verilog file",
        "must be treated case-insensitive to match.",
    )
    aggregate_renderings.extend(
        (
            (EXPECTED_NETGEN_MIXED_FORMAT_WARNING, mixed_rendering),
            (EXPECTED_NETGEN_MIXED_FORMAT_WARNING, mixed_rendering),
            (
                "The following warnings were generated by the flow:",
                rich(
                    "The following warnings were generated by the",
                    "flow.py:699",
                    "flow:",
                ),
            ),
            (
                "[Odb.ApplyDEFTemplate] Bterm VPWR is declared as a 'POWER' pin. "
                "It will be ignored. (and 2 similar warnings)",
                rich(
                    "[Odb.ApplyDEFTemplate] Bterm VPWR is declared as",
                    "flow.py:701",
                    "a 'POWER' pin. It will be ignored. (and 2",
                    "similar warnings)",
                ),
            ),
            (
                "[OpenROAD.RepairDesignPostGPL] [RSZ-0020] found 2 floating nets.",
                rich(
                    "[OpenROAD.RepairDesignPostGPL] [RSZ-0020] found",
                    "flow.py:701",
                    "2 floating nets.",
                ),
            ),
            (
                "[OpenROAD.DetailedRouting] [DRT-0349] LEF58_ENCLOSURE with no "
                "CUTCLASS is not supported. Skipping for layer mcon "
                "(and 9 similar warnings)",
                rich(
                    "[OpenROAD.DetailedRouting] [DRT-0349]",
                    "flow.py:701",
                    "LEF58_ENCLOSURE with no CUTCLASS is not",
                    "supported. Skipping for layer mcon (and 9",
                    "similar warnings)",
                ),
            ),
        )
    )

    lines = aggregate.splitlines()
    stripped = [line.rstrip() for line in lines]
    retained: list[str] = []
    rendering_index = 0
    line_index = 0
    while line_index < len(stripped):
        patterns = (
            aggregate_renderings[rendering_index][1]
            if rendering_index < len(aggregate_renderings)
            else ()
        )
        if patterns and all(
            line_index + offset < len(stripped)
            and pattern.fullmatch(stripped[line_index + offset]) is not None
            for offset, pattern in enumerate(patterns)
        ):
            line_index += len(patterns)
            rendering_index += 1
            continue
        retained.append(lines[line_index])
        line_index += 1
    if rendering_index != len(aggregate_renderings):
        missing = aggregate_renderings[rendering_index][0]
        raise GenerateError(
            "aggregate hardening diagnostic inventory or order changed at "
            f"{rendering_index}: expected {missing!r}"
        )
    retained_text = "\n".join(retained)
    unexpected = _gds_diagnostic_candidate_lines(retained_text)
    if unexpected:
        raise GenerateError(
            f"aggregate hardening log has unexpected diagnostics: {unexpected!r}"
        )
    audit_diagnostics(
        ["tt_tool.py", "--harden", "--no-docker"],
        Command(0, retained_text, ""),
        TT_DIAGNOSTIC_LINE,
    )
    source_diagnostics = [
        diagnostic
        for _, record, _ in sources
        for diagnostic in record["diagnostics"]
    ]
    outer = {
        "artifact": "harden.log",
        "completion_markers": list(completion_markers),
        "diagnostics": source_diagnostics,
        "disposition": "diagnostics-validated-at-pinned-stock-step-sources",
        "expected_match_count": sum(int(item["count"]) for item in source_diagnostics),
        "sha256": hash_bytes(harden_log.read_bytes()),
        "unexpected_count": 0,
    }
    return sources, outer


def create_expected_tool_diagnostics_evidence(
    project: Path, harden_log: Path, top: str
) -> dict[str, object]:
    lexical_project = project.absolute()
    if project.is_symlink() or not project.is_dir():
        raise GenerateError("diagnostic evidence project has a symlinked or invalid path")
    run_directory = lexical_project / "runs" / "wokwi"
    sources, outer = audit_expected_harden_diagnostics(run_directory, harden_log, top)
    extraction_directories = [
        path.parent
        for path, record, _ in sources
        if record.get("step") == "Magic.SpiceExtraction"
    ]
    if len(extraction_directories) != 1:
        raise GenerateError("expected one Magic.SpiceExtraction feedback source")
    feedback, feedback_paths = validate_magic_extraction_feedback(
        extraction_directories[0], top
    )
    evidence_root = run_directory / "release-evidence"
    if evidence_root.is_symlink() or (evidence_root.exists() and not evidence_root.is_dir()):
        raise GenerateError("diagnostic evidence root is not a regular directory")
    output = evidence_root / "expected-tool-diagnostics"
    if output.is_symlink():
        raise GenerateError("expected tool diagnostics output is a symlink")
    if output.exists(): shutil.rmtree(output)
    output.mkdir(parents=True)
    raw_sources = [
        (harden_log, "harden.log"),
        *((path, str(record["artifact"])) for path, record, _ in sources),
        *((path, path.name) for path in feedback_paths),
    ]
    for source, artifact_name in raw_sources:
        destination = output / artifact_name
        shutil.copy2(source, destination)
        if destination.read_bytes() != source.read_bytes():
            raise GenerateError(f"diagnostic evidence copy differs: {artifact_name}")
    records = artifact_records(output, [output / name for _, name in raw_sources])
    report = {
        "artifacts": [
            {"path": name, **record} for name, record in sorted(records.items())
        ],
        "extraction_feedback": feedback,
        "kind": "expected-tool-diagnostics",
        "outer_rendering": outer,
        "schema": 1,
        "sources": [record for _, record, _ in sources],
        "status": "accepted-exact",
        "unexpected_count": 0,
    }
    report_path = output / "report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    (output / "report.sha256").write_text(
        f"{hash_bytes(report_path.read_bytes())}  report.json\n",
        encoding="utf-8",
        newline="\n",
    )
    validate_proof_artifacts(output, report, "expected tool diagnostics")
    return report


def validate_netgen_clean_result(raw: object, top: str) -> int:
    """Require every pinned Netgen JSON comparison record to be exactly clean."""

    if not isinstance(raw, list) or not raw:
        raise GenerateError("stock LVS result is not a non-empty record list")
    pins_only_keys = {"pins"}
    top_keys = {"badelements", "badnets", "devices", "name", "nets", "pins"}
    top_indices: list[int] = []
    full_names: set[str] = set()
    pins_only_count = 0
    full_count = 0
    observed_full = False
    special_cells: dict[str, dict[str, object]] = {}
    for index, record in enumerate(raw):
        if not isinstance(record, dict):
            raise GenerateError(f"stock LVS result record {index} is malformed")
        keys = set(record)
        if keys == top_keys:
            full_count += 1
            observed_full = True
            names = record.get("name")
            if (
                not isinstance(names, list)
                or len(names) != 2
                or not all(isinstance(name, str) and name for name in names)
                or names[0] != names[1]
                or names[0] in full_names
            ):
                raise GenerateError(
                    f"stock LVS comparison record {index} has invalid names"
                )
            name = names[0]
            full_names.add(name)
            if name == top:
                top_indices.append(index)
            elif not name.startswith("sky130_fd_sc_hd__"):
                raise GenerateError(
                    f"stock LVS comparison record {index} has an unexpected cell"
                )
            if record.get("badnets") != [] or record.get("badelements") != []:
                raise GenerateError(
                    f"stock LVS comparison record {index} is not clean"
                )
            nets = record.get("nets")
            if (
                not isinstance(nets, list)
                or len(nets) != 2
                or any(type(value) is not int or value <= 0 for value in nets)
                or nets[0] != nets[1]
            ):
                raise GenerateError(
                    f"stock LVS comparison record {index} has unequal nets"
                )
            for field in ("pins", "devices"):
                pair = record.get(field)
                if (
                    not isinstance(pair, list)
                    or len(pair) != 2
                    or not all(isinstance(side, list) for side in pair)
                    or pair[0] != pair[1]
                ):
                    raise GenerateError(
                        f"stock LVS comparison record {index} has unequal {field}"
                    )
                side = pair[0]
                if field == "pins" and (
                    not side
                    or any(not isinstance(pin, str) or not pin for pin in side)
                    or len(set(side)) != len(side)
                ):
                    raise GenerateError(
                        f"stock LVS comparison record {index} has invalid pins"
                    )
                if field == "devices" and (
                    not side
                    or any(
                        not isinstance(device, list)
                        or len(device) != 2
                        or not isinstance(device[0], str)
                        or not device[0]
                        or type(device[1]) is not int
                        or device[1] <= 0
                        for device in side
                    )
                    or len({device[0] for device in side}) != len(side)
                ):
                    raise GenerateError(
                        f"stock LVS comparison record {index} has invalid devices"
                    )
            if name in {
                "sky130_fd_sc_hd__decap_3",
                "sky130_fd_sc_hd__diode_2",
            }:
                special_cells[name] = record
            continue
        if keys != pins_only_keys or observed_full:
            raise GenerateError(
                f"stock LVS intermediate record {index} schema changed"
            )
        pins_only_count += 1
        pins = record["pins"]
        if (
            not isinstance(pins, list)
            or len(pins) != 2
            or not all(isinstance(side, list) for side in pins)
            or pins[0] != pins[1]
            or not pins[0]
            or any(not isinstance(pin, str) or not pin for pin in pins[0])
            or len(set(pins[0])) != len(pins[0])
        ):
            raise GenerateError(
                f"stock LVS intermediate record {index} is not clean"
            )
    if (
        len(raw) != EXPECTED_NETGEN_RECORD_COUNT
        or pins_only_count != EXPECTED_NETGEN_PINS_ONLY_RECORD_COUNT
        or full_count != EXPECTED_NETGEN_FULL_RECORD_COUNT
    ):
        raise GenerateError(
            "stock LVS result record inventory changed: "
            f"expected {EXPECTED_NETGEN_RECORD_COUNT} total / "
            f"{EXPECTED_NETGEN_PINS_ONLY_RECORD_COUNT} pins-only / "
            f"{EXPECTED_NETGEN_FULL_RECORD_COUNT} full, observed "
            f"{len(raw)} / {pins_only_count} / {full_count}"
        )
    if top_indices != [len(raw) - 1]:
        raise GenerateError(
            "stock LVS must contain exactly one final top comparison record"
        )
    expected_special = {
        "sky130_fd_sc_hd__decap_3": {
            "devices": [
                ["sky130_fd_pr__pfet_01v8_hvt", 1],
                ["sky130_fd_pr__nfet_01v8", 1],
            ],
            "nets": 4,
            "pins": ["VPB", "VNB", "VPWR", "VGND"],
        },
        "sky130_fd_sc_hd__diode_2": {
            "devices": [["sky130_fd_pr__diode_pw2nd_05v5", 1]],
            "nets": 2,
            "pins": ["VNB", "DIODE", "VGND", "VPB", "VPWR"],
        },
    }
    if set(special_cells) != set(expected_special):
        raise GenerateError("stock LVS lacks exact decap/diode comparisons")
    for name, expected in expected_special.items():
        record = special_cells[name]
        if (
            record["devices"] != [expected["devices"], expected["devices"]]
            or record["nets"] != [expected["nets"], expected["nets"]]
            or record["pins"] != [expected["pins"], expected["pins"]]
        ):
            raise GenerateError(
                f"stock LVS {name} comparison differs from the pinned model"
            )
    return len(raw)


def load_librelane_state(
    path: Path, description: str, expected_infinity_keys: frozenset[str]
) -> dict[str, object]:
    """Load a raw pinned LibreLane state while narrowly admitting its +Infinity metrics."""

    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise GenerateError(f"{description} is missing, empty, or a symlink: {path}")
    infinity = object()

    def unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
        result: dict[str, object] = {}
        for key, value in pairs:
            if key in result:
                raise GenerateError(f"{description} contains duplicate JSON key {key!r}")
            result[key] = value
        return result

    def parse_constant(token: str) -> object:
        if token != "Infinity":
            raise GenerateError(
                f"{description} contains forbidden non-finite JSON token {token}"
            )
        return infinity

    try:
        raw = json.loads(
            path.read_bytes(),
            object_pairs_hook=unique_object,
            parse_constant=parse_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GenerateError(f"{description} is malformed JSON") from exc
    if not isinstance(raw, dict):
        raise GenerateError(f"{description} is not a JSON object")

    observed: set[tuple[str, ...]] = set()

    def normalize(value: object, location: tuple[str, ...]) -> object:
        if value is infinity:
            observed.add(location)
            return math.inf
        if isinstance(value, float) and not math.isfinite(value):
            raise GenerateError(
                f"{description} contains an unapproved non-finite number at {location}"
            )
        if isinstance(value, dict):
            return {
                key: normalize(child, (*location, key))
                for key, child in value.items()
            }
        if isinstance(value, list):
            return [
                normalize(child, (*location, str(index)))
                for index, child in enumerate(value)
            ]
        return value

    result = normalize(raw, ())
    expected = {("metrics", key) for key in expected_infinity_keys}
    if observed != expected:
        raise GenerateError(
            f"{description} positive-Infinity metric inventory changed: "
            f"observed={sorted(observed)!r}, expected={sorted(expected)!r}"
        )
    assert isinstance(result, dict)
    return result


def source_snapshot(exclude: Path | None = None) -> tuple[str, str, str]:
    git = ["git", "-c", f"safe.directory={ROOT}"]
    head = run([*git, "rev-parse", "HEAD"], check=True, audit=True).stdout.strip()
    if not re.fullmatch(r"[0-9a-f]{40}", head):
        raise GenerateError(f"git reported an invalid source commit: {head!r}")
    status_command = [*git, "status", "--porcelain=v1", "--untracked-files=all"]
    status = run(status_command, check=True, audit=True).stdout
    excluded = None
    if exclude is not None:
        try:
            excluded = exclude.resolve().relative_to(ROOT.resolve())
        except ValueError as exc:
            raise GenerateError(f"excluded provenance path lies outside the repository: {exclude}") from exc

    listing = run(
        [*git, "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        check=True,
        audit=True,
    ).stdout
    relative_paths = sorted((Path(name) for name in listing.split("\0") if name), key=lambda path: os.fsencode(path))
    digest = hashlib.sha256()
    for relative in relative_paths:
        if relative.is_absolute() or ".." in relative.parts:
            raise GenerateError(f"git listed an unsafe source path: {relative}")
        if relative == excluded:
            continue
        path = ROOT / relative
        encoded = os.fsencode(relative)
        digest.update(len(encoded).to_bytes(8, "big")); digest.update(encoded)
        if path.is_symlink():
            data = os.fsencode(os.readlink(path)); kind = b"symlink"
        elif path.is_file():
            data = path.read_bytes(); kind = b"executable" if path.stat().st_mode & 0o111 else b"file"
        elif not path.exists():
            data = b""; kind = b"missing"
        else:
            raise GenerateError(f"unsupported tracked source path type: {relative}")
        digest.update(len(kind).to_bytes(8, "big")); digest.update(kind)
        digest.update(len(data).to_bytes(8, "big")); digest.update(data)
    source_digest = digest.hexdigest()
    if (run([*git, "rev-parse", "HEAD"], check=True, audit=True).stdout.strip() != head or
            run(status_command, check=True, audit=True).stdout != status):
        raise GenerateError("source tree changed while provenance was being computed")
    return head, status, source_digest


def source_provenance() -> dict[str, str | None]:
    git = ["git", "-c", f"safe.directory={ROOT}"]
    head, status, source_digest = source_snapshot()
    expected_commit = os.environ.get("GITHUB_SHA")
    if expected_commit:
        if head != expected_commit:
            raise GenerateError(f"checked-out commit {head} differs from GITHUB_SHA {expected_commit}")
        if status:
            raise GenerateError("CI source checkout is dirty:\n" + status[-3000:])

    origin_result = run([*git, "remote", "get-url", "origin"], check=False, audit=True)
    origin = origin_result.stdout.strip() if origin_result.returncode == 0 else "local-source"
    if not origin:
        raise GenerateError("git origin is empty")
    github = [os.environ.get(name) for name in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID")]
    workflow_url = f"{github[0]}/{github[1]}/actions/runs/{github[2]}" if all(github) else None
    commit = head if not status else f"{head}-dirty-{source_digest[:12]}"
    return {
        "repo": origin,
        "commit": commit,
        "workflow_url": workflow_url,
        "source_digest": f"sha256:{source_digest}",
    }


def source_identity(exclude: Path | None = None) -> tuple[str, str]:
    head, _, digest = source_snapshot(exclude)
    return head, digest


def source_files() -> list[Path]:
    files = sorted(path for path in SRC.rglob("*.v") if path.is_file() and path != DEFAULT_OUTPUT)
    if not files:
        raise GenerateError("no authored src/**/*.v files found")
    return files


def yaml_value(key: str) -> str:
    matches = re.findall(
        rf"^\s*{re.escape(key)}:\s*[\"']?([^\s\"'#]+)",
        read_text(ROOT / "info.yaml"),
        re.M,
    )
    if len(matches) != 1:
        raise GenerateError(
            f"info.yaml must define {key} exactly once, found {len(matches)}"
        )
    return matches[0]


def validate_info_yaml_canonical_keys(text: str) -> None:
    """Reject YAML key spellings that can hide aliases from literal cap checks."""

    for line_number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if "\t" in line:
            raise GenerateError(
                f"info.yaml:{line_number} contains a tab instead of canonical spaces"
            )
        if re.fullmatch(r" *-\s+.+", line):
            continue
        match = re.fullmatch(
            r"(?P<indent> *)(?P<key>[A-Za-z_][A-Za-z0-9_]*(?:\[[0-9]+\])?):(?:\s.*)?",
            line,
        )
        if match is None or len(match.group("indent")) % 2:
            raise GenerateError(
                f"info.yaml:{line_number} uses a noncanonical mapping key"
            )


def project_tile_allocation() -> str:
    text = read_text(ROOT / "info.yaml")
    validate_info_yaml_canonical_keys(text)
    lines = text.splitlines()
    project_lines = [
        index
        for index, line in enumerate(lines)
        if re.fullmatch(r"project:\s*(?:#.*)?", line)
    ]
    active_project_keys = [line for line in lines if re.match(r"^project\s*:", line)]
    if len(project_lines) != 1 or len(active_project_keys) != 1:
        raise GenerateError("info.yaml must contain exactly one literal project mapping")
    start = project_lines[0] + 1
    end = len(lines)
    for index in range(start, len(lines)):
        line = lines[index]
        if line and not line.startswith((" ", "#")):
            end = index
            break
    project_body = lines[start:end]
    entries: list[str] = []
    for line in project_body:
        match = re.fullmatch(
            r"  tiles:\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s#]+))\s*(?:#.*)?",
            line,
        )
        if match is not None:
            entries.append(next(value for value in match.groups() if value is not None))
    active_tile_keys = [line for line in lines if re.match(r"^ +tiles\s*:", line)]
    if len(entries) != 1 or len(active_tile_keys) != 1:
        raise GenerateError("info.yaml must contain exactly one literal project.tiles value")
    return entries[0]


def source_list() -> list[str]:
    text = read_text(ROOT / "info.yaml")
    match = re.search(r"^\s*source_files:\s*(?:#[^\n]*)?\n(?P<body>(?:\s+-[^\n]*\n)+)", text, re.M)
    if not match:
        raise GenerateError("info.yaml does not define source_files")
    return [line.split("-", 1)[1].split("#", 1)[0].strip().strip("\"'") for line in match.group("body").splitlines()]


def metadata() -> tuple[str, list[Path]]:
    if yaml_value("language").lower() != "verilog":
        raise GenerateError("info.yaml language must be Verilog")
    if source_list() != ["generated.v"]:
        raise GenerateError("info.yaml source_files must contain only generated.v")
    top = yaml_value("top_module")
    if not top.startswith("tt_um_"):
        raise GenerateError("top_module must start with tt_um_")
    return top, source_files()


def combined_source(sources: Sequence[Path]) -> str:
    chunks = []
    for path in sources:
        chunks.append(f"// source: {path.relative_to(ROOT).as_posix()}\n{normalize(read_text(path))}")
    return normalize("\n".join(chunks))


def strip_comments(text: str) -> str:
    return re.sub(r"//[^\n]*", " ", re.sub(r"/\*.*?\*/", " ", text, flags=re.S))


def split_ports(header: str) -> list[str]:
    parts, start, depth = [], 0, 0
    for index, char in enumerate(header):
        if char in "([{": depth += 1
        elif char in ")]}": depth -= 1
        elif char == "," and depth == 0:
            parts.append(header[start:index]); start = index + 1
    parts.append(header[start:])
    return parts


def validate_abi(text: str, top: str) -> None:
    clean = strip_comments(text)
    module = re.search(rf"\bmodule\s+{re.escape(top)}\s*\((.*?)\)\s*;(.*?)\bendmodule\b", clean, re.S)
    if not module:
        raise GenerateError(f"top module not found or has an unsupported declaration: {top}")
    observed: dict[str, tuple[str, int]] = {}
    header_names: list[str] = []
    direction, width = None, 1
    for raw in split_ports(module.group(1)):
        part = raw.strip()
        name = re.search(r"([A-Za-z_][A-Za-z0-9_$]*)\s*$", part)
        if name:
            header_names.append(name.group(1))
        found = re.search(r"\b(input|output|inout)\b", part, re.I)
        if found:
            direction, width = found.group(1).lower(), 1
        found = re.search(r"\[\s*(\d+)\s*:\s*(\d+)\s*\]", part)
        if found:
            width = abs(int(found.group(1)) - int(found.group(2))) + 1
        if direction and name:
            observed[name.group(1)] = (direction, width)
    for declaration in re.finditer(r"\b(input|output|inout)\b\s+(.*?);", module.group(2), re.I | re.S):
        direction = declaration.group(1).lower()
        found = re.search(r"\[\s*(\d+)\s*:\s*(\d+)\s*\]", declaration.group(2))
        width = abs(int(found.group(1)) - int(found.group(2))) + 1 if found else 1
        for raw in split_ports(declaration.group(2)):
            name = re.search(r"([A-Za-z_][A-Za-z0-9_$]*)\s*$", raw.strip())
            if name:
                observed[name.group(1)] = (direction, width)
    missing = sorted(set(PORTS) - set(observed))
    extra = sorted(set(header_names) - set(PORTS))
    wrong = {name: (PORTS[name], observed.get(name)) for name in PORTS if observed.get(name) != PORTS[name]}
    if missing or wrong or extra or sorted(header_names) != sorted(PORTS):
        raise GenerateError(f"Tiny Tapeout ABI mismatch: missing={missing}, wrong={wrong}, extra={extra}")


def arch_name() -> str:
    machine = platform.machine().lower()
    return {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, machine)


@lru_cache(maxsize=1)
def native_arch_name() -> str:
    header = Path(sys.executable).read_bytes()[:20]
    byteorder = {1: "little", 2: "big"}.get(header[5] if len(header) > 5 else 0)
    if header[:4] != b"\x7fELF" or byteorder is None or len(header) < 20:
        raise GenerateError("Python executable is not a supported ELF binary")
    executable = {62: "amd64", 183: "arm64"}.get(int.from_bytes(header[18:20], byteorder))
    userland = run(["dpkg", "--print-architecture"], check=True, audit=True).stdout.strip()
    observed = (arch_name(), executable, userland)
    if len(set(observed)) != 1 or executable not in SUPPORTED_ARCHES:
        raise GenerateError(f"native architecture mismatch: kernel, executable, userland={observed}")
    return executable


def require_tools() -> dict[str, str]:
    actual = native_arch_name()
    if actual not in SUPPORTED_ARCHES:
        raise GenerateError(f"unsupported native architecture: {actual}")
    missing = [tool for tool in REQUIRED_TOOLS if not shutil.which(tool)]
    if missing:
        raise GenerateError("missing required tools: " + ", ".join(missing))
    if os.environ.get("TT_OSS_CAD_RELEASE") != OSS_CAD_RELEASE:
        raise GenerateError("OSS CAD Suite release does not match the repository pin")
    if os.environ.get("TT_CIRCT_RELEASE") != CIRCT_RELEASE:
        raise GenerateError("CIRCT release does not match the repository pin")
    versions: dict[str, str] = {}
    for tool in REQUIRED_TOOLS:
        if tool in {"icepack", "iceunpack"}:
            # IceStorm's packers have no version interface; they come from the
            # checksum-pinned OSS CAD Suite archive validated above.
            versions[tool] = f"OSS CAD Suite {OSS_CAD_RELEASE}"
            continue
        versions[tool] = ""
        if tool == "yosys-abc":
            commands = ([tool, "-q", "version"],)
        elif tool == "actionlint":
            commands = ([tool, "-version"],)
        else:
            commands = tuple([tool, flag] for flag in ("--version", "-V", "-v"))
        for command in commands:
            result = run(command, timeout=20, audit=True)
            lines = [line.strip() for line in (result.stdout + "\n" + result.stderr).splitlines() if line.strip()]
            if not result.returncode and lines:
                versions[tool] = " | ".join(lines[:4])[:400]
                break
        if not versions[tool]:
            raise GenerateError(f"cannot determine tool version: {tool}")
    return versions


@lru_cache(maxsize=None)
def help_text(tool: str) -> str:
    result = run([tool, "--help"], timeout=20, check=True, audit=True)
    output = result.stdout + result.stderr
    if not output.strip():
        raise GenerateError(f"tool emitted empty help text: {tool}")
    return output


def deterministic_command(tool: str) -> list[str]:
    command = [tool]
    help_output = help_text(tool)
    if tool in {"circt-verilog", "firtool"}:
        if "--mlir-disable-threading" not in help_output:
            raise GenerateError(f"pinned {tool} is missing --mlir-disable-threading")
        command.append("--mlir-disable-threading")
    if tool == "firtool":
        for option in ("--num-threads=1", "--disable-all-randomization", "--strip-debug-info"):
            if option.split("=", 1)[0] not in help_output:
                raise GenerateError(f"pinned firtool is missing {option.split('=', 1)[0]}")
            command.append(option)
    return command


def format_verilog(paths: Sequence[Path], *, check: bool = False) -> None:
    command = ["verible-verilog-format", *FORMAT_FLAGS, "--verify" if check else "--inplace", *(str(path) for path in paths)]
    result = run(command, timeout=max(60, 30 * len(paths)), audit=True)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-3000:]
        action = "run 'python3 tools/generate.py format'" if check else "formatter failed"
        raise GenerateError(f"Verilog formatting check failed; {action}\n{detail}".rstrip())
    if not check:
        for path in paths:
            path.write_text(normalize_emitted(read_text(path)), encoding="utf-8", newline="\n")


def write_candidate(path: Path, text: str, recipe: str, top: str) -> Candidate:
    text = normalize_emitted(text)
    if recipe != "baseline":
        if "__tt_generated_unused" in text:
            raise GenerateError("CIRCT candidate collides with reserved lint-reference identifier")
        modules = list(re.finditer(rf"\bmodule\s+{re.escape(top)}\b.*?\bendmodule\b", text, re.S))
        if len(modules) != 1:
            raise GenerateError(
                f"expected exactly one top for Tiny Tapeout lint reference, found {len(modules)}"
            )
        module = modules[0]
        marker = "  wire __tt_generated_unused = &{ui_in, uio_in, ena, clk, rst_n, 1'b0};\n\n"
        text = text[:module.end() - len("endmodule")] + marker + text[module.end() - len("endmodule"):]
        if text.count("__tt_generated_unused") != 1:
            raise GenerateError("Tiny Tapeout lint-reference insertion was not exact")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(normalize_emitted(text), encoding="utf-8", newline="\n")
    return Candidate(recipe, path)


def quote(path: Path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def remaining_timeout(deadline: float, operation: str) -> int:
    remaining = math.ceil(deadline - time.monotonic())
    if remaining <= 0:
        raise GenerateError(f"{operation}: candidate-generation deadline reached")
    return remaining


def firtool_emit(mlir: Path, output: Path, deadline: float) -> None:
    common = [*deterministic_command("firtool"), str(mlir), "--format=mlir", "--verilog", "--verify-each"]
    options = "locationInfoStyle=none,omitVersionComment,noAlwaysComb,disallowLocalVariables,disallowPackedArrays,disallowDeclAssignments,emitWireInPorts"
    output.unlink(missing_ok=True)
    run(
        [*common, f"--lowering-options={options}", "-o", str(output)],
        timeout=remaining_timeout(deadline, "firtool"), check=True, audit=True,
    )
    if not output.exists() or not output.stat().st_size:
        raise GenerateError("firtool did not emit Verilog")
    output.write_text(normalize_emitted(read_text(output)), encoding="utf-8", newline="\n")


LOGICAL_NOT_ASSIGNMENT = re.compile(r"(?m)^(\s*assign\s+\S+\s*=\s*)!\s+([^;]+);$")
DYNAMIC_SHIFT_ASSIGNMENT = re.compile(
    r"(?m)^\s*assign\s+(?P<wire>[A-Za-z_][A-Za-z0-9_$]*)\s*=\s*[^;]+\s>>\s*spi_bit;$"
)
RESET_RELEASE_HELPER_ASSIGNMENT = re.compile(
    r"(?m)^(?P<indent>\s*)assign\s+(?P<wire>[A-Za-z_][A-Za-z0-9_$]*)\s*=\s*"
    r"rst_n\s*\?\s*\{\s*reset_release\[0\]\s*,\s*1'h1\s*\}\s*:\s*2'h0\s*;$"
)
ASYNC_REGISTERS = (
    "reset_release",
    "gp_latch_sync",
    "gp_clock_sync",
    "gp_data_sync",
)


def repair_circt_emission(
    text: str, *, logical_not_count: int, dynamic_shift_scalar_uses: int
) -> str:
    """Make the pinned tools' width intent explicit, with exact shape checks."""
    text = normalize_emitted(text)
    text, observed_logical_nots = LOGICAL_NOT_ASSIGNMENT.subn(r"\1~|\2;", text)
    if observed_logical_nots != logical_not_count or LOGICAL_NOT_ASSIGNMENT.search(text):
        raise GenerateError(
            "CIRCT emission logical-not shape changed: "
            f"expected {logical_not_count}, found {observed_logical_nots}"
        )

    shifts = list(DYNAMIC_SHIFT_ASSIGNMENT.finditer(text))
    if len(shifts) != 1:
        raise GenerateError(
            f"expected exactly one CIRCT dynamic right shift by spi_bit, found {len(shifts)}"
        )
    shift_wire = shifts[0].group("wire")
    declaration = re.compile(rf"(?m)^\s*wire\s+\[7:0\]\s+{re.escape(shift_wire)}\s*;$")
    if len(declaration.findall(text)) != 1:
        raise GenerateError(f"CIRCT dynamic shift result {shift_wire} is not exactly one 8-bit wire")
    scalar_use = f"{shift_wire}[0]"
    observed_scalar_uses = text.count(scalar_use)
    if observed_scalar_uses != dynamic_shift_scalar_uses:
        raise GenerateError(
            "CIRCT dynamic shift scalar-use shape changed: "
            f"expected {dynamic_shift_scalar_uses}, found {observed_scalar_uses}"
        )
    references = re.findall(
        rf"(?<![A-Za-z0-9_$]){re.escape(shift_wire)}(?![A-Za-z0-9_$])", text
    )
    expected_references = 2 + dynamic_shift_scalar_uses
    if len(references) != expected_references:
        raise GenerateError(
            f"expected declaration, driver, and {dynamic_shift_scalar_uses} consumers "
            f"for {shift_wire}; found {len(references)} references"
        )
    text = text.replace(scalar_use, f"|({shift_wire} & 8'h01)")
    if "ASYNC_REG" in text:
        raise GenerateError("CIRCT unexpectedly preserved or introduced ASYNC_REG metadata")
    for register in ASYNC_REGISTERS:
        declaration = re.compile(
            rf"(?m)^(?P<indent>\s*)reg\s+\[1:0\]\s+{re.escape(register)}\s*;$"
        )
        matches = list(declaration.finditer(text))
        if len(matches) != 1:
            raise GenerateError(
                f"expected exactly one 2-bit declaration for CDC register {register}, found {len(matches)}"
            )
        text = declaration.sub(
            rf'\g<indent>(* ASYNC_REG = "TRUE" *) reg [1:0] {register};', text, count=1
        )
    async_attribute = '(* ASYNC_REG = "TRUE" *)'
    observed_async_attributes = text.count(async_attribute)
    if observed_async_attributes != len(ASYNC_REGISTERS):
        raise GenerateError(
            "CIRCT CDC metadata repair emitted an unexpected attribute count: "
            f"expected {len(ASYNC_REGISTERS)}, found {observed_async_attributes}"
        )
    return normalize_emitted(text)


def repair_circt_reset_release_helper(text: str, *, expected_count: int) -> str:
    """Scalarize Yosys' dead upper bit in the reset-release helper, fail-closed."""
    text = normalize_emitted(text)
    helpers = list(RESET_RELEASE_HELPER_ASSIGNMENT.finditer(text))
    if len(helpers) != expected_count:
        raise GenerateError(
            "CIRCT reset-release helper shape changed: "
            f"expected {expected_count}, found {len(helpers)}"
        )
    if expected_count == 0:
        return text
    if expected_count != 1:
        raise GenerateError(f"unsupported CIRCT reset-release helper count: {expected_count}")

    helper = helpers[0]
    helper_wire = helper.group("wire")
    declaration = re.compile(
        rf"(?m)^(?P<indent>\s*)wire\s+\[1:0\]\s+{re.escape(helper_wire)}\s*;$"
    )
    consumer = re.compile(
        rf"(?m)^(?P<indent>\s*)reset_release\[0\]\s*<=\s*"
        rf"{re.escape(helper_wire)}\[0\]\s*;$"
    )
    declarations = list(declaration.finditer(text))
    consumers = list(consumer.finditer(text))
    references = re.findall(
        rf"(?<![A-Za-z0-9_$]){re.escape(helper_wire)}(?![A-Za-z0-9_$])", text
    )
    if len(declarations) != 1 or len(consumers) != 1 or len(references) != 3:
        raise GenerateError(
            f"CIRCT reset-release helper {helper_wire} is not exactly one declaration, "
            "driver, and consumer: "
            f"declarations={len(declarations)}, consumers={len(consumers)}, "
            f"references={len(references)}"
        )

    text = text.replace(
        helper.group(0), f"{helper.group('indent')}assign {helper_wire} = rst_n;", 1
    )
    text, declaration_count = declaration.subn(
        lambda match: f"{match.group('indent')}wire {helper_wire};", text, count=1
    )
    text, consumer_count = consumer.subn(
        lambda match: f"{match.group('indent')}reset_release[0] <= {helper_wire};",
        text,
        count=1,
    )
    repaired_references = re.findall(
        rf"(?<![A-Za-z0-9_$]){re.escape(helper_wire)}(?![A-Za-z0-9_$])", text
    )
    if (
        declaration_count != 1
        or consumer_count != 1
        or RESET_RELEASE_HELPER_ASSIGNMENT.search(text)
        or declaration.search(text)
        or consumer.search(text)
        or len(repaired_references) != 3
    ):
        raise GenerateError(f"CIRCT reset-release helper {helper_wire} repair was not exact")
    return normalize_emitted(text)


def circt_candidates(original: Path, top: str, deadline: float) -> tuple[list[Candidate], list[str]]:
    base = BUILD / "circt" / "base.mlir"
    base.parent.mkdir(parents=True, exist_ok=True)
    command = [*deterministic_command("circt-verilog"), str(original), "--top", top]
    if "--ir-hw" not in help_text("circt-verilog"):
        raise GenerateError("pinned circt-verilog is missing --ir-hw")
    command.append("--ir-hw")
    run(
        [*command, "-o", str(base)],
        timeout=remaining_timeout(deadline, "circt-verilog"), check=True, audit=True,
    )
    candidates: list[Candidate] = []
    failures: list[str] = []
    direct_raw = BUILD / "circt" / "direct-raw.v"
    if time.monotonic() >= deadline:
        failures.append("circt-direct: search deadline reached")
        return candidates, failures
    try:
        firtool_emit(base, direct_raw, deadline)
        direct = BUILD / "candidates" / "circt-direct.v"
        candidates.append(write_candidate(
            direct,
            repair_circt_reset_release_helper(
                repair_circt_emission(
                    read_text(direct_raw), logical_not_count=0, dynamic_shift_scalar_uses=2
                ),
                expected_count=0,
            ),
            "circt-direct",
            top,
        ))
    except GenerateError as exc:
        failures.append(f"circt-direct: {exc}")
        return candidates, failures

    if time.monotonic() >= deadline:
        failures.append("circt-shared: search deadline reached")
        return candidates, failures
    try:
        shared_raw = BUILD / "circt" / "shared-raw.v"
        script = BUILD / "circt" / "shared.ys"
        script.write_text("\n".join([
            f"read_verilog -D SYNTHESIS {quote(direct_raw)}",
            f"hierarchy -check -top {top}",
            "proc", "opt", "pmuxtree", "opt", "share", "opt", "opt_clean -purge",
            "check -assert", f"write_verilog -noattr {quote(shared_raw)}",
        ]) + "\n", encoding="utf-8", newline="\n")
        run(
            ["yosys", "-Q", "-s", str(script)],
            timeout=remaining_timeout(deadline, "circt-shared"),
            check=True,
            audit=True,
        )
        shared = BUILD / "candidates" / "circt-shared.v"
        candidates.append(write_candidate(
            shared,
            repair_circt_reset_release_helper(
                repair_circt_emission(
                    read_text(shared_raw), logical_not_count=8, dynamic_shift_scalar_uses=2
                ),
                expected_count=1,
            ),
            "circt-shared",
            top,
        ))
    except GenerateError as exc:
        failures.append(f"circt-shared: {exc}")
    return candidates, failures


def all_candidates(original: Path, top: str, deadline: float) -> tuple[list[Candidate], list[str], set[str]]:
    candidates = [write_candidate(BUILD / "candidates/baseline.v", read_text(original), "baseline", top)]
    failures: list[str] = []
    completed: set[str] = set()
    try:
        observed, errors = circt_candidates(original, top, deadline)
        candidates.extend(observed); failures.extend(errors)
        completed.update(candidate.recipe for candidate in observed)
    except GenerateError as exc:
        failures.append(f"CIRCT import: {exc}")
    unique: dict[str, Candidate] = {}
    for candidate in sorted(candidates, key=lambda item: item.recipe):
        unique.setdefault(hash_bytes(candidate.data), candidate)
    return list(unique.values()), failures, completed

def static_check(path: Path, top: str, *, complete: bool = False) -> None:
    checks: list[tuple[str, list[str], int]] = [
        ("iverilog", ["iverilog", "-g2005", "-Wall", "-s", top, "-o", str(BUILD / "syntax.out"), str(path)], 60),
        ("yosys", ["yosys", "-Q", "-p", f"read_verilog {quote(path)}; hierarchy -check -top {top}; proc; check -assert; scc -expect 0"], 90),
    ]
    if complete:
        # Verilator's DECLFILENAME check compares the file stem to the module name,
        # so lint a copy named after the top rather than the generator's work file.
        named = BUILD / "lint" / f"{top}.v"
        named.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, named)
        checks.extend([
            ("verilator", ["verilator", "--language", "1364-2005", "--lint-only", "-Wall", "--top-module", top, str(named)], 90),
            ("slang", ["slang", "--lint-only", str(path)], 90),
            ("verible", ["verible-verilog-syntax", "--verifytree", str(path)], 90),
        ])
    for _, command, timeout in checks:
        run(command, timeout=timeout, check=True, audit=True)
    if complete:
        probe = BUILD / "static.mlir"
        command = [*deterministic_command("circt-verilog"), str(path), "--top", top]
        if "--ir-hw" in help_text("circt-verilog"):
            command.append("--ir-hw")
        run([*command, "-o", str(probe)], check=True, audit=True)


def yosys_equivalent(gold: Path, gate: Path, top: str, *, negative: bool = False) -> bool:
    script = BUILD / "proof" / f"{gate.stem}.ys"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text("\n".join([
        f"read_verilog -formal {quote(gold)}", f"prep -flatten -top {top}", "design -stash gold", "design -reset",
        f"read_verilog -formal {quote(gate)}", f"prep -flatten -top {top}", "design -stash gate", "design -reset",
        f"design -copy-from gold -as gold {top}", f"design -copy-from gate -as gate {top}",
        "equiv_make gold gate equiv", "hierarchy -check -top equiv", "equiv_struct",
        "equiv_simple -undef -seq 1", "equiv_induct -undef -seq 1", "equiv_status -assert",
    ]) + "\n", encoding="utf-8", newline="\n")
    result = run(["yosys", "-Q", "-s", str(script)], timeout=150, audit=True)
    if not negative:
        return result.returncode == 0
    log = result.stdout + result.stderr
    return result.returncode != 0 and bool(re.search(r"(?:unproven.*\$equiv|equiv_status.*failed|equivalence.*failed)", log, re.I | re.S))


def eqy_equivalent(gold: Path, gate: Path, top: str, *, negative: bool = False) -> bool:
    suffix = "negative" if negative else "selected"
    config = BUILD / "proof" / f"{suffix}.eqy"
    work = BUILD / "proof" / f"eqy-{suffix}"
    config.write_text("\n".join([
        "[options]", "splitnets on", "", "[gold]", f"read_verilog -formal {quote(gold)}", f"prep -top {top}",
        "", "[gate]", f"read_verilog -formal {quote(gate)}", f"prep -top {top}",
        "", "[strategy sat]", "use sat", "depth 12",
        "", "[strategy pdr]", "use sby", "engine abc pdr", "timeout 45",
        "", "[strategy smt]", "use sby", "engine smtbmc bitwuzla", "depth 12", "timeout 45",
    ]) + "\n", encoding="utf-8", newline="\n")
    result = run(["eqy", "-f", "-j", "1", "-d", str(work), str(config)], timeout=180, audit=True)
    log = result.stdout + result.stderr
    if not negative:
        return result.returncode == 0 and bool(re.search(r"(?:Successfully proved designs equivalent|DONE \(PASS)", log, re.I))
    return result.returncode != 0 and bool(re.search(r"(?:Failed to prove equivalence|DONE \(FAIL|not equivalent)", log, re.I))


def simulation_tb(top: str) -> str:
    return normalize(f"""`timescale 1ns/1ps
`default_nettype none
module generated_tb;
  reg [7:0] ui_in, uio_in; wire [7:0] uo_out, uio_out, uio_oe;
  reg ena, clk, rst_n; integer i; reg [31:0] lfsr;
  {top} dut(.ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
    .uio_oe(uio_oe), .ena(ena), .clk(clk), .rst_n(rst_n));
  task emit; begin $display("%b", {{uo_out, uio_out, uio_oe}}); end endtask
  initial begin
    ui_in=0; uio_in=0; ena=0; clk=0; rst_n=0; #1; emit;
    for (i=0; i<65536; i=i+1) begin
      ui_in=i[7:0]; uio_in=i[15:8]; ena=1; rst_n=1; clk=0; #1; emit;
    end
    lfsr=32'h1;
    for (i=0; i<4096; i=i+1) begin
      lfsr={{lfsr[30:0],lfsr[31]^lfsr[21]^lfsr[1]^lfsr[0]}};
      ui_in=lfsr[7:0]; uio_in=lfsr[15:8]; ena=(i%17)!=0;
      rst_n=(i>3)&&((i%257)!=0); #1; clk=~clk; #1; emit;
    end
    $finish;
  end
endmodule
`default_nettype wire
""")


def simulation_digest(design: Path, top: str, simulator: str) -> str:
    directory = BUILD / "simulation" / simulator / design.stem
    if directory.exists(): shutil.rmtree(directory)
    directory.mkdir(parents=True)
    staged = directory / f"{top}.v"
    staged.write_text("`timescale 1ns/1ps\n" + read_text(design), encoding="utf-8", newline="\n")
    tb = directory / "generated_tb.v"; tb.write_text(simulation_tb(top), encoding="utf-8", newline="\n")
    if simulator == "iverilog":
        binary = directory / "simv"
        run(["iverilog", "-g2005", "-Wall", "-s", "generated_tb", "-o", str(binary), str(staged), str(tb)], timeout=180, check=True, audit=True)
        result = run(["vvp", str(binary)], timeout=180, check=True, audit=True)
    else:
        obj = directory / "obj"
        run(["verilator", "--binary", "--timing", "--language", "1364-2005", "--timescale", "1ns/1ps", "-Wall", "--top-module", "generated_tb", "--Mdir", str(obj), str(staged), str(tb)], timeout=240, check=True, audit=True)
        result = run([str(obj / "Vgenerated_tb")], timeout=180, check=True, audit=True)
    # Hash only the testbench $display vectors; simulator $finish banners embed the
    # per-design working path and would otherwise defeat the differential check.
    emitted = "\n".join(line for line in result.stdout.splitlines() if re.fullmatch(r"[01xzXZ]+", line))
    return hash_bytes(emitted.encode())


def validate_sta_timing_metrics(data: dict[str, Any], description: str) -> None:
    for family in STA_TIMING_FAMILIES:
        expected = {family, *(f"{family}__corner:{corner}" for corner in EXPECTED_STA_CORNERS)}
        present = {key for key in data if key == family or key.startswith(f"{family}__corner:")}
        if present != expected:
            raise GenerateError(
                f"{description} timing family {family} has unexpected corners: "
                f"missing={sorted(expected - present)}, extra={sorted(present - expected)}"
            )
        invalid = {
            key: data[key] for key in sorted(expected)
            if isinstance(data[key], bool) or not isinstance(data[key], (int, float)) or
            not math.isfinite(data[key]) or data[key] < 0
        }
        if invalid:
            raise GenerateError(f"{description} timing metrics are invalid: {invalid}")


def negative_control(text: str, top: str) -> str:
    module = re.search(rf"\bmodule\s+{re.escape(top)}\b.*?\bendmodule\b", text, re.S)
    if module:
        changed, count = re.subn(r"(\bassign\s+uo_out\s*=\s*)(.*?);", lambda item: f"{item.group(1)}({item.group(2)}) ^ 8'h01;", module.group(0), count=1, flags=re.S)
        if count:
            return normalize(text[:module.start()] + changed + text[module.end():])
    inner = "__generated_negative_inner"
    renamed, count = re.subn(rf"\bmodule\s+{re.escape(top)}\b", f"module {inner}", text, count=1)
    if count != 1:
        raise GenerateError("cannot construct negative control")
    wrapper = f"""
module {top}(input wire [7:0] ui_in, output wire [7:0] uo_out, input wire [7:0] uio_in,
 output wire [7:0] uio_out, output wire [7:0] uio_oe, input wire ena, input wire clk, input wire rst_n);
 wire [7:0] inner_uo_out;
 {inner} inner(.ui_in(ui_in),.uo_out(inner_uo_out),.uio_in(uio_in),.uio_out(uio_out),.uio_oe(uio_oe),.ena(ena),.clk(clk),.rst_n(rst_n));
 assign uo_out=inner_uo_out^8'h01;
endmodule
"""
    return normalize(renamed + wrapper)


def metric(candidate: Candidate, top: str) -> dict[str, float]:
    work, pdk = BUILD / "ppa" / candidate.recipe, BUILD / "pdk"
    expected_density = source_placement_density()
    if work.exists(): shutil.rmtree(work)
    (work / "src").mkdir(parents=True); pdk.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "info.yaml", work)
    for name in ("config.json", "pnr.sdc", "signoff.sdc"): shutil.copy2(SRC / name, work / "src" / name)
    stage_vsrc_model(work)
    (work / "src/generated.v").write_text(artifact(read_text(candidate.path)), encoding="utf-8", newline="\n")
    (work / "tt").symlink_to(TT_TOOLS, target_is_directory=True)
    env, python = librelane_environment(pdk)
    hardening_pdk = fetch_sky130_pdk(pdk, PDK_VERSION, env, python)
    tt_config_command = [python, str(TT_TOOLS / "tt_tool.py"), "--project-dir", str(work),
                         "--create-user-config"]
    tt_config = run(tt_config_command, cwd=work, env=env, timeout=300, check=True, audit=True)
    audit_diagnostics(tt_config_command, tt_config, TT_DIAGNOSTIC_LINE)
    run([python, "-m", "librelane", "--condensed", "--overwrite", "--run-tag", "ppa", "--pdk-root",
         str(pdk), "-j", "1", "--to", "OpenROAD.IRDropReport", "src/config_merged.json"],
        cwd=work, env=env, timeout=3600, check=True, audit=True)
    validate_resolved_floorplan_config(
        work / "src" / "runs" / "ppa",
        expected_density,
        hardening_pdk,
        f"{candidate.recipe} PPA",
    )
    utilization, active_area, area, metrics = gds_utilization(work / "src")
    data = json.loads(read_text(metrics)); data["design__instance__area"] = active_area
    wire_length = validate_wire_length_metrics(data, "post-route sky130")
    validate_irdrop_run(metrics)
    audit_gds_warnings(
        metrics.parent.parent, expect_signoff_diagnostics=False
    )
    names = {"asic_area_um2": "design__instance__area", "asic_power_w": "power__total",
             "asic_setup_slack_ns": "timing__setup__ws", "asic_setup_tns_ns": "timing__setup__tns",
             "asic_hold_slack_ns": "timing__hold__ws", "asic_hold_tns_ns": "timing__hold__tns"}
    missing = [name for name in names.values() if name not in data]
    if missing: raise GenerateError("post-route sky130 metrics are missing: " + ", ".join(missing))
    malformed = {
        source: data[source] for source in names.values()
        if isinstance(data[source], bool) or not isinstance(data[source], (int, float))
    }
    if malformed:
        raise GenerateError(f"post-route sky130 metrics are not numeric: {malformed}")
    observed = {name: float(data[source]) for name, source in names.items()}
    observed["asic_utilization_pct"] = utilization
    observed["asic_max_wire_length_um"] = wire_length["max_wire_length_um"]
    observed["asic_wire_length_threshold_um"] = wire_length["wire_length_threshold_um"]
    validate_sta_timing_metrics(data, "post-route sky130")
    violation_families = (
        "timing__setup_vio__count", "timing__hold_vio__count",
        "timing__setup_r2r_vio__count", "timing__hold_r2r_vio__count",
        "design__max_slew_violation__count", "design__max_cap_violation__count",
        "design__max_fanout_violation__count",
    )
    for family in violation_families:
        expected = {family, *(f"{family}__corner:{corner}" for corner in EXPECTED_STA_CORNERS)}
        present = {key for key in data if key == family or key.startswith(f"{family}__corner:")}
        if present != expected:
            raise GenerateError(
                f"post-route sky130 violation family {family} has unexpected corners: "
                f"missing={sorted(expected - present)}, extra={sorted(present - expected)}"
            )
        for key in expected:
            value = data[key]
            if (isinstance(value, bool) or not isinstance(value, (int, float)) or
                    not math.isfinite(value) or value < 0):
                raise GenerateError(f"post-route sky130 timing metric is invalid: {key}={value!r}")
            if value != 0:
                raise GenerateError(f"post-route sky130 timing violations are nonzero: {key}={value!r}")
    invalid = {name: value for name, value in observed.items() if not math.isfinite(value) or
               name in {"asic_area_um2", "asic_power_w"} and value <= 0}
    if invalid: raise GenerateError(f"post-route sky130 metrics are invalid: {invalid}")
    return observed


def score(candidate: Candidate, top: str) -> None:
    metrics = metric(candidate, top)
    raw_period = json.loads(read_text(SRC / "config.json"))["CLOCK_PERIOD"]
    if isinstance(raw_period, bool) or not isinstance(raw_period, (int, float)):
        raise GenerateError("CLOCK_PERIOD must be numeric")
    period = float(raw_period)
    if not math.isfinite(period) or period <= 0: raise GenerateError("CLOCK_PERIOD must be finite and positive")
    metrics["asic_apd"] = metrics["asic_area_um2"] * metrics["asic_power_w"] * max(0.001, period - metrics["asic_setup_slack_ns"])
    if not math.isfinite(metrics["asic_apd"]): raise GenerateError("post-route sky130 APD is not finite")
    candidate.metrics = {**metrics, "bytes": len(candidate.data)}


def select(candidates: Sequence[Candidate]) -> Candidate:
    timing_clean = [item for item in candidates if item.rejected is None and float(item.metrics["asic_setup_slack_ns"]) >= 0
             and float(item.metrics["asic_hold_slack_ns"]) >= 0 and float(item.metrics["asic_setup_tns_ns"]) >= 0
             and float(item.metrics["asic_hold_tns_ns"]) >= 0]
    synthesized = [item for item in timing_clean if item.recipe.startswith("circt-")]
    if not synthesized: raise GenerateError("no timing-clean CIRCT candidate")
    eligible = [item for item in timing_clean
                if float(item.metrics["asic_utilization_pct"]) < ASIC_UTILIZATION_LIMIT_PCT]
    if not eligible: raise GenerateError("no timing-clean candidate below the ASIC utilization limit")
    def key(item: Candidate) -> tuple[Any, ...]:
        return (float(item.metrics["asic_apd"]), float(item.metrics["asic_area_um2"]),
                -float(item.metrics["asic_setup_slack_ns"]), item.recipe)
    return min(eligible, key=key)


def markdown_without_code(text: str) -> str:
    lines, kept, fence = text.splitlines(), [], None
    for line in lines:
        marker = re.match(r"^\s*(```+|~~~+)", line)
        if marker:
            token = marker.group(1)[0]
            if fence is None:
                fence = token
            elif fence == token:
                fence = None
            kept.append("")
            continue
        kept.append("" if fence else line)
    return re.sub(r"`+[^`\n]*`+", "", "\n".join(kept))


def validate_markdown_links(paths: Sequence[Path]) -> list[str]:
    errors: list[str] = []
    root = ROOT.resolve()
    for path in sorted(item for item in paths if item.is_file() and item.suffix.lower() == ".md"):
        text = markdown_without_code(read_text(path))
        targets = []
        for pattern in (MARKDOWN_INLINE_LINK, MARKDOWN_REFERENCE_LINK, MARKDOWN_HTML_LINK):
            for match in pattern.finditer(text):
                target = next((value for value in match.groupdict().values() if value is not None), "")
                if target:
                    targets.append(target.replace("\\ ", " "))
        for target in targets:
            parsed = urllib.parse.urlsplit(target)
            if parsed.scheme or target.startswith("//"):
                continue
            destination = urllib.parse.unquote(parsed.path)
            badge = GITHUB_WORKFLOW_BADGE.fullmatch(destination)
            if badge:
                workflow = ROOT / ".github" / "workflows" / badge.group("workflow")
                if not workflow.is_file():
                    errors.append(f"missing workflow badge target: {path.relative_to(ROOT)} -> {target}")
                continue
            candidate = path if not destination else (
                ROOT / destination.lstrip("/") if destination.startswith("/") else path.parent / destination
            )
            resolved = candidate.resolve()
            try:
                resolved.relative_to(root)
            except ValueError:
                errors.append(f"repository-external Markdown target: {path.relative_to(ROOT)} -> {target}")
                continue
            if not resolved.exists():
                errors.append(f"missing Markdown target: {path.relative_to(ROOT)} -> {target}")
    return errors



def repository_hygiene() -> None:
    validate_vsrc_model()
    errors, folded = [], {}
    paths = []
    for directory, subdirectories, filenames in os.walk(ROOT, topdown=True):
        subdirectories[:] = sorted(name for name in subdirectories if name not in SKIP_DIRS)
        paths.extend(Path(directory) / name for name in (*subdirectories, *sorted(filenames)))
    for path in paths:
        relative = path.relative_to(ROOT)
        name = relative.as_posix()
        if unicodedata.normalize("NFC", name) != name: errors.append(f"non-NFC path: {name}")
        key = name.casefold(); folded.setdefault(key, []).append(name)
        if not path.is_file() or path.suffix.lower() not in TEXT_SUFFIXES and path.name not in TEXT_NAMES: continue
        data = path.read_bytes()
        if data.startswith(b"\xef\xbb\xbf"): errors.append(f"BOM: {name}")
        if b"\r" in data: errors.append(f"CR line ending: {name}")
        if b"\x00" in data: errors.append(f"NUL: {name}")
        try: data.decode("utf-8")
        except UnicodeDecodeError: errors.append(f"invalid UTF-8: {name}")
        if data and not data.endswith(b"\n"): errors.append(f"missing final LF: {name}")
        if data.endswith(b"\n\n"): errors.append(f"multiple final LFs: {name}")
        if any(line.endswith((b" ", b"\t")) for line in data.splitlines()): errors.append(f"trailing whitespace: {name}")
    for names in folded.values():
        if len(names) > 1: errors.append("case-colliding paths: " + ", ".join(names))
    errors.extend(validate_markdown_links(paths))
    workflows = sorted((ROOT / ".github" / "workflows").glob("*.yaml"))
    actionlint = shutil.which("actionlint")
    if not actionlint:
        errors.append("actionlint is required for workflow validation")
    elif not workflows:
        errors.append("no GitHub workflow files found")
    else:
        try:
            run([actionlint, *(str(path) for path in workflows)], check=True, audit=True)
        except GenerateError as exc:
            errors.append(str(exc))
    if DEFAULT_OUTPUT.exists() and stat.S_IMODE(DEFAULT_OUTPUT.stat().st_mode) != 0o644: errors.append("src/generated.v must be mode 0644")
    if stat.S_IMODE(Path(__file__).stat().st_mode) != 0o755: errors.append("tools/generate.py must be mode 0755")
    if errors: raise GenerateError("repository hygiene failed:\n" + "\n".join(errors))


def artifact(body: str) -> str:
    return normalize(f"// Generated; do not edit.\n{normalize_emitted(body)}")


def parse_artifact(path: Path) -> str:
    text = read_text(path)
    match = re.match(r"// Generated; do not edit\.\n(?P<body>.*)\Z", text, re.S)
    if not match: raise GenerateError("generated artifact header is missing or invalid")
    return match.group("body")


def check_artifact(path: Path) -> str:
    top, sources = metadata(); body = parse_artifact(path)
    if body.startswith("// generated-meta:"): raise GenerateError("generated metadata is not permitted")
    if BOOTSTRAP_MARKER in body: raise GenerateError("generated artifact still contains the bootstrap marker")
    if normalize(read_text(path)) != read_text(path): raise GenerateError("generated artifact is not canonical text")
    if body == combined_source(sources):
        recipe = "baseline"
    else:
        if not shutil.which("yosys"): raise GenerateError("checking an optimized artifact requires Yosys")
        original = BUILD / "check-original.v"; original.parent.mkdir(parents=True, exist_ok=True)
        original.write_text(combined_source(sources), encoding="utf-8", newline="\n")
        if not yosys_equivalent(original, path, top): raise GenerateError("generated artifact is not equivalent to its sources")
        recipe = "optimized"
    validate_abi(body, top); repository_hygiene()
    return recipe


FPGA_WRAPPER = """module tt_fpga_top (input clk, input rst_n, input [7:0] ui_in,
    output [7:0] uo_out, inout [7:0] uio);
  wire [7:0] uio_in, uio_out, uio_oe;
  {top} dut (.ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
      .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
  genvar i;
  generate for (i = 0; i < 8; i = i + 1) begin : g
    SB_IO #(.PIN_TYPE(6'b101001)) uio_pad (.PACKAGE_PIN(uio[i]),
        .OUTPUT_ENABLE(uio_oe[i]), .D_OUT_0(uio_out[i]), .D_IN_0(uio_in[i]));
  end endgenerate
endmodule
"""


def confirm_fpga(design: Path, top: str, representation: str) -> dict[str, int | float | str]:
    work = BUILD / "fpga"
    if work.exists(): shutil.rmtree(work)
    work.mkdir(parents=True)
    wrapper = work / "wrap.v"; wrapper.write_text(FPGA_WRAPPER.format(top=top), encoding="utf-8", newline="\n")
    netlist = work / "fpga.json"; constraints = work / "fabricfox-v2.pcf"
    abc9 = work / "abc9.script"
    asc = work / f"{top}.asc"; bitstream = work / f"{top}.bin"
    decoded = work / f"{top}.decoded.asc"; roundtrip = work / f"{top}.roundtrip.bin"
    ports = ["clk", "rst_n", *(f"ui_in[{index}]" for index in range(8)),
             *(f"uo_out[{index}]" for index in range(8)), *(f"uio[{index}]" for index in range(8))]
    pins = (20, 37, 13, 19, 18, 21, 23, 25, 26, 27,
            38, 42, 43, 44, 45, 46, 47, 48, 2, 4, 3, 6, 9, 10, 11, 12)
    constraints.write_text("".join(f"set_io {port} {pin}\n" for port, pin in zip(ports, pins, strict=True)), encoding="utf-8")
    # ABC9's default &scorr step warns on this combinational extracted network.
    # Use the independently replayed, diagnostic-free mapping recipe without it.
    abc9.write_text("&sweep\n&dc2\n&dch -f -r\n&ps\n&if {W} {D} {R} -v\n&mfs\n", encoding="utf-8", newline="\n")
    preflight = work / "fpga-preflight.ys"
    preflight.write_text("\n".join([
        f"read_verilog -D SYNTHESIS {quote(design)} {quote(wrapper)}",
        "read_verilog -D ICE40_HX -icells -lib +/ice40/cells_sim.v",
        "hierarchy -check -top tt_fpga_top", "proc", "check -assert", "scc -expect 0",
    ]) + "\n", encoding="utf-8", newline="\n")
    preflight_result = run(
        ["yosys", "-Q", "-s", str(preflight)], timeout=120, check=True, audit=True
    )
    synthesis = work / "fpga.ys"
    synthesis.write_text("\n".join([
        f"read_verilog -D SYNTHESIS {quote(design)} {quote(wrapper)}",
        "synth_ice40 -device u -top tt_fpga_top -run begin:map_luts",
        "check -latchonly -assert", "techmap -map +/ice40/latches_map.v",
        "read_verilog -D ICE40_HX -icells -lib -specify +/ice40/abc9_model.v",
        f"abc9 -W 250 -script {quote(abc9)}", "check -assert", "ice40_wrapcarry -unwrap",
        "check -assert", "techmap -map +/ice40/ff_map.v", "clean", "opt_lut -tech ice40",
        f"synth_ice40 -device u -top tt_fpga_top -run map_cells: -json {quote(netlist)}",
        "check -assert", "stat",
    ]) + "\n", encoding="utf-8")
    synthesis_result = run(
        ["yosys", "-Q", "-s", str(synthesis)], timeout=120, check=True, audit=True
    )
    (work / "01-synth.log").write_text(
        preflight_result.stdout + preflight_result.stderr
        + synthesis_result.stdout + synthesis_result.stderr,
        encoding="utf-8", newline="\n",
    )
    modules = json.loads(read_text(netlist)).get("modules", {})
    module_names = [
        name for name in ("tt_fpga_top", "\\tt_fpga_top")
        if isinstance(modules, dict) and name in modules
    ]
    designated_tops = [
        name
        for name, definition in modules.items()
        if isinstance(definition, dict)
        and isinstance(definition.get("attributes"), dict)
        and isinstance(definition["attributes"].get("top"), str)
        and re.fullmatch(r"0*1", definition["attributes"]["top"])
    ] if isinstance(modules, dict) else []
    if (
        len(module_names) != 1
        or designated_tops != module_names
        or not isinstance(modules[module_names[0]], dict)
    ):
        raise GenerateError("iCE40 synthesis did not emit one exact tt_fpga_top")
    module = modules[module_names[0]]
    top_attributes = module.get("attributes")
    if (
        not isinstance(top_attributes, dict)
        or "blackbox" in top_attributes
        or "whitebox" in top_attributes
    ):
        raise GenerateError("iCE40 tt_fpga_top is not the concrete mapped top")
    cells = module.get("cells")
    if not isinstance(cells, dict) or any(
        not isinstance(cell, dict) or not isinstance(cell.get("type"), str)
        for cell in cells.values()
    ):
        raise GenerateError("iCE40 synthesis emitted malformed mapped cells")
    cell_types = {cell["type"] for cell in cells.values()}
    if not cell_types <= FPGA_MAPPED_CELL_TYPES:
        raise GenerateError(
            f"iCE40 synthesis retained unexpected mapped cell types: "
            f"{sorted(cell_types - FPGA_MAPPED_CELL_TYPES)}"
        )
    for cell in cells.values():
        cell_type = cell["type"]
        definition = modules.get(cell_type) if isinstance(modules, dict) else None
        if cell_type == "$scopeinfo" and definition is None:
            continue
        attributes = definition.get("attributes") if isinstance(definition, dict) else None
        blackbox = attributes.get("blackbox") if isinstance(attributes, dict) else None
        if not isinstance(blackbox, str) or re.fullmatch(r"0*1", blackbox) is None:
            raise GenerateError(
                "iCE40 synthesis retained a reachable non-primitive hierarchy cell"
            )
    lut4 = sum(cell["type"] == "SB_LUT4" for cell in cells.values())
    clock_hz = yaml_value("clock_hz")
    if clock_hz != str(FPGA_TARGET_CLOCK_HZ):
        raise GenerateError(f"FPGA clock_hz must be exactly {FPGA_TARGET_CLOCK_HZ}")
    placement_freq = f"{FPGA_PLACEMENT_CLOCK_MHZ:g}"
    nextpnr_command = [
        "nextpnr-ice40", "--up5k", "--package", "sg48", "--json", str(netlist),
        "--pcf", str(constraints), "--freq", placement_freq,
        "--seed", str(FPGA_PLACEMENT_SEED), "--asc", str(asc),
    ]
    result = run(nextpnr_command, timeout=300)
    report = result.stdout + result.stderr
    (work / "02-nextpnr.log").write_text(report, encoding="utf-8", newline="\n")
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-3000:]
        raise GenerateError(f"command failed: {' '.join(nextpnr_command)}\n{detail}")
    audit_diagnostics(nextpnr_command, result)
    if re.search(r"\(FAIL at ", report): raise GenerateError("native iCE40 place-and-route missed the clock frequency")
    timing = [
        (name, float(actual), float(required))
        for name, actual, required in re.findall(
            r"Max frequency for clock ['\"]([^'\"]+)['\"]:\s*([0-9]+(?:\.[0-9]+)?)\s*MHz\s*"
            r"\(PASS at\s*([0-9]+(?:\.[0-9]+)?)\s*MHz\)", report
        )
    ]
    target = FPGA_PLACEMENT_CLOCK_MHZ
    clock_timing = [(name, actual, required) for name, actual, required in timing if "clk" in name.lower()]
    if (not clock_timing or any(actual < target or abs(required - target) > 0.05
                                for _, actual, required in clock_timing)):
        raise GenerateError(f"native iCE40 place-and-route did not prove clk at {placement_freq} MHz: {timing}")
    match = re.search(rf"ICESTORM_LC:\s*(\d+)\s*/\s*{FPGA_DEVICE_LOGIC_CELLS}\b", report)
    if not match: raise GenerateError("native iCE40 place-and-route did not report device utilization")
    logic_cells = int(match.group(1))
    if lut4 < 0 or lut4 > logic_cells or lut4 >= FPGA_LUT4_LIMIT:
        raise GenerateError(f"selected design must use fewer than {FPGA_LUT4_LIMIT} iCE40 LUT4s")
    if logic_cells >= FPGA_LOGIC_CELL_LIMIT:
        raise GenerateError(f"selected design must use fewer than {FPGA_LOGIC_CELL_LIMIT} iCE40 logic cells")
    for tool in ("icepack", "iceunpack"):
        if not shutil.which(tool):
            raise GenerateError(f"missing required FPGA bitstream tool: {tool}")
    run(["icepack", str(asc), str(bitstream)], timeout=60, check=True, audit=True)
    if not bitstream.is_file() or bitstream.stat().st_size <= 0:
        raise GenerateError("icepack did not emit a nonempty iCE40 bitstream")
    run(["iceunpack", str(bitstream), str(decoded)], timeout=60, check=True, audit=True)
    if not decoded.is_file() or not re.search(r"(?m)^\.device 5k\s*$", read_text(decoded)):
        raise GenerateError("iceunpack did not decode an UP5K ASCII configuration")
    run(["icepack", str(decoded), str(roundtrip)], timeout=60, check=True, audit=True)
    if roundtrip.read_bytes() != bitstream.read_bytes():
        raise GenerateError("iCE40 bitstream failed the iceunpack/icepack round trip")
    return {
        "representation": representation,
        "device": "up5k", "package": "sg48", "seed": FPGA_PLACEMENT_SEED,
        "target_clock_mhz": FPGA_TARGET_CLOCK_MHZ,
        "placement_clock_mhz": FPGA_PLACEMENT_CLOCK_MHZ,
        "device_logic_cells": FPGA_DEVICE_LOGIC_CELLS,
        "lut4_limit": FPGA_LUT4_LIMIT,
        "logic_cell_limit": FPGA_LOGIC_CELL_LIMIT,
        "wrapper_sha256": hashlib.sha256(wrapper.read_bytes()).hexdigest(),
        "pcf_sha256": hashlib.sha256(constraints.read_bytes()).hexdigest(),
        "preflight_sha256": hashlib.sha256(preflight.read_bytes()).hexdigest(),
        "synthesis_script_sha256": hashlib.sha256(synthesis.read_bytes()).hexdigest(),
        "abc9_sha256": hashlib.sha256(abc9.read_bytes()).hexdigest(),
        "logic_cells": logic_cells, "lut4": lut4,
        "clock_mhz": min(actual for _, actual, _ in clock_timing),
        "netlist_sha256": hashlib.sha256(netlist.read_bytes()).hexdigest(),
        "asc_sha256": hashlib.sha256(asc.read_bytes()).hexdigest(),
        "synth_log_sha256": hashlib.sha256((work / "01-synth.log").read_bytes()).hexdigest(),
        "nextpnr_log_sha256": hashlib.sha256((work / "02-nextpnr.log").read_bytes()).hexdigest(),
        "bitstream_bytes": bitstream.stat().st_size,
        "bitstream_sha256": hashlib.sha256(bitstream.read_bytes()).hexdigest(),
    }


def validate_stale_rtl_result_rejection() -> None:
    results = ROOT / "test" / "results.xml"
    results.write_text(
        '<testsuites><testsuite name="RTL regression" tests="1" checks="892">'
        '<testcase name="design-specific regression"/></testsuite></testsuites>\n',
        encoding="utf-8",
        newline="\n",
    )
    with tempfile.TemporaryDirectory(prefix="rtl-stale-result-") as temporary:
        directory = Path(temporary)
        marker = directory / "vvp-invoked"
        fake_vvp = directory / "vvp"
        fake_vvp.write_text(
            '#!/bin/sh\n: > "$RTL_STALE_VVP_MARKER"\nexit 0\n',
            encoding="utf-8",
            newline="\n",
        )
        fake_vvp.chmod(0o755)
        probe_env = environment()
        probe_env["PATH"] = str(directory) + os.pathsep + probe_env.get("PATH", "")
        probe_env["RTL_STALE_VVP_MARKER"] = str(marker)
        command = ["make", "-C", str(ROOT / "test")]
        result = run(command, timeout=300, check=False, audit=False, env=probe_env)
        output = result.stdout + "\n" + result.stderr
        if result.returncode == 0:
            raise GenerateError("RTL Make target accepted an early simulator exit")
        if not marker.is_file():
            raise GenerateError("RTL stale-result probe did not reach the substituted simulator")
        if "test -s results.xml" not in output:
            raise GenerateError("RTL stale-result probe failed before its nonempty-result gate")
        if results.exists():
            raise GenerateError("RTL Make target retained stale results.xml after an early simulator exit")


def full_build(top: str, sources: Sequence[Path], seconds: int) -> tuple[str, dict[str, Any]]:
    versions = require_tools(); format_verilog(sources, check=True)
    validate_stale_rtl_result_rejection()
    run(["make", "-C", str(ROOT / "test")], timeout=1200, check=True, audit=True)
    try:
        rtl_root = ET.parse(ROOT / "test" / "results.xml").getroot()
    except (OSError, ET.ParseError) as exc:
        raise GenerateError(f"RTL regression did not emit valid results.xml: {exc}") from exc
    rtl_suites = rtl_root.findall("testsuite")
    rtl_cases = rtl_suites[0].findall("testcase") if len(rtl_suites) == 1 else []
    if (rtl_root.tag != "testsuites" or len(rtl_root) != 1 or len(rtl_suites) != 1 or
            len(rtl_suites[0]) != 1 or len(rtl_cases) != 1 or
            rtl_cases[0].get("name") != "design-specific regression" or len(rtl_cases[0]) != 0 or
            rtl_suites[0].get("name") != "RTL regression" or rtl_suites[0].get("tests") != "1" or
            rtl_suites[0].get("failures") not in (None, "0") or rtl_suites[0].get("checks") != "1648" or
            rtl_suites[0].findall(".//failure")):
        raise GenerateError("RTL regression did not report exactly 1648 passing checks")
    if BUILD.exists(): shutil.rmtree(BUILD)
    BUILD.mkdir(parents=True)
    original = BUILD / "original.v"; original.write_text(combined_source(sources), encoding="utf-8", newline="\n")
    format_verilog([original]); validate_abi(read_text(original), top); static_check(original, top, complete=True)
    deadline = time.monotonic() + seconds
    candidates, failures, completed = all_candidates(original, top, deadline)
    required = {"circt-direct", "circt-shared"}
    missing = sorted(required - completed)
    if failures or missing:
        raise GenerateError(f"CIRCT candidate generation incomplete: missing={missing}, failures={failures}")
    for candidate in candidates:
        try:
            validate_abi(read_text(candidate.path), top); static_check(candidate.path, top)
            if candidate.recipe != "baseline" and not yosys_equivalent(original, candidate.path, top):
                raise GenerateError("Yosys equivalence failed")
            score(candidate, top)
        except GenerateError as exc:
            candidate.rejected = str(exc)
    rejected = {item.recipe: item.rejected for item in candidates if item.rejected is not None}
    if rejected: raise GenerateError(f"candidate validation failed: {rejected}")
    baseline = next(item for item in candidates if item.recipe == "baseline")
    selected = select(candidates)
    format_verilog([selected.path])
    selected.metrics["bytes"] = len(selected.data)
    static_check(selected.path, top, complete=True)
    if not yosys_equivalent(original, selected.path, top): raise GenerateError("selected Yosys equivalence failed")
    if not eqy_equivalent(original, selected.path, top): raise GenerateError("selected EQY equivalence failed")
    negative = BUILD / "negative.v"; negative.write_text(negative_control(read_text(original), top), encoding="utf-8", newline="\n")
    if not yosys_equivalent(original, negative, top, negative=True): raise GenerateError("Yosys negative control was not detected")
    if not eqy_equivalent(original, negative, top, negative=True): raise GenerateError("EQY negative control was not detected")
    same_design = selected.data == original.read_bytes()
    for simulator in ("iverilog", "verilator"):
        reference = simulation_digest(original, top, simulator)
        observed = reference if same_design else simulation_digest(selected.path, top, simulator)
        if observed != reference: raise GenerateError(f"{simulator} differential simulation failed")
        if simulation_digest(negative, top, simulator) == reference: raise GenerateError(f"{simulator} negative control was not detected")
    fpga_placed = confirm_fpga(selected.path, top, selected.recipe)
    generated = artifact(read_text(selected.path))
    fpga_placed["generated_sha256"] = hash_bytes(generated.encode("utf-8"))
    report = {
        "arch": native_arch_name(), "failures": failures, "kind": "build", "schema": 1, "top": top,
        "selected": selected.recipe, "selected_metrics": selected.metrics,
        "fpga_placed": fpga_placed, "baseline_metrics": baseline.metrics,
        "candidates": [{"recipe": item.recipe, "metrics": item.metrics, "rejected": item.rejected} for item in candidates],
        "tools": versions,
    }
    return generated, report


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8", newline="\n"); os.chmod(temporary, 0o644); os.replace(temporary, path)


def build_command(args: argparse.Namespace) -> int:
    top, sources = metadata(); repository_hygiene()
    output = Path(args.output).resolve() if args.output else DEFAULT_OUTPUT
    excluded = DEFAULT_OUTPUT if output == DEFAULT_OUTPUT.resolve() else None
    identity = source_identity(excluded)
    provenance = source_provenance()
    text, report = full_build(top, sources, args.deadline)
    if source_identity(excluded) != identity:
        raise GenerateError("source provenance changed while the native build was running")
    atomic_write(output, text)
    check_artifact(output)
    report["design_sha256"] = hash_bytes(output.read_bytes())
    if source_identity(excluded) != identity:
        raise GenerateError("source provenance changed while native build evidence was being produced")
    final_provenance = source_provenance()
    if excluded is None and final_provenance != provenance:
        raise GenerateError("source provenance changed while native build evidence was being produced")
    if output.read_bytes() != text.encode("utf-8"):
        raise GenerateError("generated artifact changed while native build evidence was being produced")
    report["provenance"] = final_provenance
    print(json.dumps(report, sort_keys=True, separators=(",", ":")))
    return 0


def check_command(args: argparse.Namespace) -> int:
    recipe = check_artifact(Path(args.path).resolve() if args.path else DEFAULT_OUTPUT)
    env, python = librelane_environment(GDS_BUILD / "pdk")
    docs_command = [python, str(TT_TOOLS / "tt_tool.py"), "--project-dir", str(ROOT), "--check-docs"]
    docs = run(docs_command, env=env, timeout=300, check=True, audit=True)
    audit_diagnostics(docs_command, docs, TT_DIAGNOSTIC_LINE)
    print(f"generated: check passed ({recipe})")
    return 0


def format_command(args: argparse.Namespace) -> int:
    _, sources = metadata()
    if not shutil.which("verible-verilog-format"): raise GenerateError("missing required tool: verible-verilog-format")
    if args.check: repository_hygiene()
    else:
        for path in sources: path.write_text(normalize(read_text(path)), encoding="utf-8", newline="\n")
    format_verilog(sources, check=args.check); repository_hygiene()
    print(f"generated: formatting {'check passed' if args.check else 'updated'}")
    return 0


def librelane_environment(pdk_root: Path) -> tuple[dict[str, str], str]:
    if not LIBRELANE_ENV.exists() or not TT_TOOLS.exists():
        raise GenerateError("LibreLane sky130 tools are not installed in this devcontainer image")
    env: dict[str, str] = {}
    for line in read_text(LIBRELANE_ENV).splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1); env[key] = value
    env["PATH"] = env.get("PATH", "") + os.pathsep + os.environ.get("PATH", "")
    env["HOME"] = os.environ.get("HOME", str(GDS_BUILD))
    env["PDK_ROOT"] = str(pdk_root); env["PDK"] = "sky130A"
    env.update({"LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TZ": "UTC",
                "SOURCE_DATE_EPOCH": "0", "PYTHONHASHSEED": "0", "NO_COLOR": "1"})
    for directory in env["PATH"].split(os.pathsep):
        candidate = Path(directory) / "python3"
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return env, str(candidate)
    raise GenerateError("LibreLane python interpreter not found")


def fetch_sky130_pdk(pdk: Path, version: str, env: dict[str, str], python: str) -> Path:
    pdk.mkdir(parents=True, exist_ok=True)
    fetch_env = dict(env)
    fetch_env["PDK_ROOT"] = str(pdk)
    command = [python, "-m", "ciel", "fetch", "--pdk-root", str(pdk), "--pdk", "sky130", version]
    run(command, env=fetch_env, timeout=1800, check=True, audit=True)
    version_root = pdk / "ciel" / "sky130" / "versions" / version
    sources = version_root / "sky130A" / "SOURCES"
    if not sources.is_file() or read_text(sources).strip() != f"open_pdks {version}":
        raise GenerateError(f"fetched sky130 PDK does not match pin {version}")
    return version_root


def gds_utilization(project: Path) -> tuple[float, float, Path, Path]:
    finals = sorted((project / "runs").glob("*/final/metrics.json"))
    if not finals: raise GenerateError("LibreLane did not emit final metrics")
    def reject_duplicate(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise GenerateError(f"LibreLane metrics duplicate key {key!r}")
            result[key] = value
        return result

    def load_metrics(path: Path) -> dict[str, Any]:
        data = json.loads(
            read_text(path),
            object_pairs_hook=reject_duplicate,
            parse_float=Decimal,
            parse_int=Decimal,
            parse_constant=lambda token: (
                math.inf
                if token == "Infinity"
                else (_ for _ in ()).throw(
                    GenerateError(
                        f"LibreLane metrics contain non-finite number {token}"
                    )
                )
            ),
        )
        if not isinstance(data, dict):
            raise GenerateError(f"LibreLane metrics are not a JSON object: {path}")
        return data

    final = finals[-1]
    core_value = load_metrics(final).get("design__core__area")
    if isinstance(core_value, bool) or not isinstance(core_value, (int, float, Decimal)):
        raise GenerateError("LibreLane core area is not numeric")
    core_decimal = (
        core_value if isinstance(core_value, Decimal) else Decimal(str(core_value))
    )
    if not core_decimal.is_finite() or core_decimal != TT_CORE_AREA_UM2:
        raise GenerateError(
            "LibreLane core area differs from the exact 1x1 allocation core"
        )
    core = float(core_decimal)
    steps = sorted((path for path in final.parent.parent.iterdir() if path.is_dir() and re.match(r"\d+-", path.name)),
                   key=lambda path: int(path.name.split("-", 1)[0]))
    fill = next((index for index, path in enumerate(steps) if "fillinsertion" in path.name.lower()), len(steps))
    for step in reversed(steps[:fill]):
        state = step / "state_out.json"
        if state.exists():
            step_metrics = load_metrics(state).get("metrics", {})
            if not isinstance(step_metrics, dict):
                raise GenerateError(f"LibreLane step metrics are malformed: {state}")
            names = (
                "design__core__area", "design__instance__area__stdcell",
                "design__instance__area__macros", "design__instance__utilization",
            )
            if not all(name in step_metrics for name in names):
                continue
            values = {name: step_metrics[name] for name in names}
            if any(
                isinstance(value, bool)
                or not isinstance(value, (int, float, Decimal))
                or not (
                    value.is_finite()
                    if isinstance(value, Decimal)
                    else math.isfinite(value)
                )
                for value in values.values()
            ):
                raise GenerateError(f"LibreLane pre-fill utilization metrics are invalid: {state}")
            decimal_values = {
                name: value if isinstance(value, Decimal) else Decimal(str(value))
                for name, value in values.items()
            }
            step_core_decimal = decimal_values["design__core__area"]
            stdcell_area = decimal_values["design__instance__area__stdcell"]
            macro_area = decimal_values["design__instance__area__macros"]
            area_decimal = stdcell_area + macro_area
            reported_decimal = decimal_values["design__instance__utilization"]
            computed_decimal = area_decimal / core_decimal
            if step_core_decimal != core_decimal:
                raise GenerateError(f"LibreLane pre-fill and final core areas differ: {state}")
            if (
                stdcell_area < 0
                or macro_area < 0
                or area_decimal <= 0
                or not 0 < reported_decimal <= 1
                or not 0 < computed_decimal <= 1
                or not math.isclose(
                    float(computed_decimal),
                    float(reported_decimal),
                    rel_tol=1e-4,
                    abs_tol=1e-4,
                )
            ):
                raise GenerateError(f"LibreLane pre-fill active utilization is inconsistent: {state}")
            # The hard release cap is applied to the independently computed
            # active-area/core ratio.  LibreLane's rounded utilization field is
            # retained only as a consistency check and can never round a design
            # from above the cap to below it.
            return float(Decimal(100) * computed_decimal), float(area_decimal), state, final
    raise GenerateError("LibreLane did not report pre-fill active instance area")


def audit_gds_warnings(
    run_directory: Path, *, expect_signoff_diagnostics: bool = True
) -> int:
    top = metadata()[0]
    error_log = run_directory / "error.log"
    warning_log = run_directory / "warning.log"
    for consolidated in (warning_log, error_log):
        if consolidated.is_symlink() or not consolidated.is_file():
            raise GenerateError(
                f"LibreLane did not emit its consolidated {consolidated.name}"
            )
    if read_text(error_log):
        raise GenerateError(f"LibreLane error.log is not empty:\n{read_text(error_log)[-3000:]}")
    if expect_signoff_diagnostics:
        expected_warning_lines = [
            "Bterm VPWR is declared as a 'POWER' pin. It will be ignored.",
            "Bterm VGND is declared as a 'GROUND' pin. It will be ignored.",
            "[RSZ-0020] found 2 floating nets.",
            *[
                "[DRT-0349] LEF58_ENCLOSURE with no CUTCLASS is not supported. "
                f"Skipping for layer {layer}"
                for layer in ("mcon", "mcon", "via", "via", "via2", "via2", "via3", "via3", "via4", "via4")
            ],
            f"Cell '{top}' has (12) input pin(s) without antenna gate information. "
            "They might not be connected to a gate.",
        ]
        observed_warning_lines = read_text(warning_log).splitlines()
        if observed_warning_lines != expected_warning_lines:
            raise GenerateError(
                "LibreLane stock warning inventory changed: "
                f"observed={observed_warning_lines!r}"
            )
    logs = sorted(path for path in run_directory.rglob("*")
                  if path.is_file() and path.suffix.lower() in {".log", ".rpt", ".txt"})
    if not logs:
        raise GenerateError("LibreLane did not emit any auditable step logs")
    expected_sources = (
        _expected_gds_step_diagnostics(run_directory, top)
        if expect_signoff_diagnostics
        else []
    )
    expected_by_path = {
        path.resolve(): literals for path, _, literals in expected_sources
    }
    for path in logs:
        if path.is_symlink():
            raise GenerateError(
                f"LibreLane audit log is a symlink: {path.relative_to(run_directory)}"
            )
        text = read_text(path)
        expected_literals = expected_by_path.get(path.resolve())
        if expected_literals is not None:
            if path.name == "netgen-lvs.log":
                audit_stock_lvs_diagnostics(path)
            # Filter only the in-memory audit copy.  The raw step logs remain
            # byte-for-byte unchanged and are archived in diagnostic evidence.
            expected_set = set(expected_literals)
            text = "\n".join(
                line for line in text.splitlines() if line not in expected_set
            )
        elif "release-evidence" in path.relative_to(run_directory).parts:
            # Evidence copies are hash-checked against already-audited sources.
            continue
        if path.name == "netgen-lvs.log" and expected_literals is None:
            audit_stock_lvs_diagnostics(path)
        allowed_patterns = (
            r"ABC: Error: The network is combinational\.",
            r"\[WARNING ORD-0039\] \.openroad ignored with -python",
            r"\[WARNING ODB-0220\] WARNING \(LEFPARS-2008\): "
            r"NOWIREEXTENSIONATPIN statement is obsolete in version 5\.6 or later\.",
            r"\[WARNING\] Bterm (?:VPWR|VGND) is declared as a '(?:POWER|GROUND)' pin\. "
            r"It will be ignored\.",
            r"\[WARNING RSZ-0020\] found 2 floating nets\.",
            r"\[WARNING DRT-0349\] LEF58_ENCLOSURE with no CUTCLASS is not supported\. "
            r"Skipping for layer (?:mcon|via|via2|via3|via4)",
            r"Warning: \S+/[0-9]+-openroad-fillinsertion/\S+\.nl\.v line \d+, module "
            r"sky130_fd_sc_hd__(?:fill_[12]|tapvpwrvgnd_1) not found\. "
            r"Creating black box for \S+\.",
            re.escape(EXPECTED_MAGIC_RLIMIT_WARNING),
            re.escape(EXPECTED_MAGIC_CALMA_WARNING),
            rf"\[WARNING\] Cell '{re.escape(top)}' has \(12\) input pin\(s\) without "
            r"antenna gate information\. They might not be connected to a gate\.",
        )
        text = "\n".join(
            line
            for line in text.splitlines()
            if not any(re.fullmatch(pattern, line) for pattern in allowed_patterns)
        )
        audit_diagnostics(
            [str(path.relative_to(run_directory))],
            Command(0, text, ""),
            TT_DIAGNOSTIC_LINE,
        )
    return 0


def validate_irdrop_run(final: Path) -> dict[str, float | int]:
    """Require explicit sources and complete finite PDNSim results for both supply nets."""
    metrics = json.loads(read_text(final))
    metric_names = ("ir__voltage__worst", "ir__drop__avg", "ir__drop__worst")
    missing = [name for name in metric_names if name not in metrics]
    if missing:
        raise GenerateError("LibreLane IR-drop metrics are missing: " + ", ".join(missing))
    metric_values = {name: metrics[name] for name in metric_names}
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or
           not math.isfinite(value) or value < 0 for value in metric_values.values()):
        raise GenerateError(f"LibreLane IR-drop metrics are invalid: {metric_values}")
    if metric_values["ir__drop__worst"] < metric_values["ir__drop__avg"]:
        raise GenerateError(f"LibreLane worst IR drop is below its average: {metric_values}")

    run_directory = final.parent.parent
    steps = sorted(path for path in run_directory.iterdir()
                   if path.is_dir() and "irdropreport" in path.name.lower())
    if len(steps) != 1:
        raise GenerateError(f"expected exactly one OpenROAD IR-drop step, found {len(steps)}")
    step = steps[0]
    report_path = step / "irdrop.rpt"
    if not report_path.is_file():
        raise GenerateError("OpenROAD IR-drop step did not emit irdrop.rpt")
    report = read_text(report_path)
    number = r"([0-9.+\-eE]+)"
    voltage = [float(value) for value in re.findall(rf"Worstcase voltage\s*:\s*{number}\s*V", report)]
    average = [float(value) for value in re.findall(rf"Average IR drop\s*:\s*{number}\s*V", report)]
    worst = [float(value) for value in re.findall(rf"Worstcase IR drop\s*:\s*{number}\s*V", report)]
    if not (len(voltage) == len(average) == len(worst) == len(VSRC_MODEL)):
        raise GenerateError("OpenROAD IR-drop report must contain one complete result per modeled net")
    for index, net in enumerate(VSRC_MODEL):
        values = (voltage[index], average[index], worst[index])
        if not all(math.isfinite(value) and value >= 0 for value in values):
            raise GenerateError(f"OpenROAD IR-drop result for {net} is invalid: {values}")
        if worst[index] < average[index]:
            raise GenerateError(f"OpenROAD worst IR drop for {net} is below its average")
        if worst[index] > IR_DROP_LIMIT_V:
            raise GenerateError(
                f"OpenROAD worst IR drop for {net} exceeds {IR_DROP_LIMIT_V:g} V: "
                f"{worst[index]:g} V"
            )
        expected_voltage = float(VSRC_MODEL[net]["voltage"])
        if not 0 <= voltage[index] <= 1.8 or abs(voltage[index] - expected_voltage) > worst[index] + 1e-9:
            raise GenerateError(f"OpenROAD worst voltage for {net} is inconsistent with its source voltage")

    # LibreLane 3.0.5 exports the first result block as the three aggregate metrics.
    for name, value in (("ir__voltage__worst", voltage[0]),
                        ("ir__drop__avg", average[0]), ("ir__drop__worst", worst[0])):
        if not math.isclose(float(metric_values[name]), value, rel_tol=1e-12, abs_tol=1e-15):
            raise GenerateError(f"LibreLane metric {name} does not match irdrop.rpt")

    logs = "\n".join(read_text(path) for path in sorted(step.rglob("*"))
                     if path.is_file() and path.suffix.lower() in {".log", ".rpt", ".txt"})
    if "Using voltage extracted from lib" in logs or "'VSRC_LOC_FILES' was not given" in logs:
        raise GenerateError("OpenROAD IR-drop analysis fell back to implicit voltage sources")
    source_roots = [path for path in (
        run_directory.parent.parent / "vsrc",
        run_directory.parent.parent / "src" / "vsrc",
    ) if path.is_dir()]
    if len(source_roots) != 1:
        raise GenerateError(f"expected exactly one staged IR-drop source directory, found {len(source_roots)}")
    for net in VSRC_MODEL:
        staged = source_roots[0] / f"{net}.loc"
        if not staged.is_file() or staged.read_bytes() != (SRC / "vsrc" / f"{net}.loc").read_bytes():
            raise GenerateError(f"staged IR-drop source file for {net} is missing or modified")
        command = re.compile(rf"analyze_power_grid\b[^\n]*-net\s+{net}\b[^\n]*-vsrc\s+\S*{net}\.loc\b")
        if not command.search(logs):
            raise GenerateError(f"OpenROAD log does not prove explicit {net} source-file use")

    final_defs = sorted((final.parent / "def").glob("*.def"))
    if len(final_defs) != 1:
        raise GenerateError(f"expected one final DEF for IR-drop source validation, found {len(final_defs)}")
    validate_vsrc_against_def(final_defs[0])
    return {
        "ir_drop_limit_v": IR_DROP_LIMIT_V,
        "ir_source_points_per_net": VSRC_POINTS_PER_NET,
        "ir_vgnd_drop_worst_v": worst[1],
        "ir_vpwr_drop_worst_v": worst[0],
    }


def validate_gds_signoff(final: Path) -> dict[str, object]:
    metrics = json.loads(read_text(final))
    wire_length = validate_wire_length_metrics(metrics, "LibreLane sign-off")
    ir_drop = validate_irdrop_run(final)
    zero_metrics = (
        "flow__errors__count",
        "design__lint_error__count",
        "design__lint_timing_construct__count",
        "design__lint_warning__count",
        "design__inferred_latch__count",
        "design__instance_unmapped__count",
        "synthesis__check_error__count",
        "design__violations",
        "design__power_grid_violation__count",
        "design__max_slew_violation__count",
        "design__max_cap_violation__count",
        "design__max_fanout_violation__count",
        "timing__setup_vio__count",
        "timing__setup_r2r_vio__count",
        "timing__hold_vio__count",
        "timing__hold_r2r_vio__count",
        "route__antenna_violation__count",
        "antenna__violating__nets",
        "antenna__violating__pins",
        "route__drc_errors",
        "design__critical_disconnected_pin__count",
        "magic__drc_error__count",
        "magic__illegal_overlap__count",
        "klayout__drc_error__count",
        "design__xor_difference__count",
        "design__lvs_error__count",
        "design__lvs_device_difference__count",
        "design__lvs_net_difference__count",
        "design__lvs_property_fail__count",
        "design__lvs_unmatched_device__count",
        "design__lvs_unmatched_net__count",
        "design__lvs_unmatched_pin__count",
    )
    missing = [name for name in zero_metrics if name not in metrics]
    if missing:
        raise GenerateError("LibreLane sign-off metrics are missing: " + ", ".join(missing))
    families = (
        "design__power_grid_violation__count",
        "design__max_slew_violation__count",
        "design__max_cap_violation__count",
        "design__max_fanout_violation__count",
        "timing__setup_vio__count",
        "timing__setup_r2r_vio__count",
        "timing__hold_vio__count",
        "timing__hold_r2r_vio__count",
    )
    checked = set(zero_metrics)
    checked.update(name for name in metrics if name.startswith(families))
    violations = {name: metrics[name] for name in sorted(checked)
                  if isinstance(metrics[name], bool) or
                  not isinstance(metrics[name], (int, float)) or metrics[name] != 0}
    if violations:
        raise GenerateError(f"LibreLane sign-off violations: {violations}")

    validate_sta_timing_metrics(metrics, "LibreLane sign-off")

    warnings = audit_gds_warnings(final.parent.parent)
    return {
        "audited_tool_warnings": warnings,
        "hold_slack_ns": float(metrics["timing__hold__ws"]),
        "hold_tns_ns": float(metrics["timing__hold__tns"]),
        "setup_slack_ns": float(metrics["timing__setup__ws"]),
        "setup_tns_ns": float(metrics["timing__setup__tns"]),
        "sta_corner_count": len(EXPECTED_STA_CORNERS),
        "status": "clean",
        **wire_length,
        **ir_drop,
    }


def validate_sta_clock_report(path: Path, description: str) -> None:
    """Require one finite clock summary that independently meets the board clock."""

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise GenerateError(f"cannot read {description} {path}: {exc}") from exc
    candidates = [line for line in lines if "clk period_min" in line]
    if len(candidates) != 1:
        raise GenerateError(
            f"{description} must contain exactly one clk period_min summary"
        )
    match = re.fullmatch(
        r"clk period_min = (?P<period>\S+) fmax = (?P<fmax>\S+)",
        candidates[0],
    )
    if match is None:
        raise GenerateError(f"{description} clock summary is malformed")
    try:
        period = float(match.group("period"))
        fmax = float(match.group("fmax"))
    except (ValueError, OverflowError) as exc:
        raise GenerateError(f"{description} clock summary is not numeric") from exc
    if (
        not math.isfinite(period)
        or not math.isfinite(fmax)
        or period <= 0
        or fmax <= 0
        or period > 1000.0 / FPGA_TARGET_CLOCK_MHZ
        or fmax < FPGA_TARGET_CLOCK_MHZ
    ):
        raise GenerateError(
            f"{description} does not meet the {FPGA_TARGET_CLOCK_MHZ} MHz clock"
        )


def create_physical_signoff_evidence(
    project: Path, top: str, signoff: dict[str, object]
) -> dict[str, object]:
    """Copy the compact raw reports behind the already validated GDS sign-off."""

    run_root = project / "runs" / "wokwi"

    def step(slug: str) -> Path:
        matches = [
            path for path in run_root.glob(f"*-{slug}")
            if path.is_dir() and not path.is_symlink()
            and path.name.partition("-")[0].isdigit()
        ]
        if len(matches) != 1:
            raise GenerateError(
                f"physical sign-off evidence expected one {slug} step, found {len(matches)}"
            )
        return matches[0]

    sta = step("openroad-stapostpnr")
    sources = {
        name: step(slug) / relative
        for name, slug, relative in (
            ("cts/cts.rpt", "openroad-cts", "cts.rpt"),
            ("routing/global-routing.log", "openroad-globalrouting", "openroad-globalrouting.log"),
            ("routing/detailed-routing.log", "openroad-detailedrouting", "openroad-detailedrouting.log"),
            ("routing/wire-lengths.csv", "odb-reportwirelength", "wire_lengths.csv"),
            ("power/irdrop.rpt", "openroad-irdropreport", "irdrop.rpt"),
            ("signoff/antenna.rpt", "openroad-checkantennas-1", "reports/antenna.rpt"),
            ("signoff/magic-drc.rpt", "magic-drc", "reports/drc.magic.rpt"),
            ("signoff/klayout-drc.json", "klayout-drc", "reports/drc.klayout.json"),
            ("signoff/xor.xml", "klayout-xor", "xor.xml"),
            ("signoff/manufacturability.rpt", "misc-reportmanufacturability", "manufacturability.rpt"),
        )
    }
    sources.update({
        "metrics.json": run_root / "final" / "metrics.json",
        "sta/summary.rpt": sta / "summary.rpt",
        **{
            f"sta/{corner}/{report}": sta / corner / report
            for corner in EXPECTED_STA_CORNERS for report in PHYSICAL_SIGNOFF_STA_REPORTS
        },
    })
    output = run_root / "release-evidence" / "physical-signoff"
    if output.exists() or output.is_symlink():
        raise GenerateError(f"physical sign-off evidence destination already exists: {output}")
    output.mkdir(parents=True)
    copied = []
    for name, source in sorted(sources.items()):
        try:
            relative = source.relative_to(project)
        except ValueError as exc:
            raise GenerateError(f"physical sign-off source escapes its run: {source}") from exc
        current = project
        symlinked = current.is_symlink()
        for component in relative.parts:
            current /= component
            symlinked = symlinked or current.is_symlink()
        if symlinked or not source.is_file() or source.stat().st_size == 0:
            raise GenerateError(f"physical sign-off source is missing or invalid: {source}")
        if name.endswith("/clock.rpt"):
            validate_sta_clock_report(source, f"physical sign-off {name}")
        destination = output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        copied.append(destination)
    records = artifact_records(output, copied)
    report = {
        "artifacts": [{"path": name, **record} for name, record in records.items()],
        "kind": "physical-signoff",
        "schema": 1,
        "signoff": {
            name: value for name, value in signoff.items()
            if name != "expected_tool_diagnostics"
        },
        "status": "clean",
        "top": top,
    }
    report_path = output / "report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    (output / "report.sha256").write_text(
        f"{hash_bytes(report_path.read_bytes())}  report.json\n",
        encoding="utf-8", newline="\n",
    )
    validate_proof_artifacts(output, report, "physical sign-off")
    return report


def tt_tool_command(python: str, project: Path, arguments: Sequence[str], env: dict[str, str], timeout: int = 600) -> Command:
    command = [python, str(project / "tt" / "tt_tool.py"), *arguments]
    result = run(command, cwd=project, env=env, timeout=timeout, check=True)
    audit_diagnostics(command, result, TT_DIAGNOSTIC_LINE)
    return result


def validate_submission_spefs(directory: Path, top: str) -> None:
    expected = {f"{top}.{corner}.spef" for corner in ("nom", "min", "max")}
    observed = {path.name for path in directory.glob("*.spef") if path.is_file()}
    if observed != expected:
        raise GenerateError(
            "Tiny Tapeout packaging has an unexpected SPEF set: "
            f"missing={sorted(expected - observed)}, extra={sorted(observed - expected)}"
        )
    empty = sorted(path.name for path in directory.glob("*.spef") if path.stat().st_size == 0)
    if empty:
        raise GenerateError("Tiny Tapeout packaging has empty SPEF artifacts: " + ", ".join(empty))


def require_identical_copy(source: Path, packaged: Path, description: str) -> None:
    if not source.is_file() or not packaged.is_file():
        raise GenerateError(f"Tiny Tapeout packaging is missing {description}")
    if source.stat().st_size == 0 or packaged.stat().st_size == 0:
        raise GenerateError(f"Tiny Tapeout packaging has empty {description}")
    if hash_bytes(source.read_bytes()) != hash_bytes(packaged.read_bytes()):
        raise GenerateError(f"Tiny Tapeout packaged {description} differs from its final source")


def validate_packaged_copies(project: Path, top: str) -> None:
    run = project / "runs" / "wokwi"
    final = run / "final"
    submission = project / "tt_submission"
    pairs = (
        (final / "gds" / f"{top}.gds", submission / f"{top}.gds", "GDS"),
        (final / "lef" / f"{top}.lef", submission / f"{top}.lef", "LEF"),
        (final / "pnl" / f"{top}.pnl.v", submission / f"{top}.v", "power-aware netlist"),
        (run / "pdk.json", submission / "pdk.json", "PDK metadata"),
        (run / "resolved.json", submission / "resolved.json", "resolved configuration"),
        (final / "commit_id.json", submission / "commit_id.json", "provenance metadata"),
        (final / "metrics.csv", submission / "stats" / "metrics.csv", "metrics"),
    )
    for source, packaged, description in pairs:
        require_identical_copy(source, packaged, description)

    synthesis_stats = list(run.glob("*yosys-synthesis/reports/stat.rpt"))
    if len(synthesis_stats) != 1:
        raise GenerateError(f"expected one synthesis statistics source, found {len(synthesis_stats)}")
    require_identical_copy(
        synthesis_stats[0], submission / "stats" / "synthesis-stats.txt", "synthesis statistics"
    )

    expected_spefs = {f"{top}.{corner}.spef" for corner in ("nom", "min", "max")}
    source_spefs: dict[str, Path] = {}
    for source in final.glob("spef/*/*.spef"):
        if source.name in source_spefs:
            raise GenerateError(f"duplicate final SPEF basename: {source.name}")
        source_spefs[source.name] = source
    if set(source_spefs) != expected_spefs:
        raise GenerateError(
            "LibreLane final SPEF set is unexpected: "
            f"missing={sorted(expected_spefs - set(source_spefs))}, "
            f"extra={sorted(set(source_spefs) - expected_spefs)}"
        )
    for name, source in source_spefs.items():
        require_identical_copy(source, submission / name, f"SPEF {name}")


def validate_package_assets(project: Path, top: str, python: str, env: dict[str, str]) -> dict[str, object]:
    validator = ROOT / "tools" / "validate_package_assets.py"
    if not validator.is_file():
        raise GenerateError("package asset validator is missing")
    submission = project / "tt_submission"
    command = [
        python,
        str(validator),
        str(submission / f"{top}.gds"),
        str(submission / f"{top}.oas"),
        str(project / "gds_render.png"),
        top,
    ]
    result = run(command, cwd=project, env=env, timeout=600, check=True, audit=True)
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise GenerateError("package asset validator emitted malformed JSON") from exc
    if not isinstance(report, dict) or set(report) != {"layout", "png"}:
        raise GenerateError(f"package asset validator emitted an unexpected report: {report!r}")
    return report


def validate_precheck_results(path: Path) -> dict[str, int | str]:
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError) as exc:
        raise GenerateError(f"native precheck did not emit valid results.xml: {exc}") from exc
    suites = root.findall("testsuite")
    if root.tag != "testsuites" or len(root) != 1 or len(suites) != 1:
        raise GenerateError("native precheck results must contain exactly one testsuite")
    suite = suites[0]
    if suite.get("name") != "Tiny Tapeout Prechecks":
        raise GenerateError("native precheck results have an unexpected suite name")
    cases = suite.findall("testcase")
    names = tuple(case.get("name", "") for case in cases)
    if len(suite) != len(cases) or names != EXPECTED_SKY130_PRECHECKS:
        raise GenerateError(
            "native precheck results do not contain the exact sky130 checks: "
            f"observed={list(names)}"
        )
    for case in cases:
        if len(case):
            raise GenerateError(f"native precheck failed: {case.get('name')}")
        try:
            elapsed = float(case.attrib["time"])
        except (KeyError, TypeError, ValueError) as exc:
            raise GenerateError(f"native precheck has invalid timing for {case.get('name')}") from exc
        if not math.isfinite(elapsed) or elapsed < 0:
            raise GenerateError(f"native precheck has invalid timing for {case.get('name')}")
    return {"checks": len(cases), "status": "clean"}


def base_pdk_metadata() -> dict[str, str]:
    return {
        "FLOW_NAME": "LibreLane",
        "FLOW_VERSION": "3.0.5",
        "PDK": "sky130A",
        "PDK_SOURCE": "open_pdks",
        "PDK_VERSION": PDK_VERSION,
    }


def validate_packaged_pdk(project: Path) -> None:
    run = project / "runs" / "wokwi"
    submission = project / "tt_submission"
    require_identical_copy(run / "pdk.json", submission / "pdk.json", "PDK metadata")
    try:
        pdk_info = json.loads(read_text(submission / "pdk.json"))
    except json.JSONDecodeError as exc:
        raise GenerateError("packaged PDK metadata is malformed") from exc
    expected_pdk = base_pdk_metadata()
    if type(pdk_info) is not dict or pdk_info != expected_pdk:
        raise GenerateError(
            "packaged PDK metadata is not the exact untouched hardening configuration: "
            f"observed={pdk_info!r}, expected={expected_pdk!r}"
        )


def validate_unmodified_precheck(work: Path) -> None:
    """Require the pinned Tiny Tapeout precheck sources byte-for-byte."""

    precheck = work / "precheck"
    python_source = precheck / "precheck.py"
    magic_source = precheck / "magic_drc.tcl"
    expected_hashes = {
        python_source: PINNED_PRECHECK_PY_SHA256,
        magic_source: PINNED_PRECHECK_MAGIC_DRC_SHA256,
    }
    for path, expected in expected_hashes.items():
        observed = hash_bytes(path.read_bytes())
        if observed != expected:
            raise GenerateError(
                f"pinned native precheck source changed: {path.name} has {observed}, expected {expected}"
            )
    if read_text(magic_source).count("gds maskhints yes\ngds read $GDS_UT_PATH\n") != 1:
        raise GenerateError("pinned native precheck does not import the submitted GDS")
    if "/usr/bin/prlimit" in read_text(python_source) or "TT_PRECHECK_TOP_MAG" in read_text(magic_source):
        raise GenerateError("native precheck contains a local source rewrite")


def run_native_precheck(project: Path, pdk_root: Path, pdk_version: str, top: str,
                        env: dict[str, str], label: str) -> dict[str, object]:
    if not re.fullmatch(r"[a-z0-9_-]+", label):
        raise GenerateError(f"invalid native precheck label: {label}")
    python = Path("/opt/precheck-py/bin/python3")
    tools = Path("/opt/precheck-tools/bin")
    prlimit = Path("/usr/bin/prlimit")
    source_precheck = TT_TOOLS / "precheck"
    source_tech = TT_TOOLS / "tech"
    executables = (python, tools / "klayout", tools / "magic", prlimit)
    files = (source_precheck / "precheck.py",)
    directories = (source_tech / "sky130A",)
    missing = [str(path) for path in executables if not path.is_file() or not os.access(path, os.X_OK)]
    missing += [str(path) for path in files if not path.is_file()]
    missing += [str(path) for path in directories if not path.is_dir()]
    if missing:
        raise GenerateError("native precheck environment is incomplete: " + ", ".join(missing))

    sources = pdk_root / "sky130A" / "SOURCES"
    if not sources.is_file() or read_text(sources).strip() != f"open_pdks {pdk_version}":
        raise GenerateError(f"native precheck {label} PDK does not match pin {pdk_version}")

    work = project / "native_precheck" / label
    if work.exists():
        shutil.rmtree(work)
    shutil.copytree(source_precheck, work / "precheck")
    shutil.copytree(source_tech, work / "tech")
    reports = work / "precheck" / "reports"
    if reports.exists():
        shutil.rmtree(reports)
    reports.mkdir()

    precheck_env = dict(env)
    precheck_env["PDK"] = "sky130A"
    precheck_env["PDK_ROOT"] = str(pdk_root)
    precheck_env["PATH"] = os.pathsep.join((str(tools), str(python.parent), precheck_env.get("PATH", "")))
    validate_unmodified_precheck(work)
    gds = (project / "tt_submission" / f"{top}.gds").resolve()
    command = [
        str(prlimit),
        "--nofile=1024:",
        "--",
        str(python),
        "precheck.py",
        "--gds",
        str(gds),
        "--tech",
        "sky130A",
    ]
    result = run(command, cwd=work / "precheck", env=precheck_env, timeout=3600)
    diagnostic_audit = audit_native_precheck_diagnostics(result, work, top)
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()[-3000:]
        raise GenerateError(
            f"native precheck {label} failed with status {result.returncode}:\n{detail}"
        )
    results = reports / "results.xml"
    report = validate_precheck_results(results)
    return {
        **report,
        "diagnostic_audit": diagnostic_audit,
        "gds_sha256": hash_bytes(gds.read_bytes()),
        "pdk_version": pdk_version,
        "results_sha256": hash_bytes(results.read_bytes()),
    }


def package_gds(project: Path, env: dict[str, str], provenance: dict[str, str | None]) -> dict[str, object]:
    python = "/opt/tt-py/bin/python3"
    if not Path(python).is_file():
        raise GenerateError("Tiny Tapeout support-tool Python environment is missing")
    tt_tool_command(python, project, ["--create-tt-submission"], env)
    recorded = json.loads(read_text(project / "tt_submission" / "commit_id.json"))
    mismatched = {key: (recorded.get(key), value) for key, value in provenance.items() if recorded.get(key) != value}
    if mismatched:
        raise GenerateError(f"Tiny Tapeout submission provenance is incorrect: {mismatched}")
    gds = sorted((project / "runs" / "wokwi" / "final" / "gds").glob("*.gds"))
    if len(gds) != 1:
        raise GenerateError(f"expected one final GDS for rendering, found {len(gds)}")
    render_env = dict(env); render_env["GDS_PATH"] = str(gds[0])
    tt_tool_command(python, project, ["--create-png"], render_env)
    top, _ = metadata()
    required = [project / "gds_render.png", *(project / "tt_submission" / name for name in
                (f"{top}.gds", f"{top}.oas", f"{top}.lef", f"{top}.v", "pdk.json", "resolved.json",
                 "commit_id.json", "stats/metrics.csv",
                 "stats/synthesis-stats.txt"))]
    missing = [str(path.relative_to(project)) for path in required if not path.is_file() or path.stat().st_size == 0]
    if missing:
        raise GenerateError("Tiny Tapeout packaging is incomplete: " + ", ".join(missing))
    validate_submission_spefs(project / "tt_submission", top)
    validate_packaged_copies(project, top)
    return validate_package_assets(project, top, python, env)


def validate_proof_artifacts(directory: Path, report: dict[str, object], description: str) -> None:
    records = report.get("artifacts")
    if not isinstance(records, list) or not records:
        raise GenerateError(f"{description} has no artifact records")
    observed: set[str] = set()
    for record in records:
        if not isinstance(record, dict) or set(record) != {"bytes", "path", "sha256"}:
            raise GenerateError(f"{description} has a malformed artifact record")
        name, size, digest = record["path"], record["bytes"], record["sha256"]
        if (not isinstance(name, str) or not name or name in observed or
                not isinstance(size, int) or size < 0 or
                not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise GenerateError(f"{description} has an invalid artifact record: {record!r}")
        lexical = directory / name
        if lexical.is_symlink() or not lexical.is_file():
            raise GenerateError(f"{description} artifact is not a regular file: {name}")
        path = lexical.resolve()
        try:
            path.relative_to(directory.resolve())
        except ValueError as exc:
            raise GenerateError(f"{description} artifact escapes its evidence directory") from exc
        data = path.read_bytes()
        if len(data) != size or hash_bytes(data) != digest:
            raise GenerateError(f"{description} artifact differs from its report: {name}")
        observed.add(name)

    referenced: set[str] = set()

    def collect_references(value: object) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                if key == "artifact" or key.endswith("_artifact"):
                    if not isinstance(child, str) or not child:
                        raise GenerateError(
                            f"{description} has an invalid nested artifact reference"
                        )
                    referenced.add(child)
                else:
                    collect_references(child)
        elif isinstance(value, list):
            for child in value:
                collect_references(child)

    collect_references(report)
    missing_references = sorted(referenced - observed)
    if missing_references:
        raise GenerateError(
            f"{description} references unrecorded artifacts: {missing_references}"
        )


def create_stock_lvs_evidence(project: Path, top: str) -> dict[str, object]:
    """Archive and bind the exact stock LibreLane GDS-to-powered-netlist LVS."""

    run_root = (project / "runs" / "wokwi").resolve()
    final = run_root / "final"
    if not run_root.is_dir() or (project / "runs" / "wokwi").is_symlink():
        raise GenerateError("stock LibreLane run directory is missing or symlinked")

    def require_file(path: Path, description: str) -> Path:
        if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
            raise GenerateError(f"{description} is missing, empty, or a symlink: {path}")
        return path.resolve()

    def load_object(path: Path, description: str) -> dict[str, object]:
        source = require_file(path, description)
        try:
            value = json.loads(source.read_bytes())
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise GenerateError(f"{description} is malformed JSON") from exc
        if not isinstance(value, dict):
            raise GenerateError(f"{description} is not a JSON object")
        return value

    def stock_step(slug: str, step_id: str) -> tuple[int, Path, dict[str, object]]:
        matches = sorted(
            path
            for path in run_root.glob(f"*-{slug}")
            if path.is_dir()
            and not path.is_symlink()
            and path.name.partition("-")[0].isdigit()
        )
        if len(matches) != 1:
            raise GenerateError(
                f"expected exactly one stock {step_id} step, found {[path.name for path in matches]}"
            )
        directory = matches[0].resolve()
        config = load_object(directory / "config.json", f"{step_id} configuration")
        meta = config.get("meta")
        if (
            not isinstance(meta, dict)
            or meta.get("librelane_version") != "3.0.5"
            or meta.get("step") != step_id
        ):
            raise GenerateError(f"stock step identity changed at {directory}: {meta!r}")
        return int(directory.name.split("-", 1)[0]), directory, config

    resolved = load_object(run_root / "resolved.json", "resolved stock configuration")
    resolved_meta = resolved.get("meta")
    if (
        not isinstance(resolved_meta, dict)
        or resolved_meta.get("librelane_version") != "3.0.5"
        or resolved_meta.get("substituting_steps") not in (None, {})
    ):
        raise GenerateError("resolved flow still substitutes project-owned LibreLane steps")

    fill_ordinal, fill_dir, fill_config = stock_step(
        "openroad-fillinsertion", "OpenROAD.FillInsertion"
    )
    extraction_ordinal, extraction_dir, extraction_config = stock_step(
        "magic-spiceextraction", "Magic.SpiceExtraction"
    )
    overlap_ordinal, _, _ = stock_step("checker-illegaloverlap", "Checker.IllegalOverlap")
    lvs_ordinal, lvs_dir, lvs_config = stock_step("netgen-lvs", "Netgen.LVS")
    if not (
        fill_ordinal < extraction_ordinal
        and overlap_ordinal == extraction_ordinal + 1
        and lvs_ordinal == overlap_ordinal + 1
    ):
        raise GenerateError("stock final-GDS extraction/LVS step boundary changed")
    if (
        extraction_config.get("MAGIC_EXT_ABSTRACT") is not False
        or extraction_config.get("MAGIC_EXT_ABSTRACT_CELLS") is not None
        or extraction_config.get("MAGIC_EXT_SHORT_RESISTOR") is not False
        or extraction_config.get("MAGIC_EXT_UNIQUE") != "all"
        or extraction_config.get("MAGIC_EXT_USE_GDS") is not True
        or lvs_config.get("LVS_IGNORE_CELLS") is not None
        or lvs_config.get("LVS_FLATTEN_CELLS") not in (None, [])
        or lvs_config.get("LVS_INCLUDE_MARCO_NETLISTS") is not False
        or lvs_config.get("SPICE_MODELS") not in (None, [])
        or lvs_config.get("EXTRA_SPICE_MODELS") not in (None, [])
        or lvs_config.get("PAD_SPICE_MODELS") not in (None, [])
    ):
        raise GenerateError("stock extraction/LVS resolved configuration changed")

    def state_file(value: object, description: str) -> tuple[Path, str]:
        if not isinstance(value, str) or not value or not Path(value).is_absolute():
            raise GenerateError(f"{description} is not an absolute state path: {value!r}")
        parts = Path(value).parts
        try:
            index = next(
                position
                for position in range(len(parts) - 1)
                if parts[position:position + 2] == ("runs", "wokwi")
            )
        except StopIteration as exc:
            raise GenerateError(f"{description} does not identify the stock run: {value}") from exc
        relative = Path(*parts[index + 2:])
        if not relative.parts or ".." in relative.parts:
            raise GenerateError(f"{description} has an unsafe run-relative path")
        return require_file(run_root / relative, description), value

    fill_state_in = load_librelane_state(
        fill_dir / "state_in.json",
        "stock fill-insertion input state",
        EXPECTED_FILL_STATE_INFINITY_KEYS,
    )
    fill_state_out = load_librelane_state(
        fill_dir / "state_out.json",
        "stock fill-insertion output state",
        EXPECTED_FILL_STATE_INFINITY_KEYS,
    )
    extraction_state_in = load_librelane_state(
        extraction_dir / "state_in.json",
        "stock Magic extraction input state",
        EXPECTED_SIGNOFF_STATE_INFINITY_KEYS,
    )
    extraction_state_out = load_librelane_state(
        extraction_dir / "state_out.json",
        "stock Magic extraction output state",
        EXPECTED_SIGNOFF_STATE_INFINITY_KEYS,
    )
    lvs_state_in = load_librelane_state(
        lvs_dir / "state_in.json",
        "stock LVS input state",
        EXPECTED_SIGNOFF_STATE_INFINITY_KEYS,
    )
    lvs_state_out = load_librelane_state(
        lvs_dir / "state_out.json",
        "stock LVS output state",
        EXPECTED_SIGNOFF_STATE_INFINITY_KEYS,
    )

    final_logical, raw_logical = state_file(lvs_state_in.get("nl"), "stock final logical netlist")
    final_powered, raw_powered = state_file(lvs_state_in.get("pnl"), "stock final powered netlist")
    layout_spice, raw_spice = state_file(lvs_state_in.get("spice"), "stock extracted layout SPICE")
    extracted_gds, raw_gds = state_file(lvs_state_in.get("gds"), "stock extracted final GDS")
    fill_logical, _ = state_file(fill_state_out.get("nl"), "fill-insertion logical output")
    fill_powered, _ = state_file(fill_state_out.get("pnl"), "fill-insertion powered output")
    magic_input_gds, _ = state_file(extraction_state_in.get("gds"), "Magic extraction GDS input")
    magic_output_spice, _ = state_file(
        extraction_state_out.get("spice"), "Magic extraction SPICE output"
    )
    if (
        final_logical != fill_logical
        or final_powered != fill_powered
        or final_logical.parent != fill_dir
        or final_powered.parent != fill_dir
        or final_logical.name != f"{top}.nl.v"
        or final_powered.name != f"{top}.pnl.v"
        or layout_spice != magic_output_spice
        or layout_spice.parent != extraction_dir
        or magic_input_gds != extracted_gds
    ):
        raise GenerateError("stock LVS inputs are not the exact fill/extraction producer outputs")
    final_logical_snapshot = require_file(
        final / "nl" / f"{top}.nl.v", "final logical-netlist snapshot"
    )
    final_powered_snapshot = require_file(
        final / "pnl" / f"{top}.pnl.v", "final powered-netlist snapshot"
    )
    final_gds = require_file(final / "gds" / f"{top}.gds", "final GDS snapshot")
    packaged_powered = require_file(
        project / "tt_submission" / f"{top}.v", "packaged powered netlist"
    )
    packaged_gds = require_file(project / "tt_submission" / f"{top}.gds", "packaged GDS")
    if (
        final_logical.read_bytes() != final_logical_snapshot.read_bytes()
        or final_powered.read_bytes() != final_powered_snapshot.read_bytes()
        or final_powered.read_bytes() != packaged_powered.read_bytes()
        or extracted_gds.read_bytes() != final_gds.read_bytes()
        or final_gds.read_bytes() != packaged_gds.read_bytes()
    ):
        raise GenerateError("stock final/package snapshots differ from their LVS producers")

    def external_file(value: object, description: str) -> Path:
        if not isinstance(value, str) or not value or not Path(value).is_absolute():
            raise GenerateError(f"{description} path is malformed: {value!r}")
        lexical = Path(value)
        if not lexical.is_file() and lexical.parts[:2] == ("/", "workspace"):
            lexical = ROOT.joinpath(*lexical.parts[2:])
        return require_file(lexical, description)

    if lvs_config.get("PDK") != "sky130A":
        raise GenerateError("stock LVS PDK name changed")
    pdk_root_value = lvs_config.get("PDK_ROOT")
    if not isinstance(pdk_root_value, str) or not Path(pdk_root_value).is_absolute():
        raise GenerateError("stock LVS PDK root is malformed")
    pdk_root = Path(pdk_root_value)
    if not pdk_root.is_dir() and pdk_root.parts[:2] == ("/", "workspace"):
        pdk_root = ROOT.joinpath(*pdk_root.parts[2:])
    pdk_root = pdk_root.resolve()
    sources_file = require_file(pdk_root / "sky130A" / "SOURCES", "stock PDK SOURCES")
    if read_text(sources_file).strip() != f"open_pdks {PDK_VERSION}":
        raise GenerateError("stock LVS PDK revision changed")

    configured_models = lvs_config.get("CELL_SPICE_MODELS")
    if not isinstance(configured_models, list):
        raise GenerateError("stock LVS has no ordered cell-model list")
    cell_models = [
        external_file(value, "stock LVS cell model") for value in configured_models
    ]
    expected_model_names = tuple(name for name, _ in EXPECTED_CELL_SPICE_MODELS)
    if tuple(path.name for path in cell_models) != expected_model_names:
        raise GenerateError("stock LVS cell-model names or order changed")
    for model, (_, expected_hash) in zip(cell_models, EXPECTED_CELL_SPICE_MODELS, strict=True):
        if hash_bytes(model.read_bytes()) != expected_hash:
            raise GenerateError(f"pinned stock LVS cell model changed: {model}")

    pdk_setup = external_file(lvs_config.get("NETGEN_SETUP"), "stock PDK Netgen setup")
    expected_pdk_setup = (
        pdk_root / "sky130A" / "libs.tech" / "netgen" / "sky130A_setup.tcl"
    ).resolve()
    if (
        pdk_setup != expected_pdk_setup
        or hash_bytes(pdk_setup.read_bytes()) != EXPECTED_SKY130A_NETGEN_SETUP_SHA256
    ):
        raise GenerateError("stock PDK Netgen setup changed")

    script = require_file(lvs_dir / "lvs_script.lvs", "stock generated LVS script")
    result_json = require_file(
        lvs_dir / "reports" / "lvs.netgen.json", "stock LVS JSON result"
    )
    result_report = require_file(
        lvs_dir / "reports" / "lvs.netgen.rpt", "stock LVS text result"
    )
    commands = require_file(lvs_dir / "COMMANDS", "stock LVS command record")
    lvs_env = require_file(lvs_dir / "_env.tcl", "stock LVS environment")
    log = require_file(lvs_dir / "netgen-lvs.log", "stock LVS log")
    script_text = read_text(script)
    layout_readers = re.findall(
        r"(?m)^set circuit1 \[readnet spice (.+)\]$", script_text
    )
    model_readers = re.findall(r"(?m)^readnet spice (.+) \$circuit2$", script_text)
    verilog_readers = re.findall(r"(?m)^readnet verilog (.+) \$circuit2$", script_text)
    lvs_lines = re.findall(r"(?m)^lvs .+$", script_text)
    raw_run_root = raw_powered.rsplit("/", 2)[0]
    raw_result_report = f"{raw_run_root}/{lvs_dir.name}/reports/{result_report.name}"
    if (
        layout_readers != [raw_spice]
        or script_text.count("set circuit2 [readnet verilog /dev/null]") != 1
        or model_readers != [str(value) for value in configured_models]
        or verilog_readers != [raw_powered]
        or len(lvs_lines) != 1
        or f'"$circuit1 {top}" "$circuit2 {top}"' not in lvs_lines[0]
        or raw_result_report not in lvs_lines[0]
        or not lvs_lines[0].endswith(" -blackbox -json")
        or "::netgen::" in script_text
        or raw_logical in script_text
    ):
        raise GenerateError("stock generated LVS script failed its exact input contract")
    setup_matches = re.findall(
        r'(?m)^lvs "\$circuit1 [^"]+" "\$circuit2 [^"]+" (\S+) \S+ -blackbox -json$',
        script_text,
    )
    if len(setup_matches) != 1 or not setup_matches[0].endswith(
        "/librelane/scripts/netgen/setup.tcl"
    ):
        raise GenerateError("stock LVS did not use LibreLane's pinned setup script")
    librelane_setup = external_file(
        setup_matches[0], "stock LibreLane Netgen setup"
    )
    librelane_setup_sha256 = validate_librelane_netgen_setup(librelane_setup)
    expected_env = {
        "CURRENT_PNL": raw_powered,
        "CURRENT_SPICE": raw_spice,
        "NETGEN_SETUP": str(lvs_config["NETGEN_SETUP"]),
    }
    env_text = read_text(lvs_env)
    for name, value in expected_env.items():
        if re.findall(rf"(?m)^set ::env\({name}\) (.+)$", env_text) != [value]:
            raise GenerateError(f"stock LVS environment binding changed: {name}")
    command_lines = read_text(commands).splitlines()
    if command_lines != [f"netgen -batch source {raw_powered.rsplit('/', 2)[0]}/{lvs_dir.name}/lvs_script.lvs"]:
        expected_suffix = f"/runs/wokwi/{lvs_dir.name}/lvs_script.lvs"
        if (
            len(command_lines) != 1
            or not command_lines[0].startswith("netgen -batch source ")
            or not command_lines[0].endswith(expected_suffix)
        ):
            raise GenerateError("stock LVS command record changed")

    try:
        raw_result = json.loads(result_json.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise GenerateError("stock LVS result is malformed JSON") from exc
    result_record_count = validate_netgen_clean_result(raw_result, top)
    if "Final result: Circuits match uniquely." not in read_text(result_report):
        raise GenerateError("stock LVS result does not identify a unique top-level match")
    metrics = lvs_state_out.get("metrics")
    if not isinstance(metrics, dict):
        raise GenerateError("stock LVS output state has no metrics object")
    lvs_metrics = {name: metrics.get(name) for name in EXPECTED_LVS_METRICS}
    if any(type(value) not in (int, float) or value != 0 for value in lvs_metrics.values()):
        raise GenerateError(f"stock LVS result metrics are not clean: {lvs_metrics}")
    diagnostic_audit = audit_stock_lvs_diagnostics(log)

    provenance_specs = {
        "fill_insertion": (
            fill_ordinal,
            "OpenROAD.FillInsertion",
            fill_dir,
            ("config.json", "state_in.json", "state_out.json", "COMMANDS"),
        ),
        "spice_extraction": (
            extraction_ordinal,
            "Magic.SpiceExtraction",
            extraction_dir,
            ("config.json", "state_in.json", "state_out.json", "_env.tcl", "COMMANDS"),
        ),
        "lvs": (
            lvs_ordinal,
            "Netgen.LVS",
            lvs_dir,
            ("config.json", "state_in.json", "state_out.json", "_env.tcl", "COMMANDS"),
        ),
    }
    step_provenance: dict[str, object] = {}
    raw_provenance_sources: dict[str, Path] = {}
    for label, (ordinal, step_id, directory, names) in provenance_specs.items():
        records: list[dict[str, str]] = []
        for name in names:
            source = require_file(directory / name, f"{step_id} raw provenance {name}")
            raw_provenance_sources[f"provenance/{label}/{name}"] = source
            records.append(
                {"name": name, "sha256": hash_bytes(source.read_bytes())}
            )
        step_provenance[label] = {
            "artifacts": records,
            "ordinal": ordinal,
            "step": step_id,
        }

    pdk_view_sources: dict[str, Path] = {}
    pdk_views: dict[str, object] = {"CELL_LEFS": [], "TECH_LEFS": {}}
    for corner, (relative, expected_hash) in sorted(EXPECTED_STOCK_TECH_LEFS.items()):
        source = require_file(pdk_root / relative, f"stock {corner} technology LEF")
        observed_hash = hash_bytes(source.read_bytes())
        if observed_hash != expected_hash:
            raise GenerateError(f"pinned stock technology LEF changed: {relative}")
        artifact_name = f"pdk-views/techlef/{source.name}"
        pdk_view_sources[artifact_name] = source
        pdk_views["TECH_LEFS"][corner] = {  # type: ignore[index]
            "artifact": artifact_name,
            "bytes": source.stat().st_size,
            "pdk_path": relative,
            "sha256": observed_hash,
        }
    for relative, expected_hash in EXPECTED_STOCK_CELL_LEFS:
        source = require_file(pdk_root / relative, "stock cell LEF")
        observed_hash = hash_bytes(source.read_bytes())
        if observed_hash != expected_hash:
            raise GenerateError(f"pinned stock cell LEF changed: {relative}")
        artifact_name = f"pdk-views/lef/{source.name}"
        pdk_view_sources[artifact_name] = source
        pdk_views["CELL_LEFS"].append(  # type: ignore[union-attr]
            {
                "artifact": artifact_name,
                "bytes": source.stat().st_size,
                "pdk_path": relative,
                "sha256": observed_hash,
            }
        )

    output = run_root / "release-evidence" / "stock-lvs"
    if output.exists() or output.is_symlink():
        raise GenerateError(f"stock LVS evidence destination already exists: {output}")
    output.mkdir(parents=True)
    sources: dict[str, Path] = {
        f"final/{top}.nl.v": final_logical,
        f"final/{top}.pnl.v": final_powered,
        "final/metrics.json": require_file(final / "metrics.json", "final stock metrics"),
        "layout.spice": layout_spice,
        "netgen/lvs_script.lvs": script,
        "netgen/lvs.netgen.json": result_json,
        "netgen/lvs.netgen.rpt": result_report,
        **pdk_view_sources,
        **raw_provenance_sources,
    }
    artifacts: list[Path] = []
    for name, source in sources.items():
        destination = output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        if destination.is_symlink() or destination.read_bytes() != source.read_bytes():
            raise GenerateError(f"archived stock LVS artifact differs: {name}")
        artifacts.append(destination)
    inventory = artifact_records(output, artifacts)
    report: dict[str, object] = {
        "artifacts": [
            {"path": name, **identity} for name, identity in sorted(inventory.items())
        ],
        "binding": {
            "final_gds_to_layout_spice": "verified",
            "final_logical_and_powered_sibling_views": "verified",
            "final_powered_netlist_to_circuit2": "verified",
            "final_powered_netlist_to_submission": "verified",
            "layout_spice_to_circuit1": "verified",
        },
        "final_gds_sha256": hash_bytes(final_gds.read_bytes()),
        "final_logical_netlist": {
            "artifact": f"final/{top}.nl.v",
            "ordinal": fill_ordinal,
            "run_path": final_logical.relative_to(run_root).as_posix(),
            "sha256": hash_bytes(final_logical.read_bytes()),
            "step": "OpenROAD.FillInsertion",
        },
        "final_powered_netlist": {
            "artifact": f"final/{top}.pnl.v",
            "ordinal": fill_ordinal,
            "run_path": final_powered.relative_to(run_root).as_posix(),
            "sha256": hash_bytes(final_powered.read_bytes()),
            "step": "OpenROAD.FillInsertion",
        },
        "ignored_cells": [],
        "kind": "stock-lvs",
        "layout_spice": {
            "artifact": "layout.spice",
            "run_path": layout_spice.relative_to(run_root).as_posix(),
            "sha256": hash_bytes(layout_spice.read_bytes()),
            "step": "Magic.SpiceExtraction",
        },
        "lvs": {
            "diagnostic_audit": diagnostic_audit,
            "result_json_artifact": "netgen/lvs.netgen.json",
            "result_record_count": result_record_count,
            "result_json_sha256": hash_bytes(result_json.read_bytes()),
            "result_report_artifact": "netgen/lvs.netgen.rpt",
            "result_report_sha256": hash_bytes(result_report.read_bytes()),
            "script_artifact": "netgen/lvs_script.lvs",
            "script_sha256": hash_bytes(script.read_bytes()),
            "setup_path": setup_matches[0],
            "setup_sha256": librelane_setup_sha256,
            "step": "Netgen.LVS",
        },
        "metrics": lvs_metrics,
        "metrics_artifact": "final/metrics.json",
        "pdk": base_pdk_metadata(),
        "pdk_model_inventory": [
            {
                "name": model.name,
                "ordinal": ordinal,
                "sha256": hash_bytes(model.read_bytes()),
            }
            for ordinal, model in enumerate(cell_models)
        ],
        "pdk_netgen_setup": {
            "pdk_path": "sky130A/libs.tech/netgen/sky130A_setup.tcl",
            "sha256": hash_bytes(pdk_setup.read_bytes()),
        },
        "pdk_views": pdk_views,
        "schema": 1,
        "status": "matched",
        "step_provenance": step_provenance,
        "top": top,
    }
    report_path = output / "report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    (output / "report.sha256").write_text(
        f"{hash_bytes(report_path.read_bytes())}  report.json\n",
        encoding="utf-8",
        newline="\n",
    )
    validate_proof_artifacts(output, report, "stock LVS")
    return report


def audit_raw_stock_sdf_inventory(path: Path, description: str) -> dict[str, int]:
    """Count exact raw SDF form heads without transforming or simulating the file."""

    text = read_text(path)
    observed = {
        form: len(
            re.findall(rf"(?m)^[ \t]*\({re.escape(form)}(?=[ \t\n])", text)
        )
        for form in EXPECTED_RAW_SDF_FORM_COUNTS
    }
    if observed != EXPECTED_RAW_SDF_FORM_COUNTS:
        raise GenerateError(
            f"{description} raw SDF inventory changed: expected "
            f"{EXPECTED_RAW_SDF_FORM_COUNTS}, found {observed}"
        )
    return observed


def create_stock_sdf_evidence(project: Path, top: str) -> dict[str, object]:
    """Hash-bind the nine raw stock OpenSTA SDF views without rewriting them."""

    run_root = (project / "runs" / "wokwi").resolve()
    matches = sorted(
        path
        for path in run_root.glob("*-openroad-stapostpnr")
        if path.is_dir() and not path.is_symlink()
    )
    if len(matches) != 1:
        raise GenerateError(f"expected one stock OpenROAD.STAPostPNR step, found {matches!r}")
    sta = matches[0]
    config = json.loads(read_text(sta / "config.json"))
    meta = config.get("meta") if isinstance(config, dict) else None
    if (
        not isinstance(meta, dict)
        or meta.get("librelane_version") != "3.0.5"
        or meta.get("step") != "OpenROAD.STAPostPNR"
    ):
        raise GenerateError("stock SDF producer identity changed")
    state = load_librelane_state(
        sta / "state_out.json",
        "stock OpenROAD.STAPostPNR output state",
        EXPECTED_SIGNOFF_STATE_INFINITY_KEYS,
    )
    raw_sdf = state.get("sdf")
    if not isinstance(raw_sdf, dict) or set(raw_sdf) != set(EXPECTED_STA_CORNERS):
        raise GenerateError("stock OpenROAD.STAPostPNR SDF corner inventory changed")

    output = run_root / "release-evidence" / "stock-sdf"
    if output.exists() or output.is_symlink():
        raise GenerateError(f"stock SDF evidence destination already exists: {output}")
    output.mkdir(parents=True)
    copied: list[Path] = []
    corners: dict[str, object] = {}
    for corner in EXPECTED_STA_CORNERS:
        value = raw_sdf[corner]
        if not isinstance(value, str) or not Path(value).is_absolute():
            raise GenerateError(f"stock SDF state path is malformed for {corner}")
        source = sta / corner / f"{top}__{corner}.sdf"
        final = run_root / "final" / "sdf" / corner / f"{top}__{corner}.sdf"
        if (
            source.is_symlink()
            or final.is_symlink()
            or not source.is_file()
            or not final.is_file()
            or source.stat().st_size == 0
            or source.read_bytes() != final.read_bytes()
            or not value.endswith(f"/{sta.name}/{corner}/{top}__{corner}.sdf")
        ):
            raise GenerateError(f"stock SDF producer/final binding changed for {corner}")
        destination = output / "sdf" / corner / source.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        if destination.read_bytes() != source.read_bytes():
            raise GenerateError(f"archived stock SDF differs for {corner}")
        raw_inventory = audit_raw_stock_sdf_inventory(
            destination, f"stock OpenROAD SDF {corner}"
        )
        copied.append(destination)
        corners[corner] = {
            "artifact": destination.relative_to(output).as_posix(),
            "bytes": destination.stat().st_size,
            "raw_inventory": raw_inventory,
            "sha256": hash_bytes(destination.read_bytes()),
            "source": source.relative_to(run_root).as_posix(),
        }
    records = artifact_records(output, copied)
    report: dict[str, object] = {
        "artifacts": [
            {"path": name, **record} for name, record in sorted(records.items())
        ],
        "corners": corners,
        "kind": "stock-sdf",
        "pdk": base_pdk_metadata(),
        "raw_inventory_contract": EXPECTED_RAW_SDF_FORM_COUNTS,
        "schema": 1,
        "status": "hash-bound",
        "timing_authority": "OpenROAD.STAPostPNR",
        "top": top,
    }
    report_path = output / "report.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    (output / "report.sha256").write_text(
        f"{hash_bytes(report_path.read_bytes())}  report.json\n",
        encoding="utf-8",
        newline="\n",
    )
    validate_proof_artifacts(output, report, "stock SDF")
    return report


def run_post_layout_proofs(
    project: Path,
    design: Path,
    hardening_pdk: Path,
    top: str,
    env: dict[str, str],
    python: str,
) -> dict[str, object]:
    del design, hardening_pdk, env, python
    lvs = create_stock_lvs_evidence(project, top)
    sdf = create_stock_sdf_evidence(project, top)
    return {
        "lvs": lvs,
        "sdf": sdf,
        "status": "clean",
    }


def gds_command(args: argparse.Namespace) -> int:
    top, _ = metadata(); design = Path(args.path).resolve() if args.path else DEFAULT_OUTPUT; check_artifact(design)
    tile_allocation = project_tile_allocation()
    if tile_allocation != TT_TILE_ALLOCATION:
        raise GenerateError(
            f"GDS report requires tile allocation {TT_TILE_ALLOCATION}, "
            f"found {tile_allocation!r}"
        )
    source_density = source_placement_density()
    arch = native_arch_name()
    pdk = GDS_BUILD / "pdk"; project = GDS_BUILD / "project"; log = GDS_BUILD / "harden.log"
    env, python = librelane_environment(pdk)
    provenance = source_provenance()
    design_sha256 = hash_bytes(design.read_bytes())
    if project.exists(): shutil.rmtree(project)
    (project / "src").mkdir(parents=True); pdk.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "info.yaml", project / "info.yaml"); shutil.copy2(ROOT / "LICENSE", project / "LICENSE")
    shutil.copytree(ROOT / "docs", project / "docs")
    shutil.copy2(design, project / "src" / "generated.v"); shutil.copy2(SRC / "config.json", project / "src" / "config.json")
    stage_vsrc_model(project)
    for timing in ("pnr.sdc", "signoff.sdc"):
        shutil.copy2(SRC / timing, project / "src" / timing)
    shutil.copytree(TT_TOOLS, project / "tt")
    hardening_pdk = fetch_sky130_pdk(pdk, PDK_VERSION, env, python)
    for command in (["git", "init", "-q", "."], ["git", "remote", "add", "origin", str(provenance["repo"])], ["git", "add", "info.yaml", "LICENSE", "src"],
                    ["git", "-c", "user.email=tt@local", "-c", "user.name=tt", "commit", "-q", "-m", "gds"]):
        run(command, cwd=project, check=True, audit=True)
    harden_env = dict(env)
    harden_env.update({
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "safe.directory",
        "GIT_CONFIG_VALUE_0": str(project.resolve()),
    })
    with log.open("w", encoding="utf-8") as handle:
        for stage in (["--create-user-config", "--no-docker"], ["--harden", "--no-docker"]):
            handle.write(f"$ tt_tool.py {' '.join(stage)}\n"); handle.flush()
            try:
                hardened = subprocess.run(
                    [python, "tt/tt_tool.py", *stage],
                    cwd=project,
                    env=harden_env,
                    text=True,
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    timeout=args.deadline,
                )
            except subprocess.TimeoutExpired as exc:
                raise GenerateError(f"LibreLane {stage[0].lstrip('-')} timed out after {args.deadline}s") from exc
            if hardened.returncode: raise GenerateError(f"LibreLane {stage[0].lstrip('-')} failed; see {log.relative_to(ROOT)}")
    if source_provenance() != provenance or hash_bytes(design.read_bytes()) != design_sha256:
        raise GenerateError("source provenance changed while GDS hardening was running")
    commit_path = project / "runs" / "wokwi" / "final" / "commit_id.json"
    commit_info = json.loads(read_text(commit_path)); commit_info.update(provenance)
    commit_info["design_sha256"] = design_sha256
    commit_path.write_text(json.dumps(commit_info, indent=2) + "\n", encoding="utf-8", newline="\n")
    report = read_text(log)
    audit_expected_harden_diagnostics(project / "runs" / "wokwi", log, top)
    for marker in ("Check for Magic DRC errors clear", "Check for LVS errors clear", "Flow complete"):
        if marker not in report: raise GenerateError(f"sky130 sign-off did not confirm '{marker}'; see {log.relative_to(ROOT)}")
    utilization, active_area, area_metrics, final_metrics = gds_utilization(project)
    density, stock_pdk_manifest = validate_resolved_floorplan_config(
        project / "runs" / "wokwi", source_density, hardening_pdk, "GDS hardening"
    )
    signoff = validate_gds_signoff(final_metrics)
    signoff["expected_tool_diagnostics"] = create_expected_tool_diagnostics_evidence(
        project, log, top
    )
    signoff["physical_signoff_evidence"] = create_physical_signoff_evidence(
        project, top, signoff
    )
    if utilization >= ASIC_UTILIZATION_LIMIT_PCT:
        raise GenerateError(
            f"placed ASIC utilization {utilization:.3f}% reaches the "
            f"{ASIC_UTILIZATION_LIMIT_PCT:g}% limit"
        )
    package_assets = package_gds(project, env, provenance)
    packaged_gds = project / "tt_submission" / f"{top}.gds"
    validate_packaged_pdk(project)
    post_layout = run_post_layout_proofs(project, design, hardening_pdk, top, env, python)
    official_pdk = fetch_sky130_pdk(
        GDS_BUILD / "official-precheck-pdk", OFFICIAL_PRECHECK_PDK_VERSION, env, python
    )
    hardening_precheck = run_native_precheck(
        project, hardening_pdk, PDK_VERSION, top, env, "hardening-pdk-supplemental"
    )
    official_precheck = run_native_precheck(
        project, official_pdk, OFFICIAL_PRECHECK_PDK_VERSION, top, env,
        "official-pdk-supplemental"
    )
    precheck_attestation = {
        "hardening-pdk-supplemental": hardening_precheck,
        "official-pdk-supplemental": official_precheck,
        "schema": 1,
        "top": top,
    }
    (project / "native_precheck" / "summary.json").write_text(
        json.dumps(precheck_attestation, indent=2, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n",
    )
    if source_provenance() != provenance or hash_bytes(design.read_bytes()) != design_sha256:
        raise GenerateError("source provenance changed while GDS evidence was being produced")
    evidence_paths = [path for path in (project / "tt_submission").rglob("*") if path.is_file()]
    evidence_paths += [project / "gds_render.png", project / "native_precheck" / "summary.json"]
    evidence_paths += [
        path for path in (project / "runs" / "wokwi" / "release-evidence").rglob("*")
        if path.is_file()
    ]
    evidence_paths += [
        project / "native_precheck" / label / "precheck" / "reports" / "results.xml"
        for label in ("hardening-pdk-supplemental", "official-pdk-supplemental")
    ]
    evidence_paths += [
        project / "native_precheck" / label / f"{stream}.log"
        for label in ("hardening-pdk-supplemental", "official-pdk-supplemental")
        for stream in ("stdout", "stderr")
    ]
    release_artifacts = artifact_records(project, evidence_paths)
    print(json.dumps({"arch": arch, "design_sha256": design_sha256, "kind": "gds",
                      "provenance": provenance, "schema": 1,
                      "area_metrics": str(area_metrics.relative_to(ROOT)),
                      "placement_density_limit_pct": ASIC_PLACEMENT_DENSITY_LIMIT_PCT,
                      "placement_target_density_pct": density,
                      "pre_fill_active_instance_area_um2": active_area,
                      "pre_fill_active_utilization_pct": utilization,
                      "utilization_limit_pct": ASIC_UTILIZATION_LIMIT_PCT,
                      "wire_length_threshold_um": signoff["wire_length_threshold_um"],
                      "final_metrics": str(final_metrics.relative_to(ROOT)), "gds": "confirmed",
                      "gdsii": str(packaged_gds.relative_to(ROOT)), "log": str(log.relative_to(ROOT)), "top": top,
                      "native_precheck_hardening_pdk_supplemental": hardening_precheck,
                      "native_precheck_official_pdk_supplemental": official_precheck,
                      "package_assets": package_assets,
                      "post_layout": post_layout,
                      "release_artifacts": release_artifacts, "signoff": signoff,
                      "stock_pdk": stock_pdk_attestation(stock_pdk_manifest),
                      "tile_allocation": tile_allocation},
                     sort_keys=True, separators=(",", ":")))
    return 0


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser()
    sub = result.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build"); build.add_argument("--output"); build.add_argument(
        "--deadline", type=int, default=900,
        help="CIRCT candidate-generation deadline in seconds",
    ); build.set_defaults(function=build_command)
    check = sub.add_parser("check"); check.add_argument("--path"); check.set_defaults(function=check_command)
    formatting = sub.add_parser("format"); formatting.add_argument("--check", action="store_true"); formatting.set_defaults(function=format_command)
    gds = sub.add_parser("gds"); gds.add_argument("--path"); gds.add_argument("--deadline", type=int, default=7200); gds.set_defaults(function=gds_command)
    return result


def main() -> int:
    try:
        args = parser().parse_args()
        return args.function(args)
    except (GenerateError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"generated: error: {exc}", file=sys.stderr); return 1


if __name__ == "__main__":
    raise SystemExit(main())

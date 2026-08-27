#!/usr/bin/env python3
"""Create a deterministic release archive from independently identified evidence.

This program deliberately has no discovery mode.  Every evidence root and every
release identity is supplied by the caller, and a missing physical board
qualification is a hard failure.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import math
import os
import re
import shlex
import stat
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

if __package__:
    from tools import verify_board_qualification
else:  # Direct execution as tools/create_release_bundle.py.
    import verify_board_qualification  # type: ignore[no-redef]


TOP = "tt_um_ttsky26c_vga_qspi"
TT_TILE_ALLOCATION = "1x1"
TT_DIE_BBOX_DBU = (0, 0, 161000, 111520)
TT_CORE_AREA_UM2 = Decimal("16493.3")
ASIC_PLACEMENT_DENSITY_LIMIT_PCT = 90.0
ASIC_UTILIZATION_LIMIT_PCT = 90.0
IR_DROP_LIMIT_V = 0.09
VSRC_POINTS_PER_NET = 80
FPGA_DEVICE_LOGIC_CELLS = 5280
FPGA_TARGET_CLOCK_MHZ = 25.175
FPGA_PLACEMENT_CLOCK_MHZ = 27.6925
FPGA_PLACEMENT_SEED = 4
EXPECTED_BASE_PDK_METADATA = {
    "FLOW_NAME": "LibreLane",
    "FLOW_VERSION": "3.0.5",
    "PDK": "sky130A",
    "PDK_SOURCE": "open_pdks",
    "PDK_VERSION": "8afc8346a57fe1ab7934ba5a6056ea8b43078e71",
}
EXPECTED_RESOLVED_STOCK_META = {
    "flow": None,
    "librelane_version": "3.0.5",
    "step": None,
    "substituting_steps": None,
    "version": 1,
}
EXPECTED_RESOLVED_TECH_LEFS = {
    corner: (
        "sky130A/libs.ref/sky130_fd_sc_hd/techlef/"
        f"sky130_fd_sc_hd__{corner.removesuffix('_*')}.tlef"
    )
    for corner in ("max_*", "min_*", "nom_*")
}
EXPECTED_RESOLVED_CELL_LEFS = [
    "sky130A/libs.ref/sky130_fd_sc_hd/lef/sky130_ef_sc_hd.lef",
    "sky130A/libs.ref/sky130_fd_sc_hd/lef/sky130_fd_sc_hd.lef",
]
EXPECTED_RESOLVED_NULL_PDK_OVERRIDES = frozenset(
    {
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
    }
)
EXPECTED_RESOLVED_PDK_PATH_KEYS = frozenset(
    {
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
        "MAGIC_PDK_SETUP",
        "MAGIC_TECH",
        "MAGICRC",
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
    }
)
EXPECTED_RESOLVED_PDK_PATH_COUNT = 934
EXPECTED_RESOLVED_PDK_PATH_INVENTORY_SHA256 = (
    "d01fd3906387833e5c956f8947a8fa853565bf0544e3f556d9d9e24e5532e732"
)
EXPECTED_STOCK_PDK_REPORT = {
    "critical_views": {
        "CELL_LEFS": [
            {
                "pdk_path": EXPECTED_RESOLVED_CELL_LEFS[0],
                "sha256": "46d4bfbcc9acbf3456e647827fcf4f401fae850e3f2debbe80e10874243972a1",
            },
            {
                "pdk_path": EXPECTED_RESOLVED_CELL_LEFS[1],
                "sha256": "3a3ea4e9d0973402702764d897659e52fe3d413eb48c306cd811de40a75264fa",
            },
        ],
        "TECH_LEFS": {
            "max_*": {
                "pdk_path": EXPECTED_RESOLVED_TECH_LEFS["max_*"],
                "sha256": "14f7e9f499076bd9b4c0f307bff8c9361ef0bfbb95a432464787b2d66a3e5c94",
            },
            "min_*": {
                "pdk_path": EXPECTED_RESOLVED_TECH_LEFS["min_*"],
                "sha256": "19aaf83af18d588cca915eff29cc656e75cc0614b67fd3730d097a47362f5363",
            },
            "nom_*": {
                "pdk_path": EXPECTED_RESOLVED_TECH_LEFS["nom_*"],
                "sha256": "5de46c6f7c2cf82599b93d30a6459465f770f63c85b36182c672782219938519",
            },
        },
    },
    "librelane_version": "3.0.5",
    "pdk": "sky130A",
    "pdk_source": "open_pdks",
    "pdk_version": EXPECTED_BASE_PDK_METADATA["PDK_VERSION"],
    "resolved_input_count": 934,
    "resolved_input_manifest_sha256": (
        "5778ef257574fb87ae9421f2476b30c66fc2d75ca14611705c0504ef4a3572f7"
    ),
    "schema": 1,
    "status": "exact-stock",
}
EXPECTED_STOCK_PDK_VIEW_FILES = {
    "pdk-views/lef/sky130_ef_sc_hd.lef": {
        "bytes": 14857,
        "pdk_path": EXPECTED_RESOLVED_CELL_LEFS[0],
        "sha256": EXPECTED_STOCK_PDK_REPORT["critical_views"]["CELL_LEFS"][0][
            "sha256"
        ],
    },
    "pdk-views/lef/sky130_fd_sc_hd.lef": {
        "bytes": 1415362,
        "pdk_path": EXPECTED_RESOLVED_CELL_LEFS[1],
        "sha256": EXPECTED_STOCK_PDK_REPORT["critical_views"]["CELL_LEFS"][1][
            "sha256"
        ],
    },
    **{
        f"pdk-views/techlef/sky130_fd_sc_hd__{corner.removesuffix('_*')}.tlef": {
            "bytes": {"max_*": 18166, "min_*": 18163, "nom_*": 18167}[corner],
            "pdk_path": EXPECTED_RESOLVED_TECH_LEFS[corner],
            "sha256": EXPECTED_STOCK_PDK_REPORT["critical_views"]["TECH_LEFS"][
                corner
            ]["sha256"],
        }
        for corner in ("max_*", "min_*", "nom_*")
    },
}
FORBIDDEN_SOURCE_PDK_OVERRIDE_KEYS = (
    EXPECTED_RESOLVED_PDK_PATH_KEYS
    | EXPECTED_RESOLVED_NULL_PDK_OVERRIDES
    | frozenset(
        {
            "CELL_LEF",
            "FP_DEF_TEMPLATE",
            "INSERT_ECO_DIODES",
            "PDK",
            "PDK_ROOT",
            "PDN_CFG",
            "STA_EXTRA_CORNER_TCL_FILE",
            "STD_CELL_LIBRARY",
            "STD_CELL_LIBRARY_OPT",
            "SYNTH_EXTRA_MAPPING_FILE",
            "TECH_LEF",
        }
    )
)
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
SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
SOURCE_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
COMMIT_RE = re.compile(r"[0-9a-f]{40}\Z")
EXPECTED_SDF_CORNERS = {
    "max_ff_n40C_1v95",
    "max_ss_100C_1v60",
    "max_tt_025C_1v80",
    "min_ff_n40C_1v95",
    "min_ss_100C_1v60",
    "min_tt_025C_1v80",
    "nom_ff_n40C_1v95",
    "nom_ss_100C_1v60",
    "nom_tt_025C_1v80",
}
PHYSICAL_STA_REPORTS = {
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
}
EXPECTED_PHYSICAL_REPORTS = {
    "cts/cts.rpt",
    "metrics.json",
    "power/irdrop.rpt",
    "routing/detailed-routing.log",
    "routing/global-routing.log",
    "routing/wire-lengths.csv",
    "signoff/antenna.rpt",
    "signoff/klayout-drc.json",
    "signoff/magic-drc.rpt",
    "signoff/manufacturability.rpt",
    "signoff/xor.xml",
    "sta/summary.rpt",
} | {
    f"sta/{corner}/{report}"
    for corner in EXPECTED_SDF_CORNERS
    for report in PHYSICAL_STA_REPORTS
}
EXPECTED_LVS_METRICS = {
    "design__lvs_device_difference__count",
    "design__lvs_error__count",
    "design__lvs_net_difference__count",
    "design__lvs_property_fail__count",
    "design__lvs_unmatched_device__count",
    "design__lvs_unmatched_net__count",
    "design__lvs_unmatched_pin__count",
}
EXPECTED_NETGEN_RECORD_COUNT = 90
EXPECTED_NETGEN_PINS_ONLY_RECORD_COUNT = 4
EXPECTED_NETGEN_FULL_RECORD_COUNT = 86
EXPECTED_NETGEN_SPECIAL_CELLS = {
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
EXPECTED_STOCK_SIGNOFF_METRICS = EXPECTED_LVS_METRICS | {
    "design__xor_difference__count",
    "klayout__drc_error__count",
    "magic__drc_error__count",
    "route__drc_errors",
    "timing__hold__tns",
    "timing__hold_vio__count",
    "timing__setup__tns",
    "timing__setup_vio__count",
}
EXPECTED_STOCK_LVS_STAGES = {
    "fill_insertion": (
        52,
        "OpenROAD.FillInsertion",
        ("config.json", "state_in.json", "state_out.json", "COMMANDS"),
    ),
    "spice_extraction": (
        68,
        "Magic.SpiceExtraction",
        ("config.json", "state_in.json", "state_out.json", "_env.tcl", "COMMANDS"),
    ),
    "lvs": (
        70,
        "Netgen.LVS",
        ("config.json", "state_in.json", "state_out.json", "_env.tcl", "COMMANDS"),
    ),
}
EXPECTED_STOCK_LVS_ARTIFACTS = {
    f"final/{TOP}.nl.v",
    f"final/{TOP}.pnl.v",
    "final/metrics.json",
    "layout.spice",
    "netgen/lvs.netgen.json",
    "netgen/lvs.netgen.rpt",
    "netgen/lvs_script.lvs",
} | set(EXPECTED_STOCK_PDK_VIEW_FILES) | {
    f"provenance/{label}/{name}"
    for label, (_, _, names) in EXPECTED_STOCK_LVS_STAGES.items()
    for name in names
}
EXPECTED_STOCK_LVS_MODELS = (
    (
        "sky130_ef_sc_hd__decap_12.spice",
        "49eea8a3c34b711f5478a02a78e3fd320b49a26c0b112aa37f7602dec243bb45",
    ),
    (
        "sky130_ef_sc_hd__decap_20_12.spice",
        "16cbd703907bc9fa6305096b03a56df5b45676a10b750029020d01fa5c23e61d",
    ),
    (
        "sky130_ef_sc_hd__decap_40_12.spice",
        "bee36bd2b699f22619c0a89ebccc722e6effba8282acbc78454c9ebe3fb7bd45",
    ),
    (
        "sky130_ef_sc_hd__decap_60_12.spice",
        "400ce52f6717d6f9f1fe74f605afc6237e2d8da1c3d9d238e1db072929de77b7",
    ),
    (
        "sky130_ef_sc_hd__decap_80_12.spice",
        "e3cf5e051bd68edfcdc709658c5e665a2ee0c15a512ff6b3c3b5827cb6c6dfdf",
    ),
    (
        "sky130_ef_sc_hd__fill_12.spice",
        "d3dadeb38a2ce6ce283ea3df64d4335a311c666dc0983d63410c055c5f20e826",
    ),
    (
        "sky130_ef_sc_hd__fill_2.spice",
        "caffc2733596544d3fd0e7025dec66ee0d5b0a68d2182f8af78f937f1885fe54",
    ),
    (
        "sky130_ef_sc_hd__fill_4.spice",
        "12e0296ced1ff4e95760c9ade64a0c9f76ff917ec3d4328a46df5f1fd3bf1398",
    ),
    (
        "sky130_ef_sc_hd__fill_8.spice",
        "5e3ec66c5c8cdcba35f718a978167cdea8c35ab4e58d56e4b93e0cf3e87b82f6",
    ),
    (
        "sky130_fd_sc_hd.spice",
        "304da9725492089107bb20840a4020558b028487d300f8df79bbbad5332aaa99",
    ),
)
EXPECTED_STOCK_LVS_PDK_SETUP_SHA256 = (
    "7a33f3f54fab57a9d9b0887ac7b7b64ce6c454110e8b7f01f3cfb90a1282dc94"
)
EXPECTED_STOCK_LVS_LIBRELANE_SETUP_SHA256 = (
    "fcd7d950615e4b11736a79b7dabd32b62a52620e895d58c2de83dd220623ecd6"
)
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
EXPECTED_STOCK_SDF_ARTIFACTS = {
    f"sdf/{corner}/{TOP}__{corner}.sdf" for corner in EXPECTED_SDF_CORNERS
}
EXPECTED_STOCK_SDF_GROUP_COUNTS = {
    "INTERCONNECT": 3373,
    "IOPATH": 3350,
    "TIMINGCHECK": 129,
}
EXPECTED_LVS_MIXED_FORMAT_WARNING = (
    "Warning:  A case-insensitive file has been read and so the\t"
    "verilog file must be treated case-insensitive to match."
)
EXPECTED_RLIMIT_WARNING = (
    "WARNING: RLIMIT_NOFILE is above 1024 and Tcl_Version<9 this may cause "
    "runtime issues [rlim_cur=1048576]"
)
EXPECTED_NETGEN_NAMESPACE_WARNINGS = (
    "Warning: netgen command 'format' use fully-qualified name '::netgen::format'",
    "Warning: netgen command 'global' use fully-qualified name '::netgen::global'",
)
EXPECTED_MAGIC_CALMA_WARNING = "Warning: Calma reading is not undoable!  I hope that's OK."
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
EXPECTED_DIAGNOSTIC_ARTIFACTS = (
    "feedback.txt",
    "feedback.xml",
    "harden.log",
    "magic-drc.log",
    "magic-spiceextraction.log",
    "netgen-lvs.log",
)
EXPECTED_HARDEN_COMPLETION_MARKERS = (
    "Check for Routing DRC errors clear",
    "Check for Magic DRC errors clear",
    "Check for KLayout DRC errors clear",
    "Check for LVS errors clear",
    "No setup violations found",
    "No hold violations found",
    "Flow complete",
)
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
EXPECTED_PRECHECKS = (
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
EXPECTED_NATIVE_PRECHECK_PDK_VERSIONS = {
    "hardening-pdk-supplemental": "8afc8346a57fe1ab7934ba5a6056ea8b43078e71",
    "official-pdk-supplemental": "0536d02d875c8f67dd7cca3902ac457e62f20005",
}
EXPECTED_WORKFLOW_GATES = {
    "docs": {
        "artifacts": {"PDF"},
        "jobs": {"docs"},
        "path": ".github/workflows/docs.yaml",
    },
    "fpga": {
        "artifacts": {"fpga_bitstream"},
        "jobs": {"fpga"},
        "path": ".github/workflows/fpga.yaml",
    },
    "gds": {
        "artifacts": {
            "official_precheck_evidence",
            "post_layout_evidence",
            "gds_render",
            "tt_submission",
        },
        "jobs": {"gds", "gl_test", "precheck", "viewer"},
        "path": ".github/workflows/gds.yaml",
    },
    "generate": {
        "artifacts": {"generated-amd64"},
        "jobs": {"reproducible", "validate (amd64)", "validate (arm64)"},
        "path": ".github/workflows/generate.yaml",
    },
    "official_gds": {
        "artifacts": {"tt_submission"},
        "jobs": {"gds", "gl_test", "precheck"},
        "path": ".github/workflows/official-gds.yaml",
    },
}


class BundleError(ValueError):
    """Release evidence is missing, unsafe, inconsistent, or failing."""


@dataclass(frozen=True)
class ReleaseInputs:
    native_build_report: Path
    native_gds_report: Path
    submission_dir: Path
    official_submission_dir: Path
    gds_render: Path
    fpga_dir: Path
    official_precheck_reports: Path
    sdf_dir: Path
    lvs_dir: Path
    diagnostics_dir: Path
    physical_signoff_dir: Path
    docs_pdf: Path
    board_dir: Path
    board_bom: Path
    board_schema: Path
    workflow_gates: Path
    qualification_as_of: datetime
    expected_commit: str
    expected_source_digest: str
    expected_design_sha256: str
    expected_gds_sha256: str
    expected_fpga_sha256: str
    expected_docs_sha256: str
    output_manifest: Path
    output_archive: Path


@dataclass(frozen=True)
class _Source:
    source: Path
    archive_path: str
    component: str
    size: int
    sha256: str
    device: int
    inode: int
    mtime_ns: int


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise BundleError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise BundleError(f"non-finite JSON number is forbidden: {value}")


def _parse_finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise BundleError(f"non-finite JSON number is forbidden: {value}")
    return parsed


def _load_json(path: Path, description: str) -> Any:
    path = _required_file(path, description)
    try:
        return json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
            parse_float=_parse_finite_float,
        )
    except BundleError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BundleError(f"cannot parse {description} {path}: {exc}") from exc


def _load_source_config(path: Path) -> dict[str, Any]:
    """Load the repository config while allowing only its repeated `//` comments."""

    path = _required_file(path, "repository LibreLane source configuration")

    def source_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key == "//":
                continue
            if key in result:
                raise BundleError(f"duplicate source configuration key: {key}")
            result[key] = value
        return result

    try:
        value = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=source_pairs,
            parse_constant=_reject_constant,
            parse_float=_parse_finite_float,
        )
    except BundleError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BundleError(f"cannot parse repository source configuration {path}: {exc}") from exc
    return _object(value, "repository LibreLane source configuration")


def _validate_source_pdk_config(path: Path) -> None:
    """Reject every project-owned PDK view, model, setup, or flow injection."""

    config = _load_source_config(path)
    forbidden = sorted(set(config) & FORBIDDEN_SOURCE_PDK_OVERRIDE_KEYS)
    if forbidden:
        raise BundleError(
            "repository source configuration contains forbidden PDK/tool overrides: "
            + ", ".join(forbidden)
        )

    def scan(value: Any, location: tuple[str, ...]) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                token = re.sub(r"[^a-z0-9]", "", key.casefold())
                if (
                    token in {"flow", "meta", "step"}
                    or "plugin" in token
                    or "substitut" in token
                ):
                    where = ".".join((*location, key))
                    raise BundleError(
                        "repository source configuration contains forbidden "
                        f"flow/plugin injection key: {where}"
                    )
                scan(child, (*location, key))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                scan(child, (*location, str(index)))

    scan(config, ())


def _load_librelane_state_json(
    path: Path, description: str, expected_infinity_keys: frozenset[str]
) -> dict[str, Any]:
    """Load one raw state while narrowly admitting LibreLane's +Infinity metrics."""

    path = _required_file(path, description)
    infinity = object()

    def parse_constant(token: str) -> object:
        if token != "Infinity":
            raise BundleError(
                f"{description} contains forbidden non-finite JSON token {token}"
            )
        return infinity

    try:
        raw = json.loads(
            path.read_bytes(),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=parse_constant,
            parse_float=_parse_finite_float,
        )
    except BundleError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BundleError(f"cannot parse {description} {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise BundleError(f"{description} must be a JSON object")

    observed: set[tuple[str, ...]] = set()

    def normalize(value: Any, location: tuple[str, ...]) -> Any:
        if value is infinity:
            observed.add(location)
            return math.inf
        if isinstance(value, float) and not math.isfinite(value):
            raise BundleError(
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
        raise BundleError(
            f"{description} positive-Infinity metric inventory differs: "
            f"observed={sorted(observed)!r}, expected={sorted(expected)!r}"
        )
    assert isinstance(result, dict)
    return result


def _object(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise BundleError(f"{where} must be a JSON object")
    return value


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _canonical_gds_identity_bytes(data: bytes, description: str) -> tuple[bytes, int]:
    """Normalize only the second tuple in correctly framed GDS timestamp records."""
    canonical = bytearray(data)
    offset = 0
    record_types: Counter[int] = Counter()
    inside_structure = False
    library_started = False
    library_ended = False
    timestamp_records = 0

    while offset < len(data):
        if len(data) - offset < 4:
            raise BundleError(f"{description} has a truncated GDS record header")
        length = int.from_bytes(data[offset : offset + 2], "big")
        record_type = data[offset + 2]
        data_type = data[offset + 3]
        if length < 4 or length % 2 or offset + length > len(data):
            raise BundleError(f"{description} has an invalid GDS record length")
        record_types[record_type] += 1

        if record_type == 0:  # HEADER
            if offset != 0 or record_types[record_type] != 1:
                raise BundleError(f"{description} has an invalid GDS HEADER inventory")
        elif record_type == 1:  # BGNLIB
            if library_started or library_ended or inside_structure:
                raise BundleError(f"{description} has an invalid GDS BGNLIB sequence")
            library_started = True
        elif record_type == 5:  # BGNSTR
            if not library_started or library_ended or inside_structure:
                raise BundleError(f"{description} has an invalid GDS BGNSTR sequence")
            inside_structure = True
        elif record_type == 7:  # ENDSTR
            if not inside_structure:
                raise BundleError(f"{description} has an invalid GDS ENDSTR sequence")
            inside_structure = False
        elif record_type == 4:  # ENDLIB
            if not library_started or library_ended or inside_structure:
                raise BundleError(f"{description} has an invalid GDS ENDLIB sequence")
            if offset + length != len(data):
                raise BundleError(f"{description} has data after its GDS ENDLIB record")
            library_ended = True

        if record_type in (1, 5):
            if length != 28 or data_type != 2:
                raise BundleError(f"{description} has a malformed GDS timestamp record")
            for start in (offset + 4, offset + 16):
                fields = tuple(
                    int.from_bytes(data[index : index + 2], "big", signed=True)
                    for index in range(start, start + 12, 2)
                )
                try:
                    datetime(*fields)
                except ValueError as exc:
                    raise BundleError(
                        f"{description} has an invalid GDS timestamp"
                    ) from exc
            canonical[offset + 16 : offset + 28] = b"\0" * 12
            timestamp_records += 1

        offset += length

    if (
        not library_ended
        or record_types[0] != 1
        or record_types[1] != 1
        or record_types[4] != 1
        or record_types[5] == 0
        or record_types[5] != record_types[7]
    ):
        raise BundleError(f"{description} has an invalid GDS library inventory")
    return bytes(canonical), timestamp_records


def validate_independent_layout_identity(
    native_package: Path,
    official_package: Path,
    expected_native_gds_sha256: str,
) -> dict[str, Any]:
    """Prove independent layouts equal apart from GDS runtime timestamps."""
    if not re.fullmatch(r"[0-9a-f]{64}", expected_native_gds_sha256):
        raise BundleError("expected native GDS SHA-256 is not canonical")
    native_package = _required_dir(native_package, "native submission package")
    official_package = _required_dir(
        official_package, "official root-action submission package"
    )
    native_gds_path = _required_file(
        native_package / f"{TOP}.gds", "native final GDS"
    )
    official_gds_path = _required_file(
        official_package / f"{TOP}.gds", "official root-action GDS"
    )
    native_gds = native_gds_path.read_bytes()
    official_gds = official_gds_path.read_bytes()
    native_gds_sha256 = hashlib.sha256(native_gds).hexdigest()
    official_gds_sha256 = hashlib.sha256(official_gds).hexdigest()
    if native_gds_sha256 != expected_native_gds_sha256:
        raise BundleError("native final GDS differs from the independent expected hash")
    native_canonical, native_timestamp_records = _canonical_gds_identity_bytes(
        native_gds, "native final GDS"
    )
    official_canonical, official_timestamp_records = _canonical_gds_identity_bytes(
        official_gds, "official root-action GDS"
    )
    if (
        native_timestamp_records != official_timestamp_records
        or native_canonical != official_canonical
    ):
        raise BundleError(
            "official root-action GDS differs outside validated runtime timestamp fields"
        )

    native_oas_path = _required_file(
        native_package / f"{TOP}.oas", "native final OASIS layout"
    )
    official_oas_path = _required_file(
        official_package / f"{TOP}.oas", "official root-action OASIS layout"
    )
    native_oas = native_oas_path.read_bytes()
    official_oas = official_oas_path.read_bytes()
    if native_oas != official_oas:
        raise BundleError("official root-action OASIS layout is not byte-identical")

    return {
        "canonical_gds_sha256": hashlib.sha256(native_canonical).hexdigest(),
        "comparison": "gds-runtime-timestamps-normalized-and-oasis-byte-identical",
        "native_gds_sha256": native_gds_sha256,
        "oas_sha256": hashlib.sha256(native_oas).hexdigest(),
        "official_gds_sha256": official_gds_sha256,
        "timestamp_record_count": native_timestamp_records,
    }


def _canonical_json(value: Any, *, pretty: bool = False) -> bytes:
    if pretty:
        text = json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    else:
        text = json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=True
        ) + "\n"
    return text.encode("utf-8")


def _validate_identity(inputs: ReleaseInputs) -> None:
    if COMMIT_RE.fullmatch(inputs.expected_commit) is None:
        raise BundleError("expected commit must be exactly 40 lowercase hexadecimal digits")
    if SOURCE_DIGEST_RE.fullmatch(inputs.expected_source_digest) is None:
        raise BundleError("expected source digest must be sha256: plus 64 lowercase hex digits")
    for label, value in (
        ("design", inputs.expected_design_sha256),
        ("GDS", inputs.expected_gds_sha256),
        ("FPGA", inputs.expected_fpga_sha256),
        ("documentation", inputs.expected_docs_sha256),
    ):
        if SHA256_RE.fullmatch(value) is None:
            raise BundleError(f"expected {label} SHA-256 must be 64 lowercase hex digits")
    if inputs.qualification_as_of.tzinfo is None:
        raise BundleError("qualification verification time must include a UTC offset")


def _lexical_absolute(path: Path) -> Path:
    if ".." in path.parts:
        raise BundleError(f"path traversal is forbidden: {path}")
    return path if path.is_absolute() else Path.cwd() / path


def _reject_symlink_chain(path: Path) -> Path:
    path = _lexical_absolute(path)
    current = Path(path.anchor)
    for part in path.parts[1:]:
        current /= part
        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            break
        if stat.S_ISLNK(mode):
            raise BundleError(f"symlink paths are forbidden: {current}")
    return path


def _regular_file(path: Path, description: str, *, nonempty: bool) -> Path:
    path = _reject_symlink_chain(path)
    try:
        info = path.stat(follow_symlinks=False)
    except OSError as exc:
        raise BundleError(f"missing {description}: {path}") from exc
    if not stat.S_ISREG(info.st_mode):
        raise BundleError(f"{description} is not a regular file: {path}")
    if nonempty and info.st_size == 0:
        raise BundleError(f"{description} is empty: {path}")
    return path


def _required_file(path: Path, description: str) -> Path:
    return _regular_file(path, description, nonempty=True)


def _required_dir(path: Path, description: str) -> Path:
    path = _reject_symlink_chain(path)
    try:
        info = path.stat(follow_symlinks=False)
    except OSError as exc:
        raise BundleError(f"missing {description}: {path}") from exc
    if not stat.S_ISDIR(info.st_mode):
        raise BundleError(f"{description} is not a directory: {path}")
    return path


def _safe_relative(value: Any, where: str) -> PurePosixPath:
    if not isinstance(value, str) or not value:
        raise BundleError(f"{where} must be a nonempty relative POSIX path")
    path = PurePosixPath(value)
    if path.is_absolute() or value != path.as_posix() or any(
        part in ("", ".", "..") for part in path.parts
    ):
        raise BundleError(f"{where} contains path traversal or is noncanonical: {value!r}")
    return path


def _walk_files(root: Path, description: str) -> list[tuple[str, Path]]:
    root = _required_dir(root, description)
    result: list[tuple[str, Path]] = []

    def visit(directory: Path, relative: PurePosixPath | None = None) -> None:
        try:
            entries = sorted(os.scandir(directory), key=lambda entry: os.fsencode(entry.name))
        except OSError as exc:
            raise BundleError(f"cannot inventory {description}: {directory}: {exc}") from exc
        for entry in entries:
            child = directory / entry.name
            child_relative = PurePosixPath(entry.name) if relative is None else relative / entry.name
            if entry.is_symlink():
                raise BundleError(f"symlink in {description}: {child}")
            try:
                if entry.is_dir(follow_symlinks=False):
                    visit(child, child_relative)
                elif entry.is_file(follow_symlinks=False):
                    _regular_file(child, f"{description} artifact", nonempty=False)
                    result.append((child_relative.as_posix(), child))
                else:
                    raise BundleError(f"nonregular object in {description}: {child}")
            except OSError as exc:
                raise BundleError(f"cannot inspect {description} artifact {child}: {exc}") from exc

    visit(root)
    if not result:
        raise BundleError(f"{description} contains no regular, nonempty files: {root}")
    return result


def _record(path: Path) -> dict[str, int | str]:
    path = _regular_file(path, "release artifact", nonempty=False)
    return {"bytes": path.stat().st_size, "sha256": _hash_file(path)}


def _provenance(report: dict[str, Any], where: str, inputs: ReleaseInputs) -> dict[str, Any]:
    provenance = _object(report.get("provenance"), f"{where}.provenance")
    if provenance.get("commit") != inputs.expected_commit:
        raise BundleError(f"{where} commit differs from the expected release")
    if provenance.get("source_digest") != inputs.expected_source_digest:
        raise BundleError(f"{where} source digest differs from the expected release")
    if not isinstance(provenance.get("repo"), str) or not provenance["repo"].strip():
        raise BundleError(f"{where} repository identity is absent")
    if not isinstance(provenance.get("workflow_url"), str) or not provenance["workflow_url"].strip():
        raise BundleError(f"{where} must identify its successful source workflow")
    return provenance


def _candidate_metrics(value: Any, where: str) -> dict[str, Any]:
    metrics = _object(value, where)
    expected = {
        "asic_apd",
        "asic_area_um2",
        "asic_hold_slack_ns",
        "asic_hold_tns_ns",
        "asic_max_wire_length_um",
        "asic_power_w",
        "asic_setup_slack_ns",
        "asic_setup_tns_ns",
        "asic_utilization_pct",
        "asic_wire_length_threshold_um",
        "bytes",
    }
    if set(metrics) != expected:
        raise BundleError(f"{where} has an unexpected metric inventory")
    numeric = expected - {"bytes"}
    if any(
        type(metrics.get(name)) not in (int, float)
        or not math.isfinite(metrics[name])
        for name in numeric
    ):
        raise BundleError(f"{where} contains malformed numeric values")
    if type(metrics.get("bytes")) is not int or metrics["bytes"] <= 0:
        raise BundleError(f"{where} has an invalid generated-byte count")
    if any(
        (
            metrics["asic_apd"] <= 0,
            metrics["asic_area_um2"] <= 0,
            metrics["asic_power_w"] <= 0,
            metrics["asic_setup_slack_ns"] < 0,
            metrics["asic_setup_tns_ns"] < 0,
            metrics["asic_hold_slack_ns"] < 0,
            metrics["asic_hold_tns_ns"] < 0,
            not 0 < metrics["asic_utilization_pct"] <= 100,
            metrics["asic_wire_length_threshold_um"] != 440,
            not 0 <= metrics["asic_max_wire_length_um"] < 440,
        )
    ):
        raise BundleError(f"{where} fails the ASIC candidate metric contract")
    return metrics


def _validate_build_report(report: dict[str, Any], inputs: ReleaseInputs, where: str) -> None:
    if any(
        (
            report.get("schema") != 1,
            report.get("kind") != "build",
            report.get("arch") != "amd64",
            report.get("top") != TOP,
            report.get("design_sha256") != inputs.expected_design_sha256,
        )
    ):
        raise BundleError(f"{where} has an invalid native build identity")
    _provenance(report, where, inputs)
    if report.get("failures") != []:
        raise BundleError(f"{where} retains candidate-generation failures")
    selected = report.get("selected")
    if selected not in {"baseline", "circt-direct", "circt-shared"}:
        raise BundleError(f"{where} has an invalid selected ASIC representation")
    candidates = report.get("candidates")
    if not isinstance(candidates, list) or len(candidates) != 3:
        raise BundleError(f"{where} has an invalid ASIC candidate inventory")
    candidate_metrics: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(candidates):
        if (
            not isinstance(item, dict)
            or set(item) != {"metrics", "recipe", "rejected"}
            or item.get("rejected") is not None
            or item.get("recipe") not in {"baseline", "circt-direct", "circt-shared"}
            or item["recipe"] in candidate_metrics
        ):
            raise BundleError(f"{where} has a malformed ASIC candidate at index {index}")
        candidate_metrics[item["recipe"]] = _candidate_metrics(
            item.get("metrics"), f"{where} ASIC candidate {item['recipe']}"
        )
    if set(candidate_metrics) != {"baseline", "circt-direct", "circt-shared"}:
        raise BundleError(f"{where} ASIC candidate identities differ")
    selected_metrics = _candidate_metrics(
        report.get("selected_metrics"), f"{where} selected ASIC metrics"
    )
    baseline_metrics = _candidate_metrics(
        report.get("baseline_metrics"), f"{where} baseline ASIC metrics"
    )
    if (
        selected_metrics != candidate_metrics[selected]
        or baseline_metrics != candidate_metrics["baseline"]
    ):
        raise BundleError(f"{where} ASIC candidate metrics are not cross-bound")
    if selected_metrics["asic_utilization_pct"] >= ASIC_UTILIZATION_LIMIT_PCT:
        raise BundleError(f"{where} selected ASIC representation reaches the utilization cap")
    placed = _object(report.get("fpga_placed"), f"{where}.fpga_placed")
    expected = {
        "device": "up5k",
        "package": "sg48",
        "seed": FPGA_PLACEMENT_SEED,
        "device_logic_cells": FPGA_DEVICE_LOGIC_CELLS,
        "target_clock_mhz": FPGA_TARGET_CLOCK_MHZ,
        "placement_clock_mhz": FPGA_PLACEMENT_CLOCK_MHZ,
        "lut4_limit": FPGA_LUT4_LIMIT,
        "logic_cell_limit": FPGA_LOGIC_CELL_LIMIT,
    }
    if any(
        type(placed.get(key)) is not type(value) or placed.get(key) != value
        for key, value in expected.items()
    ):
        raise BundleError(f"{where} FPGA target parameters differ from the release contract")
    if placed.get("representation") != report.get("selected"):
        raise BundleError(f"{where} FPGA representation differs from the selected design")
    if "abc_sha256" in placed:
        raise BundleError(f"{where} retains obsolete abc.script evidence")
    lut4 = placed.get("lut4")
    logic_cells = placed.get("logic_cells")
    clock = placed.get("clock_mhz")
    if type(lut4) is not int or lut4 < 0 or lut4 >= FPGA_LUT4_LIMIT:
        raise BundleError(f"{where} does not meet the strict FPGA LUT limit")
    if (
        type(logic_cells) is not int
        or logic_cells < 0
        or logic_cells >= FPGA_LOGIC_CELL_LIMIT
    ):
        raise BundleError(f"{where} does not meet the strict FPGA logic-cell limit")
    if lut4 > logic_cells:
        raise BundleError(f"{where} has inconsistent FPGA resource accounting")
    if (
        type(clock) not in (int, float)
        or (type(clock) is float and not math.isfinite(clock))
        or clock < FPGA_PLACEMENT_CLOCK_MHZ
    ):
        raise BundleError(f"{where} does not meet the strict FPGA clock target")


def _validate_fpga(
    root: Path, strict_report: dict[str, Any], inputs: ReleaseInputs
) -> int:
    build = root / "build"
    if os.path.lexists(build / "abc.script"):
        raise BundleError("FPGA evidence retains obsolete abc.script")
    bitstream = _required_file(build / f"{TOP}.bin", "FPGA bitstream")
    generated = _required_file(root / "src" / "generated.v", "FPGA release RTL")
    placed = _object(strict_report["fpga_placed"], "FPGA strict report fpga_placed")
    if _hash_file(bitstream) != inputs.expected_fpga_sha256:
        raise BundleError("FPGA bitstream differs from the independently expected hash")
    if placed.get("bitstream_sha256") != inputs.expected_fpga_sha256:
        raise BundleError("FPGA strict report bitstream hash differs")
    if placed.get("bitstream_bytes") != bitstream.stat().st_size:
        raise BundleError("FPGA strict report bitstream size differs")
    if _hash_file(generated) != inputs.expected_design_sha256:
        raise BundleError("FPGA release RTL differs from the expected design")
    if placed.get("generated_sha256") != inputs.expected_design_sha256:
        raise BundleError("FPGA strict report design hash differs")
    hashed_files = {
        "wrapper_sha256": "wrap.v",
        "pcf_sha256": "fabricfox-v2.pcf",
        "preflight_sha256": "fpga-preflight.ys",
        "synthesis_script_sha256": "fpga.ys",
        "abc9_sha256": "abc9.script",
        "netlist_sha256": f"{TOP}.json",
        "asc_sha256": f"{TOP}.asc",
        "synth_log_sha256": "01-synth.log",
        "nextpnr_log_sha256": "02-nextpnr.log",
    }
    for field, filename in hashed_files.items():
        path = _required_file(build / filename, f"FPGA {filename}")
        if placed.get(field) != _hash_file(path):
            raise BundleError(f"FPGA strict report hash differs for {filename}")
    mapped = _load_json(
        _required_file(build / f"{TOP}.json", "FPGA mapped JSON netlist"),
        "FPGA mapped JSON netlist",
    )
    modules = mapped.get("modules") if isinstance(mapped, dict) else None
    module_names = [
        name
        for name in ("tt_fpga_top", r"\tt_fpga_top")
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
    if len(module_names) != 1 or designated_tops != module_names:
        raise BundleError("FPGA mapped JSON must contain exactly one tt_fpga_top module")
    module = modules[module_names[0]]
    top_attributes = module.get("attributes") if isinstance(module, dict) else None
    if (
        not isinstance(top_attributes, dict)
        or "blackbox" in top_attributes
        or "whitebox" in top_attributes
    ):
        raise BundleError("FPGA mapped tt_fpga_top is not the concrete selected top")
    cells = module.get("cells") if isinstance(module, dict) else None
    if not isinstance(cells, dict) or any(
        not isinstance(cell, dict) or not isinstance(cell.get("type"), str)
        for cell in cells.values()
    ):
        raise BundleError("FPGA mapped JSON contains malformed cells")
    cell_types = {cell["type"] for cell in cells.values()}
    if not cell_types <= FPGA_MAPPED_CELL_TYPES:
        raise BundleError("FPGA mapped JSON contains an unexpected mapped cell type")
    for cell in cells.values():
        cell_type = cell["type"]
        definition = modules.get(cell_type) if isinstance(modules, dict) else None
        if cell_type == "$scopeinfo" and definition is None:
            continue
        attributes = definition.get("attributes") if isinstance(definition, dict) else None
        blackbox = attributes.get("blackbox") if isinstance(attributes, dict) else None
        if not isinstance(blackbox, str) or re.fullmatch(r"0*1", blackbox) is None:
            raise BundleError(
                "FPGA mapped JSON retains a reachable non-primitive hierarchy cell"
            )
    mapped_lut4 = sum(cell["type"] == "SB_LUT4" for cell in cells.values())
    if mapped_lut4 != placed.get("lut4") or mapped_lut4 >= FPGA_LUT4_LIMIT:
        raise BundleError("FPGA mapped JSON does not meet the strict LUT4 contract")
    return mapped_lut4


def _validate_artifact_records(
    directory: Path, report: dict[str, Any], where: str
) -> set[str]:
    records = report.get("artifacts")
    if not isinstance(records, list) or not records:
        raise BundleError(f"{where} has no artifact inventory")
    observed: set[str] = set()
    for item in records:
        if (
            not isinstance(item, dict)
            or set(item) != {"bytes", "path", "sha256"}
            or type(item.get("bytes")) is not int
            or item["bytes"] < 0
            or SHA256_RE.fullmatch(str(item.get("sha256"))) is None
        ):
            raise BundleError(f"{where} contains a malformed artifact record")
        relative = _safe_relative(item["path"], f"{where} artifact path").as_posix()
        if relative in observed:
            raise BundleError(f"{where} contains a duplicate artifact path: {relative}")
        path = (directory / relative).resolve()
        try:
            path.relative_to(directory.resolve())
        except ValueError as exc:
            raise BundleError(f"{where} artifact escapes its evidence root: {relative}") from exc
        if path.is_symlink() or not path.is_file():
            raise BundleError(f"missing {where} artifact: {relative}")
        if item["bytes"] != path.stat().st_size or item["sha256"] != _hash_file(path):
            raise BundleError(f"{where} artifact differs from its report: {relative}")
        observed.add(relative)
    return observed


def _sdf_delay_arcs(text: str, where: str) -> Counter[tuple[str, str]]:
    """Return exact delay/timing groups, including payload and multiplicity."""

    arcs: Counter[tuple[str, str]] = Counter()
    stack: list[tuple[int, str]] = []
    token_pattern = re.compile(r"\s*([A-Za-z_][A-Za-z0-9_]*)")
    index = 0
    state = "normal"
    while index < len(text):
        character = text[index]
        following = text[index + 1] if index + 1 < len(text) else ""
        if state == "string":
            if character == "\\":
                index += 2
                continue
            if character == '"':
                state = "normal"
        elif state == "line-comment":
            if character == "\n":
                state = "normal"
        elif state == "block-comment":
            if character == "*" and following == "/":
                state = "normal"
                index += 2
                continue
        elif character == '"':
            state = "string"
        elif character == "/" and following == "/":
            state = "line-comment"
            index += 2
            continue
        elif character == "/" and following == "*":
            state = "block-comment"
            index += 2
            continue
        elif character == "(":
            token = token_pattern.match(text, index + 1)
            stack.append((index, token.group(1).upper() if token else ""))
        elif character == ")":
            if not stack:
                raise BundleError(f"unbalanced closing parenthesis in {where}")
            start, keyword = stack.pop()
            if keyword in EXPECTED_STOCK_SDF_GROUP_COUNTS:
                arcs[(keyword, text[start : index + 1])] += 1
        index += 1
    if state in {"string", "block-comment"} or stack:
        raise BundleError(f"unterminated or unbalanced {where}")
    return arcs


def _validate_report_envelope(
    directory: Path, report: dict[str, Any], description: str
) -> None:
    report_path = _required_file(directory / "report.json", f"{description} report")
    sidecar = _required_file(
        directory / "report.sha256", f"{description} report hash"
    )
    if report_path.read_bytes() != _canonical_json(report, pretty=True):
        raise BundleError(f"{description} report is not canonical JSON")
    if sidecar.read_text(encoding="utf-8") != f"{_hash_file(report_path)}  report.json\n":
        raise BundleError(f"{description} report hash sidecar differs")


def _validate_stock_sdf(directory: Path, report: dict[str, Any]) -> None:
    """Validate the nine unmodified SDF views emitted by stock LibreLane."""

    if any(
        (
            set(report)
            != {
                "artifacts",
                "corners",
                "kind",
                "pdk",
                "raw_inventory_contract",
                "schema",
                "status",
                "timing_authority",
                "top",
            },
            report.get("schema") != 1,
            report.get("kind") != "stock-sdf",
            report.get("status") != "hash-bound",
            report.get("timing_authority") != "OpenROAD.STAPostPNR",
            report.get("top") != TOP,
            report.get("pdk") != EXPECTED_BASE_PDK_METADATA,
            report.get("raw_inventory_contract")
            != EXPECTED_STOCK_SDF_GROUP_COUNTS,
        )
    ):
        raise BundleError("stock LibreLane SDF report failed its release contract")
    observed = _validate_artifact_records(directory, report, "stock LibreLane SDF")
    if observed != EXPECTED_STOCK_SDF_ARTIFACTS:
        raise BundleError("stock LibreLane SDF artifact inventory differs")
    actual = {
        relative for relative, _ in _walk_files(directory, "stock LibreLane SDF evidence")
    }
    if actual != EXPECTED_STOCK_SDF_ARTIFACTS | {"report.json", "report.sha256"}:
        raise BundleError("stock LibreLane SDF evidence tree differs")
    corners = _object(report.get("corners"), "stock LibreLane SDF corners")
    if set(corners) != EXPECTED_SDF_CORNERS:
        raise BundleError("stock LibreLane SDF corner inventory differs")
    for corner in sorted(EXPECTED_SDF_CORNERS):
        relative = f"sdf/{corner}/{TOP}__{corner}.sdf"
        path = _required_file(directory / relative, f"stock LibreLane SDF {corner}")
        record = _object(corners.get(corner), f"stock LibreLane SDF corner {corner}")
        if (
            record.get("artifact") != relative
            or record.get("bytes") != path.stat().st_size
            or record.get("sha256") != _hash_file(path)
            or record.get("raw_inventory") != EXPECTED_STOCK_SDF_GROUP_COUNTS
            or re.fullmatch(
                rf"55-openroad-stapostpnr/{re.escape(corner)}/"
                rf"{re.escape(TOP)}__{re.escape(corner)}\.sdf",
                str(record.get("source")),
            )
            is None
            or set(record)
            != {"artifact", "bytes", "raw_inventory", "sha256", "source"}
        ):
            raise BundleError(f"stock LibreLane SDF identity differs at {corner}")
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeError as exc:
            raise BundleError(f"stock LibreLane SDF is not UTF-8 at {corner}") from exc
        arcs = _sdf_delay_arcs(text, f"stock LibreLane SDF {corner}")
        group_counts = Counter(kind for kind, _ in arcs.elements())
        if (
            not text.startswith("(DELAYFILE\n")
            or text.count(f'(DESIGN "{TOP}")') != 1
            or dict(group_counts) != EXPECTED_STOCK_SDF_GROUP_COUNTS
        ):
            raise BundleError(f"stock LibreLane SDF structure differs at {corner}")
    _validate_report_envelope(directory, report, "stock LibreLane SDF")


def _load_stock_metrics(path: Path) -> dict[str, Any]:
    """Load raw LibreLane metrics while admitting only its timing +Infinity values."""

    path = _required_file(path, "stock LibreLane final metrics")
    positive_infinity = object()

    def parse_constant(token: str) -> object:
        if token != "Infinity":
            raise BundleError(f"stock LibreLane metrics contain forbidden {token}")
        return positive_infinity

    try:
        raw = json.loads(
            path.read_bytes(),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=parse_constant,
            parse_float=_parse_finite_float,
        )
    except BundleError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BundleError(f"cannot parse stock LibreLane final metrics {path}: {exc}") from exc
    metrics = _object(raw, "stock LibreLane final metrics")
    for name, value in metrics.items():
        if value is positive_infinity and re.fullmatch(
            r"timing__setup_r2r__ws(?:__corner:[A-Za-z0-9_]+)?", name
        ) is None:
            raise BundleError(
                f"stock LibreLane metrics contain unexpected +Infinity at {name}"
            )
        if isinstance(value, float) and not math.isfinite(value):
            raise BundleError(f"stock LibreLane metrics contain non-finite {name}")
    return metrics


def _validate_stock_netgen_clean_result(raw: Any) -> int:
    """Mirror the producer's exact pinned Netgen comparison inventory and content."""

    if not isinstance(raw, list) or not raw:
        raise BundleError("stock Netgen LVS result is empty or malformed")
    full_keys = {"badelements", "badnets", "devices", "name", "nets", "pins"}
    pins_only_keys = {"pins"}
    names: set[str] = set()
    top_indices: list[int] = []
    pins_only_count = 0
    full_count = 0
    observed_full = False
    special_cells: dict[str, dict[str, Any]] = {}
    for index, value in enumerate(raw):
        record = _object(value, f"stock Netgen LVS result record {index}")
        if set(record) == pins_only_keys and not observed_full:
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
                raise BundleError(f"stock Netgen pins record {index} is not clean")
            continue
        if set(record) != full_keys:
            raise BundleError(f"stock Netgen comparison record {index} schema differs")
        full_count += 1
        observed_full = True
        pair = record["name"]
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or not all(isinstance(name, str) and name for name in pair)
            or pair[0] != pair[1]
            or pair[0] in names
        ):
            raise BundleError(f"stock Netgen comparison record {index} has invalid names")
        name = pair[0]
        names.add(name)
        if name == TOP:
            top_indices.append(index)
        elif not name.startswith("sky130_fd_sc_hd__"):
            raise BundleError(
                f"stock Netgen comparison record {index} has an unexpected cell"
            )
        if record["badnets"] != [] or record["badelements"] != []:
            raise BundleError(f"stock Netgen comparison record {index} is not clean")
        nets = record["nets"]
        if (
            not isinstance(nets, list)
            or len(nets) != 2
            or any(type(count) is not int or count <= 0 for count in nets)
            or nets[0] != nets[1]
        ):
            raise BundleError(f"stock Netgen comparison record {index} has unequal nets")
        for field in ("devices", "pins"):
            values = record[field]
            if (
                not isinstance(values, list)
                or len(values) != 2
                or not all(isinstance(side, list) for side in values)
                or values[0] != values[1]
            ):
                raise BundleError(
                    f"stock Netgen comparison record {index} has unequal {field}"
                )
            side = values[0]
            if field == "pins" and (
                not side
                or any(not isinstance(pin, str) or not pin for pin in side)
                or len(set(side)) != len(side)
            ):
                raise BundleError(
                    f"stock Netgen comparison record {index} has invalid pins"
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
                raise BundleError(
                    f"stock Netgen comparison record {index} has invalid devices"
                )
        if name in EXPECTED_NETGEN_SPECIAL_CELLS:
            special_cells[name] = record
    if (
        len(raw) != EXPECTED_NETGEN_RECORD_COUNT
        or pins_only_count != EXPECTED_NETGEN_PINS_ONLY_RECORD_COUNT
        or full_count != EXPECTED_NETGEN_FULL_RECORD_COUNT
    ):
        raise BundleError(
            "stock Netgen result record inventory differs: "
            f"observed={len(raw)}/{pins_only_count}/{full_count}"
        )
    if not observed_full or top_indices != [len(raw) - 1]:
        raise BundleError("stock Netgen result lacks one final top comparison")
    if set(special_cells) != set(EXPECTED_NETGEN_SPECIAL_CELLS):
        raise BundleError("stock Netgen result lacks exact decap/diode comparisons")
    for name, expected in EXPECTED_NETGEN_SPECIAL_CELLS.items():
        record = special_cells[name]
        if (
            record["devices"] != [expected["devices"], expected["devices"]]
            or record["nets"] != [expected["nets"], expected["nets"]]
            or record["pins"] != [expected["pins"], expected["pins"]]
        ):
            raise BundleError(
                f"stock Netgen {name} comparison differs from the pinned model"
            )
    return len(raw)


def _read_stock_provenance_text(path: Path, description: str) -> str:
    path = _required_file(path, description)
    try:
        text = path.read_bytes().decode("utf-8")
    except UnicodeError as exc:
        raise BundleError(f"{description} is not UTF-8") from exc
    if "\x00" in text:
        raise BundleError(f"{description} contains a NUL byte")
    return text


def _stock_librelane_root(value: object, suffix: str, description: str) -> str:
    if (
        not isinstance(value, str)
        or not value.startswith("/")
        or ".." in PurePosixPath(value).parts
        or not value.endswith(suffix)
    ):
        raise BundleError(f"{description} path differs")
    return value[: -len(suffix)]


def _stock_single_command(path: Path, description: str) -> list[str]:
    lines = _read_stock_provenance_text(path, description).splitlines()
    if len(lines) != 1 or not lines[0]:
        raise BundleError(f"{description} must contain exactly one command")
    try:
        return shlex.split(lines[0], posix=True)
    except ValueError as exc:
        raise BundleError(f"{description} is not a valid shell command") from exc


def _stock_env_value(text: str, name: str, description: str) -> str:
    matches = re.findall(rf"(?m)^set ::env\({re.escape(name)}\) (.+)$", text)
    if len(matches) != 1:
        raise BundleError(f"{description} must set {name} exactly once")
    return matches[0]


def _validate_stock_lvs_raw_provenance(
    directory: Path, report: dict[str, Any], lvs: dict[str, Any]
) -> None:
    """Reconstruct the archived stock GDS-to-SPICE-to-powered-netlist LVS chain."""

    provenance_root = directory / "provenance"
    roots = {
        label: provenance_root / label for label in EXPECTED_STOCK_LVS_STAGES
    }
    configs = {
        label: _object(
            _load_json(root / "config.json", f"stock {label} configuration"),
            f"stock {label} configuration",
        )
        for label, root in roots.items()
    }
    for label, (_, step, _) in EXPECTED_STOCK_LVS_STAGES.items():
        if configs[label].get("meta") != {
            "librelane_version": "3.0.5",
            "step": step,
        }:
            raise BundleError(f"stock LibreLane configuration identity differs for {label}")

    pdk_root = (
        "/workspace/build/gds/pdk/ciel/sky130/versions/"
        + EXPECTED_BASE_PDK_METADATA["PDK_VERSION"]
    )
    for label, config in configs.items():
        if config.get("PDK") != "sky130A" or config.get("PDK_ROOT") != pdk_root:
            raise BundleError(f"stock LibreLane PDK configuration differs for {label}")
    extraction_config = configs["spice_extraction"]
    if (
        extraction_config.get("MAGIC_EXT_ABSTRACT") is not False
        or extraction_config.get("MAGIC_EXT_ABSTRACT_CELLS") is not None
        or extraction_config.get("MAGIC_EXT_SHORT_RESISTOR") is not False
        or extraction_config.get("MAGIC_EXT_UNIQUE") != "all"
        or extraction_config.get("MAGIC_EXT_USE_GDS") is not True
    ):
        raise BundleError("stock Magic extraction configuration differs")
    lvs_config = configs["lvs"]
    if (
        lvs_config.get("LVS_IGNORE_CELLS") is not None
        or lvs_config.get("LVS_FLATTEN_CELLS") not in (None, [])
        or lvs_config.get("LVS_INCLUDE_MARCO_NETLISTS") is not False
        or lvs_config.get("SPICE_MODELS") not in (None, [])
        or lvs_config.get("EXTRA_SPICE_MODELS") not in (None, [])
        or lvs_config.get("PAD_SPICE_MODELS") not in (None, [])
    ):
        raise BundleError("stock Netgen LVS configuration differs")
    model_root = f"{pdk_root}/sky130A/libs.ref/sky130_fd_sc_hd/spice"
    configured_models = lvs_config.get("CELL_SPICE_MODELS")
    expected_models = [
        f"{model_root}/{name}" for name, _ in EXPECTED_STOCK_LVS_MODELS
    ]
    pdk_setup = f"{pdk_root}/sky130A/libs.tech/netgen/sky130A_setup.tcl"
    if (
        configured_models != expected_models
        or lvs_config.get("NETGEN_SETUP") != pdk_setup
    ):
        raise BundleError("stock Netgen model/setup configuration differs")

    states = {
        "fill_in": _load_librelane_state_json(
            roots["fill_insertion"] / "state_in.json",
            "stock fill-insertion input state",
            EXPECTED_FILL_STATE_INFINITY_KEYS,
        ),
        "fill_out": _load_librelane_state_json(
            roots["fill_insertion"] / "state_out.json",
            "stock fill-insertion output state",
            EXPECTED_FILL_STATE_INFINITY_KEYS,
        ),
        "extraction_in": _load_librelane_state_json(
            roots["spice_extraction"] / "state_in.json",
            "stock Magic extraction input state",
            EXPECTED_SIGNOFF_STATE_INFINITY_KEYS,
        ),
        "extraction_out": _load_librelane_state_json(
            roots["spice_extraction"] / "state_out.json",
            "stock Magic extraction output state",
            EXPECTED_SIGNOFF_STATE_INFINITY_KEYS,
        ),
        "lvs_in": _load_librelane_state_json(
            roots["lvs"] / "state_in.json",
            "stock Netgen LVS input state",
            EXPECTED_SIGNOFF_STATE_INFINITY_KEYS,
        ),
        "lvs_out": _load_librelane_state_json(
            roots["lvs"] / "state_out.json",
            "stock Netgen LVS output state",
            EXPECTED_SIGNOFF_STATE_INFINITY_KEYS,
        ),
    }
    raw_fill_nl = states["fill_in"].get("nl")
    if not isinstance(raw_fill_nl, str):
        raise BundleError("stock LibreLane fill-input netlist path is malformed")
    raw_fill_path = PurePosixPath(raw_fill_nl)
    if (
        not raw_fill_path.is_absolute()
        or raw_fill_path.as_posix() != raw_fill_nl
        or ".." in raw_fill_path.parts
        or raw_fill_path.name != f"{TOP}.nl.v"
        or raw_fill_path.parent.name != "44-openroad-detailedrouting"
        or raw_fill_path.parent.parent.name != "wokwi"
        or raw_fill_path.parent.parent.parent.name != "runs"
    ):
        raise BundleError("stock LibreLane fill-input netlist path is not canonical")
    run_root = raw_fill_path.parent.parent.as_posix()
    fill_input = {
        "gds": None,
        "nl": f"{run_root}/44-openroad-detailedrouting/{TOP}.nl.v",
        "pnl": f"{run_root}/44-openroad-detailedrouting/{TOP}.pnl.v",
        "spice": None,
    }
    fill_output = {
        "gds": None,
        "nl": f"{run_root}/52-openroad-fillinsertion/{TOP}.nl.v",
        "pnl": f"{run_root}/52-openroad-fillinsertion/{TOP}.pnl.v",
        "spice": None,
    }
    extraction_input = {
        "gds": f"{run_root}/57-magic-streamout/{TOP}.gds",
        "nl": fill_output["nl"],
        "pnl": fill_output["pnl"],
        "spice": None,
    }
    extraction_output = {
        **extraction_input,
        "spice": f"{run_root}/68-magic-spiceextraction/{TOP}.spice",
    }
    expected_state_views = {
        "fill_in": fill_input,
        "fill_out": fill_output,
        "extraction_in": extraction_input,
        "extraction_out": extraction_output,
        "lvs_in": extraction_output,
        "lvs_out": extraction_output,
    }
    for label, expected in expected_state_views.items():
        observed = {name: states[label].get(name) for name in expected}
        if observed != expected:
            raise BundleError(f"stock LibreLane state binding differs for {label}")
    if (
        _object(report.get("final_logical_netlist"), "stock logical record").get(
            "run_path"
        )
        != f"52-openroad-fillinsertion/{TOP}.nl.v"
        or _object(report.get("final_powered_netlist"), "stock powered record").get(
            "run_path"
        )
        != f"52-openroad-fillinsertion/{TOP}.pnl.v"
        or _object(report.get("layout_spice"), "stock layout-SPICE record").get(
            "run_path"
        )
        != f"68-magic-spiceextraction/{TOP}.spice"
    ):
        raise BundleError("stock LibreLane report paths are not bound to raw states")
    state_lvs_metrics = _object(
        states["lvs_out"].get("metrics"), "stock Netgen output-state metrics"
    )
    reported_lvs_metrics = _object(
        report.get("metrics"), "stock Netgen reported metrics"
    )
    if reported_lvs_metrics != {
        name: state_lvs_metrics.get(name) for name in EXPECTED_LVS_METRICS
    }:
        raise BundleError("stock Netgen metrics are not bound to its output state")

    extraction_env = _read_stock_provenance_text(
        roots["spice_extraction"] / "_env.tcl",
        "stock Magic extraction environment",
    )
    if (
        _stock_env_value(
            extraction_env, "CURRENT_GDS", "stock Magic extraction environment"
        )
        != extraction_input["gds"]
        or _stock_env_value(
            extraction_env, "SAVE_SPICE", "stock Magic extraction environment"
        )
        != extraction_output["spice"]
    ):
        raise BundleError("stock Magic extraction environment binding differs")
    lvs_env = _read_stock_provenance_text(
        roots["lvs"] / "_env.tcl", "stock Netgen LVS environment"
    )
    expected_lvs_env = {
        "CURRENT_PNL": extraction_output["pnl"],
        "CURRENT_SPICE": extraction_output["spice"],
        "NETGEN_SETUP": pdk_setup,
    }
    if any(
        _stock_env_value(lvs_env, name, "stock Netgen LVS environment") != value
        for name, value in expected_lvs_env.items()
    ):
        raise BundleError("stock Netgen LVS environment binding differs")

    fill_command = _stock_single_command(
        roots["fill_insertion"] / "COMMANDS", "stock fill-insertion command"
    )
    extraction_command = _stock_single_command(
        roots["spice_extraction"] / "COMMANDS", "stock Magic extraction command"
    )
    lvs_command = _stock_single_command(
        roots["lvs"] / "COMMANDS", "stock Netgen LVS command"
    )
    if (
        len(fill_command) != 6
        or fill_command[:4] != ["openroad", "-exit", "-no_splash", "-metrics"]
        or fill_command[4]
        != f"{run_root}/52-openroad-fillinsertion/or_metrics_out.json"
        or len(extraction_command) != 6
        or extraction_command[:4] != ["magic", "-dnull", "-noconsole", "-rcfile"]
        or extraction_command[4]
        != f"{pdk_root}/sky130A/libs.tech/magic/sky130A.magicrc"
        or lvs_command
        != [
            "netgen",
            "-batch",
            "source",
            f"{run_root}/70-netgen-lvs/lvs_script.lvs",
        ]
    ):
        raise BundleError("stock LibreLane raw command chain differs")
    librelane_roots = {
        _stock_librelane_root(
            fill_command[5],
            "/librelane/scripts/openroad/fill.tcl",
            "stock fill-insertion script",
        ),
        _stock_librelane_root(
            extraction_command[5],
            "/librelane/scripts/magic/wrapper.tcl",
            "stock Magic wrapper script",
        ),
        _stock_librelane_root(
            lvs.get("setup_path"),
            "/librelane/scripts/netgen/setup.tcl",
            "stock Netgen setup script",
        ),
    }
    if len(librelane_roots) != 1:
        raise BundleError("stock LibreLane raw commands use different installations")

    setup_path = str(lvs["setup_path"])
    result_path = f"{run_root}/70-netgen-lvs/reports/lvs.netgen.rpt"
    expected_script_lines = [
        f"set circuit1 [readnet spice {extraction_output['spice']}]",
        "set circuit2 [readnet verilog /dev/null]",
    ]
    for model in expected_models:
        expected_script_lines.extend(
            (
                f'''puts "Reading SPICE netlist file '{model}'..."''',
                f"readnet spice {model} $circuit2",
            )
        )
    expected_script_lines.extend(
        (
            f'''puts "Reading Verilog netlist file '{extraction_output['pnl']}'..."''',
            f"readnet verilog {extraction_output['pnl']} $circuit2",
            f'lvs "$circuit1 {TOP}" "$circuit2 {TOP}" {setup_path} '
            f"{result_path} -blackbox -json",
        )
    )
    script_text = _read_stock_provenance_text(
        directory / "netgen/lvs_script.lvs", "stock generated Netgen LVS script"
    )
    if script_text.splitlines() != expected_script_lines:
        raise BundleError("stock generated Netgen LVS script input chain differs")


def _validate_stock_pdk_view_evidence(directory: Path, report: dict[str, Any]) -> None:
    """Hash all five formerly overlaid views from archived untouched PDK bytes."""

    records: dict[str, dict[str, Any]] = {}
    for artifact, identity in EXPECTED_STOCK_PDK_VIEW_FILES.items():
        path = _required_file(directory / artifact, f"archived stock PDK view {artifact}")
        digest = _hash_file(path)
        if path.stat().st_size != identity["bytes"] or digest != identity["sha256"]:
            raise BundleError(f"archived stock PDK view bytes differ: {artifact}")
        records[artifact] = {
            "artifact": artifact,
            "bytes": identity["bytes"],
            "pdk_path": identity["pdk_path"],
            "sha256": digest,
        }

    expected = {
        "CELL_LEFS": [
            records["pdk-views/lef/sky130_ef_sc_hd.lef"],
            records["pdk-views/lef/sky130_fd_sc_hd.lef"],
        ],
        "TECH_LEFS": {
            corner: records[
                "pdk-views/techlef/"
                f"sky130_fd_sc_hd__{corner.removesuffix('_*')}.tlef"
            ]
            for corner in ("max_*", "min_*", "nom_*")
        },
    }
    if report.get("pdk_views") != expected:
        raise BundleError("stock LibreLane archived PDK view report differs")


def _validate_stock_lvs(
    directory: Path, report: dict[str, Any], inputs: ReleaseInputs
) -> None:
    """Validate untouched stock LibreLane LVS, DRC, XOR, and timing evidence."""

    expected_keys = {
        "artifacts",
        "binding",
        "final_gds_sha256",
        "final_logical_netlist",
        "final_powered_netlist",
        "ignored_cells",
        "kind",
        "layout_spice",
        "lvs",
        "metrics",
        "metrics_artifact",
        "pdk",
        "pdk_model_inventory",
        "pdk_netgen_setup",
        "pdk_views",
        "schema",
        "status",
        "step_provenance",
        "top",
    }
    if any(
        (
            set(report) != expected_keys,
            report.get("schema") != 1,
            report.get("kind") != "stock-lvs",
            report.get("status") != "matched",
            report.get("top") != TOP,
            report.get("pdk") != EXPECTED_BASE_PDK_METADATA,
            report.get("final_gds_sha256") != inputs.expected_gds_sha256,
            report.get("ignored_cells") != [],
            report.get("metrics_artifact") != "final/metrics.json",
            report.get("binding")
            != {
                "final_gds_to_layout_spice": "verified",
                "final_logical_and_powered_sibling_views": "verified",
                "final_powered_netlist_to_circuit2": "verified",
                "final_powered_netlist_to_submission": "verified",
                "layout_spice_to_circuit1": "verified",
            },
        )
    ):
        raise BundleError("stock LibreLane signoff report failed its release contract")
    observed = _validate_artifact_records(directory, report, "stock LibreLane signoff")
    if observed != EXPECTED_STOCK_LVS_ARTIFACTS:
        raise BundleError("stock LibreLane signoff artifact inventory differs")
    actual = {
        relative
        for relative, _ in _walk_files(directory, "stock LibreLane signoff evidence")
    }
    if actual != EXPECTED_STOCK_LVS_ARTIFACTS | {"report.json", "report.sha256"}:
        raise BundleError("stock LibreLane signoff evidence tree differs")
    _validate_stock_pdk_view_evidence(directory, report)

    logical_path = _required_file(
        directory / f"final/{TOP}.nl.v", "stock LibreLane final logical netlist"
    )
    powered_path = _required_file(
        directory / f"final/{TOP}.pnl.v", "stock LibreLane final powered netlist"
    )
    expected_views = (
        (
            "final_logical_netlist",
            logical_path,
            f"final/{TOP}.nl.v",
        ),
        (
            "final_powered_netlist",
            powered_path,
            f"final/{TOP}.pnl.v",
        ),
    )
    for field, path, relative in expected_views:
        record = _object(report.get(field), f"stock LibreLane {field}")
        ordinal = record.get("ordinal")
        suffix = "nl" if field == "final_logical_netlist" else "pnl"
        if (
            set(record) != {"artifact", "ordinal", "run_path", "sha256", "step"}
            or record.get("artifact") != relative
            or record.get("sha256") != _hash_file(path)
            or record.get("step") != "OpenROAD.FillInsertion"
            or ordinal != 52
            or record.get("run_path")
            != f"52-openroad-fillinsertion/{TOP}.{suffix}.v"
        ):
            raise BundleError(f"stock LibreLane {field} identity differs")

    metrics = _load_stock_metrics(directory / "final/metrics.json")
    missing = EXPECTED_STOCK_SIGNOFF_METRICS - set(metrics)
    if missing or any(type(metrics[name]) not in (int, float) or metrics[name] != 0 for name in EXPECTED_STOCK_SIGNOFF_METRICS):
        raise BundleError(
            f"stock LibreLane signoff metrics are not clean; missing={sorted(missing)!r}"
        )
    corner_zero_suffixes = (
        "design__max_cap_violation__count__corner:",
        "design__max_fanout_violation__count__corner:",
        "design__max_slew_violation__count__corner:",
        "timing__hold_vio__count__corner:",
        "timing__setup_vio__count__corner:",
    )
    for corner in EXPECTED_SDF_CORNERS:
        for prefix in corner_zero_suffixes:
            name = prefix + corner
            if type(metrics.get(name)) not in (int, float) or metrics[name] != 0:
                raise BundleError(f"stock LibreLane timing metric is not clean: {name}")
    if metrics.get("flow__errors__count") != 0:
        raise BundleError("stock LibreLane flow reports errors")
    if report.get("metrics") != {
        name: metrics.get(name) for name in EXPECTED_LVS_METRICS
    }:
        raise BundleError("stock LibreLane LVS metrics are not bound to final metrics")

    lvs = _object(report.get("lvs"), "stock LibreLane LVS record")
    expected_lvs_keys = {
        "diagnostic_audit",
        "result_json_artifact",
        "result_json_sha256",
        "result_record_count",
        "result_report_artifact",
        "result_report_sha256",
        "script_artifact",
        "script_sha256",
        "setup_path",
        "setup_sha256",
        "step",
    }
    result_json = directory / "netgen/lvs.netgen.json"
    result_report = directory / "netgen/lvs.netgen.rpt"
    script_path = directory / "netgen/lvs_script.lvs"
    if (
        set(lvs) != expected_lvs_keys
        or lvs.get("result_json_artifact") != "netgen/lvs.netgen.json"
        or lvs.get("result_report_artifact") != "netgen/lvs.netgen.rpt"
        or lvs.get("result_json_sha256") != _hash_file(result_json)
        or lvs.get("result_report_sha256") != _hash_file(result_report)
        or lvs.get("script_artifact") != "netgen/lvs_script.lvs"
        or lvs.get("script_sha256") != _hash_file(script_path)
        or lvs.get("step") != "Netgen.LVS"
        or not str(lvs.get("setup_path", "")).endswith(
            "/librelane/scripts/netgen/setup.tcl"
        )
        or lvs.get("setup_sha256")
        != EXPECTED_STOCK_LVS_LIBRELANE_SETUP_SHA256
    ):
        raise BundleError("stock LibreLane LVS producer identity differs")
    diagnostic_audit = _object(
        lvs.get("diagnostic_audit"), "stock LibreLane LVS diagnostic audit"
    )
    expected_netgen_diagnostics = [
        *EXPECTED_NETGEN_NAMESPACE_WARNINGS,
        EXPECTED_LVS_MIXED_FORMAT_WARNING,
        EXPECTED_LVS_MIXED_FORMAT_WARNING,
    ]
    if (
        diagnostic_audit.get("disposition")
        != "accepted-pinned-stock-netgen-diagnostics"
        or diagnostic_audit.get("expected_count") != len(expected_netgen_diagnostics)
        or diagnostic_audit.get("expected_lines") != expected_netgen_diagnostics
        or diagnostic_audit.get("unexpected_count") != 0
        or SHA256_RE.fullmatch(str(diagnostic_audit.get("log_sha256"))) is None
        or set(diagnostic_audit)
        != {
            "disposition",
            "expected_count",
            "expected_lines",
            "log_sha256",
            "unexpected_count",
        }
    ):
        raise BundleError("stock LibreLane LVS diagnostic audit differs")
    raw_result = _load_json(
        result_json, "stock Netgen LVS JSON result"
    )
    if lvs.get("result_record_count") != _validate_stock_netgen_clean_result(raw_result):
        raise BundleError("stock Netgen LVS record count differs")
    try:
        text = result_report.read_text(encoding="utf-8")
    except UnicodeError as exc:
        raise BundleError("stock Netgen LVS text report is not UTF-8") from exc
    if text.count("Final result: Circuits match uniquely.") != 1:
        raise BundleError("stock Netgen LVS text report does not record a unique match")

    layout = _object(report.get("layout_spice"), "stock LibreLane layout SPICE")
    layout_path = directory / "layout.spice"
    if (
        set(layout) != {"artifact", "run_path", "sha256", "step"}
        or layout.get("artifact") != "layout.spice"
        or layout.get("sha256") != _hash_file(layout_path)
        or layout.get("step") != "Magic.SpiceExtraction"
        or re.fullmatch(
            rf"68-magic-spiceextraction/{re.escape(TOP)}\.spice",
            str(layout.get("run_path")),
        )
        is None
    ):
        raise BundleError("stock LibreLane layout-SPICE provenance differs")
    models = report.get("pdk_model_inventory")
    if not isinstance(models, list) or len(models) != len(EXPECTED_STOCK_LVS_MODELS):
        raise BundleError("stock LibreLane PDK model inventory differs")
    for ordinal, (value, expected) in enumerate(
        zip(models, EXPECTED_STOCK_LVS_MODELS, strict=True)
    ):
        name, expected_sha256 = expected
        record = _object(value, f"stock LibreLane PDK model {ordinal}")
        if record != {
            "name": name,
            "ordinal": ordinal,
            "sha256": expected_sha256,
        }:
            raise BundleError(f"stock LibreLane PDK model differs at {ordinal}")
    pdk_setup = _object(
        report.get("pdk_netgen_setup"), "stock LibreLane Netgen PDK setup"
    )
    if (
        pdk_setup.get("pdk_path")
        != "sky130A/libs.tech/netgen/sky130A_setup.tcl"
        or pdk_setup.get("sha256") != EXPECTED_STOCK_LVS_PDK_SETUP_SHA256
        or set(pdk_setup) != {"pdk_path", "sha256"}
    ):
        raise BundleError("stock LibreLane Netgen PDK setup differs")
    provenance = _object(
        report.get("step_provenance"), "stock LibreLane step provenance"
    )
    if set(provenance) != set(EXPECTED_STOCK_LVS_STAGES):
        raise BundleError("stock LibreLane step-provenance stages differ")
    ordinals: list[int] = []
    for label, (expected_ordinal, step, names) in EXPECTED_STOCK_LVS_STAGES.items():
        stage = _object(provenance[label], f"stock LibreLane provenance {label}")
        ordinal = stage.get("ordinal")
        records = stage.get("artifacts")
        if (
            set(stage) != {"artifacts", "ordinal", "step"}
            or stage.get("step") != step
            or ordinal != expected_ordinal
            or not isinstance(records, list)
            or len(records) != len(names)
        ):
            raise BundleError(f"stock LibreLane provenance differs for {label}")
        for record, name in zip(records, names, strict=True):
            source = directory / f"provenance/{label}/{name}"
            if (
                not isinstance(record, dict)
                or set(record) != {"name", "sha256"}
                or record.get("name") != name
                or record.get("sha256") != _hash_file(source)
            ):
                raise BundleError(
                    f"stock LibreLane provenance artifact differs for {label}/{name}"
                )
        ordinals.append(ordinal)
    if ordinals != sorted(ordinals) or len(set(ordinals)) != len(ordinals):
        raise BundleError("stock LibreLane step-provenance ordering differs")
    _validate_stock_lvs_raw_provenance(directory, report, lvs)
    _validate_report_envelope(directory, report, "stock LibreLane signoff")


def _diagnostic_candidate_lines(text: str) -> list[str]:
    """Mirror the frozen producer's candidate selection for raw step logs."""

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


def _read_diagnostic_log(path: Path, description: str) -> str:
    path = _required_file(path, description)
    try:
        data = path.read_bytes()
    except (OSError, UnicodeError) as exc:
        raise BundleError(f"cannot read {description} {path}: {exc}") from exc
    if data.startswith(b"\xef\xbb\xbf") or b"\x00" in data:
        raise BundleError(f"noncanonical {description}: {path}")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise BundleError(f"cannot decode {description} {path}: {exc}") from exc


def _validate_magic_extraction_feedback(directory: Path) -> dict[str, Any]:
    """Independently bind Magic's text boxes to its exact structured XML feedback."""

    text_path = _required_file(directory / "feedback.txt", "Magic text feedback")
    xml_path = _required_file(directory / "feedback.xml", "Magic XML feedback")
    if text_path.stat().st_size >= 65536 or xml_path.stat().st_size >= 65536:
        raise BundleError("Magic extraction feedback is unreasonably large")

    feedback_text = _read_diagnostic_log(text_path, "Magic text feedback")
    position = 0
    boxes: list[tuple[int, int, int, int]] = []
    for _, description in EXPECTED_MAGIC_FEEDBACK:
        match = re.match(
            r"box (-?\d+) (-?\d+) (-?\d+) (-?\d+)\n",
            feedback_text[position:],
        )
        if match is None:
            raise BundleError("Magic text feedback schema differs")
        box = tuple(int(value) for value in match.groups())
        if not (box[0] < box[2] and box[1] < box[3]):
            raise BundleError("Magic text feedback has a degenerate box")
        boxes.append(box)
        position += match.end()
        command = f'feedback add "{description}" pale\n'
        if not feedback_text.startswith(command, position):
            raise BundleError("Magic text feedback content differs")
        position += len(command)
    if position != len(feedback_text):
        raise BundleError("Magic text feedback has extra content")

    feedback_xml = _read_diagnostic_log(xml_path, "Magic XML feedback")
    upper_xml = feedback_xml.upper()
    if "\r" in feedback_xml or any(
        token in upper_xml for token in ("<!DOCTYPE", "<!ENTITY", "<![CDATA[", "<!--")
    ):
        raise BundleError("Magic XML feedback contains an unsafe declaration")
    xml_without_declaration = re.sub(
        r"\A<\?xml\s+version=(['\"])1\.0\1\s+encoding=(['\"])utf-?8\2\?>\n?",
        "",
        feedback_xml,
        count=1,
        flags=re.IGNORECASE,
    )
    if "<?" in xml_without_declaration or "<!" in xml_without_declaration:
        raise BundleError("Magic XML feedback contains an unexpected declaration")
    try:
        root = ET.fromstring(feedback_xml)
    except ET.ParseError as exc:
        raise BundleError("Magic XML feedback is malformed") from exc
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
        raise BundleError("Magic XML feedback root structure differs")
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
        or cells[0][0].text != TOP
    ):
        raise BundleError("Magic XML feedback top-cell identity differs")
    if len(categories) != 3 or len(items) != 3:
        raise BundleError("Magic XML feedback category/item count differs")

    polygon_pattern = re.compile(
        r"polygon: \(([-0-9.]+),([-0-9.]+);([-0-9.]+),([-0-9.]+);"
        r"([-0-9.]+),([-0-9.]+);([-0-9.]+),([-0-9.]+)\)"
    )
    category_records: list[dict[str, Any]] = []
    die_x0, die_y0, die_x1, die_y1 = (
        Decimal(value) / 1000 for value in TT_DIE_BBOX_DBU
    )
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
            raise BundleError(f"Magic XML feedback category differs at index {index}")
        if (
            item.tag != "item"
            or item.attrib
            or [child.tag for child in item]
            != ["cell", "category", "visited", "multiplicity", "values"]
            or any(child.attrib for child in item)
            or item[0].text != TOP
            or item[1].text != f"'{expected_name}'"
            or item[2].text != "false"
            or item[3].text != "1"
            or any(len(child) for child in item[:4])
            or len(item[4]) != 2
            or [child.tag for child in item[4]] != ["value", "value"]
            or any(child.attrib or len(child) for child in item[4])
            or item[4][1].text != "text: 'None'"
        ):
            raise BundleError(f"Magic XML feedback item differs at index {index}")
        polygon_match = polygon_pattern.fullmatch(item[4][0].text or "")
        if polygon_match is None:
            raise BundleError(f"Magic XML feedback polygon differs at index {index}")
        try:
            coordinates = tuple(Decimal(value) for value in polygon_match.groups())
        except InvalidOperation as exc:
            raise BundleError(f"Magic XML feedback polygon is invalid at index {index}") from exc
        if not all(value.is_finite() for value in coordinates):
            raise BundleError(f"Magic XML feedback polygon is non-finite at index {index}")
        x0, y0, x1, y1 = (Decimal(value) / 200 for value in box)
        expected_coordinates = (x0, y0, x1, y0, x1, y1, x0, y1)
        if coordinates != expected_coordinates or not (x0 < x1 and y0 < y1):
            raise BundleError(f"Magic text/XML feedback geometry differs at index {index}")
        if not all(
            die_x0 <= x <= die_x1 and die_y0 <= y <= die_y1
            for x, y in zip(coordinates[0::2], coordinates[1::2], strict=True)
        ):
            raise BundleError(
                f"Magic feedback polygon lies outside the {TT_TILE_ALLOCATION} die "
                f"at index {index}"
            )
        category_records.append(
            {
                "description": description,
                "item_count": 1,
                "multiplicity": 1,
                "name": expected_name,
            }
        )

    return {
        "artifacts": [
            {"path": path.name, **_record(path)} for path in (text_path, xml_path)
        ],
        "categories": category_records,
        "category_count": 3,
        "item_count": 3,
        "status": "accepted-exact",
        "top": TOP,
        "total_multiplicity": 3,
    }


def _stock_diagnostic_specifications() -> tuple[
    tuple[str, str, str, tuple[tuple[str, str], ...]], ...
]:
    boundary = f"CIF file read error: Warning:  Cell {TOP} boundary was redefined."
    return (
        (
            "magic-drc.log",
            "magic-drc",
            "Magic.DRC",
            (
                (EXPECTED_RLIMIT_WARNING, "accepted-pinned-magic-runtime-limit"),
                (EXPECTED_MAGIC_CALMA_WARNING, "accepted-pinned-magic-gds-read"),
                (boundary, "accepted-pinned-top-boundary-redefinition"),
            ),
        ),
        (
            "magic-spiceextraction.log",
            "magic-spiceextraction",
            "Magic.SpiceExtraction",
            (
                (EXPECTED_RLIMIT_WARNING, "accepted-pinned-magic-runtime-limit"),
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
            "netgen-lvs.log",
            "netgen-lvs",
            "Netgen.LVS",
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
                    EXPECTED_LVS_MIXED_FORMAT_WARNING,
                    "accepted-pinned-netgen-format-transition",
                ),
                (
                    EXPECTED_LVS_MIXED_FORMAT_WARNING,
                    "accepted-pinned-netgen-format-transition",
                ),
            ),
        ),
    )


def _stock_diagnostic_sources() -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """Return the raw source signature retained for focused consumer tests."""

    return tuple(
        (artifact, step, tuple(literal for literal, _ in diagnostics))
        for artifact, _, step, diagnostics in _stock_diagnostic_specifications()
    )


def _stock_harden_aggregate_renderings() -> tuple[
    tuple[str, tuple[re.Pattern[str], ...], tuple[str, ...]], ...
]:
    """Freeze the producer's ordered 80-column rendering of stock diagnostics."""

    def literal(value: str) -> str:
        return re.escape(value)

    timestamp = r"\[\d{2}:\d{2}:\d{2}\]"

    def rich(
        first: str, source: str, *continuations: str
    ) -> tuple[tuple[re.Pattern[str], ...], tuple[str, ...]]:
        return (
            (
                re.compile(
                    rf"{timestamp} WARNING  {literal(first)}\s+{literal(source)}"
                ),
                *(re.compile(literal(" " * 20 + line)) for line in continuations),
            ),
            (
                f"[12:34:56] WARNING  {first}  {source}",
                *(" " * 20 + line for line in continuations),
            ),
        )

    def plain(
        *lines: str,
    ) -> tuple[tuple[re.Pattern[str], ...], tuple[str, ...]]:
        return tuple(re.compile(literal(line)) for line in lines), tuple(lines)

    renderings: list[
        tuple[str, tuple[re.Pattern[str], ...], tuple[str, ...]]
    ] = []

    def add(
        description: str,
        rendering: tuple[tuple[re.Pattern[str], ...], tuple[str, ...]],
    ) -> None:
        patterns, example = rendering
        renderings.append((description, patterns, example))

    add(
        "ABC: Error: The network is combinational.",
        plain("ABC: Error: The network is combinational."),
    )
    add(
        "Bterm VPWR is declared as a 'POWER' pin. It will be ignored.",
        rich(
            "Bterm VPWR is declared as a 'POWER' pin. It will",
            "odb.py:71",
            "be ignored.",
        ),
    )
    add(
        "Bterm VGND is declared as a 'GROUND' pin. It will be ignored.",
        rich(
            "Bterm VGND is declared as a 'GROUND' pin. It will",
            "odb.py:71",
            "be ignored.",
        ),
    )
    add(
        "[RSZ-0020] found 2 floating nets.",
        rich("[RSZ-0020] found 2 floating nets.", "openroad.py:314"),
    )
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
        description = (
            "[DRT-0349] LEF58_ENCLOSURE with no CUTCLASS is not supported. "
            f"Skipping for layer {layer}"
        )
        add(
            description,
            rich(
                "[DRT-0349] LEF58_ENCLOSURE with no CUTCLASS",
                "openroad.py:314",
                f"is not supported. Skipping for layer {layer}",
            ),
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
        add(EXPECTED_RLIMIT_WARNING, magic_rlimit)
        add(EXPECTED_MAGIC_CALMA_WARNING, calma)
        add("CIF style sky130(): units rescaled by factor of 5 / 1", cif_scale)
        add("Input off lambda grid by 2/5; snapped to grid.", cif_offgrid)

    add(
        f"Cell '{TOP}' has (12) input pin(s) without antenna gate information. "
        "They might not be connected to a gate.",
        rich(
            f"Cell '{TOP}' has (12) input",
            "odb.py:71",
            "pin(s) without antenna gate information. They",
            "might not be connected to a gate.",
        ),
    )
    boundary = f"CIF file read error: Warning:  Cell {TOP} boundary was redefined."
    boundary_rendering = plain(
        f"CIF file read error: Warning:  Cell {TOP} boundary was",
        "redefined.",
    )
    for description, rendering in (
        (EXPECTED_RLIMIT_WARNING, magic_rlimit),
        (EXPECTED_MAGIC_CALMA_WARNING, calma),
        (boundary, boundary_rendering),
        (EXPECTED_RLIMIT_WARNING, magic_rlimit),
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
    ):
        add(description, rendering)
    mixed_rendering = plain(
        "Warning:  A case-insensitive file has been read and so the      verilog file",
        "must be treated case-insensitive to match.",
    )
    add(EXPECTED_LVS_MIXED_FORMAT_WARNING, mixed_rendering)
    add(EXPECTED_LVS_MIXED_FORMAT_WARNING, mixed_rendering)
    add(
        "The following warnings were generated by the flow:",
        rich(
            "The following warnings were generated by the",
            "flow.py:699",
            "flow:",
        ),
    )
    add(
        "[Odb.ApplyDEFTemplate] Bterm VPWR is declared as a 'POWER' pin. "
        "It will be ignored. (and 2 similar warnings)",
        rich(
            "[Odb.ApplyDEFTemplate] Bterm VPWR is declared as",
            "flow.py:701",
            "a 'POWER' pin. It will be ignored. (and 2",
            "similar warnings)",
        ),
    )
    add(
        "[OpenROAD.RepairDesignPostGPL] [RSZ-0020] found 2 floating nets.",
        rich(
            "[OpenROAD.RepairDesignPostGPL] [RSZ-0020] found",
            "flow.py:701",
            "2 floating nets.",
        ),
    )
    add(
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
    )
    if len(renderings) != 41:
        raise AssertionError("stock aggregate diagnostic inventory must contain 41 renderings")
    return tuple(renderings)


def _validate_stock_harden_aggregate(aggregate: str) -> None:
    renderings = _stock_harden_aggregate_renderings()
    lines = aggregate.splitlines()
    stripped = [line.rstrip() for line in lines]
    retained: list[str] = []
    rendering_index = 0
    line_index = 0
    while line_index < len(stripped):
        patterns = (
            renderings[rendering_index][1]
            if rendering_index < len(renderings)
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
    if rendering_index != len(renderings):
        missing = renderings[rendering_index][0]
        raise BundleError(
            "aggregate hardening diagnostic inventory or order differs at "
            f"{rendering_index}: expected {missing!r}"
        )
    retained_text = "\n".join(retained)
    unexpected = _diagnostic_candidate_lines(retained_text)
    if unexpected:
        raise BundleError(
            f"aggregate hardening log has unexpected diagnostics: {unexpected!r}"
        )
    residual = [
        line
        for line in retained_text.splitlines()
        if (DIAGNOSTIC_LINE.search(line) or TT_DIAGNOSTIC_LINE.search(line))
        and not ZERO_DIAGNOSTIC_SUMMARY.search(line)
    ]
    if residual:
        raise BundleError(
            f"aggregate hardening log has residual diagnostics: {residual!r}"
        )


def _validate_stock_diagnostics(directory: Path, report: dict[str, Any]) -> None:
    """Bind the release to untouched warning output from the stock flow."""

    expected_tree = set(EXPECTED_DIAGNOSTIC_ARTIFACTS) | {
        "report.json",
        "report.sha256",
    }
    observed_tree = {
        relative
        for relative, _ in _walk_files(directory, "stock LibreLane diagnostics")
    }
    if observed_tree != expected_tree:
        raise BundleError("stock LibreLane diagnostic evidence tree differs")
    artifact_records = [
        {"path": name, **_record(directory / name)}
        for name in EXPECTED_DIAGNOSTIC_ARTIFACTS
    ]
    if any(record["bytes"] == 0 for record in artifact_records):
        raise BundleError("stock LibreLane diagnostics contain an empty artifact")
    extraction_feedback = _validate_magic_extraction_feedback(directory)
    reported_sources = report.get("sources")
    specifications = _stock_diagnostic_specifications()
    if not isinstance(reported_sources, list) or len(reported_sources) != len(
        specifications
    ):
        raise BundleError("stock LibreLane diagnostic source inventory differs")
    sources: list[dict[str, Any]] = []
    for index, ((artifact, slug, step, expected), value) in enumerate(
        zip(specifications, reported_sources, strict=True)
    ):
        path = directory / artifact
        text = _read_diagnostic_log(path, f"stock diagnostic source {artifact}")
        expected_literals = tuple(literal for literal, _ in expected)
        observed = tuple(_diagnostic_candidate_lines(text))
        if observed != expected_literals:
            raise BundleError(
                f"stock diagnostic signature differs for {artifact}: "
                f"observed={observed!r}"
            )
        if step in {"Magic.DRC", "Magic.SpiceExtraction"}:
            gds_read_preamble = (
                EXPECTED_MAGIC_CALMA_WARNING
                + "\nLibrary written using GDS-II Release 3.0\n"
                + f"Library name: {TOP}\n"
            )
            if text.count(gds_read_preamble) != 1:
                raise BundleError(f"stock diagnostic GDS-read context differs for {artifact}")
        reported = _object(value, f"stock diagnostic source {index}")
        run_path = reported.get("run_path")
        if re.fullmatch(
            rf"[1-9][0-9]*-{re.escape(slug)}/{re.escape(artifact)}",
            str(run_path),
        ) is None:
            raise BundleError(f"stock diagnostic producer path differs for {artifact}")
        expected_record = {
            "artifact": artifact,
            "diagnostics": [
                {"count": 1, "disposition": disposition, "literal": literal}
                for literal, disposition in expected
            ],
            "expected_count": len(expected),
            "run_path": run_path,
            "sha256": _hash_file(path),
            "step": step,
            "unexpected_count": 0,
        }
        if reported != expected_record:
            raise BundleError(f"stock diagnostic producer record differs for {artifact}")
        sources.append(expected_record)

    harden_path = directory / "harden.log"
    aggregate = ANSI_ESCAPE.sub(
        "", _read_diagnostic_log(harden_path, "aggregate hardening log")
    )
    missing_markers = [
        marker for marker in EXPECTED_HARDEN_COMPLETION_MARKERS if marker not in aggregate
    ]
    if missing_markers:
        raise BundleError(
            "aggregate hardening log is missing stock-flow completion evidence: "
            + ", ".join(missing_markers)
        )
    _validate_stock_harden_aggregate(aggregate)
    source_diagnostics = [
        diagnostic for source in sources for diagnostic in source["diagnostics"]
    ]
    outer_rendering = {
        "artifact": "harden.log",
        "completion_markers": list(EXPECTED_HARDEN_COMPLETION_MARKERS),
        "diagnostics": source_diagnostics,
        "disposition": "diagnostics-validated-at-pinned-stock-step-sources",
        "expected_match_count": sum(
            int(diagnostic["count"]) for diagnostic in source_diagnostics
        ),
        "sha256": _hash_file(harden_path),
        "unexpected_count": 0,
    }
    expected_report = {
        "artifacts": artifact_records,
        "extraction_feedback": extraction_feedback,
        "kind": "expected-tool-diagnostics",
        "outer_rendering": outer_rendering,
        "schema": 1,
        "sources": sources,
        "status": "accepted-exact",
        "unexpected_count": 0,
    }
    if report != expected_report:
        raise BundleError("stock LibreLane diagnostic report differs")
    _validate_report_envelope(directory, report, "stock LibreLane diagnostics")


def _release_artifacts(inputs: ReleaseInputs) -> dict[str, dict[str, int | str]]:
    records: dict[str, dict[str, int | str]] = {}
    roots = (
        (inputs.submission_dir / "tt_submission", "tt_submission"),
        (inputs.submission_dir / "native_precheck", "native_precheck"),
        (inputs.sdf_dir, "runs/wokwi/release-evidence/stock-sdf"),
        (
            inputs.lvs_dir,
            "runs/wokwi/release-evidence/stock-lvs",
        ),
        (inputs.physical_signoff_dir, "runs/wokwi/release-evidence/physical-signoff"),
        (
            inputs.diagnostics_dir,
            "runs/wokwi/release-evidence/expected-tool-diagnostics",
        ),
    )
    for root, prefix in roots:
        for relative, path in _walk_files(root, f"GDS release-artifact root {prefix}"):
            name = f"{prefix}/{relative}"
            if name in records:
                raise BundleError(f"duplicate native GDS release-artifact path: {name}")
            records[name] = _record(path)
    records["gds_render.png"] = _record(inputs.gds_render)
    return dict(sorted(records.items()))


def _validate_physical_signoff(
    directory: Path, report: dict[str, Any], signoff: dict[str, Any]
) -> None:
    fields = {
        "audited_tool_warnings",
        "hold_slack_ns",
        "hold_tns_ns",
        "ir_drop_limit_v",
        "ir_source_points_per_net",
        "ir_vgnd_drop_worst_v",
        "ir_vpwr_drop_worst_v",
        "max_wire_length_um",
        "setup_slack_ns",
        "setup_tns_ns",
        "sta_corner_count",
        "status",
        "wire_length_threshold_um",
    }
    values = _object(report.get("signoff"), "physical sign-off values")
    numeric = fields - {
        "audited_tool_warnings",
        "ir_source_points_per_net",
        "sta_corner_count",
        "status",
    }
    if any(
        (
            set(report)
            != {"artifacts", "kind", "schema", "signoff", "status", "top"},
            report.get("kind") != "physical-signoff",
            report.get("schema") != 1,
            report.get("status") != "clean",
            report.get("top") != TOP,
            set(values) != fields,
            values != {name: signoff.get(name) for name in fields},
            type(values.get("audited_tool_warnings")) is not int,
            type(values.get("ir_source_points_per_net")) is not int,
            type(values.get("sta_corner_count")) is not int,
            any(
                type(values.get(name)) not in (int, float)
                or not math.isfinite(values[name])
                for name in numeric
            ),
            values.get("audited_tool_warnings") != 0,
            values.get("ir_source_points_per_net") != VSRC_POINTS_PER_NET,
            values.get("sta_corner_count") != len(EXPECTED_SDF_CORNERS),
            values.get("status") != "clean",
            values.get("ir_drop_limit_v") != IR_DROP_LIMIT_V,
            values.get("wire_length_threshold_um") != 440,
            type(values.get("max_wire_length_um")) in (int, float)
            and not 0 <= values["max_wire_length_um"] < 440,
            type(values.get("ir_vgnd_drop_worst_v")) in (int, float)
            and not 0 <= values["ir_vgnd_drop_worst_v"] <= IR_DROP_LIMIT_V,
            type(values.get("ir_vpwr_drop_worst_v")) in (int, float)
            and not 0 <= values["ir_vpwr_drop_worst_v"] <= IR_DROP_LIMIT_V,
        )
    ):
        raise BundleError("physical sign-off report failed its release contract")
    observed = _validate_artifact_records(directory, report, "physical sign-off")
    if observed != EXPECTED_PHYSICAL_REPORTS or any(
        not isinstance(item, dict) or item.get("bytes", 0) <= 0
        for item in report["artifacts"]
    ):
        raise BundleError("physical sign-off artifact inventory differs")
    actual = {
        relative
        for relative, _ in _walk_files(directory, "physical sign-off evidence")
    }
    if actual != EXPECTED_PHYSICAL_REPORTS | {"report.json", "report.sha256"}:
        raise BundleError("physical sign-off evidence tree differs")
    for corner in sorted(EXPECTED_SDF_CORNERS):
        _validate_sta_clock_report(
            _required_file(
                directory / "sta" / corner / "clock.rpt",
                f"physical sign-off clock report {corner}",
            ),
            corner,
        )
    report_path = _required_file(directory / "report.json", "physical sign-off report")
    sidecar = _required_file(
        directory / "report.sha256", "physical sign-off report hash"
    )
    if report_path.read_bytes() != _canonical_json(report, pretty=True):
        raise BundleError("physical sign-off report is not canonical JSON")
    if sidecar.read_text(encoding="utf-8") != f"{_hash_file(report_path)}  report.json\n":
        raise BundleError("physical sign-off report hash sidecar differs")


def _validate_sta_clock_report(path: Path, corner: str) -> None:
    """Independently verify a copied OpenSTA clock summary is finite and fast enough."""

    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise BundleError(f"cannot read physical sign-off clock report {corner}: {exc}") from exc
    candidates = [line for line in lines if "clk period_min" in line]
    if len(candidates) != 1:
        raise BundleError(
            f"physical sign-off clock report {corner} must contain exactly one summary"
        )
    match = re.fullmatch(
        r"clk period_min = (?P<period>\S+) fmax = (?P<fmax>\S+)",
        candidates[0],
    )
    if match is None:
        raise BundleError(f"physical sign-off clock report {corner} is malformed")
    try:
        period = float(match.group("period"))
        fmax = float(match.group("fmax"))
    except (ValueError, OverflowError) as exc:
        raise BundleError(
            f"physical sign-off clock report {corner} is not numeric"
        ) from exc
    if (
        not math.isfinite(period)
        or not math.isfinite(fmax)
        or period <= 0
        or fmax <= 0
        or period > 1000.0 / FPGA_TARGET_CLOCK_MHZ
        or fmax < FPGA_TARGET_CLOCK_MHZ
    ):
        raise BundleError(
            f"physical sign-off clock report {corner} misses "
            f"{FPGA_TARGET_CLOCK_MHZ} MHz"
        )


def _submission_tile_allocation(path: Path) -> str:
    path = _required_file(path, "Tiny Tapeout submission metadata")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        raise BundleError(f"cannot read Tiny Tapeout submission metadata {path}: {exc}") from exc
    if text.startswith("\ufeff") or "\0" in text or "\t" in text:
        raise BundleError("Tiny Tapeout submission metadata is not canonical text")
    lines = text.splitlines()
    for line_number, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if re.fullmatch(r" *-\s+.+", line):
            continue
        match = re.fullmatch(
            r"(?P<indent> *)(?P<key>[A-Za-z_][A-Za-z0-9_]*(?:\[[0-9]+\])?):(?:\s.*)?",
            line,
        )
        if match is None or len(match.group("indent")) % 2:
            raise BundleError(
                "Tiny Tapeout submission metadata uses a noncanonical mapping "
                f"key at line {line_number}"
            )
    project_lines = [
        index
        for index, line in enumerate(lines)
        if re.fullmatch(r"project:\s*(?:#.*)?", line)
    ]
    active_project_keys = [line for line in lines if re.match(r"^project\s*:", line)]
    if len(project_lines) != 1 or len(active_project_keys) != 1:
        raise BundleError("Tiny Tapeout submission metadata must contain one project mapping")
    start = project_lines[0] + 1
    end = len(lines)
    for index in range(start, len(lines)):
        line = lines[index]
        if line and not line.startswith((" ", "#")):
            end = index
            break
    entries = []
    for line in lines[start:end]:
        match = re.fullmatch(
            r"  tiles:\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s#]+))\s*(?:#.*)?",
            line,
        )
        if match is not None:
            entries.append(next(value for value in match.groups() if value is not None))
    active_tile_keys = [
        line for line in lines if re.match(r"^ +tiles\s*:", line)
    ]
    if len(entries) != 1 or len(active_tile_keys) != 1:
        raise BundleError("Tiny Tapeout submission metadata must contain one project.tiles value")
    return entries[0]


def _resolved_stock_pdk_path_inventory(
    resolved: dict[str, Any],
) -> tuple[dict[str, Any], int, str]:
    """Normalize every stock PDK input relative to its pinned Ciel root."""

    raw_root = resolved.get("PDK_ROOT")
    if not isinstance(raw_root, str):
        raise BundleError("packaged resolved PDK_ROOT is missing or malformed")
    root = PurePosixPath(raw_root)
    expected_suffix = (
        "ciel",
        "sky130",
        "versions",
        EXPECTED_BASE_PDK_METADATA["PDK_VERSION"],
    )
    if (
        not root.is_absolute()
        or root.as_posix() != raw_root
        or len(root.parts) <= len(expected_suffix)
        or root.parts[-len(expected_suffix) :] != expected_suffix
    ):
        raise BundleError(
            "packaged resolved PDK_ROOT is not the exact pinned sky130 Ciel version root"
        )

    count = 0

    def normalize(value: Any, location: tuple[str, ...]) -> Any:
        nonlocal count
        if isinstance(value, dict):
            return {
                key: normalize(child, (*location, key))
                for key, child in value.items()
            }
        if isinstance(value, list):
            children = (
                sorted(value)
                if location == ("CELL_LEFS",)
                and all(isinstance(child, str) for child in value)
                else value
            )
            return [
                normalize(child, (*location, str(index)))
                for index, child in enumerate(children)
            ]
        if not isinstance(value, str):
            raise BundleError(
                "packaged resolved stock PDK path inventory contains a non-path at "
                + ".".join(location)
            )
        path = PurePosixPath(value)
        if not path.is_absolute() or path.as_posix() != value:
            raise BundleError(
                "packaged resolved stock PDK path is noncanonical at "
                + ".".join(location)
            )
        try:
            relative = path.relative_to(root)
        except ValueError as exc:
            raise BundleError(
                "packaged resolved stock PDK path escapes its pinned root at "
                + ".".join(location)
            ) from exc
        if not relative.parts or relative.parts[0] != "sky130A":
            raise BundleError(
                "packaged resolved stock PDK path does not select sky130A at "
                + ".".join(location)
            )
        count += 1
        return relative.as_posix()

    inventory = {
        key: normalize(resolved.get(key), (key,))
        for key in EXPECTED_RESOLVED_PDK_PATH_KEYS
    }

    def reject_untracked_root_path(value: Any, top_key: str) -> None:
        if isinstance(value, dict):
            for child in value.values():
                reject_untracked_root_path(child, top_key)
        elif isinstance(value, list):
            for child in value:
                reject_untracked_root_path(child, top_key)
        elif (
            isinstance(value, str)
            and value.startswith(raw_root + "/")
            and top_key not in EXPECTED_RESOLVED_PDK_PATH_KEYS
        ):
            raise BundleError(
                f"packaged resolved configuration has an untracked PDK path in {top_key}"
            )

    for key, value in resolved.items():
        reject_untracked_root_path(value, key)

    encoded = json.dumps(
        inventory, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("ascii")
    return inventory, count, hashlib.sha256(encoded).hexdigest()


def _validate_resolved_stock_pdk(resolved: dict[str, Any]) -> None:
    """Independently require the exact untouched pinned stock PDK resolution."""

    meta = resolved.get("meta")
    if (
        not isinstance(meta, dict)
        or set(meta) != set(EXPECTED_RESOLVED_STOCK_META)
        or meta != EXPECTED_RESOLVED_STOCK_META
        or isinstance(meta.get("version"), bool)
    ):
        raise BundleError("packaged resolved LibreLane metadata permits a substituted flow")
    if (
        resolved.get("PDK") != "sky130A"
        or resolved.get("STD_CELL_LIBRARY") != "sky130_fd_sc_hd"
        or resolved.get("STD_CELL_LIBRARY_OPT") is not None
    ):
        raise BundleError("packaged resolved stock PDK/library identity differs")
    nonnull = sorted(
        key
        for key in EXPECTED_RESOLVED_NULL_PDK_OVERRIDES
        if resolved.get(key) is not None
    )
    if nonnull:
        raise BundleError(
            "packaged resolved configuration contains PDK/model overrides: "
            + ", ".join(nonnull)
        )

    inventory, count, digest = _resolved_stock_pdk_path_inventory(resolved)
    if inventory.get("TECH_LEFS") != EXPECTED_RESOLVED_TECH_LEFS:
        raise BundleError("packaged resolved TECH_LEFS are not the exact stock views")
    if inventory.get("CELL_LEFS") != EXPECTED_RESOLVED_CELL_LEFS:
        raise BundleError("packaged resolved CELL_LEFS are not the exact stock views")
    if (
        count != EXPECTED_RESOLVED_PDK_PATH_COUNT
        or digest != EXPECTED_RESOLVED_PDK_PATH_INVENTORY_SHA256
    ):
        raise BundleError(
            "packaged resolved stock PDK path inventory differs from the pinned release"
        )


def _submission_floorplan_evidence(root: Path) -> dict[str, float]:
    package = _required_dir(
        root / "tt_submission", "Tiny Tapeout packaged submission directory"
    )
    resolved_path = _required_file(
        package / "resolved.json", "packaged resolved configuration"
    )
    try:
        resolved = json.loads(
            resolved_path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
            parse_float=Decimal,
            parse_int=Decimal,
        )
    except BundleError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BundleError(
            f"cannot parse packaged resolved configuration {resolved_path}: {exc}"
        ) from exc
    resolved = _object(resolved, "packaged resolved configuration")
    _validate_resolved_stock_pdk(resolved)
    die_area = resolved.get("DIE_AREA")
    expected_die_area = tuple(Decimal(value) / 1000 for value in TT_DIE_BBOX_DBU)
    if (
        type(die_area) is not list
        or len(die_area) != 4
        or any(
            isinstance(value, bool)
            or not isinstance(value, Decimal)
            or not value.is_finite()
            for value in die_area
        )
        or tuple(die_area) != expected_die_area
    ):
        raise BundleError("packaged resolved DIE_AREA is not the exact 1x1 allocation")
    density = resolved.get("PL_TARGET_DENSITY_PCT")
    if (
        isinstance(density, bool)
        or not isinstance(density, Decimal)
        or not density.is_finite()
        or not 0
        < density
        <= Decimal(str(ASIC_PLACEMENT_DENSITY_LIMIT_PCT))
    ):
        raise BundleError("packaged resolved placement density exceeds the hard limit")

    metrics_path = _required_file(
        package / "stats" / "metrics.csv", "packaged final metrics CSV"
    )
    data = metrics_path.read_bytes()
    if (
        not data
        or data.startswith(b"\xef\xbb\xbf")
        or b"\0" in data
        or not data.endswith(b"\r\n")
        or b"\r" in data.replace(b"\r\n", b"")
        or b"\n" in data.replace(b"\r\n", b"")
    ):
        raise BundleError("packaged final metrics CSV is not canonical text")
    try:
        rows = list(csv.reader(io.StringIO(data.decode("utf-8")), strict=True))
    except (UnicodeError, csv.Error) as exc:
        raise BundleError(f"packaged final metrics CSV is malformed: {exc}") from exc
    if not rows or rows[0] != ["Metric", "Value"]:
        raise BundleError("packaged final metrics CSV has an invalid header")
    values: dict[str, str] = {}
    for index, row in enumerate(rows[1:], 2):
        if len(row) != 2 or not row[0] or row[0] in values:
            raise BundleError(
                f"packaged final metrics CSV has a malformed/duplicate row {index}"
            )
        values[row[0]] = row[1]
    required = {
        "design__core__area",
        "design__instance__area__stdcell",
        "design__instance__area__macros",
        "design__instance__utilization",
    }
    if not required <= set(values):
        raise BundleError("packaged final metrics CSV omits utilization inputs")
    try:
        numeric = {name: Decimal(values[name]) for name in required}
    except InvalidOperation as exc:
        raise BundleError("packaged final utilization metrics are not numeric") from exc
    if any(not value.is_finite() for value in numeric.values()):
        raise BundleError("packaged final utilization metrics are not finite")
    core = numeric["design__core__area"]
    stdcell_area = numeric["design__instance__area__stdcell"]
    macro_area = numeric["design__instance__area__macros"]
    active_area = stdcell_area + macro_area
    reported = numeric["design__instance__utilization"]
    if (
        core != TT_CORE_AREA_UM2
        or stdcell_area < 0
        or macro_area < 0
        or active_area <= 0
        or not 0 < reported <= 1
    ):
        raise BundleError("packaged final utilization metrics are outside valid bounds")
    computed = active_area / core
    if (
        active_area * 100
        >= core * Decimal(str(ASIC_UTILIZATION_LIMIT_PCT))
        or not math.isclose(computed, reported, rel_tol=1e-4, abs_tol=1e-4)
    ):
        raise BundleError("packaged final active-area/core ratio reaches the hard limit")
    return {
        "active_area_um2": float(active_area),
        "core_area_um2": float(core),
        "placement_density_pct": float(density),
        "utilization_pct": float(Decimal(100) * computed),
    }


def _validate_native_prechecks(
    directory: Path, packaged_gds: Path
) -> dict[str, Any]:
    """Validate both supplemental prechecks and their exact raw diagnostic evidence."""

    directory = _required_dir(directory, "supplemental native-precheck evidence root")
    packaged_gds = _required_file(packaged_gds, "supplemental native-precheck GDS")
    expected_tree = {"summary.json"}
    for label in EXPECTED_NATIVE_PRECHECK_PDK_VERSIONS:
        expected_tree.update(
            {
                f"{label}/stdout.log",
                f"{label}/stderr.log",
                f"{label}/precheck/reports/results.xml",
            }
        )
    observed_tree = {
        relative
        for relative, _ in _walk_files(
            directory, "supplemental native-precheck evidence"
        )
    }
    if observed_tree != expected_tree:
        raise BundleError("supplemental native-precheck evidence tree differs")

    summary_path = _required_file(
        directory / "summary.json", "supplemental native-precheck summary"
    )
    summary = _object(
        _load_json(summary_path, "supplemental native-precheck summary"),
        "supplemental native-precheck summary",
    )
    expected_summary_keys = set(EXPECTED_NATIVE_PRECHECK_PDK_VERSIONS) | {
        "schema",
        "top",
    }
    if (
        set(summary) != expected_summary_keys
        or summary.get("schema") != 1
        or summary.get("top") != TOP
        or summary_path.read_bytes() != _canonical_json(summary, pretty=True)
    ):
        raise BundleError("supplemental native-precheck summary identity differs")

    gds_sha256 = _hash_file(packaged_gds)
    for label, pdk_version in EXPECTED_NATIVE_PRECHECK_PDK_VERSIONS.items():
        label_root = directory / label
        results_path = _required_file(
            label_root / "precheck/reports/results.xml",
            f"supplemental native-precheck {label} results",
        )
        stdout_path = _required_file(
            label_root / "stdout.log",
            f"supplemental native-precheck {label} stdout",
        )
        stderr_path = _regular_file(
            label_root / "stderr.log",
            f"supplemental native-precheck {label} stderr",
            nonempty=False,
        )
        _validate_precheck_xml(results_path)

        def identity(path: Path) -> dict[str, int | str]:
            return {
                "artifact": path.name,
                "bytes": path.stat().st_size,
                "sha256": _hash_file(path),
            }

        stdout_identity = identity(stdout_path)
        stderr_identity = identity(stderr_path)
        expected_diagnostic = {
            "context_after": [
                "Library written using GDS-II Release 3.0",
                f"Library name: {TOP}",
            ],
            "context_before": ['Loading "magic_drc.tcl" from command line.'],
            "disposition": "accepted-pinned-magic-gds-read-undo-diagnostic",
            "line": 19,
            "stream": "stdout",
            "text": EXPECTED_MAGIC_CALMA_WARNING,
        }
        expected_audit = {
            "diagnostics": [expected_diagnostic],
            "schema": 1,
            "status": "accepted-exact",
            "stderr": stderr_identity,
            "stdout": stdout_identity,
            "unexpected_count": 0,
        }
        record = _object(
            summary.get(label), f"supplemental native-precheck {label} record"
        )
        expected_record = {
            "checks": len(EXPECTED_PRECHECKS),
            "diagnostic_audit": expected_audit,
            "gds_sha256": gds_sha256,
            "pdk_version": pdk_version,
            "results_sha256": _hash_file(results_path),
            "status": "clean",
        }
        if record != expected_record:
            raise BundleError(f"supplemental native-precheck {label} record differs")

        try:
            stdout = stdout_path.read_text(encoding="utf-8")
            stderr = stderr_path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise BundleError(
                f"supplemental native-precheck {label} logs are not UTF-8"
            ) from exc
        if any(token in stdout + stderr for token in ("\0", "\r", "\x1b")):
            raise BundleError(
                f"supplemental native-precheck {label} logs contain control characters"
            )
        stdout_lines = stdout.splitlines()
        stderr_lines = stderr.splitlines()
        positions = [
            index
            for index, line in enumerate(stdout_lines)
            if line == EXPECTED_MAGIC_CALMA_WARNING
        ]
        if positions != [18] or EXPECTED_MAGIC_CALMA_WARNING in stderr_lines:
            raise BundleError(
                f"supplemental native-precheck {label} diagnostic identity differs"
            )
        index = positions[0]
        if (
            stdout_lines[index - 1 : index]
            != expected_diagnostic["context_before"]
            or stdout_lines[index + 1 : index + 3]
            != expected_diagnostic["context_after"]
        ):
            raise BundleError(
                f"supplemental native-precheck {label} diagnostic context differs"
            )
        filtered_stdout = "\n".join(
            line for position, line in enumerate(stdout_lines) if position != index
        )
        residual = filtered_stdout + "\n" + "\n".join(stderr_lines)
        if _diagnostic_candidate_lines(residual) or any(
            (DIAGNOSTIC_LINE.search(line) or TT_DIAGNOSTIC_LINE.search(line))
            and not ZERO_DIAGNOSTIC_SUMMARY.search(line)
            for line in residual.splitlines()
        ):
            raise BundleError(
                f"supplemental native-precheck {label} contains residual diagnostics"
            )
    return summary


def _validate_gds_report(
    report: dict[str, Any],
    sdf: dict[str, Any],
    lvs: dict[str, Any],
    diagnostics: dict[str, Any],
    native_prechecks: dict[str, Any],
    inputs: ReleaseInputs,
) -> None:
    packaged_floorplan = _submission_floorplan_evidence(inputs.submission_dir)
    if any(
        (
            report.get("schema") != 1,
            report.get("kind") != "gds",
            report.get("arch") != "amd64",
            report.get("top") != TOP,
            report.get("design_sha256") != inputs.expected_design_sha256,
            report.get("tile_allocation") != TT_TILE_ALLOCATION,
            report.get("placement_density_limit_pct")
            != ASIC_PLACEMENT_DENSITY_LIMIT_PCT,
            report.get("placement_target_density_pct")
            != ASIC_PLACEMENT_DENSITY_LIMIT_PCT,
            report.get("wire_length_threshold_um") != 440,
            report.get("gds") != "confirmed",
            report.get("utilization_limit_pct") != ASIC_UTILIZATION_LIMIT_PCT,
            report.get("area_metrics")
            != "build/gds/project/runs/wokwi/51-checker-wirelength/state_out.json",
            report.get("final_metrics")
            != "build/gds/project/runs/wokwi/final/metrics.json",
            report.get("stock_pdk") != EXPECTED_STOCK_PDK_REPORT,
        )
    ):
        raise BundleError("native GDS report has an invalid release identity")
    native_fields = {
        "hardening-pdk-supplemental": (
            "native_precheck_hardening_pdk_supplemental"
        ),
        "official-pdk-supplemental": (
            "native_precheck_official_pdk_supplemental"
        ),
    }
    if any(
        report.get(field) != native_prechecks.get(label)
        for label, field in native_fields.items()
    ):
        raise BundleError(
            "native GDS report is not bound to the supplemental native prechecks"
        )
    _provenance(report, "native GDS report", inputs)
    utilization = report.get("pre_fill_active_utilization_pct")
    active_area = report.get("pre_fill_active_instance_area_um2")
    if (
        type(utilization) not in (int, float)
        or not math.isfinite(utilization)
        or not 0 <= utilization < ASIC_UTILIZATION_LIMIT_PCT
        or type(active_area) not in (int, float)
        or not math.isfinite(active_area)
        or active_area <= 0
        or float(active_area) != packaged_floorplan["active_area_um2"]
        or float(utilization) != packaged_floorplan["utilization_pct"]
        or float(report["placement_target_density_pct"])
        != packaged_floorplan["placement_density_pct"]
    ):
        raise BundleError(
            "native GDS report differs from packaged exact floorplan/utilization evidence"
        )
    signoff = _object(report.get("signoff"), "native GDS report signoff")
    numeric = ("setup_slack_ns", "hold_slack_ns", "setup_tns_ns", "hold_tns_ns")
    if any(type(signoff.get(field)) not in (int, float) or not math.isfinite(signoff[field]) for field in numeric):
        raise BundleError("native GDS report has malformed timing signoff values")
    if any(
        (
            signoff.get("status") != "clean",
            type(signoff.get("audited_tool_warnings")) is not int,
            signoff.get("audited_tool_warnings") != 0,
            type(signoff.get("sta_corner_count")) is not int,
            signoff.get("sta_corner_count") != 9,
            type(signoff.get("ir_source_points_per_net")) is not int,
            signoff.get("ir_source_points_per_net") != VSRC_POINTS_PER_NET,
            signoff.get("wire_length_threshold_um") != 440,
            type(signoff.get("max_wire_length_um")) not in (int, float),
            type(signoff.get("max_wire_length_um")) in (int, float)
            and (
                not math.isfinite(signoff["max_wire_length_um"])
                or signoff["max_wire_length_um"] < 0
                or signoff["max_wire_length_um"] >= 440
            ),
            signoff["setup_slack_ns"] < 0,
            signoff["hold_slack_ns"] < 0,
            signoff["setup_tns_ns"] != 0,
            signoff["hold_tns_ns"] != 0,
        )
    ):
        raise BundleError("native GDS timing/signoff report is not clean")
    if signoff.get("expected_tool_diagnostics") != diagnostics:
        raise BundleError(
            "native GDS signoff is not bound to the supplied expected tool diagnostics report"
        )
    physical_path = _required_file(
        inputs.physical_signoff_dir / "report.json", "physical sign-off report"
    )
    physical = _object(_load_json(physical_path, "physical sign-off report"), "physical sign-off")
    if signoff.get("physical_signoff_evidence") != physical:
        raise BundleError("physical sign-off report is not bound to the native GDS signoff")
    _validate_physical_signoff(inputs.physical_signoff_dir, physical, signoff)
    post_layout = _object(report.get("post_layout"), "native GDS post-layout report")
    if post_layout != {
        "lvs": lvs,
        "sdf": sdf,
        "status": "clean",
    }:
        raise BundleError(
            "native GDS report is not bound to the stock LibreLane signoff evidence"
        )
    pdk_views = _object(lvs.get("pdk_views"), "stock LibreLane PDK views")
    cell_views = pdk_views.get("CELL_LEFS")
    tech_views = pdk_views.get("TECH_LEFS")
    if not isinstance(cell_views, list) or not isinstance(tech_views, dict):
        raise BundleError("stock LibreLane PDK view evidence is malformed")

    def critical(record: Any) -> dict[str, Any]:
        item = _object(record, "stock LibreLane critical PDK view")
        return {key: item.get(key) for key in ("pdk_path", "sha256")}

    archived_critical = {
        "CELL_LEFS": [critical(record) for record in cell_views],
        "TECH_LEFS": {
            corner: critical(record) for corner, record in tech_views.items()
        },
    }
    stock_pdk = _object(report.get("stock_pdk"), "native stock PDK attestation")
    if archived_critical != stock_pdk.get("critical_views"):
        raise BundleError(
            "archived stock PDK view bytes are not bound to the native PDK attestation"
        )
    lvs_powered = _object(
        lvs.get("final_powered_netlist"), "stock LibreLane powered netlist"
    )
    submission_powered = _required_file(
        inputs.submission_dir / "tt_submission" / f"{TOP}.v",
        "packaged final powered netlist",
    )
    if _hash_file(submission_powered) != lvs_powered.get("sha256"):
        raise BundleError("stock post-layout powered identity is not cross-bound")
    diagnostic_sources = diagnostics.get("sources")
    if not isinstance(diagnostic_sources, list):
        raise BundleError("stock diagnostic source inventory is malformed")
    netgen_sources = [
        source
        for source in diagnostic_sources
        if isinstance(source, dict) and source.get("artifact") == "netgen-lvs.log"
    ]
    lvs_record = _object(lvs.get("lvs"), "stock LibreLane LVS record")
    lvs_audit = _object(
        lvs_record.get("diagnostic_audit"), "stock LibreLane LVS diagnostic audit"
    )
    if len(netgen_sources) != 1 or lvs_audit.get("log_sha256") != netgen_sources[0].get(
        "sha256"
    ):
        raise BundleError("stock Netgen LVS diagnostics are not cross-bound")
    expected_artifacts = _release_artifacts(inputs)
    if report.get("release_artifacts") != expected_artifacts:
        raise BundleError("native GDS release-artifact inventory differs from supplied evidence")


def _validate_submission(
    inputs: ReleaseInputs, provenance: dict[str, Any]
) -> dict[str, Any]:
    root = _required_dir(inputs.submission_dir, "Tiny Tapeout submission root")
    if _submission_tile_allocation(root / "info.yaml") != TT_TILE_ALLOCATION:
        raise BundleError(
            "Tiny Tapeout submission allocation must be exactly "
            f"{TT_TILE_ALLOCATION}"
        )
    _validate_source_pdk_config(root / "src" / "config.json")
    _submission_floorplan_evidence(root)
    generated = _required_file(root / "src" / "generated.v", "submission release RTL")
    package = _required_dir(root / "tt_submission", "Tiny Tapeout packaged submission")
    gds = _required_file(package / f"{TOP}.gds", "final packaged GDS")
    if _hash_file(generated) != inputs.expected_design_sha256:
        raise BundleError("submission release RTL differs from the expected design")
    if _hash_file(gds) != inputs.expected_gds_sha256:
        raise BundleError("packaged GDS differs from the independently expected hash")
    commit = _object(_load_json(package / "commit_id.json", "submission commit record"), "commit record")
    expected_provenance = {key: commit.get(key) for key in ("repo", "commit", "workflow_url", "source_digest")}
    if expected_provenance != provenance:
        raise BundleError("submission commit record differs from native report provenance")
    if commit.get("design_sha256") != inputs.expected_design_sha256:
        raise BundleError("submission commit record design hash differs")
    pdk = _object(
        _load_json(package / "pdk.json", "packaged PDK record"),
        "packaged PDK record",
    )
    if pdk != EXPECTED_BASE_PDK_METADATA:
        raise BundleError(
            "packaged PDK record is not the exact pinned upstream configuration"
        )
    return _validate_native_prechecks(root / "native_precheck", gds)


def _validate_workflow_gates(
    record: dict[str, Any], inputs: ReleaseInputs, provenance: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    record_path = _required_file(inputs.workflow_gates, "workflow gate record")
    if record_path.read_bytes() != _canonical_json(record, pretty=True):
        raise BundleError("workflow gate record is not canonical JSON")
    repository = str(provenance["repo"]).removesuffix(".git").rstrip("/")
    if any(
        (
            set(record) != {"head_sha", "kind", "repository", "schema", "workflows"},
            record.get("schema") != 1,
            record.get("kind") != "github-actions-release-gates",
            record.get("head_sha") != inputs.expected_commit,
            str(record.get("repository", "")).removesuffix(".git").rstrip("/")
            != repository,
        )
    ):
        raise BundleError("workflow gate record has an invalid release identity")
    workflows = _object(record.get("workflows"), "workflow gate record workflows")
    if set(workflows) != set(EXPECTED_WORKFLOW_GATES) | {"board"}:
        raise BundleError("workflow gate record has an incomplete workflow inventory")

    run_ids: set[int] = set()
    artifact_ids: set[int] = set()
    validated: dict[str, dict[str, Any]] = {}
    for name in sorted(workflows):
        entry = _object(workflows[name], f"workflow gate {name}")
        if set(entry) != {
            "artifacts",
            "conclusion",
            "jobs",
            "path",
            "run_attempt",
            "run_id",
            "status",
            "url",
        }:
            raise BundleError(f"workflow gate {name} has an unexpected structure")
        run_id = entry.get("run_id")
        run_attempt = entry.get("run_attempt")
        if (
            type(run_id) is not int
            or run_id <= 0
            or run_id in run_ids
            or type(run_attempt) is not int
            or run_attempt <= 0
            or entry.get("status") != "completed"
            or entry.get("conclusion") != "success"
            or entry.get("url") != f"{repository}/actions/runs/{run_id}"
        ):
            raise BundleError(f"workflow gate {name} is not a unique successful run")
        run_ids.add(run_id)

        path = entry.get("path")
        jobs = entry.get("jobs")
        artifacts = entry.get("artifacts")
        if (
            not isinstance(path, str)
            or not path.startswith(".github/workflows/")
            or not path.endswith((".yaml", ".yml"))
            or not isinstance(jobs, list)
            or not jobs
            or any(not isinstance(job, str) or not job for job in jobs)
            or jobs != sorted(set(jobs))
            or not isinstance(artifacts, dict)
            or not artifacts
        ):
            raise BundleError(f"workflow gate {name} has malformed jobs or artifacts")
        expected = EXPECTED_WORKFLOW_GATES.get(name)
        if expected is None:
            if set(artifacts) != {"board_qualification_evidence"}:
                raise BundleError("board workflow gate has the wrong artifact")
        elif (
            path != expected["path"]
            or set(jobs) != expected["jobs"]
            or set(artifacts) != expected["artifacts"]
        ):
            raise BundleError(f"workflow gate {name} differs from its release contract")
        for artifact_name, artifact_value in artifacts.items():
            artifact = _object(
                artifact_value, f"workflow gate {name} artifact {artifact_name}"
            )
            if (
                set(artifact) != {"id", "size_in_bytes"}
                or type(artifact.get("id")) is not int
                or artifact["id"] <= 0
                or artifact["id"] in artifact_ids
                or type(artifact.get("size_in_bytes")) is not int
                or artifact["size_in_bytes"] <= 0
            ):
                raise BundleError(f"workflow gate {name} has an invalid artifact identity")
            artifact_ids.add(artifact["id"])
        validated[name] = entry
    return validated


def _validate_official_submission(
    inputs: ReleaseInputs,
    provenance: dict[str, Any],
    workflows: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    package = _required_dir(
        inputs.official_submission_dir / "tt_submission",
        "official root-action Tiny Tapeout submission",
    )
    layout_identity = validate_independent_layout_identity(
        inputs.submission_dir / "tt_submission",
        package,
        inputs.expected_gds_sha256,
    )
    commit = _object(
        _load_json(package / "commit_id.json", "official root-action commit record"),
        "official root-action commit record",
    )
    expected_repository = str(provenance["repo"]).removesuffix(".git").rstrip("/")
    if any(
        (
            set(commit) != {"app", "commit", "repo", "workflow_url"},
            not isinstance(commit.get("app"), str) or not commit["app"].strip(),
            commit.get("commit") != inputs.expected_commit,
            str(commit.get("repo", "")).removesuffix(".git").rstrip("/")
            != expected_repository,
            commit.get("workflow_url") != workflows["official_gds"]["url"],
        )
    ):
        raise BundleError("official root-action submission provenance differs")
    return layout_identity


def _report_inventory(root: Path) -> dict[str, dict[str, int | str]]:
    return {
        relative: _record(path)
        for relative, path in _walk_files(root, "official precheck reports")
    }


def _validate_precheck_xml(path: Path) -> None:
    try:
        document = ET.parse(_required_file(path, "official precheck JUnit")).getroot()
    except ET.ParseError as exc:
        raise BundleError(f"official precheck JUnit is malformed: {exc}") from exc
    suites = document.findall("testsuite")
    if document.tag != "testsuites" or document.attrib or len(document) != 1 or len(suites) != 1:
        raise BundleError("official precheck JUnit must contain exactly one test suite")
    suite = suites[0]
    cases = suite.findall("testcase")
    if suite.attrib != {"name": "Tiny Tapeout Prechecks"} or tuple(
        case.get("name") for case in cases
    ) != EXPECTED_PRECHECKS:
        raise BundleError("official precheck case inventory differs")
    for case in cases:
        if set(case.attrib) != {"name", "time"} or len(case):
            raise BundleError(f"official precheck case failed or changed: {case.get('name')}")
        try:
            elapsed = float(case.attrib["time"])
        except ValueError as exc:
            raise BundleError("official precheck elapsed time is malformed") from exc
        if not math.isfinite(elapsed) or elapsed < 0:
            raise BundleError("official precheck elapsed time is invalid")


def _validate_official_precheck(inputs: ReleaseInputs) -> None:
    """Validate the unmodified output of the pinned official precheck workflow."""

    inventory = _report_inventory(inputs.official_precheck_reports)
    if not {"results.md", "results.xml"}.issubset(inventory):
        raise BundleError("official precheck report inventory is incomplete")
    _required_file(inputs.official_precheck_reports / "results.md", "official precheck Markdown")
    _validate_precheck_xml(inputs.official_precheck_reports / "results.xml")


def _parse_as_of(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise BundleError("qualification --as-of value must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise BundleError("qualification --as-of value must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def _validate_board(inputs: ReleaseInputs) -> dict[str, Any]:
    evidence = _required_file(inputs.board_dir / "qualification.json", "board qualification evidence")
    report_path = _required_file(
        inputs.board_dir / "verification-report.json", "board qualification verification report"
    )
    try:
        summary = verify_board_qualification.verify_bundle(
            evidence,
            verify_board_qualification.ExpectedRelease(
                source_commit=inputs.expected_commit,
                source_sha256=inputs.expected_source_digest,
                bitstream_sha256="sha256:" + inputs.expected_fpga_sha256,
                gds_sha256="sha256:" + inputs.expected_gds_sha256,
            ),
            bom_path=_required_file(inputs.board_bom, "board qualification BOM"),
            schema_path=_required_file(inputs.board_schema, "board qualification schema"),
            as_of=inputs.qualification_as_of,
        )
    except (verify_board_qualification.QualificationError, OSError) as exc:
        raise BundleError(f"board qualification verification failed: {exc}") from exc
    archived = _object(_load_json(report_path, "board verification report"), "board verification report")
    if archived != summary:
        raise BundleError("archived board verification report differs from a fresh verifier result")
    if summary.get("status") != "pass" or summary.get("source_commit") != inputs.expected_commit:
        raise BundleError("board qualification did not pass for this release")
    return summary


class _Collector:
    def __init__(self) -> None:
        self.sources: dict[str, _Source] = {}
        self.identities: dict[tuple[int, int], str] = {}

    def add(self, source: Path, archive_path: str, component: str) -> None:
        archive_path = _safe_relative(archive_path, "archive path").as_posix()
        if archive_path == "release-manifest.json":
            raise BundleError("release-manifest.json is a reserved archive path")
        if archive_path in self.sources:
            raise BundleError(f"duplicate archive path: {archive_path}")
        source = _regular_file(source, f"{component} artifact", nonempty=False)
        info = source.stat(follow_symlinks=False)
        identity = (info.st_dev, info.st_ino)
        if identity in self.identities:
            raise BundleError(
                f"duplicate input file: {source} and {self.identities[identity]}"
            )
        self.identities[identity] = str(source)
        self.sources[archive_path] = _Source(
            source=source,
            archive_path=archive_path,
            component=component,
            size=info.st_size,
            sha256=_hash_file(source),
            device=info.st_dev,
            inode=info.st_ino,
            mtime_ns=info.st_mtime_ns,
        )

    def tree(self, root: Path, prefix: str, component: str) -> None:
        for relative, source in _walk_files(root, component):
            self.add(source, f"{prefix}/{relative}", component)


def _validate_outputs(inputs: ReleaseInputs, roots: list[Path]) -> None:
    manifest = _lexical_absolute(inputs.output_manifest)
    archive = _lexical_absolute(inputs.output_archive)
    if manifest == archive:
        raise BundleError("manifest and archive outputs must be different files")
    for output, description in ((manifest, "manifest"), (archive, "archive")):
        if output.exists() or output.is_symlink():
            raise BundleError(f"refusing to overwrite existing release {description}: {output}")
        if not output.parent.is_dir():
            raise BundleError(f"release {description} parent directory is absent: {output.parent}")
        for root in roots:
            root = _lexical_absolute(root)
            try:
                output.relative_to(root)
            except ValueError:
                continue
            raise BundleError(f"release output may not be inside evidence input: {output}")


def _tar_info(name: str, *, directory: bool, size: int = 0) -> tarfile.TarInfo:
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE if directory else tarfile.REGTYPE
    info.mode = 0o755 if directory else 0o644
    info.uid = 0
    info.gid = 0
    info.uname = ""
    info.gname = ""
    info.mtime = 0
    info.size = 0 if directory else size
    return info


def _open_verified(source: _Source) -> BinaryIO:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(source.source, flags)
    handle = os.fdopen(descriptor, "rb")
    info = os.fstat(descriptor)
    if (
        not stat.S_ISREG(info.st_mode)
        or (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        != (source.device, source.inode, source.size, source.mtime_ns)
    ):
        handle.close()
        raise BundleError(f"release input changed while bundling: {source.source}")
    return handle


def _write_archive(path: Path, manifest_bytes: bytes, sources: dict[str, _Source]) -> None:
    members = {"release-manifest.json": (None, manifest_bytes)}
    members.update({name: (source, None) for name, source in sources.items()})
    directories: set[str] = set()
    for name in members:
        parent = PurePosixPath(name).parent
        while parent != PurePosixPath("."):
            directories.add(parent.as_posix())
            parent = parent.parent
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=9, mtime=0) as compressed:
            with tarfile.open(fileobj=compressed, mode="w", format=tarfile.GNU_FORMAT) as archive:
                for name in sorted(directories | set(members), key=lambda item: item.encode("utf-8")):
                    if name in directories:
                        archive.addfile(_tar_info(name, directory=True))
                    if name not in members:
                        continue
                    source, data = members[name]
                    if source is None:
                        assert data is not None
                        archive.addfile(
                            _tar_info(name, directory=False, size=len(data)), io.BytesIO(data)
                        )
                    else:
                        with _open_verified(source) as handle:
                            archive.addfile(
                                _tar_info(name, directory=False, size=source.size), handle
                            )


def create_release_bundle(inputs: ReleaseInputs) -> dict[str, Any]:
    """Validate all gates and atomically emit a manifest and deterministic tar.gz."""
    _validate_identity(inputs)
    roots = [
        inputs.submission_dir,
        inputs.official_submission_dir,
        inputs.fpga_dir,
        inputs.official_precheck_reports,
        inputs.sdf_dir,
        inputs.lvs_dir,
        inputs.diagnostics_dir,
        inputs.physical_signoff_dir,
        inputs.board_dir,
    ]
    _validate_outputs(inputs, roots)

    build_path = _required_file(inputs.native_build_report, "native build report")
    gds_report_path = _required_file(inputs.native_gds_report, "native GDS report")
    strict_path = _required_file(
        inputs.fpga_dir / "build" / "strict-report.json", "FPGA strict report"
    )
    sdf_report_path = _required_file(inputs.sdf_dir / "report.json", "SDF report")
    lvs_report_path = _required_file(
        inputs.lvs_dir / "report.json", "stock LibreLane signoff report"
    )
    diagnostics_report_path = _required_file(
        inputs.diagnostics_dir / "report.json", "expected tool diagnostics report"
    )
    build = _object(_load_json(build_path, "native build report"), "native build report")
    strict = _object(_load_json(strict_path, "FPGA strict report"), "FPGA strict report")
    gds_report = _object(_load_json(gds_report_path, "native GDS report"), "native GDS report")
    sdf = _object(_load_json(sdf_report_path, "SDF report"), "SDF report")
    lvs = _object(
        _load_json(lvs_report_path, "stock LibreLane signoff report"),
        "stock LibreLane signoff report",
    )
    diagnostics = _object(
        _load_json(diagnostics_report_path, "expected tool diagnostics report"),
        "expected tool diagnostics report",
    )
    workflow_gates = _object(
        _load_json(inputs.workflow_gates, "workflow gate record"),
        "workflow gate record",
    )

    _validate_build_report(build, inputs, "native build report")
    _validate_build_report(strict, inputs, "FPGA strict report")
    if build_path.read_bytes() != strict_path.read_bytes() or build != strict:
        raise BundleError("FPGA strict report is not the exact native build report")
    build_provenance = _provenance(build, "native build report", inputs)
    if _provenance(gds_report, "native GDS report", inputs) != build_provenance:
        raise BundleError("native build and GDS provenance differ")
    native_prechecks = _validate_submission(inputs, build_provenance)
    validated_workflows = _validate_workflow_gates(
        workflow_gates, inputs, build_provenance
    )
    independent_layout = _validate_official_submission(
        inputs, build_provenance, validated_workflows
    )
    fpga_lut4 = _validate_fpga(
        _required_dir(inputs.fpga_dir, "FPGA evidence root"), strict, inputs
    )
    _validate_stock_sdf(_required_dir(inputs.sdf_dir, "stock SDF evidence root"), sdf)
    _validate_stock_lvs(
        _required_dir(inputs.lvs_dir, "stock LibreLane signoff evidence root"),
        lvs,
        inputs,
    )
    _validate_stock_diagnostics(
        _required_dir(inputs.diagnostics_dir, "expected tool diagnostics evidence root"),
        diagnostics,
    )
    _validate_gds_report(gds_report, sdf, lvs, diagnostics, native_prechecks, inputs)
    _validate_official_precheck(inputs)

    docs = _required_file(inputs.docs_pdf, "official documentation PDF")
    if _hash_file(docs) != inputs.expected_docs_sha256:
        raise BundleError("documentation PDF differs from the independently expected hash")
    if not docs.read_bytes().startswith(b"%PDF-"):
        raise BundleError("documentation artifact is not a PDF")
    board_summary = _validate_board(inputs)
    floorplan_evidence = _submission_floorplan_evidence(inputs.submission_dir)

    collector = _Collector()
    collector.add(build_path, "native/build-report.json", "native build")
    collector.add(gds_report_path, "native/gds-report.json", "native GDS")
    collector.tree(inputs.submission_dir, "submission", "Tiny Tapeout submission")
    collector.tree(
        inputs.official_submission_dir,
        "official-root-gds/submission",
        "official root-action GDS",
    )
    collector.add(
        inputs.workflow_gates,
        "workflow-gates.json",
        "GitHub Actions workflow gates",
    )
    collector.add(inputs.gds_render, "native/gds-render.png", "native GDS")
    collector.tree(inputs.fpga_dir, "fpga", "FPGA")
    collector.tree(
        inputs.official_precheck_reports,
        "official-precheck/reports",
        "official precheck",
    )
    collector.tree(inputs.sdf_dir, "post-layout/stock-sdf", "stock LibreLane SDF")
    collector.tree(
        inputs.lvs_dir,
        "post-layout/stock-lvs",
        "stock LibreLane signoff",
    )
    collector.tree(
        inputs.diagnostics_dir,
        "post-layout/expected-tool-diagnostics",
        "expected tool diagnostics",
    )
    collector.tree(
        inputs.physical_signoff_dir, "post-layout/physical-signoff", "physical sign-off"
    )
    collector.add(docs, "documentation/datasheet.pdf", "documentation")
    collector.tree(inputs.board_dir, "board-qualification", "board qualification")
    collector.add(inputs.board_bom, "board-qualification-policy/bom.json", "board policy")
    collector.add(
        inputs.board_schema,
        "board-qualification-policy/qualification.schema.json",
        "board policy",
    )

    normalized_as_of = inputs.qualification_as_of.astimezone(timezone.utc).isoformat().replace(
        "+00:00", "Z"
    )
    artifacts = {
        name: {
            "bytes": source.size,
            "component": source.component,
            "sha256": source.sha256,
        }
        for name, source in sorted(collector.sources.items())
    }
    manifest = {
        "artifacts": artifacts,
        "board_qualification": board_summary,
        "evidence": {
            "fpga": "passed",
            "github_workflow_gates": "passed",
            "native_gds_signoff": "clean",
            "expected_tool_diagnostics": "accepted-exact",
            "official_root_gds": "runtime-timestamps-normalized-byte-identical",
            "official_root_oasis": "byte-identical",
            "official_precheck": "clean",
            "stock_sdf": "hash-bound",
            "stock_lvs": "matched",
        },
        "hard_limits": {
            "fpga_lut4": {
                "comparison": "strictly-less-than",
                "limit": FPGA_LUT4_LIMIT,
                "observed": fpga_lut4,
                "source": "independently-counted-mapped-netlist-cells",
            },
            "placement_density_pct": {
                "comparison": "less-than-or-equal",
                "limit": ASIC_PLACEMENT_DENSITY_LIMIT_PCT,
                "observed": floorplan_evidence["placement_density_pct"],
                "source": "packaged-resolved-configuration",
            },
            "tile_allocation": {
                "comparison": "exact",
                "limit": TT_TILE_ALLOCATION,
                "observed": TT_TILE_ALLOCATION,
                "source": "canonical-submission-metadata-and-resolved-die",
            },
            "utilization_pct": {
                "comparison": "strictly-less-than",
                "limit": ASIC_UTILIZATION_LIMIT_PCT,
                "observed": floorplan_evidence["utilization_pct"],
                "source": "packaged-active-area-divided-by-exact-1x1-core",
            },
        },
        "independent_layout_identity": independent_layout,
        "identities": {
            "commit": inputs.expected_commit,
            "design_sha256": inputs.expected_design_sha256,
            "docs_sha256": inputs.expected_docs_sha256,
            "fpga_sha256": inputs.expected_fpga_sha256,
            "gds_sha256": inputs.expected_gds_sha256,
            "source_digest": inputs.expected_source_digest,
            "top": TOP,
            "workflow_runs": {
                name: entry["run_id"] for name, entry in sorted(validated_workflows.items())
            },
        },
        "kind": "ttsky26c-release-bundle",
        "qualification_verified_as_of": normalized_as_of,
        "schema": 1,
        "status": "release-evidence-complete",
    }
    manifest_bytes = _canonical_json(manifest, pretty=True)

    manifest_output = _lexical_absolute(inputs.output_manifest)
    archive_output = _lexical_absolute(inputs.output_archive)
    temporary_paths: list[Path] = []
    try:
        with tempfile.NamedTemporaryFile(
            prefix=".release-manifest-", dir=manifest_output.parent, delete=False
        ) as handle:
            temporary_manifest = Path(handle.name)
            temporary_paths.append(temporary_manifest)
            handle.write(manifest_bytes)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary_manifest, 0o644)
        with tempfile.NamedTemporaryFile(
            prefix=".release-archive-", dir=archive_output.parent, delete=False
        ) as handle:
            temporary_archive = Path(handle.name)
        temporary_paths.append(temporary_archive)
        _write_archive(temporary_archive, manifest_bytes, collector.sources)
        os.chmod(temporary_archive, 0o644)
        for source in collector.sources.values():
            if _record(source.source) != {"bytes": source.size, "sha256": source.sha256}:
                raise BundleError(f"release input changed while bundling: {source.source}")
        os.replace(temporary_manifest, manifest_output)
        temporary_paths.remove(temporary_manifest)
        os.replace(temporary_archive, archive_output)
        temporary_paths.remove(temporary_archive)
    finally:
        for path in temporary_paths:
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    return {
        "archive": str(archive_output),
        "archive_bytes": archive_output.stat().st_size,
        "archive_sha256": _hash_file(archive_output),
        "artifacts": len(artifacts),
        "manifest": str(manifest_output),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "status": "created",
    }


def _arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-build-report", required=True, type=Path)
    parser.add_argument("--native-gds-report", required=True, type=Path)
    parser.add_argument("--submission-dir", required=True, type=Path)
    parser.add_argument("--official-submission-dir", required=True, type=Path)
    parser.add_argument("--gds-render", required=True, type=Path)
    parser.add_argument("--fpga-dir", required=True, type=Path)
    parser.add_argument("--official-precheck-reports", required=True, type=Path)
    parser.add_argument("--sdf-dir", required=True, type=Path)
    parser.add_argument("--lvs-dir", required=True, type=Path)
    parser.add_argument("--diagnostics-dir", required=True, type=Path)
    parser.add_argument("--physical-signoff-dir", required=True, type=Path)
    parser.add_argument("--docs-pdf", required=True, type=Path)
    parser.add_argument("--board-dir", required=True, type=Path)
    parser.add_argument("--board-bom", required=True, type=Path)
    parser.add_argument("--board-schema", required=True, type=Path)
    parser.add_argument("--workflow-gates", required=True, type=Path)
    parser.add_argument("--qualification-as-of", required=True)
    parser.add_argument("--expect-commit", required=True)
    parser.add_argument("--expect-source-digest", required=True)
    parser.add_argument("--expect-design-sha256", required=True)
    parser.add_argument("--expect-gds-sha256", required=True)
    parser.add_argument("--expect-fpga-sha256", required=True)
    parser.add_argument("--expect-docs-sha256", required=True)
    parser.add_argument("--output-manifest", required=True, type=Path)
    parser.add_argument("--output-archive", required=True, type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        summary = create_release_bundle(
            ReleaseInputs(
                native_build_report=args.native_build_report,
                native_gds_report=args.native_gds_report,
                submission_dir=args.submission_dir,
                official_submission_dir=args.official_submission_dir,
                gds_render=args.gds_render,
                fpga_dir=args.fpga_dir,
                official_precheck_reports=args.official_precheck_reports,
                sdf_dir=args.sdf_dir,
                lvs_dir=args.lvs_dir,
                diagnostics_dir=args.diagnostics_dir,
                physical_signoff_dir=args.physical_signoff_dir,
                docs_pdf=args.docs_pdf,
                board_dir=args.board_dir,
                board_bom=args.board_bom,
                board_schema=args.board_schema,
                workflow_gates=args.workflow_gates,
                qualification_as_of=_parse_as_of(args.qualification_as_of),
                expected_commit=args.expect_commit,
                expected_source_digest=args.expect_source_digest,
                expected_design_sha256=args.expect_design_sha256,
                expected_gds_sha256=args.expect_gds_sha256,
                expected_fpga_sha256=args.expect_fpga_sha256,
                expected_docs_sha256=args.expect_docs_sha256,
                output_manifest=args.output_manifest,
                output_archive=args.output_archive,
            )
        )
    except (BundleError, OSError) as exc:
        print(f"release-bundle: error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Fail-closed and reproducibility tests for the release evidence packager."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import math
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest import mock
from datetime import datetime, timezone
from pathlib import Path

from tools import create_release_bundle as bundler
from tools import generate as producer_generate
from tools import test_verify_board_qualification as board_fixture
from tools import verify_board_qualification


AS_OF = datetime(2026, 8, 14, 12, 0, tzinfo=timezone.utc)
COMMIT = "1" * 40
SOURCE_DIGEST = "sha256:" + "a" * 64
PRODUCTION_STOCK_PDK_REPORT = copy.deepcopy(bundler.EXPECTED_STOCK_PDK_REPORT)
PRODUCTION_STOCK_PDK_VIEW_FILES = copy.deepcopy(
    bundler.EXPECTED_STOCK_PDK_VIEW_FILES
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(path: Path, data: str | bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8", newline="\n")
    return path


def _write_json(path: Path, value: object) -> Path:
    return _write(path, json.dumps(value, indent=2, sort_keys=True) + "\n")


def _gds_record(record_type: int, data_type: int, payload: bytes = b"") -> bytes:
    if len(payload) % 2:
        payload += b"\0"
    length = len(payload) + 4
    return length.to_bytes(2, "big") + bytes((record_type, data_type)) + payload


def _gds_timestamp(fields: tuple[int, int, int, int, int, int]) -> bytes:
    return b"".join(value.to_bytes(2, "big", signed=True) for value in fields)


def _synthetic_gds(
    *,
    first_timestamp: tuple[int, int, int, int, int, int] = (70, 1, 1, 0, 0, 0),
    runtime_timestamp: tuple[int, int, int, int, int, int] = (126, 8, 14, 12, 0, 0),
    structure_name: bytes = b"TOP",
) -> bytes:
    timestamps = _gds_timestamp(first_timestamp) + _gds_timestamp(runtime_timestamp)
    return b"".join(
        (
            _gds_record(0, 2, (600).to_bytes(2, "big", signed=True)),
            _gds_record(1, 2, timestamps),
            _gds_record(2, 6, b"SYNTHETIC"),
            _gds_record(3, 5, b"\0" * 16),
            _gds_record(5, 2, timestamps),
            _gds_record(6, 6, structure_name),
            _gds_record(7, 0),
            _gds_record(4, 0),
        )
    )


def _artifact(path: Path, root: Path) -> dict[str, object]:
    return {
        "bytes": path.stat().st_size,
        "path": path.relative_to(root).as_posix(),
        "sha256": _sha(path),
    }


def _refresh_artifact(report: dict[str, object], root: Path, path: Path) -> None:
    records = report.get("artifacts")
    assert isinstance(records, list)
    matches = [
        record
        for record in records
        if isinstance(record, dict) and record.get("path") == path.relative_to(root).as_posix()
    ]
    assert len(matches) == 1
    matches[0].update(_artifact(path, root))


def _refresh_stock_lvs_provenance(
    report: dict[str, object], root: Path, label: str, name: str
) -> Path:
    path = root / f"provenance/{label}/{name}"
    _refresh_artifact(report, root, path)
    provenance = report.get("step_provenance")
    assert isinstance(provenance, dict)
    stage = provenance.get(label)
    assert isinstance(stage, dict)
    records = stage.get("artifacts")
    assert isinstance(records, list)
    matches = [
        record
        for record in records
        if isinstance(record, dict) and record.get("name") == name
    ]
    assert len(matches) == 1
    matches[0]["sha256"] = _sha(path)
    return path


def _synthetic_resolved_configuration() -> dict[str, object]:
    version = bundler.EXPECTED_BASE_PDK_METADATA["PDK_VERSION"]
    root = f"/synthetic/pdk/ciel/sky130/versions/{version}"

    def pdk(relative: str) -> str:
        return f"{root}/{relative}"

    values: dict[str, object] = {
        "CELL_BB_VERILOG_MODELS": [
            pdk("sky130A/libs.ref/sky130_fd_sc_hd/verilog/blackbox.v")
        ],
        "CELL_CDLS": [pdk("sky130A/libs.ref/sky130_fd_sc_hd/cdl/library.cdl")],
        "CELL_GDS": [pdk("sky130A/libs.ref/sky130_fd_sc_hd/gds/library.gds")],
        "CELL_LEFS": [pdk(path) for path in bundler.EXPECTED_RESOLVED_CELL_LEFS],
        "CELL_MAGLEFS": [
            pdk(
                "sky130A/libs.ref/sky130_fd_sc_hd/maglef/"
                f"sky130_fd_sc_hd__synthetic_{index:03d}.mag"
            )
            for index in range(445)
        ],
        "CELL_MAGS": [
            pdk(
                "sky130A/libs.ref/sky130_fd_sc_hd/mag/"
                f"sky130_fd_sc_hd__synthetic_{index:03d}.mag"
            )
            for index in range(446)
        ],
        "CELL_SPICE_MODELS": [
            pdk("sky130A/libs.ref/sky130_fd_sc_hd/spice/library.spice")
        ],
        "CELL_VERILOG_MODELS": [
            pdk("sky130A/libs.ref/sky130_fd_sc_hd/verilog/library.v")
        ],
        "FP_TRACKS_INFO": pdk(
            "sky130A/libs.tech/openlane/sky130_fd_sc_hd/tracks.info"
        ),
        "KLAYOUT_DEF_LAYER_MAP": pdk("sky130A/libs.tech/klayout/sky130A.map"),
        "KLAYOUT_DRC_RUNSET": pdk("sky130A/libs.tech/klayout/sky130A.drc"),
        "KLAYOUT_PROPERTIES": pdk("sky130A/libs.tech/klayout/sky130A.lyp"),
        "KLAYOUT_TECH": pdk("sky130A/libs.tech/klayout/sky130A.lyt"),
        "LIB": {"*_tt_025C_1v80": [pdk("sky130A/libs.ref/lib/stock.lib")]},
        "MAGIC_PDK_SETUP": pdk("sky130A/libs.tech/magic/sky130A.tcl"),
        "MAGIC_TECH": pdk("sky130A/libs.tech/magic/sky130A.tech"),
        "MAGICRC": pdk("sky130A/libs.tech/magic/sky130A.magicrc"),
        "NETGEN_SETUP": pdk("sky130A/libs.tech/netgen/sky130A_setup.tcl"),
        "PNR_EXCLUDED_CELL_FILE": pdk("sky130A/libs.tech/openlane/drc.cells"),
        "RCX_RULESETS": {"nom_*": pdk("sky130A/libs.tech/openlane/nom.calibre")},
        "SYNTH_CSA_MAP": pdk("sky130A/libs.tech/openlane/csa_map.v"),
        "SYNTH_EXCLUDED_CELL_FILE": pdk("sky130A/libs.tech/openlane/no_synth.cells"),
        "SYNTH_FA_MAP": pdk("sky130A/libs.tech/openlane/fa_map.v"),
        "SYNTH_LATCH_MAP": pdk("sky130A/libs.tech/openlane/latch_map.v"),
        "SYNTH_RCA_MAP": pdk("sky130A/libs.tech/openlane/rca_map.v"),
        "SYNTH_TRISTATE_MAP": pdk("sky130A/libs.tech/openlane/tribuff_map.v"),
        "TECH_LEFS": {
            corner: pdk(path)
            for corner, path in bundler.EXPECTED_RESOLVED_TECH_LEFS.items()
        },
    }
    # The stock resolved inventory contains 934 PDK path leaves.  Keep the
    # synthetic fixture equally sized while its independent digest is patched
    # only for the duration of each test.
    _, count, _ = bundler._resolved_stock_pdk_path_inventory(
        {
            **values,
            "PDK_ROOT": root,
        }
    )
    assert count <= bundler.EXPECTED_RESOLVED_PDK_PATH_COUNT
    missing = bundler.EXPECTED_RESOLVED_PDK_PATH_COUNT - count
    assert isinstance(values["CELL_MAGS"], list)
    values["CELL_MAGS"].extend(
        pdk(
            "sky130A/libs.ref/sky130_fd_sc_hd/mag/"
            f"sky130_fd_sc_hd__padding_{index:03d}.mag"
        )
        for index in range(missing)
    )
    return {
        **values,
        **{key: None for key in bundler.EXPECTED_RESOLVED_NULL_PDK_OVERRIDES},
        "DIE_AREA": [0, 0, 161, 111.52],
        "PDK": "sky130A",
        "PDK_ROOT": root,
        "PL_TARGET_DENSITY_PCT": 90,
        "STD_CELL_LIBRARY": "sky130_fd_sc_hd",
        "STD_CELL_LIBRARY_OPT": None,
        "meta": copy.deepcopy(bundler.EXPECTED_RESOLVED_STOCK_META),
    }


def _synthetic_stock_pdk_contract() -> tuple[dict[str, object], dict[str, object]]:
    files: dict[str, object] = {}
    critical = copy.deepcopy(PRODUCTION_STOCK_PDK_REPORT["critical_views"])
    assert isinstance(critical, dict)
    tech = critical["TECH_LEFS"]
    cells = critical["CELL_LEFS"]
    assert isinstance(tech, dict) and isinstance(cells, list)
    for artifact, production in PRODUCTION_STOCK_PDK_VIEW_FILES.items():
        data = f"synthetic untouched stock PDK view: {artifact}\n".encode()
        digest = hashlib.sha256(data).hexdigest()
        critical_identity = {
            "pdk_path": production["pdk_path"],
            "sha256": digest,
        }
        identity = {"bytes": len(data), **critical_identity}
        files[artifact] = {**identity, "data": data}
        if "/techlef/" in artifact:
            corner = next(
                corner
                for corner, record in tech.items()
                if record["pdk_path"] == production["pdk_path"]
            )
            tech[corner] = critical_identity
        else:
            index = next(
                index
                for index, record in enumerate(cells)
                if record["pdk_path"] == production["pdk_path"]
            )
            cells[index] = critical_identity
    report = copy.deepcopy(PRODUCTION_STOCK_PDK_REPORT)
    report["critical_views"] = critical
    expected_files = {
        artifact: {key: value for key, value in record.items() if key != "data"}
        for artifact, record in files.items()
    }
    return report, {"files": files, "expected": expected_files}


def _write_expected_tool_diagnostics(root: Path) -> dict[str, object]:
    calma = bundler.EXPECTED_MAGIC_CALMA_WARNING
    boundary = (
        f"CIF file read error: Warning:  Cell {bundler.TOP} boundary was redefined."
    )
    preamble = (
        f"{bundler.EXPECTED_RLIMIT_WARNING}\n{calma}\n"
        "Library written using GDS-II Release 3.0\n"
        f"Library name: {bundler.TOP}\n{boundary}\n"
    )
    netgen = bundler.EXPECTED_LVS_MIXED_FORMAT_WARNING
    logs = {
        "harden.log": "\n".join(
            (
                *bundler.EXPECTED_HARDEN_COMPLETION_MARKERS,
                *(
                    line
                    for _, _, rendering
                    in bundler._stock_harden_aggregate_renderings()
                    for line in rendering
                ),
            )
        )
        + "\n",
        "magic-drc.log": preamble,
        "magic-spiceextraction.log": (
            preamble
            + "Extracting sky130_fd_sc_hd__decap_3 into "
            "sky130_fd_sc_hd__decap_3.ext:\n"
            + f"{bundler.EXPECTED_MAGIC_FREE_WARNING}\n"
            "sky130_fd_sc_hd__decap_3: 2 warnings\n"
            "Extracting sky130_fd_sc_hd__or2_2 into sky130_fd_sc_hd__or2_2.ext:\n"
            "Extracting sky130_fd_sc_hd__fill_1 into sky130_fd_sc_hd__fill_1.ext:\n"
            "Extracting sky130_fd_sc_hd__diode_2 into "
            "sky130_fd_sc_hd__diode_2.ext:\n"
            "sky130_fd_sc_hd__diode_2: 1 warning\n"
            f"Extracting {bundler.TOP} into {bundler.TOP}.ext:\n"
            "Total of 3 warnings.\nexttospice finished.\n"
        ),
        "netgen-lvs.log": "\n".join(
            (*bundler.EXPECTED_NETGEN_NAMESPACE_WARNINGS, netgen, netgen, "")
        ),
    }
    boxes = (
        (200, 400, 600, 800),
        (800, 1000, 1200, 1400),
        (1400, 1600, 1800, 2000),
    )
    logs["feedback.txt"] = "".join(
        f'box {x0} {y0} {x1} {y1}\nfeedback add "{description}" pale\n'
        for (x0, y0, x1, y1), (_, description) in zip(
            boxes, bundler.EXPECTED_MAGIC_FEEDBACK, strict=True
        )
    )
    category_xml = "".join(
        f"<category><name>{name}</name><description>{description}</description></category>"
        for name, description in bundler.EXPECTED_MAGIC_FEEDBACK
    )
    item_xml = []
    for (x0, y0, x1, y1), (name, _) in zip(
        boxes, bundler.EXPECTED_MAGIC_FEEDBACK, strict=True
    ):
        scaled = tuple(str(value / 200) for value in (x0, y0, x1, y1))
        polygon = (
            f"polygon: ({scaled[0]},{scaled[1]};{scaled[2]},{scaled[1]};"
            f"{scaled[2]},{scaled[3]};{scaled[0]},{scaled[3]})"
        )
        item_xml.append(
            f"<item><cell>{bundler.TOP}</cell><category>'{name}'</category>"
            "<visited>false</visited><multiplicity>1</multiplicity><values>"
            f"<value>{polygon}</value><value>text: 'None'</value>"
            "</values></item>"
        )
    logs["feedback.xml"] = (
        "<?xml version='1.0' encoding='utf8'?>\n"
        f"<report-database><cells><cell><name>{bundler.TOP}</name></cell></cells>"
        f"<categories>{category_xml}</categories>"
        f"<items>{''.join(item_xml)}</items></report-database>"
    )
    paths = {name: _write(root / name, text) for name, text in logs.items()}
    source_ordinals = {
        "magic-drc": 64,
        "magic-spiceextraction": 68,
        "netgen-lvs": 70,
    }
    sources = [
        {
            "artifact": artifact,
            "diagnostics": [
                {"count": 1, "disposition": disposition, "literal": literal}
                for literal, disposition in diagnostics
            ],
            "expected_count": len(diagnostics),
            "run_path": f"{source_ordinals[slug]}-{slug}/{artifact}",
            "sha256": _sha(paths[artifact]),
            "step": step,
            "unexpected_count": 0,
        }
        for artifact, slug, step, diagnostics in bundler._stock_diagnostic_specifications()
    ]
    source_diagnostics = [
        diagnostic for source in sources for diagnostic in source["diagnostics"]
    ]
    report = {
        "artifacts": [
            _artifact(paths[name], root)
            for name in bundler.EXPECTED_DIAGNOSTIC_ARTIFACTS
        ],
        "extraction_feedback": {
            "artifacts": [
                _artifact(paths[name], root)
                for name in ("feedback.txt", "feedback.xml")
            ],
            "categories": [
                {
                    "description": description,
                    "item_count": 1,
                    "multiplicity": 1,
                    "name": name,
                }
                for name, description in bundler.EXPECTED_MAGIC_FEEDBACK
            ],
            "category_count": 3,
            "item_count": 3,
            "status": "accepted-exact",
            "top": bundler.TOP,
            "total_multiplicity": 3,
        },
        "kind": "expected-tool-diagnostics",
        "outer_rendering": {
            "artifact": "harden.log",
            "completion_markers": list(bundler.EXPECTED_HARDEN_COMPLETION_MARKERS),
            "diagnostics": source_diagnostics,
            "disposition": "diagnostics-validated-at-pinned-stock-step-sources",
            "expected_match_count": sum(
                int(diagnostic["count"]) for diagnostic in source_diagnostics
            ),
            "sha256": _sha(paths["harden.log"]),
            "unexpected_count": 0,
        },
        "schema": 1,
        "sources": sources,
        "status": "accepted-exact",
        "unexpected_count": 0,
    }
    report_path = _write_json(root / "report.json", report)
    _write(root / "report.sha256", f"{_sha(report_path)}  report.json\n")
    return report


class DirectExecutionTests(unittest.TestCase):
    def test_foreign_tools_package_cannot_shadow_local_verifier(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            _write(root / "tools/__init__.py", "# unrelated tools package\n")
            result = subprocess.run(
                [sys.executable, str(Path(bundler.__file__).resolve()), "--help"],
                cwd=root,
                env={**os.environ, "PYTHONPATH": str(root)},
                text=True,
                capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


class SyntheticRelease:
    """Explicitly synthetic, test-only evidence satisfying every production schema."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.submission = root / "submission"
        self.official_submission = root / "official-submission"
        self.fpga = root / "fpga"
        self.sdf = root / "sdf"
        self.lvs = root / "lvs"
        self.diagnostics = root / "expected-tool-diagnostics"
        self.physical = root / "physical-signoff"
        self.diagnostics_report = _write_expected_tool_diagnostics(self.diagnostics)
        self.official_reports = root / "official-reports"
        self.board = root / "board"
        self.build_report = root / "native-build-report.json"
        self.gds_report = root / "native-gds-report.json"
        self.workflow_gates = root / "workflow-gates.json"
        self.gds_render = _write(root / "gds-render.png", b"synthetic PNG bytes\n")
        self.docs_pdf = _write(root / "datasheet.pdf", b"%PDF-1.7\nsynthetic test PDF\n%%EOF\n")
        self.info = _write(
            self.submission / "info.yaml",
            "project:\n  tiles: \"1x1\"\n",
        )

        generated = _write(
            self.submission / "src" / "generated.v",
            "module tt_um_ttsky26c_vga_qspi; endmodule\n",
        )
        _write_json(
            self.submission / "src" / "config.json",
            {"PL_TARGET_DENSITY_PCT": 90},
        )
        self.design_sha = _sha(generated)
        package = self.submission / "tt_submission"
        gds = _write(package / f"{bundler.TOP}.gds", _synthetic_gds())
        self.gds_sha = _sha(gds)
        oas = _write(
            package / f"{bundler.TOP}.oas", b"%SEMI-OASIS\r\nsynthetic layout\n"
        )
        _write_json(
            package / "resolved.json",
            _synthetic_resolved_configuration(),
        )
        _write(
            package / "stats" / "metrics.csv",
            b"Metric,Value\r\n"
            b"design__core__area,16493.3\r\n"
            b"design__instance__area__stdcell,8246.65\r\n"
            b"design__instance__area__macros,0\r\n"
            b"design__instance__utilization,0.5\r\n",
        )
        self.final_powered_bytes = (
            f"module {bundler.TOP}(input VPWR, input VGND); endmodule\n".encode()
        )
        self.final_logical_bytes = f"module {bundler.TOP}; endmodule\n".encode()
        packaged_powered = _write(
            package / f"{bundler.TOP}.v", self.final_powered_bytes
        )
        self.final_powered_sha = _sha(packaged_powered)
        self.final_logical_sha = hashlib.sha256(self.final_logical_bytes).hexdigest()
        _write_json(package / "pdk.json", bundler.EXPECTED_BASE_PDK_METADATA)
        self.provenance = {
            "commit": COMMIT,
            "repo": "https://example.invalid/synthetic/repository",
            "source_digest": SOURCE_DIGEST,
            "workflow_url": "https://example.invalid/synthetic/actions/runs/1",
        }
        _write_json(
            package / "commit_id.json",
            {**self.provenance, "design_sha256": self.design_sha},
        )
        official_package = self.official_submission / "tt_submission"
        _write(official_package / f"{bundler.TOP}.gds", gds.read_bytes())
        _write(official_package / f"{bundler.TOP}.oas", oas.read_bytes())
        _write_json(
            official_package / "commit_id.json",
            {
                "app": "tt-support-tools synthetic",
                "commit": COMMIT,
                "repo": self.provenance["repo"],
                "workflow_url": "https://example.invalid/synthetic/repository/actions/runs/5",
            },
        )
        workflow_specs = {
            "board": (
                6,
                ".github/workflows/board-qualification.yaml",
                ["qualify"],
                ["board_qualification_evidence"],
            ),
            "docs": (4, ".github/workflows/docs.yaml", ["docs"], ["PDF"]),
            "fpga": (3, ".github/workflows/fpga.yaml", ["fpga"], ["fpga_bitstream"]),
            "gds": (
                2,
                ".github/workflows/gds.yaml",
                ["gds", "gl_test", "precheck", "viewer"],
                [
                    "gds_render",
                    "official_precheck_evidence",
                    "post_layout_evidence",
                    "tt_submission",
                ],
            ),
            "generate": (
                1,
                ".github/workflows/generate.yaml",
                ["reproducible", "validate (amd64)", "validate (arm64)"],
                ["generated-amd64"],
            ),
            "official_gds": (
                5,
                ".github/workflows/official-gds.yaml",
                ["gds", "gl_test", "precheck"],
                ["tt_submission"],
            ),
        }
        _write_json(
            self.workflow_gates,
            {
                "head_sha": COMMIT,
                "kind": "github-actions-release-gates",
                "repository": "https://example.invalid/synthetic/repository",
                "schema": 1,
                "workflows": {
                    name: {
                        "artifacts": {
                            artifact: {"id": run_id * 100 + index + 1, "size_in_bytes": 1000}
                            for index, artifact in enumerate(artifacts)
                        },
                        "conclusion": "success",
                        "jobs": sorted(jobs),
                        "path": path,
                        "run_attempt": 1,
                        "run_id": run_id,
                        "status": "completed",
                        "url": f"https://example.invalid/synthetic/repository/actions/runs/{run_id}",
                    }
                    for name, (run_id, path, jobs, artifacts) in workflow_specs.items()
                },
            },
        )
        native_cases = "".join(
            f'<testcase name="{name}" time="0.1"/>'
            for name in bundler.EXPECTED_PRECHECKS
        )
        native_results = (
            '<testsuites><testsuite name="Tiny Tapeout Prechecks">'
            f"{native_cases}</testsuite></testsuites>\n"
        )
        native_stdout = "\n".join(
            [
                *(f"synthetic precheck line {index}" for index in range(1, 18)),
                'Loading "magic_drc.tcl" from command line.',
                bundler.EXPECTED_MAGIC_CALMA_WARNING,
                "Library written using GDS-II Release 3.0",
                f"Library name: {bundler.TOP}",
                "synthetic native precheck complete",
                "",
            ]
        )
        self.native_precheck_stdout = native_stdout
        self.native_precheck_stderr = ""
        self.native_precheck_summary: dict[str, object] = {
            "schema": 1,
            "top": bundler.TOP,
        }
        for label, pdk_version in bundler.EXPECTED_NATIVE_PRECHECK_PDK_VERSIONS.items():
            label_root = self.submission / "native_precheck" / label
            results = _write(
                label_root / "precheck/reports/results.xml", native_results
            )
            stdout = _write(label_root / "stdout.log", native_stdout)
            stderr = _write(label_root / "stderr.log", b"")
            diagnostic_audit = {
                "diagnostics": [
                    {
                        "context_after": [
                            "Library written using GDS-II Release 3.0",
                            f"Library name: {bundler.TOP}",
                        ],
                        "context_before": [
                            'Loading "magic_drc.tcl" from command line.'
                        ],
                        "disposition": (
                            "accepted-pinned-magic-gds-read-undo-diagnostic"
                        ),
                        "line": 19,
                        "stream": "stdout",
                        "text": bundler.EXPECTED_MAGIC_CALMA_WARNING,
                    }
                ],
                "schema": 1,
                "status": "accepted-exact",
                "stderr": {
                    "artifact": "stderr.log",
                    "bytes": stderr.stat().st_size,
                    "sha256": _sha(stderr),
                },
                "stdout": {
                    "artifact": "stdout.log",
                    "bytes": stdout.stat().st_size,
                    "sha256": _sha(stdout),
                },
                "unexpected_count": 0,
            }
            self.native_precheck_summary[label] = {
                "checks": len(bundler.EXPECTED_PRECHECKS),
                "diagnostic_audit": diagnostic_audit,
                "gds_sha256": self.gds_sha,
                "pdk_version": pdk_version,
                "results_sha256": _sha(results),
                "status": "clean",
            }
        _write_json(
            self.submission / "native_precheck" / "summary.json",
            self.native_precheck_summary,
        )

        fpga_build = self.fpga / "build"
        bitstream = _write(fpga_build / f"{bundler.TOP}.bin", b"synthetic bitstream\n")
        self.fpga_sha = _sha(bitstream)
        fpga_generated = _write(self.fpga / "src" / "generated.v", generated.read_bytes())
        hashed_names = {
            "wrapper_sha256": "wrap.v",
            "pcf_sha256": "fabricfox-v2.pcf",
            "preflight_sha256": "fpga-preflight.ys",
            "synthesis_script_sha256": "fpga.ys",
            "abc9_sha256": "abc9.script",
            "netlist_sha256": f"{bundler.TOP}.json",
            "asc_sha256": f"{bundler.TOP}.asc",
            "synth_log_sha256": "01-synth.log",
            "nextpnr_log_sha256": "02-nextpnr.log",
        }
        placed: dict[str, object] = {
            "representation": "circt-direct",
            "device": "up5k",
            "package": "sg48",
            "seed": bundler.FPGA_PLACEMENT_SEED,
            "device_logic_cells": 5280,
            "target_clock_mhz": 25.175,
            "placement_clock_mhz": 27.6925,
            "lut4_limit": 792,
            "logic_cell_limit": 1056,
            "lut4": 500,
            "logic_cells": 750,
            "clock_mhz": 30.0,
            "bitstream_bytes": bitstream.stat().st_size,
            "bitstream_sha256": self.fpga_sha,
            "generated_sha256": _sha(fpga_generated),
        }
        for field, filename in hashed_names.items():
            if filename == f"{bundler.TOP}.json":
                artifact = _write_json(
                    fpga_build / filename,
                    {
                        "modules": {
                            "SB_LUT4": {
                                "attributes": {"blackbox": "1"},
                                "cells": {},
                            },
                            "tt_fpga_top": {
                                "attributes": {"top": "1"},
                                "cells": {
                                    f"lut{index}": {"type": "SB_LUT4"}
                                    for index in range(500)
                                }
                            }
                        }
                    },
                )
            else:
                artifact = _write(fpga_build / filename, f"synthetic {filename}\n")
            placed[field] = _sha(artifact)
        def candidate_metrics(
            utilization: float, apd: float, byte_count: int
        ) -> dict[str, object]:
            return {
                "asic_apd": apd,
                "asic_area_um2": 14000.0,
                "asic_hold_slack_ns": 0.1,
                "asic_hold_tns_ns": 0.0,
                "asic_max_wire_length_um": 300.0,
                "asic_power_w": 0.001,
                "asic_setup_slack_ns": 1.0,
                "asic_setup_tns_ns": 0.0,
                "asic_utilization_pct": utilization,
                "asic_wire_length_threshold_um": 440.0,
                "bytes": byte_count,
            }
        baseline_metrics = candidate_metrics(88.0, 200.0, 18000)
        direct_metrics = candidate_metrics(89.0, 100.0, 53000)
        shared_metrics = candidate_metrics(91.0, 110.0, 91000)
        self.build: dict[str, object] = {
            "arch": "amd64",
            "baseline_metrics": baseline_metrics,
            "candidates": [
                {"metrics": baseline_metrics, "recipe": "baseline", "rejected": None},
                {"metrics": direct_metrics, "recipe": "circt-direct", "rejected": None},
                {"metrics": shared_metrics, "recipe": "circt-shared", "rejected": None},
            ],
            "design_sha256": self.design_sha,
            "failures": [],
            "fpga_placed": placed,
            "kind": "build",
            "provenance": self.provenance,
            "schema": 1,
            "selected": "circt-direct",
            "selected_metrics": direct_metrics,
            "top": bundler.TOP,
        }
        self.write_build_reports()

        sdf_paths: list[Path] = []
        sdf_corners: dict[str, object] = {}
        for corner in sorted(bundler.EXPECTED_SDF_CORNERS):
            relative = f"sdf/{corner}/{bundler.TOP}__{corner}.sdf"
            path = _write(
                self.sdf / relative,
                "(DELAYFILE\n"
                f' (DESIGN "{bundler.TOP}")\n'
                " (INTERCONNECT clk cell.A (1:1:1) (1:1:1))\n"
                " (IOPATH A Y (1:1:1) (1:1:1))\n"
                " (TIMINGCHECK (SETUP A (posedge clk) (1:1:1)))\n"
                ")\n",
            )
            sdf_paths.append(path)
            sdf_corners[corner] = {
                "artifact": relative,
                "bytes": path.stat().st_size,
                "raw_inventory": copy.deepcopy(
                    bundler.EXPECTED_STOCK_SDF_GROUP_COUNTS
                ),
                "sha256": _sha(path),
                "source": (
                    f"55-openroad-stapostpnr/{corner}/"
                    f"{bundler.TOP}__{corner}.sdf"
                ),
            }
        self.sdf_report = {
            "artifacts": [_artifact(path, self.sdf) for path in sdf_paths],
            "corners": sdf_corners,
            "kind": "stock-sdf",
            "pdk": bundler.EXPECTED_BASE_PDK_METADATA,
            "raw_inventory_contract": copy.deepcopy(
                bundler.EXPECTED_STOCK_SDF_GROUP_COUNTS
            ),
            "schema": 1,
            "status": "hash-bound",
            "timing_authority": "OpenROAD.STAPostPNR",
            "top": bundler.TOP,
        }
        self.write_sdf_report()

        stock_logical = _write(
            self.lvs / f"final/{bundler.TOP}.nl.v", self.final_logical_bytes
        )
        stock_powered = _write(
            self.lvs / f"final/{bundler.TOP}.pnl.v", self.final_powered_bytes
        )
        stock_metrics = {
            name: 0 for name in bundler.EXPECTED_STOCK_SIGNOFF_METRICS
        }
        for corner in bundler.EXPECTED_SDF_CORNERS:
            for prefix in (
                "design__max_cap_violation__count__corner:",
                "design__max_fanout_violation__count__corner:",
                "design__max_slew_violation__count__corner:",
                "timing__hold_vio__count__corner:",
                "timing__setup_vio__count__corner:",
            ):
                stock_metrics[prefix + corner] = 0
        stock_metrics["flow__errors__count"] = 0
        stock_metrics_path = _write_json(
            self.lvs / "final/metrics.json", stock_metrics
        )
        layout_spice = _write(
            self.lvs / "layout.spice",
            f".subckt {bundler.TOP} clk rst_n VPWR VGND\n.ends\n",
        )
        def netgen_comparison(
            name: str, devices: list[list[object]], nets: int, pins: list[str]
        ) -> dict[str, object]:
            return {
                "badelements": [],
                "badnets": [],
                "devices": [copy.deepcopy(devices), copy.deepcopy(devices)],
                "name": [name, name],
                "nets": [nets, nets],
                "pins": [pins, list(pins)],
            }

        self.netgen_records = [
            {"pins": [["1", "2"], ["1", "2"]]}
            for _ in range(bundler.EXPECTED_NETGEN_PINS_ONLY_RECORD_COUNT)
        ]
        self.netgen_records.extend(
            netgen_comparison(
                f"sky130_fd_sc_hd__synthetic_{index:02d}",
                [["synthetic-device", 1]],
                2,
                ["A", "X"],
            )
            for index in range(
                bundler.EXPECTED_NETGEN_FULL_RECORD_COUNT
                - len(bundler.EXPECTED_NETGEN_SPECIAL_CELLS)
                - 1
            )
        )
        for name, expected in bundler.EXPECTED_NETGEN_SPECIAL_CELLS.items():
            devices = expected["devices"]
            nets = expected["nets"]
            pins = expected["pins"]
            assert isinstance(devices, list)
            assert isinstance(nets, int)
            assert isinstance(pins, list)
            self.netgen_records.append(
                netgen_comparison(name, devices, nets, pins)
            )
        self.netgen_records.append(
            netgen_comparison(
                bundler.TOP,
                [["synthetic-top-device", 1]],
                42,
                ["clk", "rst_n"],
            )
        )
        assert len(self.netgen_records) == bundler.EXPECTED_NETGEN_RECORD_COUNT
        result_json = _write_json(
            self.lvs / "netgen/lvs.netgen.json", self.netgen_records
        )
        result_report = _write(
            self.lvs / "netgen/lvs.netgen.rpt",
            "Synthetic Netgen evidence\nFinal result: Circuits match uniquely.\n",
        )
        run_root = "/workspace/build/gds/project/runs/wokwi"
        pdk_root = (
            "/workspace/build/gds/pdk/ciel/sky130/versions/"
            + bundler.EXPECTED_BASE_PDK_METADATA["PDK_VERSION"]
        )
        librelane_root = (
            "/nix/store/synthetic-python-env/lib/python3.13/site-packages"
        )
        librelane_setup = (
            f"{librelane_root}/librelane/scripts/netgen/setup.tcl"
        )
        model_paths = [
            f"{pdk_root}/sky130A/libs.ref/sky130_fd_sc_hd/spice/{name}"
            for name, _ in bundler.EXPECTED_STOCK_LVS_MODELS
        ]
        pdk_setup = (
            f"{pdk_root}/sky130A/libs.tech/netgen/sky130A_setup.tcl"
        )
        fill_input = {
            "gds": None,
            "nl": f"{run_root}/44-openroad-detailedrouting/{bundler.TOP}.nl.v",
            "pnl": f"{run_root}/44-openroad-detailedrouting/{bundler.TOP}.pnl.v",
            "spice": None,
        }
        fill_output = {
            "gds": None,
            "nl": f"{run_root}/52-openroad-fillinsertion/{bundler.TOP}.nl.v",
            "pnl": f"{run_root}/52-openroad-fillinsertion/{bundler.TOP}.pnl.v",
            "spice": None,
        }
        extraction_input = {
            "gds": f"{run_root}/57-magic-streamout/{bundler.TOP}.gds",
            "nl": fill_output["nl"],
            "pnl": fill_output["pnl"],
            "spice": None,
        }
        extraction_output = {
            **extraction_input,
            "spice": (
                f"{run_root}/68-magic-spiceextraction/{bundler.TOP}.spice"
            ),
        }

        def raw_state(
            views: dict[str, str | None], infinity_keys: frozenset[str]
        ) -> dict[str, object]:
            return {
                **views,
                "metrics": {
                    **{name: 0 for name in bundler.EXPECTED_LVS_METRICS},
                    **{name: math.inf for name in infinity_keys},
                },
            }

        raw_provenance: dict[tuple[str, str], Path] = {}

        def raw_json(label: str, name: str, value: object) -> None:
            raw_provenance[(label, name)] = _write_json(
                self.lvs / f"provenance/{label}/{name}", value
            )

        def raw_text(label: str, name: str, value: str) -> None:
            raw_provenance[(label, name)] = _write(
                self.lvs / f"provenance/{label}/{name}", value
            )

        raw_json(
            "fill_insertion",
            "config.json",
            {
                "PDK": "sky130A",
                "PDK_ROOT": pdk_root,
                "meta": {
                    "librelane_version": "3.0.5",
                    "step": "OpenROAD.FillInsertion",
                },
            },
        )
        raw_json(
            "fill_insertion",
            "state_in.json",
            raw_state(fill_input, bundler.EXPECTED_FILL_STATE_INFINITY_KEYS),
        )
        raw_json(
            "fill_insertion",
            "state_out.json",
            raw_state(fill_output, bundler.EXPECTED_FILL_STATE_INFINITY_KEYS),
        )
        raw_text(
            "fill_insertion",
            "COMMANDS",
            "openroad -exit -no_splash -metrics "
            f"{run_root}/52-openroad-fillinsertion/or_metrics_out.json "
            f"{librelane_root}/librelane/scripts/openroad/fill.tcl\n",
        )
        raw_json(
            "spice_extraction",
            "config.json",
            {
                "MAGIC_EXT_ABSTRACT": False,
                "MAGIC_EXT_ABSTRACT_CELLS": None,
                "MAGIC_EXT_SHORT_RESISTOR": False,
                "MAGIC_EXT_UNIQUE": "all",
                "MAGIC_EXT_USE_GDS": True,
                "PDK": "sky130A",
                "PDK_ROOT": pdk_root,
                "meta": {
                    "librelane_version": "3.0.5",
                    "step": "Magic.SpiceExtraction",
                },
            },
        )
        raw_json(
            "spice_extraction",
            "state_in.json",
            raw_state(
                extraction_input, bundler.EXPECTED_SIGNOFF_STATE_INFINITY_KEYS
            ),
        )
        raw_json(
            "spice_extraction",
            "state_out.json",
            raw_state(
                extraction_output, bundler.EXPECTED_SIGNOFF_STATE_INFINITY_KEYS
            ),
        )
        raw_text(
            "spice_extraction",
            "_env.tcl",
            f"set ::env(CURRENT_GDS) {extraction_input['gds']}\n"
            f"set ::env(SAVE_SPICE) {extraction_output['spice']}\n",
        )
        raw_text(
            "spice_extraction",
            "COMMANDS",
            "magic -dnull -noconsole -rcfile "
            f"{pdk_root}/sky130A/libs.tech/magic/sky130A.magicrc "
            f"{librelane_root}/librelane/scripts/magic/wrapper.tcl\n",
        )
        raw_json(
            "lvs",
            "config.json",
            {
                "CELL_SPICE_MODELS": model_paths,
                "EXTRA_SPICE_MODELS": None,
                "LVS_FLATTEN_CELLS": None,
                "LVS_IGNORE_CELLS": None,
                "LVS_INCLUDE_MARCO_NETLISTS": False,
                "NETGEN_SETUP": pdk_setup,
                "PAD_SPICE_MODELS": None,
                "PDK": "sky130A",
                "PDK_ROOT": pdk_root,
                "SPICE_MODELS": None,
                "meta": {
                    "librelane_version": "3.0.5",
                    "step": "Netgen.LVS",
                },
            },
        )
        raw_json(
            "lvs",
            "state_in.json",
            raw_state(
                extraction_output, bundler.EXPECTED_SIGNOFF_STATE_INFINITY_KEYS
            ),
        )
        raw_json(
            "lvs",
            "state_out.json",
            raw_state(
                extraction_output, bundler.EXPECTED_SIGNOFF_STATE_INFINITY_KEYS
            ),
        )
        raw_text(
            "lvs",
            "_env.tcl",
            f"set ::env(NETGEN_SETUP) {pdk_setup}\n"
            f"set ::env(CURRENT_SPICE) {extraction_output['spice']}\n"
            f"set ::env(CURRENT_PNL) {extraction_output['pnl']}\n",
        )
        raw_text(
            "lvs",
            "COMMANDS",
            f"netgen -batch source {run_root}/70-netgen-lvs/lvs_script.lvs\n",
        )
        script_lines = [
            f"set circuit1 [readnet spice {extraction_output['spice']}]",
            "set circuit2 [readnet verilog /dev/null]",
        ]
        for model in model_paths:
            script_lines.extend(
                (
                    f'''puts "Reading SPICE netlist file '{model}'..."''',
                    f"readnet spice {model} $circuit2",
                )
            )
        script_lines.extend(
            (
                f'''puts "Reading Verilog netlist file '{extraction_output['pnl']}'..."''',
                f"readnet verilog {extraction_output['pnl']} $circuit2",
                f'lvs "$circuit1 {bundler.TOP}" "$circuit2 {bundler.TOP}" '
                f"{librelane_setup} {run_root}/70-netgen-lvs/reports/"
                "lvs.netgen.rpt -blackbox -json",
            )
        )
        lvs_script = _write(
            self.lvs / "netgen/lvs_script.lvs", "\n".join(script_lines) + "\n"
        )
        pdk_view_paths: list[Path] = []
        pdk_views: dict[str, object] = {"CELL_LEFS": [], "TECH_LEFS": {}}
        for artifact, identity in bundler.EXPECTED_STOCK_PDK_VIEW_FILES.items():
            data = f"synthetic untouched stock PDK view: {artifact}\n".encode()
            path = _write(self.lvs / artifact, data)
            assert path.stat().st_size == identity["bytes"]
            assert _sha(path) == identity["sha256"]
            record = {
                "artifact": artifact,
                "bytes": path.stat().st_size,
                "pdk_path": identity["pdk_path"],
                "sha256": _sha(path),
            }
            if "/techlef/" in artifact:
                corner = next(
                    corner
                    for corner, critical in bundler.EXPECTED_STOCK_PDK_REPORT[
                        "critical_views"
                    ]["TECH_LEFS"].items()
                    if critical["pdk_path"] == identity["pdk_path"]
                )
                pdk_views["TECH_LEFS"][corner] = record
            else:
                pdk_views["CELL_LEFS"].append(record)
            pdk_view_paths.append(path)
        pdk_views["CELL_LEFS"].sort(
            key=lambda record: bundler.EXPECTED_RESOLVED_CELL_LEFS.index(
                record["pdk_path"]
            )
        )
        lvs_paths = (
            stock_logical,
            stock_powered,
            stock_metrics_path,
            layout_spice,
            result_json,
            result_report,
            lvs_script,
            *pdk_view_paths,
            *raw_provenance.values(),
        )
        lvs_diagnostics = [
            *bundler.EXPECTED_NETGEN_NAMESPACE_WARNINGS,
            bundler.EXPECTED_LVS_MIXED_FORMAT_WARNING,
            bundler.EXPECTED_LVS_MIXED_FORMAT_WARNING,
        ]
        self.lvs_report = {
            "artifacts": [
                _artifact(path, self.lvs)
                for path in sorted(
                    lvs_paths, key=lambda item: item.relative_to(self.lvs).as_posix()
                )
            ],
            "binding": {
                "final_gds_to_layout_spice": "verified",
                "final_logical_and_powered_sibling_views": "verified",
                "final_powered_netlist_to_circuit2": "verified",
                "final_powered_netlist_to_submission": "verified",
                "layout_spice_to_circuit1": "verified",
            },
            "final_gds_sha256": self.gds_sha,
            "final_logical_netlist": {
                "artifact": f"final/{bundler.TOP}.nl.v",
                "ordinal": 52,
                "run_path": f"52-openroad-fillinsertion/{bundler.TOP}.nl.v",
                "sha256": _sha(stock_logical),
                "step": "OpenROAD.FillInsertion",
            },
            "final_powered_netlist": {
                "artifact": f"final/{bundler.TOP}.pnl.v",
                "ordinal": 52,
                "run_path": f"52-openroad-fillinsertion/{bundler.TOP}.pnl.v",
                "sha256": _sha(stock_powered),
                "step": "OpenROAD.FillInsertion",
            },
            "ignored_cells": [],
            "kind": "stock-lvs",
            "layout_spice": {
                "artifact": "layout.spice",
                "run_path": f"68-magic-spiceextraction/{bundler.TOP}.spice",
                "sha256": _sha(layout_spice),
                "step": "Magic.SpiceExtraction",
            },
            "lvs": {
                "diagnostic_audit": {
                    "disposition": "accepted-pinned-stock-netgen-diagnostics",
                    "expected_count": len(lvs_diagnostics),
                    "expected_lines": lvs_diagnostics,
                    "log_sha256": _sha(self.diagnostics / "netgen-lvs.log"),
                    "unexpected_count": 0,
                },
                "result_json_artifact": "netgen/lvs.netgen.json",
                "result_json_sha256": _sha(result_json),
                "result_record_count": len(self.netgen_records),
                "result_report_artifact": "netgen/lvs.netgen.rpt",
                "result_report_sha256": _sha(result_report),
                "script_artifact": "netgen/lvs_script.lvs",
                "script_sha256": _sha(lvs_script),
                "setup_path": librelane_setup,
                "setup_sha256": (
                    bundler.EXPECTED_STOCK_LVS_LIBRELANE_SETUP_SHA256
                ),
                "step": "Netgen.LVS",
            },
            "metrics": {
                name: 0 for name in sorted(bundler.EXPECTED_LVS_METRICS)
            },
            "metrics_artifact": "final/metrics.json",
            "pdk": bundler.EXPECTED_BASE_PDK_METADATA,
            "pdk_model_inventory": [
                {"name": name, "ordinal": ordinal, "sha256": sha256}
                for ordinal, (name, sha256) in enumerate(
                    bundler.EXPECTED_STOCK_LVS_MODELS
                )
            ],
            "pdk_netgen_setup": {
                "pdk_path": "sky130A/libs.tech/netgen/sky130A_setup.tcl",
                "sha256": bundler.EXPECTED_STOCK_LVS_PDK_SETUP_SHA256,
            },
            "pdk_views": pdk_views,
            "schema": 1,
            "status": "matched",
            "step_provenance": {
                label: {
                    "artifacts": [
                        {
                            "name": name,
                            "sha256": _sha(raw_provenance[(label, name)]),
                        }
                        for name in names
                    ],
                    "ordinal": ordinal,
                    "step": step,
                }
                for label, (
                    ordinal,
                    step,
                    names,
                ) in bundler.EXPECTED_STOCK_LVS_STAGES.items()
            },
            "top": bundler.TOP,
        }
        self.write_lvs_report()

        cases = "".join(
            f'<testcase name="{name}" time="0.1"/>' for name in bundler.EXPECTED_PRECHECKS
        )
        _write(
            self.official_reports / "results.xml",
            f'<testsuites><testsuite name="Tiny Tapeout Prechecks">{cases}</testsuite></testsuites>\n',
        )
        _write(self.official_reports / "results.md", "# Synthetic clean precheck\n")

        board_artifact = _write(
            self.board / "artifacts" / "synthetic-capture.txt",
            "synthetic verifier regression artifact\n",
        )
        integration_release = {
            "top": bundler.TOP,
            "clock_hz": 25_175_000,
            "built_at": "2026-08-10T09:00:00Z",
            "source_commit": COMMIT,
            "source_sha256": SOURCE_DIGEST,
            "bitstream_sha256": "sha256:" + self.fpga_sha,
            "gds_sha256": "sha256:" + self.gds_sha,
        }
        integration_artifacts = {
            target: _write_json(
                self.board / "artifacts" / f"synthetic-integration-{target}.json",
                board_fixture._synthetic_integration_report(target, integration_release),
            )
            for target in ("fpga", "asic")
        }
        evidence = board_fixture._synthetic_evidence(
            verify_board_qualification._hash_file(board_artifact),
            {
                target: verify_board_qualification._hash_file(path)
                for target, path in integration_artifacts.items()
            },
        )
        evidence["release"].update(
            {
                "source_commit": COMMIT,
                "source_sha256": SOURCE_DIGEST,
                "bitstream_sha256": "sha256:" + self.fpga_sha,
                "gds_sha256": "sha256:" + self.gds_sha,
            }
        )
        qualification = _write_json(self.board / "qualification.json", evidence)
        board_summary = verify_board_qualification.verify_bundle(
            qualification,
            verify_board_qualification.ExpectedRelease(
                source_commit=COMMIT,
                source_sha256=SOURCE_DIGEST,
                bitstream_sha256="sha256:" + self.fpga_sha,
                gds_sha256="sha256:" + self.gds_sha,
            ),
            as_of=AS_OF,
        )
        _write_json(self.board / "verification-report.json", board_summary)

        self.docs_sha = _sha(self.docs_pdf)
        physical_raw = [
            _write(
                self.physical / name,
                "clk period_min = 12.45 fmax = 80.33\n"
                if name.endswith("/clock.rpt")
                else f"synthetic physical report: {name}\n",
            )
            for name in sorted(bundler.EXPECTED_PHYSICAL_REPORTS)
        ]
        physical_signoff = {
            "audited_tool_warnings": 0,
            "hold_slack_ns": 0.1,
            "hold_tns_ns": 0,
            "ir_drop_limit_v": 0.09,
            "ir_source_points_per_net": 80,
            "ir_vgnd_drop_worst_v": 0.02,
            "ir_vpwr_drop_worst_v": 0.03,
            "max_wire_length_um": 427.75,
            "setup_slack_ns": 0.2,
            "setup_tns_ns": 0,
            "sta_corner_count": 9,
            "status": "clean",
            "wire_length_threshold_um": 440.0,
        }
        self.physical_report = {
            "artifacts": [_artifact(path, self.physical) for path in physical_raw],
            "kind": "physical-signoff",
            "schema": 1,
            "signoff": physical_signoff,
            "status": "clean",
            "top": bundler.TOP,
        }
        physical_report = _write_json(self.physical / "report.json", self.physical_report)
        _write(self.physical / "report.sha256", f"{_sha(physical_report)}  report.json\n")
        preliminary = self.inputs("unused-manifest.json", "unused-archive.tar.gz")
        self.gds: dict[str, object] = {
            "arch": "amd64",
            "area_metrics": (
                "build/gds/project/runs/wokwi/51-checker-wirelength/state_out.json"
            ),
            "design_sha256": self.design_sha,
            "final_metrics": "build/gds/project/runs/wokwi/final/metrics.json",
            "gds": "confirmed",
            "kind": "gds",
            "native_precheck_hardening_pdk_supplemental": copy.deepcopy(
                self.native_precheck_summary["hardening-pdk-supplemental"]
            ),
            "native_precheck_official_pdk_supplemental": copy.deepcopy(
                self.native_precheck_summary["official-pdk-supplemental"]
            ),
            "post_layout": {
                "lvs": self.lvs_report,
                "sdf": self.sdf_report,
                "status": "clean",
            },
            "placement_density_limit_pct": 90.0,
            "placement_target_density_pct": 90.0,
            "pre_fill_active_instance_area_um2": 8246.65,
            "pre_fill_active_utilization_pct": 50.0,
            "provenance": self.provenance,
            "release_artifacts": bundler._release_artifacts(preliminary),
            "schema": 1,
            "signoff": {
                **copy.deepcopy(physical_signoff),
                "expected_tool_diagnostics": copy.deepcopy(self.diagnostics_report),
                "physical_signoff_evidence": copy.deepcopy(self.physical_report),
            },
            "tile_allocation": "1x1",
            "top": bundler.TOP,
            "stock_pdk": copy.deepcopy(bundler.EXPECTED_STOCK_PDK_REPORT),
            "utilization_limit_pct": 90.0,
            "wire_length_threshold_um": 440.0,
        }
        _write_json(self.gds_report, self.gds)

    def write_lvs_report(self) -> None:
        report_path = _write_json(self.lvs / "report.json", self.lvs_report)
        _write(self.lvs / "report.sha256", f"{_sha(report_path)}  report.json\n")

    def write_build_reports(self) -> None:
        build_bytes = json.dumps(self.build, indent=2, sort_keys=True) + "\n"
        _write(self.build_report, build_bytes)
        _write(self.fpga / "build" / "strict-report.json", build_bytes)

    def write_sdf_report(self) -> None:
        report_path = _write_json(self.sdf / "report.json", self.sdf_report)
        _write(self.sdf / "report.sha256", f"{_sha(report_path)}  report.json\n")

    def write_diagnostics_report(self) -> None:
        report_path = _write_json(
            self.diagnostics / "report.json", self.diagnostics_report
        )
        _write(
            self.diagnostics / "report.sha256",
            f"{_sha(report_path)}  report.json\n",
        )

    def write_gds_report(self) -> None:
        post_layout = self.gds["post_layout"]
        assert isinstance(post_layout, dict)
        post_layout["lvs"] = self.lvs_report
        post_layout["sdf"] = self.sdf_report
        post_layout["status"] = "clean"
        self.gds["release_artifacts"] = bundler._release_artifacts(self.inputs())
        _write_json(self.gds_report, self.gds)

    def write_physical_report(self) -> None:
        report_path = _write_json(self.physical / "report.json", self.physical_report)
        _write(self.physical / "report.sha256", f"{_sha(report_path)}  report.json\n")

    def inputs(self, manifest_name: str = "manifest.json", archive_name: str = "release.tar.gz") -> bundler.ReleaseInputs:
        return bundler.ReleaseInputs(
            native_build_report=self.build_report,
            native_gds_report=self.gds_report,
            submission_dir=self.submission,
            official_submission_dir=self.official_submission,
            gds_render=self.gds_render,
            fpga_dir=self.fpga,
            official_precheck_reports=self.official_reports,
            sdf_dir=self.sdf,
            lvs_dir=self.lvs,
            diagnostics_dir=self.diagnostics,
            physical_signoff_dir=self.physical,
            docs_pdf=self.docs_pdf,
            board_dir=self.board,
            board_bom=verify_board_qualification.DEFAULT_BOM,
            board_schema=verify_board_qualification.DEFAULT_SCHEMA,
            workflow_gates=self.workflow_gates,
            qualification_as_of=AS_OF,
            expected_commit=COMMIT,
            expected_source_digest=SOURCE_DIGEST,
            expected_design_sha256=self.design_sha,
            expected_gds_sha256=self.gds_sha,
            expected_fpga_sha256=self.fpga_sha,
            expected_docs_sha256=self.docs_sha,
            output_manifest=self.root / manifest_name,
            output_archive=self.root / archive_name,
        )


class ReleaseBundleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(
            prefix="synthetic-release-bundle-",
            dir=Path(tempfile.gettempdir()).resolve(),
        )
        self.root = Path(self.temporary.name)
        resolved = _synthetic_resolved_configuration()
        _, count, path_digest = bundler._resolved_stock_pdk_path_inventory(resolved)
        self.assertEqual(count, bundler.EXPECTED_RESOLVED_PDK_PATH_COUNT)
        stock_pdk_report, view_contract = _synthetic_stock_pdk_contract()
        self.synthetic_pdk_view_files = view_contract["files"]
        self.constant_patchers: list[object] = [
            mock.patch.object(
                bundler,
                "EXPECTED_RESOLVED_PDK_PATH_INVENTORY_SHA256",
                path_digest,
            ),
            mock.patch.object(
                bundler,
                "EXPECTED_STOCK_PDK_REPORT",
                stock_pdk_report,
            ),
            mock.patch.object(
                bundler,
                "EXPECTED_STOCK_PDK_VIEW_FILES",
                view_contract["expected"],
            ),
            mock.patch.object(
                bundler,
                "EXPECTED_STOCK_SDF_GROUP_COUNTS",
                {"INTERCONNECT": 1, "IOPATH": 1, "TIMINGCHECK": 1},
            ),
        ]
        for patcher in self.constant_patchers:
            patcher.start()
        self.release = SyntheticRelease(self.root)

    def tearDown(self) -> None:
        for patcher in reversed(self.constant_patchers):
            patcher.stop()
        self.temporary.cleanup()

    def assert_fails(self, inputs: bundler.ReleaseInputs | None = None) -> None:
        inputs = inputs or self.release.inputs()
        with self.assertRaises(bundler.BundleError):
            bundler.create_release_bundle(inputs)
        self.assertFalse(inputs.output_manifest.exists())
        self.assertFalse(inputs.output_archive.exists())

    def assert_fpga_placement_fails(self, changes: dict[str, object]) -> None:
        report = copy.deepcopy(self.release.build)
        placed = report["fpga_placed"]
        assert isinstance(placed, dict)
        placed.update(changes)
        with self.assertRaises(bundler.BundleError):
            bundler._validate_build_report(
                report,
                self.release.inputs(),
                "synthetic FPGA report",
            )

    def write_packaged_floorplan_metrics(
        self, *, core: str, stdcell: str, macros: str, reported: str
    ) -> None:
        _write(
            self.release.submission / "tt_submission/stats/metrics.csv",
            (
                "Metric,Value\r\n"
                f"design__core__area,{core}\r\n"
                f"design__instance__area__stdcell,{stdcell}\r\n"
                f"design__instance__area__macros,{macros}\r\n"
                f"design__instance__utilization,{reported}\r\n"
            ).encode("ascii"),
        )
        self.release.write_gds_report()

    def bind_native_precheck_logs(
        self,
        *,
        label: str = "hardening-pdk-supplemental",
        stdout: str | bytes | None = None,
        stderr: str | bytes | None = None,
        refresh_identities: bool = True,
        audit_changes: dict[str, object] | None = None,
    ) -> None:
        label_root = self.release.submission / "native_precheck" / label
        stdout_path = label_root / "stdout.log"
        stderr_path = label_root / "stderr.log"
        if stdout is not None:
            _write(stdout_path, stdout)
        if stderr is not None:
            _write(stderr_path, stderr)
        summary = copy.deepcopy(self.release.native_precheck_summary)
        record = summary[label]
        assert isinstance(record, dict)
        audit = record["diagnostic_audit"]
        assert isinstance(audit, dict)
        if refresh_identities:
            audit["stdout"] = {
                "artifact": "stdout.log",
                "bytes": stdout_path.stat().st_size,
                "sha256": _sha(stdout_path),
            }
            audit["stderr"] = {
                "artifact": "stderr.log",
                "bytes": stderr_path.stat().st_size,
                "sha256": _sha(stderr_path),
            }
        if audit_changes:
            audit.update(audit_changes)
        self.release.native_precheck_summary = summary
        _write_json(
            self.release.submission / "native_precheck/summary.json", summary
        )
        self.release.gds = copy.deepcopy(self.release.gds)
        field = {
            "hardening-pdk-supplemental": (
                "native_precheck_hardening_pdk_supplemental"
            ),
            "official-pdk-supplemental": (
                "native_precheck_official_pdk_supplemental"
            ),
        }[label]
        self.release.gds[field] = copy.deepcopy(record)
        self.release.gds["release_artifacts"] = bundler._release_artifacts(
            self.release.inputs()
        )
        self.release.write_gds_report()

    def test_complete_bundle_is_byte_reproducible_and_canonical(self) -> None:
        first_inputs = self.release.inputs("manifest-one.json", "release-one.tar.gz")
        second_inputs = self.release.inputs("manifest-two.json", "release-two.tar.gz")
        first = bundler.create_release_bundle(first_inputs)
        second = bundler.create_release_bundle(second_inputs)
        self.assertEqual(first_inputs.output_manifest.read_bytes(), second_inputs.output_manifest.read_bytes())
        self.assertEqual(first_inputs.output_archive.read_bytes(), second_inputs.output_archive.read_bytes())
        self.assertEqual(first["archive_sha256"], second["archive_sha256"])
        archive_bytes = first_inputs.output_archive.read_bytes()
        self.assertEqual(archive_bytes[4:8], b"\0\0\0\0")
        with tarfile.open(first_inputs.output_archive, "r:gz") as archive:
            names = archive.getnames()
            self.assertEqual(names, sorted(names, key=lambda name: name.encode("utf-8")))
            manifest_member = archive.extractfile("release-manifest.json")
            self.assertIsNotNone(manifest_member)
            assert manifest_member is not None
            self.assertEqual(manifest_member.read(), first_inputs.output_manifest.read_bytes())
            for member in archive.getmembers():
                self.assertEqual((member.uid, member.gid, member.mtime), (0, 0, 0))
                self.assertEqual(member.mode, 0o755 if member.isdir() else 0o644)
        manifest = json.loads(first_inputs.output_manifest.read_text(encoding="utf-8"))
        self.assertEqual(manifest["status"], "release-evidence-complete")
        self.assertEqual(manifest["identities"]["gds_sha256"], self.release.gds_sha)
        self.assertEqual(manifest["evidence"]["stock_lvs"], "matched")
        self.assertEqual(
            manifest["evidence"]["expected_tool_diagnostics"], "accepted-exact"
        )
        self.assertEqual(
            manifest["evidence"]["official_root_gds"],
            "runtime-timestamps-normalized-byte-identical",
        )
        self.assertEqual(manifest["evidence"]["official_root_oasis"], "byte-identical")
        self.assertEqual(
            manifest["independent_layout_identity"],
            {
                "canonical_gds_sha256": hashlib.sha256(
                    bundler._canonical_gds_identity_bytes(
                        _synthetic_gds(), "synthetic GDS"
                    )[0]
                ).hexdigest(),
                "comparison": (
                    "gds-runtime-timestamps-normalized-and-oasis-byte-identical"
                ),
                "native_gds_sha256": self.release.gds_sha,
                "oas_sha256": _sha(
                    self.release.submission
                    / "tt_submission"
                    / f"{bundler.TOP}.oas"
                ),
                "official_gds_sha256": self.release.gds_sha,
                "timestamp_record_count": 2,
            },
        )
        self.assertEqual(
            manifest["hard_limits"],
            {
                "fpga_lut4": {
                    "comparison": "strictly-less-than",
                    "limit": 792,
                    "observed": 500,
                    "source": "independently-counted-mapped-netlist-cells",
                },
                "placement_density_pct": {
                    "comparison": "less-than-or-equal",
                    "limit": 90.0,
                    "observed": 90.0,
                    "source": "packaged-resolved-configuration",
                },
                "tile_allocation": {
                    "comparison": "exact",
                    "limit": "1x1",
                    "observed": "1x1",
                    "source": "canonical-submission-metadata-and-resolved-die",
                },
                "utilization_pct": {
                    "comparison": "strictly-less-than",
                    "limit": 90.0,
                    "observed": 50.0,
                    "source": "packaged-active-area-divided-by-exact-1x1-core",
                },
            },
        )
        self.assertIn("post-layout/stock-lvs/report.json", names)
        self.assertIn("post-layout/stock-sdf/report.json", names)
        self.assertIn("post-layout/expected-tool-diagnostics/report.json", names)
        self.assertIn("post-layout/expected-tool-diagnostics/harden.log", names)
        self.assertIn("post-layout/expected-tool-diagnostics/feedback.txt", names)
        self.assertIn("post-layout/expected-tool-diagnostics/feedback.xml", names)
        self.assertIn("post-layout/physical-signoff/report.json", names)
        self.assertIn("post-layout/physical-signoff/sta/summary.rpt", names)
        for label in bundler.EXPECTED_NATIVE_PRECHECK_PDK_VERSIONS:
            self.assertIn(
                f"submission/native_precheck/{label}/stdout.log", names
            )
            self.assertIn(
                f"submission/native_precheck/{label}/stderr.log", names
            )
        self.assertGreater(len(manifest["artifacts"]), 40)

    def test_tampered_physical_signoff_report_fails(self) -> None:
        _write(self.release.physical / "sta" / "summary.rpt", "tampered STA\n")
        self.assert_fails()

    def test_self_consistent_physical_signoff_omission_fails(self) -> None:
        missing = "sta/max_ff_n40C_1v95/checks.rpt"
        (self.release.physical / missing).unlink()
        self.release.physical_report["artifacts"] = [
            item
            for item in self.release.physical_report["artifacts"]
            if isinstance(item, dict) and item.get("path") != missing
        ]
        self.release.write_physical_report()
        signoff = self.release.gds["signoff"]
        assert isinstance(signoff, dict)
        signoff["physical_signoff_evidence"] = copy.deepcopy(
            self.release.physical_report
        )
        self.release.write_gds_report()
        self.assert_fails()

    def test_self_consistent_nonfinite_physical_clock_report_fails(self) -> None:
        relative = "sta/max_ff_n40C_1v95/clock.rpt"
        path = self.release.physical / relative
        _write(path, "clk period_min = INF fmax = INF\n")
        _refresh_artifact(
            self.release.physical_report, self.release.physical, path
        )
        self.release.write_physical_report()
        signoff = self.release.gds["signoff"]
        assert isinstance(signoff, dict)
        signoff["physical_signoff_evidence"] = copy.deepcopy(
            self.release.physical_report
        )
        self.release.write_gds_report()
        self.assert_fails()

    def test_invalid_clock_values_fail_producer_and_consumer(self) -> None:
        path = self.root / "invalid-clock.rpt"
        cases = {
            "nan-period": "NaN fmax = 80.33",
            "nan-fmax": "12.45 fmax = NaN",
            "zero-period": "0 fmax = 80.33",
            "zero-fmax": "12.45 fmax = 0",
            "negative-period": "-1 fmax = 80.33",
            "negative-fmax": "12.45 fmax = -1",
            "slow-period": "39.73 fmax = 80.33",
            "slow-fmax": "12.45 fmax = 25.174",
        }
        for name, values in cases.items():
            with self.subTest(name=name):
                _write(path, f"clk period_min = {values}\n")
                with self.assertRaises(producer_generate.GenerateError):
                    producer_generate.validate_sta_clock_report(path, name)
                with self.assertRaises(bundler.BundleError):
                    bundler._validate_sta_clock_report(path, name)

    def test_unreported_physical_signoff_file_fails(self) -> None:
        _write(self.release.physical / "unexpected.rpt", "unreported evidence\n")
        self.release.write_gds_report()
        self.assert_fails()

    def test_boolean_physical_warning_count_fails(self) -> None:
        physical_signoff = self.release.physical_report["signoff"]
        gds_signoff = self.release.gds["signoff"]
        assert isinstance(physical_signoff, dict) and isinstance(gds_signoff, dict)
        physical_signoff["audited_tool_warnings"] = False
        gds_signoff["audited_tool_warnings"] = False
        self.release.write_physical_report()
        gds_signoff["physical_signoff_evidence"] = copy.deepcopy(
            self.release.physical_report
        )
        self.release.write_gds_report()
        self.assert_fails()

    def test_noninteger_physical_counts_fail(self) -> None:
        physical_signoff = self.release.physical_report["signoff"]
        gds_signoff = self.release.gds["signoff"]
        assert isinstance(physical_signoff, dict) and isinstance(gds_signoff, dict)
        for field in ("ir_source_points_per_net", "sta_corner_count"):
            with self.subTest(field=field):
                original = physical_signoff[field]
                physical_signoff[field] = float(original)
                gds_signoff[field] = float(original)
                self.release.write_physical_report()
                gds_signoff["physical_signoff_evidence"] = copy.deepcopy(
                    self.release.physical_report
                )
                self.release.write_gds_report()
                self.assert_fails()
                physical_signoff[field] = original
                gds_signoff[field] = original

    def test_native_precheck_exact_diagnostic_contract_passes(self) -> None:
        summary = bundler._validate_native_prechecks(
            self.release.submission / "native_precheck",
            self.release.submission / "tt_submission" / f"{bundler.TOP}.gds",
        )
        self.assertEqual(summary, self.release.native_precheck_summary)

    def test_native_precheck_missing_diagnostic_fails(self) -> None:
        missing = self.release.native_precheck_stdout.replace(
            bundler.EXPECTED_MAGIC_CALMA_WARNING,
            "Calma GDS read completed.",
            1,
        )
        self.bind_native_precheck_logs(stdout=missing)
        self.assert_fails()

    def test_native_precheck_duplicate_diagnostic_fails(self) -> None:
        duplicated = (
            self.release.native_precheck_stdout
            + bundler.EXPECTED_MAGIC_CALMA_WARNING
            + "\n"
        )
        self.bind_native_precheck_logs(stdout=duplicated)
        self.assert_fails()

    def test_native_precheck_altered_diagnostic_fails(self) -> None:
        altered = self.release.native_precheck_stdout.replace(
            bundler.EXPECTED_MAGIC_CALMA_WARNING,
            "Warning: Calma reading is not undoable! I hope that's OK.",
            1,
        )
        self.bind_native_precheck_logs(stdout=altered)
        self.assert_fails()

    def test_native_precheck_diagnostic_on_stderr_fails(self) -> None:
        stdout = self.release.native_precheck_stdout.replace(
            bundler.EXPECTED_MAGIC_CALMA_WARNING,
            "Calma GDS read completed.",
            1,
        )
        self.bind_native_precheck_logs(
            stdout=stdout,
            stderr=bundler.EXPECTED_MAGIC_CALMA_WARNING + "\n",
        )
        self.assert_fails()

    def test_native_precheck_diagnostic_context_fails(self) -> None:
        wrong_context = self.release.native_precheck_stdout.replace(
            'Loading "magic_drc.tcl" from command line.',
            'Loading "other.tcl" from command line.',
            1,
        )
        self.bind_native_precheck_logs(stdout=wrong_context)
        self.assert_fails()

    def test_native_precheck_residual_diagnostic_fails(self) -> None:
        stdout = (
            self.release.native_precheck_stdout
            + "multi word tool prefix warning: unexpected\n"
        )
        self.bind_native_precheck_logs(stdout=stdout)
        self.assert_fails()

    def test_native_precheck_stale_log_identity_fails(self) -> None:
        stdout = self.release.native_precheck_stdout + "benign trailing line\n"
        self.bind_native_precheck_logs(
            stdout=stdout,
            refresh_identities=False,
        )
        self.assert_fails()

    def test_native_precheck_audit_record_tamper_fails(self) -> None:
        diagnostic = {
            "context_after": [
                "Library written using GDS-II Release 3.0",
                f"Library name: {bundler.TOP}",
            ],
            "context_before": ['Loading "magic_drc.tcl" from command line.'],
            "disposition": "accepted-pinned-magic-gds-read-undo-diagnostic",
            "line": 20,
            "stream": "stdout",
            "text": bundler.EXPECTED_MAGIC_CALMA_WARNING,
        }
        self.bind_native_precheck_logs(audit_changes={"diagnostics": [diagnostic]})
        self.assert_fails()

    def test_native_gds_precheck_binding_tamper_fails(self) -> None:
        record = self.release.gds[
            "native_precheck_hardening_pdk_supplemental"
        ]
        assert isinstance(record, dict)
        record["status"] = "accepted"
        self.release.write_gds_report()
        self.assert_fails()

    def test_native_precheck_missing_log_fails(self) -> None:
        (
            self.release.submission
            / "native_precheck/hardening-pdk-supplemental/stderr.log"
        ).unlink()
        self.assert_fails()

    def test_native_precheck_symlink_log_fails(self) -> None:
        log = (
            self.release.submission
            / "native_precheck/hardening-pdk-supplemental/stdout.log"
        )
        target = _write(
            self.release.root / "outside-native-precheck.log",
            self.release.native_precheck_stdout,
        )
        log.unlink()
        log.symlink_to(target)
        self.assert_fails()

    def test_stock_diagnostics_exact_contract_passes(self) -> None:
        bundler._validate_stock_diagnostics(
            self.release.diagnostics, self.release.diagnostics_report
        )

    def test_stock_diagnostics_raw_tamper_fails(self) -> None:
        path = self.release.diagnostics / "netgen-lvs.log"
        _write(path, path.read_text(encoding="utf-8") + "Warning: unexpected\n")
        report = copy.deepcopy(self.release.diagnostics_report)
        _refresh_artifact(report, self.release.diagnostics, path)
        self.release.diagnostics_report = report
        self.release.write_diagnostics_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_expected_tool_diagnostics_rejects_nonproducer_pdk_field(self) -> None:
        self.release.diagnostics_report = copy.deepcopy(
            self.release.diagnostics_report
        )
        self.release.diagnostics_report["pdk"] = bundler.EXPECTED_BASE_PDK_METADATA
        self.release.write_diagnostics_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_expected_tool_diagnostics_missing_completion_marker_fails(self) -> None:
        path = self.release.diagnostics / "harden.log"
        text = path.read_text(encoding="utf-8").replace(
            "Check for Routing DRC errors clear\n", "", 1
        )
        _write(path, text)
        self.release.diagnostics_report = copy.deepcopy(
            self.release.diagnostics_report
        )
        _refresh_artifact(
            self.release.diagnostics_report, self.release.diagnostics, path
        )
        outer = self.release.diagnostics_report["outer_rendering"]
        assert isinstance(outer, dict)
        outer["sha256"] = _sha(path)
        self.release.write_diagnostics_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_expected_tool_diagnostics_wrapper_only_warning_fails(self) -> None:
        path = self.release.diagnostics / "harden.log"
        _write(
            path,
            path.read_text(encoding="utf-8")
            + "[12:34:56] WARNING  wrapper-only injected diagnostic  flow.py:999\n",
        )
        self.release.diagnostics_report = copy.deepcopy(
            self.release.diagnostics_report
        )
        _refresh_artifact(
            self.release.diagnostics_report, self.release.diagnostics, path
        )
        outer = self.release.diagnostics_report["outer_rendering"]
        assert isinstance(outer, dict)
        outer["sha256"] = _sha(path)
        self.release.write_diagnostics_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_production_fpga_pins_match_frozen_producer_constants(self) -> None:
        self.assertEqual(
            (
                bundler.FPGA_DEVICE_LOGIC_CELLS,
                bundler.FPGA_TARGET_CLOCK_MHZ,
                bundler.FPGA_PLACEMENT_CLOCK_MHZ,
                bundler.FPGA_PLACEMENT_SEED,
                bundler.FPGA_LUT4_LIMIT,
                bundler.FPGA_LOGIC_CELL_LIMIT,
                bundler.FPGA_MAPPED_CELL_TYPES,
            ),
            (
                producer_generate.FPGA_DEVICE_LOGIC_CELLS,
                producer_generate.FPGA_TARGET_CLOCK_MHZ,
                producer_generate.FPGA_PLACEMENT_CLOCK_MHZ,
                producer_generate.FPGA_PLACEMENT_SEED,
                producer_generate.FPGA_LUT4_LIMIT,
                producer_generate.FPGA_LOGIC_CELL_LIMIT,
                producer_generate.FPGA_MAPPED_CELL_TYPES,
            ),
        )
        self.assertEqual(
            bundler.EXPECTED_SDF_CORNERS,
            set(producer_generate.EXPECTED_STA_CORNERS),
        )
        self.assertEqual(
            bundler.PHYSICAL_STA_REPORTS,
            set(producer_generate.PHYSICAL_SIGNOFF_STA_REPORTS),
        )

    def test_fpga_frozen_constants_are_exact(self) -> None:
        cases = {
            "seed": 3,
            "device_logic_cells": 5279,
            "target_clock_mhz": 25.176,
            "placement_clock_mhz": 27.6924,
            "lut4_limit": 793,
            "logic_cell_limit": 1057,
        }
        for field, value in cases.items():
            with self.subTest(field=field):
                self.assert_fpga_placement_fails({field: value})

    def test_fpga_frozen_constant_types_are_exact(self) -> None:
        cases = {
            "seed": "4",
            "device_logic_cells": 5280.0,
            "target_clock_mhz": "25.175",
            "placement_clock_mhz": "27.6925",
            "lut4_limit": 792.0,
            "logic_cell_limit": 1056.0,
        }
        for field, value in cases.items():
            with self.subTest(field=field):
                self.assert_fpga_placement_fails({field: value})

    def test_fpga_strict_resource_boundaries_fail(self) -> None:
        cases = {
            "negative LUT count": {"lut4": -1},
            "LUT limit equality": {"lut4": 792, "logic_cells": 800},
            "negative logic-cell count": {"lut4": 0, "logic_cells": -1},
            "logic-cell limit equality": {"logic_cells": 1056},
            "LUT count exceeds logic-cell count": {"lut4": 751, "logic_cells": 750},
        }
        for label, changes in cases.items():
            with self.subTest(label=label):
                self.assert_fpga_placement_fails(changes)

    def test_fpga_observed_resource_types_are_exact(self) -> None:
        cases = {
            "floating LUT count": {"lut4": 500.0},
            "boolean LUT count": {"lut4": True},
            "floating logic-cell count": {"logic_cells": 750.0},
            "boolean logic-cell count": {"logic_cells": True},
            "string clock": {"clock_mhz": "30.0"},
            "boolean clock": {"clock_mhz": True},
        }
        for label, changes in cases.items():
            with self.subTest(label=label):
                self.assert_fpga_placement_fails(changes)

    def test_fpga_clock_floor_and_finiteness_fail(self) -> None:
        for clock in (27.6924, float("inf"), float("-inf"), float("nan")):
            with self.subTest(clock=clock):
                self.assert_fpga_placement_fails({"clock_mhz": clock})

    def test_fpga_lower_resource_and_clock_boundaries_pass(self) -> None:
        report = copy.deepcopy(self.release.build)
        placed = report["fpga_placed"]
        assert isinstance(placed, dict)
        placed.update({"lut4": 0, "logic_cells": 0, "clock_mhz": 27.6925})
        bundler._validate_build_report(
            report,
            self.release.inputs(),
            "synthetic FPGA report",
        )

    def test_legacy_fpga_abc_report_field_fails(self) -> None:
        self.assert_fpga_placement_fails({"abc_sha256": "0" * 64})

    def test_legacy_fpga_abc_script_fails(self) -> None:
        _write(self.release.fpga / "build" / "abc.script", "obsolete ABC script\n")
        with self.assertRaises(bundler.BundleError):
            bundler._validate_fpga(
                self.release.fpga,
                self.release.build,
                self.release.inputs(),
            )

    def test_tampered_fpga_abc9_script_fails(self) -> None:
        abc9 = self.release.fpga / "build" / "abc9.script"
        abc9.write_bytes(abc9.read_bytes() + b"tamper\n")
        with self.assertRaises(bundler.BundleError):
            bundler._validate_fpga(
                self.release.fpga,
                self.release.build,
                self.release.inputs(),
            )

    def test_missing_fpga_abc9_script_fails(self) -> None:
        (self.release.fpga / "build" / "abc9.script").unlink()
        with self.assertRaises(bundler.BundleError):
            bundler._validate_fpga(
                self.release.fpga,
                self.release.build,
                self.release.inputs(),
            )

    def test_fpga_mapped_netlist_must_be_strict_json(self) -> None:
        mapped = self.release.fpga / "build" / f"{bundler.TOP}.json"
        _write(mapped, "not JSON\n")
        placed = self.release.build["fpga_placed"]
        assert isinstance(placed, dict)
        placed["netlist_sha256"] = _sha(mapped)
        self.release.write_build_reports()
        self.assert_fails()

    def test_fpga_luts_are_independently_recounted(self) -> None:
        mapped = self.release.fpga / "build" / f"{bundler.TOP}.json"
        _write_json(
            mapped,
            {
                "modules": {
                    "SB_LUT4": {
                        "attributes": {"blackbox": "1"},
                        "cells": {},
                    },
                    "tt_fpga_top": {
                        "attributes": {"top": "1"},
                        "cells": {
                            f"lut{index}": {"type": "SB_LUT4"}
                            for index in range(800)
                        }
                    }
                }
            },
        )
        placed = self.release.build["fpga_placed"]
        assert isinstance(placed, dict)
        placed["netlist_sha256"] = _sha(mapped)
        self.release.write_build_reports()
        self.assert_fails()

    def test_fpga_reachable_hierarchy_cannot_hide_luts(self) -> None:
        mapped = self.release.fpga / "build" / f"{bundler.TOP}.json"
        document = json.loads(mapped.read_text(encoding="utf-8"))
        modules = document["modules"]
        top = modules["tt_fpga_top"]
        top["cells"]["hidden"] = {"type": "overlimit_child"}
        modules["overlimit_child"] = {
            "attributes": {},
            "cells": {
                f"hidden_lut{index}": {"type": "SB_LUT4"}
                for index in range(800)
            },
        }
        _write_json(mapped, document)
        placed = self.release.build["fpga_placed"]
        assert isinstance(placed, dict)
        placed["netlist_sha256"] = _sha(mapped)
        self.release.write_build_reports()
        self.assert_fails()

    def test_fpga_designated_top_cannot_hide_luts_in_another_module(self) -> None:
        mapped = self.release.fpga / "build" / f"{bundler.TOP}.json"
        document = json.loads(mapped.read_text(encoding="utf-8"))
        modules = document["modules"]
        modules["tt_fpga_top"]["attributes"] = {}
        modules["evil_selected_top"] = {
            "attributes": {"top": "1"},
            "cells": {
                f"evil_lut{index}": {"type": "SB_LUT4"}
                for index in range(800)
            },
        }
        _write_json(mapped, document)
        placed = self.release.build["fpga_placed"]
        assert isinstance(placed, dict)
        placed["netlist_sha256"] = _sha(mapped)
        self.release.write_build_reports()
        self.assert_fails()

    def test_fpga_boxed_designated_top_cannot_redirect_nextpnr(self) -> None:
        mapped = self.release.fpga / "build" / f"{bundler.TOP}.json"
        document = json.loads(mapped.read_text(encoding="utf-8"))
        modules = document["modules"]
        modules["tt_fpga_top"]["attributes"]["blackbox"] = "1"
        modules["evil_autodetected_top"] = {
            "attributes": {},
            "cells": {
                f"evil_lut{index}": {"type": "SB_LUT4"}
                for index in range(800)
            },
        }
        _write_json(mapped, document)
        placed = self.release.build["fpga_placed"]
        assert isinstance(placed, dict)
        placed["netlist_sha256"] = _sha(mapped)
        self.release.write_build_reports()
        self.assert_fails()

    def test_fpga_zero_string_blackbox_cannot_hide_hierarchy(self) -> None:
        mapped = self.release.fpga / "build" / f"{bundler.TOP}.json"
        document = json.loads(mapped.read_text(encoding="utf-8"))
        modules = document["modules"]
        modules["tt_fpga_top"]["cells"]["hidden"] = {"type": "SB_DFF"}
        modules["SB_DFF"] = {
            "attributes": {"blackbox": "0"},
            "cells": {
                f"hidden_lut{index}": {"type": "SB_LUT4"}
                for index in range(800)
            },
        }
        _write_json(mapped, document)
        placed = self.release.build["fpga_placed"]
        assert isinstance(placed, dict)
        placed["netlist_sha256"] = _sha(mapped)
        self.release.write_build_reports()
        self.assert_fails()

    def test_fpga_defined_scopeinfo_cannot_hide_hierarchy(self) -> None:
        mapped = self.release.fpga / "build" / f"{bundler.TOP}.json"
        document = json.loads(mapped.read_text(encoding="utf-8"))
        modules = document["modules"]
        modules["tt_fpga_top"]["cells"]["hidden"] = {"type": "$scopeinfo"}
        modules["$scopeinfo"] = {
            "attributes": {},
            "cells": {
                f"hidden_lut{index}": {"type": "SB_LUT4"}
                for index in range(800)
            },
        }
        _write_json(mapped, document)
        placed = self.release.build["fpga_placed"]
        assert isinstance(placed, dict)
        placed["netlist_sha256"] = _sha(mapped)
        self.release.write_build_reports()
        self.assert_fails()

    def test_tampered_fpga_bitstream_fails(self) -> None:
        bitstream = self.release.fpga / "build" / f"{bundler.TOP}.bin"
        bitstream.write_bytes(bitstream.read_bytes() + b"tamper")
        self.assert_fails()

    def test_tampered_official_precheck_xml_fails(self) -> None:
        report = self.release.official_reports / "results.xml"
        report.write_text(
            '<testsuites><testsuite name="Tiny Tapeout Prechecks"/></testsuites>\n',
            encoding="utf-8",
        )
        self.assert_fails()

    def test_different_official_root_gds_fails(self) -> None:
        gds = self.release.official_submission / "tt_submission" / f"{bundler.TOP}.gds"
        gds.write_bytes(gds.read_bytes() + b"different official output")
        self.assert_fails()

    def test_official_gds_runtime_timestamps_may_differ(self) -> None:
        gds = self.release.official_submission / "tt_submission" / f"{bundler.TOP}.gds"
        gds.write_bytes(
            _synthetic_gds(runtime_timestamp=(126, 8, 14, 12, 34, 56))
        )
        bundler.create_release_bundle(self.release.inputs())
        manifest = json.loads(
            self.release.inputs().output_manifest.read_text(encoding="utf-8")
        )
        identity = manifest["independent_layout_identity"]
        self.assertNotEqual(
            identity["native_gds_sha256"], identity["official_gds_sha256"]
        )
        self.assertEqual(identity["timestamp_record_count"], 2)

    def test_official_gds_first_timestamp_difference_fails(self) -> None:
        gds = self.release.official_submission / "tt_submission" / f"{bundler.TOP}.gds"
        gds.write_bytes(_synthetic_gds(first_timestamp=(70, 1, 1, 0, 0, 1)))
        self.assert_fails()

    def test_official_gds_body_difference_fails(self) -> None:
        gds = self.release.official_submission / "tt_submission" / f"{bundler.TOP}.gds"
        gds.write_bytes(_synthetic_gds(structure_name=b"ALT"))
        self.assert_fails()

    def test_official_gds_invalid_timestamp_fails(self) -> None:
        gds = self.release.official_submission / "tt_submission" / f"{bundler.TOP}.gds"
        gds.write_bytes(
            _synthetic_gds(runtime_timestamp=(126, 13, 14, 12, 0, 0))
        )
        self.assert_fails()

    def test_official_oasis_difference_fails(self) -> None:
        oas = self.release.official_submission / "tt_submission" / f"{bundler.TOP}.oas"
        oas.write_bytes(oas.read_bytes() + b"different official output")
        self.assert_fails()

    def test_malformed_gds_records_fail_closed(self) -> None:
        valid = _synthetic_gds()
        malformed = {
            "truncated": valid[:-1],
            "odd record length": b"\0\5" + valid[2:],
            "zero record length": b"\0\0" + valid[2:],
            "wrong BGNLIB data type": valid[:9] + b"\1" + valid[10:],
            "unbalanced structure": valid[:-8] + valid[-4:],
        }
        for label, data in malformed.items():
            with self.subTest(label=label), self.assertRaises(bundler.BundleError):
                bundler._canonical_gds_identity_bytes(data, "synthetic malformed GDS")

    def test_wrong_native_expected_gds_hash_fails(self) -> None:
        with self.assertRaises(bundler.BundleError):
            bundler.validate_independent_layout_identity(
                self.release.submission / "tt_submission",
                self.release.official_submission / "tt_submission",
                "0" * 64,
            )

    def test_forged_workflow_gate_fails(self) -> None:
        gates = json.loads(self.release.workflow_gates.read_text(encoding="utf-8"))
        gates["workflows"]["docs"]["conclusion"] = "failure"
        _write_json(self.release.workflow_gates, gates)
        self.assert_fails()

    def test_stock_sdf_artifact_tamper_fails(self) -> None:
        corner = "max_ff_n40C_1v95"
        path = self.release.sdf / f"sdf/{corner}/{bundler.TOP}__{corner}.sdf"
        _write(path, path.read_text(encoding="utf-8") + "// tampered\n")
        self.assert_fails()

    def test_stock_sdf_extra_raw_group_fails_with_refreshed_hashes(self) -> None:
        corner = "max_ff_n40C_1v95"
        path = self.release.sdf / f"sdf/{corner}/{bundler.TOP}__{corner}.sdf"
        text = path.read_text(encoding="utf-8")
        _write(
            path,
            text.replace(
                "\n)\n",
                " (INTERCONNECT rst_n cell.B (1:1:1) (1:1:1))\n)\n",
                1,
            ),
        )
        self.release.sdf_report = copy.deepcopy(self.release.sdf_report)
        record = self.release.sdf_report["corners"][corner]
        record["bytes"] = path.stat().st_size
        record["sha256"] = _sha(path)
        _refresh_artifact(self.release.sdf_report, self.release.sdf, path)
        self.release.write_sdf_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_sdf_reported_raw_inventory_tamper_fails(self) -> None:
        self.release.sdf_report = copy.deepcopy(self.release.sdf_report)
        self.release.sdf_report["raw_inventory_contract"]["TIMINGCHECK"] = 2
        for record in self.release.sdf_report["corners"].values():
            record["raw_inventory"]["TIMINGCHECK"] = 2
        self.release.write_sdf_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_sdf_rejects_pdk_extras(self) -> None:
        self.release.sdf_report = copy.deepcopy(self.release.sdf_report)
        pdk = self.release.sdf_report["pdk"]
        assert isinstance(pdk, dict)
        pdk["EXTRA"] = "forbidden"
        self.release.write_sdf_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_nonzero_signoff_metric_fails(self) -> None:
        path = self.release.lvs / "final/metrics.json"
        metrics = json.loads(path.read_text(encoding="utf-8"))
        metrics["magic__drc_error__count"] = 1
        _write_json(path, metrics)
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        _refresh_artifact(self.release.lvs_report, self.release.lvs, path)
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_archived_stock_pdk_view_self_consistent_tamper_fails(self) -> None:
        artifact = "pdk-views/lef/sky130_ef_sc_hd.lef"
        path = self.release.lvs / artifact
        _write(path, path.read_bytes() + b"# forged local correction\n")
        digest = _sha(path)
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        record = self.release.lvs_report["pdk_views"]["CELL_LEFS"][0]
        record["bytes"] = path.stat().st_size
        record["sha256"] = digest
        _refresh_artifact(self.release.lvs_report, self.release.lvs, path)
        self.release.gds = copy.deepcopy(self.release.gds)
        critical = self.release.gds["stock_pdk"]["critical_views"]["CELL_LEFS"][0]
        critical["sha256"] = digest
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_layout_spice_tamper_fails(self) -> None:
        path = self.release.lvs / "layout.spice"
        _write(path, path.read_bytes() + b"* tampered layout\n")
        self.assert_fails()

    def test_stock_lvs_raw_netgen_mismatch_fails(self) -> None:
        path = self.release.lvs / "netgen/lvs.netgen.json"
        records = copy.deepcopy(self.release.netgen_records)
        records[-1]["badnets"] = ["mismatch"]
        _write_json(path, records)
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        lvs = self.release.lvs_report["lvs"]
        assert isinstance(lvs, dict)
        lvs["result_json_sha256"] = _sha(path)
        _refresh_artifact(self.release.lvs_report, self.release.lvs, path)
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_abbreviated_clean_netgen_inventory_fails(self) -> None:
        path = self.release.lvs / "netgen/lvs.netgen.json"
        records = copy.deepcopy(self.release.netgen_records)
        del records[bundler.EXPECTED_NETGEN_PINS_ONLY_RECORD_COUNT]
        _write_json(path, records)
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        lvs = self.release.lvs_report["lvs"]
        assert isinstance(lvs, dict)
        lvs["result_json_sha256"] = _sha(path)
        lvs["result_record_count"] = len(records)
        _refresh_artifact(self.release.lvs_report, self.release.lvs, path)
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_special_cell_signature_tamper_fails(self) -> None:
        path = self.release.lvs / "netgen/lvs.netgen.json"
        records = copy.deepcopy(self.release.netgen_records)
        record = next(
            item
            for item in records
            if item.get("name")
            == ["sky130_fd_sc_hd__diode_2", "sky130_fd_sc_hd__diode_2"]
        )
        record["devices"] = [
            [["forged-device", 1]],
            [["forged-device", 1]],
        ]
        _write_json(path, records)
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        lvs = self.release.lvs_report["lvs"]
        assert isinstance(lvs, dict)
        lvs["result_json_sha256"] = _sha(path)
        _refresh_artifact(self.release.lvs_report, self.release.lvs, path)
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_generated_script_relabel_fails(self) -> None:
        path = self.release.lvs / "netgen/lvs_script.lvs"
        old = f"68-magic-spiceextraction/{bundler.TOP}.spice"
        new = f"69-forged-spiceextraction/{bundler.TOP}.spice"
        _write(path, path.read_text(encoding="utf-8").replace(old, new, 1))
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        lvs = self.release.lvs_report["lvs"]
        assert isinstance(lvs, dict)
        lvs["script_sha256"] = _sha(path)
        _refresh_artifact(self.release.lvs_report, self.release.lvs, path)
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_raw_state_relabel_fails(self) -> None:
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        path = self.release.lvs / "provenance/spice_extraction/state_in.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        state["gds"] = f"/workspace/runs/wokwi/58-forged/{bundler.TOP}.gds"
        _write_json(path, state)
        _refresh_stock_lvs_provenance(
            self.release.lvs_report,
            self.release.lvs,
            "spice_extraction",
            "state_in.json",
        )
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_raw_environment_relabel_fails(self) -> None:
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        path = self.release.lvs / "provenance/lvs/_env.tcl"
        old = f"52-openroad-fillinsertion/{bundler.TOP}.pnl.v"
        new = f"53-forged-fillinsertion/{bundler.TOP}.pnl.v"
        _write(path, path.read_text(encoding="utf-8").replace(old, new))
        _refresh_stock_lvs_provenance(
            self.release.lvs_report, self.release.lvs, "lvs", "_env.tcl"
        )
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_raw_command_relabel_fails(self) -> None:
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        path = self.release.lvs / "provenance/spice_extraction/COMMANDS"
        _write(
            path,
            path.read_text(encoding="utf-8").replace(
                "/librelane/scripts/magic/wrapper.tcl",
                "/librelane/scripts/magic/forged.tcl",
            ),
        )
        _refresh_stock_lvs_provenance(
            self.release.lvs_report,
            self.release.lvs,
            "spice_extraction",
            "COMMANDS",
        )
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_raw_config_override_fails(self) -> None:
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        path = self.release.lvs / "provenance/spice_extraction/config.json"
        config = json.loads(path.read_text(encoding="utf-8"))
        config["MAGIC_EXT_USE_GDS"] = False
        _write_json(path, config)
        _refresh_stock_lvs_provenance(
            self.release.lvs_report,
            self.release.lvs,
            "spice_extraction",
            "config.json",
        )
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_rejects_pdk_extras(self) -> None:
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        pdk = self.release.lvs_report["pdk"]
        assert isinstance(pdk, dict)
        pdk["EXTRA"] = "forbidden"
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_rejects_forged_pdk_model_hash(self) -> None:
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        models = self.release.lvs_report["pdk_model_inventory"]
        assert isinstance(models, list) and isinstance(models[0], dict)
        models[0]["sha256"] = "0" * 64
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_rejects_forged_pdk_netgen_setup_hash(self) -> None:
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        setup = self.release.lvs_report["pdk_netgen_setup"]
        assert isinstance(setup, dict)
        setup["sha256"] = "0" * 64
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_rejects_forged_librelane_setup_hash(self) -> None:
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        lvs = self.release.lvs_report["lvs"]
        assert isinstance(lvs, dict)
        lvs["setup_sha256"] = "0" * 64
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_stock_lvs_powered_netlist_is_cross_bound(self) -> None:
        path = self.release.lvs / f"final/{bundler.TOP}.pnl.v"
        _write(path, path.read_bytes() + b"// tampered stock view\n")
        self.release.lvs_report = copy.deepcopy(self.release.lvs_report)
        powered = self.release.lvs_report["final_powered_netlist"]
        assert isinstance(powered, dict)
        powered["sha256"] = _sha(path)
        _refresh_artifact(self.release.lvs_report, self.release.lvs, path)
        self.release.write_lvs_report()
        self.release.write_gds_report()
        self.assert_fails()

    def test_native_gds_post_layout_schema_is_exact(self) -> None:
        post_layout = self.release.gds["post_layout"]
        assert isinstance(post_layout, dict)
        post_layout["extra"] = "forbidden"
        _write_json(self.release.gds_report, self.release.gds)
        self.assert_fails()

    def test_packaged_final_powered_netlist_tamper_fails(self) -> None:
        path = (
            self.release.submission
            / "tt_submission"
            / f"{bundler.TOP}.v"
        )
        _write(path, path.read_bytes() + b"// tampered packaged view\n")
        self.release.write_gds_report()
        self.assert_fails()

    def test_forged_board_pass_report_fails_fresh_verification(self) -> None:
        evidence_path = self.release.board / "qualification.json"
        evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
        evidence["tests"]["safe_clock_stop"]["asic"]["sck_low_after_clock_stop"] = False
        _write_json(evidence_path, evidence)
        self.assert_fails()

    def test_missing_board_verification_report_fails(self) -> None:
        (self.release.board / "verification-report.json").unlink()
        self.assert_fails()

    def test_symlink_input_fails(self) -> None:
        target = self.root / "real-datasheet.pdf"
        self.release.docs_pdf.rename(target)
        self.release.docs_pdf.symlink_to(target)
        self.assert_fails()

    def test_duplicate_json_key_fails(self) -> None:
        self.release.build_report.write_text(
            '{"schema":1,"schema":1}\n', encoding="utf-8"
        )
        self.assert_fails()

    def test_report_path_traversal_fails(self) -> None:
        report_path = self.release.sdf / "report.json"
        report = copy.deepcopy(self.release.sdf_report)
        report["artifacts"][0]["path"] = "../escape"
        _write_json(report_path, report)
        self.assert_fails()

    def test_empty_required_artifact_fails(self) -> None:
        self.release.docs_pdf.write_bytes(b"")
        self.assert_fails()

    def test_duplicate_hardlinked_input_fails(self) -> None:
        os.link(self.release.docs_pdf, self.release.board / "duplicate-datasheet.pdf")
        self.assert_fails()

    def test_output_inside_evidence_fails_without_writing(self) -> None:
        inputs = dataclasses.replace(
            self.release.inputs(),
            output_manifest=self.release.fpga / "manifest.json",
            output_archive=self.release.fpga / "release.tar.gz",
        )
        self.assert_fails(inputs)

    def test_wrong_independent_gds_hash_fails(self) -> None:
        inputs = dataclasses.replace(self.release.inputs(), expected_gds_sha256="d" * 64)
        self.assert_fails(inputs)

    def test_wrong_gds_tile_allocation_fails(self) -> None:
        self.release.gds["tile_allocation"] = "1x2"
        _write_json(self.release.gds_report, self.release.gds)
        self.assert_fails()

    def test_source_config_forbids_pdk_and_plugin_injection(self) -> None:
        path = self.release.submission / "src/config.json"
        cases = (
            {"TECH_LEFS": {"nom_*": "dir::local.tlef"}},
            {"CELL_LEF": "dir::local.lef"},
            {"INSERT_ECO_DIODES": 1},
            {"meta": {"substituting_steps": {"OpenROAD.DetailedRouting": "Local"}}},
            {"custom_plugin": "dir::local_plugin.py"},
            {"nested": {"substituting-step": "Local.Repair"}},
        )
        for config in cases:
            with self.subTest(config=config):
                _write_json(path, {"PL_TARGET_DENSITY_PCT": 90, **config})
                self.assert_fails()

    def test_source_config_allows_design_signoff_knobs(self) -> None:
        path = self.root / "allowed-source-config.json"
        _write(
            path,
            '{"//":"first","//":"second","MAGIC_EXT_USE_GDS":1,'
            '"RUN_KLAYOUT_DRC":1}\n',
        )
        bundler._validate_source_pdk_config(path)

    def test_packaged_resolved_pdk_root_prefix_is_independent(self) -> None:
        path = self.release.submission / "tt_submission/resolved.json"
        resolved = json.loads(path.read_text(encoding="utf-8"))
        old = resolved["PDK_ROOT"]
        new = (
            "/different/mount/ciel/sky130/versions/"
            + bundler.EXPECTED_BASE_PDK_METADATA["PDK_VERSION"]
        )

        def rebase(value: object) -> object:
            if isinstance(value, str) and value.startswith(old + "/"):
                return new + value[len(old) :]
            if isinstance(value, list):
                return [rebase(child) for child in value]
            if isinstance(value, dict):
                return {key: rebase(child) for key, child in value.items()}
            return value

        rebased = rebase(resolved)
        assert isinstance(rebased, dict)
        rebased["PDK_ROOT"] = new
        _write_json(path, rebased)
        evidence = bundler._submission_floorplan_evidence(self.release.submission)
        self.assertEqual(evidence["placement_density_pct"], 90.0)

    def test_packaged_resolved_omitted_optional_pdk_inputs_are_empty(self) -> None:
        path = self.release.submission / "tt_submission/resolved.json"
        resolved = json.loads(path.read_text(encoding="utf-8"))
        for key in bundler.EXPECTED_RESOLVED_NULL_PDK_OVERRIDES:
            resolved.pop(key, None)
        _write_json(path, resolved)
        evidence = bundler._submission_floorplan_evidence(self.release.submission)
        self.assertEqual(evidence["placement_density_pct"], 90.0)

    def test_packaged_resolved_critical_stock_views_are_exact(self) -> None:
        path = self.release.submission / "tt_submission/resolved.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        cases = (
            ("TECH_LEFS", "max_*"),
            ("TECH_LEFS", "min_*"),
            ("TECH_LEFS", "nom_*"),
            ("CELL_LEFS", 0),
            ("CELL_LEFS", 1),
        )
        for field, index in cases:
            with self.subTest(field=field, index=index):
                resolved = copy.deepcopy(original)
                root = resolved["PDK_ROOT"]
                resolved[field][index] = f"{root}/sky130A/forged/{field}-{index}"
                _write_json(path, resolved)
                with self.assertRaises(bundler.BundleError):
                    bundler._submission_floorplan_evidence(self.release.submission)

    def test_packaged_resolved_cell_lef_order_is_canonical(self) -> None:
        path = self.release.submission / "tt_submission/resolved.json"
        resolved = json.loads(path.read_text(encoding="utf-8"))
        resolved["CELL_LEFS"].reverse()
        _write_json(path, resolved)
        evidence = bundler._submission_floorplan_evidence(self.release.submission)
        self.assertEqual(evidence["placement_density_pct"], 90.0)

    def test_packaged_resolved_self_consistent_inventory_tamper_fails(self) -> None:
        path = self.release.submission / "tt_submission/resolved.json"
        resolved = json.loads(path.read_text(encoding="utf-8"))
        root = resolved["PDK_ROOT"]
        resolved["CELL_MAGS"][0] = (
            f"{root}/sky130A/libs.ref/sky130_fd_sc_hd/mag/"
            "sky130_fd_sc_hd__plausible_local_fix.mag"
        )
        _write_json(path, resolved)
        self.release.gds = copy.deepcopy(self.release.gds)
        self.release.gds["stock_pdk"]["resolved_input_manifest_sha256"] = "f" * 64
        self.release.write_gds_report()
        self.assert_fails()

    def test_packaged_resolved_substitution_and_extra_models_fail(self) -> None:
        path = self.release.submission / "tt_submission/resolved.json"
        original = json.loads(path.read_text(encoding="utf-8"))
        cases = (
            ("substitution", lambda value: value["meta"].update(
                {"substituting_steps": {"OpenROAD.FillInsertion": "Local.Repair"}}
            )),
            ("extra model", lambda value: value.update(
                {"EXTRA_SPICE_MODELS": ["/tmp/local-correction.spice"]}
            )),
        )
        for label, mutate in cases:
            with self.subTest(label=label):
                resolved = copy.deepcopy(original)
                mutate(resolved)
                _write_json(path, resolved)
                with self.assertRaises(bundler.BundleError):
                    bundler._submission_floorplan_evidence(self.release.submission)

    def test_submission_encoded_or_tagged_allocation_keys_fail(self) -> None:
        cases = (
            'project:\n  tiles: "1x1"\n"\\u0070roject": {tiles: "1x2"}\n',
            'project:\n  tiles: "1x1"\n!!str project: {tiles: "1x2"}\n',
            'project:\n  tiles: "1x1"\n  "\\u0074iles": "1x2"\n',
        )
        for metadata in cases:
            with self.subTest(metadata=metadata):
                self.release.info.write_text(
                    metadata, encoding="utf-8", newline="\n"
                )
                with self.assertRaisesRegex(
                    bundler.BundleError, "noncanonical mapping key"
                ):
                    bundler._submission_tile_allocation(self.release.info)

    def test_wrong_gds_placement_density_fails(self) -> None:
        for density in (89.9, 90.1):
            with self.subTest(density=density):
                report = copy.deepcopy(self.release.gds)
                report["placement_target_density_pct"] = density
                _write_json(self.release.gds_report, report)
                self.assert_fails()

    def test_wrong_gds_placement_density_limit_fails(self) -> None:
        self.release.gds["placement_density_limit_pct"] = 90.1
        _write_json(self.release.gds_report, self.release.gds)
        self.assert_fails()

    def test_stale_gds_wirelength_step_ordinal_fails(self) -> None:
        self.release.gds["area_metrics"] = (
            "build/gds/project/runs/wokwi/52-checker-wirelength/state_out.json"
        )
        _write_json(self.release.gds_report, self.release.gds)
        self.assert_fails()

    def test_wrong_gds_ir_source_point_count_fails(self) -> None:
        signoff = self.release.gds["signoff"]
        assert isinstance(signoff, dict)
        signoff["ir_source_points_per_net"] = 164
        _write_json(self.release.gds_report, self.release.gds)
        self.assert_fails()

    def test_gds_utilization_at_strict_limit_fails(self) -> None:
        self.release.gds["pre_fill_active_utilization_pct"] = 90.0
        _write_json(self.release.gds_report, self.release.gds)
        self.assert_fails()

    def test_packaged_exact_decimal_utilization_limit_fails(self) -> None:
        self.write_packaged_floorplan_metrics(
            core="16493.3", stdcell="14843.97", macros="0", reported="0.9"
        )
        self.assert_fails()

    def test_packaged_negative_component_cannot_mask_utilization(self) -> None:
        self.write_packaged_floorplan_metrics(
            core="16493.3", stdcell="15500", macros="-1000", reported="0.879144"
        )
        self.assert_fails()

    def test_packaged_core_area_must_match_exact_1x1_core(self) -> None:
        self.write_packaged_floorplan_metrics(
            core="20000", stdcell="10000", macros="0", reported="0.5"
        )
        self.assert_fails()

    def test_packaged_resolved_density_cannot_round_down(self) -> None:
        _write(
            self.release.submission / "tt_submission/resolved.json",
            b'{"DIE_AREA":[0,0,161,111.52],'
            b'"PL_TARGET_DENSITY_PCT":90.000000000000000001}\n',
        )
        self.release.write_gds_report()
        self.assert_fails()

    def test_gds_report_must_bind_packaged_active_area(self) -> None:
        self.release.gds["pre_fill_active_instance_area_um2"] = 8246.64
        self.release.write_gds_report()
        self.assert_fails()

    def test_gds_report_cannot_omit_packaged_active_area(self) -> None:
        self.release.gds.pop("pre_fill_active_instance_area_um2")
        self.release.write_gds_report()
        self.assert_fails()

    def test_selected_candidate_metrics_must_be_cross_bound(self) -> None:
        report = copy.deepcopy(self.release.build)
        selected = copy.deepcopy(report["selected_metrics"])
        assert isinstance(selected, dict)
        report["selected_metrics"] = selected
        selected["asic_utilization_pct"] = 89.5
        with self.assertRaises(bundler.BundleError):
            bundler._validate_build_report(
                report, self.release.inputs(), "synthetic native build"
            )

    def test_selected_candidate_utilization_limit_is_exclusive(self) -> None:
        report = copy.deepcopy(self.release.build)
        selected = report["selected_metrics"]
        candidates = report["candidates"]
        assert isinstance(selected, dict) and isinstance(candidates, list)
        selected["asic_utilization_pct"] = 90.0
        for candidate in candidates:
            if isinstance(candidate, dict) and candidate.get("recipe") == "circt-direct":
                metrics = candidate.get("metrics")
                assert isinstance(metrics, dict)
                metrics["asic_utilization_pct"] = 90.0
        with self.assertRaises(bundler.BundleError):
            bundler._validate_build_report(
                report, self.release.inputs(), "synthetic native build"
            )

    def test_wrong_gds_wire_length_threshold_fails(self) -> None:
        self.release.gds["wire_length_threshold_um"] = 439.0
        _write_json(self.release.gds_report, self.release.gds)
        self.assert_fails()

    def test_gds_wire_length_at_threshold_fails(self) -> None:
        signoff = self.release.gds["signoff"]
        assert isinstance(signoff, dict)
        signoff["max_wire_length_um"] = 440.0
        _write_json(self.release.gds_report, self.release.gds)
        self.assert_fails()

    def test_wrong_submission_tile_allocation_fails(self) -> None:
        self.release.info.write_text(
            "project:\n  tiles: \"1x2\"\n",
            encoding="utf-8",
            newline="\n",
        )
        self.assert_fails()


if __name__ == "__main__":
    unittest.main()

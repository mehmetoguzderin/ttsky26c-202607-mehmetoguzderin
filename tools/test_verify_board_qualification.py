#!/usr/bin/env python3
"""Regression tests using temporary, explicitly synthetic qualification data."""

from __future__ import annotations

import copy
import contextlib
import io
import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from tools import verify_board_qualification as verifier


SOURCE_COMMIT = "1" * 40
SOURCE_SHA256 = "sha256:" + "a" * 64
BITSTREAM_SHA256 = "sha256:" + "b" * 64
GDS_SHA256 = "sha256:" + "c" * 64
EXPECTED = verifier.ExpectedRelease(
    source_commit=SOURCE_COMMIT,
    source_sha256=SOURCE_SHA256,
    bitstream_sha256=BITSTREAM_SHA256,
    gds_sha256=GDS_SHA256,
)
AS_OF = datetime(2026, 8, 14, 12, 0, tzinfo=timezone.utc)


def _identity(name: str) -> dict[str, str]:
    return {
        "manufacturer": "Synthetic Test Vendor",
        "model": f"synthetic-{name}",
        "revision": "test-rev-a",
        "serial": f"synthetic-{name}-0001",
    }


def _firmware(name: str, digest_character: str) -> dict[str, str]:
    return {
        "name": f"synthetic-{name}",
        "version": "test-only-1",
        "sha256": "sha256:" + digest_character * 64,
    }


def _test_result() -> dict[str, object]:
    return {
        "result": "pass",
        "executed_at": "2026-08-12T10:00:00Z",
        "procedure": "synthetic verifier regression only",
        "artifact_id": "synthetic-capture",
    }


def _synthetic_release() -> dict[str, object]:
    return {
        "top": "tt_um_ttsky26c_vga_qspi",
        "clock_hz": 25_175_000,
        "built_at": "2026-08-10T09:00:00Z",
        "source_commit": SOURCE_COMMIT,
        "source_sha256": SOURCE_SHA256,
        "bitstream_sha256": BITSTREAM_SHA256,
        "gds_sha256": GDS_SHA256,
    }


def _synthetic_integration_report(
    target: str, release: dict[str, object] | None = None
) -> dict[str, object]:
    return {
        "boundary_to_project_miso_max_ns": 1.0,
        "covered_corners": ["low_voltage_hot", "nominal", "high_voltage_cold"],
        "kind": "qspi-full-chip-integration-timing",
        "measurement_boundary": "qspi_pmod_pins",
        "project": "tt_um_ttsky26c_vga_qspi",
        "project_sck_to_boundary_max_ns": 1.0,
        "release": copy.deepcopy(release or _synthetic_release()),
        "schema": 1,
        "target": target,
    }


def _synthetic_evidence(
    artifact_hash: str, integration_hashes: dict[str, str]
) -> dict[str, object]:
    safe_fpga = {
        **_test_result(),
        "reset_asserted_before_stop": True,
        "reset_clock_edge_observed": True,
        "reset_active_at_selection": True,
        "selection_clock_edge_before_reset_release": True,
        "all_chip_selects_high_before_clock_stop": True,
        "sck_low_after_clock_stop": True,
        "selector_disabled_before_route_change": True,
    }
    safe_asic = copy.deepcopy(safe_fpga)
    measurements = []
    for target in ("fpga", "asic"):
        for memory in ("flash", "psram_a", "psram_b"):
            for corner, supply, temperature in (
                ("low_voltage_hot", 3.0, 85.0),
                ("nominal", 3.3, 25.0),
                ("high_voltage_cold", 3.6, -40.0),
            ):
                measurements.append({
                    "id": f"synthetic-{target}-{memory}-{corner}",
                    "target": target,
                    "memory": memory,
                    "corner": corner,
                    "supply_v": supply,
                    "temperature_c": temperature,
                    "captured_at": "2026-08-12T11:00:00Z",
                    "launch_edge": "falling",
                    "sample_edge": "falling",
                    "sck_to_miso_valid_ns": 50.0,
                    "setup_margin_ns": 10.0,
                    "hold_margin_ns": 8.0,
                    "probe_uncertainty_ns": 2.0,
                    "artifact_id": "synthetic-capture",
                })
    return {
        "$schema": "./qualification.schema.json",
        "schema_version": 2,
        "project": "tt_um_ttsky26c_vga_qspi",
        "disposition": "pass",
        "release": _synthetic_release(),
        "qualification": {
            "operator": "Synthetic Test Operator",
            "organization": "Verifier Regression Suite",
            "started_at": "2026-08-11T09:00:00Z",
            "completed_at": "2026-08-13T09:00:00Z",
        },
        "hardware": {
            "fpga_board": _identity("fpga-board"),
            "asic_board": _identity("asic-board"),
            "selector": _identity("selector"),
            "qspi_pmod": _identity("qspi-pmod"),
            "vga_pmod": _identity("vga-pmod"),
            "gamepad_pmod": _identity("gamepad-pmod"),
        },
        "firmware": {
            "demoboard": _firmware("demoboard", "d"),
            "selector": _firmware("selector", "e"),
            "gamepad": _firmware("gamepad", "f"),
        },
        "assembly": {
            "assembler": "Synthetic Assembly House",
            "work_order": "SYNTHETIC-TEST-ONLY",
            "assembled_at": "2026-08-09T09:00:00Z",
            "inspected_at": "2026-08-11T10:00:00Z",
            "inspector": "Synthetic Inspector",
            "components": [
                {
                    "reference": "U_FLASH",
                    "manufacturer": "Winbond Electronics",
                    "mpn": "W25Q128JVSIQ",
                    "grade": "exact_mpn",
                    "quantity": 1,
                    "lot_code": "SYNTHETIC-LOT-F",
                    "date_code": "SYNTHETIC-DATE-F",
                    "top_marking": "SYNTHETIC-MARK-F",
                    "marking_inspection": "pass",
                    "traceability_artifact_id": "synthetic-capture",
                },
                {
                    "reference": "U_PSRAM_A",
                    "manufacturer": "AP Memory Technology",
                    "mpn": "APS6404L-3SQR-SN",
                    "grade": "standard_non_x",
                    "quantity": 1,
                    "lot_code": "SYNTHETIC-LOT-A",
                    "date_code": "SYNTHETIC-DATE-A",
                    "top_marking": "SYNTHETIC-MARK-A",
                    "marking_inspection": "pass",
                    "traceability_artifact_id": "synthetic-capture",
                },
                {
                    "reference": "U_PSRAM_B",
                    "manufacturer": "AP Memory Technology",
                    "mpn": "APS6404L-3SQR-SN",
                    "grade": "standard_non_x",
                    "quantity": 1,
                    "lot_code": "SYNTHETIC-LOT-B",
                    "date_code": "SYNTHETIC-DATE-B",
                    "top_marking": "SYNTHETIC-MARK-B",
                    "marking_inspection": "pass",
                    "traceability_artifact_id": "synthetic-capture",
                },
            ],
        },
        "artifacts": [
            {
                "id": "synthetic-capture",
                "path": "artifacts/synthetic-capture.txt",
                "sha256": artifact_hash,
                "media_type": "text/plain",
            },
            *[
                {
                    "id": f"synthetic-integration-{target}",
                    "path": f"artifacts/synthetic-integration-{target}.json",
                    "sha256": integration_hashes[target],
                    "media_type": "application/json",
                }
                for target in ("fpga", "asic")
            ],
        ],
        "tests": {
            "vga": {"fpga": _test_result(), "asic": _test_result()},
            "gamepad": {"fpga": _test_result(), "asic": _test_result()},
            "hil": {
                "fpga": _test_result(),
                "asic": _test_result(),
                "outputs_equal": True,
                "comparison_artifact_id": "synthetic-capture",
            },
            "safe_clock_stop": {"fpga": safe_fpga, "asic": safe_asic},
        },
        "timing": {
            "scope": {
                "manufacturer": "Synthetic Scope Vendor",
                "model": "synthetic-scope",
                "serial": "synthetic-scope-0001",
                "calibration_due": "2027-01-01",
                "bandwidth_mhz": 500.0,
                "sample_rate_gsps": 5.0,
            },
            "probes": [
                {
                    "channel": "sck",
                    "manufacturer": "Synthetic Probe Vendor",
                    "model": "synthetic-probe-sck",
                    "serial": "synthetic-probe-sck-0001",
                    "calibration_due": "2027-01-01",
                },
                {
                    "channel": "miso",
                    "manufacturer": "Synthetic Probe Vendor",
                    "model": "synthetic-probe-miso",
                    "serial": "synthetic-probe-miso-0001",
                    "calibration_due": "2027-01-01",
                },
            ],
            "integration_paths": [
                {
                    "target": target,
                    "measurement_boundary": "qspi_pmod_pins",
                    "project_sck_to_boundary_max_ns": 1.0,
                    "boundary_to_project_miso_max_ns": 1.0,
                    "artifact_id": f"synthetic-integration-{target}",
                }
                for target in ("fpga", "asic")
            ],
            "measurements": measurements,
            "worst_case_measurement_id": measurements[0]["id"],
            "worst_case_adjusted_sck_to_miso_ns": 54.0,
        },
    }


class QualificationVerifierTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="synthetic-board-qualification-")
        self.root = Path(self.temporary.name)
        artifact = self.root / "artifacts" / "synthetic-capture.txt"
        artifact.parent.mkdir()
        artifact.write_text("synthetic verifier regression artifact\n", encoding="utf-8")
        self.artifact = artifact
        self.integration_reports = {
            target: _synthetic_integration_report(target)
            for target in ("fpga", "asic")
        }
        self.integration_artifacts = {}
        for target, report in self.integration_reports.items():
            path = self.root / "artifacts" / f"synthetic-integration-{target}.json"
            path.write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
            self.integration_artifacts[target] = path
        self.evidence_path = self.root / "qualification.json"
        self.evidence = _synthetic_evidence(
            verifier._hash_file(artifact),
            {
                target: verifier._hash_file(path)
                for target, path in self.integration_artifacts.items()
            },
        )
        self.write_evidence()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def write_evidence(self) -> None:
        self.evidence_path.write_text(
            json.dumps(self.evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    def write_integration_report(self, target: str) -> None:
        path = self.integration_artifacts[target]
        path.write_text(
            json.dumps(self.integration_reports[target], indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        artifact_id = f"synthetic-integration-{target}"
        records = [
            item
            for item in self.evidence["artifacts"]
            if isinstance(item, dict) and item.get("id") == artifact_id
        ]
        self.assertEqual(len(records), 1)
        records[0]["sha256"] = verifier._hash_file(path)

    def verify(self, *, expected: verifier.ExpectedRelease = EXPECTED,
               bom_path: Path = verifier.DEFAULT_BOM,
               as_of: datetime = AS_OF) -> dict[str, object]:
        return verifier.verify_bundle(
            self.evidence_path,
            expected,
            bom_path=bom_path,
            schema_path=verifier.DEFAULT_SCHEMA,
            as_of=as_of,
        )

    def test_complete_synthetic_bundle_passes(self) -> None:
        summary = self.verify()
        self.assertEqual(summary["status"], "pass")
        self.assertEqual(summary["timing_measurements"], 18)
        self.assertEqual(summary["worst_case_adjusted_sck_to_miso_ns"], 54.0)

    def test_cli_passes_and_emits_machine_readable_summary(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            status = verifier.main([
                "--evidence", str(self.evidence_path),
                "--expect-source-commit", SOURCE_COMMIT,
                "--expect-source-sha256", SOURCE_SHA256,
                "--expect-bitstream-sha256", BITSTREAM_SHA256,
                "--expect-gds-sha256", GDS_SHA256,
                "--as-of", "2026-08-14T12:00:00Z",
            ])
        self.assertEqual(status, 0)
        self.assertEqual(json.loads(output.getvalue())["status"], "pass")

    def test_wrong_mpn_count_and_grade_are_rejected(self) -> None:
        mutations = (
            ("MPN", lambda item: item.__setitem__("mpn", "APS6404L-3SQR-XN")),
            ("quantity", lambda item: item.__setitem__("quantity", 2)),
            ("grade", lambda item: item.__setitem__("grade", "extended_x")),
        )
        original = copy.deepcopy(self.evidence)
        for label, mutate in mutations:
            with self.subTest(label=label):
                self.evidence = copy.deepcopy(original)
                mutate(self.evidence["assembly"]["components"][1])
                self.write_evidence()
                with self.assertRaises(verifier.QualificationError):
                    self.verify()

    def test_tampered_normative_bom_is_rejected(self) -> None:
        bom = json.loads(verifier.DEFAULT_BOM.read_text(encoding="utf-8"))
        bom["components"][1]["mpn"] = "APS6404L-3SQR-XN"
        path = self.root / "tampered-bom.json"
        path.write_text(json.dumps(bom) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(verifier.QualificationError, "BOM.psram.mpn"):
            self.verify(bom_path=path)

    def test_missing_release_hash_is_rejected(self) -> None:
        del self.evidence["release"]["gds_sha256"]
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "release.*keys differ"):
            self.verify()

    def test_missing_hardware_identity_is_rejected(self) -> None:
        del self.evidence["hardware"]["selector"]["serial"]
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "selector.*keys differ"):
            self.verify()

    def test_non_pass_test_is_rejected(self) -> None:
        self.evidence["tests"]["vga"]["fpga"]["result"] = "fail"
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "result must equal 'pass'"):
            self.verify()

    def test_unsafe_clock_stop_observation_is_rejected(self) -> None:
        safe = self.evidence["tests"]["safe_clock_stop"]["fpga"]
        safe["all_chip_selects_high_before_clock_stop"] = False
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "all_chip_selects_high"):
            self.verify()

    def test_hot_selection_without_reset_edge_is_rejected(self) -> None:
        safe = self.evidence["tests"]["safe_clock_stop"]["asic"]
        safe["selection_clock_edge_before_reset_release"] = False
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "selection_clock_edge"):
            self.verify()

    def test_release_identity_mismatch_is_rejected(self) -> None:
        mismatched = verifier.ExpectedRelease(
            source_commit=SOURCE_COMMIT,
            source_sha256=SOURCE_SHA256,
            bitstream_sha256="sha256:" + "0" * 64,
            gds_sha256=GDS_SHA256,
        )
        with self.assertRaisesRegex(verifier.QualificationError, "bitstream_sha256"):
            self.verify(expected=mismatched)

    def test_stale_evidence_is_rejected(self) -> None:
        stale_as_of = datetime(2027, 1, 15, tzinfo=timezone.utc)
        with self.assertRaisesRegex(verifier.QualificationError, "stale"):
            self.verify(as_of=stale_as_of)

    def test_sixty_ns_adjusted_return_is_rejected(self) -> None:
        measurement = self.evidence["timing"]["measurements"][0]
        measurement["sck_to_miso_valid_ns"] = 56.0
        measurement["probe_uncertainty_ns"] = 2.0
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "not below 60"):
            self.verify()

    def test_unmeasured_full_chip_legs_are_included(self) -> None:
        path = self.evidence["timing"]["integration_paths"][0]
        path["project_sck_to_boundary_max_ns"] = 4.0
        path["boundary_to_project_miso_max_ns"] = 5.0
        report = self.integration_reports[path["target"]]
        report["project_sck_to_boundary_max_ns"] = 4.0
        report["boundary_to_project_miso_max_ns"] = 5.0
        self.write_integration_report(path["target"])
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "return 61 ns is not below 60"):
            self.verify()

    def test_missing_or_duplicate_integration_target_is_rejected(self) -> None:
        paths = self.evidence["timing"]["integration_paths"]
        paths[1]["target"] = "fpga"
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "duplicate timing integration target"):
            self.verify()

    def test_unknown_measurement_boundary_is_rejected(self) -> None:
        self.evidence["timing"]["integration_paths"][0]["measurement_boundary"] = "project_pins"
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "measurement boundary"):
            self.verify()

    def test_integration_timing_artifact_tamper_is_rejected(self) -> None:
        self.integration_artifacts["fpga"].write_text(
            "tampered full-chip bounds\n", encoding="utf-8"
        )
        with self.assertRaisesRegex(verifier.QualificationError, "artifact hash mismatch"):
            self.verify()

    def test_integration_report_identity_and_numbers_are_bound(self) -> None:
        cases = (
            ("target", "asic"),
            ("project_sck_to_boundary_max_ns", 2.0),
        )
        for field, value in cases:
            with self.subTest(field=field):
                original = self.integration_reports["fpga"][field]
                self.integration_reports["fpga"][field] = value
                self.write_integration_report("fpga")
                self.write_evidence()
                with self.assertRaisesRegex(
                    verifier.QualificationError, "differs from its canonical"
                ):
                    self.verify()
                self.integration_reports["fpga"][field] = original
                self.write_integration_report("fpga")

    def test_integration_report_release_identity_is_bound(self) -> None:
        release = self.integration_reports["asic"]["release"]
        assert isinstance(release, dict)
        release["gds_sha256"] = "sha256:" + "0" * 64
        self.write_integration_report("asic")
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "differs from its canonical"):
            self.verify()

    def test_nonpositive_uncertainty_adjusted_margin_is_rejected(self) -> None:
        measurement = self.evidence["timing"]["measurements"][0]
        measurement["setup_margin_ns"] = 2.0
        measurement["probe_uncertainty_ns"] = 2.0
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "no positive setup margin"):
            self.verify()

    def test_artifact_hash_tamper_is_rejected(self) -> None:
        self.artifact.write_text("tampered synthetic artifact\n", encoding="utf-8")
        with self.assertRaisesRegex(verifier.QualificationError, "artifact hash mismatch"):
            self.verify()

    def test_missing_timing_coverage_is_rejected(self) -> None:
        self.evidence["timing"]["measurements"].pop()
        self.write_evidence()
        with self.assertRaisesRegex(verifier.QualificationError, "exactly 18"):
            self.verify()


if __name__ == "__main__":
    unittest.main()

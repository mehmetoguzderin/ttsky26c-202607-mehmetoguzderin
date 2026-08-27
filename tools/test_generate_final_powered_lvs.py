#!/usr/bin/env python3
"""Focused tests for stock PDK, Netgen LVS, state, and raw-SDF evidence."""

from __future__ import annotations

import copy
import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import generate


class StockNetgenTests(unittest.TestCase):
    top = "proof_top"

    @staticmethod
    def clean_result() -> list[dict[str, object]]:
        records: list[dict[str, object]] = [
            {"pins": [["A"], ["A"]]} for _ in range(generate.EXPECTED_NETGEN_PINS_ONLY_RECORD_COUNT)
        ]

        def full(
            name: str,
            devices: list[list[object]] | None = None,
            nets: int = 2,
            pins: list[str] | None = None,
        ) -> dict[str, object]:
            device_list = devices or [["sky130_fd_pr__nfet_01v8", 1]]
            pin_list = pins or ["A", "Y"]
            return {
                "badelements": [],
                "badnets": [],
                "devices": [device_list, copy.deepcopy(device_list)],
                "name": [name, name],
                "nets": [nets, nets],
                "pins": [pin_list, list(pin_list)],
            }

        for index in range(generate.EXPECTED_NETGEN_FULL_RECORD_COUNT - 3):
            records.append(full(f"sky130_fd_sc_hd__stock_cell_{index}"))
        records.append(
            full(
                "sky130_fd_sc_hd__decap_3",
                [
                    ["sky130_fd_pr__pfet_01v8_hvt", 1],
                    ["sky130_fd_pr__nfet_01v8", 1],
                ],
                4,
                ["VPB", "VNB", "VPWR", "VGND"],
            )
        )
        records.append(
            full(
                "sky130_fd_sc_hd__diode_2",
                [["sky130_fd_pr__diode_pw2nd_05v5", 1]],
                2,
                ["VNB", "DIODE", "VGND", "VPB", "VPWR"],
            )
        )
        records.append(full(StockNetgenTests.top))
        return records

    def test_exact_stock_netgen_result_is_accepted(self) -> None:
        result = self.clean_result()
        self.assertEqual(len(result), generate.EXPECTED_NETGEN_RECORD_COUNT)
        self.assertEqual(
            generate.validate_netgen_clean_result(result, self.top),
            generate.EXPECTED_NETGEN_RECORD_COUNT,
        )

    def test_lvs_difference_or_inventory_change_fails(self) -> None:
        bad = self.clean_result()
        bad[-1]["badnets"] = ["changed"]
        with self.assertRaisesRegex(generate.GenerateError, "not clean"):
            generate.validate_netgen_clean_result(bad, self.top)
        with self.assertRaisesRegex(generate.GenerateError, "inventory changed"):
            generate.validate_netgen_clean_result(self.clean_result()[:-1], self.top)

    def test_special_pdk_cell_comparisons_remain_exact(self) -> None:
        for name in ("sky130_fd_sc_hd__decap_3", "sky130_fd_sc_hd__diode_2"):
            bad = self.clean_result()
            record = next(item for item in bad if item.get("name") == [name, name])
            record["nets"] = [3, 3]
            with self.subTest(name=name):
                with self.assertRaisesRegex(generate.GenerateError, "pinned model"):
                    generate.validate_netgen_clean_result(bad, self.top)

    def test_stock_netgen_warning_inventory_is_exact(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            log = Path(temporary) / "netgen-lvs.log"
            expected = [
                *generate.EXPECTED_NETGEN_NAMESPACE_WARNINGS,
                generate.EXPECTED_NETGEN_MIXED_FORMAT_WARNING,
                generate.EXPECTED_NETGEN_MIXED_FORMAT_WARNING,
            ]
            log.write_text("\n".join(expected) + "\n", encoding="utf-8")
            report = generate.audit_stock_lvs_diagnostics(log)
            self.assertEqual(report["expected_count"], 4)
            self.assertEqual(report["unexpected_count"], 0)
            log.write_text("\n".join(expected[:-1]) + "\n", encoding="utf-8")
            with self.assertRaises(generate.GenerateError):
                    generate.audit_stock_lvs_diagnostics(log)


class StockNetgenSetupTests(unittest.TestCase):
    def test_librelane_netgen_setup_hash_rejects_tampering(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "setup.tcl"
            path.write_text("stock pinned setup\n", encoding="utf-8")
            expected = generate.hash_bytes(path.read_bytes())
            with mock.patch.object(
                generate, "EXPECTED_NETGEN_SETUP_SHA256", expected
            ):
                self.assertEqual(
                    generate.validate_librelane_netgen_setup(path), expected
                )
                path.write_text("tampered setup\n", encoding="utf-8")
                with self.assertRaisesRegex(generate.GenerateError, "setup changed"):
                    generate.validate_librelane_netgen_setup(path)


class StockStateTests(unittest.TestCase):
    def test_only_the_pinned_infinity_inventory_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "state.json"
            metrics = {key: math.inf for key in generate.EXPECTED_FILL_STATE_INFINITY_KEYS}
            path.write_text(
                json.dumps({"metrics": metrics}, allow_nan=True) + "\n",
                encoding="utf-8",
            )
            loaded = generate.load_librelane_state(
                path, "stock test state", generate.EXPECTED_FILL_STATE_INFINITY_KEYS
            )
            self.assertTrue(all(math.isinf(value) for value in loaded["metrics"].values()))
            metrics["unexpected"] = math.inf
            path.write_text(
                json.dumps({"metrics": metrics}, allow_nan=True) + "\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(generate.GenerateError, "inventory changed"):
                generate.load_librelane_state(
                    path, "stock test state", generate.EXPECTED_FILL_STATE_INFINITY_KEYS
                )


class StockPdkPackagingTests(unittest.TestCase):
    def test_exact_untouched_pdk_metadata_is_required(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary)
            run = project / "runs" / "wokwi"
            submission = project / "tt_submission"
            run.mkdir(parents=True)
            submission.mkdir()
            text = json.dumps(generate.base_pdk_metadata(), sort_keys=True) + "\n"
            (run / "pdk.json").write_text(text, encoding="utf-8")
            (submission / "pdk.json").write_text(text, encoding="utf-8")
            generate.validate_packaged_pdk(project)

            augmented = {**generate.base_pdk_metadata(), "LOCAL_CORRECTION": "forbidden"}
            text = json.dumps(augmented, sort_keys=True) + "\n"
            (run / "pdk.json").write_text(text, encoding="utf-8")
            (submission / "pdk.json").write_text(text, encoding="utf-8")
            with self.assertRaisesRegex(generate.GenerateError, "exact untouched"):
                generate.validate_packaged_pdk(project)


class ProofArtifactReferenceTests(unittest.TestCase):
    def test_every_nested_artifact_reference_must_be_recorded(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            artifact = directory / "layout.spice"
            artifact.write_text("stock extracted circuit\n", encoding="utf-8")
            report: dict[str, object] = {
                "artifacts": [
                    {
                        "bytes": artifact.stat().st_size,
                        "path": artifact.name,
                        "sha256": generate.hash_bytes(artifact.read_bytes()),
                    }
                ],
                "binding": {
                    "layout": [
                        {
                            "artifact": artifact.name,
                            "metrics_artifact": artifact.name,
                        }
                    ],
                },
            }
            generate.validate_proof_artifacts(directory, report, "stock test evidence")

            report["binding"] = {
                "layout": [
                    {
                        "artifact": artifact.name,
                        "metrics_artifact": "missing.spice",
                    }
                ]
            }
            with self.assertRaisesRegex(generate.GenerateError, "unrecorded artifacts"):
                generate.validate_proof_artifacts(directory, report, "stock test evidence")


class StockSdfEvidenceTests(unittest.TestCase):
    top = "tt_um_stock_sdf"

    def test_nine_raw_sdfs_are_hash_bound_without_rewriting(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            project = Path(temporary).resolve()
            run = project / "runs" / "wokwi"
            sta = run / "55-openroad-stapostpnr"
            final = run / "final" / "sdf"
            sta.mkdir(parents=True)
            (sta / "config.json").write_text(
                json.dumps(
                    {
                        "meta": {
                            "librelane_version": "3.0.5",
                            "step": "OpenROAD.STAPostPNR",
                        }
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            sdf_state: dict[str, str] = {}
            for corner in generate.EXPECTED_STA_CORNERS:
                name = f"{self.top}__{corner}.sdf"
                source = sta / corner / name
                snapshot = final / corner / name
                source.parent.mkdir()
                snapshot.parent.mkdir(parents=True)
                data = f"(DELAYFILE (DESIGN \"{self.top}\") (CORNER \"{corner}\"))\n"
                source.write_text(data, encoding="utf-8")
                snapshot.write_text(data, encoding="utf-8")
                sdf_state[corner] = (
                    f"/workspace/runs/wokwi/{sta.name}/{corner}/{name}"
                )
            state = {
                "metrics": {
                    key: math.inf
                    for key in generate.EXPECTED_SIGNOFF_STATE_INFINITY_KEYS
                },
                "sdf": sdf_state,
            }
            (sta / "state_out.json").write_text(
                json.dumps(state, allow_nan=True) + "\n", encoding="utf-8"
            )
            with mock.patch.object(
                generate,
                "EXPECTED_RAW_SDF_FORM_COUNTS",
                {"INTERCONNECT": 0, "IOPATH": 0, "TIMINGCHECK": 0},
            ):
                report = generate.create_stock_sdf_evidence(project, self.top)
            self.assertEqual(report["status"], "hash-bound")
            self.assertEqual(set(report["corners"]), set(generate.EXPECTED_STA_CORNERS))
            self.assertEqual(len(report["artifacts"]), 9)
            for record in report["artifacts"]:
                archived = (
                    run / "release-evidence" / "stock-sdf" / str(record["path"])
                )
                corner = Path(str(record["path"])).parts[1]
                source = sta / corner / archived.name
                self.assertEqual(archived.read_bytes(), source.read_bytes())

    def test_raw_sdf_form_inventory_is_exact_and_nontransforming(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "raw.sdf"
            raw = (
                "(DELAYFILE\n"
                "  (INTERCONNECT A B (1:2:3))\n"
                "  (IOPATH A Y (1:2:3))\n"
                "  (TIMINGCHECK (WIDTH (posedge CLK) (1:2:3)))\n"
                ")\n"
            )
            path.write_text(raw, encoding="utf-8")
            expected = {"INTERCONNECT": 1, "IOPATH": 1, "TIMINGCHECK": 1}
            with mock.patch.object(generate, "EXPECTED_RAW_SDF_FORM_COUNTS", expected):
                self.assertEqual(
                    generate.audit_raw_stock_sdf_inventory(path, "test SDF"), expected
                )
                self.assertEqual(path.read_text(encoding="utf-8"), raw)
                path.write_text(raw.replace("  (IOPATH", "  (IOPATH A B (1:2:3))\n  (IOPATH"), encoding="utf-8")
                with self.assertRaisesRegex(generate.GenerateError, "inventory changed"):
                    generate.audit_raw_stock_sdf_inventory(path, "test SDF")


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Focused tests for the geometry-scaled routed-wire contract."""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import generate


class WireLengthContractTest(unittest.TestCase):
    def test_positive_value_is_reported_with_pinned_threshold(self) -> None:
        self.assertEqual(
            generate.validate_wire_length_metrics(
                {"route__wirelength__max": 427.75}, "test sign-off"
            ),
            {
                "max_wire_length_um": 427.75,
                "wire_length_threshold_um": 440.0,
            },
        )

    def test_threshold_boundary_is_exclusive(self) -> None:
        with self.assertRaisesRegex(generate.GenerateError, "reaches the 440 um threshold"):
            generate.validate_wire_length_metrics(
                {"route__wirelength__max": 440}, "test sign-off"
            )

    def test_metric_tampering_fails_closed(self) -> None:
        invalid_values = (None, True, -0.001, "439", math.nan, math.inf, -math.inf)
        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    generate.GenerateError, "must be finite and nonnegative"
                ):
                    generate.validate_wire_length_metrics(
                        {"route__wirelength__max": value}, "test sign-off"
                    )

    def test_config_tampering_fails_closed(self) -> None:
        invalid_values = (None, True, 439, 440.001, "440", math.nan, math.inf, -math.inf)
        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    generate.GenerateError, "must be exactly 440 um"
                ):
                    generate.validate_wire_length_config(
                        {"WIRE_LENGTH_THRESHOLD": value}
                    )


class PlacementDensityContractTest(unittest.TestCase):
    def test_hard_maximum_is_accepted(self) -> None:
        self.assertEqual(
            generate.validate_placement_density_config(
                {"PL_TARGET_DENSITY_PCT": 90}
            ),
            90.0,
        )

    def test_value_beyond_hard_maximum_is_rejected(self) -> None:
        with self.assertRaisesRegex(generate.GenerateError, "no greater than 90%"):
            generate.validate_placement_density_config(
                {"PL_TARGET_DENSITY_PCT": 90.000001}
            )

    def test_source_density_cannot_round_down_at_binary_float_boundary(self) -> None:
        metadata = '{\n  "PL_TARGET_DENSITY_PCT":90.000000000000000001\n}\n'
        with mock.patch.object(generate, "read_text", return_value=metadata):
            with self.assertRaisesRegex(generate.GenerateError, "no greater than 90%"):
                generate.source_placement_density()

    def test_source_density_rejects_escaped_semantic_duplicate(self) -> None:
        metadata = (
            '{\n  "PL_TARGET_DENSITY_PCT":100,\n'
            '  "PL_TARGET_DENSITY_PC\\u0054":90\n}\n'
        )
        with mock.patch.object(generate, "read_text", return_value=metadata):
            with self.assertRaisesRegex(generate.GenerateError, "duplicates semantic key"):
                generate.source_placement_density()

    def test_malformed_density_is_rejected(self) -> None:
        invalid_values = (
            None,
            True,
            0,
            -0.001,
            "90",
            math.nan,
            math.inf,
            -math.inf,
        )
        for value in invalid_values:
            with self.subTest(value=value):
                with self.assertRaisesRegex(
                    generate.GenerateError, "no greater than 90%"
                ):
                    generate.validate_placement_density_config(
                        {"PL_TARGET_DENSITY_PCT": value}
                    )

    def test_resolved_floorplan_matches_exact_source_and_1x1_die(self) -> None:
        self.assertEqual(
            generate.validate_resolved_floorplan_settings(
                {
                    "PL_TARGET_DENSITY_PCT": 90,
                    "DIE_AREA": [0, 0, 161, 111.52],
                },
                90.0,
                "test flow",
            ),
            90.0,
        )

    def test_resolved_density_override_is_rejected(self) -> None:
        with self.assertRaisesRegex(
            generate.GenerateError, "differs from the validated source target"
        ):
            generate.validate_resolved_floorplan_settings(
                {
                    "PL_TARGET_DENSITY_PCT": 89,
                    "DIE_AREA": [0, 0, 161, 111.52],
                },
                90.0,
                "test flow",
            )

    def test_resolved_die_area_override_is_rejected(self) -> None:
        invalid_areas = (
            None,
            [0, 0, 161, 225.76],
            [0, 0, 161, 111.520001],
            [0, 0, 161],
            [0, 0, 161, "111.52"],
            [0, 0, 161, True],
        )
        for area in invalid_areas:
            with self.subTest(area=area):
                with self.assertRaisesRegex(
                    generate.GenerateError, "resolved DIE_AREA must be exactly"
                ):
                    generate.validate_resolved_floorplan_settings(
                        {"PL_TARGET_DENSITY_PCT": 90, "DIE_AREA": area},
                        90.0,
                        "test flow",
                    )

    def test_duplicate_tile_allocation_is_rejected(self) -> None:
        metadata = "project:\n  tiles: \"1x1\"\n  tiles: \"1x2\"\n"
        with mock.patch.object(generate, "read_text", return_value=metadata):
            with self.assertRaisesRegex(
                generate.GenerateError, "must define tiles exactly once"
            ):
                generate.yaml_value("tiles")

    def test_yaml_alias_cannot_expand_project_allocation(self) -> None:
        metadata = (
            "defaults: &bad {tiles: \"1x2\"}\n"
            "decoy:\n"
            "  tiles: \"1x1\"\n"
            "project:\n"
            "  <<: *bad\n"
        )
        with mock.patch.object(generate, "read_text", return_value=metadata):
            with self.assertRaisesRegex(
                generate.GenerateError,
                "uses a noncanonical mapping key",
            ):
                generate.project_tile_allocation()

    def test_encoded_or_tagged_allocation_keys_are_rejected(self) -> None:
        cases = (
            'project:\n  tiles: "1x1"\n"\\u0070roject": {tiles: "1x2"}\n',
            'project:\n  tiles: "1x1"\n!!str project: {tiles: "1x2"}\n',
            'project:\n  tiles: "1x1"\n  "\\u0074iles": "1x2"\n',
        )
        for metadata in cases:
            with self.subTest(metadata=metadata):
                with mock.patch.object(generate, "read_text", return_value=metadata):
                    with self.assertRaisesRegex(
                        generate.GenerateError, "uses a noncanonical mapping key"
                    ):
                        generate.project_tile_allocation()

    def test_only_literal_project_scoped_tile_is_accepted(self) -> None:
        metadata = "project:\n  tiles: \"1x1\"  # hard cap\nother:\n  value: 1\n"
        with mock.patch.object(generate, "read_text", return_value=metadata):
            self.assertEqual(generate.project_tile_allocation(), "1x1")


class UtilizationSelectionContractTest(unittest.TestCase):
    @staticmethod
    def candidate(recipe: str, utilization: float, apd: float) -> generate.Candidate:
        return generate.Candidate(
            recipe=recipe,
            path=Path(f"{recipe}.v"),
            metrics={
                "asic_apd": apd,
                "asic_area_um2": 1.0,
                "asic_setup_slack_ns": 1.0,
                "asic_setup_tns_ns": 0.0,
                "asic_hold_slack_ns": 1.0,
                "asic_hold_tns_ns": 0.0,
                "asic_utilization_pct": utilization,
            },
        )

    def test_value_just_below_hard_limit_is_eligible(self) -> None:
        baseline = self.candidate("baseline", 89.999999, 2.0)
        transformed = self.candidate("circt-direct", 90.0, 1.0)
        self.assertIs(generate.select((baseline, transformed)), baseline)

    def test_hard_limit_equality_is_ineligible(self) -> None:
        candidates = (
            self.candidate("baseline", 90.0, 2.0),
            self.candidate("circt-direct", 90.0, 1.0),
        )
        with self.assertRaisesRegex(
            generate.GenerateError,
            "no timing-clean candidate below the ASIC utilization limit",
        ):
            generate.select(candidates)

    def test_computed_area_ratio_cannot_be_rounded_below_limit(self) -> None:
        with tempfile.TemporaryDirectory(prefix="utilization-hard-cap-") as temporary:
            project = Path(temporary)
            run = project / "runs/ppa"
            final = run / "final"
            step = run / "01-openroad-test"
            final.mkdir(parents=True)
            step.mkdir()
            (final / "metrics.json").write_text(
                json.dumps({"design__core__area": 16493.3}) + "\n",
                encoding="utf-8",
            )
            (step / "state_out.json").write_text(
                json.dumps(
                    {
                        "metrics": {
                            "design__core__area": 16493.3,
                            "design__instance__area__stdcell": 14845.0,
                            "design__instance__area__macros": 0.0,
                            "design__instance__utilization": 0.900062,
                        }
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            utilization, area, _, _ = generate.gds_utilization(project)
            self.assertEqual(area, 14845.0)
            self.assertGreater(utilization, generate.ASIC_UTILIZATION_LIMIT_PCT)

    def test_exact_decimal_utilization_boundary_is_not_rounded_down(self) -> None:
        with tempfile.TemporaryDirectory(prefix="utilization-exact-cap-") as temporary:
            project = Path(temporary)
            run = project / "runs/ppa"
            final = run / "final"
            step = run / "01-openroad-test"
            final.mkdir(parents=True)
            step.mkdir()
            (final / "metrics.json").write_text(
                '{"design__core__area":16493.3}\n', encoding="utf-8"
            )
            (step / "state_out.json").write_text(
                '{"metrics":{"design__core__area":16493.3,'
                '"design__instance__area__stdcell":14843.97,'
                '"design__instance__area__macros":0,'
                '"design__instance__utilization":0.9}}\n',
                encoding="utf-8",
            )
            utilization, _, _, _ = generate.gds_utilization(project)
            self.assertEqual(utilization, generate.ASIC_UTILIZATION_LIMIT_PCT)


if __name__ == "__main__":
    unittest.main()

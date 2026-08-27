#!/usr/bin/env python3
"""Focused fail-closed tests for the producer's untouched stock-PDK boundary."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import generate


class SourceStockPdkGuardTests(unittest.TestCase):
    def test_source_may_not_override_technology_or_cell_lefs(self) -> None:
        for key, value in (
            ("TECH_LEFS", {"nom_*": "dir::local-overlay.tlef"}),
            ("CELL_LEFS", ["dir::local-overlay.lef"]),
        ):
            with self.subTest(key=key):
                with self.assertRaisesRegex(
                    generate.GenerateError, "must not override or extend.*" + key
                ):
                    generate.validate_source_stock_pdk_config({key: value})

    def test_source_may_not_inject_meta_substitutions_or_plugins(self) -> None:
        with self.assertRaisesRegex(generate.GenerateError, "must not override or extend.*meta"):
            generate.validate_source_stock_pdk_config(
                {"meta": {"substituting_steps": {"OpenROAD.DetailedRoute": "Local.Plugin"}}}
            )
        with self.assertRaisesRegex(generate.GenerateError, "must not inject.*plugins"):
            generate.validate_source_stock_pdk_config(
                {"project": {"warning_plugin": "dir::plugin.py"}}
            )
        for key in ("flow", "step"):
            with self.subTest(key=key):
                with self.assertRaisesRegex(generate.GenerateError, "must not inject"):
                    generate.validate_source_stock_pdk_config(
                        {"project": {key: "Local.Plugin"}}
                    )

    def test_source_may_not_reintroduce_the_old_eco_diode_step(self) -> None:
        with self.assertRaisesRegex(
            generate.GenerateError, "must not override or extend.*INSERT_ECO_DIODES"
        ):
            generate.validate_source_stock_pdk_config({"INSERT_ECO_DIODES": True})


class ResolvedStockPdkGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name).resolve()
        self.pdk_root = (
            self.base
            / "stock"
            / "ciel"
            / "sky130"
            / "versions"
            / generate.PDK_VERSION
        )
        (self.pdk_root / "sky130A").mkdir(parents=True)
        (self.pdk_root / "sky130A" / "SOURCES").write_text(
            f"open_pdks {generate.PDK_VERSION}\n", encoding="ascii"
        )
        self.tech_paths = {
            corner: self._write(relative, f"stock tech {corner}\n")
            for corner, relative in {
                "max_*": "sky130A/test/max.tlef",
                "min_*": "sky130A/test/min.tlef",
                "nom_*": "sky130A/test/nom.tlef",
            }.items()
        }
        self.cell_paths = [
            self._write("sky130A/test/ef.lef", "stock ef cells\n"),
            self._write("sky130A/test/fd.lef", "stock fd cells\n"),
        ]
        self.lib_path = self._write("sky130A/test/nom.lib", "stock timing\n")
        self.resolved: dict[str, object] = {
            "CELL_LEFS": [str(path) for path in self.cell_paths],
            "LIB": {"nom_*": [str(self.lib_path)]},
            "PDK": "sky130A",
            "PDK_ROOT": str(self.pdk_root),
            "STD_CELL_LIBRARY": "sky130_fd_sc_hd",
            "STD_CELL_LIBRARY_OPT": None,
            "TECH_LEFS": {
                corner: str(path) for corner, path in self.tech_paths.items()
            },
            "meta": {
                "flow": None,
                "librelane_version": generate.LIBRELANE_VERSION,
                "step": None,
                "substituting_steps": None,
                "version": 1,
            },
        }
        self.resolved.update(
            {key: None for key in generate.STOCK_RESOLVED_EMPTY_INPUT_KEYS}
        )
        self.path_keys = ("CELL_LEFS", "LIB", "TECH_LEFS")
        with mock.patch.object(generate, "STOCK_PDK_RESOLVED_PATH_KEYS", self.path_keys):
            self.manifest = generate.stock_pdk_input_manifest(
                self.resolved, self.pdk_root, "fixture"
            )
        self.tech_constants = {
            corner: (
                path.relative_to(self.pdk_root).as_posix(),
                generate.hash_bytes(path.read_bytes()),
            )
            for corner, path in self.tech_paths.items()
        }
        self.cell_constants = tuple(
            (
                path.relative_to(self.pdk_root).as_posix(),
                generate.hash_bytes(path.read_bytes()),
            )
            for path in self.cell_paths
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _write(self, relative: str, text: str) -> Path:
        path = self.pdk_root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="ascii")
        return path

    def _guard_patches(self):
        return (
            mock.patch.object(generate, "STOCK_PDK_RESOLVED_PATH_KEYS", self.path_keys),
            mock.patch.object(generate, "EXPECTED_STOCK_TECH_LEFS", self.tech_constants),
            mock.patch.object(generate, "EXPECTED_STOCK_CELL_LEFS", self.cell_constants),
            mock.patch.object(
                generate, "EXPECTED_STOCK_PDK_INPUT_COUNT", self.manifest["count"]
            ),
            mock.patch.object(
                generate,
                "EXPECTED_STOCK_PDK_INPUT_MANIFEST_SHA256",
                self.manifest["manifest_sha256"],
            ),
        )

    def _validate(self, resolved: dict[str, object], expected_root: Path | None = None):
        patches = self._guard_patches()
        with patches[0], patches[1], patches[2], patches[3], patches[4]:
            return generate.validate_resolved_stock_pdk_config(
                resolved, expected_root or self.pdk_root, "fixture"
            )

    def test_exact_stock_fixture_is_accepted(self) -> None:
        self.assertEqual(self._validate(self.resolved), self.manifest)

    def test_resolved_local_overlay_path_is_rejected_even_with_stock_bytes(self) -> None:
        overlay = self.base / "project" / "local-view-shadow" / "nom.tlef"
        overlay.parent.mkdir(parents=True)
        overlay.write_bytes(self.tech_paths["nom_*"].read_bytes())
        tampered = copy.deepcopy(self.resolved)
        tampered["TECH_LEFS"]["nom_*"] = str(overlay)  # type: ignore[index]
        with self.assertRaisesRegex(generate.GenerateError, "escapes the exact pinned PDK root"):
            self._validate(tampered)

    def test_self_consistent_overlay_root_rewrite_is_rejected(self) -> None:
        overlay_root = self.base / "project" / "local-view-shadow"
        for source in [*self.tech_paths.values(), *self.cell_paths, self.lib_path]:
            destination = overlay_root / source.relative_to(self.pdk_root)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(source.read_bytes())
        sources = overlay_root / "sky130A" / "SOURCES"
        sources.write_text(f"open_pdks {generate.PDK_VERSION}\n", encoding="ascii")

        def rewrite(value: object) -> object:
            if isinstance(value, str):
                return value.replace(str(self.pdk_root), str(overlay_root))
            if isinstance(value, list):
                return [rewrite(child) for child in value]
            if isinstance(value, dict):
                return {key: rewrite(child) for key, child in value.items()}
            return value

        tampered = rewrite(copy.deepcopy(self.resolved))
        self.assertIsInstance(tampered, dict)
        with self.assertRaisesRegex(generate.GenerateError, "exact fetched PDK_ROOT"):
            self._validate(tampered)  # type: ignore[arg-type]

    def test_non_lef_pdk_input_content_is_bound_by_full_manifest(self) -> None:
        self.lib_path.write_text("locally corrected timing\n", encoding="ascii")
        with self.assertRaisesRegex(generate.GenerateError, "input manifest changed"):
            self._validate(self.resolved)

    def test_cell_lef_order_is_canonical_and_extra_entry_is_rejected(self) -> None:
        reordered = copy.deepcopy(self.resolved)
        reordered["CELL_LEFS"] = list(reversed(reordered["CELL_LEFS"]))  # type: ignore[arg-type]
        self.assertEqual(self._validate(reordered), self.manifest)
        extended = copy.deepcopy(self.resolved)
        extended["CELL_LEFS"].append(str(self.cell_paths[0]))  # type: ignore[union-attr]
        with self.assertRaisesRegex(generate.GenerateError, "CELL_LEFS inventory"):
            self._validate(extended)

    def test_project_model_extension_is_rejected(self) -> None:
        tampered = copy.deepcopy(self.resolved)
        tampered["EXTRA_LEFS"] = [str(self.cell_paths[0])]
        with self.assertRaisesRegex(generate.GenerateError, "project-controlled PDK/model"):
            self._validate(tampered)

    def test_resolved_substituting_step_is_rejected(self) -> None:
        tampered = copy.deepcopy(self.resolved)
        tampered["meta"]["substituting_steps"] = {  # type: ignore[index]
            "OpenROAD.DetailedRoute": "Local.Plugin"
        }
        with self.assertRaisesRegex(generate.GenerateError, "without substituted steps"):
            self._validate(tampered)

    def test_attestation_has_release_consumer_constants(self) -> None:
        with mock.patch.object(generate, "EXPECTED_STOCK_TECH_LEFS", self.tech_constants), \
                mock.patch.object(generate, "EXPECTED_STOCK_CELL_LEFS", self.cell_constants):
            report = generate.stock_pdk_attestation(self.manifest)
        self.assertEqual(report["status"], "exact-stock")
        self.assertEqual(report["resolved_input_count"], self.manifest["count"])
        self.assertEqual(
            report["resolved_input_manifest_sha256"], self.manifest["manifest_sha256"]
        )


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
"""Fail-closed verifier for TTSKY26c board-qualification evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BOM = ROOT / "companion" / "hardware" / "bom.json"
DEFAULT_SCHEMA = ROOT / "companion" / "hardware" / "qualification.schema.json"
TOP = "tt_um_ttsky26c_vga_qspi"
SCHEMA_REFERENCE = "./qualification.schema.json"
SCHEMA_ID = "./qualification.schema.json"
SHA256_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
COMMIT_RE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
IDENTIFIER_RE = re.compile(r"[a-z0-9][a-z0-9_.-]*\Z")

EXPECTED_BOM_COMPONENTS = {
    "qspi_flash": {
        "manufacturer": "Winbond Electronics",
        "mpn": "W25Q128JVSIQ",
        "grade": "exact_mpn",
        "quantity": 1,
        "references": ["U_FLASH"],
    },
    "psram": {
        "manufacturer": "AP Memory Technology",
        "mpn": "APS6404L-3SQR-SN",
        "grade": "standard_non_x",
        "quantity": 2,
        "references": ["U_PSRAM_A", "U_PSRAM_B"],
    },
}
EXPECTED_POLICY = {
    "clock_hz": 25_175_000,
    "maximum_evidence_age_days": 90,
    "miso_return_limit_ns": 60.0,
    "required_targets": ["fpga", "asic"],
    "required_memories": ["flash", "psram_a", "psram_b"],
    "required_corners": ["low_voltage_hot", "nominal", "high_voltage_cold"],
}


class QualificationError(ValueError):
    """Raised when qualification evidence is incomplete or inconsistent."""


@dataclass(frozen=True)
class ExpectedRelease:
    source_commit: str
    source_sha256: str
    bitstream_sha256: str
    gds_sha256: str


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise QualificationError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise QualificationError(f"non-finite JSON number is forbidden: {value}")


def _load_json(path: Path, description: str) -> Any:
    try:
        return json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except QualificationError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise QualificationError(f"cannot read {description} {path}: {exc}") from exc


def _object(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise QualificationError(f"{where} must be an object")
    return value


def _array(value: Any, where: str) -> list[Any]:
    if not isinstance(value, list):
        raise QualificationError(f"{where} must be an array")
    return value


def _exact_keys(value: dict[str, Any], keys: set[str], where: str) -> None:
    observed = set(value)
    if observed != keys:
        raise QualificationError(
            f"{where} keys differ: missing={sorted(keys - observed)}, "
            f"extra={sorted(observed - keys)}"
        )


def _nonempty(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise QualificationError(f"{where} must be a nonempty, trimmed string")
    return value


def _identifier(value: Any, where: str) -> str:
    text = _nonempty(value, where)
    if not IDENTIFIER_RE.fullmatch(text):
        raise QualificationError(f"{where} is not a canonical identifier: {text!r}")
    return text


def _sha256(value: Any, where: str) -> str:
    text = _nonempty(value, where)
    if not SHA256_RE.fullmatch(text):
        raise QualificationError(f"{where} must be sha256 followed by 64 lowercase hex digits")
    return text


def _number(value: Any, where: str, *, minimum: float | None = None,
            exclusive_minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise QualificationError(f"{where} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise QualificationError(f"{where} must be finite")
    if minimum is not None and result < minimum:
        raise QualificationError(f"{where} must be at least {minimum}")
    if exclusive_minimum is not None and result <= exclusive_minimum:
        raise QualificationError(f"{where} must be greater than {exclusive_minimum}")
    return result


def _timestamp(value: Any, where: str) -> datetime:
    text = _nonempty(value, where)
    try:
        parsed = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
    except ValueError as exc:
        raise QualificationError(f"{where} is not an ISO-8601 timestamp: {text!r}") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise QualificationError(f"{where} must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def _calendar_date(value: Any, where: str) -> date:
    text = _nonempty(value, where)
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise QualificationError(f"{where} is not an ISO-8601 date: {text!r}") from exc


def _expect(value: Any, expected: Any, where: str) -> None:
    if value != expected or isinstance(value, bool) != isinstance(expected, bool):
        raise QualificationError(f"{where} must equal {expected!r}, got {value!r}")


def _validate_schema(path: Path) -> None:
    schema = _object(_load_json(path, "qualification schema"), "qualification schema")
    if schema.get("$schema") != "https://json-schema.org/draft/2020-12/schema":
        raise QualificationError("qualification schema does not declare JSON Schema 2020-12")
    if schema.get("$id") != SCHEMA_ID:
        raise QualificationError("qualification schema identity differs")
    if schema.get("type") != "object" or schema.get("additionalProperties") is not False:
        raise QualificationError("qualification schema root is not fail-closed")
    required = schema.get("required")
    properties = schema.get("properties")
    if not isinstance(required, list) or not isinstance(properties, dict):
        raise QualificationError("qualification schema root structure is incomplete")
    if set(required) != set(properties):
        raise QualificationError("qualification schema root required/properties differ")


def _validate_bom(path: Path) -> dict[str, Any]:
    bom = _object(_load_json(path, "BOM"), "BOM")
    _exact_keys(
        bom,
        {"schema_version", "project", "substitutions_allowed", "components", "qualification_policy"},
        "BOM",
    )
    _expect(bom["schema_version"], 1, "BOM.schema_version")
    _expect(bom["project"], TOP, "BOM.project")
    _expect(bom["substitutions_allowed"], False, "BOM.substitutions_allowed")
    components = _array(bom["components"], "BOM.components")
    if len(components) != len(EXPECTED_BOM_COMPONENTS):
        raise QualificationError("BOM must contain exactly the flash and PSRAM component groups")
    observed: dict[str, dict[str, Any]] = {}
    component_keys = {
        "role", "manufacturer", "mpn", "grade", "quantity", "references", "approved_alternates"
    }
    for index, raw in enumerate(components):
        component = _object(raw, f"BOM.components[{index}]")
        _exact_keys(component, component_keys, f"BOM.components[{index}]")
        role = _nonempty(component["role"], f"BOM.components[{index}].role")
        if role in observed:
            raise QualificationError(f"duplicate BOM role: {role}")
        observed[role] = component
    if set(observed) != set(EXPECTED_BOM_COMPONENTS):
        raise QualificationError(f"BOM roles differ: {sorted(observed)}")
    for role, expected in EXPECTED_BOM_COMPONENTS.items():
        component = observed[role]
        for field, value in expected.items():
            _expect(component[field], value, f"BOM.{role}.{field}")
        _expect(component["approved_alternates"], [], f"BOM.{role}.approved_alternates")
    policy = _object(bom["qualification_policy"], "BOM.qualification_policy")
    _exact_keys(policy, set(EXPECTED_POLICY), "BOM.qualification_policy")
    for field, value in EXPECTED_POLICY.items():
        _expect(policy[field], value, f"BOM.qualification_policy.{field}")
    return policy


def _validate_expected(expected: ExpectedRelease) -> None:
    if not COMMIT_RE.fullmatch(expected.source_commit):
        raise QualificationError("expected source commit must be 40 or 64 lowercase hex digits")
    _sha256(expected.source_sha256, "expected source SHA-256")
    _sha256(expected.bitstream_sha256, "expected bitstream SHA-256")
    _sha256(expected.gds_sha256, "expected GDS SHA-256")


def _validate_hardware(value: Any) -> None:
    hardware = _object(value, "evidence.hardware")
    names = {"fpga_board", "asic_board", "selector", "qspi_pmod", "vga_pmod", "gamepad_pmod"}
    _exact_keys(hardware, names, "evidence.hardware")
    identities: set[tuple[str, str, str]] = set()
    fields = {"manufacturer", "model", "revision", "serial"}
    for name in sorted(names):
        item = _object(hardware[name], f"evidence.hardware.{name}")
        _exact_keys(item, fields, f"evidence.hardware.{name}")
        for field in fields:
            _nonempty(item[field], f"evidence.hardware.{name}.{field}")
        identity = (item["manufacturer"], item["model"], item["serial"])
        if identity in identities:
            raise QualificationError(f"duplicate hardware identity at evidence.hardware.{name}")
        identities.add(identity)


def _validate_firmware(value: Any) -> None:
    firmware = _object(value, "evidence.firmware")
    roles = {"demoboard", "selector", "gamepad"}
    _exact_keys(firmware, roles, "evidence.firmware")
    fields = {"name", "version", "sha256"}
    for role in sorted(roles):
        item = _object(firmware[role], f"evidence.firmware.{role}")
        _exact_keys(item, fields, f"evidence.firmware.{role}")
        _nonempty(item["name"], f"evidence.firmware.{role}.name")
        _nonempty(item["version"], f"evidence.firmware.{role}.version")
        _sha256(item["sha256"], f"evidence.firmware.{role}.sha256")


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def _validate_artifacts(value: Any, evidence_path: Path) -> dict[str, Path]:
    entries = _array(value, "evidence.artifacts")
    if not entries:
        raise QualificationError("evidence.artifacts must not be empty")
    root = evidence_path.parent.resolve()
    result: dict[str, Path] = {}
    paths: set[Path] = set()
    fields = {"id", "path", "sha256", "media_type"}
    for index, raw in enumerate(entries):
        item = _object(raw, f"evidence.artifacts[{index}]")
        _exact_keys(item, fields, f"evidence.artifacts[{index}]")
        artifact_id = _identifier(item["id"], f"evidence.artifacts[{index}].id")
        if artifact_id in result:
            raise QualificationError(f"duplicate artifact id: {artifact_id}")
        relative_text = _nonempty(item["path"], f"evidence.artifacts[{index}].path")
        if "\\" in relative_text:
            raise QualificationError(f"artifact path must use POSIX separators: {relative_text!r}")
        relative = PurePosixPath(relative_text)
        if (relative.is_absolute() or ".." in relative.parts or "." in relative.parts or
                str(relative) != relative_text):
            raise QualificationError(f"artifact path escapes or is not canonical: {relative_text!r}")
        candidate = root / Path(*relative.parts)
        if candidate.is_symlink():
            raise QualificationError(f"artifact must not be a symlink: {relative_text!r}")
        path = candidate.resolve()
        if path.parent != root and root not in path.parents:
            raise QualificationError(f"artifact path escapes evidence bundle: {relative_text!r}")
        if path.is_symlink() or not path.is_file():
            raise QualificationError(f"artifact is missing, non-file, or a symlink: {relative_text!r}")
        if path in paths:
            raise QualificationError(f"artifact path is listed more than once: {relative_text!r}")
        expected_hash = _sha256(item["sha256"], f"evidence.artifacts[{index}].sha256")
        observed_hash = _hash_file(path)
        if observed_hash != expected_hash:
            raise QualificationError(
                f"artifact hash mismatch for {relative_text}: expected {expected_hash}, got {observed_hash}"
            )
        _nonempty(item["media_type"], f"evidence.artifacts[{index}].media_type")
        result[artifact_id] = path
        paths.add(path)
    return result


def _artifact_reference(value: Any, where: str, artifacts: dict[str, Path]) -> str:
    artifact_id = _identifier(value, where)
    if artifact_id not in artifacts:
        raise QualificationError(f"{where} references unknown artifact {artifact_id!r}")
    return artifact_id


def _validate_assembly(value: Any, artifacts: dict[str, Path], completed_at: datetime) -> None:
    assembly = _object(value, "evidence.assembly")
    fields = {"assembler", "work_order", "assembled_at", "inspected_at", "inspector", "components"}
    _exact_keys(assembly, fields, "evidence.assembly")
    for field in ("assembler", "work_order", "inspector"):
        _nonempty(assembly[field], f"evidence.assembly.{field}")
    assembled_at = _timestamp(assembly["assembled_at"], "evidence.assembly.assembled_at")
    inspected_at = _timestamp(assembly["inspected_at"], "evidence.assembly.inspected_at")
    if inspected_at < assembled_at:
        raise QualificationError("assembly inspection predates assembly")
    if inspected_at > completed_at:
        raise QualificationError("assembly inspection is later than qualification completion")
    components = _array(assembly["components"], "evidence.assembly.components")
    expected = {
        "U_FLASH": ("Winbond Electronics", "W25Q128JVSIQ", "exact_mpn"),
        "U_PSRAM_A": ("AP Memory Technology", "APS6404L-3SQR-SN", "standard_non_x"),
        "U_PSRAM_B": ("AP Memory Technology", "APS6404L-3SQR-SN", "standard_non_x"),
    }
    if len(components) != len(expected):
        raise QualificationError("assembly must contain exactly one record for each of three memory references")
    component_fields = {
        "reference", "manufacturer", "mpn", "grade", "quantity", "lot_code", "date_code",
        "top_marking", "marking_inspection", "traceability_artifact_id",
    }
    observed: set[str] = set()
    for index, raw in enumerate(components):
        item = _object(raw, f"evidence.assembly.components[{index}]")
        _exact_keys(item, component_fields, f"evidence.assembly.components[{index}]")
        reference = _nonempty(item["reference"], f"evidence.assembly.components[{index}].reference")
        if reference not in expected or reference in observed:
            raise QualificationError(f"unexpected or duplicate assembly reference: {reference}")
        manufacturer, mpn, grade = expected[reference]
        _expect(item["manufacturer"], manufacturer, f"assembly.{reference}.manufacturer")
        _expect(item["mpn"], mpn, f"assembly.{reference}.mpn")
        _expect(item["grade"], grade, f"assembly.{reference}.grade")
        _expect(item["quantity"], 1, f"assembly.{reference}.quantity")
        for field in ("lot_code", "date_code", "top_marking"):
            _nonempty(item[field], f"assembly.{reference}.{field}")
        _expect(item["marking_inspection"], "pass", f"assembly.{reference}.marking_inspection")
        _artifact_reference(
            item["traceability_artifact_id"], f"assembly.{reference}.traceability_artifact_id", artifacts
        )
        observed.add(reference)
    if observed != set(expected):
        raise QualificationError(f"assembly references differ: {sorted(observed)}")


def _validate_test_result(value: Any, where: str, artifacts: dict[str, Path],
                          built_at: datetime, completed_at: datetime,
                          extra_boolean_fields: tuple[str, ...] = ()) -> None:
    result = _object(value, where)
    fields = {"result", "executed_at", "procedure", "artifact_id", *extra_boolean_fields}
    _exact_keys(result, fields, where)
    _expect(result["result"], "pass", f"{where}.result")
    executed_at = _timestamp(result["executed_at"], f"{where}.executed_at")
    if executed_at < built_at:
        raise QualificationError(f"{where} predates the identified release build")
    if executed_at > completed_at:
        raise QualificationError(f"{where} is later than qualification completion")
    _nonempty(result["procedure"], f"{where}.procedure")
    _artifact_reference(result["artifact_id"], f"{where}.artifact_id", artifacts)
    for field in extra_boolean_fields:
        _expect(result[field], True, f"{where}.{field}")


def _validate_tests(value: Any, artifacts: dict[str, Path], built_at: datetime,
                    completed_at: datetime) -> None:
    tests = _object(value, "evidence.tests")
    _exact_keys(tests, {"vga", "gamepad", "hil", "safe_clock_stop"}, "evidence.tests")
    for category in ("vga", "gamepad"):
        target_results = _object(tests[category], f"evidence.tests.{category}")
        _exact_keys(target_results, {"fpga", "asic"}, f"evidence.tests.{category}")
        for target in ("fpga", "asic"):
            _validate_test_result(
                target_results[target], f"evidence.tests.{category}.{target}", artifacts,
                built_at, completed_at,
            )
    hil = _object(tests["hil"], "evidence.tests.hil")
    _exact_keys(hil, {"fpga", "asic", "outputs_equal", "comparison_artifact_id"}, "evidence.tests.hil")
    for target in ("fpga", "asic"):
        _validate_test_result(
            hil[target], f"evidence.tests.hil.{target}", artifacts, built_at, completed_at
        )
    _expect(hil["outputs_equal"], True, "evidence.tests.hil.outputs_equal")
    _artifact_reference(
        hil["comparison_artifact_id"], "evidence.tests.hil.comparison_artifact_id", artifacts
    )
    safe = _object(tests["safe_clock_stop"], "evidence.tests.safe_clock_stop")
    _exact_keys(safe, {"fpga", "asic"}, "evidence.tests.safe_clock_stop")
    safe_fields = (
        "reset_asserted_before_stop",
        "reset_clock_edge_observed",
        "reset_active_at_selection",
        "selection_clock_edge_before_reset_release",
        "all_chip_selects_high_before_clock_stop",
        "sck_low_after_clock_stop",
        "selector_disabled_before_route_change",
    )
    for target in ("fpga", "asic"):
        _validate_test_result(
            safe[target], f"evidence.tests.safe_clock_stop.{target}", artifacts,
            built_at, completed_at, safe_fields,
        )


def _validate_instrument(value: Any, where: str) -> date:
    instrument = _object(value, where)
    fields = {"manufacturer", "model", "serial", "calibration_due", "bandwidth_mhz", "sample_rate_gsps"}
    _exact_keys(instrument, fields, where)
    for field in ("manufacturer", "model", "serial"):
        _nonempty(instrument[field], f"{where}.{field}")
    due = _calendar_date(instrument["calibration_due"], f"{where}.calibration_due")
    _number(instrument["bandwidth_mhz"], f"{where}.bandwidth_mhz", exclusive_minimum=0)
    _number(instrument["sample_rate_gsps"], f"{where}.sample_rate_gsps", exclusive_minimum=0)
    return due


def _validate_timing(value: Any, artifacts: dict[str, Path], policy: dict[str, Any],
                     release: dict[str, Any], built_at: datetime,
                     completed_at: datetime) -> tuple[int, float]:
    timing = _object(value, "evidence.timing")
    fields = {
        "scope", "probes", "integration_paths", "measurements", "worst_case_measurement_id",
        "worst_case_adjusted_sck_to_miso_ns",
    }
    _exact_keys(timing, fields, "evidence.timing")
    scope_due = _validate_instrument(timing["scope"], "evidence.timing.scope")
    probes = _array(timing["probes"], "evidence.timing.probes")
    if len(probes) != 2:
        raise QualificationError("timing must identify exactly the SCK and MISO probes")
    probe_fields = {"channel", "manufacturer", "model", "serial", "calibration_due"}
    probe_due: dict[str, date] = {}
    for index, raw in enumerate(probes):
        probe = _object(raw, f"evidence.timing.probes[{index}]")
        _exact_keys(probe, probe_fields, f"evidence.timing.probes[{index}]")
        channel = _nonempty(probe["channel"], f"evidence.timing.probes[{index}].channel")
        if channel not in {"sck", "miso"} or channel in probe_due:
            raise QualificationError(f"unexpected or duplicate timing probe channel: {channel}")
        for field in ("manufacturer", "model", "serial"):
            _nonempty(probe[field], f"evidence.timing.probes[{index}].{field}")
        probe_due[channel] = _calendar_date(
            probe["calibration_due"], f"evidence.timing.probes[{index}].calibration_due"
        )
    if set(probe_due) != {"sck", "miso"}:
        raise QualificationError("timing probe channels must be exactly sck and miso")

    integration_paths = _array(timing["integration_paths"], "evidence.timing.integration_paths")
    required_targets = set(policy["required_targets"])
    if len(integration_paths) != len(required_targets):
        raise QualificationError(
            f"timing requires exactly {len(required_targets)} target integration paths"
        )
    integration_fields = {
        "target", "measurement_boundary", "project_sck_to_boundary_max_ns",
        "boundary_to_project_miso_max_ns", "artifact_id",
    }
    integration_by_target: dict[str, tuple[float, float]] = {}
    integration_artifacts: set[str] = set()
    for index, raw in enumerate(integration_paths):
        where = f"evidence.timing.integration_paths[{index}]"
        item = _object(raw, where)
        _exact_keys(item, integration_fields, where)
        target = _nonempty(item["target"], f"{where}.target")
        if target not in required_targets or target in integration_by_target:
            raise QualificationError(f"unexpected or duplicate timing integration target: {target}")
        boundary = _nonempty(item["measurement_boundary"], f"{where}.measurement_boundary")
        if boundary not in {"package_pins", "qspi_pmod_pins"}:
            raise QualificationError(f"unexpected timing measurement boundary: {boundary}")
        outbound_ns = _number(
            item["project_sck_to_boundary_max_ns"],
            f"{where}.project_sck_to_boundary_max_ns", exclusive_minimum=0,
        )
        inbound_ns = _number(
            item["boundary_to_project_miso_max_ns"],
            f"{where}.boundary_to_project_miso_max_ns", exclusive_minimum=0,
        )
        artifact_id = _artifact_reference(
            item["artifact_id"], f"{where}.artifact_id", artifacts
        )
        if artifact_id in integration_artifacts:
            raise QualificationError("each timing integration target requires its own artifact")
        integration_artifacts.add(artifact_id)
        artifact_path = artifacts[artifact_id]
        integration_report = _object(
            _load_json(artifact_path, f"{where} integration report"),
            f"{where} integration report",
        )
        report_fields = {
            "boundary_to_project_miso_max_ns",
            "covered_corners",
            "kind",
            "measurement_boundary",
            "project",
            "project_sck_to_boundary_max_ns",
            "release",
            "schema",
            "target",
        }
        _exact_keys(integration_report, report_fields, f"{where} integration report")
        report_release = _object(
            integration_report["release"], f"{where} integration report.release"
        )
        _exact_keys(report_release, set(release), f"{where} integration report.release")
        corners = _array(
            integration_report["covered_corners"],
            f"{where} integration report.covered_corners",
        )
        if any(not isinstance(corner, str) for corner in corners):
            raise QualificationError(
                f"{where} integration report corners must be strings"
            )
        report_outbound = _number(
            integration_report["project_sck_to_boundary_max_ns"],
            f"{where} integration report.project_sck_to_boundary_max_ns",
            exclusive_minimum=0,
        )
        report_inbound = _number(
            integration_report["boundary_to_project_miso_max_ns"],
            f"{where} integration report.boundary_to_project_miso_max_ns",
            exclusive_minimum=0,
        )
        if any(
            (
                type(integration_report["schema"]) is not int
                or integration_report["schema"] != 1,
                integration_report["kind"] != "qspi-full-chip-integration-timing",
                integration_report["project"] != TOP,
                integration_report["target"] != target,
                integration_report["measurement_boundary"] != boundary,
                report_outbound != outbound_ns,
                report_inbound != inbound_ns,
                report_release != release,
                len(corners) != len(policy["required_corners"]),
                set(corners) != set(policy["required_corners"]),
                artifact_path.read_bytes()
                != (json.dumps(integration_report, indent=2, sort_keys=True) + "\n").encode(),
            )
        ):
            raise QualificationError(
                f"{where} differs from its canonical full-chip integration report"
            )
        integration_by_target[target] = (outbound_ns, inbound_ns)
    if set(integration_by_target) != required_targets:
        raise QualificationError("timing integration paths must cover every target")

    measurements = _array(timing["measurements"], "evidence.timing.measurements")
    required_coverage = {
        (target, memory, corner)
        for target in policy["required_targets"]
        for memory in policy["required_memories"]
        for corner in policy["required_corners"]
    }
    if len(measurements) != len(required_coverage):
        raise QualificationError(
            f"timing requires exactly {len(required_coverage)} target/memory/corner measurements"
        )
    measurement_fields = {
        "id", "target", "memory", "corner", "supply_v", "temperature_c", "captured_at",
        "launch_edge", "sample_edge", "sck_to_miso_valid_ns", "setup_margin_ns",
        "hold_margin_ns", "probe_uncertainty_ns", "artifact_id",
    }
    observed_coverage: set[tuple[str, str, str]] = set()
    adjusted_by_id: dict[str, float] = {}
    latest_capture = built_at
    limit = float(policy["miso_return_limit_ns"])
    for index, raw in enumerate(measurements):
        item = _object(raw, f"evidence.timing.measurements[{index}]")
        where = f"evidence.timing.measurements[{index}]"
        _exact_keys(item, measurement_fields, where)
        measurement_id = _identifier(item["id"], f"{where}.id")
        if measurement_id in adjusted_by_id:
            raise QualificationError(f"duplicate timing measurement id: {measurement_id}")
        target = _nonempty(item["target"], f"{where}.target")
        memory = _nonempty(item["memory"], f"{where}.memory")
        corner = _nonempty(item["corner"], f"{where}.corner")
        coverage = (target, memory, corner)
        if coverage not in required_coverage or coverage in observed_coverage:
            raise QualificationError(f"unexpected or duplicate timing coverage: {coverage}")
        _number(item["supply_v"], f"{where}.supply_v", exclusive_minimum=0)
        _number(item["temperature_c"], f"{where}.temperature_c")
        captured_at = _timestamp(item["captured_at"], f"{where}.captured_at")
        if captured_at < built_at:
            raise QualificationError(f"{where} predates the identified release build")
        if captured_at > completed_at:
            raise QualificationError(f"{where} is later than qualification completion")
        latest_capture = max(latest_capture, captured_at)
        _expect(item["launch_edge"], "falling", f"{where}.launch_edge")
        _expect(item["sample_edge"], "falling", f"{where}.sample_edge")
        return_ns = _number(item["sck_to_miso_valid_ns"], f"{where}.sck_to_miso_valid_ns", minimum=0)
        setup_ns = _number(item["setup_margin_ns"], f"{where}.setup_margin_ns", exclusive_minimum=0)
        hold_ns = _number(item["hold_margin_ns"], f"{where}.hold_margin_ns", exclusive_minimum=0)
        uncertainty_ns = _number(item["probe_uncertainty_ns"], f"{where}.probe_uncertainty_ns", minimum=0)
        outbound_ns, inbound_ns = integration_by_target[target]
        adjusted_return = outbound_ns + return_ns + uncertainty_ns + inbound_ns
        adjusted_setup = setup_ns - uncertainty_ns
        adjusted_hold = hold_ns - uncertainty_ns
        if adjusted_return >= limit:
            raise QualificationError(
                f"{where} adjusted SCK-to-MISO return {adjusted_return:g} ns is not below {limit:g} ns"
            )
        if adjusted_setup <= 0:
            raise QualificationError(f"{where} has no positive setup margin after probe uncertainty")
        if adjusted_hold <= 0:
            raise QualificationError(f"{where} has no positive hold margin after probe uncertainty")
        _artifact_reference(item["artifact_id"], f"{where}.artifact_id", artifacts)
        adjusted_by_id[measurement_id] = adjusted_return
        observed_coverage.add(coverage)
    if observed_coverage != required_coverage:
        missing = sorted(required_coverage - observed_coverage)
        raise QualificationError(f"timing coverage is incomplete: {missing}")
    for name, due in {"scope": scope_due, **probe_due}.items():
        if due < latest_capture.date():
            raise QualificationError(f"{name} calibration expired before the latest scope capture")

    declared_id = _identifier(
        timing["worst_case_measurement_id"], "evidence.timing.worst_case_measurement_id"
    )
    if declared_id not in adjusted_by_id:
        raise QualificationError("declared worst-case timing measurement does not exist")
    declared_value = _number(
        timing["worst_case_adjusted_sck_to_miso_ns"],
        "evidence.timing.worst_case_adjusted_sck_to_miso_ns", minimum=0,
    )
    computed_worst = max(adjusted_by_id.values())
    if not math.isclose(declared_value, computed_worst, rel_tol=0, abs_tol=1e-9):
        raise QualificationError(
            f"declared worst-case return {declared_value:g} ns differs from computed {computed_worst:g} ns"
        )
    if not math.isclose(adjusted_by_id[declared_id], computed_worst, rel_tol=0, abs_tol=1e-9):
        raise QualificationError("declared worst-case measurement is not a computed worst case")
    return len(measurements), computed_worst


def verify_bundle(evidence_path: Path, expected: ExpectedRelease, *, bom_path: Path = DEFAULT_BOM,
                  schema_path: Path = DEFAULT_SCHEMA, as_of: datetime | None = None) -> dict[str, Any]:
    """Verify a complete qualification bundle and return a compact summary."""
    _validate_expected(expected)
    _validate_schema(schema_path)
    policy = _validate_bom(bom_path)
    evidence_path = evidence_path.resolve()
    evidence = _object(_load_json(evidence_path, "qualification evidence"), "evidence")
    root_fields = {
        "$schema", "schema_version", "project", "disposition", "release", "qualification",
        "hardware", "firmware", "assembly", "artifacts", "tests", "timing",
    }
    _exact_keys(evidence, root_fields, "evidence")
    _expect(evidence["$schema"], SCHEMA_REFERENCE, "evidence.$schema")
    _expect(evidence["schema_version"], 2, "evidence.schema_version")
    _expect(evidence["project"], TOP, "evidence.project")
    _expect(evidence["disposition"], "pass", "evidence.disposition")

    release = _object(evidence["release"], "evidence.release")
    release_fields = {
        "top", "clock_hz", "built_at", "source_commit", "source_sha256",
        "bitstream_sha256", "gds_sha256",
    }
    _exact_keys(release, release_fields, "evidence.release")
    _expect(release["top"], TOP, "evidence.release.top")
    _expect(release["clock_hz"], policy["clock_hz"], "evidence.release.clock_hz")
    if not isinstance(release["source_commit"], str) or not COMMIT_RE.fullmatch(release["source_commit"]):
        raise QualificationError("evidence.release.source_commit must be 40 or 64 lowercase hex digits")
    for field in ("source_sha256", "bitstream_sha256", "gds_sha256"):
        _sha256(release[field], f"evidence.release.{field}")
    comparisons = {
        "source_commit": expected.source_commit,
        "source_sha256": expected.source_sha256,
        "bitstream_sha256": expected.bitstream_sha256,
        "gds_sha256": expected.gds_sha256,
    }
    for field, value in comparisons.items():
        _expect(release[field], value, f"evidence.release.{field}")
    built_at = _timestamp(release["built_at"], "evidence.release.built_at")

    qualification = _object(evidence["qualification"], "evidence.qualification")
    qualification_fields = {"operator", "organization", "started_at", "completed_at"}
    _exact_keys(qualification, qualification_fields, "evidence.qualification")
    _nonempty(qualification["operator"], "evidence.qualification.operator")
    _nonempty(qualification["organization"], "evidence.qualification.organization")
    started_at = _timestamp(qualification["started_at"], "evidence.qualification.started_at")
    completed_at = _timestamp(qualification["completed_at"], "evidence.qualification.completed_at")
    if started_at < built_at:
        raise QualificationError("qualification started before the identified release was built")
    if completed_at < started_at:
        raise QualificationError("qualification completion predates its start")
    now = (as_of or datetime.now(timezone.utc)).astimezone(timezone.utc)
    if completed_at > now:
        raise QualificationError("qualification completion is in the future")
    maximum_age = timedelta(days=int(policy["maximum_evidence_age_days"]))
    if now - completed_at > maximum_age:
        raise QualificationError(
            f"qualification evidence is stale: older than {policy['maximum_evidence_age_days']} days"
        )

    _validate_hardware(evidence["hardware"])
    _validate_firmware(evidence["firmware"])
    artifacts = _validate_artifacts(evidence["artifacts"], evidence_path)
    _validate_assembly(evidence["assembly"], artifacts, completed_at)
    _validate_tests(evidence["tests"], artifacts, built_at, completed_at)
    measurement_count, worst_return = _validate_timing(
        evidence["timing"], artifacts, policy, release, built_at, completed_at
    )
    return {
        "status": "pass",
        "project": TOP,
        "source_commit": expected.source_commit,
        "artifacts": len(artifacts),
        "timing_measurements": measurement_count,
        "worst_case_adjusted_sck_to_miso_ns": worst_return,
        "completed_at": qualification["completed_at"],
    }


def _arguments(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--bom", type=Path, default=DEFAULT_BOM)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--expect-source-commit", required=True)
    parser.add_argument("--expect-source-sha256", required=True)
    parser.add_argument("--expect-bitstream-sha256", required=True)
    parser.add_argument("--expect-gds-sha256", required=True)
    parser.add_argument("--as-of", help="ISO-8601 verification timestamp; defaults to current UTC")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _arguments(argv)
    try:
        as_of = _timestamp(args.as_of, "--as-of") if args.as_of else None
        summary = verify_bundle(
            args.evidence,
            ExpectedRelease(
                source_commit=args.expect_source_commit,
                source_sha256=args.expect_source_sha256,
                bitstream_sha256=args.expect_bitstream_sha256,
                gds_sha256=args.expect_gds_sha256,
            ),
            bom_path=args.bom,
            schema_path=args.schema,
            as_of=as_of,
        )
    except (QualificationError, OSError) as exc:
        print(f"board qualification FAILED: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

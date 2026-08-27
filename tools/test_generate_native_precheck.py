#!/usr/bin/env python3
"""Focused fail-closed tests for native-precheck diagnostic evidence."""

from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from tools.generate import (
    Command,
    EXPECTED_MAGIC_CALMA_WARNING,
    GenerateError,
    audit_native_precheck_diagnostics,
)


TOP = "tt_um_native_precheck_proof"


def exact_stdout() -> str:
    return "\n".join(
        (
            "",
            "Magic 8.3 revision 568 - Compiled on Sun Oct 26 09:32:50 UTC 2025.",
            "Starting magic under Tcl interpreter",
            "Using the terminal as the console.",
            "Using NULL graphics device.",
            "Processing system .magicrc file",
            "Switching to WIRING tool.",
            "Switching to NETLIST tool.",
            "Switching to PICK tool.",
            "Switching to BOX tool.",
            "Sourcing design .magicrc for technology sky130A ...",
            "2 Magic internal units = 1 Lambda",
            "Input style sky130(): scaleFactor=2, multiplier=2",
            "The following types are not handled by extraction and will be treated as non-electrical types:",
            "    ubm ",
            "Scaled tech values by 2 / 1 to match internal grid scaling",
            "Loading sky130A Device Generator Menu ...",
            'Loading "magic_drc.tcl" from command line.',
            EXPECTED_MAGIC_CALMA_WARNING,
            "Library written using GDS-II Release 3.0",
            f"Library name: {TOP}",
            "Precheck passed",
            "",
        )
    )


class NativePrecheckDiagnosticTests(unittest.TestCase):
    def audit(self, stdout: str, stderr: str = "INFO: clean\n") -> dict[str, object]:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary).resolve()
            report = audit_native_precheck_diagnostics(
                Command(0, stdout, stderr), output, TOP
            )
            self.assertEqual((output / "stdout.log").read_text(), stdout)
            self.assertEqual((output / "stderr.log").read_text(), stderr)
            return copy.deepcopy(report)

    def test_exact_output_is_archived_and_accepted(self) -> None:
        report = self.audit(exact_stdout())
        self.assertEqual(
            set(report),
            {
                "diagnostics",
                "schema",
                "status",
                "stderr",
                "stdout",
                "unexpected_count",
            },
        )
        self.assertEqual(report["schema"], 1)
        self.assertEqual(report["status"], "accepted-exact")
        self.assertEqual(report["unexpected_count"], 0)
        diagnostics = report["diagnostics"]
        self.assertIsInstance(diagnostics, list)
        self.assertEqual([record["line"] for record in diagnostics], [19])
        self.assertEqual([record["stream"] for record in diagnostics], ["stdout"])
        for stream in ("stdout", "stderr"):
            self.assertEqual(set(report[stream]), {"artifact", "bytes", "sha256"})
            self.assertRegex(str(report[stream]["sha256"]), r"^[0-9a-f]{64}$")

    def test_mutated_expected_diagnostics_fail_closed(self) -> None:
        cases: dict[str, tuple[str, str]] = {}
        original = exact_stdout()
        cases["missing"] = (
            original.replace(EXPECTED_MAGIC_CALMA_WARNING + "\n", "", 1),
            "INFO: clean\n",
        )
        cases["duplicate"] = (
            original + EXPECTED_MAGIC_CALMA_WARNING + "\n",
            "INFO: clean\n",
        )
        cases["wrong context"] = (
            original.replace(
                'Loading "magic_drc.tcl" from command line.',
                'Loading "changed.tcl" from command line.',
            ),
            "INFO: clean\n",
        )
        cases["shifted line"] = ("extra preamble\n" + original, "INFO: clean\n")
        cases["wrong stream"] = (
            original.replace(EXPECTED_MAGIC_CALMA_WARNING + "\n", "", 1),
            "INFO: clean\n" + EXPECTED_MAGIC_CALMA_WARNING + "\n",
        )
        cases["extra stdout warning"] = (
            original + "Warning: injected failure\n",
            "INFO: clean\n",
        )
        cases["uncapped rlimit warning"] = (
            original
            + "WARNING: RLIMIT_NOFILE is above 1024 and Tcl_Version<9 this may cause "
            "runtime issues [rlim_cur=1048576]\n",
            "INFO: clean\n",
        )
        cases["extra stderr error"] = (
            original,
            "INFO: clean\nsynthetic prefix: Error: injected failure\n",
        )
        for label, (stdout, stderr) in cases.items():
            with self.subTest(label=label):
                with self.assertRaises(GenerateError):
                    self.audit(stdout, stderr)

    def test_noncanonical_control_characters_fail_closed(self) -> None:
        for character in ("\r", "\x00", "\x1b"):
            with self.subTest(character=repr(character)):
                with self.assertRaisesRegex(GenerateError, "control characters"):
                    self.audit(exact_stdout() + character)


if __name__ == "__main__":
    unittest.main()

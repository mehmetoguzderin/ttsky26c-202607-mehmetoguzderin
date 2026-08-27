#!/usr/bin/env python3
"""Regression checks for the generated differential-simulation harness."""

from __future__ import annotations

import unittest

from tools import generate


class SimulationTbTests(unittest.TestCase):
    def test_random_inputs_settle_before_the_clock_edge(self) -> None:
        testbench = generate.simulation_tb("proof_top")
        expected = (
            "ui_in=lfsr[7:0]; uio_in=lfsr[15:8]; ena=(i%17)!=0;\n"
            "      rst_n=(i>3)&&((i%257)!=0); #1; clk=~clk; #1; emit;"
        )
        self.assertIn(expected, testbench)
        self.assertNotIn("rst_n=(i>3)&&((i%257)!=0); clk=~clk", testbench)
        self.assertEqual(testbench.count("#1; clk=~clk; #1; emit;"), 1)


if __name__ == "__main__":
    unittest.main()

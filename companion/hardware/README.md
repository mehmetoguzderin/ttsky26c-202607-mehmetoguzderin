# Shared-Pmod target selector

The browser can coordinate two demo boards, but software cannot make two electrically connected output drivers safe. Put a real, break-before-make selector between the three Pmods and the ASIC/FPGA project ports.

For pretapeout FPGA-only bring-up, direct Pmod wiring is valid when the ASIC board and every other possible driver are physically absent. Select the companion's FPGA route and treat its manual confirmation as an operator statement about that wiring. A selector becomes mandatory before two boards share any output/bidirectional signal or programming path; the table below permits a read-only Gamepad fanout only with programming IO4 isolated. Software route state alone is never electrical isolation. In a direct-only setup, a logical route-none or **SAFE requested** indication is not a physical de-route. After a verified board SAFE, either isolate the Pmod signal path while keeping USB powered and then complete the in-app route-none/disconnect, or power down the whole assembly and record the expected serial loss without claiming a later clean in-app de-route.

## Required behavior

| Route | Signals | Switching requirement |
|---|---|---|
| Tiny VGA | `uo_out[7:0]` | Eight-channel 2:1 mux or bus switch. Never wire both output buses together. |
| QSPI Flash/PSRAM | `uio[7:0]` | Bidirectional, low-capacitance 2:1 switch suitable for SPI clocks and three chip-selects. |
| Gamepad | `ui_in[7:0]` | A mux is simplest; a correctly designed one-to-two input fanout is also possible because the Pmod is read-only during normal use. Programming still needs isolated PMOD IO4. |

The selector must have a global `/OE` or equivalent disconnect state. Fit a pull-up so every reset, unpowered controller, and floating input defaults to **both paths disabled**. Do not join the USB-board 3.3 V rails; power each Pmod from exactly one defined source and share ground only as required by the selected interface.

Populate the QSPI Pmod with exactly one **W25Q128JVSIQ** flash and two **APS6404L-3SQR-SN** standard-grade, non-X PSRAMs. The extended/X-grade PSRAM's shorter maximum chip-select-low time is incompatible with this design.

A safe transition to an active path is: assert both project resets, pulse each project clock once, stop both clocks, put both RP controllers in SAFE mode, deassert selector `/OE`, wait, change select, wait, and assert `/OE`. The companion leaves the selected board in SAFE until **Project Enable** explicitly reasserts reset, provides a project clock edge, and only then releases reset. Selection with reset inactive is unsupported. A de-selection or emergency SAFE request deasserts `/OE` before board cleanup and remains available while a pin lease is held, so a failing session cannot keep the old route connected.

## Optional serial selector controller

`selector/main.py` runs on a dedicated MicroPython RP2040/RP2350 board:

- GPIO 0: target select (`0` ASIC, `1` FPGA)
- GPIO 1: active-low selector enable
- 115200 baud USB serial commands: `SAFE <token>`, `ASIC <token>`, `FPGA <token>`, `STATUS <token>`; replies echo the decimal token so stale reports cannot acknowledge a later route command. A plain `SAFE` remains available as a manual emergency-disable command; uncorrelated commands can never enable a path.

Copy the file as `main.py` to that controller. Wire GPIO 1 only to the selector's global disable input, not to a project reset. The browser's **Selector serial** button then makes routing deterministic; without it, the browser pauses for manual-switch confirmation. Browser/CDP automation must not accept that dialog until a human or independent fixture has established the physical SAFE/target state—accepting a dialog cannot move or verify a switch.

Review voltage, bandwidth, direction, power-off leakage, and absolute-maximum ratings for the actual mux or bus-switch parts before assembly. This repository intentionally supplies the control contract rather than a board-specific schematic.

The exact machine-readable memory BOM and the post-silicon dual-target
release-evidence format are defined in `bom.json` and `QUALIFICATION.md`. No
board is qualified merely by following this wiring note; the final release
requires a verifier-clean bundle tied to the exact source, bitstream, GDS,
hardware serials, and measured timing. Pretapeout FPGA-only evidence is useful
but cannot satisfy or impersonate that later FPGA+ASIC contract.

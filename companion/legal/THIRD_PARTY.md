# Third-party provenance

This file records the upstream snapshots reviewed while implementing the self-contained companion. None of these repositories is contacted at runtime.

| Upstream | Reviewed commit | Use here | License noted upstream |
|---|---|---|---|
| `TinyTapeout/tt-commander-app` | `ecdcaa9` | Behavioral reference for project, clock, I/O, terminal, and board-control coverage; no source copied. | Apache-2.0 in repository license metadata reviewed |
| `TinyTapeout/tt-support-tools` | `ff75e34` | `/bitstreams/<project>.bin`, `config.ini`, default project, clock, and reset semantics; no source copied. | Apache-2.0 |
| `TinyTapeout/tt-micropython-firmware` | `747417f` | `DemoBoard`, `RPMode.SAFE`, filesystem, project-control, and HIL API contract; no source copied. | LGPL-2.1 |
| `TinyTapeout/tinytapeout-flasher` | `4ce4e0c` | QSPI browser workflow reference; this repository contains a new compact board-side implementation. | Apache-2.0 in repository license metadata reviewed |
| `psychogenic/gamepad-update` | `ec95f8f` | Gamepad programming procedure and PMOD IO4 jumper workflow. | GPL-3.0 |
| `psychogenic/gamepad-pmod` | `9b1408b` | Protocol, default TT pins, and PIO reader adapted in `device/gamepad_reader.py`. | GPL-3.0 |
| `psychogenic/pico_ch32v003_prog` | `df9b2fb429f879ec89247e714ef0fc484f3d07f3` | Single-wire PIO and CH32V003 programming algorithm adapted and compacted in `device/gamepad_program.py`. | GPL-3.0 |
| `mole99/qspi-pmod` | reviewed 2026-08-06 | Flash/PSRAM chip-select and SPI pin mapping; no source copied. | Apache-2.0 |

The two gamepad payload files carry `SPDX-License-Identifier: GPL-3.0-only` and are distributed with the GPL text. Apache-licensed companion files carry `SPDX-License-Identifier: Apache-2.0`. This provenance record is not a legal opinion; downstream distributors should verify upstream notices and their own obligations.

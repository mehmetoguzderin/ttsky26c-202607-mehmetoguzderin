![](../../actions/workflows/docs.yaml/badge.svg) ![](../../actions/workflows/generate.yaml/badge.svg) ![](../../actions/workflows/gds.yaml/badge.svg) ![](../../actions/workflows/official-gds.yaml/badge.svg) ![](../../actions/workflows/fpga.yaml/badge.svg)

# Tiny Tapeout generated Verilog template CIRCT

Edit the authored `.v` files under `src/`, excluding `src/generated.v`. The generator emits one committed, strict-Verilog artifact whose `tt_um_*` top is consumed unchanged by both Tiny Tapeout ASIC and FPGA flows.

## Repository invariants

- ASIC evidence must come from the pinned `ttsky26c` TinyTapeout actions and support tools, unmodified LibreLane 3.0.5 image, and untouched pinned sky130A/open_pdks revision. Project tooling may orchestrate, hash, audit, and archive those outputs; it must not add PDK/LEF/model/setup overlays, rewrite an upstream view or diagnostic, inject a flow plugin or step, or substitute another EDA tool. Reviewed design constraints and the existing `EXTRA_EXCLUDED_CELLS` stock-cell exclusion in `src/` are project inputs, not PDK overlays.
- Do not add or override `PDK`, `PDK_ROOT`, stock PDK/view/model/setup keys, or physical/model extensions such as `EXTRA_GDS`, `EXTRA_LEFS`, `EXTRA_LIBS`, `EXTRA_SITES`, `EXTRA_SPEFS`, `EXTRA_CDLS`, `EXTRA_SPICE_MODELS`, `EXTRA_VERILOG_MODELS`, `MACROS`, any `PAD_*` view/model key, or `SPICE_MODELS` through project-controlled flow input. The pinned tooling may set its own cache paths internally.
- The Tiny Tapeout allocation is the discrete, exact `1x1` minimum. “Below the limit” means the design fits that allocation and measured non-filler active utilization is strictly below 90%; it does not mean inventing a fractional allocation.
- Agent/assistant plugins and app connectors are not part of the evidence chain. Only outputs from documented repository commands, pinned Actions, and identified hardware are authoritative; no browser extension, runtime CDN, or unreviewed remote service is required.
- Keep pushes and Actions scoped to this private repository and its `origin`; do not force-push, rewrite history, delete failed runs, or hide superseded evidence. Synthetic fixtures, badges, and a passing default branch are never substitutes for exact-commit artifacts.

## Integrated demo

Run at exactly **25,175,000 Hz** with the Gamepad Pmod on `ui`, Tiny VGA on `uo`, and QSPI Memory Pmod on `uio`. The pinned QSPI BOM is one **W25Q128JVSIQ** flash and two **APS6404L-3SQR-SN** standard-grade, non-X PSRAMs; do not substitute an extended/X-grade PSRAM. The output is standard 640×480/59.94 Hz timing. Its invariant corner pixels are white `(0,0)`, cyan `(639,0)`, magenta `(0,479)`, and black `(639,479)`; a flash-colored XOR wave, movable object, and six hardware-status blocks are drawn inside the border.

The browser Companion (`./companion.sh serve`) opens on a fully local Preview / preflight tab for exploring the intended scene, memory faults, packets, timeouts, warm reinitialization, and virtual or explicitly assigned physical gamepads before deployment. Behavioral reference model only. It does not execute Verilog and is not synthesis, timing, bitstream, electrical, board, or silicon evidence. VGA Playground remains an optional independent RTL-oriented cross-check; it is not integrated or linked from the Companion.

Program `companion/src/demo-config.bin` at flash address `0x000000`. The RTL reads `TTD1` plus the 6-bit color twice and otherwise uses a built-in color. A checked 20-bit scene record is tried in PSRAM B, then A, or replaced by defaults; every accepted/default scene is mirrored A-then-B and read back. All SPI transactions are fixed length, so absent, erased, corrupt, inconsistent, or stuck memories cannot block VGA or controller reception. PSRAM is volatile.

Reset is captured synchronously: hold `rst_n` low across at least one rising clock edge; its two-stage release then keeps the state machine reset for two clean clocks after deassertion, with CS# high, SCK low, and MISO left as an input. `ena=0` immediately zeros VGA and tri-states every project QSPI pin; the qualified Pmod/selector must hold all CS# lines high while disconnected. Every supported selection path must raise `ena` only while `rst_n=0`, provide a project clock edge, and only then release reset; the companion enforces and the qualification evidence records that hard contract. Arbitrary slow clocks and manual stepping remain unsafe because they can leave PSRAM chip select asserted beyond its maximum time; the companion accepts only the exact 25.175 MHz project clock and always completes its full SAFE reset-edge-stop sequence before stopping it.

| Button | Gamepad 1: object | Gamepad 2: wave |
|---|---|---|
| UP / DOWN | Move vertically | Phase − / + |
| LEFT / RIGHT | Move horizontally | Reverse / forward |
| A / B | Size + / − | Speed + / − |
| L / R | Flash / inverse color | Color / orientation |
| X | Solid / patterned | Thin / thick |
| Y | Center | Zero phase |
| START | Filled / outline | Pause / resume |
| SELECT | Reset object | Reset wave |

Actions occur once per received report. Twelve-bit one-controller and 24-bit two-controller reports are accepted; all-ones means absent, malformed reports are discarded, and stale presence times out. Press SELECT on both controllers in one report to re-read flash and recover/reinitialize both PSRAM copies. Before issuing the flash `66h/99h` warm reset, the RTL reads SR1/SR2 and rejects the operation whenever BUSY or SUS is set.

`info.yaml` requests the exact `1x1` Tiny Tapeout allocation and `src/config.json` targets the 90% maximum placement density. The separate completed-run gate rejects non-filler pre-fill standard-cell plus macro utilization at or above 90%. `src/pnr.sdc` and `src/signoff.sdc` are reviewed source constraints, not generated artifacts; they cap clock-to-SCK project-output delay at 7.9444 ns, reserve 60 ns for the external project-output-to-project-input return, and constrain the composed 67.9444 ns MISO path to two main clocks. Board-level scope evidence must name its package/Pmod probe boundary and add independently hash-bound worst-case bounds for both unprobed full-chip interconnect legs before comparing the composed return with 60 ns. `build` requires the selected artifact to use strictly fewer than 792 synthesized `SB_LUT4` cells (15% of the 5280-cell device) and strictly fewer than 1056 reported `ICESTORM_LC` logic cells (20%), with consistent observed counts. The runtime/project clock remains exactly 25.175 MHz, while native iCE40 place-and-route must prove at least 27.6925 MHz for a 10% compile-time guardband; that guardband is P&R evidence only and must not be used as the hardware clock. `gds` runs the pinned sky130 LibreLane flow with 80 modeled power-grid source points per supply net.

For direct VGA, power the Eyoyo B09JSDRBWQ separately, select VGA, and connect Tiny VGA directly. For capture, connect Tiny VGA → powered SANWA VGA-CVHD7 → ORIGINAL BASIC BIC-HDMIP10BK → ELECOM AD-HDMICAPBK → MacBook Pro USB-C. This is the correct signal direction, but SANWA does not support capture-device use and ELECOM does not guarantee every source/environment, so that exact chain still requires a physical test. The Gamepad Pmod requires the **SNES-plug** Hyperkin Scout M07296 family; USB or Bluetooth Scout models are not electrically compatible with its controller socket.

## Validation stages and terminology

Use a scoped result instead of an unqualified “GO”:

| Stage | Evidence available at that stage | What it does not prove |
|---|---|---|
| FPGA implementation pass | Exact-commit deterministic bitstream, synthesis, fit/resource limits, place-and-route timing, and AMD64/ARM64 reproducibility | That the bitstream was loaded on a board or that external I/O works |
| FPGA board/interface validated | Post-reset readback of the exact bitstream, accepted 25,175,000 Hz configuration, and observed tests for every interface named in the claim | Unmeasured interfaces, physical clock metrology, ASIC behavior/timing, or another board/environment |
| ASIC pretapeout GO | Exact-commit logical proof, native and independent official GDS, extracted nine-corner STA against reviewed external-I/O budgets, DRC/LVS/antenna/XOR/IR checks, official precheck and gate-level test, reproducibility, identity, and hard-limit evidence | Measured ASIC pad/package/Pmod return timing or silicon behavior; an ASIC board does not exist yet and is not a pretapeout requirement |
| ASIC post-silicon qualified | Tests and measurements on fabricated, packaged ASIC hardware | Other lots, assemblies, or conditions not covered by the evidence |
| Dual-target release qualified | The complete verifier-clean FPGA+ASIC assembly bundle in `companion/hardware/QUALIFICATION.md` | Manufacturing acceptance beyond the recorded hardware and validity period |

FPGA capture made from an ignored `build/` tree or temporary directory is useful engineering evidence, but it is not durable release evidence unless it is archived with its hashes and exact identity. The manual `release` workflow implements the final dual-target/post-silicon stage and is intentionally impossible to complete honestly before ASIC silicon exists. No current workflow produces `board_qualification_evidence`; after silicon, an authorized exact-commit producer must verify and upload exactly one such artifact before `release` can succeed.

## Generate

Use the native devcontainer so local and CI tools match:

```bash
devcontainer up --workspace-folder .
devcontainer exec --workspace-folder . python3 tools/generate.py format
devcontainer exec --workspace-folder . python3 tools/generate.py build
devcontainer exec --workspace-folder . python3 tools/generate.py check
devcontainer exec --workspace-folder . python3 tools/generate.py gds
```

`build` first runs the design-specific two-frame RTL/memory/controller test, then imports the production top through CIRCT and evaluates both a direct round-trip and a deterministic structurally shared form. Every candidate must pass Yosys equivalence and post-route sky130 setup/hold and area-power-delay measurement. Stock LibreLane resizer steps optimize at the slow `nom_ss_100C_1v60` corner with stock buffers of at least 4x drive; independent post-route STA still gates all nine configured corners. The lowest-APD timing-clean implementation below the actual-utilization limit is selected, including the authored baseline when a transformed representation regresses it; the selected result must also pass EQY equivalence and differential negative-control simulation. Native iCE40 place-and-route independently guards that selected artifact for fit and clock timing. The command clears the git-ignored `build/generated/` work tree before post-route scoring and fetching its PDK, so every invocation needs network access.

`gds` runs the pinned TinyTapeout support tools and unmodified LibreLane 3.0.5 image against the untouched sky130A PDK selected by LibreLane. No project plugin, substituted step, PDK overlay, rewritten PDK view, or project-selected PDK/model/setup input is loaded. The source and release validators require the exact 934-file resolved stock-PDK inventory, and independently hash archived copies of the five technology/cell LEFs that this repository previously replaced. The diagnostic audit preserves the exact known upstream messages instead of editing their source files, and rejects any new diagnostic. The flow gates every reported corner for setup, hold, slew, capacitance, fanout, and power-grid violations; requires clean routing, Magic and KLayout DRC, LVS, antenna, and KLayout XOR metrics; and checks measured pre-fill instance/core utilization from the completed 1x1 run. The pinned official TinyTapeout precheck and gate-level action independently validate the resulting submission. The PDK cache under `build/gds/pdk/` is git-ignored, so the first local run needs network access.

Release evidence binds the final GDS, stock logical and powered netlists, GDS-extracted SPICE, standard Netgen LVS report, and exact LibreLane metrics to one source revision. The generation-stage EQY proof binds committed `src/generated.v` to the authored RTL, and a deliberately mutated RTL negative control must fail. Stock LVS and the official TinyTapeout gate-level simulation independently validate the untouched hardened views. All nine raw LibreLane SDF files are preserved byte-for-byte and must retain exactly 3,373 `INTERCONNECT`, 3,350 `IOPATH`, and 129 `TIMINGCHECK` groups per corner; the unmodified nine-corner OpenSTA reports remain the timing authority because the pinned Icarus simulator does not implement every stock SDF timing-check form. No PDK model or SDF is rewritten to conceal that limitation. A compact physical-signoff tree preserves the exact final metrics, nine-corner STA, CTS, routing, wire-length, IR-drop, antenna, DRC, XOR, and manufacturability reports for the release packager to cross-bind and revalidate.

The output is deterministic UTF-8/LF with no timestamps, host paths, or random identifiers. Its intentionally minimal header marks it generated; the build's JSON report records the recipe, candidate metrics, architecture, and tool versions. The generator also enforces converged Verible formatting and repository text hygiene.

## Browser companion

The self-contained Web Serial control plane lives under `companion/`, but every command runs from the repository root:

```bash
./companion.sh test
./companion.sh build
./companion.sh serve
```

It provides independent ASIC and FPGA sessions, safe physical-target routing, project/I/O control, FPGA bitstream management, QSPI Flash tools, Gamepad Pmod update and live test, backup/restore, HIL comparison, and a leased terminal. Direct PSRAM access fails closed until a hardware-timed driver is scope-validated. Shared Pmods require the break-before-make mux or bus-switch arrangement documented in `companion/hardware/README.md`. Pretapeout FPGA deployment/readback/capture is described in `companion/README.md`; the stricter 18-point ASIC/FPGA × memory × corner contract in `companion/hardware/QUALIFICATION.md` is the later post-silicon dual-target release gate. The companion runtime uses no browser plugin, package installation, or CDN.

## CI order

The official documentation action validates `info.yaml` and `docs/info.md` and publishes the datasheet PDF. Source, tests, generator, metadata, toolchain, or workflow changes run the same pinned Dockerfile natively on AMD64 and ARM64. Each job compares its result with committed `src/generated.v`, and a final job compares both the generated Verilog and strict FPGA bitstream byte for byte. Generation-stage formal proof, stock GDS hardening, submission packaging, physical signoff, and supplemental precheck evidence run in the AMD64 validation job. After `generate` succeeds, `gds` validates the native artifact, runs the pinned official precheck and gate-level test, and enables the viewer only after every dependency passes. A separate workflow publishes the already validated native FPGA bitstream. Regenerate and commit `src/generated.v` before pushing.

The independent `official-gds` workflow checks out the same source commit and invokes the pinned root Tiny Tapeout GDS action for a fresh build, then runs that action's official precheck and gate-level test. It does not consume or bless the native relay. The release gate therefore has two independently produced submissions to compare rather than two checks over one GDS.

| Workflow | Trigger and role |
|---|---|
| `docs` | Every push or manual dispatch; validates metadata/docs and publishes the datasheet |
| `generate` | Relevant push or manual dispatch; native AMD64/ARM64 generation, proof, FPGA/GDS production, and cross-architecture reproducibility |
| `official-gds` | Every push or manual dispatch; independent pinned Tiny Tapeout GDS, precheck, and gate-level test |
| `gds`, `fpga` | Default-branch `workflow_run` consumers of a completed `generate`; the first step rejects a non-successful parent |
| `release` | Manual post-silicon/final assembly only; consumes exact run IDs, hashes, and board evidence |

### Audit Actions with `gh`

Run from this checkout so `gh` resolves `origin`; scripts may capture the resolved private repository once and pass `-R` to every command:

```sh
gh auth status
repo="$(gh repo view --json nameWithOwner --jq .nameWithOwner)"
sha="$(git rev-parse HEAD)"
gh run list -R "$repo" --commit "$sha" --limit 100 \
  --json databaseId,workflowName,event,headSha,status,conclusion,createdAt,url

gh run view RUN_ID -R "$repo" \
  --json databaseId,workflowName,event,headSha,status,conclusion,jobs,url
gh run watch RUN_ID -R "$repo" --compact --exit-status
gh run view RUN_ID -R "$repo" --log-failed
```

To test the manually dispatchable workflows, first push the named ref to this repository's `origin`:

```sh
branch="$(git branch --show-current)"
gh workflow run docs.yaml -R "$repo" --ref "$branch"
gh workflow run generate.yaml -R "$repo" --ref "$branch"
gh workflow run official-gds.yaml -R "$repo" --ref "$branch"
gh run list -R "$repo" --branch "$branch" --event workflow_dispatch --limit 20 \
  --json databaseId,workflowName,headSha,status,conclusion,url
```

Do not use only the newest repository run. A commit launches several workflows, and `workflow_run` consumers can be listed against default-branch HEAD even when an older child consumed a cancelled or superseded `generate`. For `gds` and `fpga`, require a successful child with every required job successful and correlate its full log to the chosen parent run ID:

```sh
gh run view CHILD_RUN_ID -R "$repo" --log | \
  rg "run-id: GENERATE_RUN_ID|SOURCE_WORKFLOW_URL:.*/GENERATE_RUN_ID|workflow_url.*GENERATE_RUN_ID"
```

`gds` and `fpga` have no manual trigger: a successful default-branch `generate` starts them, while feature-branch child jobs skip. Run the fast checks in the devcontainer before pushing:

```sh
devcontainer exec --workspace-folder . ./companion.sh test
devcontainer exec --workspace-folder . python3 -m unittest discover -s tools -p 'test_*.py'
devcontainer exec --workspace-folder . python3 tools/generate.py format --check
devcontainer exec --workspace-folder . python3 tools/generate.py check
```

`act`, architecture emulation, a different container/tool binary, or local output is not equivalent to hosted upstream Actions. Local commands catch failures earlier: companion/unit tests have no P&R or hardware; `tools/generate.py build` is one native implementation; and `tools/generate.py gds` is native stock-flow signoff but not the independent hosted `official-gds` or GitHub provenance. The local devcontainer covers only its native architecture; hosted CI proves AMD64↔ARM64 byte reproducibility and exact upstream Actions. Changes to `README.md`, `docs/**`, and `companion/**` are included in the workflow path filters and therefore receive the same exact-commit validation.

The manual `release` workflow is a fail-closed post-silicon dual-target assembler, not the ASIC pretapeout decision. Its operator must supply one exact 40-hex commit, the exact successful `docs`, `generate`, `gds`, `fpga`, and `official-gds` run IDs for that commit, a successful exact-commit run containing real `board_qualification_evidence`, a fixed qualification time, and independently recorded source, design, GDS, FPGA, and PDF hashes. It resolves immutable artifact IDs and rejects missing, duplicated, expired, ambiguous, or wrong-commit evidence. The native GDS must match its independently recorded raw hash; comparison with the official root-action GDS ignores only the second 12-byte timestamp tuple in correctly framed length-28 INT2 `BGNLIB` and `BGNSTR` records within a balanced library envelope, while every other GDS byte and the complete OASIS layout must match. The generated designs must also be byte-identical. The packager revalidates the stock PDK identity, canonical reports, physical signoff, and board evidence. Its canonical manifest exposes the exact `1x1`, placement-density ≤90%, active-utilization <90%, and independently recounted LUT4 <792 observations and comparison semantics as a dedicated `hard_limits` object. It then emits a deterministic `tar.gz`, canonical manifest and workflow-gate record, and checksums. A separate least-privilege job creates GitHub artifact provenance attestations for those exact uploaded release subjects. Hashes and attestations establish artifact identity and workflow provenance; they do not establish physical qualification or maintainer approval.

This repository currently consumes `board_qualification_evidence`; it does not yet define the authorized exact-commit workflow that must produce that artifact after silicon exists.

No architecture emulation is used. AMD64 consumes the pinned CIRCT release binary. Since that release has no Linux ARM64 binary, ARM64 builds the same pinned source natively; Docker and Actions caches make later builds incremental, while the final dev image excludes the CIRCT source and intermediate build payloads.

## Claiming a result

- Record an **ASIC pretapeout GO** only from one exact commit whose authored/generated logic, native and official physical builds, all signoff reports, hard limits, precheck, gate-level test, and exact source/run/artifact identity are complete and clean under the upstream-only invariant. No ASIC board evidence is possible or required pretapeout.
- Record a scoped claim such as **FPGA VGA path validated** only for the exact bitstream that was installed and independently read back, with the requested clock and claimed physical interfaces actually observed. Reserve the broader **FPGA board validated** claim for runs that exercise every intended board interface. A capture-card pass proves the tested VGA path, not QSPI, gamepads, ASIC timing, or another assembly.
- Record **post-silicon qualified** only after the complete real-ASIC/FPGA evidence bundle passes `tools/verify_board_qualification.py` and the manual release assembly. Never fabricate placeholder ASIC records or weaken that later contract to make it pass early.

Workflow badges, synthetic fixtures, and missing manual `release` runs do not decide pretapeout readiness. Inspect the exact candidate's artifacts and state the lifecycle scope of every conclusion.

## Project setup

1. Update `info.yaml`, keeping `source_files` equal to `generated.v`.
2. Edit `src/project.v` or add authored `.v` files under `src/`.
3. Regenerate `src/generated.v` in the devcontainer, commit it, and push; CI validates that it is reproducible and starts FPGA and GDS.
4. Audit the exact-commit logical, native/official physical, and FPGA implementation artifacts before recording an ASIC pretapeout or FPGA implementation result.
5. When an FPGA board is connected, deploy/read back the exact bitstream and capture the claimed interfaces using `companion/README.md`.
6. After ASIC silicon exists, complete the dual-target qualification and manually dispatch `release` with the exact commit, run IDs, qualification time, and independently recorded hashes.

## Resources

- [Tiny Tapeout FAQ](https://tinytapeout.com/faq/)
- [Digital design lessons](https://tinytapeout.com/digital_design/)
- [Local hardening guide](https://www.tinytapeout.com/guides/local-hardening/)
- [Board qualification contract](companion/hardware/QUALIFICATION.md)

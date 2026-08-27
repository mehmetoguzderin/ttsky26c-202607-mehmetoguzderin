# Board qualification evidence

This directory defines the evidence required to qualify the exact FPGA/ASIC,
selector, and Pmod assembly. It contains no completed hardware evidence and
makes no qualification claim. The schema deliberately accepts only a complete
`pass` bundle; partial work must remain outside the release bundle until every
gate is satisfied.

## Lifecycle scope

This is the complete post-silicon dual-target release contract. It is
intentionally impossible to complete during pretapeout because fabricated ASIC
hardware does not yet exist. Never add placeholder ASIC identities or
measurements, and never present an FPGA-only capture as a verifier-clean bundle.
Retain pretapeout FPGA deployment/readback and interface captures separately;
decide ASIC pretapeout GO from exact-commit logical, extracted physical, and
official TinyTapeout flow evidence.

`bom.json` is normative. Populate exactly one `W25Q128JVSIQ` and two
`APS6404L-3SQR-SN` standard-grade, non-X PSRAMs. Substitutions and approved
alternates are empty. A functional memory test cannot establish the PSRAM
speed grade, so retain purchase/lot traceability and readable top-marking
photographs for all three devices.

## Evidence bundle

Create one `qualification.json` beside an `artifacts/` directory and validate it
against `qualification.schema.json`. Record:

- the exact source commit/source digest, FPGA bitstream digest, final GDS
  digest, build time, top, and 25,175,000 Hz clock;
- revisions and serials for both boards, the break-before-make selector, and
  all three Pmods;
- version and SHA-256 identity for demoboard, selector, and gamepad firmware;
- operator, organization, timestamps, assembly work order, component lot/date
  codes, observed markings, and traceability artifacts;
- passing VGA, dual-gamepad, ASIC/FPGA HIL-equivalence, and SAFE/clock-stop
  results for both targets;
- scope identity/calibration, SCK and MISO probe identity/calibration, and all
  required target × memory × voltage/temperature-corner captures;
- for each target, the named probe boundary and hash-bound full-chip timing
  evidence for both project-to-boundary interconnect legs.

Every referenced artifact path is relative to `qualification.json`, must stay
inside the bundle, and is checked byte-for-byte against its SHA-256. Store raw
scope CSV/data as well as rendered screenshots; a screenshot alone is not
machine-verifiable evidence.

## Timing gate

At one named package-pin or QSPI-Pmod-pin boundary, measure from the
memory-launching falling SCK edge to stable MISO and measure MISO setup/hold at
the later falling SCK sample edge. For each target, retain integration-STA or
package/board analysis bounding the unprobed project-output-to-SCK-boundary and
MISO-boundary-to-project-input legs. Each target needs a distinct canonical
JSON artifact with `schema: 1`, kind
`qspi-full-chip-integration-timing`, the project and target, the named
measurement boundary, all three required corners, both numerical maxima, and
an exact copy of the qualification `release` identity. The verifier binds every
one of those fields to the corresponding `integration_paths` entry before it
computes:

```text
adjusted return = project-to-SCK-boundary maximum
                + measured SCK-to-MISO valid
                + probe uncertainty
                + MISO-boundary-to-project maximum
adjusted setup  = measured setup margin - probe uncertainty
adjusted hold   = measured hold margin - probe uncertainty
```

Every composed adjusted return must be strictly less than 60 ns; equality
fails. Both adjusted setup and hold must remain positive. The declared
worst-case capture must equal the verifier's computed maximum. Measure flash,
PSRAM A, and PSRAM B on FPGA and ASIC at low-voltage/hot, nominal, and
high-voltage/cold corners.

## SAFE and clock-stop gate

For both targets, capture evidence that reset was asserted during selection, a
project clock edge occurred before reset release, reset was asserted before
stop, a reset clock edge occurred, all three chip selects were high before the
clock stopped, SCK stayed low after stop, and selector `/OE` was disabled before
changing route. This reset-active selection sequence is the hard platform
contract that prevents hot `ena` re-entry. The verifier rejects any false or
non-pass observation.

## Verification

The expected release identities are supplied independently so copying stale
evidence into a new release cannot pass:

```sh
python3 tools/verify_board_qualification.py \
  --evidence /path/to/bundle/qualification.json \
  --expect-source-commit "$SOURCE_COMMIT" \
  --expect-source-sha256 "sha256:$SOURCE_DIGEST" \
  --expect-bitstream-sha256 "sha256:$BITSTREAM_DIGEST" \
  --expect-gds-sha256 "sha256:$GDS_DIGEST"
```

Evidence older than the fixed BOM policy, captured before the identified
release build, dated in the future, missing an artifact, or mismatched to any
expected identity fails closed. `--as-of` accepts an ISO-8601 timestamp for
reproducible release verification; otherwise current UTC is used.

Run the verifier regression suite with:

```sh
python3 -m unittest tools/test_verify_board_qualification.py
```

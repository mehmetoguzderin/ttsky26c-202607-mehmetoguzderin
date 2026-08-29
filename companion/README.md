# TinyTapeout Companion

A dependency-free Web Serial control plane for TinyTapeout demo boards and shared Gamepad, QSPI, and Tiny VGA Pmods. All application source, board payloads, build logic, selector firmware, and provenance live below this directory; no browser extension, plugin, CDN, or remote service is required.

## Quick start

Use a Chromium browser with Web Serial, stable board power, and the physical routing described in `hardware/README.md`. A directly wired FPGA-only setup is valid while no ASIC board or other driver is connected, but it cannot perform an autonomous physical de-route; shared FPGA/ASIC Pmods require a real break-before-make selector.

From the repository root:

```sh
./companion.sh test
./companion.sh build
./companion.sh serve --host 127.0.0.1 --port 8000
```

Open exactly the loopback origin printed by the server in Chromium. `test` and `build` are deterministic offline software checks and do not connect to or validate a board. `serve` builds the same application and provides the secure localhost context required by Web Serial.

## Preview / preflight

The first tab is a fully local behavioral preview that needs no board, Web Serial permission, bitstream, package manager, or network connection. It models the intended 640×480 scene, flash and dual-PSRAM outcomes, two virtual controllers, explicit independent browser-gamepad assignments, packet injection, presence timeout, and warm reinitialization, and its Run checks action reports the deterministic claim checks. Behavioral reference model only. It does not execute Verilog and is not synthesis, timing, bitstream, electrical, board, or silicon evidence. VGA Playground remains an optional independent RTL-oriented cross-check; it is not integrated or linked here.

## Deploy and validate an FPGA bitstream

Use `build/generated/fpga/tt_um_ttsky26c_oguz.bin` from the exact candidate, or download the exact `fpga_bitstream` Actions artifact. Record its SHA-256 before touching hardware, then follow the procedure for the actual topology.

**Selector-equipped assembly:**

1. Physically place the selector in SAFE and connect the FPGA board. For autonomous routing, connect the serial selector controller, activate **Selector serial**, choose that exact controller, and require **Selector serial connected; reported NONE** plus **SAFE / disconnected**; `NONE` is the selector protocol's UI representation of physical SAFE. Without it, remain in manual-selector mode and confirm every physical switch position yourself. Then click **Connect** under **FPGA board**. Connecting is stateful: it enters raw REPL, installs the in-memory bridge, probes firmware, and leaves control under the companion.
2. Select **FPGA**. Selection coordinates SAFE and routing but deliberately leaves the project reset/stopped. In **Backup**, save `/config.ini` and `/bitstreams/tt_um_ttsky26c_oguz.bin` for recovery.
3. In **FPGA bitstreams**, select the `.bin`, keep project name `tt_um_ttsky26c_oguz`, set `25175000`, and click **Upload, configure, reset**. The operation de-routes if necessary, runs SAFE, streams and board-hashes a staged file, replaces the installed bitstream, updates `/config.ini`, and resets the board. Wait for the expected USB disconnect.
4. Reconnect, select **FPGA**, and click **Project Enable**. Require the accepted configuration result `project: tt_um_ttsky26c_oguz` and `clock_hz: 25175000`.

**Direct FPGA-only assembly:**

1. Establish physically that the ASIC and every other project/Pmod driver are absent. Leave the companion coordinator at its initial logical `none` state (the UI may say **SAFE requested**, which is not proof of physical isolation), click **Connect**, and upload immediately without first selecting FPGA. The upload's board-side `cp_safe()` remains valid; no false claim of a physical de-route is made. This path cannot take a companion pre-upload backup without first adding real isolation.
2. After reset, reconnect, select **FPGA**, confirm the direct-only state, and click **Project Enable** with `25175000`.
3. At shutdown, click **Safe selected target** and require success. For a clean in-app teardown, physically isolate the Pmod/project signal path while keeping the FPGA controller's USB session powered, accept the route-none dialog, disconnect Web Serial, and then power down. If instead the whole assembly is powered down immediately, record the expected serial loss and do not claim a later in-app route-none/disconnect.

After either deployment path, download `/config.ini` and the installed bitstream through **Backup**. Fail closed on a missing or duplicate entry, decode it, and compare it byte-for-byte with the candidate:

```sh
set -euo pipefail
candidate=build/generated/fpga/tt_um_ttsky26c_oguz.bin
backup=/path/to/tt-fpga-backup.json
readback="$(mktemp /tmp/tt-fpga-readback.XXXXXX)"
trap 'rm -f "$readback"' EXIT

jq -e '.schema == 1 and (.files | type == "array")' "$backup" >/dev/null
test "$(jq '[.files[] | select(.path == "/bitstreams/tt_um_ttsky26c_oguz.bin")] | length' "$backup")" -eq 1
jq -er '.files[] | select(.path == "/bitstreams/tt_um_ttsky26c_oguz.bin") | .data' "$backup" |
  openssl base64 -d -A >"$readback"
cmp "$candidate" "$readback"
shasum -a 256 "$candidate" "$readback"
```

The upload response proves the staged pre-reset file; the downloaded post-reset backup is the stronger independent readback. Keep power stable because bitstream and config replacement are separate operations, and preserve the pre-deployment backup until readback succeeds.

## Autonomous browser operation

There is intentionally no headless serial programmer hidden behind `companion.sh`: its CLI only tests, builds, and serves the Web application. Hardware automation is equivalent to human use only when it drives the same browser UI and therefore preserves `app.js` leases, selector coordination, upload verification, and SAFE sequencing. Direct `mpremote`, raw-REPL scripts, private JavaScript-session access, or a reimplemented uploader bypass those guards and are not equivalent evidence.

For a macOS CDP session, start the server in one terminal and a dedicated Chrome profile in another:

```sh
./companion.sh serve --host 127.0.0.1 --port 8000

companion_profile="$(mktemp -d /tmp/tt-companion-chrome.XXXXXX)"
loopback_scheme=http
slash=/
companion_origin="${loopback_scheme}:${slash}${slash}127.0.0.1:8000"
cdp_endpoint="${loopback_scheme}:${slash}${slash}127.0.0.1:9222"
open -na 'Google Chrome' --args \
  --user-data-dir="$companion_profile" \
  --remote-debugging-port=9222 \
  --no-first-run --no-default-browser-check \
  "$companion_origin/"
curl -fsS "$cdp_endpoint/json/list" |
  jq --arg origin "$companion_origin/" '.[] | select(.url == $origin) | {id,title,url}'
```

CDP controls the whole profile, so never reuse a personal browser profile. Web Serial grants are origin-bound; keep the same hostname and port throughout the run. Enable the `Page`, `Runtime`, and `DeviceAccess` domains before interaction. On `DeviceAccess.deviceRequestPrompted`, require the exact intended device and answer with `DeviceAccess.selectPrompt`. Configure a dedicated download directory with `Browser.setDownloadBehavior` and `eventsEnabled: true`, then require `Browser.downloadProgress` state `completed`. Observe `Page.javascriptDialogOpening` and use `Page.handleJavaScriptDialog` only after physical route confirmation. An autonomous driver needs these operations and completion conditions:

| Operation | Browser control | Required completion evidence |
|---|---|---|
| Connect selector | Trusted activation of `#selector-connect`; select exactly the intended controller | `#selector-status` is `Selector serial connected; reported NONE` and `#target-status` is `SAFE / disconnected` |
| Connect FPGA | Trusted activation of `#fpga-connect`; select exactly the intended prompted board | `#fpga-status` is `Connected`; probe reports firmware and `has_bitstreams` |
| Force SAFE route | Trusted activation of `[data-target="none"]` | `#target-status` starts with `SAFE`; no UNSAFE latch |
| Select FPGA route | Trusted activation of `[data-target="fpga"]` | `#target-status` is `FPGA selected`; project remains SAFE |
| Choose bitstream | CDP `DOM.setFileInputFiles` on `#bitstream-file`; set `#bitstream-name` and `#bitstream-clock` | Selected absolute path, exact project name, and `25175000` |
| Install/reset | Trusted activation of `#bitstream-upload` | `#fpga-output` reports the installed path and `reset: true`, followed by expected disconnect |
| Reconnect/enable | Reconnect, reselect FPGA, then activate `#project-enable` | `#control-output` parses to the exact project and `25175000` Hz |
| Read back | Set `#backup-roots` to the bitstream and `/config.ini`, then activate `#backup-create` | Downloaded schema-1 JSON; decoded bitstream hash equals the candidate |
| Clean shutdown with selector | Select `[data-target="none"]`, disconnect board and selector, then close Chrome/server | SAFE/de-route completes with no cleanup error or UNSAFE latch |

Use `Input.dispatchMouseEvent` or another browser-recognized trusted user gesture for Web Serial controls; an untrusted DOM `click()` is not equivalent. Wait on DOM/state transitions, downloads, USB disconnect/re-enumeration, and parsed JSON—not fixed sleeps alone. Match the board by displayed name plus the observed USB identity. If no serial selector is connected, route changes open manual confirmation dialogs: accept one only after a human or independently monitored fixture has established the physical switch or direct-FPGA state. Browser automation cannot move a manual switch.

While capturing output, leave the board connected, FPGA selected, and project enabled. When testing is finished, use the selector-equipped or direct-only shutdown above; merely killing Chrome is not a SAFE command. Wait for Chrome to stop before deleting its dedicated temporary profile. QSPI erase/program, backup restore, Gamepad firmware programming, HIL, factory test, and terminal access are state-changing or unrestricted operations and must be explicitly included in the test scope rather than clicked by a generic UI crawler.

## Check the capture-card output

The RTL emits 640×480/59.94 Hz at a 25.175 MHz project clock. The documented converter/UVC chain can legitimately expose that as `1920x1080`, `uyvy422`, approximately 5 fps. Re-enumerate on every host/port change; a numeric AVFoundation index and USB unique ID may change.

```sh
python3 tools/vga_capture_validate.py --list-devices

ffplay -hide_banner -fflags nobuffer -flags low_delay -framedrop \
  -f avfoundation -pixel_format uyvy422 \
  -video_size 1920x1080 -framerate 5 \
  -i 'USB Video:none'
```

Press `q` to leave the preview before starting the validator; many UVC devices do not permit concurrent opens. `ffplay` is a visual check only. Run the repository validator into a new, empty per-run directory:

```sh
set -euo pipefail
capture_dir="build/vga-capture-$(date -u +%Y%m%dT%H%M%SZ)"
test ! -e "$capture_dir"
python3 tools/vga_capture_validate.py \
  --device-name 'USB Video' \
  --input-size 1920x1080 --input-fps 5 \
  --output-fps 10 --frames 60 \
  --output "$capture_dir"
jq -e '.pass == true and .result == "PASS"' "$capture_dir/report.json"
```

It requires macOS AVFoundation, FFmpeg/ffplay, NumPy, camera permission, the powered conversion chain, and the local project/generated/bitstream files. Exit status 0 is PASS, 1 is an analyzed FAIL, and 2 is a setup/device/dependency error. `report.json` is authoritative for that run and records the selected device, negotiated mode, local candidate hashes, checks, and FFmpeg command; `ffmpeg.log` and first/last/median/annotated PPMs support review. Standing alone, PASS proves a live VGA image satisfying those invariants. Paired in one uninterrupted run with the matching post-reset board readback and enable record above, it supports an exact-bitstream VGA-path claim. It does not exercise QSPI/gamepads or prove ASIC silicon, external-loop timing, or physical clock frequency/duty cycle; those require their own tests or calibrated measurement at a named point.

## Included operations

- Project discovery/enable, guarded clock/reset/byte-wide I/O, and a leased terminal.
- FPGA `.bin` upload to `/bitstreams`, default-project/clock updates in `/config.ini`, reset, backup, and readback.
- Exact W25Q128JV JEDEC detect, range read, exact unaligned erase, and streamed write/readback verification. Flash mutation polls BUSY until ready or timeout and rejects suspended/SUS state. Direct PSRAM access fails closed until a hardware-timed driver is scope-validated against its 8 us CE-low limit.
- Streamed CH32V003 Gamepad Pmod programming with word-for-word verification and live two-controller capture.
- User HIL scripts, ASIC/FPGA result comparison, and firmware factory-test invocation when exposed.
- Optional correlated serial control of the break-before-make selector in `hardware/README.md`.

## Safety and evidence boundaries

SAFE asserts reset across an active clock edge, stops the project clock, releases bidirectional outputs, and returns RP-side pins to inputs. Project enable reasserts reset, selects the project while reset is active, and supplies the required edge before release. It accepts the configured `25,175,000` Hz request for operation or `0` to remain stopped; every other value and manual ticks are rejected for this project. The accepted setting is not clock metrology—frequency, ppm, and duty-cycle claims require a calibrated counter or scope at a named point. De-selection disables a serial selector before board cleanup; manual selector mode can request but cannot prove physical isolation.

A software state machine is not an electrical isolator. Never tie ASIC and FPGA output buses or power rails together. A serial/route cleanup failure latches UNSAFE and must be investigated, not suppressed.

Companion tests are software evidence. Exact-bitstream FPGA deployment/readback and observed I/O are valid pretapeout FPGA engineering evidence. ASIC pretapeout signoff instead uses exact-commit extracted and official upstream-flow evidence; it cannot require nonexistent ASIC hardware. `hardware/QUALIFICATION.md` defines the stricter future post-silicon FPGA+ASIC release contract, and FPGA-only captures must not be presented as a verifier-clean dual-target bundle.

## Browser and firmware assumptions

The application uses Web Serial, raw MicroPython REPL, and the current TinyTapeout `DemoBoard` API. It capability-probes on connection rather than accepting one firmware version string. Binary payloads come only from this local deterministic build and are removed from board `/tmp` after installation.

Gamepad reader/programmer payloads are GPL-3.0-only derivative works; the rest of the companion is Apache-2.0. See `legal/THIRD_PARTY.md` and `legal/LICENSES/`.

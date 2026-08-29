// SPDX-License-Identifier: Apache-2.0
import {integer, projectClock, projectName, projectTicks, remotePath, saveBlob} from "./lib/config.js";
import {PinLease, TargetCoordinator} from "./lib/lease.js";
import {mountPreview} from "./lib/preview.js";
import {DeviceSession} from "./lib/session.js";
import {SelectorController} from "./lib/transport.js";

const $ = id => document.getElementById(id);
const pretty = value => JSON.stringify(value, null, 2);
const activity = $("activity");
let manualLease = null;
let terminalLease = null;
let selectorReported = "none";
let selectorFailure = null;
const REQUIRED_PROJECT_CLOCK = 25_175_000;

function log(message, value) {
  const line = `[${new Date().toLocaleTimeString()}] ${message}${value === undefined ? "" : `\n${typeof value === "string" ? value : pretty(value)}`}`;
  activity.textContent = `${line}\n${activity.textContent}`.slice(0, 30000);
}

const projectManifest = fetch("project.json", {cache: "no-store"}).then(async response => {
  if (!response.ok) throw new Error(`Project manifest returned HTTP ${response.status}`);
  const project = await response.json();
  project.top = projectName(project.top);
  if (integer(project.clockHz, "Project clock", 1, 500_000_000) !== REQUIRED_PROJECT_CLOCK) {
    throw new Error(`Project manifest clock must be exactly ${REQUIRED_PROJECT_CLOCK} Hz`);
  }
  $("project-badge").textContent = project.target;
  $("project-name").value = project.top;
  $("bitstream-name").value = project.top;
  for (const id of ["project-clock", "clock-hz", "bitstream-clock"]) $(id).value = project.clockHz;
  return project;
});
projectManifest.catch(error => log(`Project manifest unavailable: ${error.message}`));

function output(id, value) { $(id).textContent = typeof value === "string" ? value : pretty(value); }
function parseNumber(id, name, min = 0, max = Number.MAX_SAFE_INTEGER) { return integer($(id).value.trim(), name, min, max); }
async function bytesFrom(id) {
  const file = $(id).files[0];
  if (!file) throw new Error("Choose a file first");
  return {file, bytes: new Uint8Array(await file.arrayBuffer())};
}

async function withCleanup(task, cleanup, message) {
  let result;
  let primary = null;
  try { result = await task(); } catch (error) { primary = error; }
  try { await cleanup(); }
  catch (error) {
    if (primary) throw new AggregateError([primary, error], `${message}: ${primary.message}; ${error.message}`);
    throw error;
  }
  if (primary) throw primary;
  return result;
}

function throwFailures(failures, message) {
  if (failures.length === 1) throw failures[0];
  if (failures.length) throw new AggregateError(failures, `${message}: ${failures.map(error => error?.message || String(error)).join("; ")}`);
}

function boardState({name, status, detail}) {
  $(`${name}-status`).textContent = status[0].toUpperCase() + status.slice(1);
  $(`${name}-dot`).classList.toggle("online", status === "connected");
  $(`${name}-info`).textContent = detail ? pretty(detail) : "No board selected.";
  if (status === "disconnected" && coordinator?.active === name) {
    coordinator.markUnsafe(new Error(`${name.toUpperCase()} transport disconnected while its physical route was active`));
    void emergencyRouteOff(name).catch(error => { log(`ERROR: ${error.message}`); alert(error.message); });
  }
}

function boardData(name, text) {
  if (terminalLease?.target === name) {
    const terminal = $("terminal-output");
    terminal.textContent = (terminal.textContent + text).slice(-30000);
    terminal.scrollTop = terminal.scrollHeight;
  }
}

const sessions = {
  asic: new DeviceSession("asic", boardState, text => boardData("asic", text)),
  fpga: new DeviceSession("fpga", boardState, text => boardData("fpga", text)),
};
const leases = new PinLease();
const selector = new SelectorController(text => log("Selector", text.trim()), state => {
  selectorReported = state;
  renderRoute();
}, error => {
  selectorFailure = error;
  coordinator.markUnsafe(new Error(`Selector state is unconfirmed: ${error.message}`));
  log(`ERROR: Selector connection failed: ${error.message}`);
  renderRoute();
});

async function routeHardware(target) {
  if (selector.connected) {
    await selector.select(target);
    return;
  }
  const destination = target === "none" ? "SAFE / both paths disabled" : target.toUpperCase();
  if (!confirm(`Move the break-before-make selector to ${destination}, verify the previous path is disabled, then continue.`)) {
    throw new Error("Physical target selection cancelled");
  }
}

const coordinator = new TargetCoordinator(sessions, leases, routeHardware, renderRoute);

function renderRoute() {
  const target = coordinator.active;
  $("target-status").textContent = coordinator.fault ? `UNSAFE latch: ${coordinator.fault.message}` :
    target === "none" ? (selector.connected ? "SAFE / disconnected" : "SAFE requested — verify manual switch") : `${target.toUpperCase()} selected`;
  document.querySelectorAll("[data-target]").forEach(button => button.classList.toggle("active", button.dataset.target === target));
  $("selector-status").textContent = selector.connected ? `Selector serial connected; reported ${selectorReported?.toUpperCase() || "UNKNOWN"}` : selectorFailure ? `Selector error: ${selectorFailure.message}` : "Manual selector mode";
  const state = leases.snapshot();
  $("lease-status").textContent = Object.keys(state).length ? Object.entries(state).map(([resource, owner]) => `${resource} → ${owner}`).join(" · ") : "No pin leases";
}

async function emergencyRouteOff(name) {
  const failures = [];
  if (coordinator.active === name) try { await coordinator.select("none"); } catch (error) { failures.push(error); }
  if (terminalLease?.target === name) try { await releaseTerminal(); } catch (error) { failures.push(error); }
  if (manualLease?.target === name) releaseManual();
  if (failures.length && coordinator.active !== "none") coordinator.markUnsafe(failures[0]);
  throwFailures(failures, "Emergency selector and board cleanup failed");
}

function acquire(resources, owner) {
  const releases = [];
  try {
    for (const resource of resources) releases.push(leases.acquire(resource, owner));
  } catch (error) {
    while (releases.length) releases.pop()();
    throw error;
  }
  renderRoute();
  return () => { while (releases.length) releases.pop()(); renderRoute(); };
}

async function withBoard(target, owner, task, {pmod = null, safeFirst = false, safeAfter = false} = {}) {
  if (coordinator.transitioning) throw new Error("Physical target transition is in progress");
  const session = sessions[target];
  if (!session.connected) throw new Error(`${target.toUpperCase()} board is not connected`);
  const resources = [`${target}:all`];
  if (pmod) resources.push(`pmod:${pmod}`);
  const release = acquire(resources, owner);
  let failed = false;
  try {
    return await withCleanup(async () => {
      try {
        if (safeFirst) await session.safe();
        return await task(session);
      } catch (error) { failed = true; throw error; }
    }, async () => {
      if (!safeAfter && !failed) return;
      try {
        if (!session.connected) throw new Error(`${target.toUpperCase()} disconnected before SAFE cleanup`);
        await session.safe();
      } catch (error) { coordinator.markUnsafe(error); throw error; }
    }, "Board operation and SAFE cleanup failed");
  } finally { release(); }
}

async function withSelected(owner, task, options = {}) {
  const target = coordinator.active;
  if (target === "none") throw new Error("Select a physical target first");
  coordinator.require(target);
  return withBoard(target, owner, task, options);
}

function releaseManual() {
  if (!manualLease) return;
  manualLease.release();
  manualLease = null;
  renderRoute();
}

async function releaseTerminal() {
  if (!terminalLease) return;
  const held = terminalLease;
  terminalLease = null;
  try {
    if (sessions[held.target].connected) {
      await withCleanup(() => sessions[held.target].terminalDetach(), async () => {
        try { await sessions[held.target].safe(); }
        catch (error) { coordinator.markUnsafe(error); throw error; }
      }, "Terminal detach and SAFE cleanup failed");
    }
  } finally { held.release(); renderRoute(); }
}

async function selectTargetNow(target, select) {
  if (target !== "none" && terminalLease) throw new Error("Detach the terminal before switching targets");
  if (target !== "none" && !sessions[target].connected) throw new Error(`${target.toUpperCase()} board must be connected before selection`);
  if (target === "none") {
    const failures = [];
    try { await select(target); } catch (error) { failures.push(error); }
    if (terminalLease) try { await releaseTerminal(); } catch (error) { failures.push(error); }
    releaseManual();
    throwFailures(failures, "Physical route and board cleanup failed");
    log(`Physical route: ${target.toUpperCase()}`);
    return;
  }
  if (manualLease) {
    if (sessions[manualLease.target].connected) {
      try { await sessions[manualLease.target].safe(); }
      catch (error) { coordinator.markUnsafe(error); throw error; }
    }
    releaseManual();
  }
  await select(target);
  log(`Physical route: ${target.toUpperCase()}`);
}

function selectTarget(target) {
  return coordinator.withTransition(select => selectTargetNow(target, select));
}

async function controlUse(owner, task) {
  const target = coordinator.active;
  if (target === "none") throw new Error("Select a physical target first");
  const session = coordinator.require(target);
  if (manualLease?.target === target) {
    try { return await task(session); }
    catch (primary) {
      const failures = [primary];
      try { await session.safe(); }
      catch (error) { coordinator.markUnsafe(error); failures.push(error); }
      releaseManual();
      throwFailures(failures, "Manual control and SAFE cleanup failed");
    }
  }
  return withBoard(target, owner, task);
}

async function enabledProject(session) {
  const project = (await session.projects())?.enabled;
  if (typeof project !== "string") throw new Error("Cannot verify the enabled project; enable it before changing its clock");
  return project;
}

function run(id, task) {
  const button = $(id);
  button.addEventListener("click", async () => {
    button.disabled = true;
    try { await task(); }
    catch (error) { log(`ERROR: ${error.message}`); alert(error.message); }
    finally { button.disabled = false; }
  });
}

for (const target of ["asic", "fpga"]) {
  run(`${target}-connect`, async () => { const info = await sessions[target].connect(); log(`${target.toUpperCase()} connected`, info); });
  run(`${target}-disconnect`, () => coordinator.withTransition(async select => {
    const failures = [];
    if (coordinator.active === target) try { await selectTargetNow("none", select); } catch (error) { failures.push(error); }
    else if (terminalLease?.target === target) try { await releaseTerminal(); } catch (error) { failures.push(error); }
    if (manualLease?.target === target) releaseManual();
    if (!failures.length) try { await sessions[target].disconnect(); } catch (error) { failures.push(error); }
    throwFailures(failures, `${target.toUpperCase()} route and disconnect failed`);
    log(`${target.toUpperCase()} disconnected`);
  }));
}

document.querySelectorAll("[data-target]").forEach(button => button.addEventListener("click", async () => {
  button.disabled = true;
  try { await selectTarget(button.dataset.target); }
  catch (error) { log(`ERROR: ${error.message}`); alert(error.message); }
  finally { button.disabled = false; }
}));

run("selector-connect", () => coordinator.withTransition(async select => {
  selectorFailure = null;
  await selector.connect();
  // connect() has physically forced SAFE; reconcile the application state and
  // release any leases inherited from prior manual-selector operation.
  await selectTargetNow("none", select);
  log("Selector controller connected in SAFE mode");
  renderRoute();
}));
run("selector-disconnect", () => coordinator.withTransition(async select => {
  try { await selectTargetNow("none", select); }
  catch (error) { coordinator.markUnsafe(error); throw error; }
  await selector.disconnect();
  selectorFailure = null;
  log("Selector controller disconnected after SAFE; manual mode active");
  renderRoute();
}));

$("tabs").addEventListener("click", event => {
  const panel = event.target.dataset.panel;
  if (!panel) return;
  document.querySelectorAll("#tabs button").forEach(button => button.classList.toggle("active", button === event.target));
  document.querySelectorAll(".panel").forEach(element => element.classList.toggle("active", element.id === `panel-${panel}`));
});

run("control-safe", async () => {
  if (terminalLease) throw new Error("Detach the terminal first");
  const session = coordinator.require();
  try { await session.safe(); }
  catch (error) { coordinator.markUnsafe(error); throw error; }
  releaseManual();
  output("control-output", {safe: true});
  log(`${coordinator.active.toUpperCase()} placed in SAFE mode`);
});
run("project-list", async () => output("control-output", await controlUse("project-list", session => session.projects())));
run("project-enable", async () => {
  const project = await projectManifest;
  const name = projectName($("project-name").value);
  const clock = projectClock(name, project.top, $("project-clock").value, project.clockHz, true);
  if (manualLease) {
    try { await sessions[manualLease.target].safe(); }
    catch (error) { coordinator.markUnsafe(error); throw error; }
    releaseManual();
  }
  const result = await withSelected("project-enable", session => session.enable(name, clock));
  output("control-output", result); log("Project enabled", result);
});
run("clock-apply", async () => {
  const project = await projectManifest;
  output("control-output", await controlUse("clock", async session =>
    session.clock(projectClock(await enabledProject(session), project.top, $("clock-hz").value, project.clockHz))));
});
run("clock-tick", async () => {
  const project = await projectManifest;
  output("control-output", await controlUse("tick", async session =>
    session.tick(projectTicks(await enabledProject(session), project.top, $("tick-count").value))));
});
run("reset-hold", async () => output("control-output", await controlUse("reset", session => session.reset(true))));
run("reset-release", async () => output("control-output", await controlUse("reset", session => session.reset(false))));
run("io-read", async () => output("control-output", await controlUse("ports", session => session.ports())));
run("io-apply", async () => {
  const target = coordinator.active;
  if (target === "none") throw new Error("Select a physical target first");
  if (manualLease) {
    try { await sessions[manualLease.target].safe(); }
    catch (error) { coordinator.markUnsafe(error); throw error; }
    releaseManual();
  }
  const release = acquire([`${target}:all`, "pmod:all"], "manual-io");
  try {
    const result = await coordinator.require(target).io(parseNumber("io-ui", "ui_in", 0, 255), parseNumber("io-uio", "uio", 0, 255), parseNumber("io-oe", "uio_oe", 0, 255));
    manualLease = {target, release};
    output("control-output", result);
    log(`Manual I/O lease held on ${target.toUpperCase()}`, result);
  } catch (primary) {
    const failures = [primary];
    try { await sessions[target].safe(); }
    catch (error) { coordinator.markUnsafe(error); failures.push(error); }
    release();
    throwFailures(failures, "Manual I/O and SAFE cleanup failed");
  }
});

run("fpga-list", async () => output("fpga-output", await withBoard("fpga", "fpga-list", session => session.listBitstreams())));
run("bitstream-delete", async () => {
  const name = $("bitstream-delete-name").value.trim();
  if (!/^tt_um_[A-Za-z0-9_]+\.bin$/.test(name)) throw new Error("Filename must match tt_um_*.bin");
  if (!confirm(`Delete /bitstreams/${name}?`)) return;
  const result = await withBoard("fpga", "fpga-delete", session => session.remove(`/bitstreams/${name}`), {safeFirst: true, safeAfter: true});
  output("fpga-output", result); log("Bitstream deleted", result);
});
run("bitstream-upload", async () => {
  const project = await projectManifest;
  const {file, bytes} = await bytesFrom("bitstream-file");
  const name = projectName($("bitstream-name").value || file.name.replace(/\.bin$/i, ""));
  const clock = projectClock(name, project.top, $("bitstream-clock").value, project.clockHz);
  if (coordinator.active !== "none") await selectTarget("none");
  const result = await withBoard("fpga", "fpga-install", session => session.uploadBitstream(name, bytes, clock));
  output("fpga-output", result); log("FPGA bitstream installed; board reset", result); renderRoute();
});

run("qspi-detect", async () => {
  const result = await withSelected("qspi-detect", session => session.qspiDetect(), {pmod: "uio", safeFirst: true, safeAfter: true});
  output("storage-output", result); log("QSPI detected", result);
});
run("qspi-read", async () => {
  const offset = parseNumber("qspi-offset", "Offset", 0, 0xffffff);
  const length = parseNumber("qspi-length", "Length", 0, 0x1000000 - offset);
  const bytes = await withSelected("qspi-read", session => session.qspiRead(offset, length), {pmod: "uio", safeFirst: true, safeAfter: true});
  saveBlob(`qspi-${offset.toString(16).padStart(6, "0")}-${bytes.length}.bin`, bytes);
  output("storage-output", {offset, length: bytes.length, downloaded: true}); log("QSPI range read", {offset, length: bytes.length});
});
run("qspi-erase", async () => {
  const offset = parseNumber("qspi-offset", "Offset", 0, 0xffffff);
  const length = parseNumber("qspi-length", "Length", 1, 0x1000000 - offset);
  if (!confirm(`Erase ${length} bytes at 0x${offset.toString(16)}? Edge-sector bytes outside the range will be preserved.`)) return;
  const result = await withSelected("qspi-erase", session => session.qspiErase(offset, length), {pmod: "uio", safeFirst: true, safeAfter: true});
  output("storage-output", result); log("QSPI exact range erased", result);
});
run("qspi-program", async () => {
  const offset = parseNumber("qspi-offset", "Offset", 0, 0xffffff);
  const {file, bytes} = await bytesFrom("qspi-file");
  if (!confirm(`Erase, program, and verify ${file.name} (${bytes.length} bytes) at 0x${offset.toString(16)}?`)) return;
  const result = await withSelected("qspi-program", session => session.qspiProgram(offset, bytes), {pmod: "uio", safeFirst: true, safeAfter: true});
  output("storage-output", result); log("QSPI programmed and verified", result);
});
run("psram-test", async () => {
  const result = await withSelected("psram-test", session => session.psramTest($("psram-chip").value, $("psram-length").value), {pmod: "uio", safeFirst: true, safeAfter: true});
  output("storage-output", result); log("PSRAM tested and restored", result);
});

function renderGamepad(result) {
  const view = $("gamepad-view");
  view.textContent = "";
  const controllers = result.frames?.at(-1)?.controllers || [];
  controllers.forEach((controller, index) => {
    const box = document.createElement("div");
    box.className = "controller";
    const title = document.createElement("strong");
    title.textContent = `Controller ${index + 1}: ${controller.present ? "connected" : "not connected"} (0x${controller.raw.toString(16).padStart(3, "0")})`;
    const buttons = document.createElement("div");
    buttons.className = "buttons";
    for (const name of ["B", "Y", "SELECT", "START", "UP", "DOWN", "LEFT", "RIGHT", "A", "X", "L", "R"]) {
      const badge = document.createElement("span");
      badge.className = `button-state${controller.pressed.includes(name) ? " pressed" : ""}`;
      badge.textContent = name;
      buttons.append(badge);
    }
    box.append(title, buttons); view.append(box);
  });
}
run("gamepad-sample", async () => {
  const result = await withSelected("gamepad-sample", session => session.gamepadSample($("gamepad-frames").value), {pmod: "ui", safeFirst: true, safeAfter: true});
  renderGamepad(result); output("gamepad-output", result); log("Gamepad sampled", result);
});
run("gamepad-program", async () => {
  if (!$("gamepad-jumper").checked) throw new Error("Confirm the PRJ-to-SWIO programming jumper first");
  const {file, bytes} = await bytesFrom("gamepad-file");
  if (!confirm(`Mass-erase the Gamepad Pmod CH32V003, program ${file.name}, and verify every word?`)) return;
  const result = await withSelected("gamepad-program", session => session.gamepadProgram(bytes), {pmod: "ui", safeFirst: true, safeAfter: true});
  output("gamepad-output", result); log("Gamepad firmware programmed and verified", result);
});

run("backup-create", async () => {
  const roots = $("backup-roots").value.split(/\r?\n/).map(value => value.trim()).filter(Boolean).map(remotePath);
  if (!roots.length) throw new Error("Enter at least one backup path");
  const target = coordinator.active;
  if (target === "none") throw new Error("Select the board to back up");
  const archive = await withBoard(target, "backup", session => session.backup(roots));
  saveBlob(`tt-${target}-backup-${new Date().toISOString().replace(/[:.]/g, "-")}.json`, pretty(archive), "application/json");
  output("backup-output", {board: target, files: archive.files.length, downloaded: true}); log(`${target.toUpperCase()} backup created`, {files: archive.files.length});
});
run("backup-restore", async () => {
  const target = coordinator.active;
  if (target === "none") throw new Error("Select the board to restore");
  const {file, bytes} = await bytesFrom("backup-file");
  const archive = JSON.parse(new TextDecoder().decode(bytes));
  if (!confirm(`Validate and restore ${file.name} to the selected ${target.toUpperCase()} board? Existing files with the same paths will be replaced.`)) return;
  const result = await withBoard(target, "restore", session => session.restore(archive), {safeFirst: true, safeAfter: true});
  output("backup-output", result); log(`${target.toUpperCase()} backup restored`, result);
});

async function runHil(target, source) {
  await selectTarget(target);
  return withSelected(`hil-${target}`, session => session.hil(source), {pmod: "all", safeFirst: true, safeAfter: true});
}
run("hil-run", async () => {
  const source = $("hil-source").value;
  if (!source.trim()) throw new Error("HIL source is empty");
  if ($("hil-target").value === "active") {
    const result = await withSelected("hil", session => session.hil(source), {pmod: "all", safeFirst: true, safeAfter: true});
    output("hil-output", result); log("HIL completed", result); return;
  }
  if (!sessions.asic.connected || !sessions.fpga.connected) throw new Error("Connect both ASIC and FPGA boards for comparison");
  const results = {};
  await withCleanup(async () => {
    results.asic = await runHil("asic", source);
    results.fpga = await runHil("fpga", source);
  }, () => selectTarget("none"), "HIL comparison and route cleanup failed");
  results.equal = pretty(results.asic) === pretty(results.fpga);
  if (!results.equal) throw new Error("ASIC and FPGA HIL results differ");
  output("hil-output", results); log("ASIC/FPGA HIL comparison completed", results);
});
run("factory-test", async () => {
  const result = await withSelected("factory-test", session => session.factoryTest(), {pmod: "all", safeFirst: true, safeAfter: true});
  output("hil-output", result); log("Firmware factory test completed", result);
});

run("terminal-attach", async () => {
  if (terminalLease) return;
  if (manualLease) throw new Error("Release manual I/O with Safe selected target first");
  const target = coordinator.active;
  if (target === "none") throw new Error("Select a physical target first");
  const session = coordinator.require(target);
  const release = acquire([`${target}:all`, "pmod:all"], "terminal");
  try {
    await session.safe();
    await session.terminalAttach();
    terminalLease = {target, release};
    $("terminal-output").textContent = `Attached to ${target.toUpperCase()} friendly REPL.\n`;
    log(`Terminal attached to ${target.toUpperCase()}`);
  } catch (primary) {
    const failures = [primary];
    try {
      if (!session.connected) throw new Error(`${target.toUpperCase()} disconnected before terminal SAFE cleanup`);
      await session.safe();
    } catch (error) { coordinator.markUnsafe(error); failures.push(error); }
    release();
    throwFailures(failures, "Terminal attach and SAFE cleanup failed");
  }
});
run("terminal-detach", async () => { await releaseTerminal(); $("terminal-output").textContent += "\nTerminal detached.\n"; log("Terminal detached"); });
run("terminal-send", async () => {
  if (!terminalLease) throw new Error("Attach the terminal first");
  const target = terminalLease.target;
  coordinator.require(target);
  const value = $("terminal-input").value;
  try { await sessions[target].terminalWrite(`${value}\r\n`); }
  catch (primary) {
    const failures = [primary];
    // A rejected write may still have delivered a partial REPL command.  Isolate
    // the route, leave terminal mode, and confirm board SAFE before releasing
    // its leases; failed recovery is latched by the normal cleanup paths.
    try { await emergencyRouteOff(target); } catch (error) { failures.push(error); }
    throwFailures(failures, "Terminal write and emergency SAFE cleanup failed");
  }
  $("terminal-input").value = "";
});
$("terminal-input").addEventListener("keydown", event => { if (event.key === "Enter") { event.preventDefault(); $("terminal-send").click(); } });
$("log-clear").addEventListener("click", () => { activity.textContent = "Ready."; });

renderRoute();
mountPreview({log});

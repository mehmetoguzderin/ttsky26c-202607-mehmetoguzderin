// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import {webcrypto} from "node:crypto";
import {readFileSync} from "node:fs";
import {integer, patchConfig, projectClock, projectName, projectTicks, remotePath} from "../src/lib/config.js";
import {PinLease, TargetCoordinator} from "../src/lib/lease.js";
import {browserGamepadRaw, DEFAULT_SCENE, FALLBACK_COLOR, gamepadPacket, PREVIEW_CLOCK_HZ, PREVIEW_HEIGHT, PREVIEW_TOP, PREVIEW_WIDTH, runPreviewChecks, sceneCrc} from "../src/lib/preview.js";
import {DeviceSession} from "../src/lib/session.js";
import {SelectorController, WebSerialTransport} from "../src/lib/transport.js";

const navigatorDescriptor = Object.getOwnPropertyDescriptor(globalThis, "navigator");
Object.defineProperty(globalThis, "navigator", {configurable: true, writable: true, value: {}});

try {
if (!globalThis.crypto) globalThis.crypto = webcrypto;

async function promptly(promise, message) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(message)), 100);
    })]);
  } finally { clearTimeout(timer); }
}

async function captureRejection(promise, message) {
  try { await promise; }
  catch (error) { return error; }
  assert.fail(message);
}

assert.equal(PREVIEW_TOP, "tt_um_ttsky26c_oguz");
assert.equal(PREVIEW_WIDTH, 640);
assert.equal(PREVIEW_HEIGHT, 480);
assert.equal(PREVIEW_CLOCK_HZ, 25_175_000);
assert.equal(DEFAULT_SCENE, 0x32278);
assert.equal(FALLBACK_COLOR, 0x38);
assert.equal(sceneCrc(DEFAULT_SCENE), 0x36);
assert.equal(gamepadPacket(0x123, 0xabc, 24).serial, "101010111100000100100011");
const browserButtons = Array.from({length: 16}, () => ({pressed: false, value: 0}));
browserButtons[0] = {pressed: true, value: 1};
browserButtons[15] = {pressed: true, value: 1};
assert.equal(browserGamepadRaw({mapping: "standard", buttons: browserButtons}), 0x018);
const previewChecks = runPreviewChecks();
assert.equal(previewChecks.length, 58);
const previewFailures = previewChecks.filter(check => !check.pass);
assert.equal(previewFailures.length, 0, JSON.stringify(previewFailures, null, 2));
assert.equal(new Set(previewChecks.map(check => check.name)).size, previewChecks.length);

const previewHtml = readFileSync(new URL("../src/index.html", import.meta.url), "utf8");
const appSource = readFileSync(new URL("../src/app.js", import.meta.url), "utf8");
const previewIds = [
  "preview-canvas", "preview-pixel", "preview-animate", "preview-step-frame", "preview-reset", "preview-run-checks",
  "preview-flash-mode", "preview-flash-color", "preview-flash-busy", "preview-flash-suspended",
  "preview-psram-a-mode", "preview-psram-a-scene", "preview-psram-b-mode", "preview-psram-b-scene",
  "preview-cold-boot", "preview-warm-reinit", "preview-pad0-connected", "preview-pad0-raw",
  "preview-pad1-connected", "preview-pad1-raw", "preview-report-width", "preview-release-after-send",
  "preview-send-report", "preview-release-buttons", "preview-expire-presence", "preview-dual-select",
  "preview-manual-p1", "preview-manual-p2", "preview-manual-bits", "preview-manual-inject",
  "preview-gamepad-scan", "preview-gamepad-p1", "preview-gamepad-p2", "preview-gamepad-live",
  "preview-browser-gamepads", "preview-state", "preview-packet", "preview-trace", "preview-tests",
];
assert.equal(previewIds.length, 39);
for (const id of previewIds) assert.equal(previewHtml.split(`id="${id}"`).length - 1, 1, `${id} must appear exactly once`);
const previewButtonNames = ["B", "Y", "SELECT", "START", "UP", "DOWN", "LEFT", "RIGHT", "A", "X", "L", "R"];
for (const pad of [0, 1]) {
  const buttons = [...previewHtml.matchAll(new RegExp(`data-preview-pad="${pad}" data-preview-button="([A-Z]+)"`, "g"))].map(match => match[1]);
  assert.deepEqual(buttons, previewButtonNames, `preview pad ${pad} must expose every project button once`);
}
assert.match(previewHtml, /<nav id="tabs" aria-label="Tools">\s*<button data-panel="preview" class="active">Preview \/ preflight<\/button>\s*<button data-panel="control">Control<\/button>/);
assert.match(previewHtml, /<section id="panel-preview" class="panel active">[\s\S]*?<section id="panel-control" class="panel">/);
assert.equal((appSource.match(/import \{mountPreview\} from "\.\/lib\/preview\.js";/g) || []).length, 1);
assert.equal((appSource.match(/mountPreview\(\{log\}\);/g) || []).length, 1);
assert.match(appSource, /renderRoute\(\);\s*mountPreview\(\{log\}\);\s*$/);

assert.equal(integer("0xff", "byte", 0, 255), 255);
assert.throws(() => integer("1.5", "n"), /integer/);
assert.equal(projectName(" tt_um_demo_2 "), "tt_um_demo_2");
assert.throws(() => projectName("demo"), /tt_um/);
assert.equal(projectClock("tt_um_demo", "tt_um_demo", 25_175_000, 25_175_000), 25_175_000);
assert.equal(projectClock("tt_um_demo", "tt_um_demo", 0, 25_175_000, true), 0);
assert.throws(() => projectClock("tt_um_demo", "tt_um_demo", 18_000_000, 25_175_000), /exactly 25175000 Hz/);
assert.equal(projectClock("tt_um_other", "tt_um_demo", 18_000_000, 25_175_000), 18_000_000);
assert.throws(() => projectTicks("tt_um_demo", "tt_um_demo", 1), /manual clock ticks/);
assert.equal(projectTicks("tt_um_other", "tt_um_demo", 2), 2);
assert.equal(remotePath("//bitstreams///x.bin"), "/bitstreams/x.bin");
assert.throws(() => remotePath("../x"), /absolute/);

const patched = patchConfig("[DEFAULT]\nmode = SAFE\n\n[old]\nclock_frequency = 1\n", "tt_um_demo", 1234);
assert.match(patched, /\[DEFAULT\][\s\S]*project = tt_um_demo/);
assert.match(patched, /\[tt_um_demo\]\nclock_frequency = 1234/);
assert.match(patched, /\[old\]\nclock_frequency = 1/);
assert.equal((patched.match(/project =/g) || []).length, 1);
assert.match(patchConfig("", "tt_um_demo", 0), /^\[DEFAULT\]\nproject = tt_um_demo\n$/);

const lease = new PinLease();
const release = lease.acquire("asic:all", "one");
assert.throws(() => lease.acquire("asic:ui", "two"), /owned by one/);
const other = lease.acquire("fpga:ui", "two");
other(); release();
const pmod = lease.acquire("pmod:uio", "flash");
assert.throws(() => lease.acquire("pmod:all", "terminal"), /flash/);
pmod();

const events = [];
const sessions = {
  asic: {connected: true, safe: async () => events.push("safe-asic")},
  fpga: {connected: true, safe: async () => events.push("safe-fpga")},
};
const coordinator = new TargetCoordinator(sessions, lease, async target => events.push(`route-${target}`), target => events.push(`state-${target}`));
await coordinator.select("asic");
assert.deepEqual(events, ["safe-asic", "safe-fpga", "route-asic", "state-asic"]);
assert.equal(coordinator.require(), sessions.asic);
events.length = 0;
await coordinator.select("none");
assert.deepEqual(events, ["route-none", "state-none", "safe-asic", "safe-fpga"]);
assert.equal(coordinator.active, "none");
const busy = lease.acquire("pmod:ui", "reader");
await assert.rejects(coordinator.select("fpga"), /Release pin leases/);
events.length = 0;
coordinator.active = "asic";
await coordinator.select("none");
assert.deepEqual(events, ["route-none", "state-none", "safe-asic", "safe-fpga"], "SAFE de-routing must not be blocked by an I/O lease");
busy();

const failedEvents = [];
const unsafe = {
  asic: {connected: true, safe: async () => { failedEvents.push("safe-asic"); throw new Error("not safe"); }},
  fpga: {connected: true, safe: async () => failedEvents.push("safe-fpga")},
};
const strict = new TargetCoordinator(unsafe, lease, async target => failedEvents.push(`route-${target}`), target => failedEvents.push(`state-${target}`));
await assert.rejects(strict.select("asic"), /not safe/);
assert.deepEqual(failedEvents, ["safe-asic", "safe-fpga"]);
strict.active = "asic";
failedEvents.length = 0;
await assert.rejects(strict.select("none"), /not safe/);
assert.deepEqual(failedEvents, ["route-none", "state-none", "safe-asic", "safe-fpga"]);
assert.equal(strict.active, "none");

const failedDisconnectEvents = [];
const failedDisconnect = new TargetCoordinator({
  asic: {connected: true, safe: async () => { failedDisconnectEvents.push("safe-asic"); throw new Error("ASIC unsafe"); }},
  fpga: {connected: true, safe: async () => failedDisconnectEvents.push("safe-fpga")},
}, lease, async target => { failedDisconnectEvents.push(`route-${target}`); throw new Error("selector stuck"); },
target => failedDisconnectEvents.push(`state-${target}`));
failedDisconnect.active = "asic";
const disconnectError = await failedDisconnect.select("none").catch(error => error);
assert.ok(disconnectError instanceof AggregateError);
assert.equal(disconnectError.errors.length, 2);
assert.deepEqual(failedDisconnectEvents, ["route-none", "safe-asic", "safe-fpga", "state-asic"]);
assert.equal(failedDisconnect.active, "asic");
assert.throws(() => failedDisconnect.require(), /latched unsafe.*selector stuck/,
  "control must remain blocked after route and SAFE cleanup both fail");
await assert.rejects(failedDisconnect.select("fpga"), /latched unsafe.*confirm de-route/,
  "a fault latch must not be cleared by routing directly to another active target");
failedDisconnect.selector = async target => failedDisconnectEvents.push(`recovered-${target}`);
failedDisconnect.sessions.asic.safe = async () => failedDisconnectEvents.push("safe-asic-recovered");
await failedDisconnect.select("none");
assert.equal(failedDisconnect.active, "none");
assert.equal(failedDisconnect.fault, null, "a confirmed physical de-route clears the unsafe latch");

let finishSafe;
const delayed = new TargetCoordinator({
  asic: {connected: true, safe: async () => { throw new Error("ASIC unsafe"); }},
  fpga: {connected: true, safe: () => new Promise(resolve => { finishSafe = resolve; })},
}, lease, async () => { throw new Error("route must not change"); });
const delayedSelection = assert.rejects(delayed.select("fpga"), /ASIC unsafe/);
await Promise.resolve();
await Promise.resolve();
assert.equal(lease.snapshot().mux, "target-selector", "mux lease must remain held until every SAFE request settles");
let selectionSettled = false;
void delayedSelection.then(() => { selectionSettled = true; });
await Promise.resolve();
assert.equal(selectionSettled, false);
finishSafe();
await delayedSelection;
assert.equal(lease.snapshot().mux, undefined);

let finishConcurrentRoute;
let announceConcurrentRoute;
const concurrentRouteStarted = new Promise(resolve => { announceConcurrentRoute = resolve; });
const concurrentEvents = [];
const concurrentSessions = {
  asic: {connected: true, safe: async () => concurrentEvents.push("safe-asic")},
  fpga: {connected: true, safe: async () => concurrentEvents.push("safe-fpga")},
};
const concurrent = new TargetCoordinator(concurrentSessions, new PinLease(), async target => {
  concurrentEvents.push(`route-${target}`);
  if (target === "asic") {
    announceConcurrentRoute();
    await new Promise(resolve => { finishConcurrentRoute = resolve; });
  }
});
const concurrentSelection = concurrent.select("asic");
assert.equal(concurrent.transitioning, true,
  "requesting a transition must synchronously block a routed control in the same event turn");
assert.throws(() => concurrent.require("fpga"), /transition is in progress/);
await concurrentRouteStarted;
assert.equal(concurrent.transitioning, true);
assert.throws(() => concurrent.require("fpga"), /transition is in progress/,
  "new routed controls must not start after a target transition has begun");
let boardDisconnected = false;
const serializedBoardDisconnect = concurrent.withTransition(async select => {
  if (concurrent.active === "asic") await select("none");
  concurrentSessions.asic.connected = false;
  boardDisconnected = true;
});
await Promise.resolve();
assert.equal(boardDisconnected, false, "board disconnect must wait for an in-flight route transition");
finishConcurrentRoute();
await concurrentSelection;
await serializedBoardDisconnect;
assert.equal(concurrent.active, "none");
assert.equal(concurrent.transitioning, false);
assert.equal(boardDisconnected, true);
assert.deepEqual(concurrentEvents,
  ["safe-asic", "safe-fpga", "route-asic", "route-none", "safe-asic", "safe-fpga"]);

let finishTransitionCleanup;
let announceTransitionCleanup;
const transitionCleanupStarted = new Promise(resolve => { announceTransitionCleanup = resolve; });
const wholeTransition = concurrent.withTransition(async select => {
  await select("none");
  announceTransitionCleanup();
  await new Promise(resolve => { finishTransitionCleanup = resolve; });
});
await transitionCleanupStarted;
assert.equal(concurrent.transitioning, true,
  "the transition gate must remain active through caller cleanup after selector confirmation");
assert.throws(() => concurrent.require("asic"), /transition is in progress/);
finishTransitionCleanup();
await wholeTransition;
assert.equal(concurrent.transitioning, false);

const vanishedEvents = [];
const vanishedSessions = {
  asic: {connected: true, safe: async () => vanishedEvents.push("safe-asic")},
  fpga: {connected: true, safe: async () => vanishedEvents.push("safe-fpga")},
};
const vanished = new TargetCoordinator(vanishedSessions, new PinLease(), async target => {
  vanishedEvents.push(`route-${target}`);
  if (target === "asic") vanishedSessions.asic.connected = false;
});
await assert.rejects(vanished.select("asic"), /disconnected during route selection/);
assert.equal(vanished.active, "none");
assert.equal(vanished.fault, null, "a confirmed emergency de-route may leave the selector safely unlatched");
assert.deepEqual(vanishedEvents, ["safe-asic", "safe-fpga", "route-asic", "route-none", "safe-fpga"]);

const vanishedUnsafeSessions = {
  asic: {connected: true, safe: async () => {}}, fpga: {connected: true, safe: async () => {}},
};
const vanishedUnsafe = new TargetCoordinator(vanishedUnsafeSessions, new PinLease(), async target => {
  if (target === "asic") vanishedUnsafeSessions.asic.connected = false;
  else throw new Error("emergency selector SAFE failed");
});
await assert.rejects(vanishedUnsafe.select("asic"), /emergency de-route failed/);
assert.throws(() => vanishedUnsafe.require("fpga"), /latched unsafe.*emergency selector SAFE failed/);

const selectorStates = [];
const writes = [];
const selector = new SelectorController(() => {}, state => selectorStates.push(state));
selector.port = {};
selector.reader = {};
selector.writer = {write: async bytes => writes.push(new TextDecoder().decode(bytes))};
selector.consume("TARGET ASIC\n");
selector.consume("TARGET FP");
let selected = false;
const selecting = selector.select("asic").then(() => { selected = true; });
await Promise.resolve();
assert.equal(selected, false, "a stale selector report must not acknowledge a new command");
selector.consume("GA\n");
await Promise.resolve();
assert.equal(selected, false, "a stale partial report must be discarded before a new command");
selector.consume("TARGET ASIC\n");
await Promise.resolve();
assert.equal(selected, false, "an uncorrelated same-target report must not acknowledge a command");
selector.consume("TARGET AS");
selector.consume("IC 1\n");
await selecting;
assert.deepEqual(writes, ["ASIC 1\n"]);
assert.deepEqual(selectorStates, ["asic", null, "asic", "asic"]);
let statusResolved = false;
const status = selector.command("STATUS").then(() => { statusResolved = true; });
await Promise.resolve();
selector.consume("TARGET SAFE\n");
await Promise.resolve();
assert.equal(statusResolved, false, "the selector boot report must not acknowledge STATUS");
selector.consume("TARGET ASIC 2\n");
await status;
assert.deepEqual(writes, ["ASIC 1\n", "STATUS 2\n"]);

const mismatchedStates = [];
const mismatchedErrors = [];
const mismatchedCommands = [];
const mismatched = new SelectorController(() => {}, state => mismatchedStates.push(state), error => mismatchedErrors.push(error));
mismatched.port = {close: async () => {}};
mismatched.reader = {cancel: async () => {}, releaseLock: () => {}};
mismatched.writer = {write: async bytes => mismatchedCommands.push(new TextDecoder().decode(bytes)), releaseLock: () => {}};
const mismatchedSelection = mismatched.select("none");
await Promise.resolve();
mismatched.consume("TARGET ASIC 1\n");
await assert.rejects(mismatchedSelection, /reported ASIC instead of NONE/);
assert.deepEqual(mismatchedCommands, ["SAFE 1\n", "SAFE 2\n"]);
assert.equal(mismatched.connected, false, "a correlated wrong route must poison the selector stream");
assert.equal(mismatchedStates.at(-1), null);
assert.equal(mismatchedErrors.length, 1);

const reconnectStates = [];
const reconnectWrites = [];
let reconnect;
const reconnectReader = {read: () => new Promise(() => {}), cancel: async () => {}, releaseLock: () => {}};
const reconnectWriter = {write: async bytes => {
  const command = new TextDecoder().decode(bytes);
  reconnectWrites.push(command);
  if (reconnectWrites.length === 1) reconnect.consume("TARGET ASIC\n");
  reconnect.consume(`TARGET SAFE ${command.trim().split(/\s+/)[1]}\n`);
}, releaseLock: () => {}};
const reconnectPort = {
  open: async () => {}, close: async () => {},
  readable: {getReader: () => reconnectReader}, writable: {getWriter: () => reconnectWriter},
};
globalThis.navigator = {serial: {requestPort: async () => reconnectPort}};
reconnect = new SelectorController(() => {}, state => reconnectStates.push(state));
await reconnect.connect();
assert.deepEqual(reconnectWrites, ["SAFE 1\n"]);
assert.equal(reconnectStates.at(-1), "none", "selector reconnect must disable a retained active route");
assert.equal(reconnect.connected, true);
await reconnect.select("none");
await reconnect.disconnect();
assert.deepEqual(reconnectWrites, ["SAFE 1\n", "SAFE 2\n"]);
assert.equal(reconnect.connected, false, "selector disconnect must follow a correlated SAFE command");

const interruptedStates = [];
const interruptedErrors = [];
const interruptedWrites = [];
const interruptedSelector = new SelectorController(
  () => {}, state => interruptedStates.push(state), error => interruptedErrors.push(error),
);
interruptedSelector.port = {close: async () => {}};
interruptedSelector.reader = {cancel: async () => {}, releaseLock: () => {}};
interruptedSelector.writer = {
  write: async bytes => interruptedWrites.push(new TextDecoder().decode(bytes)), releaseLock: () => {},
};
const interruptedSelection = interruptedSelector.select("asic");
await Promise.resolve();
const interruptedDisconnect = interruptedSelector.disconnect();
await assert.rejects(interruptedSelection, /unconfirmed route command/);
await assert.rejects(interruptedDisconnect, /unconfirmed route command/);
assert.deepEqual(interruptedWrites, ["ASIC 1\n", "SAFE 2\n"]);
assert.equal(interruptedSelector.connected, false);
assert.equal(interruptedStates.at(-1), null);
assert.equal(interruptedErrors.length, 1,
  "disconnecting a pending selector route must notify the application fault latch");

let failWrite;
const raced = new SelectorController();
raced.port = {};
raced.reader = {};
raced.writer = {write: () => new Promise((resolve, reject) => { failWrite = reject; })};
const racedSelection = assert.rejects(raced.select("asic"), /selector write failed/);
await Promise.resolve();
raced.consume("TARGET ASIC 1\n");
failWrite(new Error("selector write failed"));
await racedSelection;

const poisonedStates = [];
const poisonedErrors = [];
const superseded = new SelectorController(() => {}, state => poisonedStates.push(state), error => poisonedErrors.push(error));
superseded.port = {close: async () => {}};
superseded.reader = {cancel: async () => {}, releaseLock: () => {}};
const selectorCommands = [];
superseded.writer = {write: async bytes => selectorCommands.push(new TextDecoder().decode(bytes)), releaseLock: () => {}};
await assert.rejects(superseded.command("ASIC", "asic", 0), /Selector did not confirm ASIC/);
assert.deepEqual(selectorCommands, ["ASIC 1\n", "SAFE 2\n"]);
assert.equal(superseded.connected, false);
const newerSelection = superseded.command("FPGA", "fpga", 1000);
superseded.consume("TARGET ASIC\n");
await assert.rejects(newerSelection, /not connected/, "a delayed selector report must not acknowledge a later command");
assert.equal(poisonedStates.at(-1), null);
assert.equal(poisonedErrors.length, 1);

const selectorFailures = [];
const cleanup = [];
const broken = new SelectorController(() => {}, () => {}, error => selectorFailures.push(error));
const readError = new Error("selector read failed");
broken.port = {close: async () => cleanup.push("close")};
broken.reader = {read: async () => { throw readError; }, releaseLock: () => { cleanup.push("reader"); throw new Error("reader unlock failed"); }};
broken.writer = {write: async () => {}, releaseLock: () => cleanup.push("writer")};
const rejected = assert.rejects(broken.select("fpga"), /selector read failed/);
await broken.readLoop();
await rejected;
const brokenCleanup = await captureRejection(broken.cleanup,
  "selector read cleanup failure must reject");
assert.equal(broken.connected, false);
assert.deepEqual(cleanup, ["reader", "writer", "close"]);
assert.equal(selectorFailures[0], readError);
assert.ok(brokenCleanup instanceof AggregateError);
assert.equal(brokenCleanup.errors[0], readError);
assert.match(brokenCleanup.message, /selector read failed; reader unlock failed/);
assert.equal(selectorFailures[1], brokenCleanup,
  "late selector cleanup failure must reach the application fault callback");

const eofEvents = [];
const eofErrors = [];
const eofSelector = new SelectorController(
  () => {}, state => eofEvents.push(`state:${state}`), error => {
    eofErrors.push(error); eofEvents.push(`error:${error.message}`);
  },
);
eofSelector.port = {close: async () => eofEvents.push("close")};
eofSelector.reader = {
  read: async () => ({done: true}), releaseLock: () => eofEvents.push("reader-unlock"),
};
eofSelector.writer = {
  write: async bytes => eofEvents.push(`write:${new TextDecoder().decode(bytes).trim()}`),
  releaseLock: () => eofEvents.push("writer-unlock"),
};
await eofSelector.readLoop();
await eofSelector.cleanup;
assert.deepEqual(eofEvents, [
  "write:SAFE 1", "state:null", "error:Selector controller disconnected",
  "reader-unlock", "writer-unlock", "close",
]);
assert.equal(eofErrors.length, 1,
  "a successful emergency SAFE write needs only the primary disconnect notification");

const failedEofEvents = [];
const failedEofErrors = [];
const failedEofSelector = new SelectorController(
  () => {}, state => failedEofEvents.push(`state:${state}`), error => {
    failedEofErrors.push(error); failedEofEvents.push(`error:${error.message}`);
  },
);
failedEofSelector.port = {close: async () => failedEofEvents.push("close")};
failedEofSelector.reader = {
  read: async () => ({done: true}), releaseLock: () => failedEofEvents.push("reader-unlock"),
};
failedEofSelector.writer = {
  write: async bytes => {
    failedEofEvents.push(`write:${new TextDecoder().decode(bytes).trim()}`);
    throw new Error("EOF SAFE write failed");
  },
  releaseLock: () => failedEofEvents.push("writer-unlock"),
};
await failedEofSelector.readLoop();
const failedEofCleanup = await captureRejection(failedEofSelector.cleanup,
  "failed EOF emergency SAFE cleanup must reject");
assert.equal(failedEofEvents[0], "write:SAFE 1",
  "EOF emergency SAFE must be queued before state/error notifications");
assert.deepEqual(failedEofEvents.slice(1, 3), [
  "state:null", "error:Selector controller disconnected",
]);
assert.match(failedEofCleanup.message,
  /Selector controller disconnected.*EOF SAFE write failed/);
assert.equal(failedEofErrors[1], failedEofCleanup,
  "a late EOF SAFE failure must reach the selector fault callback");

let failedEofRequests = 0;
const failedEofReconnectReader = {
  read: () => new Promise(() => {}), cancel: async () => {}, releaseLock: () => {},
};
const failedEofReconnectWriter = {
  write: async bytes => {
    const command = new TextDecoder().decode(bytes).trim();
    const token = command.split(/\s+/)[1];
    failedEofSelector.consume(`TARGET SAFE ${token}\n`);
  },
  releaseLock: () => {},
};
const failedEofReconnectPort = {
  open: async () => {}, close: async () => {},
  readable: {getReader: () => failedEofReconnectReader},
  writable: {getWriter: () => failedEofReconnectWriter},
};
globalThis.navigator = {serial: {requestPort: async () => {
  failedEofRequests += 1; return failedEofReconnectPort;
}}};
await assert.rejects(failedEofSelector.connect(), error => error === failedEofCleanup,
  "the first reconnect must surface the prior cleanup failure");
assert.equal(failedEofRequests, 0, "failed cleanup must be surfaced before requesting a new port");
await failedEofSelector.connect();
assert.equal(failedEofRequests, 1, "a retry may reconnect after the cleanup failure was surfaced");
await failedEofSelector.disconnect();

const hungSelectorStates = [];
const hungSelectorErrors = [];
const hungSelectorWrites = [];
const hungSelector = new SelectorController(() => {}, state => hungSelectorStates.push(state),
  error => hungSelectorErrors.push(error));
hungSelector.port = {close: () => new Promise(() => {})};
hungSelector.reader = {cancel: () => new Promise(() => {}), releaseLock: () => {}};
hungSelector.writer = {write: bytes => {
  const command = new TextDecoder().decode(bytes);
  hungSelectorWrites.push(command);
  return command.startsWith("SAFE ") ? new Promise(() => {}) : Promise.resolve();
}, releaseLock: () => {}};
const hungSelectorError = await promptly(
  hungSelector.command("ASIC", "asic", 0).then(() => null, error => error),
  "selector rejection waited for hung serial cleanup",
);
assert.match(hungSelectorError.message, /did not confirm ASIC/);
assert.deepEqual(hungSelectorWrites, ["ASIC 1\n", "SAFE 2\n"]);
assert.equal(hungSelectorStates.at(-1), null);
assert.equal(hungSelectorErrors[0], hungSelectorError,
  "selector failure callback must run before hung SAFE/close cleanup finishes");
assert.equal(hungSelector.connected, false);
const hungSelectorCleanup = await captureRejection(hungSelector.cleanup,
  "hung selector cleanup must reject");
assert.ok(hungSelectorCleanup instanceof AggregateError);
assert.equal(hungSelectorCleanup.errors[0], hungSelectorError);
assert.match(hungSelectorCleanup.message,
  /SAFE fallback write timed out.*reader cancellation timed out.*port close timed out/);
assert.equal(hungSelectorErrors[1], hungSelectorCleanup,
  "late selector SAFE/close failure must reach the application fault callback");
assert.match(hungSelectorError.message, /did not confirm ASIC/,
  "serial cleanup diagnostics must not mutate the primary failure");

async function replyBeforeWriteFailure(binary = null) {
  let rejectWrite;
  let writes = 0;
  const transport = new WebSerialTransport();
  transport.raw = true;
  transport.port = {};
  transport.reader = {};
  transport.writer = {write: async () => {
    writes += 1;
    if (writes === (binary ? 3 : 2)) return new Promise((resolve, reject) => { rejectWrite = reject; });
  }};
  const call = assert.rejects(transport.run("command", 1000, binary), /write failed/);
  await Promise.resolve();
  await Promise.resolve();
  if (binary) transport.consume("__TT_BINARY_READY__\n");
  transport.consume("OKresult\x04\x04>");
  await Promise.resolve();
  rejectWrite(new Error("write failed"));
  await call;
}

await replyBeforeWriteFailure();
await replyBeforeWriteFailure(new Uint8Array([1]));

let finishOldWrite;
const delayedOldWrite = new WebSerialTransport();
delayedOldWrite.raw = true;
delayedOldWrite.port = {close: async () => {}};
delayedOldWrite.reader = {cancel: async () => {}, releaseLock: () => {}};
const oldWrites = [];
delayedOldWrite.writer = {write: value => {
  oldWrites.push(value);
  return oldWrites.length === 1 ? new Promise(resolve => { finishOldWrite = resolve; }) : Promise.resolve();
}, releaseLock: () => {}};
await assert.rejects(delayedOldWrite.run("old-command", 0), /timed out/);
const newWrites = [];
delayedOldWrite.port = {};
delayedOldWrite.reader = {};
delayedOldWrite.writer = {write: async value => newWrites.push(value)};
delayedOldWrite.raw = true;
finishOldWrite();
await Promise.resolve();
await Promise.resolve();
assert.equal(oldWrites.length, 2, "a delayed EOT must remain on the old command writer");
assert.equal(newWrites.length, 0, "a delayed old command must not write to a reconnected stream");

let finishTextWrite;
const textSuccess = new WebSerialTransport();
textSuccess.raw = true;
textSuccess.port = {};
textSuccess.reader = {};
let textWrites = 0;
textSuccess.writer = {write: () => {
  textWrites += 1;
  return textWrites === 2 ? new Promise(resolve => { finishTextWrite = resolve; }) : Promise.resolve();
}};
let textSettled = false;
const textCall = textSuccess.run("text-command", 1000).then(value => { textSettled = true; return value; });
await Promise.resolve();
await Promise.resolve();
textSuccess.consume("OKtext-result\x04\x04>");
await Promise.resolve();
assert.equal(textSettled, false, "a text reply must wait for the complete command write");
finishTextWrite();
assert.equal(await textCall, "text-result");

let finishBinaryWrite;
const binarySuccess = new WebSerialTransport();
binarySuccess.raw = true;
binarySuccess.port = {};
binarySuccess.reader = {};
const binaryWrites = [];
binarySuccess.writer = {write: value => {
  binaryWrites.push(value);
  return binaryWrites.length === 3 ? new Promise(resolve => { finishBinaryWrite = resolve; }) : Promise.resolve();
}};
let binarySettled = false;
const binaryCall = binarySuccess.run("binary-command", 1000, Uint8Array.of(4, 5)).then(value => { binarySettled = true; return value; });
await Promise.resolve();
await Promise.resolve();
binarySuccess.consume("__TT_BINARY_READY__\n");
binarySuccess.consume("OKbinary-result\x04\x04>");
await Promise.resolve();
assert.equal(binarySettled, false, "a binary reply must wait for the payload write");
finishBinaryWrite();
assert.equal(await binaryCall, "binary-result");
assert.deepEqual(Array.from(binaryWrites[2]), [4, 5]);

function disconnectedTransport(chunks) {
  const transport = new WebSerialTransport();
  transport.raw = true;
  transport.port = {close: async () => {}};
  transport.writer = {write: async () => {}, releaseLock: () => {}};
  transport.reader = {
    releaseLock: () => {},
    read: async () => chunks.length ? {value: new TextEncoder().encode(chunks.shift()), done: false} : {done: true},
  };
  return transport;
}

const resetTransport = disconnectedTransport(["__TT_RESETTING__\r\n"]);
const resetCall = resetTransport.run("cp_json(cp_reset_board())", 1000).then(() => null, error => error);
await resetTransport.readLoop();
assert.equal((await resetCall).resetConfirmed, true, "only a sentinel followed by disconnect confirms reset");

const droppedTransport = disconnectedTransport([]);
const droppedCall = droppedTransport.run("cp_json(cp_reset_board())", 1000).then(() => null, error => error);
await droppedTransport.readLoop();
assert.equal((await droppedCall).resetConfirmed, undefined, "a generic USB drop must not confirm reset");

const spoofedTransport = disconnectedTransport(["__TT_RESETTING__\r\n"]);
const spoofedCall = spoofedTransport.run("print('__TT_RESETTING__')", 1000).then(() => null, error => error);
await spoofedTransport.readLoop();
assert.equal((await spoofedCall).resetConfirmed, undefined, "another command cannot spoof reset confirmation");

const timeoutTransport = disconnectedTransport([]);
const timeoutCall = timeoutTransport.run("cp_json(cp_reset_board())", 0);
timeoutTransport.consume("__TT_RESETTING__\r\n");
await assert.rejects(timeoutCall, error => /timed out/.test(error.message) && !error.resetConfirmed,
  "a sentinel followed by timeout must not confirm reset");

const lateReplies = [];
const lateTransport = new WebSerialTransport(() => {}, error => lateReplies.push(error));
lateTransport.raw = true;
lateTransport.port = {close: async () => {}};
lateTransport.reader = {cancel: async () => {}, releaseLock: () => {}};
lateTransport.writer = {write: async () => {}, releaseLock: () => {}};
await assert.rejects(lateTransport.run("command-a", 0), /timed out/);
assert.equal(lateTransport.connected, false, "a timed-out command must poison its raw serial stream");
const commandB = lateTransport.run("command-b", 1000);
lateTransport.consume("OKlate-a\x04\x04>");
await assert.rejects(commandB, /not connected/, "a late reply from command A must not satisfy command B");
assert.equal(lateReplies.length, 1);

let resolveAbandonedRead;
const reconnectData = [];
const readerGeneration = new WebSerialTransport(text => reconnectData.push(text));
readerGeneration.raw = true;
readerGeneration.port = {close: async () => {}};
readerGeneration.reader = {
  read: () => new Promise(resolve => { resolveAbandonedRead = resolve; }),
  cancel: () => new Promise(() => {}),
  releaseLock: () => {},
};
readerGeneration.writer = {write: async () => {}, releaseLock: () => {}};
const abandonedLoop = readerGeneration.readLoop();
await Promise.resolve();
await assert.rejects(readerGeneration.run("abandoned-command", 0), /timed out/);

let resolveCurrentRead;
const currentReader = {
  read: () => new Promise(resolve => { resolveCurrentRead = resolve; }),
  cancel: async () => {},
  releaseLock: () => {},
};
const currentWrites = [];
const currentWriter = {write: async bytes => currentWrites.push(bytes), releaseLock: () => {}};
const currentPort = {
  open: async () => {}, close: async () => {},
  readable: {getReader: () => currentReader}, writable: {getWriter: () => currentWriter},
};
globalThis.navigator = {serial: {requestPort: async () => currentPort}};
await assert.rejects(readerGeneration.connect(), /Serial reader cancellation timed out/,
  "a reconnect must surface abandoned-reader cleanup before opening a new port");
await readerGeneration.connect();
let reconnectedSettled = false;
const reconnectedCall = readerGeneration.run("current-command", 1000).then(value => {
  reconnectedSettled = true;
  return value;
});
await Promise.resolve();
await Promise.resolve();
resolveAbandonedRead({value: new TextEncoder().encode("OKstale-result\x04\x04>"), done: false});
await abandonedLoop;
await Promise.resolve();
assert.equal(reconnectedSettled, false,
  "a reply from an abandoned reader must not satisfy a reconnected command");
assert.deepEqual(reconnectData, [], "abandoned reader bytes must not reach the new connection callback");
resolveCurrentRead({value: new TextEncoder().encode("OKcurrent-result\x04\x04>"), done: false});
assert.equal(await reconnectedCall, "current-result");
assert.equal(currentWrites.length, 3, "reconnected stream must receive raw-mode, command, and EOT writes");
assert.deepEqual(reconnectData, ["OKcurrent-result\x04\x04>"]);
await readerGeneration.disconnect();

let resolveAbandonedSelectorRead;
const abandonedSelectorData = [];
const abandonedSelectorStates = [];
const readerGenerationSelector = new SelectorController(
  text => abandonedSelectorData.push(text), state => abandonedSelectorStates.push(state),
);
readerGenerationSelector.port = {};
readerGenerationSelector.reader = {
  read: () => new Promise(resolve => { resolveAbandonedSelectorRead = resolve; }),
  releaseLock: () => {},
};
readerGenerationSelector.writer = {write: async () => {}, releaseLock: () => {}};
const abandonedSelectorLoop = readerGenerationSelector.readLoop();
await Promise.resolve();
readerGenerationSelector.port = {};
readerGenerationSelector.reader = {};
readerGenerationSelector.writer = {};
resolveAbandonedSelectorRead({value: new TextEncoder().encode("TARGET ASIC\n"), done: false});
await abandonedSelectorLoop;
assert.deepEqual(abandonedSelectorData, [], "abandoned selector bytes must not reach the new callback");
assert.deepEqual(abandonedSelectorStates, [], "an abandoned selector report must not alter new connection state");

const hungBoardErrors = [];
const hungBoard = new WebSerialTransport(() => {}, error => hungBoardErrors.push(error));
hungBoard.raw = true;
hungBoard.port = {close: () => new Promise(() => {})};
hungBoard.reader = {cancel: () => new Promise(() => {}), releaseLock: () => {}};
hungBoard.writer = {write: async () => {}, releaseLock: () => {}};
const hungBoardError = await promptly(
  hungBoard.run("hung-cleanup", 0).then(() => null, error => error),
  "board rejection waited for hung serial cleanup",
);
assert.match(hungBoardError.message, /timed out after 0 ms/);
assert.equal(hungBoardErrors[0], hungBoardError,
  "board failure callback must run before hung cancel/close cleanup finishes");
assert.equal(hungBoard.connected, false);
const hungBoardCleanup = await captureRejection(hungBoard.cleanup,
  "hung board cleanup must reject");
assert.ok(hungBoardCleanup instanceof AggregateError);
assert.equal(hungBoardCleanup.errors[0], hungBoardError);
assert.match(hungBoardCleanup.message, /reader cancellation timed out.*port close timed out/);
assert.equal(hungBoardErrors[1], hungBoardCleanup,
  "late board cleanup failure must reach the close callback");
assert.match(hungBoardError.message, /timed out after 0 ms/,
  "serial cleanup diagnostics must not mutate the primary failure");

let hungBoardRequests = 0;
const recoveredBoardReader = {
  read: () => new Promise(() => {}), cancel: async () => {}, releaseLock: () => {},
};
const recoveredBoardWriter = {write: async () => {}, releaseLock: () => {}};
const recoveredBoardPort = {
  open: async () => {}, close: async () => {},
  readable: {getReader: () => recoveredBoardReader},
  writable: {getWriter: () => recoveredBoardWriter},
};
globalThis.navigator = {serial: {requestPort: async () => {
  hungBoardRequests += 1; return recoveredBoardPort;
}}};
await assert.rejects(hungBoard.connect(), error => error === hungBoardCleanup,
  "the first board reconnect must surface the prior cleanup failure");
assert.equal(hungBoardRequests, 0, "board cleanup failure must precede a new port request");
await hungBoard.connect();
assert.equal(hungBoardRequests, 1, "a later board reconnect may retry after surfacing cleanup");
await hungBoard.disconnect();

const readonlyPrimary = Object.freeze(new Error("readonly Web Serial failure"));
let readonlyClosed = false;
const readonlyTransport = new WebSerialTransport(() => {}, () => {
  throw new Error("readonly close callback failed");
});
readonlyTransport.raw = true;
readonlyTransport.port = {close: async () => { readonlyClosed = true; }};
readonlyTransport.reader = {cancel: async () => {}, releaseLock: () => {}};
readonlyTransport.writer = {
  write: async () => { throw readonlyPrimary; },
  releaseLock: () => {},
};
const readonlyRejected = await readonlyTransport.run("readonly-failure", 1000).catch(error => error);
assert.equal(readonlyRejected, readonlyPrimary,
  "a frozen primary failure must remain the prompt command rejection");
const readonlyCleanup = await captureRejection(readonlyTransport.cleanup,
  "throwing board cleanup notification must reject");
assert.equal(readonlyClosed, true, "a throwing failure callback must not prevent serial teardown");
assert.ok(readonlyCleanup instanceof AggregateError);
assert.equal(readonlyCleanup.errors[0], readonlyPrimary);
assert.match(readonlyCleanup.message, /readonly Web Serial failure.*readonly close callback failed/);
assert.equal(readonlyPrimary.message, "readonly Web Serial failure");

const readonlySelectorPrimary = new DOMException("readonly selector failure", "NetworkError");
let readonlySelectorClosed = false;
let readonlySelectorStateNotifications = 0;
const readonlySelector = new SelectorController(
  () => {},
  () => {
    readonlySelectorStateNotifications += 1;
    if (readonlySelectorStateNotifications > 1) {
      throw new Error("readonly selector state callback failed");
    }
  },
  () => { throw new Error("readonly selector error callback failed"); },
);
readonlySelector.port = {close: async () => { readonlySelectorClosed = true; }};
readonlySelector.reader = {cancel: async () => {}, releaseLock: () => {}};
readonlySelector.writer = {
  write: async () => { throw readonlySelectorPrimary; },
  releaseLock: () => {},
};
const readonlySelectorRejected = await readonlySelector.select("asic").catch(error => error);
assert.equal(readonlySelectorRejected, readonlySelectorPrimary,
  "a read-only DOMException must remain the prompt selector rejection");
const readonlySelectorCleanup = await captureRejection(readonlySelector.cleanup,
  "throwing selector cleanup notification must reject");
assert.equal(readonlySelectorClosed, true,
  "throwing selector callbacks must not prevent SAFE/disconnect cleanup");
assert.ok(readonlySelectorCleanup instanceof AggregateError);
assert.equal(readonlySelectorCleanup.errors[0], readonlySelectorPrimary);
assert.match(readonlySelectorCleanup.message,
  /readonly selector failure.*state callback failed.*error callback failed/);
assert.equal(readonlySelectorPrimary.message, "readonly selector failure");

const hungRawWrite = new WebSerialTransport();
hungRawWrite.port = {};
hungRawWrite.reader = {};
hungRawWrite.writer = {write: () => new Promise(() => {})};
await assert.rejects(hungRawWrite.enterRaw(), /raw-mode write timed out/,
  "entering raw mode must not wait forever for Web Serial backpressure");

const hungTerminalWrite = new WebSerialTransport();
hungTerminalWrite.port = {};
hungTerminalWrite.reader = {};
hungTerminalWrite.writer = {write: () => new Promise(() => {})};
await assert.rejects(hungTerminalWrite.terminalWrite("partial command\r\n"), /terminal write timed out/,
  "an interactive terminal write must have a bounded failure path");

const chunkSession = new DeviceSession("asic");
for (const size of [null, "3", -1, Number.NaN]) {
  chunkSession.stat = async () => ({size});
  await assert.rejects(chunkSession.download("/user/file"), /invalid file size/,
    "malformed stat metadata must not be coerced into a successful download");
}
chunkSession.stat = async () => ({size: 3});
chunkSession.call = async () => ({offset: 0, length: 2, data: "AQI="});
await assert.rejects(chunkSession.download("/user/file"), /changed or returned an invalid chunk/,
  "a file that shrinks during download must not be padded with zeroes");
chunkSession.payloads.add("qspi");
chunkSession.call = async () => ({offset: 1, length: 2, data: "AQI="});
await assert.rejects(chunkSession.qspiRead(0, 2), /invalid chunk at offset 0/,
  "a miscorrelated QSPI reply must not be accepted");
chunkSession.call = async () => ({offset: 0, length: 2, data: "AQ=="});
await assert.rejects(chunkSession.qspiRead(0, 2), /invalid chunk at offset 0/,
  "a short QSPI reply must not be zero-padded");

const gamepadSession = new DeviceSession("asic");
gamepadSession.payloads.add("gamepad_reader");
gamepadSession.call = async () => ({timed_out: true, frames: []});
await assert.rejects(gamepadSession.gamepadSample(1), /both controllers/,
  "a timed-out gamepad capture must fail");
gamepadSession.call = async () => ({timed_out: false, frames: [{controllers: [{present: true}, {present: false}]}]});
await assert.rejects(gamepadSession.gamepadSample(1), /both controllers/,
  "an absent gamepad must fail the dual-controller test");
gamepadSession.call = async () => ({timed_out: false, frames: [{controllers: [{present: true}, {present: true}]}]});
assert.equal((await gamepadSession.gamepadSample(1)).frames.length, 1);

const uploadSession = new DeviceSession("asic");
const uploadPayload = Uint8Array.of(1, 2, 3);
const uploadHash = "039058c6f2c0cb492c533b0a4d14ef77cc0f78abccced5287d84a1a2011cfb81";
const uploadMetadata = [
  {path: "/user/other", size: 3, sha256: uploadHash},
  {path: "/user/file", size: 2, sha256: uploadHash},
  {path: "/user/file", size: 3, sha256: "0".repeat(64)},
];
for (const metadata of uploadMetadata) {
  uploadSession.callBinary = async () => metadata;
  await assert.rejects(uploadSession.upload("/user/file", uploadPayload), /invalid upload metadata/,
    "upload must require exact returned path, size, and payload hash");
}
uploadSession.callBinary = async (code, payload) => {
  assert.match(code, /^cp_receive\("\/user\/file",3\)$/);
  assert.deepEqual(payload, uploadPayload);
  return {path: "/user/file", size: 3, sha256: uploadHash};
};
assert.deepEqual(await uploadSession.upload("/user/file", uploadPayload),
  {path: "/user/file", size: 3, sha256: uploadHash});

const backupSession = new DeviceSession("asic");
backupSession.download = async () => new Uint8Array();
const backupItems = count => Array.from({length: count}, (_, index) => ({path: `/user/${index}`, size: 0}));
backupSession.walk = async () => ({files: backupItems(256), truncated: false});
assert.equal((await backupSession.backup(["/user"])).files.length, 256);
backupSession.walk = async () => ({files: backupItems(257), truncated: false});
await assert.rejects(backupSession.backup(["/user"]), /exceeds 256 files/);
backupSession.walk = async () => ({files: [], truncated: true});
await assert.rejects(backupSession.backup(["/user"]), /truncated/);
const grownBackup = new DeviceSession("asic");
grownBackup.walk = async () => ({files: [{path: "/user/a", size: 0}, {path: "/user/b", size: 0}], truncated: false});
const backupLimits = [];
grownBackup.download = async (_path, limit) => {
  backupLimits.push(limit);
  if (backupLimits.length === 1) return new Uint8Array(20 * 1024 * 1024);
  if (limit < 20 * 1024 * 1024) throw new Error("grown file exceeds remaining backup capacity");
  return new Uint8Array(20 * 1024 * 1024);
};
await assert.rejects(grownBackup.backup(["/user"]), /remaining backup capacity/,
  "files that grow after traversal must share the same current-byte budget");
assert.deepEqual(backupLimits, [32 * 1024 * 1024, 12 * 1024 * 1024]);
grownBackup.walk = async () => ({files: [{path: "/user/bad", size: -1}], truncated: false});
await assert.rejects(grownBackup.backup(["/user"]), /invalid walked size/);

const restoreSession = new DeviceSession("fpga");
restoreSession.safe = async () => {};
const restoredPaths = [];
restoreSession.upload = async path => restoredPaths.push(path);
for (const path of ["/config.ini.evil", "/config.ini/child"]) {
  await assert.rejects(restoreSession.restore({schema: 1, files: [{path, size: 0, data: ""}]}),
    /Restore path is not allowed/, "the exact config-file restore root must not act as a prefix");
}
await restoreSession.restore({schema: 1, files: [
  {path: "/config.ini", size: 0, data: ""},
  {path: "/user/valid", size: 0, data: ""},
]});
assert.deepEqual(restoredPaths, ["/config.ini", "/user/valid"]);

async function uploadAfter(error) {
  const session = new DeviceSession("fpga");
  session.safe = async () => {};
  session.upload = async () => {};
  session.exists = async () => false;
  session.call = async () => { throw error; };
  session.transport.disconnect = async () => {};
  return session.uploadBitstream("tt_um_reset_test", new Uint8Array([1]));
}

const confirmed = new Error("Serial device disconnected");
confirmed.resetConfirmed = true;
assert.equal((await uploadAfter(confirmed)).reset, true);
await assert.rejects(uploadAfter(new Error("Serial device disconnected")), /Serial device disconnected/);
} finally {
  if (navigatorDescriptor) Object.defineProperty(globalThis, "navigator", navigatorDescriptor);
  else delete globalThis.navigator;
}
assert.deepEqual(Object.getOwnPropertyDescriptor(globalThis, "navigator"), navigatorDescriptor);
console.log("JavaScript unit tests passed");

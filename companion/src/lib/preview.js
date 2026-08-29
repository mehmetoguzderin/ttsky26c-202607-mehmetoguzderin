// SPDX-License-Identifier: Apache-2.0
export const PREVIEW_TOP = "tt_um_ttsky26c_oguz";
export const PREVIEW_WIDTH = 640;
export const PREVIEW_HEIGHT = 480;
export const PREVIEW_CLOCK_HZ = 25_175_000;
export const PREVIEW_FRAME_HZ = PREVIEW_CLOCK_HZ / (800 * 525);
export const DEFAULT_SCENE = 0x32278;
export const FALLBACK_COLOR = 0x38;
export const DEFAULT_FLASH_COLOR = 0x2a;

export const GAMEPAD_BUTTONS = Object.freeze([
  Object.freeze({name: "B", bit: 11, browserIndex: 1}),
  Object.freeze({name: "Y", bit: 10, browserIndex: 3}),
  Object.freeze({name: "SELECT", bit: 9, browserIndex: 8}),
  Object.freeze({name: "START", bit: 8, browserIndex: 9}),
  Object.freeze({name: "UP", bit: 7, browserIndex: 12}),
  Object.freeze({name: "DOWN", bit: 6, browserIndex: 13}),
  Object.freeze({name: "LEFT", bit: 5, browserIndex: 14}),
  Object.freeze({name: "RIGHT", bit: 4, browserIndex: 15}),
  Object.freeze({name: "A", bit: 3, browserIndex: 0}),
  Object.freeze({name: "X", bit: 2, browserIndex: 2}),
  Object.freeze({name: "L", bit: 1, browserIndex: 4}),
  Object.freeze({name: "R", bit: 0, browserIndex: 5}),
]);

const BUTTON_BY_NAME = new Map(GAMEPAD_BUTTONS.map(button => [button.name, button]));
const BUTTON_BY_BIT = new Map(GAMEPAD_BUTTONS.map(button => [button.bit, button]));
const FLASH_MODES = new Set(["valid", "absent", "stuck-low", "corrupt", "inconsistent"]);
const PSRAM_MODES = new Set(["valid", "empty", "corrupt", "absent", "stuck-low", "readonly-valid"]);
const SCENE_MASK = 0xfffff;
const RAW_MASK = 0xfff;
const STALE_LIMIT = 0x7f;

function integer(value, name, minimum, maximum) {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < minimum || value > maximum) {
    throw new RangeError(`${name} must be an integer from ${minimum} to ${maximum}`);
  }
  return value;
}

function boolean(value, name) {
  if (typeof value !== "boolean") throw new TypeError(`${name} must be a boolean`);
  return value;
}

function oneOf(value, name, choices) {
  if (typeof value !== "string" || !choices.has(value)) {
    throw new RangeError(`${name} must be one of ${[...choices].join(", ")}`);
  }
  return value;
}

function recordSceneIsSane(scene) {
  const x = scene & 0xf;
  const y = (scene >> 4) & 0xf;
  return x >= 1 && x <= 14 && y >= 1 && y <= 13;
}

function bits12(value) {
  return value.toString(2).padStart(12, "0");
}

function copySummary(summary) {
  return {...summary, buttons: [...summary.buttons]};
}

function copyPacket(packet) {
  if (!packet) return null;
  return {
    ...packet,
    p1: copySummary(packet.p1),
    p2: copySummary(packet.p2),
    warmReinitialize: packet.warmReinitialize ? {...packet.warmReinitialize} : null,
  };
}

function colorRgb(color) {
  return [
    ((color >> 5) & 1) * 170 + ((color >> 4) & 1) * 85,
    ((color >> 3) & 1) * 170 + ((color >> 2) & 1) * 85,
    ((color >> 1) & 1) * 170 + (color & 1) * 85,
  ];
}

export function crc8Byte(crc, data) {
  let value = integer(crc, "CRC", 0, 0xff) ^ integer(data, "CRC data", 0, 0xff);
  for (let bit = 0; bit < 8; bit += 1) value = value & 0x80 ? ((value << 1) ^ 0x07) & 0xff : (value << 1) & 0xff;
  return value;
}

export function sceneCrc(scene) {
  const value = integer(scene, "Scene", 0, SCENE_MASK);
  let crc = 0;
  for (const byte of [0x5a, (value >> 16) & 0x0f, (value >> 8) & 0xff, value & 0xff]) crc = crc8Byte(crc, byte);
  return crc;
}

export function rawFromButtons(buttonNames) {
  if (typeof buttonNames === "string" || buttonNames == null || typeof buttonNames[Symbol.iterator] !== "function") {
    throw new TypeError("Button names must be an iterable of project button names");
  }
  let raw = 0;
  for (const name of buttonNames) {
    if (typeof name !== "string" || !BUTTON_BY_NAME.has(name)) throw new RangeError(`Unknown project button: ${String(name)}`);
    raw |= 1 << BUTTON_BY_NAME.get(name).bit;
  }
  return raw;
}

export function summarizeGamepad(raw) {
  const value = integer(raw, "Gamepad word", 0, RAW_MASK);
  const present = value !== RAW_MASK;
  let action = null;
  if (present) {
    for (let bit = 0; bit < 12; bit += 1) {
      if (value & (1 << bit)) {
        action = bit;
        break;
      }
    }
  }
  const buttons = present
    ? GAMEPAD_BUTTONS.filter(button => value & (1 << button.bit)).map(button => button.name)
    : [];
  return {
    raw: value,
    present,
    action,
    actionBit: action,
    actionName: action == null ? null : BUTTON_BY_BIT.get(action).name,
    select: present && Boolean(value & (1 << 9)),
    buttons,
  };
}

export function gamepadPacket(raw0, raw1 = RAW_MASK, bitCount = 24) {
  const p1Raw = integer(raw0, "P1 gamepad word", 0, RAW_MASK);
  const suppliedP2Raw = integer(raw1, "P2 gamepad word", 0, RAW_MASK);
  const count = integer(bitCount, "Packet bit count", 0, 31);
  const accepted = count === 12 || count === 24;
  const p2Raw = count === 12 ? RAW_MASK : suppliedP2Raw;
  const source = bits12(suppliedP2Raw) + bits12(p1Raw);
  let serial;
  if (count === 12) serial = bits12(p1Raw);
  else if (count <= 24) serial = source.slice(0, count);
  else serial = source + "0".repeat(count - 24);
  return {
    raw0: p1Raw,
    raw1: p2Raw,
    suppliedRaw1: suppliedP2Raw,
    bitCount: count,
    accepted,
    serial,
    order: count === 12 ? "P1" : "P2 then P1",
    p1: summarizeGamepad(p1Raw),
    p2: summarizeGamepad(p2Raw),
  };
}

export function browserGamepadRaw(gamepad) {
  if (!gamepad || typeof gamepad !== "object" || !gamepad.buttons || typeof gamepad.buttons.length !== "number") {
    throw new TypeError("Gamepad must provide a buttons array");
  }
  let raw = 0;
  for (const metadata of GAMEPAD_BUTTONS) {
    const button = gamepad.buttons[metadata.browserIndex];
    const pressed = typeof button === "number"
      ? Number.isFinite(button) && button > 0.5
      : Boolean(button) && (button.pressed === true || (typeof button.value === "number" && button.value > 0.5));
    if (pressed) raw |= 1 << metadata.bit;
  }
  return raw;
}

function normalizeBootConfig(config) {
  if (config == null || typeof config !== "object" || Array.isArray(config)) throw new TypeError("Boot configuration must be an object");
  const result = {
    flashMode: config.flashMode === undefined ? "valid" : config.flashMode,
    flashColor: config.flashColor === undefined ? DEFAULT_FLASH_COLOR : config.flashColor,
    flashBusy: config.flashBusy === undefined ? false : config.flashBusy,
    flashSuspended: config.flashSuspended === undefined ? false : config.flashSuspended,
    psramAMode: config.psramAMode === undefined ? "valid" : config.psramAMode,
    psramAScene: config.psramAScene === undefined ? DEFAULT_SCENE : config.psramAScene,
    psramBMode: config.psramBMode === undefined ? "valid" : config.psramBMode,
    psramBScene: config.psramBScene === undefined ? DEFAULT_SCENE : config.psramBScene,
  };
  oneOf(result.flashMode, "Flash mode", FLASH_MODES);
  integer(result.flashColor, "Flash color", 0, 0x3f);
  boolean(result.flashBusy, "Flash BUSY");
  boolean(result.flashSuspended, "Flash SUS");
  oneOf(result.psramAMode, "PSRAM A mode", PSRAM_MODES);
  integer(result.psramAScene, "PSRAM A scene", 0, SCENE_MASK);
  oneOf(result.psramBMode, "PSRAM B mode", PSRAM_MODES);
  integer(result.psramBScene, "PSRAM B scene", 0, SCENE_MASK);
  return result;
}

function initialRecordIsValid(memory) {
  return (memory.mode === "valid" || memory.mode === "readonly-valid") && recordSceneIsSane(memory.scene);
}

function memoryIsWritable(memory) {
  return memory.mode === "valid" || memory.mode === "empty" || memory.mode === "corrupt";
}

export class PreviewModel {
  constructor(config = {}) {
    this.bootCount = 0;
    this.trace = [];
    this.lastPacket = null;
    this.coldBoot(config);
  }

  _pushTrace(message) {
    this.trace.push(String(message));
    if (this.trace.length > 80) this.trace.splice(0, this.trace.length - 80);
  }

  _mirrorOne(memory, label) {
    if (!memoryIsWritable(memory)) {
      this._pushTrace(`${label} mirror verification failed (${memory.mode})`);
      return false;
    }
    memory.scene = this.scene;
    memory.mode = "valid";
    const ok = initialRecordIsValid(memory) && memory.scene === this.scene && sceneCrc(memory.scene) === sceneCrc(this.scene);
    this._pushTrace(`${label} mirror verification ${ok ? "passed" : "failed"}`);
    return ok;
  }

  _mirrorScene() {
    const okA = this._mirrorOne(this.psramA, "PSRAM A");
    const okB = this._mirrorOne(this.psramB, "PSRAM B");
    this.ramOk = [okA, okB];
  }

  _boot(kind) {
    this.ready = false;
    this.bootCount += 1;
    this.flashOk = this.flash.mode === "valid";
    this.color = this.flashOk ? this.flash.color : FALLBACK_COLOR;
    this.ramOk = [false, false];
    this._pushTrace(`${kind} boot ${this.bootCount}: flash ${this.flashOk ? "accepted" : "rejected"}; color 0x${this.color.toString(16).padStart(2, "0")}`);

    if (initialRecordIsValid(this.psramB)) {
      this.scene = this.psramB.scene;
      this._pushTrace(`PSRAM B selected scene 0x${this.scene.toString(16).padStart(5, "0")}`);
    } else if (initialRecordIsValid(this.psramA)) {
      this.scene = this.psramA.scene;
      this._pushTrace(`PSRAM B invalid; PSRAM A selected scene 0x${this.scene.toString(16).padStart(5, "0")}`);
    } else {
      this.scene = DEFAULT_SCENE;
      this._pushTrace("PSRAM B and A invalid; default scene selected");
    }
    this._mirrorScene();
    this.ready = true;
    this._pushTrace("READY");
  }

  coldBoot(config = {}) {
    const value = normalizeBootConfig(config);
    this.flash = {
      mode: value.flashMode,
      color: value.flashColor,
      busy: value.flashBusy,
      suspended: value.flashSuspended,
    };
    this.psramA = {mode: value.psramAMode, scene: value.psramAScene};
    this.psramB = {mode: value.psramBMode, scene: value.psramBScene};
    this.scene = DEFAULT_SCENE;
    this.phase = 0;
    this.present = [false, false];
    this.stale = STALE_LIMIT;
    this.ready = false;
    this.flashOk = false;
    this.color = FALLBACK_COLOR;
    this.ramOk = [false, false];
    this.lastPacket = null;
    this.trace = [];
    this._boot("Cold");
    return this.snapshot();
  }

  configureHardware(config = {}) {
    if (config == null || typeof config !== "object" || Array.isArray(config)) {
      throw new TypeError("Hardware configuration must be an object");
    }
    const value = normalizeBootConfig({
      flashMode: this.flash.mode,
      flashColor: this.flash.color,
      flashBusy: this.flash.busy,
      flashSuspended: this.flash.suspended,
      psramAMode: this.psramA.mode,
      psramAScene: this.psramA.scene,
      psramBMode: this.psramB.mode,
      psramBScene: this.psramB.scene,
      ...config,
    });
    this.flash = {
      mode: value.flashMode,
      color: value.flashColor,
      busy: value.flashBusy,
      suspended: value.flashSuspended,
    };
    this.psramA = {mode: value.psramAMode, scene: value.psramAScene};
    this.psramB = {mode: value.psramBMode, scene: value.psramBScene};
    this._pushTrace("Preview hardware configuration updated");
    return this.snapshot();
  }

  warmReinitialize() {
    if (this.flash.busy || this.flash.suspended) {
      const reasons = [this.flash.busy ? "BUSY" : null, this.flash.suspended ? "SUS" : null].filter(Boolean);
      const result = {performed: false, blocked: reasons.join("+")};
      this._pushTrace(`Warm reinitialization blocked by flash ${result.blocked}`);
      return result;
    }
    this._pushTrace("Warm reinitialization accepted");
    this._boot("Warm");
    return {performed: true, blocked: null};
  }

  setFlashStatus({busy = this.flash.busy, suspended = this.flash.suspended} = {}) {
    const nextBusy = boolean(busy, "Flash BUSY");
    const nextSuspended = boolean(suspended, "Flash SUS");
    this.flash.busy = nextBusy;
    this.flash.suspended = nextSuspended;
    return {busy: this.flash.busy, suspended: this.flash.suspended};
  }

  _applyP1(action) {
    const size = (this.scene >> 8) & 3;
    const x = this.scene & 0xf;
    const y = (this.scene >> 4) & 0xf;
    switch (action) {
      case 0: this.scene |= 1 << 10; break;
      case 1: this.scene &= ~(1 << 10); break;
      case 2: this.scene ^= 1 << 11; break;
      case 3: this.scene = (this.scene & ~(3 << 8)) | (((size + 1) & 3) << 8); break;
      case 4: this.scene = (this.scene & ~0xf) | (x === 14 ? 1 : x + 1); break;
      case 5: this.scene = (this.scene & ~0xf) | (x === 1 ? 14 : x - 1); break;
      case 6: this.scene = (this.scene & ~(0xf << 4)) | ((y === 13 ? 1 : y + 1) << 4); break;
      case 7: this.scene = (this.scene & ~(0xf << 4)) | ((y === 1 ? 13 : y - 1) << 4); break;
      case 8: this.scene ^= 1 << 12; break;
      case 9: this.scene = (this.scene & ~0x1fff) | (DEFAULT_SCENE & 0x1fff); break;
      case 10: this.scene = (this.scene & ~0xff) | 0x78; break;
      case 11: this.scene = (this.scene & ~(3 << 8)) | (((size - 1) & 3) << 8); break;
      default: return false;
    }
    this.scene &= SCENE_MASK;
    return true;
  }

  _applyP2(action) {
    const speed = (this.scene >> 13) & 3;
    switch (action) {
      case 0: this.scene ^= 1 << 18; break;
      case 1: this.scene ^= 1 << 17; break;
      case 2: this.scene ^= 1 << 19; break;
      case 3: this.scene = (this.scene & ~(3 << 13)) | (((speed + 1) & 3) << 13); break;
      case 4: this.scene |= 1 << 16; break;
      case 5: this.scene &= ~(1 << 16); break;
      case 6: this.phase = (this.phase + 1) & 0xf; return false;
      case 7: this.phase = (this.phase - 1) & 0xf; return false;
      case 8: this.scene ^= 1 << 15; break;
      case 9:
        this.scene = (this.scene & 0x1fff) | (DEFAULT_SCENE & ~0x1fff);
        this.phase = 0;
        break;
      case 10: this.phase = 0; return false;
      case 11: this.scene = (this.scene & ~(3 << 13)) | (((speed - 1) & 3) << 13); break;
      default: return false;
    }
    this.scene &= SCENE_MASK;
    return true;
  }

  sendReport({raw0, raw1 = RAW_MASK, bitCount = 24} = {}) {
    const packet = gamepadPacket(raw0, raw1, bitCount);
    const sceneBefore = this.scene;
    const phaseBefore = this.phase;
    let sceneWritten = false;
    let warmReinitialize = null;

    if (!packet.accepted) {
      this.lastPacket = {...packet, sceneBefore, sceneAfter: this.scene, phaseBefore, phaseAfter: this.phase, sceneWritten, warmReinitialize};
      this._pushTrace(`Malformed ${packet.bitCount}-bit report discarded`);
      return copyPacket(this.lastPacket);
    }

    this.present = [packet.p1.present, packet.p2.present];
    this.stale = 0;
    if (!this.ready) {
      this._pushTrace(`${packet.bitCount}-bit report accepted while memory state was not READY; actions ignored`);
    } else if (packet.bitCount === 24 && packet.p1.select && packet.p2.select) {
      warmReinitialize = this.warmReinitialize();
    } else {
      if (packet.p1.present && packet.p1.action != null) sceneWritten = this._applyP1(packet.p1.action) || sceneWritten;
      if (packet.p2.present && packet.p2.action != null) sceneWritten = this._applyP2(packet.p2.action) || sceneWritten;
      if (sceneWritten) {
        this._pushTrace(`Controller report changed scene to 0x${this.scene.toString(16).padStart(5, "0")}; mirroring A then B`);
        this._mirrorScene();
      }
    }

    this.lastPacket = {
      ...packet,
      sceneBefore,
      sceneAfter: this.scene,
      phaseBefore,
      phaseAfter: this.phase,
      sceneWritten,
      warmReinitialize,
    };
    return copyPacket(this.lastPacket);
  }

  advanceFrames(count) {
    const frames = integer(count, "Frame count", 0, Number.MAX_SAFE_INTEGER);
    if (frames === 0) return this.snapshot();
    if (this.stale === STALE_LIMIT) {
      this.present = [false, false];
    } else {
      const untilLimit = STALE_LIMIT - this.stale;
      if (frames <= untilLimit) this.stale += frames;
      else {
        this.stale = STALE_LIMIT;
        this.present = [false, false];
      }
    }
    if (!(this.scene & (1 << 15))) {
      const step = ((this.scene >> 13) & 3) + 1;
      const distance = (step * (frames % 16)) & 0xf;
      this.phase = this.scene & (1 << 16) ? (this.phase + distance) & 0xf : (this.phase - distance) & 0xf;
    }
    return this.snapshot();
  }

  _pixelAt(x, y) {
    let pixel;
    if (y < 240) pixel = x < 320 ? 0x3f : 0x0f;
    else pixel = x < 320 ? 0x33 : 0x00;

    const size = (this.scene >> 8) & 3;
    const localX = x & 31;
    const localY = y & 31;
    const inCell = Boolean(this.scene & 0xf)
      && (x >> 5) === (this.scene & 0xf)
      && (y >> 5) === ((this.scene >> 4) & 0xf);
    const sizeMask = size === 3
      || (size === 2 && !(Boolean(localX & 16) && Boolean(localX & 8)) && !(Boolean(localY & 16) && Boolean(localY & 8)))
      || (size === 1 && !(localX & 16) && !(localY & 16))
      || (size === 0 && !(localX & 24) && !(localY & 24));
    const edgeThreshold = (size << 3) | 4;
    const cellEdge = !(localX >> 2) || localX >= edgeThreshold || !(localY >> 2) || localY >= edgeThreshold;
    const pattern = size === 0 ? Boolean(((x >> 2) ^ (y >> 2)) & 1) : Boolean(((x >> 3) ^ (y >> 3)) & 1);
    const objectPixel = inCell && sizeMask && (!(this.scene & (1 << 11)) || pattern)
      && (!(this.scene & (1 << 12)) || cellEdge);

    let waveA;
    let waveB;
    if (this.scene & (1 << 18)) {
      waveA = ((y >> 3) & 1) << 4
        | ((y >> 4) & 1) << 3
        | ((y >> 5) & 1) << 2
        | ((y >> 6) & 1) << 1
        | ((y >> 7) & 1);
      waveB = (x >> 3) & 31;
    } else {
      waveA = (x >> 3) & 31;
      waveB = (y >> 3) & 31;
    }
    const thick = (this.scene >> 19) & 1;
    const waveLevel = waveA ^ ((this.phase << 1) | thick);
    const wavePixel = x >= 16 && x < 624 && y >= 16 && y < 464
      && (waveB === waveLevel || (Boolean(thick) && waveB === (waveLevel ^ 1)));
    const inverseColor = this.color ^ 0x3f;
    if (wavePixel) pixel = this.scene & (1 << 17) ? this.color : inverseColor;
    if (objectPixel) pixel = this.scene & (1 << 10) ? inverseColor : this.color;

    if ((y >> 3) === 1) {
      switch (x >> 3) {
        case 1: pixel = this.flashOk ? 0x0c : 0x30; break;
        case 2: pixel = this.ramOk[0] ? 0x0c : 0x30; break;
        case 3: pixel = this.ramOk[1] ? 0x0c : 0x30; break;
        case 4: pixel = this.present[0] ? 0x0c : 0x15; break;
        case 5: pixel = this.present[1] ? 0x0c : 0x15; break;
        case 6: pixel = this.stale !== STALE_LIMIT ? 0x0c : 0x30; break;
        default: break;
      }
    }
    return pixel;
  }

  pixelAt(x, y) {
    return this._pixelAt(integer(x, "Pixel x", 0, PREVIEW_WIDTH - 1), integer(y, "Pixel y", 0, PREVIEW_HEIGHT - 1));
  }

  render(rgbaByteArray) {
    if (!ArrayBuffer.isView(rgbaByteArray) || rgbaByteArray.BYTES_PER_ELEMENT !== 1
        || rgbaByteArray.length !== PREVIEW_WIDTH * PREVIEW_HEIGHT * 4) {
      throw new RangeError(`RGBA buffer must be a byte array of length ${PREVIEW_WIDTH * PREVIEW_HEIGHT * 4}`);
    }
    let offset = 0;
    for (let y = 0; y < PREVIEW_HEIGHT; y += 1) {
      for (let x = 0; x < PREVIEW_WIDTH; x += 1) {
        const [red, green, blue] = colorRgb(this._pixelAt(x, y));
        rgbaByteArray[offset] = red;
        rgbaByteArray[offset + 1] = green;
        rgbaByteArray[offset + 2] = blue;
        rgbaByteArray[offset + 3] = 0xff;
        offset += 4;
      }
    }
    return rgbaByteArray;
  }

  snapshot() {
    return {
      top: PREVIEW_TOP,
      width: PREVIEW_WIDTH,
      height: PREVIEW_HEIGHT,
      ready: this.ready,
      bootCount: this.bootCount,
      scene: this.scene,
      phase: this.phase,
      color: this.color,
      flashOk: this.flashOk,
      ramOk: [...this.ramOk],
      ramOkA: this.ramOk[0],
      ramOkB: this.ramOk[1],
      present: [...this.present],
      presentP1: this.present[0],
      presentP2: this.present[1],
      stale: this.stale,
      fresh: this.stale !== STALE_LIMIT,
      flash: {...this.flash},
      psramA: {...this.psramA},
      psramB: {...this.psramB},
      lastPacket: copyPacket(this.lastPacket),
      trace: [...this.trace],
    };
  }
}

function detailValue(value) {
  if (typeof value === "number") return `0x${value.toString(16)}`;
  return JSON.stringify(value);
}

export function runPreviewChecks() {
  const checks = [];
  const collect = (name, test) => {
    try {
      const result = test();
      const pass = result === true || result?.pass === true;
      checks.push({name, pass, detail: typeof result?.detail === "string" ? result.detail : pass ? "passed" : "claim was false"});
    } catch (error) {
      checks.push({name, pass: false, detail: error instanceof Error ? error.message : String(error)});
    }
  };
  const equal = (name, actual, expected) => collect(name, () => {
    const value = actual();
    return {pass: Object.is(value, expected), detail: `expected ${detailValue(expected)}, got ${detailValue(value)}`};
  });
  const predicate = (name, test, detail) => collect(name, () => ({pass: Boolean(test()), detail}));

  equal("Timing: 59.94048 Hz frame rate", () => Number(PREVIEW_FRAME_HZ.toFixed(5)), 59.94048);

  equal("Base: top-left corner is white", () => new PreviewModel().pixelAt(0, 0), 0x3f);
  equal("Base: top-right corner is cyan", () => new PreviewModel().pixelAt(639, 0), 0x0f);
  equal("Base: bottom-left corner is magenta", () => new PreviewModel().pixelAt(0, 479), 0x33);
  equal("Base: bottom-right corner is black", () => new PreviewModel().pixelAt(639, 479), 0x00);

  equal("CRC: default scene record is 0x36", () => sceneCrc(DEFAULT_SCENE), 0x36);

  predicate("Healthy boot: valid flash accepts color 0x2a", () => {
    const state = new PreviewModel().snapshot();
    return state.flashOk && state.color === DEFAULT_FLASH_COLOR;
  }, "flash must be accepted with color 0x2a");
  predicate("Healthy boot: both default PSRAM mirrors verify", () => {
    const state = new PreviewModel().snapshot();
    return state.ramOkA && state.ramOkB && state.psramA.scene === DEFAULT_SCENE && state.psramB.scene === DEFAULT_SCENE;
  }, "both mirrors must contain and verify the default scene");

  predicate("Recovery: valid B has priority over different valid A", () => {
    const state = new PreviewModel({psramAScene: 0x2468a, psramBScene: 0x13579}).snapshot();
    return state.scene === 0x13579 && state.psramA.scene === 0x13579 && state.psramB.scene === 0x13579;
  }, "B scene 0x13579 must be selected and mirrored");
  equal("Recovery: invalid B falls back to valid A", () => new PreviewModel({
    psramAScene: 0x2468a,
    psramBMode: "corrupt",
    psramBScene: 0x13579,
  }).scene, 0x2468a);
  equal("Recovery: two invalid memories choose default", () => new PreviewModel({
    psramAMode: "corrupt",
    psramAScene: 0x2468a,
    psramBMode: "absent",
  }).scene, DEFAULT_SCENE);
  predicate("Recovery: failed memories still reach READY", () => new PreviewModel({
    psramAMode: "absent",
    psramBMode: "stuck-low",
  }).ready, "READY must not be blocked by unavailable memories");
  predicate("Recovery: failed mirror verification remains visible", () => {
    const state = new PreviewModel({psramBMode: "readonly-valid"}).snapshot();
    return state.ready && state.ramOkA && !state.ramOkB;
  }, "readonly PSRAM B must remain failed after mirror verification");
  equal("Recovery: absent flash selects fallback color", () => new PreviewModel({flashMode: "absent"}).color, FALLBACK_COLOR);
  predicate("Recovery: absent flash still reaches READY", () => new PreviewModel({flashMode: "absent"}).ready,
    "READY must not be blocked by absent flash");
  predicate("Recovery: inconsistent double flash read is rejected", () => {
    const state = new PreviewModel({flashMode: "inconsistent"}).snapshot();
    return !state.flashOk && state.color === FALLBACK_COLOR;
  }, "inconsistent reads must clear flash OK and select fallback");

  const expectedP1 = [
    0x32678, 0x32278, 0x32a78, 0x32378,
    0x32279, 0x32277, 0x32288, 0x32268,
    0x33278, 0x32278, 0x32278, 0x32178,
  ];
  for (let bit = 0; bit < 12; bit += 1) {
    equal(`Controller 1: action bit ${bit} (${BUTTON_BY_BIT.get(bit).name})`, () => {
      const model = new PreviewModel();
      model.sendReport({raw0: 1 << bit, bitCount: 12});
      return model.scene;
    }, expectedP1[bit]);
  }

  const expectedP2 = [
    0x72278, 0x12278, 0xb2278, 0x34278,
    0x32278, 0x22278, 0x32278, 0x32278,
    0x3a278, 0x32278, 0x32278, 0x30278,
  ];
  for (let bit = 0; bit < 12; bit += 1) {
    predicate(`Controller 2: action bit ${bit} (${BUTTON_BY_BIT.get(bit).name})`, () => {
      const model = new PreviewModel();
      model.sendReport({raw0: 0, raw1: 1 << bit, bitCount: 24});
      const phaseOk = bit === 6 ? model.phase === 1 : bit === 7 ? model.phase === 15 : true;
      return model.scene === expectedP2[bit] && phaseOk;
    }, `expected scene ${detailValue(expectedP2[bit])}${bit === 6 ? " and phase 1" : bit === 7 ? " and phase 15" : ""}`);
  }

  equal("Transport: simultaneous P1 bit 2 and P2 bit 0", () => {
    const model = new PreviewModel();
    model.sendReport({raw0: 1 << 2, raw1: 1, bitCount: 24});
    return model.scene;
  }, 0x72a78);
  predicate("Transport: multiple buttons choose smallest action bit", () => {
    const model = new PreviewModel();
    const packet = model.sendReport({raw0: (1 << 11) | 1, bitCount: 12});
    return packet.p1.action === 0 && model.scene === 0x32678;
  }, "bit 0 must win over bit 11");
  predicate("Transport: 12-bit report marks only P1 present", () => {
    const model = new PreviewModel();
    model.sendReport({raw0: 0, raw1: 0, bitCount: 12});
    return model.present[0] && !model.present[1];
  }, "P1 must be present and P2 absent");
  predicate("Transport: 24-bit report is P2 then P1", () => {
    const model = new PreviewModel();
    const packet = model.sendReport({raw0: 0x123, raw1: 0xabc, bitCount: 24});
    return model.present[0] && model.present[1] && packet.serial === "101010111100000100100011";
  }, "both pads must be present and serialize 0xabc before 0x123");
  predicate("Transport: all-ones words mean absent", () => {
    const model = new PreviewModel();
    model.sendReport({raw0: RAW_MASK, raw1: RAW_MASK, bitCount: 24});
    return !model.present[0] && !model.present[1] && model.stale === 0;
  }, "both controllers must be absent while the accepted report remains fresh");
  predicate("Transport: malformed report changes no modeled state", () => {
    const model = new PreviewModel({psramAMode: "absent", psramBMode: "valid", psramBScene: 0x13579});
    model.sendReport({raw0: 0, raw1: 0, bitCount: 24});
    const before = model.snapshot();
    model.sendReport({raw0: 1, raw1: 1, bitCount: 13});
    const after = model.snapshot();
    return before.scene === after.scene && before.phase === after.phase
      && before.stale === after.stale && JSON.stringify(before.present) === JSON.stringify(after.present)
      && before.bootCount === after.bootCount && JSON.stringify(before.psramA) === JSON.stringify(after.psramA)
      && JSON.stringify(before.psramB) === JSON.stringify(after.psramB);
  }, "scene, phase, presence, freshness, boot count, and memories must remain unchanged");
  predicate("Transport: presence survives frame 127 and expires on 128", () => {
    const model = new PreviewModel();
    model.sendReport({raw0: 0, raw1: 0, bitCount: 24});
    model.advanceFrames(127);
    const at127 = model.present[0] && model.present[1] && model.stale === 127;
    model.advanceFrames(1);
    return at127 && !model.present[0] && !model.present[1] && model.stale === 127;
  }, "presence must clear only on the frame after stale reaches 127");
  predicate("Warm reset: idle dual SELECT reinitializes", () => {
    const model = new PreviewModel();
    const before = model.bootCount;
    const packet = model.sendReport({raw0: 0x200, raw1: 0x200, bitCount: 24});
    return model.bootCount === before + 1 && packet.warmReinitialize?.performed && model.ready;
  }, "dual SELECT must perform one warm boot");
  predicate("Warm reset: BUSY blocks reinitialization", () => {
    const model = new PreviewModel({flashBusy: true});
    const before = model.bootCount;
    const packet = model.sendReport({raw0: 0x200, raw1: 0x200, bitCount: 24});
    return model.bootCount === before && !packet.warmReinitialize?.performed && packet.warmReinitialize?.blocked === "BUSY";
  }, "BUSY must leave boot count unchanged");
  predicate("Warm reset: SUS blocks reinitialization", () => {
    const model = new PreviewModel({flashSuspended: true});
    const before = model.bootCount;
    const packet = model.sendReport({raw0: 0x200, raw1: 0x200, bitCount: 24});
    return model.bootCount === before && !packet.warmReinitialize?.performed && packet.warmReinitialize?.blocked === "SUS";
  }, "SUS must leave boot count unchanged");

  for (let size = 0; size < 4; size += 1) {
    predicate(`Rendering: object size ${size} has ${(size + 1) * 8}-pixel extent`, () => {
      const extent = (size + 1) * 8;
      const scene = 1 | (1 << 4) | (size << 8);
      const model = new PreviewModel({psramBScene: scene});
      return model.pixelAt(32 + extent - 1, 32 + extent - 1) === DEFAULT_FLASH_COLOR
        && model.pixelAt(32 + extent, 32 + extent - 1) === 0x3f;
    }, "last in-bounds pixel must be colored and first out-of-bounds pixel must be background");
  }
  predicate("Rendering: 8x8 pattern parity fixture", () => {
    const model = new PreviewModel({psramBScene: 1 | (1 << 4) | (1 << 11)});
    model.sendReport({raw0: 0, raw1: 1 << 6, bitCount: 24});
    return model.pixelAt(36, 32) === DEFAULT_FLASH_COLOR && model.pixelAt(32, 32) === 0x3f;
  }, "x[2] XOR y[2] must show at (36,32) and gap at (32,32)");
  predicate("Rendering: thin and thick wave row fixture", () => {
    const model = new PreviewModel({psramBScene: (14 | (13 << 4) | (1 << 17))});
    model.sendReport({raw0: 0, raw1: 1 << 6, bitCount: 24});
    const thin = model.pixelAt(80, 64) === DEFAULT_FLASH_COLOR && model.pixelAt(80, 72) === 0x3f;
    model.sendReport({raw0: 0, raw1: 1 << 2, bitCount: 24});
    return thin && model.pixelAt(80, 64) === DEFAULT_FLASH_COLOR && model.pixelAt(80, 72) === DEFAULT_FLASH_COLOR;
  }, "phase 1 thin row and both thick rows must match RTL");
  predicate("Rendering: wave orientation fixture", () => {
    const model = new PreviewModel({psramBScene: (14 | (13 << 4) | (1 << 17))});
    model.sendReport({raw0: 0, raw1: 1 << 6, bitCount: 24});
    const gap = model.pixelAt(128, 72) === 0x3f;
    model.sendReport({raw0: 0, raw1: 1, bitCount: 24});
    return gap && model.pixelAt(128, 72) === DEFAULT_FLASH_COLOR;
  }, "orientation must turn the non-oriented gap into a wave pixel");
  predicate("Rendering: six status blocks compose correctly", () => {
    const model = new PreviewModel({psramBMode: "readonly-valid"});
    model.sendReport({raw0: RAW_MASK, raw1: 0, bitCount: 24});
    const expected = [0x0c, 0x0c, 0x30, 0x15, 0x0c, 0x0c];
    return expected.every((color, index) => model.pixelAt((index + 1) * 8, 8) === color);
  }, "expected flash/A good, B failed, P1 absent, P2 present, report fresh");

  return checks;
}

export function mountPreview({log = () => {}} = {}) {
  if (typeof log !== "function") throw new TypeError("Preview logger must be a function");
  if (typeof document === "undefined") return null;
  const panel = document.getElementById("panel-preview");
  if (!panel) return null;
  const byId = id => document.getElementById(id);
  const ids = [
    "preview-canvas", "preview-pixel", "preview-animate", "preview-step-frame",
    "preview-reset", "preview-run-checks", "preview-flash-mode", "preview-flash-color",
    "preview-flash-busy", "preview-flash-suspended", "preview-psram-a-mode",
    "preview-psram-a-scene", "preview-psram-b-mode", "preview-psram-b-scene",
    "preview-cold-boot", "preview-warm-reinit", "preview-pad0-connected",
    "preview-pad0-raw", "preview-pad1-connected", "preview-pad1-raw",
    "preview-report-width", "preview-release-after-send", "preview-send-report",
    "preview-release-buttons", "preview-expire-presence", "preview-dual-select",
    "preview-manual-p1", "preview-manual-p2", "preview-manual-bits",
    "preview-manual-inject", "preview-gamepad-scan", "preview-gamepad-p1",
    "preview-gamepad-p2", "preview-gamepad-live", "preview-browser-gamepads",
    "preview-state", "preview-packet", "preview-trace", "preview-tests",
  ];
  const elements = Object.fromEntries(ids.map(id => [id, byId(id)]));
  const missing = ids.filter(id => !elements[id]);
  if (missing.length) throw new Error("Preview UI is missing: " + missing.join(", "));

  const model = new PreviewModel();
  const held = [new Set(), new Set()];
  const assignments = [null, null];
  let detectedGamepads = [];
  let gamepadMessage = "";
  let lastUiError = "";
  let checksHaveRun = false;
  let animationRequest = null;
  let lastTimestamp = null;
  let frameAccumulator = 0;

  const canvas = elements["preview-canvas"];
  const context = canvas.getContext("2d", {alpha: false});
  const image = context ? context.createImageData(PREVIEW_WIDTH, PREVIEW_HEIGHT) : null;
  if (context) context.imageSmoothingEnabled = false;

  function hex(value, width) {
    return "0x" + value.toString(16).padStart(width, "0");
  }

  function parseInput(element, name, minimum, maximum) {
    const source = String(element.value).trim();
    if (!source) throw new RangeError(name + " is required");
    if (!/^(?:0[xX][0-9a-fA-F]+|[0-9]+)$/.test(source)) {
      throw new RangeError(name + " must use decimal or 0x hexadecimal notation");
    }
    const value = Number(source);
    return integer(value, name, minimum, maximum);
  }

  function bootConfig() {
    return {
      flashMode: elements["preview-flash-mode"].value,
      flashColor: parseInput(elements["preview-flash-color"], "Flash color", 0, 0x3f),
      flashBusy: elements["preview-flash-busy"].checked,
      flashSuspended: elements["preview-flash-suspended"].checked,
      psramAMode: elements["preview-psram-a-mode"].value,
      psramAScene: parseInput(elements["preview-psram-a-scene"], "PSRAM A scene", 0, SCENE_MASK),
      psramBMode: elements["preview-psram-b-mode"].value,
      psramBScene: parseInput(elements["preview-psram-b-scene"], "PSRAM B scene", 0, SCENE_MASK),
    };
  }

  function virtualRaw(index) {
    return elements["preview-pad" + index + "-connected"].checked
      ? rawFromButtons(held[index])
      : RAW_MASK;
  }

  function updateVirtualControls() {
    for (let index = 0; index < 2; index += 1) {
      elements["preview-pad" + index + "-raw"].textContent = hex(virtualRaw(index), 3);
    }
    panel.querySelectorAll("[data-preview-pad][data-preview-button]").forEach(button => {
      const index = Number(button.dataset.previewPad);
      button.setAttribute("aria-pressed", String(held[index]?.has(button.dataset.previewButton) || false));
    });
  }

  function releaseVirtualButtons() {
    held[0].clear();
    held[1].clear();
    updateVirtualControls();
  }

  function currentGamepads() {
    if (typeof navigator === "undefined" || typeof navigator.getGamepads !== "function") return null;
    try {
      const value = navigator.getGamepads();
      return Array.from(value || []).filter(Boolean);
    } catch (error) {
      gamepadMessage = "Browser Gamepad API unavailable: "
        + (error instanceof Error ? error.message : String(error));
      return null;
    }
  }

  function gamepadOption(pad) {
    const option = document.createElement("option");
    option.value = String(pad.index);
    option.textContent = "#" + pad.index + " " + (pad.id || "unnamed")
      + " (" + (pad.mapping || "unmapped") + ")";
    return option;
  }

  function fillAssignmentSelect(index) {
    const select = elements["preview-gamepad-p" + (index + 1)];
    select.replaceChildren();
    const none = document.createElement("option");
    none.value = "";
    none.textContent = "none";
    select.append(none);
    for (const pad of detectedGamepads) select.append(gamepadOption(pad));
    select.value = assignments[index] == null ? "" : String(assignments[index]);
    if (select.value === "" && assignments[index] != null) assignments[index] = null;
  }

  function renderBrowserGamepads() {
    const output = elements["preview-browser-gamepads"];
    const current = currentGamepads();
    if (current == null) {
      output.textContent = "Browser Gamepad API unavailable in this browser/context.";
      return;
    }
    const currentByIndex = new Map(current.map(pad => [pad.index, pad]));
    const knownByIndex = new Map(detectedGamepads.map(pad => [pad.index, pad]));
    for (const pad of current) knownByIndex.set(pad.index, pad);
    for (const assignment of assignments) {
      if (assignment != null && !knownByIndex.has(assignment)) {
        knownByIndex.set(assignment, {index: assignment, id: "unavailable", mapping: ""});
      }
    }
    const lines = [];
    if (gamepadMessage) lines.push(gamepadMessage);
    for (const index of [...knownByIndex.keys()].sort((left, right) => left - right)) {
      const pad = currentByIndex.get(index);
      const known = knownByIndex.get(index);
      const logical = assignments.flatMap((value, logicalIndex) =>
        value === index ? ["P" + (logicalIndex + 1)] : []).join("+") || "unassigned";
      if (!pad) {
        lines.push("#" + index + " " + (known.id || "unnamed") + " | "
          + (known.mapping || "unmapped") + " | unavailable | raw 0xfff"
          + " | pressed none | " + logical);
        continue;
      }
      try {
        const raw = browserGamepadRaw(pad);
        const summary = summarizeGamepad(raw);
        lines.push("#" + index + " " + (pad.id || "unnamed") + " | "
          + (pad.mapping || "unmapped") + " | raw " + hex(raw, 3)
          + " | pressed " + (summary.buttons.join(", ") || "none") + " | " + logical);
      } catch (error) {
        lines.push("#" + index + " " + (pad.id || "unnamed") + " | decode error: " + error.message);
      }
    }
    if (!lines.length) lines.push("No browser gamepads detected. Use Scan browser gamepads.");
    output.textContent = lines.join("\n");
  }

  function snapshotForDisplay() {
    const state = model.snapshot();
    return {
      ...state,
      frameHz: Number(PREVIEW_FRAME_HZ.toFixed(5)),
      scene: hex(state.scene, 5),
      phase: hex(state.phase, 1),
      color: hex(state.color, 2),
      psramA: {...state.psramA, scene: hex(state.psramA.scene, 5)},
      psramB: {...state.psramB, scene: hex(state.psramB.scene, 5)},
    };
  }

  function packetForDisplay() {
    const packet = model.lastPacket;
    if (!packet) return "No packet injected.";
    return JSON.stringify({
      length: packet.bitCount,
      accepted: packet.accepted,
      order: packet.order,
      serial: packet.serial,
      p1: {
        raw: hex(packet.p1.raw, 3),
        present: packet.p1.present,
        actionBit: packet.p1.actionBit,
        action: packet.p1.actionName,
        buttons: packet.p1.buttons,
      },
      p2: {
        raw: hex(packet.p2.raw, 3),
        present: packet.p2.present,
        actionBit: packet.p2.actionBit,
        action: packet.p2.actionName,
        buttons: packet.p2.buttons,
      },
      sceneBefore: hex(packet.sceneBefore, 5),
      sceneAfter: hex(packet.sceneAfter, 5),
      phaseBefore: packet.phaseBefore,
      phaseAfter: packet.phaseAfter,
      sceneWritten: packet.sceneWritten,
      warmReinitialize: packet.warmReinitialize,
    }, null, 2);
  }

  function renderCanvas() {
    if (!context || !image) {
      elements["preview-pixel"].textContent = "Canvas 2D is unavailable.";
      return;
    }
    model.render(image.data);
    context.putImageData(image, 0, 0);
  }

  function renderDiagnostics({canvasToo = true} = {}) {
    updateVirtualControls();
    if (canvasToo) renderCanvas();
    elements["preview-state"].textContent = JSON.stringify(snapshotForDisplay(), null, 2);
    elements["preview-packet"].textContent = (lastUiError ? "ERROR: " + lastUiError + "\n\n" : "")
      + packetForDisplay();
    elements["preview-trace"].textContent = model.trace.length ? model.trace.join("\n") : "No trace.";
    renderBrowserGamepads();
    if (!checksHaveRun) elements["preview-tests"].textContent = "Checks not run.";
  }

  function perform(label, operation, options) {
    try {
      const result = operation();
      lastUiError = "";
      renderDiagnostics(options);
      if (label) log("Preview: " + label, result);
      return result;
    } catch (error) {
      lastUiError = error instanceof Error ? error.message : String(error);
      renderDiagnostics({canvasToo: false});
      log("Preview ERROR: " + lastUiError);
      return null;
    }
  }

  function showChecks() {
    const checks = runPreviewChecks();
    const passed = checks.filter(check => check.pass).length;
    checksHaveRun = true;
    elements["preview-tests"].textContent = passed + "/" + checks.length + " checks passed\n"
      + checks.map(check => (check.pass ? "PASS " : "FAIL ") + check.name + ": " + check.detail).join("\n");
    log("Preview checks: " + passed + "/" + checks.length);
    return checks;
  }

  function scanGamepads() {
    const pads = currentGamepads();
    if (pads == null) {
      detectedGamepads = [];
      assignments[0] = null;
      assignments[1] = null;
      gamepadMessage = "Browser Gamepad API unavailable in this browser/context.";
    } else {
      detectedGamepads = pads;
      const presentIndexes = new Set(pads.map(pad => pad.index));
      for (let index = 0; index < 2; index += 1) {
        if (assignments[index] != null && !presentIndexes.has(assignments[index])) assignments[index] = null;
      }
      gamepadMessage = pads.length
        ? "Detected " + pads.length + " physical browser gamepad" + (pads.length === 1 ? "." : "s.")
        : "No browser gamepads detected.";
    }
    fillAssignmentSelect(0);
    fillAssignmentSelect(1);
    renderBrowserGamepads();
    log("Preview: " + gamepadMessage);
  }

  function setAssignment(index) {
    const select = elements["preview-gamepad-p" + (index + 1)];
    const value = select.value === "" ? null : integer(Number(select.value), "Gamepad index", 0, Number.MAX_SAFE_INTEGER);
    assignments[index] = value;
    const other = 1 - index;
    if (value != null && assignments[other] === value) {
      assignments[other] = null;
      elements["preview-gamepad-p" + (other + 1)].value = "";
      gamepadMessage = "Gamepad #" + value + " reassigned to P" + (index + 1)
        + "; duplicate P" + (other + 1) + " assignment cleared.";
      log("Preview: " + gamepadMessage);
    }
    renderBrowserGamepads();
  }

  function assignedRaws() {
    const pads = currentGamepads();
    if (pads == null) return [RAW_MASK, RAW_MASK];
    const byIndex = new Map(pads.map(pad => [pad.index, pad]));
    return assignments.map(index => {
      const pad = index == null ? null : byIndex.get(index);
      if (!pad) return RAW_MASK;
      try {
        return browserGamepadRaw(pad);
      } catch (_error) {
        return RAW_MASK;
      }
    });
  }

  function resetControls() {
    elements["preview-animate"].checked = true;
    elements["preview-flash-mode"].value = "valid";
    elements["preview-flash-color"].value = "0x2a";
    elements["preview-flash-busy"].checked = false;
    elements["preview-flash-suspended"].checked = false;
    elements["preview-psram-a-mode"].value = "valid";
    elements["preview-psram-a-scene"].value = "0x32278";
    elements["preview-psram-b-mode"].value = "valid";
    elements["preview-psram-b-scene"].value = "0x32278";
    elements["preview-pad0-connected"].checked = true;
    elements["preview-pad1-connected"].checked = true;
    elements["preview-report-width"].value = "24";
    elements["preview-release-after-send"].checked = true;
    elements["preview-manual-p1"].value = "0x000";
    elements["preview-manual-p2"].value = "0x000";
    elements["preview-manual-bits"].value = "24";
    elements["preview-gamepad-live"].checked = false;
    gamepadMessage = "Live physical stream disabled.";
    assignments[0] = null;
    assignments[1] = null;
    elements["preview-gamepad-p1"].value = "";
    elements["preview-gamepad-p2"].value = "";
    frameAccumulator = 0;
    releaseVirtualButtons();
  }

  panel.querySelectorAll("[data-preview-pad][data-preview-button]").forEach(button => {
    button.addEventListener("click", () => {
      const index = integer(Number(button.dataset.previewPad), "Virtual controller index", 0, 1);
      const name = button.dataset.previewButton;
      if (!BUTTON_BY_NAME.has(name)) return;
      if (held[index].has(name)) held[index].delete(name);
      else held[index].add(name);
      updateVirtualControls();
    });
  });
  for (let index = 0; index < 2; index += 1) {
    elements["preview-pad" + index + "-connected"].addEventListener("change", updateVirtualControls);
  }

  elements["preview-step-frame"].addEventListener("click", () =>
    perform("advanced one modeled frame", () => model.advanceFrames(1)));
  elements["preview-reset"].addEventListener("click", () => perform("preview reset", () => {
    resetControls();
    checksHaveRun = false;
    model.coldBoot(bootConfig());
    return model.snapshot();
  }));
  elements["preview-run-checks"].addEventListener("click", showChecks);
  elements["preview-cold-boot"].addEventListener("click", () =>
    perform("cold boot", () => model.coldBoot(bootConfig())));
  elements["preview-warm-reinit"].addEventListener("click", () => perform("warm reinitialization", () => {
    return model.warmReinitialize();
  }));

  const faultUpdates = {
    "preview-flash-mode": () => ({flashMode: elements["preview-flash-mode"].value}),
    "preview-flash-color": () => ({
      flashColor: parseInput(elements["preview-flash-color"], "Flash color", 0, 0x3f),
    }),
    "preview-flash-busy": () => ({flashBusy: elements["preview-flash-busy"].checked}),
    "preview-flash-suspended": () => ({
      flashSuspended: elements["preview-flash-suspended"].checked,
    }),
    "preview-psram-a-mode": () => ({psramAMode: elements["preview-psram-a-mode"].value}),
    "preview-psram-a-scene": () => ({
      psramAScene: parseInput(elements["preview-psram-a-scene"], "PSRAM A scene", 0, SCENE_MASK),
    }),
    "preview-psram-b-mode": () => ({psramBMode: elements["preview-psram-b-mode"].value}),
    "preview-psram-b-scene": () => ({
      psramBScene: parseInput(elements["preview-psram-b-scene"], "PSRAM B scene", 0, SCENE_MASK),
    }),
  };
  for (const [id, update] of Object.entries(faultUpdates)) {
    elements[id].addEventListener("change", () => perform(
      "hardware fault control updated",
      () => model.configureHardware(update()),
      {canvasToo: false},
    ));
  }

  elements["preview-send-report"].addEventListener("click", () => perform("virtual report sent", () => {
    const packet = model.sendReport({
      raw0: virtualRaw(0),
      raw1: virtualRaw(1),
      bitCount: integer(Number(elements["preview-report-width"].value), "Report width", 0, 31),
    });
    if (elements["preview-release-after-send"].checked) releaseVirtualButtons();
    return packet;
  }));
  elements["preview-release-buttons"].addEventListener("click", () => {
    releaseVirtualButtons();
    lastUiError = "";
    renderDiagnostics({canvasToo: false});
  });
  elements["preview-expire-presence"].addEventListener("click", () =>
    perform("advanced exactly 128 frames", () => model.advanceFrames(128)));
  elements["preview-dual-select"].addEventListener("click", () =>
    perform("dual SELECT report sent", () =>
      model.sendReport({raw0: 0x200, raw1: 0x200, bitCount: 24})));
  elements["preview-manual-inject"].addEventListener("click", () =>
    perform("manual packet injected", () => model.sendReport({
      raw0: parseInput(elements["preview-manual-p1"], "Manual P1 word", 0, RAW_MASK),
      raw1: parseInput(elements["preview-manual-p2"], "Manual P2 word", 0, RAW_MASK),
      bitCount: parseInput(elements["preview-manual-bits"], "Manual packet length", 0, 31),
    })));

  elements["preview-gamepad-scan"].addEventListener("click", scanGamepads);
  elements["preview-gamepad-p1"].addEventListener("change", () => setAssignment(0));
  elements["preview-gamepad-p2"].addEventListener("change", () => setAssignment(1));
  elements["preview-gamepad-live"].addEventListener("change", () => {
    frameAccumulator = 0;
    gamepadMessage = elements["preview-gamepad-live"].checked
      ? "Live physical stream enabled: one 24-bit report per modeled frame."
      : "Live physical stream disabled.";
    renderBrowserGamepads();
  });

  canvas.addEventListener("pointermove", event => {
    const bounds = canvas.getBoundingClientRect();
    const x = Math.floor((event.clientX - bounds.left) * PREVIEW_WIDTH / bounds.width);
    const y = Math.floor((event.clientY - bounds.top) * PREVIEW_HEIGHT / bounds.height);
    if (x < 0 || x >= PREVIEW_WIDTH || y < 0 || y >= PREVIEW_HEIGHT) return;
    const color = model.pixelAt(x, y);
    const [red, green, blue] = colorRgb(color);
    elements["preview-pixel"].textContent = "x " + x + ", y " + y + ", color "
      + hex(color, 2) + ", RGB(" + red + ", " + green + ", " + blue + ")";
  });
  canvas.addEventListener("pointerleave", () => {
    elements["preview-pixel"].textContent = "Move over the canvas to inspect a pixel.";
  });

  function animationFrame(timestamp) {
    animationRequest = requestAnimationFrame(animationFrame);
    if (!panel.classList.contains("active")) {
      lastTimestamp = timestamp;
      frameAccumulator = 0;
      return;
    }
    if (lastTimestamp == null) lastTimestamp = timestamp;
    const interval = 1000 / PREVIEW_FRAME_HZ;
    const elapsed = Math.min(Math.max(0, timestamp - lastTimestamp), interval * 4);
    lastTimestamp = timestamp;
    const running = elements["preview-animate"].checked || elements["preview-gamepad-live"].checked;
    if (!running) {
      frameAccumulator = 0;
      return;
    }
    frameAccumulator += elapsed;
    const frames = Math.min(4, Math.floor(frameAccumulator / interval));
    if (!frames) return;
    frameAccumulator -= frames * interval;
    try {
      for (let frame = 0; frame < frames; frame += 1) {
        if (elements["preview-gamepad-live"].checked) {
          const [raw0, raw1] = assignedRaws();
          model.sendReport({raw0, raw1, bitCount: 24});
        }
        model.advanceFrames(1);
      }
      lastUiError = "";
      renderDiagnostics();
    } catch (error) {
      elements["preview-gamepad-live"].checked = false;
      lastUiError = error instanceof Error ? error.message : String(error);
      renderDiagnostics({canvasToo: false});
      log("Preview live stream disabled after error: " + lastUiError);
    }
  }

  resetControls();
  renderDiagnostics();
  if (typeof requestAnimationFrame === "function") animationRequest = requestAnimationFrame(animationFrame);
  else {
    gamepadMessage = "Animation timing is unavailable in this browser/context.";
    renderBrowserGamepads();
  }
  log("Preview behavioral reference model ready");
  return {
    model,
    render: renderDiagnostics,
    scanGamepads,
    destroy() {
      if (animationRequest != null && typeof cancelAnimationFrame === "function") {
        cancelAnimationFrame(animationRequest);
      }
    },
  };
}

// SPDX-License-Identifier: Apache-2.0
import {decodeBase64, encodeBase64, integer, patchConfig, projectName, remotePath} from "./config.js";
import {WebSerialTransport} from "./transport.js";

const textEncoder = new TextEncoder();

async function sha256(bytes) {
  if (!globalThis.crypto?.subtle) throw new Error("Web Crypto SHA-256 is unavailable");
  const digest = new Uint8Array(await globalThis.crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("");
}
const MAX_BACKUP_FILES = 256;
const MAX_BACKUP_BYTES = 32 * 1024 * 1024;
const SAFE_RESTORE = ["/config.ini", "/bitstreams/", "/shuttles/", "/examples/", "/logs/", "/user/"];

function jsonLiteral(value) { return JSON.stringify(value); }

function parseReply(output) {
  const lines = String(output).split(/\r?\n/).filter(line => line.startsWith("__TT_JSON__"));
  if (!lines.length) throw new Error("Board reply did not contain companion JSON");
  return JSON.parse(lines.at(-1).slice(11));
}

function allowedRestore(path) {
  return SAFE_RESTORE.some(root => root.endsWith("/") ? path.startsWith(root) : path === root);
}

export class DeviceSession {
  constructor(name, onState = () => {}, onData = () => {}) {
    this.name = name;
    this.onState = onState;
    this.payloads = new Set();
    this.info = null;
    this.transport = new WebSerialTransport(onData, error => this.closed(error?.resetConfirmed ? null : error));
  }

  get connected() { return this.transport.connected; }

  state(status, detail = this.info) { this.onState({name: this.name, status, detail}); }

  closed(error = null) {
    this.info = null;
    this.payloads.clear();
    this.state("disconnected", error ? {error: error.message} : null);
  }

  async connect() {
    this.state("connecting", null);
    try {
      await this.transport.connect();
      const response = await fetch("payloads/bridge.py", {cache: "no-store"});
      if (!response.ok) throw new Error("Unable to load board bridge payload");
      await this.transport.execute(await response.text(), 30000);
      this.info = await this.call("cp_probe()", 15000);
      this.state("connected");
      return this.info;
    } catch (error) {
      let cleanup = null;
      try { await this.transport.disconnect(); } catch (failure) { cleanup = failure; }
      this.closed();
      if (cleanup) throw new AggregateError([error, cleanup], `Board connection and cleanup failed: ${error.message}; ${cleanup.message}`);
      throw error;
    }
  }

  async disconnect() {
    let safety = null;
    if (this.connected) try { await this.safe(); } catch (error) { safety = error; }
    try { await this.transport.disconnect(); }
    catch (cleanup) {
      this.closed();
      if (safety) throw new AggregateError([safety, cleanup], `Board SAFE request and disconnect failed: ${safety.message}; ${cleanup.message}`);
      throw cleanup;
    }
    this.closed();
    if (safety) throw safety;
  }

  async call(expression, timeout = 15000) {
    return parseReply(await this.transport.execute(`cp_json(${expression})`, timeout));
  }

  async callBinary(expression, bytes, timeout = 180000) {
    return parseReply(await this.transport.executeBinary(`cp_json(${expression})`, bytes, timeout));
  }

  async installPayload(name) {
    if (this.payloads.has(name)) return;
    const response = await fetch(`payloads/${name}.py`, {cache: "no-store"});
    if (!response.ok) throw new Error(`Unable to load ${name} payload`);
    const bytes = textEncoder.encode(await response.text());
    const path = `/tmp/tt-companion-${name}.py`;
    await this.upload(path, bytes, 60000);
    await this.transport.execute(`exec(open(${jsonLiteral(path)}).read(),globals())`, 30000);
    await this.call(`cp_remove(${jsonLiteral(path)})`);
    this.payloads.add(name);
  }

  safe() { return this.call("cp_safe()"); }
  release() { return this.call("cp_release()"); }
  probe() { return this.call("cp_probe()").then(value => (this.info = value)); }
  projects() { return this.call("cp_projects()"); }
  enable(name, clock = 0) { return this.call(`cp_enable(${jsonLiteral(projectName(name))},${integer(clock, "Clock", 0, 500_000_000)})`, 30000); }
  clock(hz) { return this.call(`cp_clock(${integer(hz, "Clock", 0, 500_000_000)})`); }
  tick(count) { return this.call(`cp_tick(${integer(count, "Ticks", 1, 100000)})`); }
  reset(held) { return this.call(`cp_reset(${held ? "True" : "False"})`); }
  io(ui, uio, oe) { return this.call(`cp_io(${integer(ui, "ui_in", 0, 255)},${integer(uio, "uio", 0, 255)},${integer(oe, "uio_oe", 0, 255)})`); }
  ports() { return this.call("cp_ports()"); }
  hil(source, timeout = 60000) { return this.call(`cp_hil(${jsonLiteral(String(source))})`, timeout); }
  factoryTest() { return this.call("cp_factory_test()", 180000); }

  async exists(path) { return this.call(`cp_exists(${jsonLiteral(remotePath(path))})`); }
  async stat(path) { return this.call(`cp_stat(${jsonLiteral(remotePath(path))})`); }
  async list(path) { return this.call(`cp_list(${jsonLiteral(remotePath(path))})`); }
  async walk(path, depth = 8, limit = MAX_BACKUP_FILES + 1) {
    return this.call(`cp_walk(${jsonLiteral(remotePath(path))},${integer(depth, "Walk depth", 0, 32)},${integer(limit, "Walk limit", 1, 1024)})`, 30000);
  }
  async remove(path) { return this.call(`cp_remove(${jsonLiteral(remotePath(path))})`); }

  async upload(path, bytes, timeout = 180000) {
    path = remotePath(path);
    const payload = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    const expectedHash = await sha256(payload);
    const result = await this.callBinary(`cp_receive(${jsonLiteral(path)},${payload.length})`, payload, timeout);
    if (result?.path !== path || result?.size !== payload.length || result?.sha256 !== expectedHash) {
      throw new Error(`${path} returned invalid upload metadata`);
    }
    return result;
  }

  async download(path, limit = MAX_BACKUP_BYTES) {
    path = remotePath(path);
    const stat = await this.stat(path);
    if (!Number.isSafeInteger(stat?.size) || stat.size < 0) {
      throw new Error(`${path} returned an invalid file size`);
    }
    if (stat.size > limit) throw new Error(`${path} exceeds ${limit} bytes`);
    const result = new Uint8Array(stat.size);
    for (let offset = 0; offset < result.length; offset += 4096) {
      const expected = Math.min(4096, result.length - offset);
      const part = await this.call(`cp_read(${jsonLiteral(path)},${offset},${expected})`, 30000);
      const data = decodeBase64(part.data);
      if (part.offset !== offset || part.length !== expected || data.length !== expected) {
        throw new Error(`${path} changed or returned an invalid chunk at offset ${offset}`);
      }
      result.set(data, offset);
    }
    return result;
  }

  async listBitstreams() {
    if (!await this.exists("/bitstreams")) return [];
    return (await this.list("/bitstreams")).filter(item => !item.directory && item.name.endsWith(".bin"));
  }

  async uploadBitstream(name, bytes, clockHz = 0) {
    const project = projectName(name.replace(/\.bin$/i, ""));
    await this.safe();
    await this.upload(`/bitstreams/${project}.bin`, bytes, 300000);
    let config = "";
    if (await this.exists("/config.ini")) config = new TextDecoder().decode(await this.download("/config.ini", 1024 * 1024));
    await this.upload("/config.ini", textEncoder.encode(patchConfig(config, project, clockHz)));
    try { await this.call("cp_reset_board()", 5000); }
    catch (error) { if (!error.resetConfirmed) throw error; }
    await this.transport.disconnect();
    this.closed();
    return {project, path: `/bitstreams/${project}.bin`, reset: true};
  }

  async qspiDetect() { await this.installPayload("qspi"); return this.call("qspi_detect()", 30000); }

  async qspiRead(offset, length) {
    await this.installPayload("qspi");
    offset = integer(offset, "Offset", 0, 0xffffff);
    length = integer(length, "Length", 0, 0x1000000 - offset);
    const result = new Uint8Array(length);
    for (let done = 0; done < length; done += 4096) {
      const expectedOffset = offset + done;
      const expected = Math.min(4096, length - done);
      const part = await this.call(`qspi_read(${expectedOffset},${expected})`, 60000);
      const data = decodeBase64(part.data);
      if (part.offset !== expectedOffset || part.length !== expected || data.length !== expected) {
        throw new Error(`QSPI returned an invalid chunk at offset ${expectedOffset}`);
      }
      result.set(data, done);
    }
    return result;
  }

  async qspiErase(offset, length) {
    await this.installPayload("qspi");
    offset = integer(offset, "Offset", 0, 0xffffff);
    length = integer(length, "Length", 0, 0x1000000 - offset);
    return this.call(`qspi_erase(${offset},${length})`, Math.max(120000, Math.ceil(length / 4096) * 3000));
  }

  async qspiProgram(offset, bytes) {
    await this.installPayload("qspi");
    offset = integer(offset, "Offset", 0, 0xffffff);
    const payload = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    if (!payload.length || offset + payload.length > 0x1000000) throw new Error("Image exceeds 24-bit flash address space");
    return this.callBinary(`qspi_receive(${offset},${payload.length})`, payload, Math.max(300000, payload.length * 20));
  }

  async psramTest(chip, length) {
    await this.installPayload("qspi");
    const name = String(chip).toUpperCase();
    if (!/[AB]/.test(name) || name.length !== 1) throw new Error("PSRAM chip must be A or B");
    return this.call(`qspi_psram_test(${jsonLiteral(name)},${integer(length, "Length", 1, 4096)})`, 180000);
  }

  async gamepadProgram(bytes) {
    await this.installPayload("gamepad_program");
    const payload = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    if (!payload.length || payload.length > 16384) throw new Error("Gamepad firmware must be 1..16384 bytes");
    return this.callBinary(`gamepad_receive_and_program(${payload.length})`, payload, 600000);
  }

  async gamepadSample(frames = 3) {
    await this.installPayload("gamepad_reader");
    frames = integer(frames, "Frames", 1, 120);
    const timeout = Math.max(5000, (frames + 1) * 1200);
    const result = await this.call(`gamepad_sample(${frames},${timeout})`, timeout + 10000);
    if (result?.timed_out !== false || result?.frames?.length !== frames || result.frames.some(frame =>
      frame?.controllers?.length !== 2 || frame.controllers.some(controller => controller?.present !== true))) {
      throw new Error("Gamepad capture requires complete frames from both controllers");
    }
    return result;
  }

  async backup(roots) {
    const files = new Map();
    for (const root of roots.map(remotePath)) {
      const walked = await this.walk(root);
      if (!walked || !Array.isArray(walked.files) || walked.truncated) throw new Error(`Backup traversal was truncated at ${root}`);
      for (const item of walked.files) files.set(item.path, item);
      if (files.size > MAX_BACKUP_FILES) throw new Error(`Backup exceeds ${MAX_BACKUP_FILES} files`);
    }
    let total = 0;
    const output = [];
    for (const item of [...files.values()].sort((a, b) => a.path.localeCompare(b.path))) {
      if (!Number.isSafeInteger(item.size) || item.size < 0 || item.size > MAX_BACKUP_BYTES - total) {
        throw new Error("Backup exceeds 32 MiB or contains an invalid walked size");
      }
      const data = await this.download(item.path, MAX_BACKUP_BYTES - total);
      total += data.length;
      if (total > MAX_BACKUP_BYTES) throw new Error("Backup exceeds 32 MiB");
      output.push({path: item.path, size: data.length, data: encodeBase64(data)});
    }
    return {schema: 1, created: new Date().toISOString(), board: this.info, files: output};
  }

  async restore(archive) {
    if (archive?.schema !== 1 || !Array.isArray(archive.files)) throw new Error("Unsupported backup schema");
    if (archive.files.length > MAX_BACKUP_FILES) throw new Error("Backup has too many files");
    const seen = new Set();
    let total = 0;
    for (const item of archive.files) {
      const path = remotePath(item.path);
      if (!allowedRestore(path) || seen.has(path)) throw new Error(`Restore path is not allowed: ${path}`);
      seen.add(path);
      const bytes = decodeBase64(item.data);
      total += bytes.length;
      if (bytes.length !== item.size || total > MAX_BACKUP_BYTES) throw new Error("Backup size validation failed");
    }
    await this.safe();
    for (const item of archive.files) await this.upload(item.path, decodeBase64(item.data));
    return {files: archive.files.length, bytes: total, restored: true};
  }

  terminalAttach() { return this.transport.terminalAttach(); }
  terminalDetach() { return this.transport.terminalDetach(); }
  terminalWrite(value) { return this.transport.terminalWrite(value); }
}

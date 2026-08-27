// SPDX-License-Identifier: Apache-2.0
const encoder = new TextEncoder();
const sleep = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const SERIAL_CLEANUP_TIMEOUT_MS = 1000;

function failure(errors, message) {
  if (!errors.length) return null;
  return errors.length === 1 ? errors[0] : new AggregateError(errors, `${message}: ${errors.map(error => error?.message || String(error)).join("; ")}`);
}

function bounded(operation, description) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      reject(new Error(`${description} timed out after ${SERIAL_CLEANUP_TIMEOUT_MS} ms`));
    }, SERIAL_CLEANUP_TIMEOUT_MS);
    Promise.resolve().then(operation).then(value => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve(value);
    }, error => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(error);
    });
  });
}

async function closeSerial(reader, writer, port, cancel = true) {
  const errors = [];
  if (cancel && reader?.cancel) try { await bounded(() => reader.cancel(), "Serial reader cancellation"); } catch (error) { errors.push(error); }
  try { reader?.releaseLock?.(); } catch (error) { errors.push(error); }
  try { writer?.releaseLock?.(); } catch (error) { errors.push(error); }
  if (port?.close) try { await bounded(() => port.close(), "Serial port close"); } catch (error) { errors.push(error); }
  const error = failure(errors, "Serial cleanup failed");
  if (error) throw error;
}

function aggregateFailure(primary, cleanup, message) {
  return new AggregateError(
    [primary, cleanup],
    `${message}: ${primary?.message || String(primary)}; ${cleanup?.message || String(cleanup)}`,
  );
}

function notify(callback, value) {
  try { callback(value); return null; }
  catch (notification) { return notification; }
}

function cleanupResult(primary, errors, message) {
  const cleanup = failure(errors, "Serial notification or cleanup failed");
  return cleanup ? aggregateFailure(primary, cleanup, message) : null;
}

function observedCleanup(task) {
  const cleanup = Promise.resolve().then(task);
  // Background teardown must be observable through `cleanup`, but it starts
  // before most callers can attach their own rejection handler.
  void cleanup.then(undefined, () => {});
  return cleanup;
}

async function finishCleanup(primary, errors, message, report) {
  let aggregate = cleanupResult(primary, errors, message);
  if (!aggregate) return;
  const notification = notify(report, aggregate);
  if (notification) {
    errors.push(notification);
    aggregate = cleanupResult(primary, errors, `${message} reporting failed`);
  }
  throw aggregate;
}

function serialApi() {
  if (!globalThis.navigator?.serial) throw new Error("Web Serial is unavailable; use a Chromium browser on localhost or HTTPS");
  return navigator.serial;
}

export class WebSerialTransport {
  constructor(onData = () => {}, onClose = () => {}) {
    this.onData = onData;
    this.onClose = onClose;
    this.port = this.reader = this.writer = this.pending = null;
    this.chain = Promise.resolve();
    this.raw = this.closing = false;
    this.cleanup = Promise.resolve();
  }

  get connected() { return Boolean(this.port && this.reader && this.writer); }

  async consumeCleanup() {
    const cleanup = this.cleanup;
    try { await cleanup; }
    finally {
      if (this.cleanup === cleanup) this.cleanup = Promise.resolve();
    }
  }

  async connect(options = {}) {
    if (this.connected) return;
    // A poisoned stream is torn down in the background so callers learn about
    // the command failure promptly.  Do not reopen the same Web Serial port
    // until that bounded teardown has settled, or the old close can race the
    // new connection.
    await this.consumeCleanup();
    this.closing = false;
    this.port = await serialApi().requestPort(options.filters ? {filters: options.filters} : undefined);
    try {
      await this.port.open({baudRate: options.baudRate || 115200, bufferSize: 65536});
      this.reader = this.port.readable.getReader();
      this.writer = this.port.writable.getWriter();
      void this.readLoop();
      await this.enterRaw();
    } catch (error) {
      try { await this.disconnect(); }
      catch (cleanup) { throw new AggregateError([error, cleanup], `Serial connection and cleanup failed: ${error.message}; ${cleanup.message}`); }
      throw error;
    }
  }

  async enterRaw() {
    if (!this.connected) throw new Error("Serial port is not connected");
    const writer = this.writer;
    await bounded(() => writer.write(Uint8Array.of(3, 3, 1)), "Serial raw-mode write");
    await sleep(120);
    if (!this.connected || this.writer !== writer) throw new Error("Serial port disconnected while entering raw mode");
    this.raw = true;
  }

  rejectPending(error) {
    if (!this.pending) return;
    clearTimeout(this.pending.timer);
    const pending = this.pending;
    this.pending = null;
    pending.reject(error);
  }

  poison(pending, error) {
    if (this.pending !== pending) return;
    clearTimeout(pending.timer);
    this.pending = null;
    this.raw = false;
    const reader = this.reader;
    const writer = this.writer;
    const port = this.port;
    this.reader = this.writer = this.port = null;
    // The stream is ambiguous as soon as a command times out or a write fails.
    // Reject and latch the application fault before potentially blocking browser
    // cleanup; teardown continues independently with bounded Web Serial calls.
    pending.reject(error);
    const notification = notify(this.onClose, error);
    this.cleanup = observedCleanup(async () => {
      const errors = [];
      if (notification) errors.push(notification);
      try { await closeSerial(reader, writer, port); } catch (cleanup) { errors.push(cleanup); }
      await finishCleanup(error, errors, "Serial command and connection cleanup failed", this.onClose);
    });
  }

  finishPending(pending) {
    if (this.pending !== pending || !pending.reply || !pending.commandWritten || !pending.binaryWritten) return;
    clearTimeout(pending.timer);
    this.pending = null;
    if (pending.reply.stderr) pending.reject(new Error(pending.reply.stderr));
    else pending.resolve(pending.reply.stdout);
  }

  async readLoop() {
    let unexpected = false;
    let failure = null;
    const reader = this.reader;
    const writer = this.writer;
    const port = this.port;
    const decoder = new TextDecoder();
    try {
      while (reader === this.reader) {
        const {value, done} = await reader.read();
        // A timed-out cancellation can leave this read alive after a new port
        // has connected.  Never dispatch bytes from an abandoned reader into
        // the new connection's pending command.
        if (reader !== this.reader) break;
        if (done) break;
        if (!value) continue;
        const text = decoder.decode(value, {stream: true});
        this.onData(text);
        this.consume(text);
      }
      unexpected = !this.closing && reader === this.reader;
    } catch (error) {
      unexpected = !this.closing && reader === this.reader;
      failure = error;
    } finally {
      if (unexpected) {
        this.raw = false;
        failure ||= new Error("Serial device disconnected");
        const resetConfirmed = this.pending?.resetExpected && this.pending.buffer.includes("__TT_RESETTING__");
        this.reader = this.writer = this.port = null;
        if (resetConfirmed) {
          const disconnect = failure;
          failure = new Error(`Board reset confirmed before disconnect: ${disconnect.message}`);
          failure.cause = disconnect;
          failure.resetConfirmed = true;
        }
        this.rejectPending(failure);
        const notification = notify(this.onClose, failure);
        this.cleanup = observedCleanup(async () => {
          const errors = [];
          if (notification) errors.push(notification);
          try { await closeSerial(reader, writer, port, false); } catch (cleanup) { errors.push(cleanup); }
          await finishCleanup(failure, errors, "Serial disconnect cleanup failed", this.onClose);
        });
      }
    }
  }

  consume(text) {
    const pending = this.pending;
    if (!pending) return;
    pending.buffer += text;
    if (pending.binary && !pending.binaryStarted && pending.buffer.includes("__TT_BINARY_READY__")) {
      pending.binaryStarted = true;
      this.writer.write(pending.binary).then(() => {
        if (this.pending !== pending) return;
        pending.binaryWritten = true;
        this.finishPending(pending);
      }, error => { if (this.pending === pending) void this.poison(pending, error); });
    }
    const start = pending.buffer.indexOf("OK");
    if (start < 0) return;
    const parts = pending.buffer.slice(start + 2).split("\x04");
    if (parts.length < 3 || !parts[2].includes(">")) return;
    const stdout = parts[0].replace(/^\r?\n/, "");
    const stderr = parts[1].trim();
    pending.reply = {stdout, stderr};
    this.finishPending(pending);
  }

  enqueue(task) {
    const result = this.chain.then(task, task);
    this.chain = result.catch(() => {});
    return result;
  }

  execute(code, timeout = 15000) { return this.enqueue(() => this.run(code, timeout)); }

  executeBinary(code, bytes, timeout = 120000) {
    const payload = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    return this.enqueue(() => this.run(code, timeout, payload));
  }

  async run(code, timeout, binary = null) {
    if (!this.connected) throw new Error("Serial port is not connected");
    if (!this.raw) await this.enterRaw();
    if (this.pending) throw new Error("A serial command is already running");
    const source = `${String(code).replace(/\r\n?/g, "\n")}\n`;
    const writer = this.writer;
    let pending;
    const result = new Promise((resolve, reject) => {
      const timer = setTimeout(() => { void this.poison(pending, new Error(`Command timed out after ${timeout} ms`)); }, timeout);
      pending = {buffer: "", resolve, reject, timer, binary, binaryStarted: false,
        binaryWritten: !binary, commandWritten: false, reply: null,
        resetExpected: source.trim() === "cp_json(cp_reset_board())"};
      this.pending = pending;
    });
    void (async () => {
      try {
        // Keep both writes on the stream on which this command started.  A
        // delayed first write must never send the EOT byte to a later
        // connection after timeout/reconnect.
        await writer.write(encoder.encode(source));
        await writer.write(Uint8Array.of(4));
        if (this.pending === pending) {
          pending.commandWritten = true;
          this.finishPending(pending);
        }
      } catch (error) { if (this.pending === pending) this.poison(pending, error); }
    })();
    return result;
  }

  async disconnect() {
    if (!this.port && !this.reader && !this.writer) return this.consumeCleanup();
    this.closing = true;
    this.raw = false;
    this.rejectPending(new Error("Serial connection closed"));
    const reader = this.reader;
    const writer = this.writer;
    const port = this.port;
    this.reader = this.writer = this.port = null;
    try { this.cleanup = closeSerial(reader, writer, port); await this.cleanup; }
    finally { this.closing = false; }
  }

  async terminalAttach() {
    await this.enqueue(async () => {
      if (!this.connected) throw new Error("Serial port is not connected");
      const writer = this.writer;
      await bounded(() => writer.write(Uint8Array.of(2)), "Serial terminal-attach write");
      if (!this.connected || this.writer !== writer) throw new Error("Serial port disconnected while attaching terminal");
      this.raw = false;
    });
  }

  async terminalDetach() { await this.enqueue(() => this.enterRaw()); }

  async terminalWrite(text) {
    if (!this.connected || this.raw) throw new Error("Interactive terminal is not attached");
    const writer = this.writer;
    await bounded(() => writer.write(encoder.encode(text)), "Serial terminal write");
    if (!this.connected || this.writer !== writer) throw new Error("Serial port disconnected during terminal write");
  }
}

export class SelectorController {
  constructor(onData = () => {}, onState = () => {}, onError = () => {}) {
    this.onData = onData;
    this.onState = onState;
    this.onError = onError;
    this.port = this.reader = this.writer = null;
    this.buffer = "";
    this.pending = null;
    this.closing = false;
    this.sequence = 0;
    this.cleanup = Promise.resolve();
  }

  get connected() { return Boolean(this.port && this.reader && this.writer); }

  async consumeCleanup() {
    const cleanup = this.cleanup;
    try { await cleanup; }
    finally {
      if (this.cleanup === cleanup) this.cleanup = Promise.resolve();
    }
  }

  async connect() {
    if (this.connected) return;
    await this.consumeCleanup();
    this.closing = false;
    this.port = await serialApi().requestPort();
    try {
      await this.port.open({baudRate: 115200});
      this.reader = this.port.readable.getReader();
      this.writer = this.port.writable.getWriter();
      void this.readLoop();
      // A controller can retain an active route across a browser reload.  Do
      // not treat the serial link as established until it acknowledges SAFE.
      await this.command("SAFE", "none");
    } catch (error) {
      try { await this.disconnect(); }
      catch (cleanup) { throw new AggregateError([error, cleanup], `Selector connection and cleanup failed: ${error.message}; ${cleanup.message}`); }
      throw error;
    }
  }

  rejectPending(error) {
    if (!this.pending) return;
    clearTimeout(this.pending.timer);
    const pending = this.pending;
    this.pending = null;
    pending.reject(error);
  }

  resolvePending(state) {
    if (!this.pending) return;
    clearTimeout(this.pending.timer);
    const pending = this.pending;
    this.pending = null;
    pending.resolve(state);
  }

  poison(pending, error) {
    if (this.pending !== pending) return;
    clearTimeout(pending.timer);
    this.pending = null;
    const reader = this.reader;
    const writer = this.writer;
    const port = this.port;
    this.port = this.reader = this.writer = null;
    this.buffer = "";
    let safe = null;
    if (writer) {
      try {
        // Invoke the emergency write before notifying, so it is already queued
        // when the application starts its own fault recovery.
        safe = Promise.resolve(writer.write(encoder.encode(`SAFE ${++this.sequence}\n`)));
      } catch (failure) { safe = Promise.reject(failure); }
    }
    pending.reject(error);
    const stateNotification = notify(this.onState, null);
    const errorNotification = notify(this.onError, error);
    this.cleanup = observedCleanup(async () => {
      const failures = [];
      if (stateNotification) failures.push(stateNotification);
      if (errorNotification) failures.push(errorNotification);
      if (safe) try { await bounded(() => safe, "Selector SAFE fallback write"); } catch (failure) { failures.push(failure); }
      try { await closeSerial(reader, writer, port); } catch (failure) { failures.push(failure); }
      await finishCleanup(error, failures, "Selector command and SAFE disconnect failed", this.onError);
    });
  }

  consume(text) {
    if (!this.connected) return;
    this.buffer += text;
    const lines = this.buffer.split(/\r?\n/);
    this.buffer = lines.pop().slice(-256);
    for (const line of lines) {
      const match = line.match(/^\s*TARGET\s+(SAFE|ASIC|FPGA)(?:\s+(\d+))?\s*$/i);
      if (!match) continue;
      const state = match[1].toLowerCase().replace("safe", "none");
      this.onState(state);
      if (!this.pending || match[2] !== this.pending.token) continue;
      if (this.pending.expected && this.pending.expected !== state) {
        const pending = this.pending;
        void this.poison(pending, new Error(`Selector reported ${state.toUpperCase()} instead of ${pending.expected.toUpperCase()}`));
      } else if (!this.pending.written) {
        this.pending.state = state;
      } else {
        this.resolvePending(state);
      }
    }
  }

  async readLoop() {
    const reader = this.reader;
    const writer = this.writer;
    const port = this.port;
    const decoder = new TextDecoder();
    let failure = null;
    try {
      while (reader === this.reader) {
        const {value, done} = await reader.read();
        if (reader !== this.reader) break;
        if (done) {
          if (!this.closing && reader === this.reader) failure = new Error("Selector controller disconnected");
          break;
        }
        const text = decoder.decode(value, {stream: true});
        this.onData(text);
        this.consume(text);
      }
    } catch (error) {
      if (!this.closing && reader === this.reader) failure = error;
    }
    if (!failure) return;
    this.port = this.reader = this.writer = null;
    this.buffer = "";
    let safe = null;
    if (writer) {
      try {
        // A readable-stream failure does not imply that the captured writer is
        // unusable.  Queue physical de-selection before notifying or closing.
        safe = Promise.resolve(writer.write(encoder.encode(`SAFE ${++this.sequence}\n`)));
      } catch (error) { safe = Promise.reject(error); }
    }
    this.rejectPending(failure);
    const stateNotification = notify(this.onState, null);
    const errorNotification = notify(this.onError, failure);
    this.cleanup = observedCleanup(async () => {
      const errors = [];
      if (stateNotification) errors.push(stateNotification);
      if (errorNotification) errors.push(errorNotification);
      if (safe) try { await bounded(() => safe, "Selector SAFE fallback write"); } catch (error) { errors.push(error); }
      try { await closeSerial(reader, writer, port, false); } catch (cleanup) { errors.push(cleanup); }
      await finishCleanup(failure, errors, "Selector disconnect cleanup failed", this.onError);
    });
  }

  async command(value, expected = null, timeout = 1000) {
    if (!this.connected) throw new Error("Selector controller is not connected");
    if (this.pending) throw new Error("A selector command is already running");
    this.buffer = "";
    this.onState(null);
    const token = String(++this.sequence);
    const writer = this.writer;
    let pending;
    const response = new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        if (this.pending === pending) void this.poison(pending, new Error(`Selector did not confirm ${value}`));
      }, timeout);
      pending = {expected, resolve, reject, timer, written: false, state: null, token};
      this.pending = pending;
    });
    void Promise.resolve().then(() => writer.write(encoder.encode(`${value} ${token}\n`))).then(() => {
      if (this.pending === pending) {
        pending.written = true;
        if (pending.state !== null) this.resolvePending(pending.state);
      }
    }, error => { if (this.pending === pending) void this.poison(pending, error); });
    return response;
  }

  async select(target) {
    const command = {none: "SAFE", asic: "ASIC", fpga: "FPGA"}[target];
    if (!command) throw new Error("Invalid selector target");
    await this.command(command, target);
  }

  async disconnect() {
    if (!this.port && !this.reader && !this.writer) return this.consumeCleanup();
    if (this.pending) {
      const pending = this.pending;
      const error = new Error("Selector disconnected during an unconfirmed route command");
      this.poison(pending, error);
      await this.consumeCleanup();
      throw error;
    }
    this.closing = true;
    this.rejectPending(new Error("Selector connection closed"));
    const reader = this.reader;
    const writer = this.writer;
    const port = this.port;
    this.port = this.reader = this.writer = null;
    this.buffer = "";
    this.onState(null);
    try { this.cleanup = closeSerial(reader, writer, port); await this.cleanup; }
    finally { this.closing = false; }
  }
}

// SPDX-License-Identifier: Apache-2.0
export class PinLease {
  constructor() { this.owners = new Map(); }

  conflict(resource) {
    const parts = resource.split(":");
    for (const [held, owner] of this.owners) {
      const current = held.split(":");
      if (held === resource || (parts.length === 2 && current.length === 2 &&
          parts[0] === current[0] && (parts[1] === "all" || current[1] === "all"))) {
        return {resource: held, owner};
      }
    }
    return null;
  }

  acquire(resource, owner) {
    const collision = this.conflict(resource);
    if (collision) throw new Error(`${collision.resource} is owned by ${collision.owner}`);
    this.owners.set(resource, owner);
    let released = false;
    return () => {
      if (!released && this.owners.get(resource) === owner) this.owners.delete(resource);
      released = true;
    };
  }

  busyExcept(...allowed) {
    const permit = new Set(allowed);
    return [...this.owners.keys()].filter(resource => !permit.has(resource));
  }

  snapshot() { return Object.fromEntries(this.owners); }
}

export class TargetCoordinator {
  constructor(sessions, leases, selector, onState = () => {}) {
    this.sessions = sessions;
    this.leases = leases;
    this.selector = selector;
    this.onState = onState;
    this.active = "none";
    this.fault = null;
    this.transition = Promise.resolve();
    this.transitionCount = 0;
  }

  get transitioning() { return this.transitionCount !== 0; }

  markUnsafe(error) {
    this.fault = error instanceof Error ? error : new Error(String(error));
    this.onState(this.active);
  }

  async safeAll() {
    const settled = await Promise.allSettled(Object.values(this.sessions).filter(session => session.connected)
      .map(session => Promise.resolve().then(() => session.safe())));
    const failures = settled.filter(result => result.status === "rejected").map(result => result.reason);
    if (failures.length === 1) throw failures[0];
    if (failures.length) throw new AggregateError(failures, `Multiple boards failed to enter SAFE mode: ${failures.map(error => error?.message || String(error)).join("; ")}`);
  }

  withTransition(task) {
    this.transitionCount += 1;
    const run = async () => {
      try { return await task(target => this.selectNow(target)); }
      finally { this.transitionCount -= 1; }
    };
    const result = this.transition.then(run, run);
    this.transition = result.catch(() => {});
    return result;
  }

  select(target) { return this.withTransition(select => select(target)); }

  async selectNow(target) {
    if (!["none", "asic", "fpga"].includes(target)) throw new Error("Invalid target");
    if (target !== "none" && this.fault) {
      throw new Error(`Physical target is latched unsafe; confirm de-route before selecting another target: ${this.fault.message}`);
    }
    const busy = this.leases.busyExcept("mux");
    if (target !== "none" && busy.length) throw new Error(`Release pin leases before switching: ${busy.join(", ")}`);
    const release = this.leases.acquire("mux", "target-selector");
    try {
      if (target === "none") {
        const failures = [];
        try {
          await this.selector(target);
          this.active = target;
          this.fault = null;
          this.onState(target);
        } catch (error) { failures.push(error); }
        try { await this.safeAll(); } catch (error) { failures.push(error); }
        if (this.active !== "none" && failures.length) this.markUnsafe(failures[0]);
        if (failures.length === 1) throw failures[0];
        if (failures.length) throw new AggregateError(failures, `Selector and SAFE cleanup failed: ${failures.map(error => error?.message || String(error)).join("; ")}`);
      } else {
        try {
          const session = this.sessions[target];
          if (!session?.connected) throw new Error(`${target.toUpperCase()} board is not connected`);
          await this.safeAll();
          if (!session.connected) throw new Error(`${target.toUpperCase()} board disconnected before route selection`);
          await this.selector(target);
          if (!session.connected) {
            const disconnected = new Error(`${target.toUpperCase()} board disconnected during route selection`);
            try {
              await this.selector("none");
              this.active = "none";
              this.onState("none");
              await this.safeAll();
            } catch (recovery) {
              const unsafe = new AggregateError([disconnected, recovery],
                `Selected board disconnected and emergency de-route failed: ${disconnected.message}; ${recovery.message}`);
              this.markUnsafe(unsafe);
              throw unsafe;
            }
            throw disconnected;
          }
          this.active = target;
          this.fault = null;
          this.onState(target);
        } catch (error) {
          if (this.active !== "none") this.markUnsafe(error);
          throw error;
        }
      }
    } finally {
      release();
    }
  }

  require(target = this.active) {
    if (this.transitioning) throw new Error("Physical target transition is in progress");
    if (target === "none") throw new Error("Select a physical target first");
    if (this.fault) throw new Error(`Physical target is latched unsafe; de-route it before reuse: ${this.fault.message}`);
    const session = this.sessions[target];
    if (!session?.connected) throw new Error(`${target.toUpperCase()} board is not connected`);
    return session;
  }
}

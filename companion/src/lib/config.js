// SPDX-License-Identifier: Apache-2.0
export function integer(value, name, min = 0, max = Number.MAX_SAFE_INTEGER) {
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < min || parsed > max) throw new Error(`${name} must be an integer from ${min} to ${max}`);
  return parsed;
}

export function projectName(value) {
  const name = String(value || "").trim();
  if (!/^tt_um_[A-Za-z0-9_]+$/.test(name)) throw new Error("Project must match tt_um_[A-Za-z0-9_]+");
  return name;
}

export function projectClock(project, expected, value, exact, allowStopped = false) {
  const hz = integer(value, "Clock", 0, 500_000_000);
  const required = integer(exact, "Required clock", 1, 500_000_000);
  if (project === expected && hz !== required && !(allowStopped && hz === 0)) {
    throw new Error(`${expected} requires exactly ${required} Hz${allowStopped ? " or 0 Hz while stopped" : ""}`);
  }
  return hz;
}

export function projectTicks(project, expected, value) {
  const ticks = integer(value, "Ticks", 1, 100000);
  if (project === expected) throw new Error(`${expected} does not permit manual clock ticks`);
  return ticks;
}

export function remotePath(value) {
  const path = String(value || "").trim();
  if (!path.startsWith("/") || path.includes("\0") || path.split("/").includes("..")) throw new Error("Remote path must be absolute and contain no '..'");
  return path.replace(/\/{2,}/g, "/");
}

function setIni(lines, section, key, value) {
  const marker = `[${section}]`;
  let header = lines.findIndex(line => line.trim() === marker);
  if (header < 0) {
    if (section === "DEFAULT") {
      if (lines.length) lines.unshift("");
      lines.unshift(marker);
      header = 0;
    } else {
      if (lines.length && lines.at(-1) !== "") lines.push("");
      lines.push(marker);
      header = lines.length - 1;
    }
  }
  const start = header + 1;
  let end = lines.length;
  for (let index = start; index < lines.length; index += 1) {
    if (/^\s*\[[^\]]+\]\s*$/.test(lines[index])) { end = index; break; }
    const match = lines[index].match(/^\s*([^#;=\s]+)\s*=/);
    if (match?.[1] === key) { lines[index] = `${key} = ${value}`; return; }
  }
  lines.splice(end, 0, `${key} = ${value}`);
}

export function patchConfig(text, project, clockHz) {
  const name = projectName(project);
  const hz = integer(clockHz, "Clock", 0, 500_000_000);
  const lines = String(text || "").replace(/\r\n?/g, "\n").replace(/\n+$/, "").split("\n");
  if (lines.length === 1 && !lines[0]) lines.length = 0;
  setIni(lines, "DEFAULT", "project", name);
  if (hz) setIni(lines, name, "clock_frequency", hz);
  return `${lines.join("\n")}\n`;
}

export function saveBlob(name, data, type = "application/octet-stream") {
  const url = URL.createObjectURL(new Blob([data], {type}));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function encodeBase64(bytes) {
  let result = "";
  for (let index = 0; index < bytes.length; index += 0x8000) result += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
  return btoa(result);
}

export function decodeBase64(value) {
  const raw = atob(value);
  return Uint8Array.from(raw, character => character.charCodeAt(0));
}

// The hubs of this machine, found the way the core keeps them (core/instance.py): the main hub —
// its launchd agent or its state folder, ports 8787/8788 unless its service names others; every further hub — a file
// in the registry <config>/agents-hub/hubs/<name>.json {name, title, state, ports: {web, files}}. Only reads.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const MAIN = "main";
export const DEFAULT_PORTS = { web: 8787, files: 8788 };
const NAME = /^[a-z][a-z0-9-]{1,15}$/;

function readJson(file) {
  try {
    const data = JSON.parse(fs.readFileSync(file, "utf8"));
    return data && typeof data === "object" && !Array.isArray(data) ? data : null;
  } catch {
    return null;
  }
}

function port(v) {
  const n = typeof v === "string" && /^\d+$/.test(v) ? Number(v) : v;
  return Number.isInteger(n) && n > 0 && n < 65536 ? n : null;
}

// the settings folder of the OS, as platforms/posix.py and platforms/windows.py take it
export function configRoot(env = process.env, home = os.homedir(), platform = process.platform) {
  if (platform === "win32") return env.APPDATA || home;
  return env.XDG_CONFIG_HOME || path.join(home, ".config");
}

// the <string> values of the top dict and of EnvironmentVariables of a launchd plist written by plistlib (XML)
export function plistStrings(xml) {
  const out = { env: {} };
  const unesc = (s) => s.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&apos;/g, "'").replace(/&amp;/g, "&");
  const envBlock = /<key>EnvironmentVariables<\/key>\s*<dict>([\s\S]*?)<\/dict>/.exec(xml);
  if (envBlock) {
    for (const m of envBlock[1].matchAll(/<key>([^<]*)<\/key>\s*<string>([^<]*)<\/string>/g)) out.env[unesc(m[1])] = unesc(m[2]);
  }
  const label = /<key>Label<\/key>\s*<string>([^<]*)<\/string>/.exec(xml);
  out.label = label ? unesc(label[1]) : null;
  return out;
}

function entry(name, state, ports, title, service) {
  return {
    name,
    title: title || null,
    state,
    service: service || null,
    web: `http://127.0.0.1:${ports.web}`,
    files: ports.files ? `http://127.0.0.1:${ports.files}` : null,
  };
}

// the main hub: its launchd agent (macOS; its state folder and ports from the agent's variables) or the default state
// folder ~/.hub-core; null when there is neither
// the main hub's ports when its agent names none: 8787/8788. Never HUB_WEB_PORT / HUB_FILES_PORT of the app's own
// environment — a terminal of another hub (an instance's, a session's) exports its own, and the main hub's window would
// ask that hub with the main hub's token. HUB_DESKTOP_WEB_PORT / HUB_DESKTOP_FILES_PORT: the app's e2e only (main.mjs
// drops them in a built app)
function mainPorts(env) {
  return { web: port(env.HUB_DESKTOP_WEB_PORT) || DEFAULT_PORTS.web, files: port(env.HUB_DESKTOP_FILES_PORT) || DEFAULT_PORTS.files };
}

export function mainHub({ home = os.homedir(), platform = process.platform, env = process.env } = {}) {
  let state = path.join(home, ".hub-core");
  const ports = mainPorts(env);
  let service = null;
  if (platform === "darwin") {
    const plist = path.join(home, "Library", "LaunchAgents", "com.hub-core.plist");
    try {
      const { env } = plistStrings(fs.readFileSync(plist, "utf8"));
      service = plist;
      if (env.HUB_STATE_DIR) state = env.HUB_STATE_DIR;
      ports.web = port(env.HUB_WEB_PORT) || ports.web;
      ports.files = port(env.HUB_FILES_PORT) || ports.files;
    } catch { /* no agent: the state folder decides */ }
  }
  if (!service && !hubIn(state)) return null;
  return entry(MAIN, state, ports, null, service);
}

// what a hub's window says while nobody answers on its port (spec §6.1). checked: the main hub's service was looked for
// (a Mac); then with no service — "missing" (Repair) where a hub lives in the folder, "down" for a bare one (nothing to
// repair or to start); else, after stuckMs of silence — "stuck" (its log, Start the hub)
export function silenceState({ checked, service, hubThere, downFor, stuckMs }) {
  if (checked && !service) return hubThere ? "missing" : "down";
  return downFor >= stuckMs ? "stuck" : "down";
}

// a hub lives in the folder: its supervisor's file or its journal — a bare ~/.hub-core (a folder other tools keep, an
// install that never finished) is no hub to repair, the machine gets a new one
export const HUB_MARKS = Object.freeze(["hub-up.json", "journal.jsonl"]);
export function hubIn(state) {
  return HUB_MARKS.some((name) => fs.existsSync(path.join(state, name)));
}

// the instances of the registry, sorted by name; a broken file or a gone state folder is skipped
export function instances({ env = process.env, home = os.homedir(), platform = process.platform, only = null } = {}) {
  const folder = path.join(configRoot(env, home, platform), "agents-hub", "hubs");
  let files = [];
  try {
    files = fs.readdirSync(folder).filter((f) => f.endsWith(".json")).sort();
  } catch {
    return [];
  }
  const out = [];
  for (const f of files) {
    if (Array.isArray(only) && !only.includes(f.slice(0, -5))) continue;   // another hub's file: not read at all
    const data = readJson(path.join(folder, f));
    if (!data || data.name !== f.slice(0, -5) || !NAME.test(data.name) || typeof data.state !== "string") continue;
    if (!fs.existsSync(data.state)) continue;
    const web = port(data.ports?.web);
    if (!web) continue;
    out.push(entry(data.name, data.state, { web, files: port(data.ports?.files) }, typeof data.title === "string" ? data.title : null));
  }
  return out;
}

// the main hub where it would be installed: the window of a machine with no hub yet
export function mainDefault({ home = os.homedir(), env = process.env } = {}) {
  return { ...entry(MAIN, path.join(home, ".hub-core"), mainPorts(env), null, null), guess: true };
}

// opts.only: the names a check build may see (platform/index.mjs buildOnly) — any other hub of the machine is neither
// read nor asked: not its agent, not its registry file, no hello
export function all(opts = {}) {
  const only = Array.isArray(opts.only) ? opts.only : null;
  const main = !only || only.includes(MAIN) ? mainHub(opts) : null;
  return [...(main ? [main] : []), ...instances(opts)];
}

// the "Files" address hello names: kept only when it is this machine's 127.0.0.1 over http
export function filesFrom(info, fallback) {
  const f = typeof info?.files === "string" ? info.files : "";
  return /^http:\/\/127\.0\.0\.1:\d{1,5}$/.test(f) ? f : fallback;
}

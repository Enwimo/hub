// "Hub → Restart / Turn off / Turn on / Remove the hub…": the commands of the hub itself — `hub` for the main hub, `hub-<name>` for a
// further one (core/instance.py command_name) — run with no shell and with a word of a fixed list. The app never
// touches launchd: `hub off` takes the service off (and `KeepAlive` does not bring it back), `hub on` puts it back.
import { execFile } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const NAME = /^[a-z][a-z0-9-]{1,15}$/;
// the verb → the words of the command line. "Hub → Remove the hub…" (spec §8): `hub uninstall`, the same command as in a
// terminal, its typed confirmation replaced by the app's sheets (--yes); "purge" takes the hub's data too
export const VERBS = Object.freeze({ restart: ["restart"], off: ["off"], on: ["on"], uninstall: ["uninstall", "--yes"],
  purge: ["uninstall", "--purge", "--yes"] });
const TIMEOUT_MS = 120000;
const SLOW = Object.freeze({ uninstall: 600000, purge: 600000 });   // it stops the hub and removes environments
const TAIL = 400;

export function commandName(hubName) {
  if (hubName === "main") return "hub";
  return typeof hubName === "string" && NAME.test(hubName) ? `hub-${hubName}` : null;
}

// where the command is: the terminal commands of a hub are in ~/.local/bin (core/uninstall.py commands)
export function find(hubName, { home = os.homedir(), exists = (p) => { try { fs.accessSync(p, fs.constants.X_OK); return true; } catch { return false; } } } = {}) {
  const cmd = commandName(hubName);
  if (!cmd) return null;
  const file = path.join(home, ".local", "bin", cmd);
  return exists(file) ? file : null;
}

// the environment of the command: a GUI app starts with a bare PATH; a hub's own folders are never taken from whoever
// started the app (a shell that exports another hub's), and the main hub whose service names another state folder than
// the default (its agent's variables) gets it said, as the command takes it from the environment
export function envFor(entry, { home = os.homedir(), env = process.env } = {}) {
  const out = { ...env, PATH: [path.join(home, ".local", "bin"), "/opt/homebrew/bin", "/usr/local/bin", env.PATH || "/usr/bin:/bin"].join(":") };
  for (const k of ["HUB_STATE_DIR", "HUB_CONFIG_DIR", "HUB_CONFIG", "HUB_WEB_PORT", "HUB_FILES_PORT"]) delete out[k];
  if (entry.name === "main" && entry.state && path.resolve(entry.state) !== path.join(home, ".hub-core")) out.HUB_STATE_DIR = entry.state;
  return out;
}

// the result: {ok, code, message}. message — the end of what the command said, for the person when it failed
export function run(verb, entry, { execute = execFile, locate = find, home = os.homedir(), env = process.env } = {}) {
  const words = Object.hasOwn(VERBS, verb) ? VERBS[verb] : null;
  if (!words) return Promise.resolve({ ok: false, code: null, message: `unknown verb ${verb}` });
  const bin = locate(entry.name, { home });
  if (!bin) return Promise.resolve({ ok: false, code: null, message: `no command ${commandName(entry.name) || entry.name}` });
  return new Promise((resolve) => {
    execute(bin, words, { env: envFor(entry, { home, env }), timeout: SLOW[verb] || TIMEOUT_MS, maxBuffer: 1 << 20, windowsHide: true }, (err, stdout, stderr) => {
      const text = `${stderr || ""}${stdout || ""}`.trim();
      resolve({ ok: !err, code: err ? (typeof err.code === "number" ? err.code : null) : 0, message: text.slice(-TAIL) });
    });
  });
}

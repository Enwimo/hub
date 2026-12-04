// The install of a hub from the app (spec of the Mac app §6, §8): the line's own install.sh of this release
// (Contents/Resources/install/ in a built app; deploy/oneline/install.sh in a checkout), run by the system's /bin/bash
// with --from-app <the app's path>: it asks nothing, opens no browser and says its course as JSON lines on fd 3. A run
// again of it is the repair (§6.1). The link of the app with a hub's service — <state>/desktop.json and
// `install.sh --from-app --associate` — is here too. What decides is pure and tested without Electron; run() and
// associate() only start the script.
import { spawn as spawnChild } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import { personsEnv } from "./hubcmd.mjs";

export const BASH = "/bin/bash";
export const LINK = "desktop.json";
// the steps the app's screen shows, in order: the machine and the release, the environment (its download and unpack),
// git (the app carries none: the environment's install.py downloads it from its builder's release before anything of
// the hub — tools/package/envfetch.py), the hub's code, its service, its first start; then Claude Code and Chrome for
// the agents, which the app never carries either (their licenses give no right to hand them out): the hub's first start
// downloads them from their makers, side by side, and setup.py says their bytes (deploy/oneline/README.md). The sign-in
// comes after, on the hub's own page
export const STEPS = Object.freeze(["check", "env", "git", "code", "service", "start", "claude", "chrome"]);
// the steps with bytes to download; the last two go at once — one of them starting says nothing of the other's end
const DOWNLOADS = Object.freeze(["env", "git", "claude", "chrome"]);
const PARALLEL = Object.freeze(["claude", "chrome"]);
// what the steps after the environment take, roughly, for the time left: the code, the service and the first start;
// and the bytes downloaded after it — git ≈ 65 MB, Claude Code ≈ 384 MB and Chrome for Testing ≈ 193 MB (December
// 2026) — at the environment's speed, while that is the only speed there is
const AFTER_ENV_S = 60;
const AFTER_ENV_BYTES = 645e6;
const GIT_BYTES = 65e6;
// setup.py's exit: the hub installed and up, Claude Code or Chrome did not come (the words say why; the hub tries
// again by itself) — "Open the hub" beside "Try again"
export const FETCH_FAILED = 6;
const STDERR_TAIL = 4000;
const ID = /^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+$/;

// where the script is: a built app's own copy; a checkout's, next to desktop/. HUB_DESKTOP_INSTALLER — the app's e2e
// only, never a built app's
export function installerPath({ packaged, resources, root, env = process.env }) {
  if (!packaged && env.HUB_DESKTOP_INSTALLER) return env.HUB_DESKTOP_INSTALLER;
  return packaged ? path.join(resources, "install", "install.sh") : path.join(root, "..", "deploy", "oneline", "install.sh");
}

// the app's own copy of its release (Resources/seed: the environment only — tools/package/desktop.py)
// for `install.sh --seed`, or null: a lean build (the update's zip has no seed folder at all), a checkout. A folder
// that is there is the only source: a damaged one is refused by the script ("download the app again"), never replaced by
// a download. A new hub only: a repair runs the hub's own code, whose release may be newer than the app's (its
// environment too). HUB_DESKTOP_SEED — the app's e2e only, never a built app's
export function seedPath({ packaged, resources, mode = "install", env = process.env, exists = fs.existsSync }) {
  if (mode !== "install") return null;
  const seed = packaged ? path.join(resources, "seed") : env.HUB_DESKTOP_SEED || null;
  return seed && exists(seed) ? seed : null;
}

// the words after `--from-app <app>`: the app's own copy (seedPath) and, for a check build's own hub, its instance —
// install.sh puts that one in place (hub-<name>, ~/.hub-<name>, its own free ports), never the machine's main hub
export function argsFor({ seed = null, instance = null } = {}) {
  return [...(seed ? ["--seed", seed] : []), ...(instance ? ["--instance", instance] : [])];
}

// the app's own path for --from-app and desktop.json: a built Mac app's bundle (…/Hub.app); elsewhere its folder. A
// checkout run (Electron's own app) names none — HUB_DESKTOP_APP_PATH, the e2e's stand-in bundle, aside: a hub must never
// be linked to the development Electron
export function appPath({ packaged, execPath, platform = process.platform, env = process.env }) {
  if (!packaged) return env.HUB_DESKTOP_APP_PATH || null;
  if (platform === "darwin") {
    const m = /^(\/.+?\.app)\/Contents\/MacOS\/[^/]+$/.exec(execPath);
    return m ? m[1] : null;
  }
  return path.dirname(execPath);
}

// does the app run from a place that goes away: a mounted image (/Volumes/…, the dmg) or the random read-only copy macOS
// starts a quarantined app from (App Translocation, …/AppTranslocation/<id>/d/Hub.app) — gone at the next start
export function transient(app) {
  return typeof app === "string" && (app.startsWith("/Volumes/") || app.includes("/AppTranslocation/"));
}

// the move into Applications meets an app of the same name there (Electron's conflictHandler type): "replace" — an
// earlier copy of this app (its identifier), "ask" — another program, never put in the Trash unasked; "no" — it runs
export function onConflict(type, mine, theirs) {
  if (type !== "exists") return "no";
  return mine && theirs === mine ? "replace" : "ask";
}

// "keep both": where this app goes beside the other one -> {path, own} or null. An earlier "keep both" of this app (a
// "<name> N.app" of its identifier, mine) is the place again — own: true, it is replaced, never a third copy beside it
// with its own login item; else the first free "<name> N.app"
export function besideName(dir, bundle, { mine = null, exists = fs.existsSync, idOf = bundleId } = {}) {
  const stem = path.basename(bundle, ".app");
  const names = Array.from({ length: 98 }, (_, i) => path.join(dir, `${stem} ${i + 2}.app`));
  const own = mine ? names.find((p) => exists(p) && idOf(p) === mine) : null;
  if (own) return { path: own, own: true };
  const free = names.find((p) => !exists(p));
  return free ? { path: free, own: false } : null;
}

// the bundle's identifier from its Info.plist (the XML a build writes), or null
export function bundleId(app, { read = (f) => fs.readFileSync(f, "utf8") } = {}) {
  if (!app || !app.endsWith(".app")) return null;
  let xml;
  try {
    xml = read(path.join(app, "Contents", "Info.plist"));
  } catch {
    return null;
  }
  const m = /<key>CFBundleIdentifier<\/key>\s*<string>([^<]*)<\/string>/.exec(xml);
  return m && ID.test(m[1]) ? m[1] : null;
}

// the environment of the script: a GUI app starts with a bare PATH; a hub's variables never come from whoever started
// the app (hubcmd.personsEnv); state — the hub's folder when it is not the default one (a repair or a link of that hub)
export function envFor({ env = process.env, home = os.homedir(), state = null } = {}) {
  const out = { ...personsEnv(env), PATH: ["/usr/bin", "/bin", "/usr/sbin", "/sbin", env.PATH || ""].filter(Boolean).join(":") };
  if (state && path.resolve(state) !== path.join(home, ".hub-core")) out.HUB_STATE_DIR = state;
  out.HUB_INSTALL_LOOK = "plain";
  return out;
}

// one line of fd 3 → an object, or null for anything that is not one of ours
export function parseLine(line) {
  let o;
  try {
    o = JSON.parse(line);
  } catch {
    return null;
  }
  if (!o || typeof o !== "object" || Array.isArray(o)) return null;
  if (typeof o.fail === "string") {
    return { fail: o.fail.slice(0, 2000), log: typeof o.log === "string" ? o.log : "", ...(o.offline === true ? { offline: true } : {}) };
  }
  if (typeof o.say === "string") return { say: o.say.slice(0, 2000) };
  if (!STEPS.includes(o.step)) return null;
  const out = { step: o.step };
  if (o.ok === true) out.ok = true;
  for (const k of ["done", "total"]) if (Number.isSafeInteger(o[k]) && o[k] >= 0) out[k] = o[k];
  return out;
}

// the course of one run, as the screen shows it: each step waits, runs, is done or failed; the bytes of each download,
// the speed and the time left; the failure in words with the install log (offline: the network was not there)
export class Course {
  constructor({ now = () => Date.now() } = {}) {
    this.now = now;
    this.reset();
  }

  reset() {
    this.states = Object.fromEntries(STEPS.map((s) => [s, "wait"]));
    this.bytes = Object.fromEntries(DOWNLOADS.map((s) => [s, { done: 0, total: 0 }]));
    this.first = {};        // step → [time, bytes] of its first size
    this.speeds = {};       // step → bytes a second
    this.said = "";
    this.error = null;      // {words, log, offline}
    this.status = "running";   // running, done, failed
    this.installed = false;    // failed with the hub installed and up: only its first downloads did not come
  }

  // the bytes a second of the downloads under way now, together
  get speed() {
    return DOWNLOADS.reduce((sum, s) => sum + (this.states[s] === "now" ? this.speeds[s] || 0 : 0), 0);
  }

  feed(o) {
    if (!o) return;
    if (o.fail !== undefined) {
      this.error = { words: o.fail, log: o.log, offline: o.offline === true };
      this.blame();
      return;
    }
    if (o.say !== undefined) {
      this.said = o.say;
      return;
    }
    // a step said nothing of its end: done once a later one starts — never one of the downloads that go side by side
    const i = PARALLEL.includes(o.step) ? STEPS.indexOf(PARALLEL[0]) : STEPS.indexOf(o.step);
    for (const s of STEPS.slice(0, i)) if (this.states[s] !== "done") this.states[s] = "done";
    this.states[o.step] = o.ok ? "done" : "now";
    const b = this.bytes[o.step];
    if (!b) return;
    if (o.total) b.total = o.total;
    if (o.done !== undefined) {
      const t = this.now();
      if (!this.first[o.step]) this.first[o.step] = [t, o.done];
      const [t0, b0] = this.first[o.step];
      if (t - t0 >= 1000 && o.done > b0) this.speeds[o.step] = ((o.done - b0) * 1000) / (t - t0);
      b.done = o.done;
    }
    if (o.ok) b.done = b.total;
  }

  // the end of the script: its exit code and the end of its stderr (the words of a setup.py older than the app)
  end(code, stderr = "") {
    if (code === 0) {
      for (const s of STEPS) this.states[s] = "done";
      this.status = "done";
      return;
    }
    this.status = "failed";
    this.installed = code === FETCH_FAILED;
    if (!this.error) {
      const last = String(stderr).trim().split("\n").filter(Boolean).at(-1) || "";
      this.error = { words: last.replace(/^Hub by Icons8 install: /, "") || this.said || "", log: "" };
    }
    if (!STEPS.some((s) => this.states[s] === "fail")) this.blame();
  }

  // which steps a failure is of: those that run (both downloads may); a refusal before any step said it began
  // (setup.py's checks) — the first one not done, never git that said nothing (an environment ready before: no download)
  blame() {
    const now = STEPS.filter((s) => this.states[s] === "now");
    const first = STEPS.find((s) => this.states[s] !== "done" && !(s === "git" && this.states[s] === "wait"));
    for (const s of now.length ? now : first ? [first] : []) this.states[s] = "fail";
  }

  // seconds left, or null when it cannot be told: the rest of the downloads under way at their speed — while the
  // environment downloads, the steps after it and the hub's own downloads at that same speed
  left() {
    if (this.status !== "running") return null;
    const speed = this.speed;
    if (speed <= 0) return null;
    const now = DOWNLOADS.filter((s) => this.states[s] === "now" && this.bytes[s].total);
    if (!now.length) return null;
    const rest = now.reduce((sum, s) => sum + Math.max(0, this.bytes[s].total - this.bytes[s].done), 0);
    // what comes after the download under way, at its speed: after the environment — git, the hub's steps and its
    // downloads; after git — the hub's steps and its downloads
    const after = this.states.env === "now" ? AFTER_ENV_S + AFTER_ENV_BYTES / speed
      : this.states.git === "now" ? AFTER_ENV_S + (AFTER_ENV_BYTES - GIT_BYTES) / speed : 0;
    return Math.round(rest / speed + after);
  }

  view() {
    return {
      status: this.status,
      steps: STEPS.map((id) => ({ id, state: this.states[id] })),
      bytes: Object.fromEntries(DOWNLOADS.map((s) => [s, { ...this.bytes[s] }])),
      speed: Math.round(this.speed),
      left: this.left(),
      error: this.error,
      installed: this.installed,
    };
  }
}

// the share of the whole install done, 0..1, for the bar: the downloads are most of the time — the environment (none
// from the .dmg, which carries it), git (≈ 65 MB), Claude Code (≈ 384 MB) and Chrome (≈ 193 MB)
const WEIGHTS = { check: 0.02, env: 0.25, git: 0.08, code: 0.05, service: 0.03, start: 0.07, claude: 0.33, chrome: 0.17 };
export function share(view) {
  let sum = 0;
  for (const { id, state } of view.steps) {
    const b = view.bytes?.[id];
    if (state === "done") sum += WEIGHTS[id];
    else if (state === "now" && b?.total) sum += WEIGHTS[id] * Math.min(1, b.done / b.total);
  }
  return Math.min(1, sum);
}

const MB = 1000000;
// the keys spelled out: the catalogs' check finds every text the app asks for by its full key
const STEP_TEXT = Object.freeze({ check: "app.setup.step_check", env: "app.setup.step_env", code: "app.setup.step_code",
  service: "app.setup.step_service", start: "app.setup.step_start", git: "app.setup.step_git",
  claude: "app.setup.step_claude", chrome: "app.setup.step_chrome" });
const TITLE = Object.freeze({ install: "app.setup.title_install", repair: "app.setup.title_repair" });
const SUB = Object.freeze({ install: "app.setup.sub_install", repair: "app.setup.sub_repair" });

// the words of the screen for a view (Course.view) — the screen's script only puts them in place. mode: "install" or
// "repair"; tr(key, params) — the window's language
export function render(view, tr, mode = "install") {
  if (!Object.hasOwn(TITLE, mode)) mode = "install";
  const steps = view.steps.map(({ id, state }) => {
    let detail = "";
    const b = view.bytes?.[id];
    if (state === "done") detail = tr("app.setup.done");
    else if (state === "now" && b?.total) {
      detail = tr("app.setup.mb_of", { done: Math.floor(b.done / MB), total: Math.max(1, Math.round(b.total / MB)) });
    }
    return { id, state, label: tr(STEP_TEXT[id]), detail };
  });
  let left = "";
  if (view.left !== null) left = view.left < 60 ? tr("app.setup.left_less") : tr("app.setup.left_min", { n: Math.round(view.left / 60) });
  const failed = view.status === "failed";
  const idle = view.status === "idle";   // no hub, and the app waits for a press to install one (a hub was just removed)
  return {
    status: view.status,
    title: failed ? tr(view.error?.offline ? "app.setup.offline" : "app.setup.failed") : idle ? tr("app.setup.title_none")
      : view.status === "done" ? tr("app.setup.finished") : tr(TITLE[mode]),
    sub: failed ? "" : idle ? tr("app.setup.sub_none") : tr(SUB[mode]),
    action: failed ? tr("app.setup.retry") : idle ? tr("app.setup.install") : "",
    open: failed && view.installed ? tr("app.setup.open_hub") : "",
    steps,
    share: share(view),
    left,
    speed: view.speed > 0 && view.steps.some((s) => DOWNLOADS.includes(s.id) && s.state === "now")
      ? tr("app.setup.speed", { n: (view.speed / MB).toFixed(1) }) : "",
    // no network before the hub was installed (git: the environment's installer speaks no language of the person's) —
    // the app's own words; after it, setup.py's words, in the person's language
    error: !failed ? "" : view.error?.offline && !view.installed ? tr("app.setup.offline_before")
      : (view.error?.words || tr("app.setup.failed_hint")),
    log: failed && view.error?.log ? view.error.log : "",
    note: tr("app.setup.note"),
  };
}

// start the script: its fd 3 read line by line into onLine(object); resolves {code, stderr} when it ends
export function run({ script, app, state = null, args = [], env = process.env, home = os.homedir(), spawn = spawnChild, onLine = () => {} }) {
  return new Promise((resolve) => {
    let child;
    try {
      child = spawn(BASH, [script, "--from-app", app, ...args], {
        env: envFor({ env, home, state }), stdio: ["ignore", "pipe", "pipe", "pipe"], windowsHide: true,
      });
    } catch (e) {
      resolve({ code: null, stderr: e.message });
      return;
    }
    let stderr = "";
    let rest = "";
    const keep = (chunk) => {
      stderr = (stderr + chunk).slice(-STDERR_TAIL);
    };
    child.stderr?.on("data", keep);
    child.stdout?.on("data", keep);   // the words of an older setup.py come on either
    child.stdio[3]?.on("data", (chunk) => {
      const lines = (rest + chunk).split("\n");
      rest = lines.pop();
      if (rest.length > 64 * 1024) rest = "";
      for (const line of lines) {
        const o = parseLine(line);
        if (o) onLine(o);
      }
    });
    child.on("error", (e) => resolve({ code: null, stderr: e.message }));
    child.on("close", (code) => resolve({ code, stderr }));
  });
}

// <state>/desktop.json as the app would have it: {"bundle_id", "path"}, or null (no app bundle to name)
export function linkOf(app) {
  const id = bundleId(app);
  return id ? { bundle_id: id, path: app } : null;
}

// write the link when it is not what the file says. -> true when it was written (the service's file then wants it too)
export function writeLink(state, link, { fsys = fs } = {}) {
  const file = path.join(state, LINK);
  try {
    const have = JSON.parse(fsys.readFileSync(file, "utf8"));
    if (have && have.bundle_id === link.bundle_id && have.path === link.path) return false;
  } catch { /* none yet, or unreadable: written anew */ }
  const part = `${file}.${process.pid}.part`;
  fsys.writeFileSync(part, JSON.stringify(link), { mode: 0o600 });
  fsys.chmodSync(part, 0o600);
  fsys.renameSync(part, file);
  return true;
}

// the link goes with the hub's uninstall from the app (§8): a hub's data left behind is not linked to anything
export function dropLink(state, { fsys = fs } = {}) {
  try {
    fsys.unlinkSync(path.join(state, LINK));
  } catch { /* none */ }
}

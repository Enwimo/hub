// The hub's desktop app (desktop/README.md): a window over each hub's own page on 127.0.0.1. The hub lives without it —
// its service, sessions and Telegram run with every window closed or the app gone; the app only shows.
import { app, nativeTheme, protocol } from "electron";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import * as csp from "./csp.mjs";
import * as hubs from "./hubs.mjs";
import * as i18n from "./i18n.mjs";
import * as policy from "./policy.mjs";
import { Token, hello } from "./proof.mjs";
import * as screens from "./screens.mjs";
import * as hubwindow from "./hubwindow.mjs";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));   // desktop/ (app.asar when built)
const RETRY_MS = 2000;
const RETRY_MAX_MS = 15000;
const DENIED_MAX = 50;

// a run of the app's own e2e: its data, log and single-instance lock away from an app this machine really uses
if (process.env.HUB_DESKTOP_USER_DATA) {
  app.setPath("userData", process.env.HUB_DESKTOP_USER_DATA);
  app.setAppLogsPath(path.join(process.env.HUB_DESKTOP_USER_DATA, "logs"));
}

// every renderer in the OS sandbox, whatever a window asks (security checklist 4); before "ready"
app.enableSandbox();
protocol.registerSchemesAsPrivileged([{ scheme: "hubapp", privileges: { standard: true, secure: true } }]);

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  start();
}

function logFile() {
  return path.join(app.getPath("logs"), "main.log");
}

function log(line) {
  try {
    fs.mkdirSync(app.getPath("logs"), { recursive: true });
    const file = logFile();
    if (fs.existsSync(file) && fs.statSync(file).size > 2 * 1024 * 1024) fs.renameSync(file, file + ".1");
    fs.appendFileSync(file, `${new Date().toISOString()} ${line}\n`, { mode: 0o600 });
  } catch { /* the log is a help, never a reason to fail */ }
}

// the windows' places, per hub: <userData>/windows.json
const windows = {
  file: () => path.join(app.getPath("userData"), "windows.json"),
  read() {
    try {
      return JSON.parse(fs.readFileSync(this.file(), "utf8")) || {};
    } catch {
      return {};
    }
  },
  save(name, win) {
    const all = this.read();
    all[name] = { bounds: win.getNormalBounds(), maximized: win.isMaximized(), fullscreen: win.isFullScreen() };
    try {
      fs.mkdirSync(path.dirname(this.file()), { recursive: true });
      fs.writeFileSync(this.file(), JSON.stringify(all), { mode: 0o600 });
    } catch (e) {
      log(`windows.json: ${e.message}`);
    }
  },
};

let quitting = false;
const open = new Map();   // hub name -> Hub

class Hub {
  constructor(entry) {
    this.entry = entry;
    this.token = new Token(entry.state);
    this.info = null;
    this.state = "starting";
    this.win = null;
    this.ses = null;
    this.pending = null;   // a route asked for before the page was there
    this.timer = null;
    this.wait = RETRY_MS;
    this.asking = null;   // the hello on its way: one at a time
    this.denied = new Map();   // what the window's content policy blocked: source -> the first report
  }

  // a violation of the window's content policy (csp.violation): logged once per source, at most DENIED_MAX sources
  // (any script of the page can post a report: it must not fill the log or the memory)
  blocked(v) {
    if (!v) return;
    const source = csp.blockedSource(v);
    if (this.denied.has(source) || this.denied.size >= DENIED_MAX) return;
    this.denied.set(source, v);
    log(`blocked in ${this.entry.name}'s window: ${v.directive} ${source} (${v.source}:${v.line ?? "?"})`);
  }

  // a window opened before the main hub was installed: where it lives may only now be known (its agent, its folder)
  located() {
    if (!this.entry.guess) return;
    const found = hubs.mainHub();
    if (!found) return;
    this.entry = found;
    this.token = new Token(found.state);
  }

  title() {
    return this.info?.name || this.entry.title || app.getName();
  }

  lang() {
    return i18n.pick(ROOT, [this.info?.lang, ...app.getPreferredSystemLanguages()]);
  }

  downloads() {
    return app.getPath("downloads");
  }

  // the window: made once, shown once its first paint is there
  window() {
    if (this.win && !this.win.isDestroyed()) return this.win;
    const ses = hubwindow.sessionOf(this.entry.name);
    if (this.ses !== ses) {   // the guard first: the window takes the session's user agent when it is made
      this.ses = ses;
      hubwindow.harden(ses, this, { log, onForeign: () => this.foreign(), version: app.getVersion() });
      ses.protocol.handle("hubapp", (req) => this.screen(req));
    }
    const win = hubwindow.create(this, ses, windows.read()[this.entry.name]);
    this.win = win;
    this.state = "starting";   // a new window knows nothing yet: a route asked now waits for hello (go)
    win.webContents.on("page-title-updated", () => win.setTitle(this.title()));
    win.on("close", (event) => {
      windows.save(this.entry.name, win);
      if (quitting || !keepWarm()) return;
      event.preventDefault();   // closing hides: the page stays alive behind it, the next open is at once
      win.hide();
    });
    win.on("closed", () => {
      if (this.win !== win) return;
      this.win = null;
      clearTimeout(this.timer);
    });
    this.connect();
    return win;
  }

  alive() {
    return !!this.win && !this.win.isDestroyed();
  }

  reveal() {
    const win = this.window();
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
  }

  // the hub's page when hello proves it is ours; the app's status screen otherwise, tried again after a pause
  async connect() {
    clearTimeout(this.timer);
    if (!this.alive() || this.asking) return;   // a hello already on its way decides for this one too
    const win = this.win;
    this.located();
    let got;
    try {
      this.asking = hello(this.entry, this.token);
      got = await this.asking;
    } finally {
      this.asking = null;
    }
    if (!this.alive()) return;   // closed (or quitting) while hello was on its way
    if (this.win !== win) return this.connect();   // a new window came meanwhile: its own hello
    if (got.state === "ok") {
      this.info = got.info;
      this.entry = { ...this.entry, files: hubs.filesFrom(got.info, this.entry.files) };
      this.state = "ok";
      this.wait = RETRY_MS;
      const route = this.pending;
      this.pending = null;
      const url = route?.files && this.entry.files ? `${this.entry.files}/` : `${this.entry.web}/${route?.hash || ""}`;
      this.win.loadURL(url).catch((e) => log(`load ${this.entry.name}: ${e.message}`));
      return;
    }
    if (got.state !== this.state || !this.win.webContents.getURL().startsWith("hubapp://status")) {
      this.state = got.state;
      this.win.loadURL(hubwindow.statusUrl(got.state)).catch((e) => log(`status ${this.entry.name}: ${e.message}`));
    }
    log(`hub ${this.entry.name}: ${got.state}`);
    if (got.state === "old") return;   // waits for a press: "Try again"
    this.timer = setTimeout(() => this.connect(), this.wait);
    this.wait = Math.min(this.wait * 2, RETRY_MAX_MS);
  }

  // an answer of the hub's port failed its proof: the page goes, the status screen says so and we ask again
  foreign() {
    if (this.state !== "ok" || !this.alive()) return;
    this.state = "foreign";
    this.win.loadURL(hubwindow.statusUrl("foreign")).catch(() => {});
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.connect(), RETRY_MS);
  }

  screen(req) {
    const u = new URL(req.url);
    if (u.host !== "status") return new Response("", { status: 404 });
    const lang = this.lang();
    const html = screens.status(u.searchParams.get("state"), (k) => i18n.t(ROOT, lang, k), { lang, dark: nativeTheme.shouldUseDarkColors });
    return new Response(html, { headers: { "Content-Type": "text/html; charset=utf-8", "Content-Security-Policy": screens.CSP } });
  }

  // a route of a link (policy.deepLink): to the page at once when it is there, else once it comes
  go(route) {
    const win = this.window();
    if (this.state === "ok") {
      const url = route.files && this.entry.files ? `${this.entry.files}/` : `${this.entry.web}/${route.hash || ""}`;
      win.loadURL(url).catch((e) => log(`route ${this.entry.name}: ${e.message}`));
    } else {
      this.pending = route;
    }
    this.reveal();
    if (route.ack) this.acknowledge(route.ack);
  }

  // `hub open` waits for this file to know the window came: the link's ack, one line, 0600
  acknowledge(ack) {
    try {
      fs.writeFileSync(path.join(this.entry.state, "desktop-open.ack"), ack + "\n", { mode: 0o600 });
    } catch (e) {
      log(`ack ${this.entry.name}: ${e.message}`);
    }
  }
}

// closing a window hides it where the app stays reachable without one: the Dock and the menu bar of a Mac. Elsewhere
// (no tray yet) closing the last window quits, or the app would run on with nothing to bring it back
function keepWarm() {
  const set = process.env.HUB_DESKTOP_KEEP_WARM;
  return set === "1" || (set !== "0" && process.platform === "darwin");
}

function hubOf(contents) {
  for (const hub of open.values()) if (hub.ses && contents.session === hub.ses) return hub;
  return null;
}

// guess: with no hub installed at all, the main hub where it would be — its window says the hub is not running and
// opens its page once one comes up (Hub.located). A link never guesses: it names a hub that is there
function hubFor(name, { guess = false } = {}) {
  if (open.has(name)) return open.get(name);
  const entry = hubs.all().find((e) => e.name === name) || (guess && name === hubs.MAIN ? hubs.mainDefault() : null);
  if (!entry) return null;
  const hub = new Hub(entry);
  open.set(name, hub);
  return hub;
}

function onAction(verb, contents) {
  const hub = hubOf(contents);
  if (hub && verb === "retry") {
    hub.wait = RETRY_MS;
    hub.connect();
  }
}

function link(url) {
  const route = policy.deepLink(url);
  if (!route) {
    log(`link refused: ${String(url).slice(0, 200)}`);
    return false;
  }
  const hub = hubFor(route.hub);
  if (!hub) {
    log(`link to an unknown hub: ${route.hub}`);
    return false;
  }
  hub.go(route);
  return true;
}

function linkIn(argv) {
  return (argv || []).find((a) => typeof a === "string" && a.startsWith("agentshub:"));
}

// with no link: every hub of the machine gets its window; none at all — the main one's, which says so
function openAll() {
  const found = hubs.all();
  if (!found.length) log("no hub on this machine");
  for (const name of found.length ? found.map((e) => e.name) : [hubs.MAIN]) hubFor(name, { guess: true })?.window();
}

function showAll() {
  if (open.size) for (const hub of open.values()) hub.reveal();
  else openAll();
}

const coldLinks = [];   // links macOS handed over before "ready" (open-url): they decide what opens first

function start() {
  app.on("web-contents-created", (event, contents) => {
    hubwindow.guard(contents, { hubOf, onAction, log });
  });
  app.on("second-instance", (event, argv) => {
    const url = linkIn(argv);
    if (!(url && link(url))) showAll();
  });
  app.on("open-url", (event, url) => {   // macOS: agentshub:// links
    event.preventDefault();
    if (app.isReady()) link(url);
    else coldLinks.push(url);
  });
  app.on("activate", showAll);
  app.on("before-quit", () => { quitting = true; });
  app.on("window-all-closed", () => {
    // the windows only hide; this comes with quitting, or with "keep warm" off: the app has nothing to show
    if (process.platform !== "darwin") app.quit();
  });
  app.whenReady().then(() => {
    nativeTheme.themeSource = "system";
    log(`start ${app.getVersion()} electron ${process.versions.electron}`);
    const urls = [...coldLinks.splice(0), linkIn(process.argv)].filter(Boolean);
    const shown = urls.map((u) => link(u)).filter(Boolean).length;   // every link: each `hub open` waits for its ack
    if (!shown) openAll();
  });
}

// The hub's desktop app (desktop/README.md): a window over each hub's own page on 127.0.0.1. The hub lives without it —
// its service, sessions and Telegram run with every window closed or the app gone; the app only shows.
import { BrowserWindow, Notification, app, autoUpdater, crashReporter, dialog, nativeTheme, net, protocol, shell, webContents } from "electron";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { AppSettings } from "./appsettings.mjs";
import { AppUi } from "./appui.mjs";
import * as csp from "./csp.mjs";
import * as ctxmenu from "./ctxmenu.mjs";
import * as hubcmd from "./hubcmd.mjs";
import * as hubs from "./hubs.mjs";
import * as i18n from "./i18n.mjs";
import * as install from "./install.mjs";
import * as policy from "./policy.mjs";
import * as darwin from "./platform/darwin.mjs";
import * as platforms from "./platform/index.mjs";
import * as linux from "./platform/linux.mjs";
import * as win32 from "./platform/win32.mjs";
import { Token, hello } from "./proof.mjs";
import * as screens from "./screens.mjs";
import { Store } from "./settings.mjs";
import * as waiting from "./waiting.mjs";
import * as hubwindow from "./hubwindow.mjs";
import * as updates from "./update.mjs";
import * as report from "./report.mjs";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));   // desktop/ (app.asar when built)
const RETRY_MS = 2000;
const RETRY_MAX_MS = 15000;
const DENIED_MAX = 50;
// a hub whose service is there and that has not answered this long is "stuck" (spec §6.1: up to 2 min, then its log and a
// start); the app's e2e asks for less (HUB_DESKTOP_STUCK_MS), a built app never
const STUCK_MS = !app.isPackaged && Number(process.env.HUB_DESKTOP_STUCK_MS) > 0 ? Number(process.env.HUB_DESKTOP_STUCK_MS) : 120000;

// the e2e's steering (the main hub's ports of hubs.mjs mainPorts, the Mac's platform file) is taken by a checkout and
// by a built app of the e2e mode (tools/package/desktop.py writes it; never published) — never by a release: without
// its ports the e2e of a built app would ask the machine's own hub
const E2E_KNOBS = !app.isPackaged || platforms.buildMode(ROOT) === "e2e";
// a check build (desktop.py --only-hub): the hubs it may see, by name; null — all of this machine's. A checkout takes
// them from HUB_DESKTOP_ONLY (the e2e of a check build's first run), a built app only from its build
const ONLY = app.isPackaged ? platforms.buildOnly(ROOT) : platforms.onlyOf(process.env.HUB_DESKTOP_ONLY || null);
// the hub the setup screen installs when none of the app's hubs is there: the main one, or a check build's own instance
const OWN = platforms.installs(ONLY, hubs.MAIN);
// a check build is another app (its own identifier, tools/package/desktop.py): its data, log and single-instance lock
// apart too — a person's own Hub on that machine keeps its windows, settings and lock, and nothing of it is trashed
if (ONLY && !process.env.HUB_DESKTOP_USER_DATA) {
  app.setPath("userData", path.join(app.getPath("appData"), platforms.checkFolder(ONLY)));
  app.setAppLogsPath(path.join(app.getPath("userData"), "logs"));
}
if (!E2E_KNOBS) for (const k of ["HUB_DESKTOP_WEB_PORT", "HUB_DESKTOP_FILES_PORT"]) delete process.env[k];

// a run of the app's own e2e: its data, log and single-instance lock away from an app this machine really uses
if (process.env.HUB_DESKTOP_USER_DATA) {
  app.setPath("userData", process.env.HUB_DESKTOP_USER_DATA);
  app.setAppLogsPath(path.join(process.env.HUB_DESKTOP_USER_DATA, "logs"));
}

// crash reports of the team's build only (report.mjs; its DSN comes with the build), before anything can crash; the
// person's setting says whether they leave ("Send crash reports", on by default as the installer's are)
const reportConf = app.isPackaged ? report.settings(ROOT) : null;
const reporter = report.start(reportConf, { release: app.getVersion(), crashReporter, fetch: (u, o) => net.fetch(u, o),
  ready: app.whenReady(), log: (line) => log(line),
  enabled: reportConf ? new Store(path.join(app.getPath("userData"), "app-settings.json")).get().crashReports : false });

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
  forget(name) {
    const all = this.read();
    if (!Object.hasOwn(all, name)) return;
    delete all[name];
    try {
      fs.writeFileSync(this.file(), JSON.stringify(all), { mode: 0o600 });
    } catch (e) {
      log(`windows.json: ${e.message}`);
    }
  },
};

// what is of one OS only (spec §14): darwin.mjs has the Mac's menus, Dock, menu bar icon; the others are empty for now
const platform = { darwin, win32, linux }[platforms.choose(process.platform, process.env, !E2E_KNOBS)];
let native = null;       // the running platform file (platform.install), or null
let appSettings = null;  // the app's own settings in effect (appsettings.mjs)
let appui = null;        // the settings window and the find bar (appui.mjs)
let lastFocused = null;  // the name of the hub whose window was in front last

let quitting = false;
const open = new Map();   // hub name -> Hub

function changed(opts) {
  native?.changed(opts);
}

// The app's own update (update.mjs): only a built app that names its delivery server (or the open build's pages) asks;
// a new release is told once, a release below the minimum (the server's or a hub's hello) asks once per run
let updater = null;
let askedBelow = false;
let updateNote = null;
function startUpdates() {
  const src = app.isPackaged ? updates.source(ROOT) : null;
  const u = new updates.Updater({
    src, version: app.getVersion(), platform: updates.platformOf(), appPath: install.appPath({ packaged: app.isPackaged, execPath: process.execPath }),
    fetch: (url, opts) => net.fetch(url, { ...opts, cache: "no-store" }), autoUpdater, log,
    openExternal: (url) => shell.openExternal(url),
    lang: () => uiLang(), hubMins: () => [...open.values()].map((h) => h.info?.desktop_min),
    changed: () => { changed(); belowMin(u); },
    beforeInstall: () => { quitting = true; },   // Squirrel's restart is a real quit (main's before-quit, windows' close)
    installFailed: () => { quitting = false; },  // it did not happen: the windows are kept again, ⌘Q asks again
    notify: (o) => {
      if (!Notification.isSupported()) return;
      // kept while it is on screen: a notification the GC took has no click any more
      const n = new Notification({ title: tr("app.update.notify_title", { version: o.latest }), body: o.notes || tr("app.update.notify_body") });
      n.on("click", () => u.install());   // a press, as in the menu: nothing downloads before one
      n.on("close", () => { if (updateNote === n) updateNote = null; });
      updateNote = n;
      n.show();
    },
    // "Check for Updates…" from the menu says what it found: up to date, below a minimum nothing meets yet, or why it
    // could not ask
    answered: (v) => {
      if (v.state === "available" && v.version) return;   // the menu offers it now
      if (v.below && !v.version) return noRelease(v);
      dialog.showMessageBox({ type: v.error ? "warning" : "info", buttons: [tr("app.update.ok")],
        message: tr(v.error ? "app.update.failed" : "app.update.up_to_date", { version: app.getVersion() }),
        detail: v.error ? String(v.error).slice(0, 300) : "" });
    },
    noRelease: (v) => noRelease(v),
  });
  if (src) {
    setTimeout(() => u.check(), 60 * 1000);   // not at the start: the window first
    setInterval(() => u.check(), updates.EVERY_MS).unref?.();
  }
  return u;
}

// below the minimum: once per run, the app asks to update itself (the hub's page goes on working meanwhile)
async function belowMin(u) {
  const v = u.view();
  if (!v.below || askedBelow || v.state !== "available") return;
  askedBelow = true;
  if (!v.version) return noRelease(v);   // nothing newer to take yet: only words, no button that leads nowhere
  const { response } = await dialog.showMessageBox({
    type: "warning", message: tr("app.update.below_title"), detail: tr("app.update.below_detail", { min: v.min, version: app.getVersion() }),
    buttons: [tr(v.how === "squirrel" ? "app.update.below_install" : "app.update.below_download"), tr("app.update.later")],
    defaultId: 0, cancelId: 1,
  });
  if (response === 0) u.install();
}

// below the minimum, and no release that meets it is published yet: the app says so
function noRelease(v) {
  return dialog.showMessageBox({ type: "warning", buttons: [tr("app.update.ok")], message: tr("app.update.below_title"),
    detail: tr("app.update.no_release", { min: v.min, version: app.getVersion() }) });
}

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
    this.waiting = 0;     // the questions waiting for the owner: the page's own count, from its title "(N) name"
    this.quiet = false;   // the window is made but not shown (the app started by the login)
    this.downSince = null;   // since when nobody answers on its port (stuck after STUCK_MS)
    this.linked = false;     // its service was given the app's link this run (linkApp)
  }

  // nobody answers on the hub's port (spec §6.1): "missing" — the main hub's folder is there and its service is not (a
  // repair puts it back); "stuck" — the service is there and nothing has answered for STUCK_MS; else "down"
  silence() {
    const now = Date.now();
    if (this.downSince === null) this.downSince = now;
    const checked = platform.traits.services && this.entry.name === hubs.MAIN && !this.entry.guess;
    if (checked) {
      const found = hubs.mainHub();
      this.entry = { ...this.entry, service: found?.service ?? null };
    }
    return hubs.silenceState({ checked, service: this.entry.service, hubThere: checked && hubs.hubIn(this.entry.state),
      downFor: now - this.downSince, stuckMs: STUCK_MS });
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

  get name() {
    return this.entry.name;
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

  // a page of this hub asks to record the screen: the picker over the window that asked (askOk has passed: the main frame)
  shareScreen(request) {
    const contents = request.frame ? webContents.fromFrame(request.frame) : null;
    const parent = (contents && BrowserWindow.fromWebContents(contents)) || this.win;
    return appui.pickScreen({ parent, contents, who: this.title() });
  }

  // the window: made once, shown once its first paint is there
  window() {
    if (this.win && !this.win.isDestroyed()) return this.win;
    const ses = hubwindow.sessionOf(this.entry.name);
    if (this.ses !== ses) {   // the guard first: the window takes the session's user agent when it is made
      this.ses = ses;
      guardSession(ses, this);
    }
    const win = hubwindow.create(this, ses, windows.read()[this.entry.name]);
    this.win = win;
    this.state = "starting";   // a new window knows nothing yet: a route asked now waits for hello (go)
    this.revealed = false;
    win.webContents.on("page-title-updated", (event, title) => {
      win.setTitle(this.title());
      const n = waiting.fromTitle(title);
      if (n !== this.waiting) {
        this.waiting = n;
        changed();
      }
    });
    win.on("close", (event) => {
      if (this.revealed) windows.save(this.entry.name, win);   // a window never shown holds the default place, not the person's
      if (quitting || !keepWarm()) return;
      event.preventDefault();   // closing hides: the page stays alive behind it, the next open is at once
      win.hide();
    });
    win.on("closed", () => {
      if (this.win !== win) return;
      this.win = null;
      this.waiting = 0;
      clearTimeout(this.timer);
      changed({ windows: true });
    });
    for (const ev of ["show", "hide", "minimize", "restore"]) win.on(ev, () => changed({ windows: true }));
    win.on("focus", () => {
      lastFocused = this.name;
      changed();
    });
    win.on("blur", () => changed());
    this.connect();
    return win;
  }

  alive() {
    return !!this.win && !this.win.isDestroyed();
  }

  reveal() {
    this.quiet = false;
    const win = this.window();
    this.revealed = true;
    native?.willShow();   // a Mac app with no window is out of the Dock: it must be back in it before the window shows
    const saved = this.saved;   // the place it had: applied once, at the first show
    this.saved = null;
    if (saved?.maximized) win.maximize();
    if (saved?.fullscreen) win.setFullScreen(true);
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
    native?.didShow();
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
    if (got.state === "down") got = { state: this.silence() };
    else this.downSince = null;
    if (got.state === "ok") {
      linkApp(this);
      // a window already on the hub's page (the hub still answered, or came back with the page alive) is left alone: a
      // reload would take its route, its draft and its scroll away
      const staying = this.state === "ok" && !this.pending && policy.isHub(win.webContents.getURL(), this.entry);
      this.info = got.info;
      this.entry = { ...this.entry, files: hubs.filesFrom(got.info, this.entry.files) };
      this.state = "ok";
      changed();
      this.wait = RETRY_MS;
      if (staying) return;
      const route = this.pending;
      this.pending = null;
      const url = route?.files && this.entry.files ? `${this.entry.files}/` : `${this.entry.web}/${route?.hash || ""}`;
      this.win.loadURL(url).catch((e) => log(`load ${this.entry.name}: ${e.message}`));
      return;
    }
    if (got.state !== this.state || !this.win.webContents.getURL().startsWith("hubapp://status")) {
      this.state = got.state;
      changed();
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
    changed();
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

// A hub's session (its partition, by name) lives as long as the app; a Hub object does not — a removed hub's goes, and a
// hub of the same name installed again in this run gets a new one. The guard and the hubapp: handler are put on a session
// once (a second protocol.handle throws, a second harden doubles every listener) and always act for its current Hub
const SESSIONS = new WeakMap();   // session -> {hub}
function guardSession(ses, hub) {
  let slot = SESSIONS.get(ses);
  if (slot) {
    slot.hub = hub;
    return;
  }
  slot = { hub };
  SESSIONS.set(ses, slot);
  const current = {
    get entry() { return slot.hub.entry; },
    get token() { return slot.hub.token; },
    downloads: () => slot.hub.downloads(),
    blocked: (v) => slot.hub.blocked(v),
  };
  hubwindow.harden(ses, current, { log, onForeign: () => slot.hub.foreign(), share: (request) => slot.hub.shareScreen(request), version: app.getVersion() });
  ses.protocol.handle("hubapp", (req) => slot.hub.screen(req));
}

// closing a window hides it where the app stays reachable without one: the Dock and the menu bar of a Mac. Elsewhere
// (no tray yet) closing the last window quits, or the app would run on with nothing to bring it back.
// The person's "keep the hub ready in the background" setting says no: windows close for real (no page behind them, no
// notifications until the next open), and the app stays, as an accessory with its menu bar icon — that icon is its door
function keepWarm() {
  const set = process.env.HUB_DESKTOP_KEEP_WARM;
  if (set === "1") return true;
  return set !== "0" && platform.traits.keepWarm && (appSettings ? appSettings.store.get().keepWarm : true);
}

// the language of the app's own menus and screens: the main hub's, else any hub's, else the system's
function uiLang() {
  const hub = open.get(hubs.MAIN) || [...open.values()][0];
  return hub ? hub.lang() : i18n.pick(ROOT, app.getPreferredSystemLanguages());
}

function tr(key, params) {
  return i18n.t(ROOT, uiLang(), key, params);
}

// the person turned "keep the hub ready" off: the hidden windows go for real, with their pages and notifications
function settingChanged(key) {
  if (key === "crashReports") reporter?.enable(appSettings.store.get().crashReports);
  if (key !== "keepWarm" || keepWarm()) return;
  for (const hub of open.values()) if (hub.alive() && !hub.win.isVisible() && !hub.win.isMinimized()) hub.win.close();
}

// the global shortcut: the main hub's window shows, or hides when it is the one in front
function toggleMain() {
  const hub = hubFor(hubs.MAIN, { guess: true });
  if (!hub) return showAll();   // no main hub yet: the install screen
  const win = hub.alive() ? hub.win : null;
  const verb = waiting.toggleAction({ exists: !!win, visible: win?.isVisible(), focused: win?.isFocused(), minimized: win?.isMinimized() });
  if (verb === "hide") win.hide();
  else hub.reveal();
}

function quitNow() {
  quitting = true;
  app.quit();
}

function hubOf(contents) {
  for (const hub of open.values()) if (hub.ses && contents.session === hub.ses) return hub;
  return null;
}

// guess: with no hub installed at all, the main hub where it would be — its window says the hub is not running and
// opens its page once one comes up (Hub.located). A link never guesses: it names a hub that is there
function hubFor(name, { guess = false } = {}) {
  if (open.has(name)) return open.get(name);
  // where the app installs a hub itself (platform.traits.install) a missing main hub is the install screen's, not a guess
  const entry = present().find((e) => e.name === name)
    || (guess && name === hubs.MAIN && !platform.traits.install && mainAllowed() ? hubs.mainDefault() : null);
  if (!entry) return null;
  const hub = new Hub(entry);
  open.set(name, hub);
  return hub;
}

// a press on a hub's status screen; each only where its screen offers it (a page could navigate to any status screen)
function onAction(verb, contents) {
  const hub = hubOf(contents);
  if (!hub) return;
  if (verb === "retry") {
    hub.wait = RETRY_MS;
    hub.connect();
  } else if (verb === "repair" && hub.state === "missing") {
    setup.start("repair", hub.entry.state);
  } else if (verb === "start" && hub.state === "stuck") {
    hubcmd.run("on", hub.entry).then((r) => {
      log(`hub on ${hub.name}: ${r.code} ${r.message.split("\n").at(-1) || ""}`);
      hub.downSince = null;   // two minutes more before it is "stuck" again
      hub.wait = RETRY_MS;
      hub.connect();
    });
  } else if (verb === "log" && hub.state === "stuck") {
    const file = path.join(hub.entry.state, "logs", "hub-up.log");
    if (fs.existsSync(file)) shell.showItemInFolder(file);
    else shell.openPath(hub.entry.state);
  }
}

// ---- the install, the link with the service, the removal (spec §6, §8) ------------------------------------------------

function installer() {
  return install.installerPath({ packaged: app.isPackaged, resources: process.resourcesPath, root: ROOT });
}

// the app's own bundle (…/Hub.app), when it is one: what desktop.json names and what goes to the Trash
function appBundle() {
  const p = install.appPath({ packaged: app.isPackaged, execPath: process.execPath });
  return p && p.endsWith(".app") && fs.existsSync(p) ? p : null;
}

// a hub that proved itself: its <state>/desktop.json names this app, and when that changed, its service's file gets the
// app's identifier (`install.sh --from-app --associate`: the file only — launchd reads it at the next sign-in)
function linkApp(hub) {
  if (hub.linked || !platform.traits.links) return;
  hub.linked = true;
  const bundle = appBundle();
  const link = bundle && install.linkOf(bundle);
  if (!link) return;
  let wrote;
  try {
    wrote = install.writeLink(hub.entry.state, link);
  } catch (e) {
    log(`desktop.json of ${hub.name}: ${e.message}`);
    return;
  }
  if (!wrote) return;
  log(`linked ${hub.name} to ${link.bundle_id}`);
  const args = ["--associate", ...(hub.name === hubs.MAIN ? [] : ["--instance", hub.name])];
  install.run({ script: installer(), app: bundle, state: hub.entry.state, args })
    .then(({ code, stderr }) => log(`associate ${hub.name}: ${code} ${stderr.trim().split("\n").at(-1) || ""}`));
}

// the install of the app's hub on the setup screen (the main one; a check build's own instance): the line's install.sh
// of this release (install.mjs). mode "install" (no hub here), "repair" (the main hub's folder without its service),
// "idle" (a hub was just removed: installing again waits for a press)
class Setup {
  constructor() {
    this.course = new install.Course();
    this.mode = "install";
    this.state = null;
    this.name = null;   // the hub this run puts in place (start)
    this.running = null;
  }

  busy() {
    return !!this.running;
  }

  idle() {
    this.mode = "install";
    this.course.reset();
    this.course.status = "idle";
    appui.openSetup(this);
  }

  start(mode = "install", state = null) {
    if (this.running) {
      appui.openSetup(this);
      return;
    }
    this.mode = mode;
    this.state = state;
    // a repair is the main hub's (its folder with no service); an install puts in place the app's own hub (OWN)
    this.name = mode === "repair" ? hubs.MAIN : OWN;
    this.course.reset();
    appui.openSetup(this);
    const script = installer();
    // --from-app takes a folder: a checkout's run names desktop/ (no bundle — nothing is linked to the development Electron)
    const self = install.appPath({ packaged: app.isPackaged, execPath: process.execPath }) || ROOT;
    const seed = install.seedPath({ packaged: app.isPackaged, resources: process.resourcesPath, mode,
                                    env: E2E_KNOBS ? process.env : {} });
    log(`install (${mode}): ${script}${seed ? ` --seed ${seed}` : ""}`);
    this.running = install.run({
      script, app: self, state, args: install.argsFor({ seed, instance: this.name === hubs.MAIN ? null : this.name }),
      onLine: (o) => {
        this.course.feed(o);
        appui.pushSetup();
      },
    }).then(({ code, stderr }) => {
      this.running = null;
      log(`install (${mode}) exit ${code}${code ? `: ${stderr.trim().split("\n").at(-1) || ""}` : ""}`);
      this.course.end(code, stderr);
      appui.pushSetup();
      if (code === 0) this.done();
    });
  }

  // the hub is there: its window (hello, then the page) takes the place of the setup screen
  done() {
    forgotten.clear();   // a hub is installed again: none is passed over any more
    const hub = hubFor(this.name || hubs.MAIN, { guess: true });
    if (!hub) {
      log(`install: no hub ${this.name || hubs.MAIN} to open after it`);   // the screen stays, "Try again" on it
      return;
    }
    hub.located();
    hub.downSince = null;
    hub.wait = RETRY_MS;
    if (hub.alive()) hub.connect();
    hub.reveal();
    appui.closeSetup();
  }

  view() {
    return install.render(this.course.view(), tr, this.mode);
  }

  retry() {
    if (!this.running && (this.course.status === "failed" || this.course.status === "idle")) this.start(this.mode, this.state);
  }

  // the hub is installed and up, only its first downloads did not come (setup.py's code 6): its window all the same —
  // its page's own setup bar goes on with them
  openHub() {
    if (!this.running && this.course.status === "failed" && this.course.installed) this.done();
  }

  showLog() {
    const file = this.course.error?.log;
    if (file && fs.existsSync(file)) shell.showItemInFolder(file);
  }
}

const setup = new Setup();
let removed = false;   // a hub was removed in this run: with none left, the app does not install one again by itself

// The main hub the person removed without its data: `hub uninstall` takes its service and keeps ~/.hub-core, which the
// app would otherwise take for a hub to repair (§6.1). Its folder is written down (<userData>/forgotten.json) and passed
// over while it has no service; an install (the app's or the line's) brings it back
const forgotten = {
  file: () => path.join(app.getPath("userData"), "forgotten.json"),
  read() {
    try {
      const got = JSON.parse(fs.readFileSync(this.file(), "utf8"));
      return Array.isArray(got) ? got.filter((s) => typeof s === "string") : [];
    } catch {
      return [];
    }
  },
  write(list) {
    try {
      fs.mkdirSync(path.dirname(this.file()), { recursive: true });
      fs.writeFileSync(this.file(), JSON.stringify(list), { mode: 0o600 });
    } catch (e) {
      log(`forgotten.json: ${e.message}`);
    }
  },
  add(state) {
    const list = this.read();
    if (!list.includes(path.resolve(state))) this.write([...list, path.resolve(state)]);
  },
  clear() {
    if (this.read().length) this.write([]);
  },
};

// the hubs of this machine the app shows: hubs.all() but a forgotten main hub that still has no service; a check build
// (ONLY) sees only the hubs it was made for — a person's own hubs on that machine are neither read nor asked
function present() {
  const gone = forgotten.read();
  return hubs.all({ only: ONLY }).filter((e) => !(e.name === hubs.MAIN && !e.service && gone.includes(path.resolve(e.state))));
}

let checkNone = null;   // the check build's "no hub for this build" sheet while it is up

// may this app have a main hub at all (a check build made for its own instance only: no)
function mainAllowed() {
  return !ONLY || ONLY.includes(hubs.MAIN);
}

// the app lets go of a hub that was removed: its windows, their place, its link
function forget(hub) {
  removed = true;
  if (hub.name === hubs.MAIN) forgotten.add(hub.entry.state);
  open.delete(hub.name);
  clearTimeout(hub.timer);
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed() && hub.ses && win.webContents.session === hub.ses) win.destroy();
  }
  hub.win = null;
  windows.forget(hub.name);
  install.dropLink(hub.entry.state);
  changed({ windows: true });
}

// another hub on this machine than the one removed (§6.1: an agent, a folder, the registry)
function othersLeft(name) {
  return present().some((e) => e.name !== name);
}

// the app and its own data to the Trash, then it quits (the last hub was removed, the person said so)
async function trashApp() {
  const bundle = appBundle();
  for (const p of [app.getPath("userData"), bundle]) {
    if (!p) continue;
    try {
      await shell.trashItem(p);
    } catch (e) {
      log(`trash ${p}: ${e.message}`);
    }
  }
  quitNow();
}

function link(url) {
  if (moving) {   // after the answer to the move: here, or in the copy in Applications (keepLinks)
    coldLinks.push(url);
    keepLinks([...coldLinks, linkIn(process.argv)].filter(Boolean));
    return true;
  }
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
  return (argv || []).find((a) => typeof a === "string" && a.startsWith("icons8-hub:"));
}

// with no link: every hub of the machine gets its window; none at all — the main one's, which says so
// quiet: the windows are made and load their pages, but stay hidden (the app started by the login)
// No hub at all where the app can install one (spec §6): the setup screen, which installs at once — or, right after the
// person removed the last hub, waits for a press. A start at login installs nothing and shows nothing
function openAll({ quiet = false } = {}) {
  const found = present();
  if (!found.length) log("no hub on this machine");
  // a check build for several instances installs none (they are put in place by hand), nor does one on a platform with
  // no install of its own (Windows, Linux for now): the sheet says which hub it is for
  if (!found.length && (!OWN || (ONLY && !platform.traits.install))) {
    if (!quiet && !checkNone) {   // one at a time: every Dock click and second launch comes here
      checkNone = dialog.showMessageBox({ type: "info", buttons: [tr("app.update.ok")], message: tr("app.check.none_title"),
        detail: tr("app.check.none", { names: ONLY.join(", ") }) }).finally(() => { checkNone = null; });
    }
    return;
  }
  if (!found.length && platform.traits.install) {
    if (quiet) return;
    if (setup.busy() || setup.course.status === "failed") appui.openSetup(setup);
    else if (removed || forgotten.read().length) setup.idle();
    else setup.start("install");
    return;
  }
  for (const name of found.length ? found.map((e) => e.name) : [hubs.MAIN]) {
    const hub = hubFor(name, { guess: true });
    if (!hub) continue;
    hub.quiet = quiet;
    hub.window();
  }
}

function showAll() {
  if (moving) return;   // the offer to move is on the screen: what opens comes after its answer
  if (setup.busy()) appui.openSetup(setup);   // an install (or a repair) on its way: its screen first
  else if (open.size) for (const hub of open.values()) hub.reveal();
  else openAll();
}

const coldLinks = [];   // links macOS handed over before "ready" (open-url): they decide what opens first
let moving = false;     // the offer to move into Applications is on the screen: a Dock click, a second launch, a link wait

// links that came just before the app moved into Applications: the copy it starts again from takes them (`hub open`
// waits for an ack), fresh ones only and once. The same file for both copies: one app, one folder of its data
const MOVED_LINKS_MS = 120000;
const movedLinks = () => path.join(app.getPath("userData"), "moved-links.json");

function keepLinks(urls) {
  try {
    fs.writeFileSync(movedLinks(), JSON.stringify({ at: Date.now(), urls }), { mode: 0o600 });
  } catch (e) {
    log(`links kept for the move: ${e.message}`);
  }
}

function takeLinks() {
  let doc = null;
  try {
    doc = JSON.parse(fs.readFileSync(movedLinks(), "utf8"));
    fs.rmSync(movedLinks(), { force: true });
  } catch {
    return [];
  }
  const fresh = doc && typeof doc.at === "number" && Date.now() - doc.at >= 0 && Date.now() - doc.at < MOVED_LINKS_MS;
  return fresh && Array.isArray(doc.urls) ? doc.urls.filter((u) => typeof u === "string" && u.startsWith("icons8-hub:")) : [];
}

function start() {
  app.on("web-contents-created", (event, contents) => {
    hubwindow.guard(contents, { hubOf, onAction, log });
    contents.on("context-menu", (e, params) => {
      const hub = hubOf(contents);
      if (hub) ctxmenu.show(contents, hub, params, { tr, log });
    });
  });
  app.on("second-instance", (event, argv) => {
    const url = linkIn(argv);
    if (!(url && link(url))) showAll();
  });
  app.on("open-url", (event, url) => {   // macOS: icons8-hub:// links
    event.preventDefault();
    if (app.isReady()) link(url);
    else coldLinks.push(url);
  });
  app.on("activate", showAll);
  // every quit goes through: the sheet "the hub keeps running" is the Quit menu item's own (platform/darwin.mjs askQuit),
  // never here, where a signal or a log out would wait on it with nobody at the screen
  app.on("before-quit", () => { quitting = true; });
  app.on("will-quit", () => appSettings?.stop());
  app.on("window-all-closed", () => {
    // the windows only hide; this comes with quitting, with "keep warm" off, or with a removed hub's window gone. Where the
    // app lives on without a window (the Mac's menu bar icon: its platform file says so) it stays; elsewhere it quits
    if (!platform.traits.keepWarm) app.quit();
  });
  app.whenReady().then(async () => {
    nativeTheme.themeSource = "system";
    log(`start ${app.getVersion()} electron ${process.versions.electron}`);
    appSettings = new AppSettings({ store: new Store(path.join(app.getPath("userData"), "app-settings.json")), onToggle: toggleMain, onChange: settingChanged, log,
      reports: !!reporter });
    appui = new AppUi({ root: ROOT, tr, lang: uiLang, settings: appSettings, log, windowsChanged: () => changed({ windows: true }), knobs: E2E_KNOBS });
    updater = startUpdates();
    native = platform.install({
      root: ROOT, log, settings: appSettings, appui, tr, e2e: E2E_KNOBS, updater,
      hubs: () => [...open.values()],
      hubFor,
      hubOfContents: hubOf,
      toggleMain,
      focusedHub: () => {
        const win = BrowserWindow.getFocusedWindow();
        return win ? [...open.values()].find((h) => h.win === win) || null : null;
      },
      lastHub: () => lastFocused,
      quit: quitNow,
      markQuitting: () => { quitting = true; },
      forget,
      showAll,
      othersLeft,
      appBundle,
      trashApp,
    });
    // the shortcut and the login item are the Mac's for now: Windows and Linux have no quiet start or menu bar icon yet.
    // A run from a place that goes away (the dmg, App Translocation's copy) puts no login item there
    if (native) appSettings.start({ transient: install.transient(appBundle()) });
    const atLogin = !!native?.startedAtLogin();
    // the offer to move into Applications comes before anything is opened or installed (spec §6): a hub installed and
    // linked from the dmg's place would be tied to a path that is gone at the next start. Moved — the app starts again
    // from Applications and this run ends here
    coldLinks.unshift(...takeLinks());   // links the copy that moved here got before it moved
    if (!atLogin && native) {
      moving = true;   // a Dock click, a second launch or a link meanwhile wait for the answer
      const pending = [...coldLinks, linkIn(process.argv)].filter(Boolean);
      if (pending.length) keepLinks(pending);
      const moved = await native.offerMove();
      if (moved) return;
      moving = false;
      if (pending.length) takeLinks();   // not moved: this run takes them itself
    }
    const urls = [...coldLinks.splice(0), linkIn(process.argv)].filter(Boolean);
    const shown = urls.map((u) => link(u)).filter(Boolean).length;   // every link: each `hub open` waits for its ack
    // started by the login with "keep the hub ready" off: no page behind a hidden window, the menu bar icon is the door
    if (!shown && !(atLogin && !keepWarm())) openAll({ quiet: atLogin });
    if (atLogin) native.settled();   // with no window shown, the Dock has no place for the app
  });
}

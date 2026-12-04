// The app's own screens that run a script: the settings window (hubapp://settings), the find bar over a hub's window
// (hubapp://find) and the install of a hub (hubapp://setup). They live in a session of their own, away from every hub's: no cookies of a hub, no request
// to anywhere but hubapp://. Each has a preload of a few narrow calls; the main process answers a call only from the
// contents it made, top frame, on the screen's host (ui.senderOk), and checks every value again.
import { BrowserWindow, WebContentsView, ipcMain, nativeTheme, session, shell } from "electron";
import fs from "node:fs";
import path from "node:path";

import * as screencap from "./screencap.mjs";
import * as screenshare from "./screenshare.mjs";
import * as ui from "./ui.mjs";

const PARTITION = "app-ui";   // no "persist:": nothing of it is written to disk
const SETUP_WIDTH = 640;
const PICK = { width: 760, height: 640, min: 280, max: 640 };   // made tall (nothing overflows), shown once the page has said its height (app:screen:fit)

function bg() {
  return nativeTheme.shouldUseDarkColors ? "#1c1c1e" : "#f5f5f7";
}

function prefs(ses, preload) {
  return {
    session: ses,
    preload,
    contextIsolation: true,
    sandbox: true,
    nodeIntegration: false,
    nodeIntegrationInSubFrames: false,
    nodeIntegrationInWorker: false,
    webviewTag: false,
    webSecurity: true,
    allowRunningInsecureContent: false,
    experimentalFeatures: false,
    navigateOnDragDrop: false,
    spellcheck: false,
    safeDialogs: true,
  };
}

class FindBar {
  constructor(owner, win) {
    this.owner = owner;
    this.win = win;
    this.target = win.webContents;
    this.visible = false;
    this.ready = false;
    this.text = "";
    this.view = new WebContentsView({ webPreferences: prefs(owner.session(), path.join(owner.root, "src", "ui", "preload-find.cjs")) });
    this.view.setBackgroundColor?.(bg());
    owner.byContents.set(this.view.webContents, this);
    win.contentView.addChildView(this.view);
    this.view.setVisible(false);
    this.view.webContents.loadURL("hubapp://find/").then(() => {
      this.ready = true;
      if (this.visible) this.focus();
    }).catch((e) => owner.log(`find bar: ${e.message}`));
    this.target.on("found-in-page", (event, r) => this.send({ active: r.activeMatchOrdinal, total: r.matches }));
    win.on("resize", () => this.layout());
    win.once("closed", () => {
      owner.byContents.delete(this.view.webContents);
      try { this.view.webContents.close(); } catch { /* gone with the window */ }
    });
  }

  layout() {
    const [w] = this.win.getContentSize();
    const width = Math.max(180, Math.min(380, w - 24));
    this.view.setBounds({ x: Math.max(0, w - width - 12), y: 8, width, height: 40 });
  }

  send(result) {
    if (!this.view.webContents.isDestroyed()) this.view.webContents.send("app:find:result", result);
  }

  open() {
    this.visible = true;
    this.layout();
    this.view.setVisible(true);
    this.focus();
  }

  focus() {
    if (this.view.webContents.isDestroyed()) return;
    this.view.webContents.focus();
    if (this.ready) this.view.webContents.send("app:find:focus");
  }

  query(text, forward, next) {
    this.text = text;
    if (!text) {
      this.target.stopFindInPage("clearSelection");
      this.send({ active: 0, total: 0 });
      return;
    }
    this.target.findInPage(text, { forward, findNext: next });
  }

  close() {
    if (!this.visible) return;
    this.visible = false;
    this.target.stopFindInPage("clearSelection");
    this.view.setVisible(false);
    this.send({ active: 0, total: 0 });
    if (!this.target.isDestroyed()) this.target.focus();
  }
}

export class AppUi {
  // root — desktop/ (its src/ui/ holds the screens' files); tr(key, params) and lang() — the language of the screens;
  // settings — an AppSettings; windowsChanged() — a window of the app came or went
  constructor({ root, tr, lang, settings, log = () => {}, windowsChanged = () => {}, knobs = false }) {
    this.root = root;
    this.tr = tr;
    this.lang = lang;
    this.settings = settings;
    this.log = log;
    this.windowsChanged = windowsChanged;
    this.system = screencap.system(knobs);
    this.pick = null;             // the screen picker on the screen: {win, share}
    this.closing = null;          // the one just answered, until its window is gone
    this.ses = null;
    this.settingsWin = null;
    this.setupWin = null;
    this.setup = null;            // the install the setup screen shows (main.mjs Setup)
    this.bars = new Map();       // a hub's window -> its find bar
    this.byContents = new Map();  // the bar's contents -> the bar
    this.handle();
  }

  session() {
    if (this.ses) return this.ses;
    const ses = session.fromPartition(PARTITION);
    ses.setPermissionRequestHandler((wc, name, callback) => callback(false));
    ses.setPermissionCheckHandler(() => false);
    ses.setDevicePermissionHandler(() => false);
    ses.webRequest.onBeforeRequest((details, callback) => callback({ cancel: !details.url.startsWith("hubapp://") }));
    ses.on("will-download", (event) => event.preventDefault());
    ses.protocol.handle("hubapp", (req) => this.serve(req));
    this.ses = ses;
    return ses;
  }

  serve(req) {
    const found = ui.route(req.url, {
      settings: () => ui.settingsPage(this.tr, this.lang()),
      find: () => ui.findPage(this.tr, this.lang()),
      setup: () => ui.setupPage(this.tr, this.lang()),
      screenpick: () => ui.screenPickPage(this.tr, this.lang()),
    });
    if (!found) return new Response("", { status: 404 });
    const headers = { "Content-Type": ui.TYPES[found.kind], "Content-Security-Policy": ui.cspOf(new URL(req.url).host), "Cache-Control": "no-store" };
    if (found.kind === "html") return new Response(found.html, { headers });
    // a file of the core's (ui.CORE_FILES): a built app carries a copy beside its screens, a checkout reads the core's
    const places = [path.join(this.root, "src", "ui", found.file)];
    if (Object.hasOwn(ui.CORE_FILES, found.file)) places.push(path.join(this.root, "..", ui.CORE_FILES[found.file]));
    for (const file of places) {
      try {
        return new Response(fs.readFileSync(file), { headers });
      } catch { /* the next place */ }
    }
    return new Response("", { status: 404 });
  }

  // who asks: the settings window's contents, or a find bar's
  settingsOk(event) {
    return ui.senderOk({ url: event.senderFrame?.url, isMainFrame: !!event.senderFrame && event.senderFrame === event.sender.mainFrame,
      mine: !!this.settingsWin && !this.settingsWin.isDestroyed() && event.sender === this.settingsWin.webContents }, "settings");
  }

  setupOk(event) {
    return ui.senderOk({ url: event.senderFrame?.url, isMainFrame: !!event.senderFrame && event.senderFrame === event.sender.mainFrame,
      mine: !!this.setupWin && !this.setupWin.isDestroyed() && event.sender === this.setupWin.webContents }, "setup");
  }

  pickOf(event) {
    // a sheet just answered (this.closing) may still have a call of its page in flight: it is told "gone", not refused
    const pick = [this.pick, this.closing].find((p) => p && !p.win.isDestroyed() && event.sender === p.win.webContents) || null;
    const mine = !!pick;
    return pick && ui.senderOk({ url: event.senderFrame?.url, isMainFrame: !!event.senderFrame && event.senderFrame === event.sender.mainFrame, mine }, "screenpick") ? pick : null;
  }

  barOf(event) {
    const bar = this.byContents.get(event.sender);
    return bar && ui.senderOk({ url: event.senderFrame?.url, isMainFrame: !!event.senderFrame && event.senderFrame === event.sender.mainFrame, mine: true }, "find") ? bar : null;
  }

  handle() {
    const refuse = (what) => {
      this.log(`screen call refused: ${what}`);
      throw new Error("refused");
    };
    ipcMain.handle("app:settings:get", (e) => (this.settingsOk(e) ? this.settings.state() : refuse("settings:get")));
    ipcMain.handle("app:settings:fit", (e, height) => {
      if (!this.settingsOk(e)) return refuse("settings:fit");
      if (Number.isFinite(height)) this.settingsWin.setContentSize(480, Math.round(Math.max(200, Math.min(height, 720))));
    });
    ipcMain.handle("app:settings:recording", (e, on) => (this.settingsOk(e) ? this.settings.pause(on === true) : refuse("settings:recording")));
    ipcMain.handle("app:settings:option", (e, key, value) => (this.settingsOk(e) ? this.settings.setOption(String(key), value === true) : refuse("settings:option")));
    ipcMain.handle("app:settings:shortcut", (e, ev) => (this.settingsOk(e) ? this.settings.setShortcut(ev === null ? null : ev) : refuse("settings:shortcut")));
    ipcMain.handle("app:find:query", (e, text, forward, next) => {
      const bar = this.barOf(e) || refuse("find:query");
      bar.query(String(text).slice(0, 500), forward !== false, next === true);
    });
    ipcMain.handle("app:find:close", (e) => (this.barOf(e) || refuse("find:close")).close());
    ipcMain.handle("app:screen:get", async (e) => (await (this.pickOf(e) || refuse("screen:get")).share.view()));
    ipcMain.handle("app:screen:choose", (e, id) => (this.pickOf(e) || refuse("screen:choose")).share.choose(id));
    ipcMain.handle("app:screen:cancel", (e) => (this.pickOf(e) || refuse("screen:cancel")).share.cancel());
    ipcMain.handle("app:screen:fit", (e, height) => {
      const pick = this.pickOf(e) || refuse("screen:fit");
      if (Number.isFinite(height)) pick.win.setContentSize(PICK.width, Math.round(Math.max(PICK.min, Math.min(height, PICK.max))));
      if (!pick.win.isVisible() && !pick.share.finished) pick.win.show();   // the first fit: the sheet has its words and its height
    });
    ipcMain.handle("app:screen:settings", (e) => (this.pickOf(e) || refuse("screen:settings")).share.openSettings());
    ipcMain.handle("app:setup:get", (e) => (this.setupOk(e) ? this.setup?.view() ?? null : refuse("setup:get")));
    ipcMain.handle("app:setup:retry", (e) => (this.setupOk(e) ? this.setup?.retry() : refuse("setup:retry")));
    ipcMain.handle("app:setup:log", (e) => (this.setupOk(e) ? this.setup?.showLog() : refuse("setup:log")));
    ipcMain.handle("app:setup:open", (e) => (this.setupOk(e) ? this.setup?.openHub() : refuse("setup:open")));
    ipcMain.handle("app:setup:fit", (e, height) => {
      if (!this.setupOk(e)) return refuse("setup:fit");
      if (Number.isFinite(height)) this.setupWin.setContentSize(SETUP_WIDTH, Math.round(Math.max(300, Math.min(height, 720))));
    });
  }

  // A hub's page asks to record the screen (spec §3.1): the picker opens over `parent`, the hub's window, and the person
  // answers it. Resolves with {id, name} of the one source chosen, or null: cancelled, the window closed, the page went on
  // to another address, another ask already open. `who` — the hub's name for the picker's words; `contents` — the page's
  pickScreen({ parent, contents, who }) {
    if (this.pick || !parent || parent.isDestroyed()) return Promise.resolve(null);
    const share = new screenshare.Share({
      who,
      access: () => this.system.access(),
      list: () => this.system.list(this.pick ? [this.pick.win.getMediaSourceId()] : []),
      settings: () => shell.openExternal(screenshare.SETTINGS_URL).catch((e) => this.log(`screen settings: ${e.message}`)),
    });
    const win = new BrowserWindow({
      width: PICK.width, height: PICK.height, parent, modal: true, useContentSize: true, resizable: false, minimizable: false, maximizable: false, fullscreenable: false,
      show: false, title: this.tr("app.screen.title"), backgroundColor: bg(),
      webPreferences: prefs(this.session(), path.join(this.root, "src", "ui", "preload-screenpick.cjs")),
    });
    this.pick = { win, share };
    const gone = () => share.cancel();
    const away = (event, url, isSameDocument, isMainFrame) => { if (isMainFrame && !isSameDocument) gone(); };   // the page reloaded or left
    contents?.on("did-start-navigation", away);
    contents?.once("render-process-gone", gone);
    // shown at its first fit; a page slow to say (the system's own question is being answered) shows its "looking" words
    const late = setTimeout(() => { if (!win.isDestroyed() && !win.isVisible() && !share.finished) win.show(); }, 1500);
    win.on("closed", () => {
      clearTimeout(late);
      contents?.removeListener("did-start-navigation", away);
      contents?.removeListener("render-process-gone", gone);
      if (this.pick?.win === win) this.pick = null;
      if (this.closing?.win === win) this.closing = null;
      share.cancel();   // closed by its own corner: no
    });
    share.done.then(() => {
      if (this.pick?.win === win) {   // the slot is free at once: an ask right after is not turned away
        this.closing = this.pick;
        this.pick = null;
      }
      if (!win.isDestroyed()) win.destroy();
    });
    win.loadURL("hubapp://screenpick/").catch((e) => {
      this.log(`screen picker: ${e.message}`);
      share.cancel();
    });
    return share.done;
  }

  // the install screen (hubapp://setup) of an install the controller runs: {view(), retry(), showLog()}
  openSetup(controller) {
    this.setup = controller;
    if (this.setupWin && !this.setupWin.isDestroyed()) {
      this.setupWin.show();
      this.setupWin.focus();
      this.pushSetup();
      return this.setupWin;
    }
    const win = new BrowserWindow({
      width: SETUP_WIDTH, height: 420, useContentSize: true, resizable: false, maximizable: false, fullscreenable: false,
      show: false, title: this.tr("app.setup.title_install"), backgroundColor: bg(),
      webPreferences: prefs(this.session(), path.join(this.root, "src", "ui", "preload-setup.cjs")),
    });
    this.setupWin = win;
    win.once("ready-to-show", () => {
      if (!win.isDestroyed()) win.show();
    });
    for (const ev of ["show", "hide", "closed"]) win.on(ev, () => this.windowsChanged());
    win.on("closed", () => {
      if (this.setupWin === win) this.setupWin = null;
    });
    win.loadURL("hubapp://setup/").catch((e) => this.log(`setup: ${e.message}`));
    return win;
  }

  // the screen's words changed: sent to it (it also asks for them when it loads)
  pushSetup() {
    const win = this.setupWin;
    if (!win || win.isDestroyed() || !this.setup) return;
    try {
      win.webContents.send("app:setup:state", this.setup.view());
    } catch { /* the window is going */ }
  }

  closeSetup() {
    const win = this.setupWin;
    this.setupWin = null;
    if (win && !win.isDestroyed()) win.destroy();
  }

  openSettings() {
    if (this.settingsWin && !this.settingsWin.isDestroyed()) {
      this.settingsWin.show();
      this.settingsWin.focus();
      return this.settingsWin;
    }
    const win = new BrowserWindow({
      width: 480, height: 380, useContentSize: true, resizable: false, minimizable: false, maximizable: false, fullscreenable: false,
      show: false, title: this.tr("app.settings.title"), backgroundColor: bg(),
      webPreferences: prefs(this.session(), path.join(this.root, "src", "ui", "preload-settings.cjs")),
    });
    this.settingsWin = win;
    win.webContents.once("did-finish-load", async () => {
      try {
        const h = await win.webContents.executeJavaScript("document.documentElement.scrollHeight");
        if (Number.isFinite(h)) win.setContentSize(480, Math.max(200, Math.min(h, 720)));
      } catch { /* the size it has */ }
      if (!win.isDestroyed()) win.show();
    });
    for (const ev of ["show", "hide", "closed"]) win.on(ev, () => this.windowsChanged());
    win.on("closed", () => {
      if (this.settingsWin === win) this.settingsWin = null;
      this.settings.pause(false);   // closed while waiting for a key: the shortcut comes back
    });
    win.loadURL("hubapp://settings/").catch((e) => this.log(`settings: ${e.message}`));
    return win;
  }

  // ⌘F over a hub's window: its bar opens (or takes the focus again)
  openFind(win) {
    if (!win || win.isDestroyed()) return;
    let bar = this.bars.get(win);
    if (!bar) {
      bar = new FindBar(this, win);
      this.bars.set(win, bar);
      win.once("closed", () => this.bars.delete(win));
    }
    bar.open();
  }

  // ⌘G, ⇧⌘G
  findStep(win, forward) {
    const bar = win && this.bars.get(win);
    if (!bar || !bar.visible) return this.openFind(win);
    if (bar.text) bar.query(bar.text, forward, true);
  }
}

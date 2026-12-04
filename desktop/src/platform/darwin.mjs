// The Mac's own behaviour (spec §4, §14): the menu bar, the Dock (badge, "accessory" with no window), the menu bar icon
// with the "waiting for you" number, the quit sheet, the offer to move into Applications, the Hub menu's commands.
// What decides is in pure modules (menus, waiting, hubcmd, shortcut) and is tested without a window; this file only puts
// it on the screen. Every Mac-only call of Electron is optional (`?.`): the app's e2e runs this file on Linux
// (HUB_DESKTOP_PLATFORM=darwin) and reads what it applied from `applied`.
import { BrowserWindow, Menu, Tray, app, dialog, nativeImage, powerMonitor, shell } from "electron";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import * as hubcmd from "../hubcmd.mjs";
import * as appinstall from "../install.mjs";
import * as links from "../links.mjs";
import * as loginstart from "../loginstart.mjs";
import * as menus from "../menus.mjs";
import * as policy from "../policy.mjs";
import { hello } from "../proof.mjs";
import * as waiting from "../waiting.mjs";

// keepWarm — closing a window hides it; install — no hub on the machine: the app installs one (spec §6); services — the
// main hub's launchd agent tells a service that is there from one that is not (§6.1); links — the hub's service carries
// the app's name in "Login Items" (<state>/desktop.json, §8)
export const traits = Object.freeze({ keepWarm: true, install: true, services: true, links: true });

// a spec (menus.mjs) → an Electron template: a press is run(name, ...args)
function template(specs, run) {
  return specs.map(({ action, submenu, ...rest }) => {
    const item = { ...rest };
    if (action) item.click = () => run(...action);
    if (submenu) item.submenu = template(submenu, run);
    return item;
  });
}

class Native {
  constructor(ctx) {
    this.ctx = ctx;
    this.tray = null;
    this.keys = {};          // the last spec of each menu: a menu is rebuilt only when it changed
    this.applied = {};       // what was put on the screen last (the e2e reads it)
    this.pending = false;
    this.sheetOpen = false;  // the quit sheet is on the screen
    this.policy = null;
  }

  start() {
    this.tray = this.makeTray();
    powerMonitor.on("shutdown", () => this.ctx.markQuitting());   // never hold up a logout or a restart
    this.refresh();
  }

  makeTray() {
    try {
      const image = nativeImage.createFromPath(path.join(this.ctx.root, "src", "assets", "trayTemplate.png"));
      image.setTemplateImage(true);   // monochrome: the menu bar tints it for its look
      const tray = new Tray(image);
      tray.setIgnoreDoubleClickEvents?.(true);
      return tray;
    } catch (e) {
      this.ctx.log(`tray: ${e.message}`);
      return null;
    }
  }

  // anything the menus, the number or the Dock depend on changed (a window shown or hidden, a title, a hub's state)
  changed({ windows = false } = {}) {
    this.windowsMoved = this.windowsMoved || windows;
    if (this.pending) return;
    this.pending = true;
    setImmediate(() => {
      this.pending = false;
      const moved = this.windowsMoved;
      this.windowsMoved = false;
      this.refresh({ activation: moved });
    });
  }

  // the hub the menus act on: the one whose window is in front, else the one that was, else the main hub
  current() {
    const hubs = this.ctx.hubs();
    return this.ctx.focusedHub()?.name || this.ctx.lastHub() || (hubs.find((h) => h.name === "main") || hubs[0])?.name || null;
  }

  model() {
    return {
      appName: app.getName(),
      appVersion: app.getVersion(),
      hubs: this.ctx.hubs().map((h) => ({ name: h.name, title: h.title(), waiting: h.waiting, state: h.state, installed: !h.entry.guess })),
      current: this.current(),
      // the app's own update, where the app has somewhere to ask (a built app: update.mjs)
      appUpdate: this.ctx.updater?.d.src ? this.ctx.updater.view() : undefined,
    };
  }

  hub() {
    const name = this.current();
    return name ? this.ctx.hubs().find((h) => h.name === name) || null : null;
  }

  refresh({ activation = false } = {}) {
    const model = this.model();
    const tr = (k, p) => this.ctx.tr(k, p);
    const run = (name, ...args) => this.run(name, ...args);
    const menu = (spec) => Menu.buildFromTemplate(template(spec, run));
    const count = waiting.total(model.hubs);
    // each part on its own: a menu bar icon that cannot be made must not keep the menu bar, the number or the Dock from working
    const steps = [
      () => this.put("bar", menus.menuBar(model, tr), (spec) => Menu.setApplicationMenu(menu(spec))),
      () => this.put("tray", menus.trayMenu(model, tr), (spec) => this.tray?.setContextMenu(menu(spec))),
      () => this.tell("trayTitle", waiting.trayTitle(count), (v) => this.tray?.setTitle?.(v, { fontType: "monospacedDigit" })),
      () => this.tell("trayTip", menus.trayState(model, tr), (v) => this.tray?.setToolTip(v)),
      () => this.put("dock", menus.dockMenu(model, tr), (spec) => app.dock?.setMenu(menu(spec))),
      () => this.tell("badge", count, (v) => app.setBadgeCount(v)),
      () => activation && this.activate(),
    ];
    for (const step of steps) {
      try {
        step();
      } catch (e) {
        this.ctx.log(`refresh: ${e.message}`);
      }
    }
  }

  // a value put on the screen only when it changed
  tell(name, value, apply) {
    if (this.applied[name] === value) return;
    apply(value);
    this.applied[name] = value;
  }

  put(name, spec, apply) {
    const key = JSON.stringify(spec);
    if (key === this.keys[name]) return;
    apply(spec);
    this.keys[name] = key;
    this.applied[name] = spec;
  }

  // Dock only with a window: with none shown the app is "accessory" (the menu bar icon is its door), with one it is "regular"
  activate() {
    const windows = BrowserWindow.getAllWindows().filter((w) => !w.isDestroyed()).map((w) => ({ visible: w.isVisible(), minimized: w.isMinimized() }));
    this.setPolicy(waiting.activationFor(windows));
  }

  setPolicy(policyName) {
    if (this.policy === policyName) return;
    this.policy = policyName;
    this.applied.policy = policyName;
    try {
      app.setActivationPolicy?.(policyName);
      if (policyName === "regular") app.dock?.show();
    } catch (e) {
      this.ctx.log(`activation policy: ${e.message}`);
    }
  }

  // before a window is shown: the app must be "regular" first, or the window opens without the focus
  willShow() {
    this.setPolicy("regular");
  }

  didShow() {
    app.focus?.({ steal: true });
  }

  // an app started by the login: no window, no Dock, the menu bar icon only (the hub's windows are made hidden)
  startedAtLogin() {
    if (!app.isPackaged && process.env.HUB_DESKTOP_AT_LOGIN === "1") return true;   // the app's e2e
    let reported = false;
    try {
      reported = !!app.getLoginItemSettings().wasOpenedAtLogin;
    } catch { /* not this OS's: the time decides */ }
    // what macOS says where it can (the person may have turned the item off in System Settings), else the stored setting
    const openAtLogin = !!this.ctx.settings?.state()?.openAtLogin;
    if (reported || !openAtLogin) return reported;
    let session = null;
    try {
      const ps = execFileSync("/bin/ps", ["-axo", "uid=,lstart=,comm="], { encoding: "utf8", timeout: 3000, env: { PATH: "/usr/bin:/bin", LC_ALL: "C" } });
      session = loginstart.sessionStart(ps, process.getuid());
    } catch (e) {
      this.ctx.log(`ps: ${e.message}`);
    }
    if (session === null) session = Date.now() - os.uptime() * 1000;   // no Dock, Finder or SystemUIServer seen: the boot
    const appStart = Date.now() - process.uptime() * 1000;
    const quiet = loginstart.fromLogin({ reported, openAtLogin, appStart, session });
    this.ctx.log(`started ${Math.round((appStart - session) / 1000)} s after the session began: ${quiet ? "at login" : "by hand"}`);
    return quiet;
  }

  settled() {
    this.activate();
  }

  // the person's own Quit (⌘Q, the menu bar icon's Quit): the sheet says the hub goes on, until the person ticks "don't
  // show again". true — the quit is held: while the sheet is open every further ⌘Q is held too, and Cancel leaves the app
  // running. Only there: every other quit (a signal — `kill <pid>`, the Dock's Quit, a log out, an update's restart) has
  // nobody at the screen to answer it, and a sheet in before-quit would hold the app for good (Electron turns SIGTERM
  // into app.quit(), and a JavaScript handler of the signal never runs in its main process)
  askQuit() {
    const store = this.ctx.settings.store;
    if (process.env.HUB_DESKTOP_QUIT_NOTICE === "0" || !store.get().quitNotice) return false;
    if (this.sheetOpen) return true;
    this.sheetOpen = true;
    const front = BrowserWindow.getFocusedWindow();
    const tr = (k) => this.ctx.tr(k);
    dialog.showMessageBox(front && front.isVisible() ? front : undefined, {
      type: "info",
      message: tr("app.quit.title"),
      detail: tr("app.quit.detail"),
      buttons: [tr("app.quit.confirm"), tr("app.quit.cancel")],
      defaultId: 0,
      cancelId: 1,
      checkboxLabel: tr("app.quit.never"),
    }).then(({ response, checkboxChecked }) => {
      this.sheetOpen = false;
      if (checkboxChecked) store.set({ quitNotice: false });
      if (response === 0) this.ctx.quit();
    }).catch(() => {
      this.sheetOpen = false;
      this.ctx.quit();
    });
    return true;
  }

  // an app that runs from a dmg or from Downloads (App Translocation) offers to move into Applications: the hub's
  // service must not be tied to a path that disappears. -> true when it moved (the app quits and starts again from there)
  async offerMove() {
    const store = this.ctx.settings.store;
    if (!app.isPackaged || app.isInApplicationsFolder?.() !== false || !store.get().moveNotice) return false;
    const tr = (k) => this.ctx.tr(k);
    const { response, checkboxChecked } = await dialog.showMessageBox({
      type: "question",
      message: tr("app.move.title"),
      detail: tr("app.move.detail"),
      buttons: [tr("app.move.yes"), tr("app.move.no")],
      defaultId: 0,
      cancelId: 1,
      checkboxLabel: tr("app.move.never"),
    });
    if (checkboxChecked) store.set({ moveNotice: false });
    if (response !== 0) return false;
    const bundle = this.ctx.appBundle();
    let both = false;
    // Electron moves the app to /Applications/<its name>: an earlier copy of this app there is replaced, another
    // program of the same name is asked about (spec R15), one that runs is left alone
    const conflictHandler = (type) => {
      const dest = bundle && path.join("/Applications", path.basename(bundle));
      const what = appinstall.onConflict(type, appinstall.bundleId(bundle), dest && appinstall.bundleId(dest));
      if (what !== "ask") return what === "replace";
      const pick = dialog.showMessageBoxSync({
        type: "warning",
        message: tr("app.move_other.title"),
        detail: tr("app.move_other.detail"),
        buttons: [tr("app.move_other.both"), tr("app.move_other.replace"), tr("app.move_other.cancel")],
        defaultId: 0,
        cancelId: 2,
      });
      both = pick === 0;
      return pick === 1;
    };
    try {
      if (app.moveToApplicationsFolder({ conflictHandler }) === true) return true;
      return both ? this.keepBoth(bundle) : false;
    } catch (e) {
      this.ctx.log(`move to Applications: ${e.message}`);
      return false;
    }
  }

  // "keep both": a copy of this app beside the other one ("Hub 2.app"), out of quarantine as a move would leave it, and
  // the app starts again from there. -> true when it did
  async keepBoth(bundle) {
    const place = bundle && appinstall.besideName("/Applications", bundle, { mine: appinstall.bundleId(bundle) });
    if (!place) return false;
    const dest = place.path;
    if (place.own) {   // this app's copy of an earlier "keep both": to the Trash, as the move does with its earlier copy
      try {
        await shell.trashItem(dest);
      } catch (e) {
        this.ctx.log(`keep both: the earlier copy ${dest}: ${e.message}`);
        return false;
      }
    }
    try {
      execFileSync("/usr/bin/ditto", [bundle, dest]);
      execFileSync("/usr/bin/xattr", ["-dr", "com.apple.quarantine", dest]);
    } catch (e) {
      this.ctx.log(`keep both in Applications: ${e.message}`);
      fs.rmSync(dest, { recursive: true, force: true });
      return false;
    }
    this.ctx.markQuitting();
    app.relaunch({ execPath: path.join(dest, "Contents", "MacOS", path.basename(process.execPath)) });
    app.exit(0);
    return true;
  }

  // ---- what a menu item does -------------------------------------------------------------------------------------

  run(name, ...args) {
    const fn = Object.hasOwn(ACTIONS, name) ? ACTIONS[name] : null;
    if (!fn) return this.ctx.log(`menu action unknown: ${name}`);
    try {
      const out = fn.call(this, ...args);
      if (out && typeof out.catch === "function") out.catch((e) => this.ctx.log(`menu ${name}: ${e.message}`));
    } catch (e) {
      this.ctx.log(`menu ${name}: ${e.message}`);
    }
  }

  external(url) {
    if (policy.externalOk(url)) shell.openExternal(url);
    else this.ctx.log(`not opened: ${String(url).slice(0, 200)}`);
  }

  // the window in front
  frontWindow() {
    const win = BrowserWindow.getFocusedWindow();
    return win && !win.isDestroyed() ? win : null;
  }

  // the window ⌘F searches: the window in front when it is a hub's (its main one or a child), else the current hub's own
  // window when it is shown (a window with no focus: the app is not the one in front)
  findTarget() {
    const front = this.frontWindow();
    if (front && this.ctx.hubOfContents(front.webContents)) return front;
    const win = this.hub()?.win;
    return win && !win.isDestroyed() && win.isVisible() ? win : null;
  }

  async command(verb) {
    const hub = this.hub();
    if (!hub) return;
    const tr = (k, p) => this.ctx.tr(k, p);
    const front = this.frontWindow();
    if (verb === "off") {
      const { response } = await dialog.showMessageBox(front && front.isVisible() ? front : undefined, {
        type: "warning",
        message: tr("app.cmd.off_title", { name: hub.title() }),
        detail: tr("app.cmd.off_detail"),
        buttons: [tr("app.cmd.off_yes"), tr("app.cmd.cancel")],
        defaultId: 1,
        cancelId: 1,
      });
      if (response !== 0) return;
    }
    const result = await hubcmd.run(verb, hub.entry);
    if (!result.ok) {
      this.ctx.log(`hub ${verb} ${hub.name}: ${result.code} ${result.message}`);
      await dialog.showMessageBox({
        type: "error",
        message: tr("app.cmd.failed", { name: hub.title() }),
        detail: result.code === null && /^no command/.test(result.message) ? tr("app.cmd.no_command", { name: hubcmd.commandName(hub.name) || hub.name }) : result.message,
      });
      return;
    }
    // the window finds out what happened: the status screen after "off", the page after "on". After "restart" it is left
    // alone: the page reconnects by itself and keeps its route and its draft (the new token is read on the first mismatch)
    if (verb === "restart") return;
    for (const ms of [1500, 6000]) setTimeout(() => { hub.wait = 2000; hub.connect(); }, ms).unref?.();
  }

  // "Server → Remove the hub…" (spec §8): a sheet with the box "and all of the hub's data"; with it, a second sheet says it
  // cannot be undone. Then `hub uninstall --yes [--purge]` of this hub, the app forgets it, and when no other hub is
  // left on the machine it offers to go to the Trash itself. -> what happened, for the e2e: "cancelled", "failed",
  // "removed", "removed+app"
  async removeHub(name = null) {
    const hub = name ? this.ctx.hubs().find((h) => h.name === name) || null : this.hub();
    if (!hub || hub.entry.guess) return "cancelled";
    const tr = (k, p) => this.ctx.tr(k, p);
    const front = this.frontWindow();
    const parent = front && front.isVisible() ? front : undefined;
    const title = hub.title();
    const first = await dialog.showMessageBox(parent, {
      type: "warning",
      message: tr("app.remove.title", { name: title }),
      detail: tr("app.remove.detail", { path: hub.entry.state }),
      buttons: [tr("app.remove.yes"), tr("app.cmd.cancel")],
      defaultId: 1,
      cancelId: 1,
      checkboxLabel: tr("app.remove.purge"),
      checkboxChecked: false,
    });
    if (first.response !== 0) return "cancelled";
    const purge = first.checkboxChecked === true;
    if (purge) {
      const second = await dialog.showMessageBox(parent, {
        type: "warning",
        message: tr("app.remove.purge_title"),
        detail: tr("app.remove.purge_detail", { path: hub.entry.state }),
        buttons: [tr("app.remove.purge_yes"), tr("app.cmd.cancel")],
        defaultId: 1,
        cancelId: 1,
      });
      if (second.response !== 0) return "cancelled";
    }
    const result = await hubcmd.run(purge ? "purge" : "uninstall", hub.entry);
    this.ctx.log(`hub uninstall ${hub.name}${purge ? " --purge" : ""}: ${result.code}`);
    if (!result.ok) {
      await dialog.showMessageBox({
        type: "error",
        message: tr("app.remove.failed", { name: title }),
        detail: result.code === null && /^no command/.test(result.message) ? tr("app.cmd.no_command", { name: hubcmd.commandName(hub.name) || hub.name }) : result.message,
      });
      return "failed";
    }
    this.ctx.forget(hub);
    if (this.ctx.othersLeft(hub.name) || !this.ctx.appBundle()) return "removed";
    const last = await dialog.showMessageBox({
      type: "question",
      message: tr("app.remove.app_title"),
      detail: tr("app.remove.app_detail"),
      buttons: [tr("app.remove.app_yes"), tr("app.remove.app_no")],
      defaultId: 0,
      cancelId: 1,
    });
    if (last.response !== 0) return "removed";
    await this.ctx.trashApp();
    return "removed+app";
  }
}

const ACTIONS = {
  about() {
    const hub = this.hub();
    const tr = (k, p) => this.ctx.tr(k, p);
    app.setAboutPanelOptions({
      applicationName: app.getName(),
      applicationVersion: app.getVersion(),
      version: hub?.info?.version ? tr("app.about.hub", { version: hub.info.version }) : "",
    });
    app.showAboutPanel();
  },
  hubSettings() {
    this.hub()?.go({ hub: this.current(), hash: "#/settings" });
  },
  appSettings() {
    this.willShow();
    this.ctx.appui.openSettings();
    this.didShow();
  },
  updateHub() {
    this.hub()?.go({ hub: this.current(), hash: "#/updates" });
  },
  checkAppUpdate() {
    this.ctx.updater?.check({ quiet: false });
  },
  installAppUpdate() {
    this.ctx.updater?.install();
  },
  downloadAppUpdate() {
    this.ctx.updater?.download();
  },
  async openBrowser() {
    const hub = this.hub();
    if (!hub || hub.state !== "ok") return;
    // the state was true when the page loaded: ask now. Another program may hold the port by this time, and the browser
    // would hand it the hub's cookie
    const got = await hello(hub.entry, hub.token);
    if (got.state !== "ok") {
      this.ctx.log(`not opened in the browser: ${hub.name} answered ${got.state}`);
      hub.wait = 2000;
      hub.connect();   // the window says what is on the port
      return;
    }
    const url = `${hub.entry.web}/`;
    if (policy.ownPageOk(url, hub.entry)) shell.openExternal(url);
  },
  restartHub() {
    return this.command("restart");
  },
  offHub() {
    return this.command("off");
  },
  onHub() {
    return this.command("on");
  },
  removeHub() {
    return this.removeHub();
  },
  showLog() {
    const hub = this.hub();
    if (!hub) return;
    const file = path.join(hub.entry.state, "logs", "hub-up.log");
    if (fs.existsSync(file)) shell.showItemInFolder(file);
    else shell.openPath(hub.entry.state);
  },
  showFolder() {
    const hub = this.hub();
    if (hub) shell.openPath(hub.entry.state);
  },
  reveal(name) {
    this.ctx.hubFor(name, { guess: name === "main" })?.reveal();
  },
  revealWaiting() {
    const top = this.ctx.hubs().filter((h) => h.waiting > 0).sort((a, b) => b.waiting - a.waiting)[0];
    top?.reveal();
  },
  open() {
    const hub = this.hub() || this.ctx.hubFor("main", { guess: true });
    if (hub) hub.reveal();
    else this.ctx.showAll();   // no hub: the install screen
  },
  find() {
    this.ctx.appui.openFind(this.findTarget());
  },
  findNext() {
    this.ctx.appui.findStep(this.findTarget(), true);
  },
  findPrev() {
    this.ctx.appui.findStep(this.findTarget(), false);
  },
  docs() {
    this.external(links.DOCS);
  },
  report() {
    this.external(links.REPORT);
  },
  quit() {
    if (!this.askQuit()) this.ctx.quit();
  },
};

export function install(ctx) {
  const native = new Native(ctx);
  native.start();
  // the e2e's handle on the app: a checkout or an e2e build only (ctx.e2e, main.mjs E2E_KNOBS) — a release ignores it
  if (ctx.e2e === true && process.env.HUB_DESKTOP_E2E === "1") globalThis.__hubDesktop = native;
  return native;
}

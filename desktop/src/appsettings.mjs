// What the app's settings do: the global shortcut, "open at login", "keep the hub ready in the background". The values
// are kept by settings.mjs (a file); this puts them into effect and answers the settings screen. A change comes only
// as one of the screen's few calls and is checked again here.
import { app, globalShortcut } from "electron";

import * as shortcut from "./shortcut.mjs";
import { EDITABLE } from "./settings.mjs";

export class AppSettings {
  // store — settings.Store; onToggle() — the global shortcut was pressed; onChange(key) — a setting changed;
  // log(line) — the app's log
  constructor({ store, onToggle, onChange = () => {}, log = () => {}, reports = false }) {
    this.store = store;
    this.reports = reports;
    this.onToggle = onToggle;
    this.onChange = onChange;
    this.log = log;
    this.status = "off";   // the shortcut: "off" (none), "ok" (ours), "busy" (another app holds it)
    this.paused = false;   // the shortcut is let go while the screen records a new one
  }

  // a login item is made for an installed app only: a copy run from a checkout or from the tests must not put itself
  // among the person's login items
  loginReal() {
    return app.isPackaged || process.env.HUB_DESKTOP_LOGIN_ITEM === "1";
  }

  // transient — the app runs from a place that goes away (install.transient): the default waits for a start from where
  // it stays, so the login item never names the dmg or App Translocation's copy
  start({ transient = false } = {}) {
    const s = this.store.get();
    if (!s.loginDefaultApplied && !transient && this.loginReal()) {   // the first launch of an installed app: on, as the spec has it
      this.setLogin(s.openAtLogin);
      this.store.set({ loginDefaultApplied: true });
    }
    this.register(s.shortcut);
  }

  stop() {
    globalShortcut.unregisterAll();
  }

  setLogin(on) {
    if (!this.loginReal()) return;
    try {
      app.setLoginItemSettings({ openAtLogin: !!on });
    } catch (e) {
      this.log(`login item: ${e.message}`);
    }
  }

  // "off", "ok" or "busy" — register() of Electron says false when another app holds the key
  register(accel) {
    this.status = "off";
    if (!accel) return this.status;
    let ok = false;
    try {
      ok = globalShortcut.register(accel, () => this.onToggle());
    } catch (e) {
      this.log(`shortcut ${accel}: ${e.message}`);
    }
    this.status = ok ? "ok" : "busy";
    if (!ok) this.log(`shortcut ${accel}: taken`);
    return this.status;
  }

  // while the settings screen waits for a new key the one in force is let go: the system would take that key for itself
  // and the screen would never see it (the natural thing to press is the current combination)
  pause(on) {
    const accel = this.store.get().shortcut;
    if (on) {
      if (this.paused || this.status !== "ok") return;
      this.paused = true;
      globalShortcut.unregister(accel);
    } else if (this.paused) {
      this.paused = false;
      if (accel && !globalShortcut.isRegistered(accel)) this.register(accel);
    }
  }

  state() {
    const s = this.store.get();
    let login = s.openAtLogin;
    if (this.loginReal()) {   // the person may have switched it in System Settings: what macOS says is the truth
      try {
        login = !!app.getLoginItemSettings().openAtLogin;
      } catch { /* the stored value */ }
    }
    return {
      shortcut: s.shortcut,
      display: shortcut.display(s.shortcut),
      shortcutStatus: this.status,
      openAtLogin: login,
      keepWarm: s.keepWarm,
      crashReports: s.crashReports,
      reports: !!this.reports,   // the build reports crashes at all (the team's): else the switch is not shown
      loginReal: this.loginReal(),
      version: `${app.getName()} ${app.getVersion()}`,
    };
  }

  setOption(key, value) {
    if (!EDITABLE.includes(key) || typeof value !== "boolean") return this.state();
    this.store.set({ [key]: value });
    if (key === "openAtLogin") this.setLogin(value);
    this.onChange(key);
    return this.state();
  }

  // ev — a keydown of the screen, or null (no shortcut). {result: "ok" | "invalid" | "busy", state}: a refused key leaves
  // the shortcut that was there working
  setShortcut(ev) {
    const wasPaused = this.paused;
    this.paused = false;   // the answer below decides what is registered
    const prev = this.store.get().shortcut;
    if (ev === null) {
      if (prev) globalShortcut.unregister(prev);
      this.store.set({ shortcut: "" });
      this.status = "off";
      return { result: "ok", state: this.state() };
    }
    const accel = shortcut.fromKeyEvent(ev);
    if (!accel) {   // a key that cannot be one: the one let go for the recording comes back
      if (wasPaused && prev && !globalShortcut.isRegistered(prev)) this.register(prev);
      return { result: "invalid", state: this.state() };
    }
    if (accel === prev && this.status === "ok" && globalShortcut.isRegistered(prev)) return { result: "ok", state: this.state() };
    if (prev) globalShortcut.unregister(prev);
    if (this.register(accel) === "ok") {
      this.store.set({ shortcut: accel });
      return { result: "ok", state: this.state() };
    }
    // the new key is taken: the old one goes on working
    if (prev) this.register(prev);
    else this.status = "off";
    return { result: "busy", state: this.state() };
  }
}

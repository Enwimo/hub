// The app's own settings (the hub's are the hub's): <userData>/app-settings.json, read as a whole and written as a
// whole, 0600. Whatever is in the file is checked on every read — it is a file any process of this account may edit.
import fs from "node:fs";
import path from "node:path";

import * as shortcut from "./shortcut.mjs";

export const DEFAULTS = Object.freeze({
  shortcut: shortcut.DEFAULT,   // "" — no global shortcut
  openAtLogin: true,            // the app starts with the login, with no window (spec §4)
  keepWarm: true,               // closing a window hides it, the page stays alive (spec §3)
  quitNotice: true,             // the sheet "the hub keeps running" on ⌘Q
  moveNotice: true,             // the offer to move the app into Applications
  loginDefaultApplied: false,   // the first launch has put "open at login" on; after that the person's choice stands
  crashReports: true,           // the team's build sends its crashes (report.mjs), as its installer does; off — none
});

const BOOLEANS = ["openAtLogin", "keepWarm", "quitNotice", "moveNotice", "loginDefaultApplied", "crashReports"];

// whatever was read → a complete, valid settings object (unknown keys dropped, wrong types back to the default)
export function normalize(raw) {
  const src = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  const out = { ...DEFAULTS };
  for (const k of BOOLEANS) if (typeof src[k] === "boolean") out[k] = src[k];
  if (src.shortcut === "") out.shortcut = "";
  else if (typeof src.shortcut === "string") out.shortcut = shortcut.normalize(src.shortcut) || DEFAULTS.shortcut;
  return out;
}

// what the settings screen may change, and only these keys
export const EDITABLE = ["openAtLogin", "keepWarm", "crashReports"];

export class Store {
  constructor(file) {
    this.file = file;
    this.cache = null;
  }

  get() {
    if (!this.cache) {
      let raw = null;
      try {
        raw = JSON.parse(fs.readFileSync(this.file, "utf8"));
      } catch { /* none yet, or broken: the defaults */ }
      this.cache = normalize(raw);
    }
    return { ...this.cache };
  }

  // patch — keys of the settings; the result is what is kept. A file that cannot be written leaves the value for this run
  set(patch) {
    this.cache = normalize({ ...this.get(), ...patch });
    try {
      fs.mkdirSync(path.dirname(this.file), { recursive: true });
      const tmp = `${this.file}.${process.pid}.tmp`;
      fs.writeFileSync(tmp, JSON.stringify(this.cache, null, 1), { mode: 0o600 });
      fs.renameSync(tmp, this.file);
    } catch { /* the settings are a help, never a reason to fail */ }
    return this.get();
  }
}

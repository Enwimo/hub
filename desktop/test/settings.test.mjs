import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

import * as settings from "../src/settings.mjs";

function tmp() {
  return path.join(fs.mkdtempSync(path.join(os.tmpdir(), "hub-desktop-settings-")), "app-settings.json");
}

test("normalize: whatever the file holds becomes a complete, valid object", () => {
  assert.deepEqual(settings.normalize(null), settings.DEFAULTS);
  assert.deepEqual(settings.normalize("x"), settings.DEFAULTS);
  assert.deepEqual(settings.normalize([1]), settings.DEFAULTS);
  assert.deepEqual(settings.normalize({}), settings.DEFAULTS);
  const odd = settings.normalize({ shortcut: "Shift+A", openAtLogin: "yes", keepWarm: 0, quitNotice: null, extra: 1, __proto__: { x: 1 } });
  assert.deepEqual(odd, settings.DEFAULTS);   // a shortcut the app would refuse, flags that are not booleans: the defaults
  const mine = settings.normalize({ shortcut: "ctrl+alt+k", openAtLogin: false, keepWarm: false, quitNotice: false, moveNotice: false, loginDefaultApplied: true, crashReports: false });
  assert.deepEqual(mine, { shortcut: "Control+Alt+K", openAtLogin: false, keepWarm: false, quitNotice: false, moveNotice: false, loginDefaultApplied: true, crashReports: false });
  assert.equal(settings.normalize({ shortcut: "" }).shortcut, "");   // "" is a choice: no global shortcut
});

test("the defaults are the spec's: shortcut ⌥⇧Space, open at login, keep warm", () => {
  assert.equal(settings.DEFAULTS.shortcut, "Alt+Shift+Space");
  assert.equal(settings.DEFAULTS.openAtLogin, true);
  assert.equal(settings.DEFAULTS.keepWarm, true);
  assert.deepEqual(settings.EDITABLE, ["openAtLogin", "keepWarm", "crashReports"]);
  assert.equal(settings.DEFAULTS.crashReports, true);   // the team's build reports its crashes unless switched off, as its installer does
});

test("Store: written whole, 0600, read back; a broken file is the defaults; a bad value never gets in", () => {
  const file = tmp();
  const store = new settings.Store(file);
  assert.deepEqual(store.get(), settings.DEFAULTS);
  assert.equal(store.set({ keepWarm: false }).keepWarm, false);
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  assert.equal(new settings.Store(file).get().keepWarm, false);
  assert.equal(store.set({ shortcut: "Command+Q" }).shortcut, "Alt+Shift+Space");   // refused: back to the default
  assert.equal(store.set({ shortcut: "" }).shortcut, "");
  assert.equal(new settings.Store(file).get().shortcut, "");
  assert.deepEqual(fs.readdirSync(path.dirname(file)), ["app-settings.json"]);   // no temp file left
  fs.writeFileSync(file, "{ broken");
  assert.deepEqual(new settings.Store(file).get(), settings.DEFAULTS);
});

test("Store: a folder that cannot be written leaves the value for this run, never throws", () => {
  const file = tmp();
  fs.writeFileSync(file, "x");   // a file where the folder should be: nothing can be written under it
  const store = new settings.Store(path.join(file, "sub", "app-settings.json"));
  assert.equal(store.set({ keepWarm: false }).keepWarm, false);
  assert.equal(store.get().keepWarm, false);
});

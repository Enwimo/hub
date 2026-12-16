import assert from "node:assert/strict";
import { test } from "node:test";

import * as shortcut from "../src/shortcut.mjs";

test("the default is ⌥⇧Space and is itself valid", () => {
  assert.equal(shortcut.DEFAULT, "Alt+Shift+Space");
  assert.equal(shortcut.normalize(shortcut.DEFAULT), shortcut.DEFAULT);
  assert.equal(shortcut.display(shortcut.DEFAULT), "⌥⇧Space");
});

test("normalize: the canonical text, or null", () => {
  assert.equal(shortcut.normalize("alt+shift+space"), "Alt+Shift+Space");
  assert.equal(shortcut.normalize("Shift+Alt+Space"), "Alt+Shift+Space");   // the Mac's order: ⌃⌥⇧⌘
  assert.equal(shortcut.normalize("Option+Cmd+h"), "Alt+Command+H");
  assert.equal(shortcut.normalize("Ctrl+Alt+F12"), "Control+Alt+F12");
  assert.equal(shortcut.normalize("Control+1"), "Control+1");
  assert.equal(shortcut.normalize("Alt+Up"), "Alt+Up");
  assert.equal(shortcut.normalize("Alt+,"), "Alt+,");
  for (const bad of [
    "", "Space", "Alt", "Alt+", "+Space",
    "Shift+Space", "Command+Space", "Command+Shift+H",   // no Control or Alt: it would take keys every app uses
    "Alt+Alt+Space", "Alt+Shift+Shift+Space",
    "Alt+Space+Space", "Alt+A+B", "Alt+Escape", "Alt+F25", "Alt+F0", "Alt+Ä", "Alt+Plus", "Alt+Super+A", "CmdOrCtrl+Alt+A",
    "Alt+" + "A".repeat(50), 42, null, undefined, {}, ["Alt+A"],
  ]) assert.equal(shortcut.normalize(bad), null, JSON.stringify(bad));
});

test("fromKeyEvent: a keydown of the settings screen becomes an accelerator, anything odd becomes null", () => {
  const ev = (code, mods = {}) => ({ code, metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, ...mods });
  assert.equal(shortcut.fromKeyEvent(ev("Space", { altKey: true, shiftKey: true })), "Alt+Shift+Space");
  assert.equal(shortcut.fromKeyEvent(ev("KeyH", { ctrlKey: true, altKey: true, metaKey: true, shiftKey: true })), "Control+Alt+Shift+Command+H");
  assert.equal(shortcut.fromKeyEvent(ev("Digit7", { ctrlKey: true })), "Control+7");
  assert.equal(shortcut.fromKeyEvent(ev("F5", { altKey: true })), "Alt+F5");
  assert.equal(shortcut.fromKeyEvent(ev("ArrowLeft", { altKey: true })), "Alt+Left");
  assert.equal(shortcut.fromKeyEvent(ev("Enter", { altKey: true })), "Alt+Return");
  assert.equal(shortcut.fromKeyEvent(ev("Backquote", { ctrlKey: true })), "Control+`");
  assert.equal(shortcut.fromKeyEvent(ev("Space")), null);                             // no modifier
  assert.equal(shortcut.fromKeyEvent(ev("Space", { shiftKey: true, metaKey: true })), null);   // only ⇧⌘
  assert.equal(shortcut.fromKeyEvent(ev("Escape", { altKey: true })), null);
  assert.equal(shortcut.fromKeyEvent(ev("ControlLeft", { ctrlKey: true })), null);   // a modifier alone is not a key
  assert.equal(shortcut.fromKeyEvent(ev("F99", { altKey: true })), null);
  assert.equal(shortcut.fromKeyEvent(ev("KeyAB", { altKey: true })), null);
  assert.equal(shortcut.fromKeyEvent(ev("Key1", { altKey: true })), null);
  // flags are booleans only: "true" the string, 1 the number are not a press of the key
  assert.equal(shortcut.fromKeyEvent(ev("Space", { altKey: "true" })), null);
  assert.equal(shortcut.fromKeyEvent(ev("Space", { altKey: 1 })), null);
  for (const bad of [null, undefined, "Space", 5, [], { code: 5 }, {}]) assert.equal(shortcut.fromKeyEvent(bad), null);
});

test("display: as macOS writes it", () => {
  assert.equal(shortcut.display("Control+Alt+Shift+Command+K"), "⌃⌥⇧⌘K");
  assert.equal(shortcut.display("alt+up"), "⌥↑");
  assert.equal(shortcut.display("Alt+Return"), "⌥↩");
  assert.equal(shortcut.display("Control+F3"), "⌃F3");
  assert.equal(shortcut.display("nonsense"), "");
  assert.equal(shortcut.display(""), "");
});

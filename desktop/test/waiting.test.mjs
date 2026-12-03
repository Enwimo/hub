import assert from "node:assert/strict";
import { test } from "node:test";

import * as waiting from "../src/waiting.mjs";

test("the count is the page's own: '(N) name' in the title, nothing otherwise", () => {
  assert.equal(waiting.fromTitle("(3) Maps"), 3);
  assert.equal(waiting.fromTitle("(12) Hub"), 12);
  assert.equal(waiting.fromTitle("(1)"), 1);
  assert.equal(waiting.fromTitle("Maps"), 0);
  assert.equal(waiting.fromTitle(""), 0);
  assert.equal(waiting.fromTitle(undefined), 0);
  assert.equal(waiting.fromTitle("(0) Maps"), 0);
  // only at the start, as the page writes it: a title with a number inside is a title
  assert.equal(waiting.fromTitle("Maps (3)"), 0);
  assert.equal(waiting.fromTitle(" (3) Maps"), 0);
  assert.equal(waiting.fromTitle("(3)Maps"), 0);
  assert.equal(waiting.fromTitle("(-3) Maps"), 0);
  assert.equal(waiting.fromTitle("(1e3) Maps"), 0);
  assert.equal(waiting.fromTitle("(99999999999) Maps"), 0);   // not a count of this page: seven digits and over are refused
});

test("the sum over the hubs, and the text beside the menu bar icon", () => {
  assert.equal(waiting.total([{ waiting: 2 }, { waiting: 0 }, { waiting: 5 }, {}]), 7);
  assert.equal(waiting.total([]), 0);
  assert.equal(waiting.trayTitle(0), "");
  assert.equal(waiting.trayTitle(-1), "");
  assert.equal(waiting.trayTitle(NaN), "");
  assert.equal(waiting.trayTitle(7), "7");
  assert.equal(waiting.trayTitle(99), "99");
  assert.equal(waiting.trayTitle(100), "99+");
  assert.equal(waiting.badgeText(3), "3");
});

test("the Dock: with a window shown or minimized the app is regular, with none it is accessory", () => {
  assert.equal(waiting.activationFor([]), "accessory");
  assert.equal(waiting.activationFor([{ visible: false, minimized: false }]), "accessory");
  assert.equal(waiting.activationFor([{ visible: true, minimized: false }]), "regular");
  assert.equal(waiting.activationFor([{ visible: false, minimized: true }]), "regular");   // lives in the Dock
  assert.equal(waiting.activationFor([{ visible: false, minimized: false }, { visible: true, minimized: false }]), "regular");
});

test("the global shortcut shows a hidden window and hides the one in front", () => {
  assert.equal(waiting.toggleAction({ exists: false }), "show");
  assert.equal(waiting.toggleAction({ exists: true, visible: false, focused: false, minimized: false }), "show");
  assert.equal(waiting.toggleAction({ exists: true, visible: true, focused: false, minimized: false }), "show");   // behind another app: bring it up
  assert.equal(waiting.toggleAction({ exists: true, visible: true, focused: true, minimized: false }), "hide");
  assert.equal(waiting.toggleAction({ exists: true, visible: true, focused: true, minimized: true }), "show");
});

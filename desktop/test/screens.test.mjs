import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import * as i18n from "../src/i18n.mjs";
import * as screens from "../src/screens.mjs";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));

test("the status screen has no script, escapes what it shows, and never sends an unproven port to the browser", () => {
  const html = screens.status("old", (k) => (k === "app.status.old" ? "<b>&</b>" : k), { lang: "en" });
  assert.doesNotMatch(html, /<script/i);
  assert.match(html, /&lt;b&gt;&amp;&lt;\/b&gt;/);
  for (const state of ["old", "foreign", "down", "busy", "starting"]) {
    const links = [...screens.status(state, (k) => k).matchAll(/href="([^"]+)"/g)].map((m) => m[1]);
    assert.ok(links.every((l) => l === "hubapp://action/retry"), `${state}: ${links}`);
  }
  // §6.1: a main hub with no service offers the repair; a service that does not bring the hub up — its start and its log
  const links = (state) => [...screens.status(state, (k) => k).matchAll(/href="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(links("missing"), ["hubapp://action/repair"]);
  assert.deepEqual(links("stuck"), ["hubapp://action/start", "hubapp://action/log"]);
  assert.match(screens.CSP, /default-src 'none'/);
  assert.doesNotMatch(screens.CSP, /script-src/);
  assert.match(screens.status("down", (k) => k, { lang: "ar" }), /dir="rtl"/);
  // an unknown state is "down", never a raw word
  assert.match(screens.status("<x>", (k) => k), /app\.status\.down/);
  // …nor a name every object has: the address of a status screen is a page's to write
  for (const odd of ["constructor", "__proto__", "toString", "hasOwnProperty"]) assert.match(screens.status(odd, (k) => k), /app\.status\.down/, odd);
});

test("every text of the screens is in English and Russian", () => {
  const en = JSON.parse(fs.readFileSync(path.join(ROOT, "..", "i18n", "en.json"), "utf8"));
  const ru = JSON.parse(fs.readFileSync(path.join(ROOT, "..", "i18n", "ru.json"), "utf8"));
  const src = fs.readFileSync(path.join(ROOT, "src", "screens.mjs"), "utf8");
  const keys = [...new Set([...src.matchAll(/"(app\.[a-z_.]+)"/g)].map((m) => m[1]))];
  assert.ok(keys.length >= 10);
  for (const k of keys) {
    assert.ok(en[k], `en: ${k}`);
    assert.ok(ru[k], `ru: ${k}`);
  }
});

test("the language: the hub's, then the system's, then English; a missing key shows English", () => {
  assert.equal(i18n.pick(ROOT, ["ru"]), "ru");
  assert.equal(i18n.pick(ROOT, ["ru-RU"]), "ru");
  assert.equal(i18n.pick(ROOT, [undefined, "pt-BR"]), "pt-BR");
  assert.equal(i18n.pick(ROOT, ["xx", "zz-ZZ"]), "en");
  const ru = JSON.parse(fs.readFileSync(path.join(ROOT, "..", "i18n", "ru.json"), "utf8"));
  assert.equal(i18n.t(ROOT, "ru", "app.status.retry"), ru["app.status.retry"]);
  assert.notEqual(ru["app.status.retry"], i18n.t(ROOT, "en", "app.status.retry"));
  assert.equal(i18n.t(ROOT, "en", "app.status.no_such_key"), "app.status.no_such_key");
});

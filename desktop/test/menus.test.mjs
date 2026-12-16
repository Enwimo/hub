import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import * as contextmenu from "../src/contextmenu.mjs";
import * as i18n from "../src/i18n.mjs";
import * as menus from "../src/menus.mjs";

const SRC = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "src");
const CATALOG = path.join(SRC, "..", "..", "i18n");

const tr = (k, p = {}) => `<${k}${Object.keys(p).length ? ":" + JSON.stringify(p) : ""}>`;
const hub = (name, extra = {}) => ({ name, title: name === "main" ? "Hub" : name.toUpperCase(), waiting: 0, state: "ok", ...extra });
const model = (hubs, current = "main") => ({ appName: "Hub", appVersion: "1.0.0", hubs, current });

function walk(items, out = []) {
  for (const i of items) {
    out.push(i);
    if (i.submenu) walk(i.submenu, out);
  }
  return out;
}
const byLabel = (items, key) => walk(items).find((i) => i.label === `<${key}>` || i.label?.startsWith(`<${key}:`));

test("the app's own update in its menu: check, the offer, the download, the .dmg after a failure; none in a checkout", () => {
  const with_ = (appUpdate) => ({ ...model([hub("main")]), appUpdate });
  const app = (m) => menus.menuBar(m, tr)[0].submenu;
  assert.equal(byLabel(app(model([hub("main")])), "app.update.check"), undefined);
  assert.deepEqual(byLabel(app(with_({ state: "idle" })), "app.update.check").action, ["checkAppUpdate"]);
  assert.equal(byLabel(app(with_({ state: "checking" })), "app.update.checking").enabled, false);
  const offer = byLabel(app(with_({ state: "available", version: "1.3.0", how: "squirrel" })), "app.update.install");
  assert.deepEqual([offer.label, offer.action], ['<app.update.install:{"version":"1.3.0"}>', ["installAppUpdate"]]);
  assert.deepEqual(byLabel(app(with_({ state: "available", version: "1.3.0", how: "dmg" })), "app.update.download").action, ["installAppUpdate"]);
  assert.equal(byLabel(app(with_({ state: "downloading", version: "1.3.0" })), "app.update.downloading").enabled, false);
  assert.deepEqual(byLabel(app(with_({ state: "error", version: "1.3.0" })), "app.update.download").action, ["downloadAppUpdate"]);
  // the menu bar icon's menu shows it only when there is one to take
  assert.equal(byLabel(menus.trayMenu(with_({ state: "idle" }), tr), "app.update.check"), undefined);
  assert.deepEqual(byLabel(menus.trayMenu(with_({ state: "available", version: "1.3.0", how: "squirrel" }), tr), "app.update.install").action,
    ["installAppUpdate"]);
});

test("the menu bar: the app, Edit, View, Server, Window, Help — in the Mac's order", () => {
  const bar = menus.menuBar(model([hub("main")]), tr);
  assert.deepEqual(bar.map((m) => m.label), ["Hub", "<app.menu.edit>", "<app.menu.view>", "<app.menu.server>", "<app.menu.window>", "<app.menu.help>"]);
  assert.deepEqual(bar.map((m) => m.role), [undefined, "editMenu", "viewMenu", undefined, "window", "help"]);
});

test("no two menus of the bar share a name in any language: the hub's own menu is named by what it holds", () => {
  // the app is called Hub in every language, so a menu of the hub's service called "Hub" too read as two app menus
  for (const lang of fs.readdirSync(CATALOG).filter((f) => /^[a-z]{2}(-[A-Z]{2})?\.json$/.test(f)).map((f) => f.slice(0, -5))) {
    const real = (k, p) => i18n.t(path.join(SRC, ".."), lang, k, p);
    const names = menus.menuBar(model([hub("main")]), real).map((m) => m.label);
    assert.equal(new Set(names).size, names.length, `${lang}: ${names.join(" | ")}`);
  }
});

test("Edit has what ⌘C and ⌘V need, and find", () => {
  const edit = menus.menuBar(model([hub("main")]), tr)[1].submenu;
  const roles = edit.map((i) => i.role).filter(Boolean);
  for (const r of ["undo", "redo", "cut", "copy", "paste", "pasteAndMatchStyle", "selectAll"]) assert.ok(roles.includes(r), r);
  const find = byLabel(edit, "app.menu.find");
  assert.equal(find.accelerator, "CommandOrControl+F");
  assert.deepEqual(find.action, ["find"]);
  assert.equal(byLabel(edit, "app.menu.find_next").accelerator, "CommandOrControl+G");
  assert.equal(byLabel(edit, "app.menu.find_prev").accelerator, "Shift+CommandOrControl+G");
  assert.ok(edit.every((i) => i.type === "separator" || i.label), "every item has a label of its own: the roles' English ones are not shown");
});

test("the app menu: settings of the hub ⌘, and of the app, quit", () => {
  const app = menus.menuBar(model([hub("main")]), tr)[0].submenu;
  assert.equal(byLabel(app, "app.menu.hub_settings").accelerator, "Command+,");
  assert.deepEqual(byLabel(app, "app.menu.hub_settings").action, ["hubSettings"]);
  assert.deepEqual(byLabel(app, "app.menu.app_settings").action, ["appSettings"]);
  // the app's own Quit, not the role: its press alone asks the sheet (a signal or a log out never waits on it)
  const quit = byLabel(app, "app.menu.quit");
  assert.deepEqual([quit.label, quit.accelerator, quit.action, quit.role],
    ['<app.menu.quit:{"name":"Hub"}>', "Command+Q", ["quit"], undefined]);
  assert.ok(!app.some((i) => i.role === "quit"));
  assert.ok(["services", "hide", "hideOthers", "unhide"].every((r) => app.some((i) => i.role === r)));
  // no hub at all: its settings have nowhere to go
  assert.equal(byLabel(menus.menuBar(model([], null), tr)[0].submenu, "app.menu.hub_settings").enabled, false);
});

test("View: reload, zoom, full screen; the developer tools only by their keys", () => {
  const view = menus.menuBar(model([hub("main")]), tr)[2].submenu;
  const roles = view.map((i) => i.role).filter(Boolean);
  for (const r of ["reload", "zoomIn", "zoomOut", "resetZoom", "togglefullscreen"]) assert.ok(roles.includes(r), r);
  const dev = view.find((i) => i.role === "toggleDevTools");
  assert.equal(dev.visible, false);
  assert.equal(dev.accelerator, "Alt+Command+I");
});

test("Hub: restart and turn off while it runs; turn on only where it does not answer", () => {
  const items = (state, extra) => menus.menuBar(model([hub("main", { state, ...extra })]), tr)[3].submenu;
  const running = items("ok");
  assert.deepEqual(byLabel(running, "app.menu.restart_hub").action, ["restartHub"]);
  assert.equal(byLabel(running, "app.menu.restart_hub").enabled, true);
  assert.deepEqual(byLabel(running, "app.menu.off_hub").action, ["offHub"]);
  assert.equal(byLabel(running, "app.menu.on_hub"), undefined);
  assert.equal(byLabel(running, "app.menu.open_browser").enabled, true);
  const down = items("down");
  assert.deepEqual(byLabel(down, "app.menu.on_hub").action, ["onHub"]);
  assert.equal(byLabel(down, "app.menu.off_hub"), undefined);
  assert.equal(byLabel(down, "app.menu.restart_hub").enabled, false);
  assert.equal(byLabel(down, "app.menu.open_browser").enabled, false);
  // a hub with no proof (older than the app) is a live program: it can be restarted and turned off, never opened in the browser
  const old = items("old");
  assert.equal(byLabel(old, "app.menu.restart_hub").enabled, true);
  assert.equal(byLabel(old, "app.menu.open_browser").enabled, false);
  assert.deepEqual(byLabel(items("foreign"), "app.menu.open_browser").enabled, false);
  assert.equal(menus.serviceVerb(hub("main", { state: "starting" })), "off");
  assert.equal(menus.serviceVerb(null), "off");
  // silent for long, or with no service: as "down" — nothing to turn off, its service to turn on
  for (const state of ["stuck", "missing"]) {
    assert.deepEqual(byLabel(items(state), "app.menu.on_hub").action, ["onHub"], state);
    assert.equal(byLabel(items(state), "app.menu.restart_hub").enabled, false, state);
  }
  assert.equal(menus.trayState(model([hub("main", { state: "stuck" })]), tr), "<app.tray.down>");
});

test("Hub: Remove the hub… — last in the menu, for a hub that is on this machine only", () => {
  const items = (extra) => menus.menuBar(model([hub("main", extra)]), tr)[3].submenu;
  const last = items({}).at(-1);
  assert.equal(last.label, "<app.menu.remove_hub>");
  assert.deepEqual(last.action, ["removeHub"]);
  assert.equal(last.enabled, true);
  assert.equal(items({ state: "down" }).at(-1).enabled, true);   // a hub that is off is removed all the same
  assert.equal(items({ installed: false }).at(-1).enabled, false);   // the window of a hub not installed yet
  assert.equal(items({}).at(-2).type, "separator");
});

test("Hub: with several hubs the menu says which one it acts on, and follows the current one", () => {
  const hubs = [hub("main"), hub("maps", { state: "down" })];
  const first = menus.menuBar(model(hubs, "maps"), tr)[3].submenu;
  assert.equal(first[0].label, "MAPS");
  assert.equal(first[0].enabled, false);
  assert.ok(byLabel(first, "app.menu.on_hub"));
  const second = menus.menuBar(model(hubs, "main"), tr)[3].submenu;
  assert.equal(second[0].label, "Hub");
  assert.ok(byLabel(second, "app.menu.off_hub"));
  // one hub: no heading
  assert.notEqual(menus.menuBar(model([hub("main")]), tr)[3].submenu[0].enabled, false);
});

test("Window: the hubs' windows, the current one checked, the number of those who wait", () => {
  const hubs = [hub("main"), hub("maps", { waiting: 3 })];
  const win = menus.menuBar(model(hubs, "maps"), tr)[4].submenu;
  const rows = win.filter((i) => i.action);
  assert.deepEqual(rows.map((i) => i.action), [["reveal", "main"], ["reveal", "maps"]]);
  assert.deepEqual(rows.map((i) => i.checked), [false, true]);
  assert.deepEqual(rows.map((i) => i.label), ["Hub", "MAPS (3)"]);
  assert.ok(win.some((i) => i.role === "minimize") && win.some((i) => i.role === "front"));
  assert.equal(win[0].role, "close");   // ⌘W: there is no File menu, so no other way to the key
});

test("Help: the documentation and the report", () => {
  const help = menus.menuBar(model([hub("main")]), tr)[5].submenu;
  assert.deepEqual(help.map((i) => i.action), [["docs"], ["report"]]);
});

test("the menu bar icon: the state, who waits, the hubs, settings, quit", () => {
  const quiet = menus.trayMenu(model([hub("main")]), tr);
  assert.equal(quiet[0].label, "<app.tray.ok>");
  assert.equal(quiet[0].enabled, false);
  assert.equal(byLabel(quiet, "app.tray.show_waiting"), undefined);
  assert.deepEqual(byLabel(quiet, "app.tray.open").action, ["open"]);
  const busy = menus.trayMenu(model([hub("main", { waiting: 2 }), hub("maps", { waiting: 1 })]), tr);
  assert.equal(busy[0].label, '<app.tray.waiting:{"n":3}>');
  assert.deepEqual(byLabel(busy, "app.tray.show_waiting").action, ["revealWaiting"]);
  assert.deepEqual(busy.filter((i) => i.action?.[0] === "reveal").map((i) => i.label), ["Hub (2)", "MAPS (1)"]);
  assert.deepEqual(byLabel(busy, "app.menu.app_settings").action, ["appSettings"]);
  assert.deepEqual(busy.at(-1).action, ["quit"]);
  assert.equal(menus.trayMenu(model([hub("main", { state: "down" })]), tr)[0].label, "<app.tray.down>");
  assert.equal(menus.trayState(model([hub("main", { state: "down" }), hub("maps")]), tr), "<app.tray.ok>");   // one of them runs
});

test("the Dock menu: the hubs", () => {
  assert.deepEqual(menus.dockMenu(model([hub("main"), hub("maps", { waiting: 4 })]), tr).map((i) => [i.label, i.action]),
    [["Hub", ["reveal", "main"]], ["MAPS (4)", ["reveal", "maps"]]]);
  assert.deepEqual(menus.dockMenu(model([]), tr), []);
});

test("a spec is plain data: nothing in it to run, so a changed menu is found by its text", () => {
  const all = [...menus.menuBar(model([hub("main"), hub("maps", { waiting: 1 })]), tr), ...menus.trayMenu(model([hub("main")]), tr), ...menus.dockMenu(model([hub("main")]), tr)];
  const text = JSON.stringify(all);
  assert.deepEqual(JSON.parse(text), JSON.parse(JSON.stringify(JSON.parse(text))));
  for (const i of walk(all)) assert.ok(!Object.values(i).some((v) => typeof v === "function"));
});

test("the context menu: only what is allowed is in it", () => {
  const entry = { name: "main", web: "http://127.0.0.1:8787", files: "http://127.0.0.1:8788" };
  const keys = (params) => contextmenu.items(params, entry, tr).map((i) => i.label?.replace(/^<|>$/g, "") ?? i.type);
  assert.deepEqual(keys({}), []);
  assert.deepEqual(keys({ selectionText: "  " }), []);
  assert.deepEqual(keys({ selectionText: "some" }), ["app.menu.copy", "app.menu.select_all"]);
  assert.deepEqual(keys({ isEditable: true, editFlags: {} }), ["app.menu.cut", "app.menu.copy", "app.menu.paste", "app.menu.select_all"]);
  const edit = contextmenu.items({ isEditable: true, editFlags: { canCut: false, canPaste: true } }, entry, tr);
  assert.deepEqual(edit.map((i) => [i.role, i.enabled]), [["cut", false], ["copy", true], ["paste", true], ["selectAll", true]]);
  // a link out: open in the browser (externalOk), copy
  const out = contextmenu.items({ linkURL: "https://example.test/a" }, entry, tr);
  assert.deepEqual(out.map((i) => i.action), [["openLink", "https://example.test/a"], ["copyLink", "https://example.test/a"]]);
  // a link of the hub itself, or to this machine: no "open in the browser" (the browser would hand its cookie to a port), copy stays
  for (const own of ["http://127.0.0.1:8787/#/s/a", "http://localhost:9000/", "http://127.0.0.1:1/"]) {
    assert.deepEqual(contextmenu.items({ linkURL: own }, entry, tr).map((i) => i.action?.[0]), ["copyLink"], own);
  }
  // other schemes: nothing about them at all
  for (const odd of ["javascript:alert(1)", "file:///etc/passwd", "data:text/html,x", "icons8-hub://open", "https://u:p@example.test/"]) {
    const got = contextmenu.items({ linkURL: odd }, entry, tr).map((i) => i.action?.[0]);
    assert.ok(!got.includes("openLink"), odd);
  }
  assert.deepEqual(contextmenu.items({ linkURL: "javascript:alert(1)" }, entry, tr), []);
  assert.deepEqual(contextmenu.items({ linkURL: "mailto:a@example.test" }, entry, tr).map((i) => i.action?.[0]), ["openLink", "copyLink"]);
  // an image: copy it; save it only from the hub itself
  const img = contextmenu.items({ mediaType: "image", srcURL: "http://127.0.0.1:8787/a.png", x: 4, y: 5 }, entry, tr);
  assert.deepEqual(img.map((i) => i.action), [["copyImage", 4, 5], ["saveImage", "http://127.0.0.1:8787/a.png"]]);
  assert.deepEqual(contextmenu.items({ mediaType: "image", srcURL: "https://example.test/a.png" }, entry, tr).map((i) => i.action?.[0]), ["copyImage"]);
  assert.deepEqual(contextmenu.items({ mediaType: "image", srcURL: "http://127.0.0.1:9999/a.png" }, entry, tr).map((i) => i.action?.[0]), ["copyImage"]);
  // spelling: suggestions first, then the dictionary
  const spell = contextmenu.items({ isEditable: true, misspelledWord: "helo", dictionarySuggestions: ["hello", "help", "", 5, "hole", "held", "hero", "hell"] }, entry, tr);
  assert.deepEqual(spell.slice(0, 7).map((i) => i.action), [["replace", "hello"], ["replace", "help"], ["replace", "hole"], ["replace", "held"], ["replace", "hero"], ["addWord", "helo"], undefined]);
  assert.equal(spell.at(-1).type === "separator", false);
  // a link in a text field: both
  const both = contextmenu.items({ isEditable: true, linkURL: "https://example.test/", editFlags: {} }, entry, tr).map((i) => i.action?.[0] ?? i.role ?? i.type);
  assert.deepEqual(both, ["openLink", "copyLink", "separator", "cut", "copy", "paste", "selectAll"]);
});

test("every app.* text the code asks for is in the English and the Russian catalog", () => {
  const en = JSON.parse(fs.readFileSync(path.join(CATALOG, "en.json"), "utf8"));
  const ru = JSON.parse(fs.readFileSync(path.join(CATALOG, "ru.json"), "utf8"));
  const used = new Set();
  const scan = (dir) => {
    for (const f of fs.readdirSync(dir, { withFileTypes: true })) {
      const p = path.join(dir, f.name);
      if (f.isDirectory()) scan(p);
      else if (/\.(mjs|cjs|js)$/.test(f.name)) for (const m of fs.readFileSync(p, "utf8").matchAll(/["'`](app\.[a-z_]+\.[a-z_]+)["'`]/g)) used.add(m[1]);
    }
  };
  scan(SRC);
  // the build writes the text the system shows for the app: the microphone's reason in Info.plist (its MIC)
  const build = path.join(SRC, "..", "..", "tools", "package", "desktop.py");
  const mic = fs.readFileSync(build, "utf8").match(/^MIC = "(app\.[a-z_]+\.[a-z_]+)"/m);
  assert.ok(mic, "tools/package/desktop.py names no MIC");
  used.add(mic[1]);
  assert.ok(used.size > 80, `found ${used.size} keys`);
  const missing = [...used].filter((k) => !(k in en) || !(k in ru));
  assert.deepEqual(missing, []);
  // the other way: a text nobody asks for is dead weight in every catalog
  const unused = Object.keys(en).filter((k) => k.startsWith("app.") && !used.has(k));
  assert.deepEqual(unused, []);
  // the same placeholders in both
  for (const k of used) {
    const names = (s) => [...String(s).matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort().join();
    assert.equal(names(ru[k]), names(en[k]), k);
  }
});

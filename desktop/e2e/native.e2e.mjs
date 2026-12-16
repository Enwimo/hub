// The Mac's native behaviour (spec §4): the menu bar, the number, the Dock, the shortcut, the settings screen, the find bar,
// the context menu, the quit sheet, the Server menu's commands — the real Electron against a stand-in hub. The Mac's file
// (platform/darwin.mjs) is run on Linux under Xvfb (HUB_DESKTOP_PLATFORM=darwin) and what it put on the screen is read
// back through `globalThis.__hubDesktop` (HUB_DESKTOP_E2E=1); what needs a real Mac screen is in the report of the slice.
// Run: xvfb-run -a node --test --test-concurrency=1 e2e/native.e2e.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterEach, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";

import { FakeHub, listen } from "./fakehub.mjs";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const EXE = path.join(ROOT, "node_modules", "electron", "dist",
  process.platform === "darwin" ? "Electron.app/Contents/MacOS/Electron" : "electron");
const OS_SANDBOX_OFF = process.platform === "linux" ? ["--no-sandbox"] : [];

let hub;
let app;

function env(h, extra = {}) {
  const e = { ...process.env, HOME: h.home, XDG_CONFIG_HOME: path.join(h.home, ".config"),
    HUB_DESKTOP_USER_DATA: path.join(h.home, "app-data"), HUB_DESKTOP_PLATFORM: "darwin", HUB_DESKTOP_E2E: "1",
    HUB_DESKTOP_QUIT_NOTICE: "0", ...extra };
  delete e.ELECTRON_RUN_AS_NODE;
  for (const k of Object.keys(e)) if (/^HUB_(STATE_DIR|CONFIG_DIR|SESSION|WEB_PORT|FILES_PORT)$/.test(k)) delete e[k];   // never a live hub's
  return e;
}

async function launch(h, extra) {
  const a = await electron.launch({ executablePath: EXE, args: [ROOT, ...OS_SANDBOX_OFF], env: env(h, extra), timeout: 30000 });
  await a.evaluate(({ shell }) => {
    globalThis.__opened = [];
    shell.openExternal = async (u) => { globalThis.__opened.push(u); };
  });
  return a;
}

async function until(fn, ms = 10000) {
  const end = Date.now() + ms;
  for (;;) {
    const v = await fn();
    if (v) return v;
    if (Date.now() > end) return v;
    await new Promise((r) => setTimeout(r, 100));
  }
}

async function hubPage() {
  const win = await app.firstWindow();
  await win.waitForURL((u) => u.href.startsWith(hub.webUrl), { timeout: 20000 });
  await win.waitForSelector("#h");
  return win;
}

const applied = () => app.evaluate(() => globalThis.__hubDesktop?.applied);
// ⌘Q: the app menu's own Quit item, as the press of the keys reaches it
const pressQuit = () => app.evaluate(({ Menu }) =>
  Menu.getApplicationMenu().items[0].submenu.items.find((i) => i.accelerator === "Command+Q").click());
const bar = () => app.evaluate(({ Menu }) => Menu.getApplicationMenu().items.map((i) => ({
  label: i.label, role: i.role,
  items: (i.submenu?.items || []).map((s) => ({ label: s.label, role: s.role, type: s.type, accelerator: s.accelerator ?? null, visible: s.visible, enabled: s.enabled })),
})));

before(() => {
  assert.ok(fs.existsSync(EXE), `no Electron at ${EXE}: npm install in desktop/`);
});

afterEach(async () => {
  await app?.close().catch(() => {});
  app = null;
  hub?.close();
});

test("the menu bar: the app, Edit with what ⌘C and ⌘V need, View, Server, Window, Help — in the hub's language", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  await hubPage();
  await until(async () => (await applied())?.policy);
  const items = await bar();
  assert.deepEqual(items.map((i) => i.label), [await app.evaluate(({ app: a }) => a.getName()), "Edit", "View", "Server", "Window", "Help"]);
  const edit = items[1].items;
  // (Electron keeps a role in lower case; the Speech submenu's two are inside it)
  assert.deepEqual(edit.filter((i) => i.role).map((i) => i.role), ["undo", "redo", "cut", "copy", "paste", "pasteandmatchstyle", "selectall"]);
  assert.ok(edit.some((i) => i.label === "Find…" && i.accelerator === "CommandOrControl+F"), JSON.stringify(edit));
  const view = items[2].items;
  assert.equal(view.find((i) => i.role === "toggledevtools")?.visible, false);
  const hubMenu = items[3].items.filter((i) => i.type !== "separator").map((i) => [i.label, i.enabled]);
  assert.deepEqual(hubMenu, [["Open in browser", true], ["Update the hub…", true], ["Restart the hub", true], ["Turn the hub off", true],
    ["Show the log", true], ["Open the hub's folder", true], ["Remove the hub…", true]]);
  assert.ok(items[4].items.some((i) => i.label === "Maps" && i.type === "checkbox"), JSON.stringify(items[4].items));
  assert.equal(items[4].items[0].role, "close");   // ⌘W
  assert.deepEqual(items[5].items.map((i) => i.label), ["Documentation", "Report a problem"]);
});

test("the number of those waiting: the page's title, on the Dock badge and beside the menu bar icon", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  assert.equal((await applied()).badge, 0);
  await win.evaluate(() => { document.title = "(3) Maps"; });
  assert.ok(await until(async () => (await applied()).badge === 3), JSON.stringify(await applied()));
  const a = await applied();
  assert.equal(a.trayTitle, "3");
  assert.equal(a.trayTip, "3 waiting for you");
  assert.ok(a.tray.some((i) => i.label === "3 waiting for you"));
  assert.ok(a.dock.some((i) => i.label === "Maps (3)"));
  // the window's own title stays the hub's name: the number is the Dock's and the menu bar's
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].getTitle()), "Maps");
  await win.evaluate(() => { document.title = "(120) Maps"; });
  assert.ok(await until(async () => (await applied()).trayTitle === "99+"));
  assert.equal((await applied()).badge, 120);
  await win.evaluate(() => { document.title = "Maps"; });
  assert.ok(await until(async () => (await applied()).badge === 0));
  assert.equal((await applied()).trayTitle, "");
});

test("the Dock only with a window: closing the last one makes the app accessory, a window brings it back", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub, { HUB_DESKTOP_KEEP_WARM: "1" });
  await hubPage();
  assert.ok(await until(async () => (await applied()).policy === "regular"));
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());   // hides: the page stays
  assert.ok(await until(async () => (await applied()).policy === "accessory"), JSON.stringify(await applied()));
  await app.evaluate(({ app: a }) => a.emit("activate"));   // a click on the menu bar icon's "Open", the Dock, `hub open`
  assert.ok(await until(async () => (await applied()).policy === "regular"));
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().filter((w) => w.isVisible()).length), 1);
});

test("started by the login: the page loads in a hidden window, no Dock; the first open shows it", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub, { HUB_DESKTOP_AT_LOGIN: "1" });
  assert.ok(await until(() => hub.requests.some((r) => r.part === "web" && r.path === "/" && r.nonce)), "the page was not loaded");
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().filter((w) => w.isVisible()).length), 0);
  assert.equal((await applied()).policy, "accessory");
  await new Promise((r) => setTimeout(r, 700));   // ready-to-show has come and gone: still hidden
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().filter((w) => w.isVisible()).length), 0);
  await app.evaluate(({ app: a }) => a.emit("activate"));
  assert.ok(await until(async () => (await applied()).policy === "regular"));
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().filter((w) => w.isVisible()).length), 1);
});

test("started by the login with \"keep the hub ready\" off: no window and no page at all; the first open makes it", async () => {
  hub = await new FakeHub().start();
  fs.mkdirSync(path.join(hub.home, "app-data"), { recursive: true });
  fs.writeFileSync(path.join(hub.home, "app-data", "app-settings.json"), JSON.stringify({ keepWarm: false }));
  app = await launch(hub, { HUB_DESKTOP_AT_LOGIN: "1" });
  await new Promise((r) => setTimeout(r, 1500));
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), 0);
  assert.ok(!hub.requests.some((r) => r.part === "web"), "a page was loaded behind the person's back");
  await app.evaluate(({ app: a }) => a.emit("activate"));   // the menu bar icon's "Open", the Dock, `hub open`
  assert.ok(await until(() => hub.requests.some((r) => r.part === "web" && r.path === "/" && r.nonce)), "the open made no page");
});

test("a window the login started and nobody saw does not overwrite the place the person left", async () => {
  hub = await new FakeHub().start();
  fs.mkdirSync(path.join(hub.home, "app-data"), { recursive: true });
  const file = path.join(hub.home, "app-data", "windows.json");
  const mine = JSON.stringify({ maps: { bounds: { x: 20, y: 20, width: 1000, height: 700 }, maximized: true, fullscreen: false } });
  fs.writeFileSync(file, mine);
  app = await launch(hub, { HUB_DESKTOP_AT_LOGIN: "1" });
  assert.ok(await until(() => hub.requests.some((r) => r.part === "web" && r.path === "/" && r.nonce)));
  await app.close();
  app = null;
  assert.equal(fs.readFileSync(file, "utf8"), mine);
});

test("the Hub menu: restart, turn off (after a question) and turn on are the hub's own command, nothing else", async () => {
  hub = await new FakeHub().start();
  const bin = path.join(hub.home, ".local", "bin");
  fs.mkdirSync(bin, { recursive: true });
  const log = path.join(hub.home, "cmd.log");
  fs.writeFileSync(path.join(bin, "hub-maps"), `#!/bin/sh\necho "$@ state=$HUB_STATE_DIR" >> "${log}"\n`, { mode: 0o755 });
  app = await launch(hub);
  await hubPage();
  await app.evaluate(({ dialog }) => { globalThis.__asked = 0; globalThis.__answer = 1; dialog.showMessageBox = async () => { globalThis.__asked++; return { response: globalThis.__answer, checkboxChecked: false }; }; });
  const run = (name) => app.evaluate((_, n) => globalThis.__hubDesktop.run(n), name);
  await run("restartHub");
  assert.ok(await until(() => fs.existsSync(log) && fs.readFileSync(log, "utf8").includes("restart")));
  await run("offHub");   // the question says "cancel"
  await new Promise((r) => setTimeout(r, 600));
  assert.equal(fs.readFileSync(log, "utf8").trim().split("\n").length, 1);
  assert.equal(await app.evaluate(() => globalThis.__asked), 1);
  await app.evaluate(() => { globalThis.__answer = 0; });
  await run("offHub");
  assert.ok(await until(() => fs.readFileSync(log, "utf8").trim().split("\n").length === 2));
  await run("onHub");
  assert.ok(await until(() => fs.readFileSync(log, "utf8").trim().split("\n").length === 3));
  assert.deepEqual(fs.readFileSync(log, "utf8").trim().split("\n").map((l) => l.split(" ")[0]), ["restart", "off", "on"]);
  // the further hub's wrapper names its folder itself: the app adds none
  assert.ok(fs.readFileSync(log, "utf8").split("\n").every((l) => !l || l.endsWith("state=")));
});

test("a hello that finds the page already in place leaves it alone: its route and its state stay", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  await win.evaluate(() => { window.__keep = 7; location.hash = "#/s/alpha"; });
  await app.evaluate(() => { const h = globalThis.__hubDesktop.ctx.hubs()[0]; h.wait = 2000; return h.connect(); });
  await new Promise((r) => setTimeout(r, 800));
  assert.equal(await win.evaluate(() => window.__keep), 7);
  assert.equal(new URL(win.url()).hash, "#/s/alpha");
  // and a window that was on the status screen does get the page
  await app.evaluate(() => { const h = globalThis.__hubDesktop.ctx.hubs()[0]; h.state = "down"; h.wait = 2000; return h.connect(); });
  assert.ok(await until(async () => {
    try {
      return (await win.evaluate(() => window.__keep)) === undefined && new URL(win.url()).hash === "";   // loaded anew, at the root
    } catch {
      return false;   // in the middle of the navigation
    }
  }));
});

test("the Hub menu: a command that is not there says so and runs nothing", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  await hubPage();
  await app.evaluate(({ dialog }) => { globalThis.__shown = []; dialog.showMessageBox = async (...a) => { globalThis.__shown.push(a.at(-1)); return { response: 0, checkboxChecked: false }; }; });
  await app.evaluate(() => globalThis.__hubDesktop.run("restartHub"));
  const shown = await until(() => app.evaluate(() => globalThis.__shown).then((s) => s.length && s));
  assert.equal(shown[0].type, "error");
  assert.match(shown[0].detail, /hub-maps/);
});

test("Open in the browser: the hub's own page, only while the hub proves itself", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  await hubPage();
  await app.evaluate(() => globalThis.__hubDesktop.run("openBrowser"));
  assert.ok(await until(async () => (await app.evaluate(() => globalThis.__opened)).length === 1));
  assert.deepEqual(await app.evaluate(() => globalThis.__opened), [`${hub.webUrl}/`]);
  // the state still says "ok" but the port is another program's by now: the live hello decides, nothing is opened
  hub.mode = "foreign";
  await app.evaluate(() => globalThis.__hubDesktop.run("openBrowser"));
  await new Promise((r) => setTimeout(r, 500));
  assert.equal((await app.evaluate(() => globalThis.__opened)).length, 1);
  hub.mode = "honest";
  await app.evaluate(() => { globalThis.__hubDesktop.ctx.hubs()[0].state = "foreign"; });
  await app.evaluate(() => globalThis.__hubDesktop.run("openBrowser"));
  await new Promise((r) => setTimeout(r, 300));
  assert.equal((await app.evaluate(() => globalThis.__opened)).length, 1);
  // the Help menu's addresses go through the same check
  await app.evaluate(() => globalThis.__hubDesktop.run("docs"));
  await app.evaluate(() => globalThis.__hubDesktop.run("report"));
  const opened = await app.evaluate(() => globalThis.__opened);
  assert.equal(opened.length, 3);
  assert.ok(opened.slice(1).every((u) => u.startsWith("https://github.com/")));
});

test("the global shortcut: ⌥⇧Space by default, a taken one is said so, a new one replaces the old", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  await hubPage();
  const reg = (accel) => app.evaluate(({ globalShortcut }, a) => globalShortcut.isRegistered(a), accel);
  const state = () => app.evaluate(() => globalThis.__hubDesktop.ctx.settings.state());
  assert.equal(await reg("Alt+Shift+Space"), true);
  assert.equal((await state()).shortcutStatus, "ok");
  assert.equal((await state()).display, "⌥⇧Space");
  const set = (ev) => app.evaluate((_, e) => globalThis.__hubDesktop.ctx.settings.setShortcut(e), ev);
  const key = (code, mods) => ({ code, metaKey: false, ctrlKey: false, altKey: false, shiftKey: false, ...mods });
  // a key another app holds (here: this app, through the API): "busy", and the old one still works
  await app.evaluate(({ globalShortcut }) => globalShortcut.register("Control+Alt+J", () => {}));
  const busy = await set(key("KeyJ", { ctrlKey: true, altKey: true }));
  assert.equal(busy.result, "busy");
  assert.equal(await reg("Alt+Shift+Space"), true);
  assert.equal(busy.state.shortcut, "Alt+Shift+Space");
  assert.equal(busy.state.shortcutStatus, "ok");
  // no modifier, a modifier alone, an odd code: refused, nothing changes
  for (const bad of [key("KeyA", {}), key("ControlLeft", { ctrlKey: true }), key("Foo", { altKey: true })]) assert.equal((await set(bad)).result, "invalid");
  assert.equal(await reg("Alt+Shift+Space"), true);
  // a free one replaces the old, and is kept
  const good = await set(key("KeyK", { ctrlKey: true, altKey: true }));
  assert.equal(good.result, "ok");
  assert.equal(await reg("Control+Alt+K"), true);
  assert.equal(await reg("Alt+Shift+Space"), false);
  assert.equal(JSON.parse(fs.readFileSync(path.join(hub.home, "app-data", "app-settings.json"), "utf8")).shortcut, "Control+Alt+K");
  // none at all
  const none = await set(null);
  assert.equal(none.state.shortcutStatus, "off");
  assert.equal(await reg("Control+Alt+K"), false);
});

test("the global shortcut shows a hidden window and hides the one in front; a saved one is taken at the next start", async () => {
  hub = await new FakeHub().start();
  fs.mkdirSync(path.join(hub.home, "app-data"), { recursive: true });
  fs.writeFileSync(path.join(hub.home, "app-data", "app-settings.json"), JSON.stringify({ shortcut: "ctrl+alt+h" }));
  app = await launch(hub, { HUB_DESKTOP_KEEP_WARM: "1" });
  await hubPage();
  assert.equal(await app.evaluate(({ globalShortcut }) => globalShortcut.isRegistered("Control+Alt+H")), true);
  assert.equal(await app.evaluate(({ globalShortcut }) => globalShortcut.isRegistered("Alt+Shift+Space")), false);
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].hide());
  await app.evaluate(() => globalThis.__hubDesktop.ctx.toggleMain());
  assert.ok(await until(() => app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].isVisible())));
});

test("the settings screen: its own bridge of four calls; a change is kept and takes effect; no script of the page can reach more", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);   // (no HUB_DESKTOP_KEEP_WARM: the person's setting decides)
  const hubWin = await hubPage();
  assert.equal(await hubWin.evaluate(() => typeof window.hubApp), "undefined");   // the hub's window has no bridge
  await app.evaluate(() => globalThis.__hubDesktop.run("appSettings"));
  const win = await until(() => app.windows().find((w) => w.url().startsWith("hubapp://settings")));
  assert.ok(win, "no settings window");
  await win.waitForSelector("#sc");
  assert.deepEqual(await win.evaluate(() => ({ app: Object.keys(window.hubApp).sort(), require: typeof require, process: typeof process })),
    { app: ["fit", "get", "recording", "setOption", "setShortcut"], require: "undefined", process: "undefined" });
  assert.equal(await win.locator("#sc").innerText(), "⌥⇧Space");
  assert.equal(await win.locator("#warm").isChecked(), true);
  // an inline script of the page is refused by its policy
  await win.addScriptTag({ content: "window.__inline = 1" }).catch(() => {});
  assert.equal(await win.evaluate(() => window.__inline), undefined);
  // a request out of the page goes nowhere
  assert.equal(await win.evaluate(async (u) => { try { await fetch(u, { mode: "no-cors" }); return "read"; } catch { return "blocked"; } }, hub.webUrl + "/api/x"), "blocked");
  // recording a key: the one in force is let go meanwhile (the system would take it before the page saw it), and back after Escape
  const held = () => app.evaluate(({ globalShortcut }) => globalShortcut.isRegistered("Alt+Shift+Space"));
  assert.equal(await held(), true);
  await win.click("#sc");
  assert.ok(await until(async () => (await held()) === false));
  await win.keyboard.press("Escape");
  assert.ok(await until(held), "the shortcut did not come back");
  assert.equal(await win.locator("#sc").innerText(), "⌥⇧Space");
  await win.click("#sc");
  assert.equal(await win.locator("#sc").innerText(), "Press the keys…");
  await win.keyboard.press("Control+Alt+KeyM");
  assert.ok(await until(async () => (await win.locator("#sc").innerText()) !== "Press the keys…"));
  assert.equal(await win.locator("#sc").innerText(), "⌃⌥M");
  assert.equal(await win.locator("#sc-msg").innerText(), "");
  assert.equal(await app.evaluate(({ globalShortcut }) => globalShortcut.isRegistered("Control+Alt+M")), true);
  // a key that cannot be one
  await win.click("#sc");
  await win.keyboard.press("KeyQ");
  assert.ok(await until(async () => (await win.locator("#sc-msg").innerText()).length > 0));
  assert.equal(await win.locator("#sc").innerText(), "⌃⌥M");
  assert.equal(await app.evaluate(({ globalShortcut }) => globalShortcut.isRegistered("Control+Alt+M")), true, "a refused key took the shortcut away");
  // the window grew to hold the message: no scroll bar in a settings window
  assert.ok(await until(() => win.evaluate(() => window.innerHeight >= document.documentElement.scrollHeight)));
  // Escape leaves recording alone
  await win.click("#sc");
  await win.keyboard.press("Escape");
  assert.equal(await win.locator("#sc").innerText(), "⌃⌥M");
  // switches: kept in the file, and "keep ready" off closes the hidden window for real
  const file = path.join(hub.home, "app-data", "app-settings.json");
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().find((w) => w.getURL().startsWith("http://"))?.hide());
  await win.uncheck("#warm");
  assert.ok(await until(() => JSON.parse(fs.readFileSync(file, "utf8")).keepWarm === false));
  assert.ok(await until(async () => (await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().filter((w) => w.getURL().startsWith("http://")).length)) === 0), "the hidden window stayed");
  await win.check("#warm");
  assert.ok(await until(() => JSON.parse(fs.readFileSync(file, "utf8")).keepWarm === true));
  // clearing the key
  await win.click("#sc-clear");
  assert.ok(await until(async () => (await win.locator("#sc").innerText()) === "Not set"));
  assert.equal(await app.evaluate(({ globalShortcut }) => globalShortcut.isRegistered("Control+Alt+M")), false);
});

test("a call to the screens' channels from anywhere but their own contents is refused", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const hubWin = await hubPage();
  await app.evaluate(() => globalThis.__hubDesktop.run("appSettings"));
  await until(() => app.windows().find((w) => w.url().startsWith("hubapp://settings")));
  // the hub's page cannot even name the channel (no bridge); the main process, asked as if from another contents, says no
  const verdict = await app.evaluate(({ ipcMain, BrowserWindow }) => {
    const hubContents = BrowserWindow.getAllWindows().find((w) => w.getURL().startsWith("http://")).webContents;
    const handler = ipcMain._invokeHandlers.get("app:settings:get");
    try {
      return Promise.resolve(handler({ sender: hubContents, senderFrame: hubContents.mainFrame })).then(() => "answered", () => "refused");
    } catch {
      return "refused";   // a handler that throws is a rejected invoke for the caller
    }
  });
  assert.equal(verdict, "refused");
  assert.equal(await hubWin.evaluate(() => typeof window.hubApp), "undefined");
});

test("⌘F: the find bar over the window, the count of matches, Escape closes it", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  await hubPage();
  await app.evaluate(() => globalThis.__hubDesktop.run("find"));
  const bar = () => app.evaluate(({ webContents }) => {
    const wc = webContents.getAllWebContents().find((c) => c.getURL().startsWith("hubapp://find"));
    return wc ? wc.id : null;
  });
  const id = await until(bar);
  assert.ok(id, "no find bar");
  const inBar = (code) => app.evaluate(({ webContents }, [i, c]) => webContents.fromId(i).executeJavaScript(c), [id, code]);
  assert.ok(await until(() => inBar("typeof hubApp === 'object' && Object.keys(hubApp).sort().join()").then((v) => v === "close,find,onFocus,onResult")));
  await inBar("(() => { const q = document.getElementById('q'); q.value = 'hub'; q.dispatchEvent(new Event('input')); })()");
  assert.ok(await until(async () => /^\d+ of \d+$/.test(await inBar("document.getElementById('count').textContent"))), await inBar("document.getElementById('count').textContent"));
  await inBar("(() => { const q = document.getElementById('q'); q.value = 'zzzz-nothing'; q.dispatchEvent(new Event('input')); })()");
  assert.ok(await until(async () => (await inBar("document.getElementById('count').textContent")) === "No matches"));
  assert.equal(await app.evaluate(() => [...globalThis.__hubDesktop.ctx.appui.bars.values()][0].visible), true);
  await inBar("document.getElementById('q').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))");
  assert.ok(await until(() => app.evaluate(() => [...globalThis.__hubDesktop.ctx.appui.bars.values()][0].visible === false)));
});

test("the context menu: a link out opens in the browser, one of the hub's own only copies; nothing odd gets a way out", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  await hubPage();
  await app.evaluate(({ Menu }) => { globalThis.__menus = []; Menu.prototype.popup = function popup() { globalThis.__menus.push(this.items.map((i) => ({ label: i.label, role: i.role, type: i.type }))); globalThis.__last = this; }; });
  const ask = (params) => app.evaluate(({ BrowserWindow }, p) => {
    BrowserWindow.getAllWindows().find((w) => w.getURL().startsWith("http://")).webContents.emit("context-menu", {}, p);
    return globalThis.__menus.at(-1);
  }, params);
  const link = await ask({ linkURL: "https://example.test/x", editFlags: {} });
  assert.deepEqual(link.map((i) => i.label), ["Open link in browser", "Copy link"]);
  await app.evaluate(() => globalThis.__last.items[0].click());
  await app.evaluate(() => globalThis.__last.items[1].click());
  assert.deepEqual(await app.evaluate(() => globalThis.__opened), ["https://example.test/x"]);
  assert.equal(await app.evaluate(({ clipboard }) => clipboard.readText()), "https://example.test/x");
  const own = await ask({ linkURL: `${hub.webUrl}/#/s/a`, editFlags: {} });
  assert.deepEqual(own.map((i) => i.label), ["Copy link"]);
  const field = await ask({ isEditable: true, editFlags: { canCut: true, canCopy: true, canPaste: true, canSelectAll: true } });
  assert.deepEqual(field.map((i) => i.role), ["cut", "copy", "paste", "selectall"]);
  const before = (await app.evaluate(() => globalThis.__menus)).length;
  await ask({ editFlags: {} });
  assert.equal((await app.evaluate(() => globalThis.__menus)).length, before, "an empty menu is not shown");
  // even a menu item built by hand with an address the policy refuses opens nothing
  await ask({ linkURL: "javascript:alert(1)", editFlags: {} });
  assert.equal((await app.evaluate(() => globalThis.__menus)).length, before);
});

test("⌘Q: the sheet says the hub goes on, holds every ⌘Q while it is open, Cancel keeps the app; 'don't show again' is kept", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub, { HUB_DESKTOP_QUIT_NOTICE: "" });
  await hubPage();
  // a sheet that stays open until the test answers it
  await app.evaluate(({ dialog }) => {
    globalThis.__sheets = [];
    dialog.showMessageBox = (...a) => new Promise((resolve) => { globalThis.__sheets.push(a.at(-1)); globalThis.__answer = resolve; });
  });
  const exited = new Promise((r) => app.process().once("exit", () => r(true)));
  await pressQuit();
  assert.ok(await until(async () => (await app.evaluate(() => globalThis.__sheets)).length === 1));
  const [sheet] = await app.evaluate(() => globalThis.__sheets);
  assert.equal(sheet.message, "The hub keeps running");
  assert.deepEqual(sheet.buttons, ["Quit", "Cancel"]);
  assert.equal(sheet.checkboxLabel, "Don't show this again");
  // a second ⌘Q with the sheet open neither quits nor opens a second sheet
  await pressQuit();
  assert.equal(await Promise.race([exited, new Promise((r) => setTimeout(() => r(false), 1000))]), false);
  assert.equal((await app.evaluate(() => globalThis.__sheets)).length, 1);
  // Cancel: the app is still there, and the next ⌘Q asks again (nobody said "don't show again")
  await app.evaluate(() => globalThis.__answer({ response: 1, checkboxChecked: false }));
  assert.equal(await Promise.race([exited, new Promise((r) => setTimeout(() => r(false), 1000))]), false);
  assert.equal((await app.windows()).length >= 1, true);
  await pressQuit();
  assert.ok(await until(async () => (await app.evaluate(() => globalThis.__sheets)).length === 2));
  await app.evaluate(() => globalThis.__answer({ response: 0, checkboxChecked: false }));   // Quit
  assert.equal(await Promise.race([exited, new Promise((r) => setTimeout(() => r(false), 10000))]), true);
  assert.equal(fs.existsSync(path.join(hub.home, "app-data", "app-settings.json")), false);
  // a new run: "Quit" with "don't show again" kept
  app = await launch(hub, { HUB_DESKTOP_QUIT_NOTICE: "" });
  await hubPage();
  await app.evaluate(({ dialog }) => { globalThis.__sheets = 0; dialog.showMessageBox = async () => { globalThis.__sheets++; return { response: 0, checkboxChecked: true }; }; });
  const exited2 = new Promise((r) => app.process().once("exit", () => r(true)));
  await pressQuit();
  assert.equal(await Promise.race([exited2, new Promise((r) => setTimeout(() => r(false), 10000))]), true);
  assert.equal(JSON.parse(fs.readFileSync(path.join(hub.home, "app-data", "app-settings.json"), "utf8")).quitNotice, false);
  // and the next run quits with no sheet at all
  app = await launch(hub, { HUB_DESKTOP_QUIT_NOTICE: "" });
  await hubPage();
  await app.evaluate(({ dialog }) => { globalThis.__sheets = 0; dialog.showMessageBox = async () => { globalThis.__sheets++; return { response: 1, checkboxChecked: false }; }; });
  const exited3 = new Promise((r) => app.process().once("exit", () => r(true)));
  await pressQuit();
  assert.equal(await Promise.race([exited3, new Promise((r) => setTimeout(() => r(false), 10000))]), true);
});

test("a logout or a restart is never held up by the sheet", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub, { HUB_DESKTOP_QUIT_NOTICE: "" });
  await hubPage();
  await app.evaluate(({ dialog }) => { globalThis.__sheets = 0; dialog.showMessageBox = async () => { globalThis.__sheets++; return { response: 1, checkboxChecked: false }; }; });
  const exited = new Promise((r) => app.process().once("exit", () => r(true)));
  await app.evaluate(({ powerMonitor, app: a }) => { powerMonitor.emit("shutdown", { preventDefault() {} }); a.quit(); });
  assert.equal(await Promise.race([exited, new Promise((r) => setTimeout(() => r(false), 10000))]), true);
});

test("a quit by anything but the Quit item — SIGTERM (kill <pid>), the Dock's Quit — goes at once, the sheet never asked", async () => {
  hub = await new FakeHub().start();
  for (const quit of [() => app.process().kill("SIGTERM"), () => app.evaluate(({ app: a }) => a.quit())]) {
    app = await launch(hub, { HUB_DESKTOP_QUIT_NOTICE: "" });
    await hubPage();
    await app.evaluate(({ dialog }) => {   // a sheet nobody answers: it would hold the app for good
      globalThis.__sheets = 0;
      dialog.showMessageBox = () => { globalThis.__sheets++; return new Promise(() => {}); };
    });
    const exited = new Promise((r) => app.process().once("exit", () => r(true)));
    await quit();
    assert.equal(await Promise.race([exited, new Promise((r) => setTimeout(() => r(false), 10000))]), true);
  }
});

test("the app's own update: GitHub's list names a newer release, the app menu offers it, the press opens its .dmg", async () => {
  // a stand-in of GitHub's list of releases: the core's tags and the app's pre-release, as its API answers
  const plat = process.arch === "arm64" ? "mac-arm64" : "mac-x64";
  const dl = "https://github.com/example/hub/releases/download/desktop-v9.9.9";
  const files = ["dmg", "dmg.sha256", "zip", "zip.sha256"].map((e) => `Hub-9.9.9-${plat}.${e}`);
  const asked = [];
  const list = await listen((req, res) => {
    asked.push(req.url);
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify([{ tag_name: "v1.13.0", draft: false, assets: [] },
      { tag_name: "desktop-v9.9.9", draft: false, prerelease: true, body: "", html_url: "https://github.com/example/hub/releases/tag/desktop-v9.9.9",
        assets: files.map((n) => ({ name: n, state: "uploaded", browser_download_url: `${dl}/${n}` })) }]));
  });
  try {
    hub = await new FakeHub().start();
    app = await launch(hub, { HUB_DESKTOP_UPDATE_DELAY_MS: "0", HUB_DESKTOP_UPDATE_SOURCE: JSON.stringify({ repo: "example/hub",
      sign: "adhoc", check: true, api: `http://127.0.0.1:${list.address().port}` }) });
    await hubPage();
    const item = () => app.evaluate(({ Menu }) => Menu.getApplicationMenu().items[0].submenu.items
      .find((i) => /^Download Hub 9\.9\.9/.test(i.label))?.label || null);
    assert.ok(await until(item, 15000), JSON.stringify(await bar()));
    assert.deepEqual(asked, ["/repos/example/hub/releases?per_page=100&page=1"]);   // one page: it names the app's release
    await app.evaluate(({ Menu }) => Menu.getApplicationMenu().items[0].submenu.items
      .find((i) => /^Download Hub 9\.9\.9/.test(i.label)).click());
    assert.ok(await until(async () => (await app.evaluate(() => globalThis.__opened)).includes(`${dl}/Hub-9.9.9-${plat}.dmg`)),
      JSON.stringify(await app.evaluate(() => globalThis.__opened)));
  } finally {
    list.close();
  }
});

test("the hub's window still has no bridge, preload or IPC with all of this on", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  assert.deepEqual(await win.evaluate(() => ({ hubApp: typeof window.hubApp, require: typeof require, process: typeof process, electron: typeof window.electron })),
    { hubApp: "undefined", require: "undefined", process: "undefined", electron: "undefined" });
  const prefs = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().filter((w) => w.getURL().startsWith("http://")).map((w) => {
    const p = w.webContents.getLastWebPreferences();
    return { sandbox: p.sandbox, contextIsolation: p.contextIsolation, nodeIntegration: p.nodeIntegration, preload: p.preload || null };
  }));
  assert.deepEqual(prefs, [{ sandbox: true, contextIsolation: true, nodeIntegration: false, preload: null }]);
});

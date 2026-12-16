// Recording the screen from a hub's window (spec §3.1): a page's getDisplayMedia → the app's own picker → the one source the
// person chose, with real frames — the real Electron against a stand-in hub whose page records the way a plugin does. The Mac's
// "Screen Recording" right is set through HUB_DESKTOP_SCREEN_ACCESS (a Linux display has none to take away); what needs a real
// Mac screen is in the report of the slice.
// Run: xvfb-run -a node --test --test-concurrency=1 e2e/screen.e2e.mjs
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { afterEach, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";

import { FakeHub } from "./fakehub.mjs";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const EXE = path.join(ROOT, "node_modules", "electron", "dist",
  process.platform === "darwin" ? "Electron.app/Contents/MacOS/Electron" : "electron");
const OS_SANDBOX_OFF = process.platform === "linux" ? ["--no-sandbox"] : [];
const PICK = "hubapp://screenpick";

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

async function recorder(url = "/capture.html") {
  const win = await app.firstWindow();
  await win.waitForURL((u) => u.href.startsWith(hub.webUrl), { timeout: 20000 });
  await win.goto(hub.webUrl + url);
  await win.waitForSelector("#h");
  return win;
}

const picker = (ms = 10000) => until(() => app.windows().find((w) => { try { return w.url().startsWith(PICK); } catch { return false; } }), ms);
const pickers = () => app.windows().filter((w) => { try { return w.url().startsWith(PICK); } catch { return false; } }).length;
const result = (win) => win.evaluate(() => window.__capture);
const log = () => { try { return fs.readFileSync(path.join(hub.home, "app-data", "logs", "main.log"), "utf8"); } catch { return ""; } };
const answered = async (win, ms = 15000) => until(async () => { const r = await result(win); return r && r !== "asked" ? r : null; }, ms);

before(() => {
  assert.ok(fs.existsSync(EXE), `no Electron at ${EXE}: npm install in desktop/`);
});

afterEach(async () => {
  await app?.close().catch(() => {});
  app = null;
  hub?.close();
});

test("a page asks for the screen: the picker offers the screens, one is chosen, the page gets real frames — video only, not the sound", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder();
  await win.click("#go-audio");   // video and sound asked: the picker gives the video
  const pick = await picker();
  assert.ok(pick, "no picker");
  await pick.waitForSelector("#grid .card");
  assert.equal(await pick.locator("#share").isEnabled(), true, "the first screen is chosen already");
  assert.match(await pick.locator("#sub").textContent(), /^Maps asks to record/);
  assert.ok(await pick.locator("#grid .card .pic img").count() >= 1, "no picture of the screen");
  await pick.click("#share");
  const r = await answered(win);
  assert.equal(r?.ok, true, JSON.stringify(r));
  assert.deepEqual(r.kinds, ["video"]);
  assert.ok(r.frames >= 3 && r.width > 0 && r.height > 0, JSON.stringify(r));
  assert.ok(await until(async () => (await pickers()) === 0), "the picker stays");
});

test("Cancel is a no: the page's ask fails as a refusal, and it can ask again", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder();
  await win.click("#go");
  const pick = await picker();
  await pick.waitForSelector("#grid .card");
  await pick.click("#cancel");
  assert.equal((await answered(win))?.ok, false);   // (Electron answers a no with AbortError, a refused frame with NotAllowedError)
  assert.ok(await until(async () => (await pickers()) === 0));
  await win.click("#go");
  const again = await picker();
  assert.ok(again, "the second ask has no picker");
  await again.waitForSelector("#grid .card");
  await again.click("#share");
  assert.equal((await answered(win))?.ok, true);
});

test("Escape and the window's own close are a no", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder();
  await win.click("#go");
  let pick = await picker();
  await pick.waitForSelector("#grid .card");
  await pick.keyboard.press("Escape").catch(() => {});   // the window goes with the key
  assert.equal((await answered(win))?.ok, false);
  await win.click("#go");
  pick = await picker();
  await pick.waitForSelector("#grid .card");
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().find((w) => w.webContents.getURL().startsWith("hubapp://screenpick")).close());
  assert.equal((await answered(win))?.ok, false);
});

test("the picker belongs to the window that asked: it is a child of it and its own window is not offered", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder();
  await win.click("#go");
  const pick = await picker();
  await pick.waitForSelector("#grid .card");
  const info = await app.evaluate(({ BrowserWindow }) => {
    const all = BrowserWindow.getAllWindows();
    const p = all.find((w) => w.webContents.getURL().startsWith("hubapp://screenpick"));
    return { modal: p.isModal(), parentIsHub: p.getParentWindow()?.webContents.getURL().startsWith("http://127.0.0.1"), own: p.getMediaSourceId() };
  });
  assert.equal(info.modal, true);
  assert.equal(info.parentIsHub, true);
  const offered = await pick.evaluate(() => [...document.querySelectorAll("#grid .card, #tabs button")].map((c) => c.dataset.id || c.dataset.kind));
  assert.ok(!offered.includes(info.own), `the picker offers itself: ${info.own} in ${offered}`);
  await pick.click("#cancel");
});

test("a nested frame is refused with no picker, even one the page allowed to record", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder("/capture-frame.html");
  const frame = win.frameLocator("#f");
  await frame.locator("#go").click();
  const inner = win.frames().find((f) => f !== win.mainFrame());
  const r = await until(async () => { const v = await inner.evaluate(() => window.__capture); return v && v !== "asked" ? v : null; });
  assert.deepEqual(r, { ok: false, error: "NotAllowedError" });
  assert.equal(await pickers(), 0);
  assert.match(log(), /(permission|screen) refused: (display-capture )?http:\/\/127\.0\.0\.1/);
});

test("the hub's \"Files\" page and a page that is not the hub's are refused with no picker", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder(); // the hub's page first, then the other origin of the hub: "Files"
  await win.goto(hub.filesUrl + "/capture.html");
  await win.waitForSelector("#h");
  await win.click("#go");
  assert.deepEqual(await answered(win), { ok: false, error: "NotAllowedError" });
  assert.equal(await pickers(), 0);
});

test("a second ask while the picker is open opens no second picker; the first one is still answered", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder();
  await win.click("#go");
  const pick = await picker();
  await pick.waitForSelector("#grid .card");
  await win.click("#go");   // the page asks again at once (Chromium holds or refuses it; either way there is one picker)
  await new Promise((r) => setTimeout(r, 700));
  assert.equal(await pickers(), 1);
  await pick.click("#share");
  assert.ok(await until(async () => (await result(win))?.ok === true), "the first ask is not answered");
});

test("the page reloads while the picker is open: the ask is gone and so is the picker", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder();
  await win.click("#go");
  const pick = await picker();
  await pick.waitForSelector("#grid .card");
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().find((w) => w.webContents.getURL().startsWith("http://127.0.0.1")).webContents.reload());
  assert.ok(await until(async () => (await pickers()) === 0), "the picker stays over a page that left");
  await win.waitForSelector("#h");
});

test("no right of the system: the picker says so and names System Settings, Cancel is a no", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub, { HUB_DESKTOP_SCREEN_ACCESS: "denied" });
  const win = await recorder();
  await win.click("#go");
  const pick = await picker();
  await pick.waitForSelector("#denied:not([hidden])");
  assert.equal(await pick.locator("#grid").isHidden(), true);
  assert.equal(await pick.locator("#share").isDisabled(), true);
  assert.match(await pick.locator("#denied").textContent(), /System Settings/);
  await pick.click("#settings");
  assert.ok(await until(async () => (await app.evaluate(() => globalThis.__opened)).length > 0));
  assert.deepEqual(await app.evaluate(() => globalThis.__opened), ["x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"]);
  await pick.click("#cancel");
  assert.equal((await answered(win))?.ok, false);
});

test("the system's own question: an answer yes shows the screens, an answer no the words about Settings", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub, { HUB_DESKTOP_SCREEN_ACCESS: "not-determined", HUB_DESKTOP_SCREEN_ANSWER: "granted" });
  let win = await recorder();
  await win.click("#go");
  let pick = await picker();
  await pick.waitForSelector("#grid .card");
  await pick.click("#share");
  assert.equal((await answered(win))?.ok, true);
  await app.close();
  hub.close();
  hub = await new FakeHub().start();
  app = await launch(hub, { HUB_DESKTOP_SCREEN_ACCESS: "not-determined", HUB_DESKTOP_SCREEN_ANSWER: "denied" });
  win = await recorder();
  await win.click("#go");
  pick = await picker();
  await pick.waitForSelector("#denied:not([hidden])");
});

test("the picker's page has no way to anything but its own call: no hub's cookies, no network, an id it was not offered is refused", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder();
  await win.click("#go");
  const pick = await picker();
  await pick.waitForSelector("#grid .card");
  assert.deepEqual(await pick.evaluate(() => Object.keys(window.hubApp).sort()), ["cancel", "choose", "fit", "get", "openSettings"]);
  assert.equal(await pick.evaluate(() => typeof require + typeof process + typeof ipcRenderer), "undefinedundefinedundefined");
  assert.equal(await pick.evaluate(() => window.hubApp.choose("screen:99:99")), false);
  assert.equal(await pickers(), 1);
  const net = await pick.evaluate(() => fetch("http://127.0.0.1:1/").then(() => "reached", () => "blocked"));
  assert.equal(net, "blocked");
  await pick.click("#cancel");
});

test("a window of the app that is not the picker cannot call it: the hub's page has no hubApp at all", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await recorder();
  assert.equal(await win.evaluate(() => typeof window.hubApp), "undefined");
});

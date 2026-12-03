// The app's e2e: the real Electron main process against a stand-in hub, driven by Playwright.
// Linux runs it under Xvfb with Chromium's OS sandbox off (--no-sandbox: unprivileged user namespaces are closed there);
// the renderer sandbox of Electron itself is still on and checked. Run: xvfb-run -a node --test e2e/
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { after, afterEach, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";

import { FakeHub, freePort, listen } from "./fakehub.mjs";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const EXE = path.join(ROOT, "node_modules", "electron", "dist",
  process.platform === "darwin" ? "Electron.app/Contents/MacOS/Electron" : "electron");
const OS_SANDBOX_OFF = process.platform === "linux" ? ["--no-sandbox"] : [];

let hub;
let app;

// a home of the stand-in hub's own, and the app's data away from any app this machine really runs (its userData,
// log and single-instance lock: on a Mac HOME alone does not move them)
function env(h, extra = {}) {
  const e = { ...process.env, HOME: h.home, XDG_CONFIG_HOME: path.join(h.home, ".config"),
    HUB_DESKTOP_USER_DATA: path.join(h.home, "app-data"), HUB_DESKTOP_KEEP_WARM: "1", ...extra };
  delete e.ELECTRON_RUN_AS_NODE;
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

const opened = () => app.evaluate(() => globalThis.__opened);

async function hubPage() {
  const win = await app.firstWindow();
  await win.waitForURL((u) => u.href.startsWith(hub.webUrl), { timeout: 20000 });
  await win.waitForSelector("#h");
  return win;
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

before(() => {
  assert.ok(fs.existsSync(EXE), `no Electron at ${EXE}: npm install in desktop/`);
});

afterEach(async () => {
  await app?.close().catch(() => {});
  app = null;
  hub?.close();
});

after(() => {});

test("the window shows the hub's page with no bridge: no Node, no preload, sandboxed, the app's word in the agent", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  const seen = await win.evaluate(() => ({
    require: typeof require, process: typeof process, module: typeof module, hubApp: typeof window.hubApp,
    electron: typeof window.electron, ua: navigator.userAgent,
  }));
  assert.deepEqual({ ...seen, ua: undefined }, { require: "undefined", process: "undefined", module: "undefined",
    hubApp: "undefined", electron: "undefined", ua: undefined });
  assert.match(seen.ua, /\bHubDesktop\/\d/);
  const prefs = await app.evaluate(({ BrowserWindow }) => {
    const p = BrowserWindow.getAllWindows()[0].webContents.getLastWebPreferences();
    return { sandbox: p.sandbox, contextIsolation: p.contextIsolation, nodeIntegration: p.nodeIntegration,
      webviewTag: p.webviewTag, webSecurity: p.webSecurity, preload: p.preload || null };
  });
  assert.deepEqual(prefs, { sandbox: true, contextIsolation: true, nodeIntegration: false, webviewTag: false,
    webSecurity: true, preload: null });
  // every request to the hub carried a nonce, and the hub's answers carried the proof (else nothing would show)
  const toHub = hub.requests.filter((r) => r.path !== "/api/app/hello");
  assert.ok(toHub.length > 0 && toHub.every((r) => /^[0-9a-f]{32}$/.test(r.nonce)), JSON.stringify(toHub));
});

test("leaving the hub: the window stays, the address goes to the browser; odd schemes go nowhere", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  await win.evaluate(() => { location.href = "https://example.test/away"; });
  await until(async () => (await opened()).length === 1);
  assert.deepEqual(await opened(), ["https://example.test/away"]);
  assert.ok(win.url().startsWith(hub.webUrl));
  await win.evaluate(() => { location.href = "file:///etc/passwd"; });
  await new Promise((r) => setTimeout(r, 500));
  assert.ok(win.url().startsWith(hub.webUrl));
  assert.equal((await opened()).length, 1);
});

test("window.open: the hub's Files in a child window like this one, outside to the browser, javascript: nowhere", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  const childP = app.waitForEvent("window");
  await win.evaluate((files) => { window.open(files + "/home/x"); }, hub.filesUrl);
  const child = await childP;
  await child.waitForSelector("#f");
  assert.equal(await child.evaluate(() => typeof require), "undefined");
  const childPrefs = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()
    .map((w) => w.webContents.getLastWebPreferences()).map((p) => [p.sandbox, p.contextIsolation, p.nodeIntegration]));
  assert.ok(childPrefs.every(([s, c, n]) => s === true && c === true && n === false), JSON.stringify(childPrefs));
  await win.evaluate(() => { window.open("https://example.test/out"); window.open("javascript:alert(1)"); });
  await until(async () => (await opened()).length === 1);
  assert.deepEqual(await opened(), ["https://example.test/out"]);
  // javascript: reaches the handler as an empty address, like the sign-in's trampoline: a hidden window of the hub's
  // own origin that closes by itself; nothing new is shown
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().filter((w) => w.isVisible()).length), 2);
});

test("the sign-in trampoline: an empty window whose first address goes to the browser, then it closes", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  await win.evaluate(() => {
    const w = window.open("", "_blank");
    w.opener = null;
    setTimeout(() => { w.location.href = "https://claude.example/oauth?x=1"; }, 300);
  });
  await until(async () => (await opened()).length === 1);
  assert.deepEqual(await opened(), ["https://claude.example/oauth?x=1"]);
  const count = await until(async () => (await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length)) === 1);
  assert.ok(count);
});

test("permissions: notifications yes, location no", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  assert.equal(await win.evaluate(() => Notification.requestPermission()), "granted");
  const geo = await win.evaluate(() => new Promise((r) => navigator.geolocation.getCurrentPosition(() => r("yes"), (e) => r(e.code))));
  assert.equal(geo, 1);   // PERMISSION_DENIED
});

test("another port of 127.0.0.1 gets nothing from the page: the hub's cookies stay with the hub", async () => {
  hub = await new FakeHub().start();
  const got = [];
  const other = await listen((req, res) => { got.push(req.url); res.end("x"); });
  try {
    app = await launch(hub);
    const win = await hubPage();
    const port = other.address().port;
    const r = await win.evaluate(async (p) => {
      const out = [];
      for (const u of [`http://127.0.0.1:${p}/a`, `http://localhost:${p}/b`]) {
        try { await fetch(u, { mode: "no-cors" }); out.push("ok"); } catch { out.push("blocked"); }
      }
      return out;
    }, port);
    assert.deepEqual(r, ["blocked", "blocked"]);
    assert.deepEqual(got, []);
  } finally {
    other.close();
  }
});

test("the app started again proves the hub's versioned files again: its page, not 'another program'", async () => {
  // the hub keeps static/v/<hash>/ a year in a browser's cache; a cached answer carries the proof of an earlier nonce,
  // so every file is asked of the hub each time (seen on a Mac: the second start showed the "another program" screen)
  hub = await new FakeHub().start();
  for (const run of [1, 2]) {
    app = await launch(hub);
    const win = await hubPage();
    await win.evaluate((u) => { location.href = u; }, new URL("/cached.html", hub.webUrl).href);
    await win.waitForFunction(() => document.title === "cached ran", null, { timeout: 10000 });
    assert.ok(win.url().startsWith(hub.webUrl), `run ${run}: ${win.url()}`);
    await app.close();
    app = null;
  }
  assert.equal(hub.requests.filter((r) => r.path === "/static/v/1/cached.js" && r.nonce).length, 2);
});

test("the port taken after hello: an answer without the proof is dropped and the window says so", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  hub.mode = "noproof";
  const r = await win.evaluate(async () => { try { await fetch("/api/x"); return "read"; } catch { return "dropped"; } });
  assert.equal(r, "dropped");
  await win.waitForURL((u) => u.href.startsWith("hubapp://status"), { timeout: 10000 });
  assert.equal(await win.locator("main").getAttribute("data-state"), "foreign");
  // the hub is back: the window opens its page by itself
  hub.mode = "honest";
  await win.waitForURL((u) => u.href.startsWith(hub.webUrl), { timeout: 20000 });
});

test("Files taken by another program while the page is the hub's: its answers do not get through", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  const port = hub.files.address().port;
  hub.files.close();
  hub.files.closeAllConnections();
  const impostor = await listen((req, res) => { res.setHeader("X-Hub-Proof", "0".repeat(64)); res.end("<p id=f>fake</p>"); });
  await new Promise((r) => impostor.close(r));
  const taken = await new Promise((resolve) => {
    const s = impostor;
    s.listen(port, "127.0.0.1", () => resolve(s));
  });
  try {
    const r = await win.evaluate(async (u) => { try { await fetch(u, { mode: "no-cors" }); return "read"; } catch { return "dropped"; } }, hub.filesUrl + "/x");
    assert.equal(r, "dropped");
  } finally {
    taken.close();
  }
});

test("another program on the port from the start: the hub's page is never asked for", async () => {
  hub = await new FakeHub().start();
  hub.mode = "foreign";
  app = await launch(hub);
  const win = await app.firstWindow();
  await win.waitForURL((u) => u.href.startsWith("hubapp://status"), { timeout: 15000 });
  await win.waitForSelector('main[data-state="foreign"]');
  assert.deepEqual(hub.requests.filter((r) => r.path !== "/api/app/hello"), []);
  // the status screen runs no script and reaches nothing
  assert.equal(await win.evaluate(() => typeof require), "undefined");
});

test("a hub older than the app: the status screen sends nothing to the browser, and Try again opens the page once it can", async () => {
  hub = await new FakeHub().start();
  hub.mode = "old";
  app = await launch(hub);
  const win = await app.firstWindow();
  await win.waitForSelector('main[data-state="old"]', { timeout: 15000 });
  assert.deepEqual(await win.locator("a").evaluateAll((as) => as.map((a) => a.getAttribute("href"))), ["hubapp://action/retry"]);
  hub.mode = "honest";   // the hub was updated
  // a real press (the link's navigation is taken by the app, so Playwright's click would wait for it for ever)
  const box = await win.locator('a[href="hubapp://action/retry"]').boundingBox();
  await win.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  await win.waitForURL((u) => u.href.startsWith(hub.webUrl), { timeout: 15000 });
  assert.deepEqual(await opened(), []);
});

test("a program on the page's port relaying the nonce to the real Files gets nowhere", async () => {
  hub = await new FakeHub().start();
  hub.mode = "relay";   // every answer carries the real hub's proof — for the other port
  app = await launch(hub);
  const win = await app.firstWindow();
  await win.waitForSelector('main[data-state="foreign"]', { timeout: 15000 });
  assert.deepEqual(hub.requests.filter((r) => r.path !== "/api/app/hello"), []);
});

test("no hub on this machine: the main hub's window says it is not running, then opens it once it comes", async () => {
  // the main hub's ports by the e2e's own words (never a live hub's 8787, never HUB_WEB_PORT of whoever starts the app)
  const ports = { web: await freePort(), files: await freePort() };
  hub = new FakeHub({ main: true });
  app = await launch(hub, { HUB_DESKTOP_WEB_PORT: String(ports.web), HUB_DESKTOP_FILES_PORT: String(ports.files) });
  const win = await app.firstWindow();
  await win.waitForSelector('main[data-state="down"]', { timeout: 15000 });
  await hub.start(ports);   // installed and up: the window finds it by itself
  await win.waitForURL((u) => u.href.startsWith(hub.webUrl), { timeout: 30000 });
  await win.waitForSelector("#h");
});

test("away from a Mac, closing the last window quits: nothing runs on without a way back", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub, { HUB_DESKTOP_KEEP_WARM: "" });
  await hubPage();
  const gone = new Promise((r) => app.process().once("exit", () => r(true)));
  await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].close());
  assert.equal(await Promise.race([gone, new Promise((r) => setTimeout(() => r(false), 10000))]), process.platform !== "darwin");
});

test("a second start with a link: the same window goes to the session, and `hub open` gets its ack", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  const ack = "0123456789abcdef0123456789abcdef";
  const second = spawn(EXE, [ROOT, ...OS_SANDBOX_OFF, `icons8-hub://open?hub=maps&to=s/alpha/q7&ack=${ack}`],
    { env: env(hub), stdio: "ignore" });
  const code = await new Promise((r) => second.on("exit", r));
  assert.equal(code, 0);
  await win.waitForURL((u) => u.hash === "#/s/alpha/q7", { timeout: 10000 });
  const file = path.join(hub.state, "desktop-open.ack");
  assert.equal(await until(() => fs.existsSync(file) && fs.readFileSync(file, "utf8").trim()), ack);
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  assert.equal(await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().length), 1);
});

test("closing the window hides it; the page stays alive behind it", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  await hubPage();
  const state = await app.evaluate(({ BrowserWindow }) => {
    const w = BrowserWindow.getAllWindows()[0];
    w.close();
    return { destroyed: w.isDestroyed(), visible: w.isVisible(), url: w.webContents.getURL() };
  });
  assert.equal(state.destroyed, false);
  assert.equal(state.visible, false);
  assert.ok(state.url.startsWith(hub.webUrl));
});

test("a download from the hub lands in Downloads under a name that replaces nothing; <webview> is never made", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  const dir = await app.evaluate(({ app: a }) => a.getPath("downloads"));
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, "report.txt"), "mine");
  await win.click("#dl");
  const saved = path.join(dir, "report (2).txt");
  assert.ok(await until(() => fs.existsSync(saved) && fs.readFileSync(saved, "utf8") === "hello"));
  assert.equal(fs.readFileSync(path.join(dir, "report.txt"), "utf8"), "mine");
  const before = await app.evaluate(({ webContents }) => webContents.getAllWebContents().length);
  await win.evaluate((u) => { const w = document.createElement("webview"); w.setAttribute("src", u); document.body.append(w); }, hub.webUrl);
  await new Promise((r) => setTimeout(r, 500));
  assert.equal(await app.evaluate(({ webContents }) => webContents.getAllWebContents().length), before);
});

test("the window's content policy: no inline or foreign script; the report stays in the app and names the source", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  await win.evaluate(() => { location.href = "/csp-probe.html"; });
  await win.waitForURL((u) => u.pathname === "/csp-probe.html");
  await win.waitForSelector("#h");
  const log = path.join(hub.home, "app-data", "logs", "main.log");
  const seen = await until(() => {
    const text = fs.existsSync(log) ? fs.readFileSync(log, "utf8") : "";
    return /blocked in maps's window: script-src-elem https:\/\/cdn\.example\.test/.test(text) && /blocked in maps's window: script-src-elem inline/.test(text) && text;
  }, 10000);
  assert.ok(seen, "no report in the app's log");
  assert.equal(await win.title(), "probe");
  assert.deepEqual(hub.requests.filter((r) => r.path === "/api/app/csp"), []);
  // the policy is the app's: the hub sends none, the page's own answer carries it in the window only
  assert.equal(hub.requests.some((r) => r.path === "/csp-probe.html"), true);
});

test("a hub whose page names no hashes (older): the policy only reports, the page is not left blank", async () => {
  hub = await new FakeHub().start();
  app = await launch(hub);
  const win = await hubPage();
  await win.evaluate(() => { location.href = "/csp-probe.html?old"; });
  await win.waitForURL((u) => u.pathname === "/csp-probe.html");
  await win.waitForFunction(() => document.title === "inline ran");
  const log = path.join(hub.home, "app-data", "logs", "main.log");
  assert.ok(await until(() => fs.existsSync(log) && /blocked in maps's window: script-src-elem inline/.test(fs.readFileSync(log, "utf8"))));
});

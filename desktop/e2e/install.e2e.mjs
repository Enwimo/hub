// The first run and the hub's service (spec §6, §8): the install screen running the line's own install.sh against a
// stand-in delivery server (installstand.py), the repair of a main hub with no service, a hub that does not start, the
// link of the app with the service (<state>/desktop.json) and "Server → Remove the hub…". The real Electron with the Mac's
// file (HUB_DESKTOP_PLATFORM=darwin) on a temporary HOME; nothing reaches a live hub.
// Run: xvfb-run -a node --test --test-concurrency=1 e2e/install.e2e.mjs
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { after, afterEach, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";

import { FakeHub, freePort } from "./fakehub.mjs";

const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
// HUB_DESKTOP_E2E_EXE: the program of a built app (its e2e build, tests/test_package_desktop.py) — the same screens from
// its app.asar and its own install/install.sh; else Electron of node_modules runs this checkout
const PACKAGED = process.env.HUB_DESKTOP_E2E_EXE || "";
// a test that steers the app by a knob only a checkout takes (a built app never reads them; a Linux build is no .app):
// skipped on a built one, with the knob named
const checkoutOnly = (knob) => (PACKAGED ? `a checkout's knob, a built app ignores it: ${knob}` : false);
const EXE = PACKAGED || path.join(ROOT, "node_modules", "electron", "dist",
  process.platform === "darwin" ? "Electron.app/Contents/MacOS/Electron" : "electron");
const OS_SANDBOX_OFF = process.platform === "linux" ? ["--no-sandbox"] : [];
const DELIVER = path.join(ROOT, "..", "deliver", "server.py");
const SHOTS = process.env.HUB_DESKTOP_SHOTS || "";   // a folder for the screen's pictures (the report of the slice)

let hub;
let app;
let stand = null;   // {url, key, proc}

function env(h, extra = {}) {
  const e = { ...process.env, HOME: h.home, XDG_CONFIG_HOME: path.join(h.home, ".config"),
    HUB_DESKTOP_USER_DATA: path.join(h.home, "app-data"), HUB_DESKTOP_PLATFORM: "darwin", HUB_DESKTOP_E2E: "1",
    HUB_DESKTOP_QUIT_NOTICE: "0", HUB_DELIVER_URL: stand?.url, HUB_DELIVER_KEY: stand?.key,
    STUB_OUT: path.join(h.home, "stub.jsonl"), STUB_TOKEN: h.token, ...extra };
  // TMPDIR stays the run's: Chromium's singleton socket lives under it, and a deeper folder passes the socket path limit
  delete e.ELECTRON_RUN_AS_NODE;
  for (const k of Object.keys(e)) if (/^HUB_(STATE_DIR|CONFIG_DIR|SESSION|INSTALL)$/.test(k)) delete e[k];   // never a live hub's
  for (const k of Object.keys(e)) if (e[k] === undefined) delete e[k];
  return e;
}

async function launch(h, extra) {
  return electron.launch({ executablePath: EXE, args: [...(PACKAGED ? [] : [ROOT]), ...OS_SANDBOX_OFF],
    env: env(h, extra), timeout: 30000 });
}

async function until(fn, ms = 15000) {
  const end = Date.now() + ms;
  for (;;) {
    const v = await fn();
    if (v) return v;
    if (Date.now() > end) return v;
    await new Promise((r) => setTimeout(r, 100));
  }
}

// the window whose address starts so, once there is one
async function windowAt(prefix, ms = 30000) {
  const win = await until(async () => app.windows().find((w) => { try { return w.url().startsWith(prefix); } catch { return false; } }), ms);
  assert.ok(win, `no window at ${prefix}: ${app.windows().map((w) => w.url())}`);
  return win;
}

async function shot(win, name) {
  if (!SHOTS) return;
  fs.mkdirSync(SHOTS, { recursive: true });
  await win.screenshot({ path: path.join(SHOTS, `${name}.png`) });
}

// the main hub of this machine where the app looks for it: ports by the e2e's HUB_DESKTOP_WEB_PORT/HUB_DESKTOP_FILES_PORT,
// never a live 8787
async function mainHub() {
  const h = new FakeHub({ main: true });
  h.ports = { web: await freePort(), files: await freePort() };
  return h;
}

const ports = (h) => ({ HUB_DESKTOP_WEB_PORT: String(h.ports.web), HUB_DESKTOP_FILES_PORT: String(h.ports.files) });

function runs(h) {
  try {
    return fs.readFileSync(path.join(h.home, "stub.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l));
  } catch {
    return [];
  }
}

before(async () => {
  assert.ok(fs.existsSync(EXE), `no Electron at ${EXE}: npm install in desktop/`);
  if (!fs.existsSync(DELIVER)) return;   // the open tree carries no delivery server: the install's tests skip
  const proc = spawn("python3", ["-I", path.join(ROOT, "e2e", "installstand.py")], { stdio: ["pipe", "pipe", "inherit"] });
  const line = await new Promise((resolve, reject) => {
    readline.createInterface({ input: proc.stdout }).once("line", resolve);
    proc.once("exit", (code) => reject(new Error(`installstand.py exited ${code}`)));
  });
  stand = { ...JSON.parse(line), proc };
});

after(() => {
  stand?.proc.stdin.end();
});

afterEach(async () => {
  await app?.close().catch(() => {});
  app = null;
  hub?.close();
});

// decided when the tests are named, before the stand starts: the tree has the delivery server or it has not
const needsStand = () => (fs.existsSync(DELIVER) ? false : "no deliver/server.py in this tree");

test("no hub on the machine: the install screen runs the line's script, shows its steps, then the hub's page", { skip: needsStand() }, async () => {
  hub = await mainHub();
  await hub.start(hub.ports, { bare: true });   // its ports answer; its folder and token come with the install
  const hold = path.join(hub.home, "hold");
  fs.writeFileSync(hold, "");
  app = await launch(hub, { ...ports(hub), STUB_HOLD: hold });
  const screen = await windowAt("hubapp://setup/");
  await screen.waitForSelector('li[data-step="code"].now', { timeout: 30000 });
  const seen = await screen.evaluate(() => ({
    steps: [...document.querySelectorAll("li")].map((li) => [li.dataset.step, li.className]),
    title: document.getElementById("title").textContent,
    bar: Number(document.getElementById("bar").getAttribute("aria-valuenow")),
    retry: document.getElementById("error").hidden,
    prefs: typeof window.require,
  }));
  assert.deepEqual(seen.steps, [["check", "done"], ["env", "done"], ["git", "done"], ["code", "now"], ["service", "wait"],
    ["start", "wait"], ["claude", "wait"], ["chrome", "wait"]]);
  assert.equal(seen.title, "Setting up the hub");
  assert.ok(seen.bar >= 20 && seen.bar < 40, String(seen.bar));   // the hub's own downloads are most of what is left
  assert.equal(seen.retry, true);   // nothing to press while it runs
  assert.equal(seen.prefs, "undefined");
  const size = await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows().find((w) => w.webContents.getURL().startsWith("hubapp://setup"))?.getContentSize());
  const height = await screen.evaluate(() => Math.ceil(document.querySelector("main").getBoundingClientRect().height));
  assert.ok(Math.abs(size[1] - height) <= 2, `the window ${size} for ${height} of words`);   // as tall as what it says
  await shot(screen, "setup-light");
  await screen.emulateMedia({ colorScheme: "dark" });
  await shot(screen, "setup-dark");
  await screen.emulateMedia({ colorScheme: "light" });
  fs.unlinkSync(hold);
  const page = await windowAt(hub.webUrl);
  await page.waitForSelector("#h");
  assert.ok(await until(async () => !app.windows().some((w) => w.url().startsWith("hubapp://setup"))), "the install screen stays");
  const [run] = runs(hub);
  assert.ok(run.argv.includes("--no-open") && run.argv.includes("--yes"), run.argv.join(" "));
  assert.ok(!run.seed, run.seed);   // an app with no copy of its release: the delivery server's (install.sh passes "")
  // a checkout names its own folder, a built app its own: no bundle (not a Mac), nothing linked
  assert.equal(run.app, PACKAGED ? path.dirname(PACKAGED) : ROOT);
  assert.equal(fs.existsSync(path.join(hub.state, "desktop.json")), false);
});

test("the self-contained app installs a new hub from its own copy, with no delivery server at all", { skip: checkoutOnly("HUB_DESKTOP_SEED") || needsStand() }, async () => {
  hub = await mainHub();
  await hub.start(hub.ports, { bare: true });
  // the build of this machine as install.sh picks it (uname): its seed, as Resources/seed of an app built for it
  const build = `${process.platform === "darwin" ? "mac" : "linux"}-${process.arch === "arm64" ? "arm64" : "x64"}`;
  const seed = path.join(stand.seeds, build);
  app = await launch(hub, { ...ports(hub), HUB_DESKTOP_SEED: seed, HUB_DELIVER_URL: "http://127.0.0.1:1" });
  const page = await windowAt(hub.webUrl);
  await page.waitForSelector("#h");
  const [run] = runs(hub);
  assert.equal(run.seed, seed);   // the environment only: Claude Code and Chrome the hub downloads from their makers
  assert.ok(fs.existsSync(path.join(seed, `agents-hub-v9.9.9-${build}.tar.gz`)), "the app's copy is gone");
});

test("after the first start: Claude Code and Chrome download on the same screen, each with its bytes, the speed and the time left", { skip: needsStand() }, async () => {
  hub = await mainHub();
  await hub.start(hub.ports, { bare: true });
  const hold = path.join(hub.home, "fetch-hold");
  fs.writeFileSync(hold, "");
  app = await launch(hub, { ...ports(hub), STUB_FETCH_HOLD: hold });
  const screen = await windowAt("hubapp://setup/");
  await screen.waitForSelector('li[data-step="claude"].now .detail:text("100 of 400 MB")', { timeout: 30000 });
  const seen = await screen.evaluate(() => ({
    steps: [...document.querySelectorAll("li")].map((li) => [li.dataset.step, li.className, li.querySelector(".name").textContent,
      li.querySelector(".detail").textContent]),
    left: document.getElementById("left").textContent, speed: document.getElementById("speed").textContent,
    bar: Number(document.getElementById("bar").getAttribute("aria-valuenow")),
    note: document.getElementById("note").textContent,
  }));
  assert.deepEqual(seen.steps.slice(2, 3), [["git", "done", "Downloading git from GitHub", "done"]]);
  assert.deepEqual(seen.steps.slice(5), [["start", "done", "The hub's first start", "done"],
    ["claude", "now", "Downloading Claude Code from Anthropic", "100 of 400 MB"],
    ["chrome", "now", "Downloading Chrome for the agents from Google", "50 of 200 MB"]]);
  assert.match(seen.left, /^(About \d+ min left|Less than a minute left)$/);
  assert.match(seen.speed, /^\d+\.\d MB\/s$/);
  assert.ok(seen.bar >= 60 && seen.bar < 75, String(seen.bar));
  assert.equal(seen.note, "Then the hub's page opens, and you sign in to Claude or Codex.");
  await shot(screen, "setup-downloads-light");
  await screen.emulateMedia({ colorScheme: "dark" });
  await shot(screen, "setup-downloads-dark");
  await screen.emulateMedia({ colorScheme: "light" });
  fs.unlinkSync(hold);
  const page = await windowAt(hub.webUrl);   // both came: the hub's page takes the screen's place
  await page.waitForSelector("#h");
});

test("no network for the downloads: the hub is installed, the words say so, Try again downloads them", { skip: needsStand() }, async () => {
  hub = await mainHub();
  await hub.start(hub.ports, { bare: true });
  const once = path.join(hub.home, "offline-once");
  fs.writeFileSync(once, "");
  app = await launch(hub, { ...ports(hub), STUB_OFFLINE_ONCE: once });
  const screen = await windowAt("hubapp://setup/");
  await screen.waitForSelector("#error:not([hidden])", { timeout: 30000 });
  const seen = await screen.evaluate(() => ({
    title: document.getElementById("title").textContent, words: document.getElementById("words").textContent,
    steps: [...document.querySelectorAll("li")].map((li) => [li.dataset.step, li.className]),
    action: document.getElementById("retry").textContent,
    open: document.getElementById("open").hidden ? null : document.getElementById("open").textContent,
  }));
  assert.equal(seen.title, "No network");
  assert.equal(seen.open, "Open the hub");   // the hub is installed: it opens all the same
  assert.equal(seen.words, "Claude Code, Chrome did not download: there is no network.");
  assert.deepEqual(seen.steps, [["check", "done"], ["env", "done"], ["git", "done"], ["code", "done"], ["service", "done"],
    ["start", "done"], ["claude", "fail"], ["chrome", "fail"]]);
  assert.equal(seen.action, "Try again");
  await shot(screen, "setup-offline");
  await screen.click("#retry");
  const page = await windowAt(hub.webUrl);
  await page.waitForSelector("#h");
  assert.equal(runs(hub).length, 2);
});

test("no network for git, before anything of the hub: the app's own words, Try again, nothing to open", { skip: needsStand() }, async () => {
  hub = await mainHub();
  await hub.start(hub.ports, { bare: true });
  const once = path.join(hub.home, "git-offline-once");
  fs.writeFileSync(once, "");
  app = await launch(hub, { ...ports(hub), STUB_GIT_OFFLINE_ONCE: once });
  const screen = await windowAt("hubapp://setup/");
  await screen.waitForSelector("#error:not([hidden])", { timeout: 30000 });
  const seen = await screen.evaluate(() => ({
    title: document.getElementById("title").textContent, words: document.getElementById("words").textContent,
    git: document.querySelector('li[data-step="git"]').className, open: document.getElementById("open").hidden,
  }));
  assert.deepEqual(seen, { title: "No network", git: "fail", open: true,
    words: "git did not download: there is no network. Nothing of the hub is installed yet; press \"Try again\" once the network is back." });
  await shot(screen, "setup-git-offline");
  await screen.click("#retry");
  const page = await windowAt(hub.webUrl);
  await page.waitForSelector("#h");
  assert.equal(runs(hub).length, 2);
});

test("no network for the downloads: Open the hub takes its window without installing again", { skip: needsStand() }, async () => {
  hub = await mainHub();
  await hub.start(hub.ports, { bare: true });
  const once = path.join(hub.home, "offline-once");
  fs.writeFileSync(once, "");
  app = await launch(hub, { ...ports(hub), STUB_OFFLINE_ONCE: once });
  const screen = await windowAt("hubapp://setup/");
  await screen.waitForSelector("#open:not([hidden])", { timeout: 30000 });
  await screen.click("#open");
  const page = await windowAt(hub.webUrl);
  await page.waitForSelector("#h");
  assert.ok(await until(async () => !app.windows().some((w) => w.url().startsWith("hubapp://setup"))), "the install screen stays");
  assert.equal(runs(hub).length, 1);   // the hub's page goes on with the downloads; nothing ran again
});

test("a check build made for its own instance installs that instance on the same screen, never a main hub", { skip: checkoutOnly("HUB_DESKTOP_ONLY") || needsStand() }, async () => {
  hub = new FakeHub();   // the instance "maps": its ports answer, its folder, token and registry file come with the install
  hub.ports = { web: await freePort(), files: await freePort() };
  await hub.start(hub.ports, { bare: true });
  const main = await mainHub();   // a main hub's ports the check build must never ask
  await main.start(main.ports, { bare: true });
  app = await launch(hub, { ...ports(main), HUB_DESKTOP_ONLY: "maps", STUB_PORTS: `${hub.ports.web},${hub.ports.files}` });
  await windowAt("hubapp://setup/");
  const page = await windowAt(hub.webUrl);
  await page.waitForSelector("#h");
  const [run, ...more] = runs(hub);
  assert.equal(more.length, 0);
  assert.equal(run.argv[run.argv.indexOf("--instance") + 1], "maps", run.argv.join(" "));
  assert.equal(fs.existsSync(path.join(hub.home, ".hub-core")), false);   // no main hub was put in place
  assert.deepEqual(main.requests, []);
  main.close();
});

test("the install stops: its words, its log, and Try again runs it once more", { skip: needsStand() }, async () => {
  hub = await mainHub();
  await hub.start(hub.ports, { bare: true });
  fs.writeFileSync(path.join(hub.home, "fail-once"), "");
  app = await launch(hub, { ...ports(hub), STUB_FAIL_ONCE: path.join(hub.home, "fail-once") });
  const screen = await windowAt("hubapp://setup/");
  await screen.waitForSelector("#error:not([hidden])", { timeout: 30000 });
  const seen = await screen.evaluate(() => ({
    title: document.getElementById("title").textContent, words: document.getElementById("words").textContent,
    log: !document.getElementById("log").hidden, failed: document.querySelector("li.fail")?.dataset.step,
    action: document.getElementById("retry").textContent,
  }));
  assert.deepEqual(seen, { title: "The install stopped", words: "the stand's setup said no", log: true, failed: "code", action: "Try again" });
  assert.equal(await screen.isHidden("#open"), true);   // no hub to open: the install itself stopped
  await shot(screen, "setup-failed");
  await screen.click("#retry");
  const page = await windowAt(hub.webUrl);
  await page.waitForSelector("#h");
  assert.equal(runs(hub).length, 2);
});

test("a main hub's folder with no service: Repair runs the same install for that folder, then its page", { skip: needsStand() }, async () => {
  hub = await mainHub();
  fs.mkdirSync(hub.state, { recursive: true });   // the data stayed, the service went
  fs.writeFileSync(path.join(hub.state, "journal.jsonl"), "");   // a hub's data: its journal (a bare folder is no hub)
  app = await launch(hub, ports(hub));
  const win = await app.firstWindow();
  await win.waitForSelector('main[data-state="missing"]', { timeout: 20000 });
  assert.equal(await win.locator('a[href="hubapp://action/repair"]').count(), 1);
  await shot(win, "status-missing");
  // the press: a navigation the app holds back (Playwright's click would wait for it to finish) that opens another window
  await win.evaluate(() => document.querySelector('a[href="hubapp://action/repair"]').click());
  const screen = await windowAt("hubapp://setup/");
  assert.equal(await screen.textContent("#title").catch(() => ""), "Repairing the hub");
  await until(async () => runs(hub).length === 1, 30000);
  await hub.start(hub.ports, { bare: true });   // the service it put back brings the hub up
  await win.waitForURL((u) => u.href.startsWith(hub.webUrl), { timeout: 30000 });
  await win.waitForSelector("#h");
  assert.equal(runs(hub)[0].state, null);   // the default folder: no HUB_STATE_DIR of anyone's
});

test("a hub whose service does not bring it up: after the wait, its log and Start the hub (`hub on`)", { skip: checkoutOnly("HUB_DESKTOP_STUCK_MS") }, async () => {
  hub = await new FakeHub().start();   // the registry's "maps"
  hub.close();                          // and nobody answers on its ports
  const bin = path.join(hub.home, ".local", "bin");
  fs.mkdirSync(bin, { recursive: true });
  fs.writeFileSync(path.join(bin, "hub-maps"), `#!/bin/sh\nprintf '%s\\n' "$*" >> "${path.join(hub.home, "hub-maps.calls")}"\n`, { mode: 0o755 });
  app = await launch(hub, { HUB_DESKTOP_STUCK_MS: "1500" });
  const win = await app.firstWindow();
  await win.waitForSelector('main[data-state="stuck"]', { timeout: 20000 });
  await shot(win, "status-stuck");
  await win.click('a[href="hubapp://action/start"]');
  assert.ok(await until(() => fs.existsSync(path.join(hub.home, "hub-maps.calls"))));
  assert.equal(fs.readFileSync(path.join(hub.home, "hub-maps.calls"), "utf8"), "on\n");
});

function fakeBundle(home, id = "com.icons8.hub.desktop") {
  const bundle = path.join(home, "Applications", "Hub.app");
  fs.mkdirSync(path.join(bundle, "Contents"), { recursive: true });
  fs.writeFileSync(path.join(bundle, "Contents", "Info.plist"),
    `<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleIdentifier</key><string>${id}</string></dict></plist>`);
  return bundle;
}

test("a hub that proves itself is linked to the app: desktop.json once, and the service's file through --associate", { skip: checkoutOnly("HUB_DESKTOP_APP_PATH") }, async () => {
  hub = await new FakeHub().start();
  const bundle = fakeBundle(hub.home);
  app = await launch(hub, { HUB_DESKTOP_APP_PATH: bundle });
  const win = await app.firstWindow();
  await win.waitForURL((u) => u.href.startsWith(hub.webUrl), { timeout: 20000 });
  const file = path.join(hub.state, "desktop.json");
  assert.ok(await until(() => fs.existsSync(file)));
  assert.deepEqual(JSON.parse(fs.readFileSync(file, "utf8")), { bundle_id: "com.icons8.hub.desktop", path: bundle });
  assert.equal(fs.statSync(file).mode & 0o777, 0o600);
  const logFile = path.join(hub.home, "app-data", "logs", "main.log");
  // install.sh --associate of a second hub (here, away from a Mac, it has nothing to do and says so)
  assert.ok(await until(() => fs.existsSync(logFile) && /associate maps: 0 /.test(fs.readFileSync(logFile, "utf8"))), "no --associate");
  assert.deepEqual(runs(hub), []);   // nothing installed
});

test("Remove the hub…: the sheets, `hub uninstall --yes`, the app lets go of it; other hubs stay", { skip: checkoutOnly("HUB_DESKTOP_APP_PATH") }, async () => {
  hub = await new FakeHub().start();
  const other = await new FakeHub().start();   // a second hub of the same machine: "notes" in this home's registry
  fs.writeFileSync(path.join(hub.home, ".config", "agents-hub", "hubs", "notes.json"), JSON.stringify({
    name: "notes", title: "Notes", state: other.state, ports: { web: other.web.address().port, files: other.files.address().port } }));
  const bin = path.join(hub.home, ".local", "bin");
  fs.mkdirSync(bin, { recursive: true });
  const calls = path.join(hub.home, "calls");
  fs.writeFileSync(path.join(bin, "hub-maps"), `#!/bin/sh\nprintf '%s\\n' "$*" >> "${calls}"\nrm -f "${path.join(hub.home, ".config", "agents-hub", "hubs", "maps.json")}"\n`, { mode: 0o755 });
  const bundle = fakeBundle(hub.home);
  app = await launch(hub, { HUB_DESKTOP_APP_PATH: bundle });
  await windowAt(hub.webUrl);
  assert.ok(await until(() => fs.existsSync(path.join(hub.state, "desktop.json"))));
  await app.evaluate(({ dialog }) => {
    globalThis.__sheets = [];
    const answers = [{ response: 1, checkboxChecked: false }, { response: 0, checkboxChecked: false }];
    dialog.showMessageBox = async (...a) => { globalThis.__sheets.push(a.at(-1)); return answers.shift() || { response: 1 }; };
  });
  assert.equal(await app.evaluate(() => globalThis.__hubDesktop.removeHub("maps")), "cancelled");   // Cancel: nothing runs
  assert.equal(fs.existsSync(calls), false);
  assert.equal(await app.evaluate(() => globalThis.__hubDesktop.removeHub("maps")), "removed");
  assert.equal(fs.readFileSync(calls, "utf8"), "uninstall --yes\n");
  const sheets = await app.evaluate(() => globalThis.__sheets);
  assert.equal(sheets.length, 2);   // no "and the app too?": another hub is left
  assert.equal(sheets[0].checkboxLabel, "And all of the hub's data");
  assert.match(sheets[0].detail, new RegExp(hub.state.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
  assert.equal(fs.existsSync(path.join(hub.state, "desktop.json")), false);
  assert.deepEqual(await app.evaluate(() => globalThis.__hubDesktop.ctx.hubs().map((h) => h.name)), ["notes"]);
  assert.ok(await until(() => app.windows().every((w) => !w.url().startsWith(hub.webUrl))), "a window of the removed hub stays");
  assert.ok(app.windows().some((w) => w.url().startsWith(other.webUrl)), "the other hub's window went too");
  other.close();
});

test("Remove the main hub, its data kept: it does not come back as a repair; installing again in the same run works", { skip: needsStand() }, async () => {
  hub = await mainHub();
  await hub.start(hub.ports);   // ~/.hub-core with its token, the page on the main hub's ports
  const bin = path.join(hub.home, ".local", "bin");
  fs.mkdirSync(bin, { recursive: true });
  const calls = path.join(hub.home, "calls");
  // `hub uninstall` without --purge: the service and the command go, the state folder stays
  fs.writeFileSync(path.join(bin, "hub"), `#!/bin/sh\nprintf '%s\\n' "$*" >> "${calls}"\n`, { mode: 0o755 });
  app = await launch(hub, ports(hub));
  await windowAt(hub.webUrl);
  await app.evaluate(({ dialog }) => {
    const answers = [{ response: 0, checkboxChecked: false }, { response: 1 }];   // remove; keep the app
    dialog.showMessageBox = async () => answers.shift() || { response: 1 };
  });
  assert.equal(await app.evaluate(() => globalThis.__hubDesktop.removeHub()), "removed");
  assert.equal(fs.readFileSync(calls, "utf8"), "uninstall --yes\n");
  assert.ok(fs.existsSync(hub.state));
  assert.ok(await until(() => app.windows().every((w) => !w.url().startsWith(hub.webUrl))));
  // a click on the Dock: no "service not installed — Repair" for the hub just removed, the screen with no hub instead
  await app.evaluate(() => globalThis.__hubDesktop.ctx.showAll());
  const screen = await windowAt("hubapp://setup/");
  await screen.waitForSelector("#retry:not([hidden])");
  assert.equal(await screen.textContent("#title"), "There is no hub on this computer");
  assert.equal(await screen.textContent("#retry"), "Install the hub");
  assert.equal(runs(hub).length, 0);   // nothing installs by itself
  await screen.click("#retry");
  const page = await windowAt(hub.webUrl);   // the same name's window again, in the same run
  await page.waitForSelector("#h");
  assert.equal(runs(hub).length, 1);
});

test("Remove the last hub with its data: the second sheet, `--purge`, then the app offers the Trash and quits", { skip: checkoutOnly("HUB_DESKTOP_APP_PATH") }, async () => {
  hub = await new FakeHub().start();
  const bin = path.join(hub.home, ".local", "bin");
  fs.mkdirSync(bin, { recursive: true });
  const calls = path.join(hub.home, "calls");
  fs.writeFileSync(path.join(bin, "hub-maps"), `#!/bin/sh\nprintf '%s\\n' "$*" >> "${calls}"\nrm -rf "${hub.state}" "${path.join(hub.home, ".config", "agents-hub", "hubs", "maps.json")}"\n`, { mode: 0o755 });
  const bundle = fakeBundle(hub.home);
  app = await launch(hub, { HUB_DESKTOP_APP_PATH: bundle });
  await windowAt(hub.webUrl);
  const record = path.join(hub.home, "sheets.jsonl");
  await app.evaluate(({ dialog, shell }, file) => {
    const fsys = process.getBuiltinModule("node:fs");
    const answers = [{ response: 0, checkboxChecked: true }, { response: 0 }, { response: 0 }];
    dialog.showMessageBox = async (...a) => {
      fsys.appendFileSync(file, JSON.stringify({ sheet: a.at(-1).message }) + "\n");
      return answers.shift() || { response: 1 };
    };
    shell.trashItem = async (p) => { fsys.appendFileSync(file, JSON.stringify({ trash: p }) + "\n"); };
  }, record);
  const exited = new Promise((r) => app.process().once("exit", r));
  app.evaluate(() => globalThis.__hubDesktop.removeHub()).catch(() => {});   // the app quits before it answers
  await exited;
  app = null;   // it quit by itself
  assert.equal(fs.readFileSync(calls, "utf8"), "uninstall --purge --yes\n");
  const seen = fs.readFileSync(record, "utf8").trim().split("\n").map((l) => JSON.parse(l));
  assert.deepEqual(seen.filter((s) => s.sheet).map((s) => s.sheet),
    ["Remove the hub Maps from this Mac?", "Delete all of the hub's data?", "Remove the app too?"]);
  assert.deepEqual(seen.filter((s) => s.trash).map((s) => s.trash), [path.join(hub.home, "app-data"), bundle]);
});

import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import * as platforms from "../src/platform/index.mjs";
import * as policy from "../src/policy.mjs";
import * as ui from "../src/ui.mjs";

const UI = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "src", "ui");
const tr = (k) => `[${k}]`;

test("only the screen's own contents, its top frame and its own host may call the main process", () => {
  const ok = { url: "hubapp://settings/", isMainFrame: true, mine: true };
  assert.equal(ui.senderOk(ok, "settings"), true);
  assert.equal(ui.senderOk({ ...ok, url: "hubapp://settings/#x" }, "settings"), true);
  assert.equal(ui.senderOk({ ...ok, mine: false }, "settings"), false);                   // not the contents the app made
  assert.equal(ui.senderOk({ ...ok, isMainFrame: false }, "settings"), false);            // a subframe
  assert.equal(ui.senderOk(ok, "find"), false);                                           // the other screen's host
  assert.equal(ui.senderOk({ ...ok, url: "hubapp://find/" }, "settings"), false);
  for (const url of ["http://127.0.0.1:8787/", "https://settings/", "hubapp://settings.evil/", "hubapp://u@settings/", "hubapp://u:p@settings/",
    "file:///settings", "about:blank", "", "null", undefined, null, 5, {}]) {
    assert.equal(ui.senderOk({ ...ok, url }, "settings"), false, String(url));
  }
  assert.equal(ui.senderOk(null, "settings"), false);
});

test("route: the screens' pages and the files they are made of, nothing else", () => {
  const pages = { settings: () => "<s>", find: () => "<f>" };
  assert.deepEqual(ui.route("hubapp://settings/", pages), { kind: "html", html: "<s>" });
  assert.deepEqual(ui.route("hubapp://find", pages), { kind: "html", html: "<f>" });
  assert.deepEqual(ui.route("hubapp://settings/settings.js", pages), { kind: "js", file: "settings.js" });
  assert.deepEqual(ui.route("hubapp://settings/settings.css?x=1", pages), { kind: "css", file: "settings.css" });
  assert.deepEqual(ui.route("hubapp://find/find.js", pages), { kind: "js", file: "find.js" });
  for (const bad of [
    "hubapp://settings/find.js", "hubapp://find/settings.js", "hubapp://settings/../preload-settings.cjs", "hubapp://settings/%2e%2e/x",
    "hubapp://settings/preload-settings.cjs", "hubapp://settings//settings.js", "hubapp://status/", "hubapp://action/retry",
    "https://settings/", "hubapp://settings/settings.js/", "x", "",
  ]) assert.equal(ui.route(bad, pages), null, bad);
  assert.equal(ui.route("hubapp://settings/", {}), null);
  // every file the table names is there, and nothing but those is served
  for (const files of Object.values(ui.FILES)) for (const [, [kind, file]] of Object.entries(files)) {
    const core = Object.hasOwn(ui.CORE_FILES, file) ? path.join(UI, "..", "..", "..", ui.CORE_FILES[file]) : null;
    assert.ok(fs.existsSync(path.join(UI, file)) || (core && fs.existsSync(core)), file);
    assert.ok(kind in ui.TYPES);
  }
});

test("the pages run no inline script and load nothing from outside; the policy allows only their own files", () => {
  for (const html of [ui.settingsPage(tr, "en"), ui.findPage(tr, "en")]) {
    assert.ok(!/<script(?![^>]*\bsrc=)/i.test(html), "an inline script");
    assert.ok(!/\son[a-z]+\s*=/i.test(html), "an inline handler");
    assert.ok(!/style\s*=/i.test(html), "an inline style");
    assert.ok(!/https?:\/\//.test(html), "an address");
    assert.ok(!/<(iframe|object|embed|form)\b/i.test(html));
    for (const m of html.matchAll(/(?:src|href)="([^"]+)"/g)) assert.match(m[1], /^(settings|find)\.(js|css)$/, m[1]);
  }
  assert.match(ui.CSP, /default-src 'none'/);
  assert.match(ui.CSP, /script-src 'self'/);
  assert.doesNotMatch(ui.CSP, /unsafe/);
  assert.match(ui.CSP, /connect-src 'none'/);
  assert.match(ui.CSP, /frame-ancestors 'none'/);
});

test("the settings page has the three settings and the find page its controls, texts through tr", () => {
  const s = ui.settingsPage(tr, "ru");
  for (const id of ['id="sc"', 'id="sc-clear"', 'id="sc-msg"', 'id="login"', 'id="warm"', 'id="note"', 'id="ver"']) assert.ok(s.includes(id), id);
  for (const key of ["shortcut", "shortcut_hint", "recording", "clear", "busy", "invalid", "login", "login_hint", "warm", "warm_hint", "login_dev", "title", "shortcut_off"]) {
    assert.ok(s.includes(`[app.settings.${key}]`), key);
  }
  assert.match(s, /<html lang="ru" dir="ltr">/);
  assert.match(ui.settingsPage(tr, "ar"), /dir="rtl"/);
  const f = ui.findPage(tr, "en");
  for (const id of ['id="q"', 'id="count"', 'id="prev"', 'id="next"', 'id="done"']) assert.ok(f.includes(id), id);
  // a text with markup in it stays text
  assert.ok(ui.settingsPage((k) => '<img src=x onerror="1">&"', "en").includes("&lt;img src=x onerror=&quot;1&quot;&gt;&amp;&quot;"));
});

test("the screens' scripts use only the bridge's own names and nothing of Node", () => {
  const preload = fs.readFileSync(path.join(UI, "preload-settings.cjs"), "utf8") + fs.readFileSync(path.join(UI, "preload-find.cjs"), "utf8");
  // each preload exposes one object with a few calls, and every call is one channel of the main process
  assert.deepEqual([...preload.matchAll(/ipcRenderer\.(invoke|on|send|sendSync|postMessage)\("([^"]+)"/g)].map((m) => `${m[1]} ${m[2]}`).sort(), [
    "invoke app:find:close", "invoke app:find:query", "invoke app:settings:fit", "invoke app:settings:get", "invoke app:settings:recording", "invoke app:settings:option", "invoke app:settings:shortcut",
    "on app:find:focus", "on app:find:result",
  ].sort());
  assert.equal([...preload.matchAll(/exposeInMainWorld\("(\w+)"/g)].map((m) => m[1]).join(), "hubApp,hubApp");
  assert.ok(!/require\((?!"electron")/.test(preload));
  assert.ok(!/ipcRenderer(?!\.(?:invoke|on)\()/.test(preload.replace(/const \{[^}]*\} = require\("electron"\)/g, "")), "ipcRenderer handed out whole");
  for (const f of ["settings.js", "find.js"]) {
    const code = fs.readFileSync(path.join(UI, f), "utf8").replace(/^\s*\/\/.*$/gm, "");
    assert.ok(!/\b(require|process|eval|Function|innerHTML|outerHTML|document\.write|insertAdjacentHTML)\b/.test(code), f);
  }
});

test("platform files: the Mac's own, the others empty; the Mac's file is asked for on another OS only by the e2e of an unpacked app", () => {
  assert.equal(platforms.choose("darwin", {}, true), "darwin");
  assert.equal(platforms.choose("win32", {}, true), "win32");
  assert.equal(platforms.choose("linux", {}, true), "linux");
  assert.equal(platforms.choose("freebsd", {}, true), "linux");
  assert.equal(platforms.choose("linux", { HUB_DESKTOP_PLATFORM: "darwin" }, false), "darwin");
  assert.equal(platforms.choose("linux", { HUB_DESKTOP_PLATFORM: "darwin" }, true), "linux");   // a built app ignores it
  assert.equal(platforms.choose("linux", { HUB_DESKTOP_PLATFORM: "win32" }, false), "linux");
  for (const n of platforms.NAMES) assert.ok(fs.existsSync(path.join(UI, "..", "platform", `${n}.mjs`)), n);
});

test("a check build's hubs, as the build wrote them; anything else — every hub", () => {
  const read = (doc) => () => JSON.stringify(doc);
  assert.deepEqual(platforms.buildOnly("/x", read({ hubBuild: { mode: "release", only: ["hubapp"] } })), ["hubapp"]);
  for (const bad of [{ hubBuild: { mode: "release" } }, { hubBuild: { only: [] } }, { hubBuild: { only: ["Bad Name"] } },
    { hubBuild: { only: "hubapp" } }, {}]) {
    assert.equal(platforms.buildOnly("/x", read(bad)), null, JSON.stringify(bad));
  }
  const main = fs.readFileSync(path.join(UI, "..", "main.mjs"), "utf8");
  assert.match(main, /hubs\.all\(\{ only: ONLY \}\)/);   // every hub the app shows goes through the build's list
  // its own data and lock, one folder per set of hubs: never a person's own Hub's, never another check build's
  assert.equal(platforms.checkFolder(["hubapp"]), "Hub Check hubapp");
  assert.equal(platforms.checkFolder(["b", "a"]), platforms.checkFolder(["a", "b"]));
  assert.notEqual(platforms.checkFolder(["a"]), platforms.checkFolder(["b"]));
  assert.match(main, /if \(ONLY && !process\.env\.HUB_DESKTOP_USER_DATA\) \{\n\s+app\.setPath\("userData", path\.join\(app\.getPath\("appData"\), platforms\.checkFolder\(ONLY\)\)\);/);
  assert.ok(main.indexOf("platforms.checkFolder(ONLY)") < main.indexOf("requestSingleInstanceLock"), "the folder before the lock");
});

test("the hub the setup screen installs: the main one; a check build's one instance — itself; several — none", () => {
  assert.equal(platforms.installs(null), "main");
  assert.equal(platforms.installs(["main"]), "main");
  assert.equal(platforms.installs(["main", "hubapp"]), "main");
  assert.equal(platforms.installs(["hubapp"]), "hubapp");   // a person's machine: its own instance, not a main hub
  assert.equal(platforms.installs(["a", "b"]), null);
  // a checkout's HUB_DESKTOP_ONLY: the same names as a build's, anything odd refuses the whole list
  assert.deepEqual(platforms.onlyOf("hubapp"), ["hubapp"]);
  assert.deepEqual(platforms.onlyOf(" a, b "), ["a", "b"]);
  for (const bad of [null, "", ",", "Bad", "a,Bad", 5, []]) assert.equal(platforms.onlyOf(bad), null, String(bad));
  const main = fs.readFileSync(path.join(UI, "..", "main.mjs"), "utf8");
  assert.match(main, /const OWN = platforms\.installs\(ONLY, hubs\.MAIN\);/);
  // the "no hub for this build" sheet: nothing to install, or a check build on a platform with no install of its own
  assert.match(main, /if \(!found\.length && \(!OWN \|\| \(ONLY && !platform\.traits\.install\)\)\) \{/);
});

test("the offer to move into Applications comes before any hub is opened or installed; a moved app stops there", () => {
  const main = fs.readFileSync(path.join(UI, "..", "main.mjs"), "utf8");
  const ready = main.slice(main.indexOf("app.whenReady().then(async () => {"));
  assert.ok(ready.length < main.length, "the ready handler awaits");
  const move = ready.indexOf("const moved = await native.offerMove();\n      if (moved) return;");
  assert.ok(move > 0, "the offer is awaited and a move ends the run");
  assert.ok(ready.indexOf("moving = true;") < move && ready.indexOf("moving = false;") > move, "what comes meanwhile waits");
  for (const after of ["openAll(", "link(u)"]) assert.ok(ready.indexOf(after) > move, `${after} only after the offer`);
  // a Dock click or a second launch meanwhile opens nothing; a link waits, and goes with the app when it moves
  assert.match(main, /function showAll\(\) \{\n  if \(moving\) return;/);
  assert.match(main, /if \(moving\) \{[^}]*coldLinks\.push\(url\);\n    keepLinks\(/);
  assert.ok(ready.indexOf("if (pending.length) keepLinks(pending);") < move);
  assert.ok(ready.indexOf("coldLinks.unshift(...takeLinks());") < move, "the moved copy takes the links it was sent");
  // the login item is never put on from the dmg's place or App Translocation's copy
  assert.match(ready, /appSettings\.start\(\{ transient: install\.transient\(appBundle\(\)\) \}\)/);
  const settings = fs.readFileSync(path.join(UI, "..", "appsettings.mjs"), "utf8");
  assert.match(settings, /if \(!s\.loginDefaultApplied && !transient && this\.loginReal\(\)\)/);
  const darwin = fs.readFileSync(path.join(UI, "..", "platform", "darwin.mjs"), "utf8");
  assert.match(darwin, /if \(app\.moveToApplicationsFolder\(\{ conflictHandler \}\) === true\) return true;/);
  assert.match(darwin, /return both \? this\.keepBoth\(bundle\) : false;/);   // "keep both" starts the copy beside the other
});

test("the build's mode, as the build wrote it: only an e2e build lets its e2e ask for the Mac's file", () => {
  const read = (doc) => () => JSON.stringify(doc);
  assert.equal(platforms.buildMode("/x", read({ hubBuild: { mode: "e2e" } })), "e2e");
  assert.equal(platforms.buildMode("/x", read({ hubBuild: { mode: "release" } })), "release");
  assert.equal(platforms.buildMode("/x", read({ hubBuild: { mode: "debug" } })), null);
  assert.equal(platforms.buildMode("/x", read({ name: "hub-desktop" })), null);     // a checkout
  assert.equal(platforms.buildMode("/x", () => { throw new Error("no file"); }), null);
  // main.mjs: a built app takes the e2e's platform and its hub's ports only when its build is an e2e one
  const main = fs.readFileSync(path.join(UI, "..", "main.mjs"), "utf8");
  assert.match(main, /const E2E_KNOBS = !app\.isPackaged \|\| platforms\.buildMode\(ROOT\) === "e2e";/);
  assert.match(main, /if \(!E2E_KNOBS\) for \(const k of \["HUB_DESKTOP_WEB_PORT", "HUB_DESKTOP_FILES_PORT"\]\) delete process\.env\[k\];/);
  assert.match(main, /platforms\.choose\(process\.platform, process\.env, !E2E_KNOBS\)/);
  // the e2e's handle on the app (globalThis.__hubDesktop) too: HUB_DESKTOP_E2E=1 opens nothing in a release
  assert.match(main, /platform\.install\(\{[^}]*\be2e: E2E_KNOBS\b/);
  const darwin = fs.readFileSync(path.join(UI, "..", "platform", "darwin.mjs"), "utf8").replace(/^\s*\/\/.*$/gm, "");
  const sets = darwin.split("\n").filter((l) => l.includes("__hubDesktop"));
  assert.deepEqual(sets.map((l) => l.trim()),
    ['if (ctx.e2e === true && process.env.HUB_DESKTOP_E2E === "1") globalThis.__hubDesktop = native;']);
});

test("policy.ownPageOk: the hub's own page in the browser, and only that", () => {
  const entry = { web: "http://127.0.0.1:8787", files: "http://127.0.0.1:8788" };
  assert.equal(policy.ownPageOk("http://127.0.0.1:8787/", entry), true);
  assert.equal(policy.ownPageOk("http://127.0.0.1:8787/#/settings", entry), true);
  for (const bad of ["http://127.0.0.1:8788/", "http://127.0.0.1:9/", "https://127.0.0.1:8787/", "http://localhost:8787/", "http://u:p@127.0.0.1:8787/",
    "http://u@127.0.0.1:8787/", "https://example.test/", "javascript:1", "", null, undefined, 5]) assert.equal(policy.ownPageOk(bad, entry), false, String(bad));
  // it is a way out the general rule keeps shut
  assert.equal(policy.externalOk("http://127.0.0.1:8787/"), false);
});

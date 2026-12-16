import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

import * as install from "../src/install.mjs";

const tr = (k, p) => (p ? `<${k} ${JSON.stringify(p)}>` : `<${k}>`);

test("the app's own release goes to a new hub's install only, and only when it is whole there", () => {
  const res = "/A/Hub.app/Contents/Resources";
  const all = () => true;
  assert.equal(install.seedPath({ packaged: true, resources: res, exists: all }), path.join(res, "seed"));
  assert.equal(install.seedPath({ packaged: true, resources: res, mode: "repair", exists: all }), null);   // the hub's own code
  assert.equal(install.seedPath({ packaged: true, resources: res, exists: (f) => f !== path.join(res, "seed") }), null);   // a lean build
  // a seed folder that is there is the only source: what is wrong in it the script refuses, no download instead
  assert.equal(install.seedPath({ packaged: true, resources: res, exists: (f) => f === path.join(res, "seed") }), path.join(res, "seed"));
  assert.equal(install.seedPath({ packaged: true, resources: res, env: { HUB_DESKTOP_SEED: "/x" }, exists: (f) => f.startsWith("/x") }), null);
  assert.equal(install.seedPath({ packaged: false, resources: "/e", env: {}, exists: all }), null);   // a checkout: none
  assert.equal(install.seedPath({ packaged: false, env: { HUB_DESKTOP_SEED: "/t/seed" }, exists: all }), "/t/seed");
});

test("the script's words after --from-app: the app's copy, and a check build's own instance — never a main hub of its own", () => {
  assert.deepEqual(install.argsFor({}), []);
  assert.deepEqual(install.argsFor({ seed: "/A/seed" }), ["--seed", "/A/seed"]);
  assert.deepEqual(install.argsFor({ seed: "/A/seed", instance: "hubapp" }), ["--seed", "/A/seed", "--instance", "hubapp"]);
  assert.deepEqual(install.argsFor({ instance: "hubapp" }), ["--instance", "hubapp"]);
});

test("a place that goes away: the dmg and App Translocation's copy, never Applications or a folder of the person's", () => {
  assert.equal(install.transient("/Volumes/Hub/Hub.app"), true);
  assert.equal(install.transient("/private/var/folders/88/x/T/AppTranslocation/FEB09BDC-1A2B/d/Hub.app"), true);
  for (const p of ["/Applications/Hub.app", "/Users/x/Applications/Hub.app", "/Users/x/Tools/Hub.app", "/VolumesHub.app", null, undefined, 5])
    assert.equal(install.transient(p), false, String(p));
});

test("the move meets an app of the same name: our earlier copy is replaced, another program is asked about, one that runs stays", () => {
  const ours = "com.icons8.hub.desktop";
  assert.equal(install.onConflict("exists", ours, ours), "replace");
  assert.equal(install.onConflict("exists", ours, "com.example.hub"), "ask");   // never put in the Trash unasked
  assert.equal(install.onConflict("exists", ours, null), "ask");                // an unreadable Info.plist is not ours
  assert.equal(install.onConflict("exists", null, null), "ask");
  assert.equal(install.onConflict("existsAndRunning", ours, ours), "no");
  const taken = new Map([["/Applications/Hub 2.app", "com.example.hub"], ["/Applications/Hub 3.app", ours]]);
  const at = { mine: ours, exists: (p) => taken.has(p), idOf: (p) => taken.get(p) ?? null };
  // an earlier "keep both" of this app is its place again (replaced), not a third copy beside it
  assert.deepEqual(install.besideName("/Applications", "/Volumes/Hub/Hub.app", at), { path: "/Applications/Hub 3.app", own: true });
  taken.delete("/Applications/Hub 3.app");
  assert.deepEqual(install.besideName("/Applications", "/Volumes/Hub/Hub.app", at), { path: "/Applications/Hub 3.app", own: false });
  assert.deepEqual(install.besideName("/Applications", "/x/Hub.app", { exists: () => false }), { path: "/Applications/Hub 2.app", own: false });
  assert.equal(install.besideName("/Applications", "/x/Hub.app", { mine: ours, exists: () => true, idOf: () => null }), null);
  const darwin = fs.readFileSync(new URL("../src/platform/darwin.mjs", import.meta.url), "utf8");
  assert.match(darwin, /appinstall\.onConflict\(type, appinstall\.bundleId\(bundle\), dest && appinstall\.bundleId\(dest\)\)/);
  for (const k of ["title", "detail", "both", "replace", "cancel"]) assert.match(darwin, new RegExp(`tr\\("app\\.move_other\\.${k}"\\)`));
});

test("where the script is and which path the app names: never the development Electron", () => {
  assert.equal(install.installerPath({ packaged: true, resources: "/A/Hub.app/Contents/Resources", root: "/r", env: { HUB_DESKTOP_INSTALLER: "/x" } }),
    "/A/Hub.app/Contents/Resources/install/install.sh");   // a built app never takes it from the environment
  assert.equal(install.installerPath({ packaged: false, root: "/src/desktop", env: {} }), path.join("/src", "deploy", "oneline", "install.sh"));
  assert.equal(install.installerPath({ packaged: false, root: "/src/desktop", env: { HUB_DESKTOP_INSTALLER: "/t/install.sh" } }), "/t/install.sh");
  assert.equal(install.appPath({ packaged: true, execPath: "/Applications/Hub.app/Contents/MacOS/Hub", platform: "darwin" }), "/Applications/Hub.app");
  assert.equal(install.appPath({ packaged: true, execPath: "/Users/x/Applications/Hub 2.app/Contents/MacOS/Hub", platform: "darwin" }),
    "/Users/x/Applications/Hub 2.app");
  assert.equal(install.appPath({ packaged: false, execPath: "/r/node_modules/electron/dist/Electron.app/Contents/MacOS/Electron", platform: "darwin", env: {} }), null);
  assert.equal(install.appPath({ packaged: false, execPath: "/e", env: { HUB_DESKTOP_APP_PATH: "/t/Hub.app" } }), "/t/Hub.app");
});

test("the script's environment: no hub's folders of whoever started the app, the hub's own when it is not the default", () => {
  const env = { PATH: "/opt/x", HUB_STATE_DIR: "/live", HUB_CONFIG_DIR: "/live-cfg", HUB_INSTALL: "--move", HUB_SESSION: "maps", HOME: "/home/x",
    HUB_WEB_PORT: "8790", HUB_FILES_PORT: "8791" };   // setup.py would take these ports for the hub it installs
  const plain = install.envFor({ env, home: "/home/x" });
  for (const k of ["HUB_STATE_DIR", "HUB_CONFIG_DIR", "HUB_INSTALL", "HUB_SESSION", "HUB_WEB_PORT", "HUB_FILES_PORT"]) assert.equal(plain[k], undefined, k);
  assert.match(plain.PATH, /^\/usr\/bin:\/bin:/);
  assert.equal(install.envFor({ env, home: "/home/x", state: "/home/x/.hub-core" }).HUB_STATE_DIR, undefined);
  assert.equal(install.envFor({ env, home: "/home/x", state: "/home/x/.hub-maps" }).HUB_STATE_DIR, "/home/x/.hub-maps");
});

test("fd 3: only our objects pass, odd lines are dropped", () => {
  assert.deepEqual(install.parseLine('{"step":"env","done":5,"total":10}'), { step: "env", done: 5, total: 10 });
  assert.deepEqual(install.parseLine('{"step":"code","ok":true}'), { step: "code", ok: true });
  assert.deepEqual(install.parseLine('{"fail":"no space","log":"/l"}'), { fail: "no space", log: "/l" });
  assert.deepEqual(install.parseLine('{"say":"hi"}'), { say: "hi" });
  for (const bad of ["", "x", "[]", "null", '{"step":"rm"}', '{"step":"__proto__"}', '"text"']) assert.equal(install.parseLine(bad), null, bad);
  assert.deepEqual(install.parseLine('{"step":"env","done":-1,"total":"9"}'), { step: "env" });
});

test("the course: steps run in order, the bytes, the speed and the time left, the failure with its log", () => {
  let now = 0;
  const c = new install.Course({ now: () => now });
  c.feed({ step: "check" });
  c.feed({ step: "check", ok: true });
  c.feed({ step: "env", total: 200e6 });
  c.feed({ step: "env", done: 0, total: 200e6 });
  now = 10000;
  c.feed({ step: "env", done: 100e6, total: 200e6 });
  let v = c.view();
  assert.deepEqual(v.steps.map((s) => s.state), ["done", "now", "wait", "wait", "wait", "wait", "wait", "wait"]);
  assert.equal(v.speed, 10e6);
  // the rest of the download, the steps after it, then git, Claude Code and Chrome at the same speed
  assert.equal(v.left, Math.round(10 + 60 + 64.5));
  assert.ok(install.share(v) > 0.1 && install.share(v) < 0.2);
  let words = install.render(v, tr);
  assert.equal(words.steps[1].detail, '<app.setup.mb_of {"done":100,"total":200}>');
  assert.equal(words.left, '<app.setup.left_min {"n":2}>');
  assert.equal(words.speed, '<app.setup.speed {"n":"10.0"}>');
  assert.equal(words.action, "");
  // setup.py's steps; a step that said nothing of its end is done once the next one starts
  c.feed({ step: "code" });
  c.feed({ step: "service" });
  // (git said nothing: an environment sealed before, its git in place)
  assert.deepEqual(c.view().steps.map((s) => s.state), ["done", "done", "done", "done", "now", "wait", "wait", "wait"]);
  c.feed({ fail: "launchctl bootstrap: 5", log: "/home/x/.local/share/agents-hub/install.log" });
  c.end(1, "");
  v = c.view();
  assert.equal(v.status, "failed");
  assert.deepEqual(v.steps.map((s) => s.state), ["done", "done", "done", "done", "fail", "wait", "wait", "wait"]);
  words = install.render(v, tr);
  assert.equal(words.title, "<app.setup.failed>");
  assert.equal(words.error, "launchctl bootstrap: 5");
  assert.equal(words.log, "/home/x/.local/share/agents-hub/install.log");
  assert.equal(words.action, "<app.setup.retry>");
  assert.equal(words.left, "");
});

test("git before the hub, then Claude Code and Chrome side by side, each with its bytes; no network — the words and «Try again»", () => {
  let now = 0;
  const c = new install.Course({ now: () => now });
  for (const step of ["check", "env"]) c.feed({ step, ok: true });   // from the .dmg: no env bytes
  // the environment's install.py: git from its builder's release
  c.feed({ step: "git", done: 0, total: 65e6 });
  now = 2000;
  c.feed({ step: "git", done: 26e6, total: 65e6 });
  let v = c.view();
  assert.deepEqual(v.steps.map((s) => s.state), ["done", "done", "now", "wait", "wait", "wait", "wait", "wait"]);
  assert.equal(v.speed, 13e6);
  // the rest of git, then the hub's steps and Claude Code and Chrome at git's speed — not "less than a minute"
  assert.equal(v.left, Math.round(39e6 / 13e6 + 60 + 580e6 / 13e6));
  assert.equal(install.render(v, tr).steps[2].detail, '<app.setup.mb_of {"done":26,"total":65}>');
  c.feed({ step: "git", ok: true });
  for (const step of ["code", "service", "start"]) c.feed({ step, ok: true });
  now = 3000;
  c.feed({ step: "claude" });
  c.feed({ step: "chrome" });   // the second download says nothing of the first one's end
  assert.deepEqual(c.view().steps.map((s) => s.state), ["done", "done", "done", "done", "done", "done", "now", "now"]);
  assert.equal(c.view().left, null);   // no speed of theirs yet
  c.feed({ step: "claude", done: 0, total: 400e6 });
  c.feed({ step: "chrome", done: 0, total: 200e6 });
  now = 13000;
  c.feed({ step: "claude", done: 100e6, total: 400e6 });
  c.feed({ step: "chrome", done: 50e6, total: 200e6 });
  v = c.view();
  assert.equal(v.speed, 15e6);                     // both under way, together (git's own speed is done with)
  assert.equal(v.left, Math.round(450e6 / 15e6));   // the rest of both at that speed
  let words = install.render(v, tr);
  assert.deepEqual(words.steps.map((s) => s.label).filter((l) => /git|claude|chrome/.test(l)),
    ["<app.setup.step_git>", "<app.setup.step_claude>", "<app.setup.step_chrome>"]);
  assert.equal(words.steps[6].detail, '<app.setup.mb_of {"done":100,"total":400}>');
  assert.equal(words.steps[7].detail, '<app.setup.mb_of {"done":50,"total":200}>');
  assert.equal(words.speed, '<app.setup.speed {"n":"15.0"}>');
  assert.ok(install.share(v) > 0.6 && install.share(v) < 0.7);
  c.feed({ step: "chrome", ok: true });
  assert.deepEqual(c.view().steps.slice(6).map((s) => s.state), ["now", "done"]);
  assert.equal(c.view().speed, 10e6);              // what still goes on
  // the network went: setup.py's words, the hub installed — the step under way failed, the title says why
  c.feed({ fail: "Claude Code did not download: there is no network.", log: "/home/x/install.log", offline: true });
  c.end(6, "");
  v = c.view();
  assert.deepEqual(v.steps.map((s) => s.state), ["done", "done", "done", "done", "done", "done", "fail", "done"]);
  words = install.render(v, tr);
  assert.deepEqual([words.title, words.error, words.action, words.open], ["<app.setup.offline>",
    "Claude Code did not download: there is no network.", "<app.setup.retry>", "<app.setup.open_hub>"]);
  assert.equal(install.render(new install.Course().view(), tr).open, "");   // running: nothing to open
  const stopped = new install.Course();   // the install itself stopped: no hub to open
  stopped.end(1, "");
  assert.equal(install.render(stopped.view(), tr).open, "");
  assert.equal(install.parseLine('{"fail":"x","log":"","offline":true}').offline, true);
  assert.equal(install.parseLine('{"fail":"x","log":"","offline":"yes"}').offline, undefined);
  // both under way when the words came: both failed; another reason — the usual title
  const two = new install.Course();
  two.feed({ step: "claude" });
  two.feed({ step: "chrome" });
  two.feed({ fail: "no room", log: "" });
  two.end(6, "");
  assert.deepEqual(two.view().steps.slice(6).map((s) => s.state), ["fail", "fail"]);
  assert.equal(install.render(two.view(), tr).title, "<app.setup.failed>");
  // git found no network: nothing of the hub is in place yet — the app's own words (install.py speaks English only),
  // "Try again", nothing to open
  const early = new install.Course();
  early.feed({ step: "env", ok: true });
  early.feed({ step: "git", done: 0, total: 65e6 });
  early.feed({ fail: "the environment is not ready (OSError): <urlopen error x>", log: "/home/x/install.log", offline: true });
  early.end(1, "");
  assert.deepEqual(early.view().steps.slice(1, 4).map((s) => s.state), ["done", "fail", "wait"]);
  const w = install.render(early.view(), tr);
  assert.deepEqual([w.title, w.error, w.action, w.open, w.log], ["<app.setup.offline>", "<app.setup.offline_before>",
    "<app.setup.retry>", "", "/home/x/install.log"]);
});

test("the end of the script: success marks all done, a failure with no words of its own takes the script's last line", () => {
  const ok = new install.Course();
  ok.feed({ step: "check" });
  ok.end(0);
  assert.ok(ok.view().steps.every((s) => s.state === "done"));
  assert.equal(install.render(ok.view(), tr).title, "<app.setup.finished>");
  assert.equal(install.share(ok.view()), 1);
  const old = new install.Course();   // a setup.py older than the app: its words on stderr only
  old.feed({ step: "code" });
  old.end(64, "something\nHub by Icons8 install: an argument the installer does not know: --x\n");
  assert.equal(old.view().error.words, "an argument the installer does not know: --x");
  // a refusal before any step said it began (setup.py's own checks): the first step not done is the one that failed
  const early = new install.Course();
  early.feed({ step: "env", ok: true });
  early.feed({ fail: "another program answers on the port", log: "" });
  early.end(1, "");
  // (git said nothing — the environment was ready before — so it is not the one that failed)
  assert.deepEqual(early.view().steps.map((s) => s.state), ["done", "done", "wait", "fail", "wait", "wait", "wait", "wait"]);
  const idle = new install.Course();
  idle.status = "idle";
  const w = install.render(idle.view(), tr, "install");
  assert.deepEqual([w.title, w.action, w.error], ["<app.setup.title_none>", "<app.setup.install>", ""]);
  assert.equal(install.render(new install.Course().view(), tr, "repair").title, "<app.setup.title_repair>");
  assert.equal(install.render(new install.Course().view(), tr, "constructor").title, "<app.setup.title_install>");
});

test("run: the system's bash with --from-app, fd 3 read line by line, its end", async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hub-desktop-install-"));
  const script = path.join(dir, "install.sh");
  fs.writeFileSync(script, [
    "printf '%s\\n' \"$*\" > \"$(dirname \"$0\")/args\"",
    "printf '{\"step\":\"check\"}\\n{\"step\":\"che' >&3",
    "sleep 0.1",
    "printf 'ck\",\"ok\":true}\\nnot json\\n{\"fail\":\"no\",\"log\":\"\"}\\n' >&3",
    "echo 'Hub by Icons8 install: no' >&2",
    "exit 1",
  ].join("\n"));
  const got = [];
  try {
    const r = await install.run({ script, app: "/Applications/Hub.app", args: ["--associate"], env: { PATH: process.env.PATH, HUB_STATE_DIR: "/live" }, onLine: (o) => got.push(o) });
    assert.equal(r.code, 1);
    assert.match(r.stderr, /install: no/);
    assert.deepEqual(got, [{ step: "check" }, { step: "check", ok: true }, { fail: "no", log: "" }]);
    assert.equal(fs.readFileSync(path.join(dir, "args"), "utf8").trim(), "--from-app /Applications/Hub.app --associate");
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test("desktop.json: the app's identifier from its bundle, written only when it changed, 0600, and gone with the hub", () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hub-desktop-link-"));
  try {
    const app = path.join(dir, "Hub.app");
    fs.mkdirSync(path.join(app, "Contents"), { recursive: true });
    fs.writeFileSync(path.join(app, "Contents", "Info.plist"),
      "<plist><dict><key>CFBundleName</key><string>Hub</string><key>CFBundleIdentifier</key><string>com.icons8.hub.desktop</string></dict></plist>");
    const state = path.join(dir, "state");
    fs.mkdirSync(state);
    const link = install.linkOf(app);
    assert.deepEqual(link, { bundle_id: "com.icons8.hub.desktop", path: app });
    assert.equal(install.writeLink(state, link), true);
    assert.equal(fs.statSync(path.join(state, "desktop.json")).mode & 0o777, 0o600);
    assert.deepEqual(JSON.parse(fs.readFileSync(path.join(state, "desktop.json"), "utf8")), link);
    assert.equal(install.writeLink(state, link), false);   // the same: the service's file is not asked again
    assert.equal(install.writeLink(state, { ...link, path: path.join(dir, "Hub 2.app") }), true);
    install.dropLink(state);
    assert.equal(fs.existsSync(path.join(state, "desktop.json")), false);
    install.dropLink(state);   // none: nothing to say
    // no bundle, an odd identifier: no link at all
    assert.equal(install.linkOf(dir), null);
    fs.writeFileSync(path.join(app, "Contents", "Info.plist"), "<key>CFBundleIdentifier</key><string>a b</string>");
    assert.equal(install.linkOf(app), null);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

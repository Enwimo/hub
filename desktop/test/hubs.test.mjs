import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

import * as hubs from "../src/hubs.mjs";
import * as winstate from "../src/winstate.mjs";

function home() {
  return fs.mkdtempSync(path.join(os.tmpdir(), "hub-desktop-home-"));
}

const PLIST = `<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0"><dict>
<key>Label</key><string>com.hub-core</string>
<key>EnvironmentVariables</key><dict>
<key>HUB_STATE_DIR</key><string>/home/x/hub &amp; state</string>
<key>HUB_WEB_PORT</key><string>8801</string>
<key>PATH</key><string>/usr/bin</string>
</dict>
<key>KeepAlive</key><true/>
</dict></plist>`;

test("the main hub: by its launchd agent on a Mac (its state folder and ports), by its folder elsewhere", () => {
  const h = home();
  assert.equal(hubs.mainHub({ home: h, platform: "linux" }), null);
  fs.mkdirSync(path.join(h, ".hub-core"));
  // a bare folder (other tools keep one, an install that never finished) is no hub: the machine gets a new one
  fs.mkdirSync(path.join(h, ".hub-core", "bin"));
  assert.equal(hubs.mainHub({ home: h, platform: "linux" }), null);
  fs.writeFileSync(path.join(h, ".hub-core", "journal.jsonl"), "");
  const plain = hubs.mainHub({ home: h, platform: "linux" });
  assert.equal(plain.web, "http://127.0.0.1:8787");
  assert.equal(plain.files, "http://127.0.0.1:8788");
  assert.equal(plain.state, path.join(h, ".hub-core"));
  fs.mkdirSync(path.join(h, "Library", "LaunchAgents"), { recursive: true });
  fs.writeFileSync(path.join(h, "Library", "LaunchAgents", "com.hub-core.plist"), PLIST);
  const mac = hubs.mainHub({ home: h, platform: "darwin" });
  assert.equal(mac.state, "/home/x/hub & state");
  assert.equal(mac.web, "http://127.0.0.1:8801");
  assert.equal(mac.files, "http://127.0.0.1:8788");
});

test("a silent hub's window: Repair only where a hub lives, nothing to start without a service", () => {
  const s = (o) => hubs.silenceState({ checked: true, service: null, hubThere: false, downFor: 0, stuckMs: 100, ...o });
  assert.equal(s({ hubThere: true }), "missing");                 // the hub's data stayed, its service went: Repair
  assert.equal(s({ downFor: 1000 }), "down");                      // a bare folder, however long: nothing to start
  assert.equal(s({ service: "/x.plist", downFor: 1000 }), "stuck");  // the service is there and nobody answers
  assert.equal(s({ service: "/x.plist", downFor: 10 }), "down");
  assert.equal(s({ checked: false, downFor: 1000 }), "stuck");     // an instance: its service is not looked for here
});

test("a check build sees only its own hubs: another hub's agent and registry file are never read", () => {
  const h = home();
  fs.mkdirSync(path.join(h, ".hub-core"));
  fs.writeFileSync(path.join(h, ".hub-core", "journal.jsonl"), "");
  const reg = path.join(h, ".config", "agents-hub", "hubs");
  fs.mkdirSync(reg, { recursive: true });
  for (const name of ["personal", "hubapp"]) {
    const st = path.join(h, `.hub-${name}`);
    fs.mkdirSync(st);
    fs.writeFileSync(path.join(reg, `${name}.json`), JSON.stringify({ name, state: st, ports: { web: 9000, files: 9001 } }));
  }
  const names = (opts) => hubs.all({ home: h, platform: "linux", env: {}, ...opts }).map((e) => e.name);
  assert.deepEqual(names({}), ["main", "hubapp", "personal"]);
  assert.deepEqual(names({ only: ["hubapp"] }), ["hubapp"]);            // no main, no personal
  // the personal hub's file is not even read: a broken one changes nothing
  fs.writeFileSync(path.join(reg, "personal.json"), "{not json");
  assert.deepEqual(names({ only: ["hubapp"] }), ["hubapp"]);
  assert.deepEqual(names({ only: ["main"] }), ["main"]);
});

test("the main hub's ports never come from the app's own environment: a terminal of another hub exports its own", () => {
  const h = home();
  fs.mkdirSync(path.join(h, ".hub-core"));
  fs.writeFileSync(path.join(h, ".hub-core", "hub-up.json"), "{}");
  const other = { HUB_WEB_PORT: "8790", HUB_FILES_PORT: "8791" };   // an instance's terminal started the app
  for (const platform of ["linux", "darwin"]) {
    const got = hubs.mainHub({ home: h, platform, env: other });
    assert.equal(got.web, "http://127.0.0.1:8787", platform);
    assert.equal(got.files, "http://127.0.0.1:8788", platform);
    assert.equal(hubs.mainDefault({ home: h, env: other }).web, "http://127.0.0.1:8787");
  }
  // the app's e2e names its stand-in's ports by its own words
  assert.equal(hubs.mainHub({ home: h, platform: "linux", env: { HUB_DESKTOP_WEB_PORT: "9001" } }).web, "http://127.0.0.1:9001");
});

test("instances come from the registry; broken entries and gone hubs are skipped", () => {
  const h = home();
  const reg = path.join(h, ".config", "agents-hub", "hubs");
  fs.mkdirSync(reg, { recursive: true });
  const st = path.join(h, ".hub-maps");
  fs.mkdirSync(st);
  fs.writeFileSync(path.join(reg, "maps.json"), JSON.stringify({ name: "maps", title: "Maps", state: st, ports: { web: 8801, files: 8802 } }));
  fs.writeFileSync(path.join(reg, "gone.json"), JSON.stringify({ name: "gone", state: path.join(h, "nowhere"), ports: { web: 8803 } }));
  fs.writeFileSync(path.join(reg, "other.json"), JSON.stringify({ name: "renamed", state: st, ports: { web: 8805 } }));
  fs.writeFileSync(path.join(reg, "noport.json"), JSON.stringify({ name: "noport", state: st, ports: {} }));
  fs.writeFileSync(path.join(reg, "broken.json"), "{");
  const got = hubs.instances({ home: h, env: {}, platform: "linux" });
  assert.deepEqual(got.map((e) => [e.name, e.title, e.web, e.files]), [["maps", "Maps", "http://127.0.0.1:8801", "http://127.0.0.1:8802"]]);
  assert.equal(hubs.instances({ home: h, env: { XDG_CONFIG_HOME: path.join(h, "elsewhere") }, platform: "linux" }).length, 0);
});

test("the Files address hello names is kept only on 127.0.0.1", () => {
  assert.equal(hubs.filesFrom({ files: "http://127.0.0.1:8790" }, "x"), "http://127.0.0.1:8790");
  assert.equal(hubs.filesFrom({ files: "http://evil.example:8790" }, "x"), "x");
  assert.equal(hubs.filesFrom({ files: "http://127.0.0.1:8790/../" }, "x"), "x");
  assert.equal(hubs.filesFrom(null, null), null);
});

test("a window comes back whole on a display that is there now", () => {
  const one = [{ workArea: { x: 0, y: 25, width: 1440, height: 875 }, primary: true }];
  const two = [...one, { workArea: { x: 1440, y: 0, width: 2560, height: 1415 } }];
  // on the second monitor, which is gone: centred on the primary, no bigger than it
  const gone = winstate.fit({ x: 1600, y: 100, width: 2000, height: 1200 }, one);
  assert.deepEqual(gone, { x: 0, y: 25, width: 1440, height: 875 });
  // on the second monitor, which is there: kept
  assert.deepEqual(winstate.fit({ x: 1600, y: 100, width: 1200, height: 800 }, two), { x: 1600, y: 100, width: 1200, height: 800 });
  // half off the edge: pulled in
  assert.deepEqual(winstate.fit({ x: 1000, y: 600, width: 800, height: 600 }, one), { x: 640, y: 300, width: 800, height: 600 });
  // nothing saved: the default size, centred
  const fresh = winstate.fit(null, one);
  assert.equal(fresh.width, 1280);
  assert.equal(fresh.x, 80);
  // too small: the minimum
  assert.equal(winstate.fit({ x: 10, y: 30, width: 100, height: 100 }, one).width, winstate.MIN.width);
});

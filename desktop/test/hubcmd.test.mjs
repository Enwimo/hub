import assert from "node:assert/strict";
import { test } from "node:test";

import * as hubcmd from "../src/hubcmd.mjs";
import * as install from "../src/install.mjs";

test("the command of a hub: hub for the main one, hub-<name> for a further one, nothing for an odd name", () => {
  assert.equal(hubcmd.commandName("main"), "hub");
  assert.equal(hubcmd.commandName("maps"), "hub-maps");
  assert.equal(hubcmd.commandName("a-1"), "hub-a-1");
  for (const bad of ["", "x", "Maps", "../x", "a b", "a;b", "maps/../x", "-x", "a".repeat(17), null, undefined, 3]) assert.equal(hubcmd.commandName(bad), null, String(bad));
});

test("find: only the command in ~/.local/bin of the person, only when it is there", () => {
  const there = new Set(["/home/x/.local/bin/hub", "/home/x/.local/bin/hub-maps"]);
  const exists = (p) => there.has(p);
  assert.equal(hubcmd.find("main", { home: "/home/x", exists }), "/home/x/.local/bin/hub");
  assert.equal(hubcmd.find("maps", { home: "/home/x", exists }), "/home/x/.local/bin/hub-maps");
  assert.equal(hubcmd.find("other", { home: "/home/x", exists }), null);
  assert.equal(hubcmd.find("../etc", { home: "/home/x", exists: () => true }), null);
});

test("the environment: a bare PATH of a GUI app gets the command's folders, the main hub gets its state folder", () => {
  const e = hubcmd.envFor({ name: "main", state: "/s/core" }, { home: "/home/x", env: { PATH: "/usr/bin:/bin", KEEP: "1" } });
  assert.equal(e.PATH.split(":")[0], "/home/x/.local/bin");
  assert.ok(e.PATH.endsWith("/usr/bin:/bin"));
  assert.equal(e.HUB_STATE_DIR, "/s/core");
  assert.equal(e.KEEP, "1");
  // a further hub's wrapper names its own folder: nothing is added over it, and another hub's, exported by whoever started
  // the app, is not passed on
  const other = { HUB_STATE_DIR: "/s/other", HUB_CONFIG_DIR: "/c/other", HUB_CONFIG: "/c/x", HUB_WEB_PORT: "8790", HUB_FILES_PORT: "8791" };
  const maps = hubcmd.envFor({ name: "maps", state: "/s/maps" }, { home: "/home/x", env: other });
  assert.deepEqual([maps.HUB_STATE_DIR, maps.HUB_CONFIG_DIR, maps.HUB_CONFIG], [undefined, undefined, undefined]);
  assert.deepEqual([maps.HUB_WEB_PORT, maps.HUB_FILES_PORT], [undefined, undefined]);   // its ports are its own anchor's
  // the main hub at its default place: nothing said either
  const dflt = hubcmd.envFor({ name: "main", state: "/home/x/.hub-core" }, { home: "/home/x", env: other });
  assert.deepEqual([dflt.HUB_STATE_DIR, dflt.HUB_CONFIG_DIR], [undefined, undefined]);
});

test("an app started from a shell of a hub's session hands its commands nothing of that session or hub", () => {
  // `open` from such a shell gives the app the shell's environment: the command of the app's own hub would take the press
  // for that session's and refuse it («another hub of this computer … hub bus»), or act on the session's hub
  const session = { PATH: "/usr/bin", HOME: "/home/x", HUB_SESSION: "maps", HUB_STATE_DIR: "/home/x/.hub-other",
    HUB_CONFIG_DIR: "/home/x/.config/hub-other", HUB_ACCOUNT: "a1", HUB_TREE: "9", HUB_UP_CHILD: "1", HUB_AGENT_FILE: "/x",
    HUB_NESTED_DENY: "1", HUB_REAL_CLAUDE: "/x/claude", HUB_INSTANCE: "other", HUB_INSTALL: "--move",
    HUB_DESKTOP_E2E: "1", HUB_DELIVER_URL: "https://deliver.example.test", HUB_INSTALL_PROGRESS: "fast", HUB_LANG: "el" };
  for (const e of [hubcmd.envFor({ name: "maps", state: "/home/x/.hub-maps" }, { home: "/home/x", env: session }),
    install.envFor({ env: session, home: "/home/x" })]) {
    const hubs = Object.keys(e).filter((k) => k.startsWith("HUB_")).sort();
    assert.deepEqual(hubs.filter((k) => !["HUB_INSTALL_LOOK"].includes(k)),
      ["HUB_DELIVER_URL", "HUB_DESKTOP_E2E", "HUB_INSTALL_PROGRESS", "HUB_LANG"]);   // the app's own knobs, the person's language
    assert.equal(e.HOME, "/home/x");
  }
});

test("run: a fixed list of words, no shell, the result with the end of the output", async () => {
  const calls = [];
  const execute = (bin, words, opts, cb) => {
    calls.push({ bin, words, opts });
    cb(null, "done\n", "");
  };
  const entry = { name: "maps", state: "/s/maps" };
  const locate = () => "/home/x/.local/bin/hub-maps";
  for (const verb of ["restart", "off", "on"]) {
    const r = await hubcmd.run(verb, entry, { execute, locate, home: "/home/x", env: {} });
    assert.deepEqual(r, { ok: true, code: 0, message: "done" });
  }
  assert.deepEqual(calls.map((c) => c.words), [["restart"], ["off"], ["on"]]);
  assert.ok(calls.every((c) => c.bin === "/home/x/.local/bin/hub-maps" && c.opts.timeout > 0 && !("shell" in c.opts)));
  // a verb not in the list never reaches a command
  for (const verb of ["update", "uninstall --purge", "restart; rm -rf ~", "", undefined, "__proto__", "constructor"]) {
    const r = await hubcmd.run(verb, entry, { execute, locate });
    assert.equal(r.ok, false, String(verb));
  }
  assert.equal(calls.length, 3);
});

test("run: Remove the hub is `hub uninstall`, its typed confirmation the app's sheets, the data only by purge", async () => {
  const calls = [];
  const execute = (bin, words, opts, cb) => {
    calls.push({ bin, words, opts });
    cb(null, "", "");
  };
  const entry = { name: "main", state: "/home/x/.hub-core" };
  for (const verb of ["uninstall", "purge"]) await hubcmd.run(verb, entry, { execute, locate: () => "/home/x/.local/bin/hub", home: "/home/x", env: {} });
  assert.deepEqual(calls.map((c) => c.words), [["uninstall", "--yes"], ["uninstall", "--purge", "--yes"]]);
  assert.ok(calls.every((c) => c.opts.timeout >= 300000));   // it stops the hub and takes environments away
});

test("run: a failing command says why, a missing one says it is missing", async () => {
  const fail = (bin, words, opts, cb) => cb(Object.assign(new Error("x"), { code: 3 }), "", "no such hub: maps\n");
  const r = await hubcmd.run("off", { name: "maps", state: "/s" }, { execute: fail, locate: () => "/b/hub-maps" });
  assert.deepEqual(r, { ok: false, code: 3, message: "no such hub: maps" });
  const gone = await hubcmd.run("restart", { name: "maps", state: "/s" }, { execute: () => assert.fail("must not run"), locate: () => null });
  assert.equal(gone.ok, false);
  assert.equal(gone.code, null);
  assert.match(gone.message, /^no command hub-maps/);
  const long = await hubcmd.run("on", { name: "main", state: "/s" }, { execute: (b, w, o, cb) => cb(new Error("e"), "", "x".repeat(5000)), locate: () => "/b/hub" });
  assert.equal(long.message.length, 400);
});

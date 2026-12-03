import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { test } from "node:test";

import * as update from "../src/update.mjs";

const TEAM = { url: "https://deliver.example.test", key: "a-build-key-0123456789", sign: "developer-id" };
const doc = (desktop) => ({ channels: {}, desktop });
const DESK = { version: "1.3.0", desktop_min: "1.0.0", notes: { en: "New things", el: "Νέα" },
  builds: { "mac-arm64": {}, "mac-x64": {} } };

test("versions are compared as numbers", () => {
  assert.equal(update.newer("1.10.0", "1.9.9"), true);
  assert.equal(update.newer("1.2.0", "1.2.0"), false);
  assert.equal(update.newer("1.2.0", "1.3.0"), false);
  assert.equal(update.newer("1.2.0-beta", "1.0.0"), false);   // not a release's
  assert.equal(update.platformOf("arm64"), "mac-arm64");
  assert.equal(update.platformOf("x64"), "mac-x64");
});

test("the build's source: the team's server and key, or the open build's pages; anything else is none", () => {
  const read = (v) => () => JSON.stringify(v);
  assert.deepEqual(update.source("/x", read({ url: "https://deliver.example.test/", key: TEAM.key, sign: "developer-id" })), TEAM);
  assert.equal(update.source("/x", read({ url: "https://d.example.test", key: TEAM.key })).sign, "adhoc");
  assert.deepEqual(update.source("/x", read({ pages: "https://example.github.io/hub" })), { pages: "https://example.github.io/hub" });
  for (const bad of [{ url: "http://deliver.example.test", key: TEAM.key }, { url: TEAM.url, key: "short" }, { url: TEAM.url },
    { pages: "javascript:alert(1)" }, null, "x"]) {
    assert.equal(update.source("/x", read(bad)), null, JSON.stringify(bad));
  }
  assert.equal(update.source("/x", () => { throw new Error("no file"); }), null);
  assert.equal(update.feed(TEAM, "mac-x64"), "https://deliver.example.test/v1/desktop/mac-x64/feed.json");
  assert.equal(update.dmg(TEAM, "mac-arm64"), `https://deliver.example.test/i/${TEAM.key}/Hub-mac-arm64.dmg`);
});

test("what to offer: a newer release by Squirrel where the app can replace itself, else its .dmg or page", () => {
  const base = { doc: doc(DESK), version: "1.2.0", platform: "mac-arm64", src: TEAM, writable: true };
  assert.deepEqual(update.offer(base), { latest: "1.3.0", notes: "New things", min: "1.0.0", below: false, how: "squirrel", why: null });
  assert.equal(update.offer({ ...base, lang: "el" }).notes, "Νέα");
  assert.equal(update.offer({ ...base, writable: false }).how, "dmg");
  assert.equal(update.offer({ ...base, writable: false }).why, "rights");
  assert.equal(update.offer({ ...base, src: { ...TEAM, sign: "adhoc" } }).why, "adhoc");
  assert.equal(update.offer({ ...base, src: { pages: "https://example.github.io/hub" } }).how, "page");
  assert.equal(update.offer({ ...base, version: "1.3.0" }), null);                       // up to date
  assert.equal(update.offer({ ...base, platform: "mac-x64", doc: doc({ ...DESK, builds: { "mac-arm64": {} } }) }), null);
  assert.equal(update.offer({ ...base, doc: { channels: {} } }), null);
});

test("below the minimum: the delivery server's or a hub's (hello), the higher of them", () => {
  const base = { doc: doc({ ...DESK, desktop_min: "1.1.0" }), version: "1.3.0", platform: "mac-arm64", src: TEAM, writable: true };
  assert.equal(update.offer(base), null);
  const got = update.offer({ ...base, version: "1.0.5" });
  assert.equal(got.below, true);
  assert.equal(got.min, "1.1.0");
  const hub = update.offer({ ...base, hubMins: ["1.4.0", null, "x"] });
  assert.deepEqual([hub.below, hub.min, hub.latest], [true, "1.4.0", null]);   // nothing newer to take: the .dmg page says so
});

class FakeUpdater extends EventEmitter {
  constructor() { super(); this.calls = []; }
  setFeedURL(o) { this.calls.push(["feed", o]); }
  checkForUpdates() { this.calls.push(["check"]); }
  quitAndInstall() { this.calls.push(["install"]); }
}

function make(over = {}) {
  const seen = { opened: [], notified: [], fetched: [] };
  const up = new FakeUpdater();
  const u = new update.Updater({
    src: TEAM, version: "1.2.0", platform: "mac-arm64", appPath: "/Applications/Hub.app", writable: () => true,
    fetch: async (url, opts) => { seen.fetched.push([url, opts]); return { ok: true, json: async () => doc(DESK) }; },
    autoUpdater: up, openExternal: (u2) => seen.opened.push(u2), notify: (o) => seen.notified.push(o.latest), ...over });
  return { u, up, seen };
}

test("a check asks releases.json with the build key and tells a new version once", async () => {
  const { u, seen } = make();
  assert.equal((await u.check()).version, "1.3.0");
  const [url, opts] = seen.fetched[0];
  assert.equal(url, "https://deliver.example.test/v1/releases.json");
  assert.deepEqual(opts.headers, { Authorization: `Bearer ${TEAM.key}` });
  assert.ok(opts.signal instanceof AbortSignal);   // a check never waits forever
  await u.check();
  assert.deepEqual(seen.notified, ["1.3.0"]);
  assert.equal(u.view().state, "available");
});

test("Update Hub: Squirrel with the feed and the key, then the restart; an error leaves the .dmg", async () => {
  const { u, up, seen } = make();
  await u.check();
  u.install();
  assert.deepEqual(up.calls[0], ["feed", { url: "https://deliver.example.test/v1/desktop/mac-arm64/feed.json",
    headers: { Authorization: `Bearer ${TEAM.key}` }, serverType: "json" }]);
  assert.equal(u.view().state, "downloading");
  u.install();                                         // a second press while it downloads: nothing more
  assert.equal(up.calls.filter((c) => c[0] === "check").length, 1);
  up.emit("update-downloaded");
  assert.deepEqual(up.calls.at(-1), ["install"]);
  assert.equal(u.view().state, "ready");
  const other = make();
  await other.u.check();
  other.u.install();
  other.up.emit("error", new Error("Code signature did not match"));
  assert.equal(other.u.view().state, "error");
  other.u.download();
  assert.deepEqual(other.seen.opened, [`https://deliver.example.test/i/${TEAM.key}/Hub-mac-arm64.dmg`]);
  assert.deepEqual(seen.opened, []);
});

test("the download done: the app is told it quits for real before Squirrel restarts it", async () => {
  const order = [];
  const { u, up } = make({ beforeInstall: () => order.push("quitting") });
  up.quitAndInstall = () => order.push("quitAndInstall");
  await u.check();
  u.install();
  up.emit("update-downloaded");
  assert.deepEqual(order, ["quitting", "quitAndInstall"]);
});

test("below the minimum with nothing newer published: the press says so — no Squirrel, no .dmg of the same app", async () => {
  const told = [];
  const { u, up, seen } = make({ version: "1.3.0", hubMins: () => ["1.4.0"], noRelease: (v) => told.push(v.min) });
  const v = await u.check();
  assert.deepEqual([v.state, v.below, v.version, v.how], ["available", true, null, "squirrel"]);
  u.install();
  assert.deepEqual(up.calls, []);
  assert.deepEqual(seen.opened, []);
  assert.deepEqual(told, ["1.4.0"]);
});

test("a failed install gives the app back its windows; a failed check keeps what was offered", async () => {
  const order = [];
  const { u, up } = make({ beforeInstall: () => order.push("quitting"), installFailed: () => order.push("staying") });
  up.quitAndInstall = () => up.emit("error", new Error("could not move the new app into place"));
  await u.check();
  u.install();
  up.emit("update-downloaded");
  assert.deepEqual(order, ["quitting", "staying"]);
  assert.equal(u.view().state, "error");
  const later = make();
  await later.u.check();
  later.u.d.fetch = async () => ({ ok: false, status: 502 });
  assert.equal((await later.u.check()).state, "available");   // the menu goes on offering 1.3.0
  assert.equal(later.u.view().version, "1.3.0");
});

test("a check that gets no answer gives up; asked from the menu, it answers either way", async () => {
  const answers = [];
  const hung = make({ timeoutMs: 50, answered: (v) => answers.push([v.state, !!v.error]),
    fetch: (url, opts) => new Promise((res, rej) => opts.signal.addEventListener("abort", () => rej(opts.signal.reason))) });
  assert.equal((await hung.u.check({ quiet: false })).state, "idle");
  const fresh = make({ version: "1.3.0", answered: (v) => answers.push([v.state, !!v.error]) });
  await fresh.u.check({ quiet: false });
  await fresh.u.check();                                // the timer's: no answer
  assert.deepEqual(answers, [["idle", true], ["idle", false]]);
});

test("where Squirrel cannot replace the app the press opens the .dmg; a failed check is quiet", async () => {
  const { u, up, seen } = make({ writable: () => false });
  await u.check();
  u.install();
  assert.deepEqual(up.calls, []);
  assert.deepEqual(seen.opened, [`https://deliver.example.test/i/${TEAM.key}/Hub-mac-arm64.dmg`]);
  const down = make({ fetch: async () => ({ ok: false, status: 503 }) });
  assert.equal((await down.u.check()).state, "idle");
  assert.match(down.u.error, /503/);   // kept, said only when the check was asked from the menu
  assert.equal((await make({ src: null }).u.check()).state, "idle");   // no source: no request at all
});

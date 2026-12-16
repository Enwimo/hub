import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { test } from "node:test";

import * as update from "../src/update.mjs";

const SIGNED = { repo: "example/hub", sign: "developer-id" };
const ADHOC = { repo: "example/hub", sign: "adhoc" };
const DL = "https://github.com/example/hub/releases/download";

// a release of GitHub's list as its API gives it
function release(tag, { files, draft = false, body = "New things", plats = ["mac-arm64", "mac-x64"], feed = true } = {}) {
  const v = tag.replace(/^desktop-v/, "");
  const names = files || plats.flatMap((p) => [`Hub-${v}-${p}.dmg`, `Hub-${v}-${p}.dmg.sha256`, `Hub-${v}-${p}.zip`,
    `Hub-${v}-${p}.zip.sha256`, ...(feed ? [`Hub-${v}-${p}.feed.json`] : [])]);
  return { tag_name: tag, draft, prerelease: true, body, html_url: `https://github.com/example/hub/releases/tag/${tag}`,
    assets: names.map((n) => ({ name: n, state: "uploaded", browser_download_url: `${DL}/${tag}/${n}` })) };
}

const feedOf = (v, plat = "mac-arm64") => ({ currentRelease: v, releases: [{ version: v,
  updateTo: { version: v, name: `Hub ${v}`, notes: "", pub_date: "2026-12-06T00:00:00Z", url: `${DL}/desktop-v${v}/Hub-${v}-${plat}.zip` } }] });

const core = (n) => Array.from({ length: n }, (_, i) => ({ tag_name: `v1.${i}.0`, draft: false, assets: [] }));

test("versions are compared as numbers", () => {
  assert.equal(update.newer("1.10.0", "1.9.9"), true);
  assert.equal(update.newer("1.2.0", "1.2.0"), false);
  assert.equal(update.newer("1.2.0", "1.3.0"), false);
  assert.equal(update.newer("1.2.0-beta", "1.0.0"), false);   // not a release's
  // the alpha lives on 0.x.y (the first release is 0.1.0): numbers there too
  assert.equal(update.newer("0.1.1", "0.1.0"), true);
  assert.equal(update.newer("0.10.0", "0.9.9"), true);
  assert.equal(update.newer("0.1.0", "0.1.0"), false);
  assert.equal(update.newer("1.0.0", "0.99.0"), true);
  assert.deepEqual(update.candidates([release("desktop-v0.1.1"), release("desktop-v0.1.0")],
    { version: "0.1.0", platform: "mac-arm64", sign: "developer-id" }).map((c) => c.version), ["0.1.1"]);
  assert.equal(update.offer({ cand: null, version: "0.1.0", src: SIGNED, writable: true, hubMins: ["0.2.0"] }).below, true);
  assert.equal(update.platformOf("arm64"), "mac-arm64");
  assert.equal(update.platformOf("x64"), "mac-x64");
});

test("the build's source: a GitHub repository and the signature; another list address only for a check build on this machine", () => {
  const read = (v) => () => JSON.stringify(v);
  assert.deepEqual(update.source("/x", read(SIGNED)), SIGNED);
  assert.deepEqual(update.source("/x", read({ repo: "example/hub" })), ADHOC);
  assert.deepEqual(update.source("/x", read({ ...ADHOC, check: true, api: "http://127.0.0.1:8123/" })), { ...ADHOC, api: "http://127.0.0.1:8123" });
  assert.deepEqual(update.source("/x", read({ ...ADHOC, api: "http://127.0.0.1:8123" })), ADHOC);   // not a check build
  assert.deepEqual(update.source("/x", read({ ...ADHOC, check: true, api: "https://evil.example.test" })), ADHOC);
  // what the delivery server's builds carried is no source any more
  for (const bad of [{ url: "https://deliver.example.test", key: "a-build-key-0123456789" }, { repo: "a/b/c" },
    { repo: "javascript:alert(1)" }, { pages: "https://example.github.io/hub" }, null, "x"]) {
    assert.equal(update.source("/x", read(bad)), null, JSON.stringify(bad));
  }
  assert.equal(update.source("/x", () => { throw new Error("no file"); }), null);
  assert.equal(update.listUrl(SIGNED, 2), "https://api.github.com/repos/example/hub/releases?per_page=100&page=2");
  assert.equal(update.releasesPage(SIGNED), "https://github.com/example/hub/releases");
});

test("the candidates: the app's own tags above this version, complete for this platform, newest first", () => {
  const list = [release("desktop-v1.3.0"), release("v1.13.0"), release("desktop-v1.4.0", { draft: true }),
    release("desktop-v1.2.5"), release("desktop-v1.1.0"), release("desktop-v1.3.1-beta"), release("desktop-v1.10.0", { plats: ["mac-x64"] })];
  const got = update.candidates(list, { version: "1.2.0", platform: "mac-arm64", sign: "developer-id" });
  assert.deepEqual(got.map((c) => c.version), ["1.3.0", "1.2.5"]);
  assert.deepEqual(got[0], { version: "1.3.0", notes: "New things", page: "https://github.com/example/hub/releases/tag/desktop-v1.3.0",
    dmg: `${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.dmg`, zip: `${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.zip`,
    feed: `${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.feed.json` });
  assert.deepEqual(update.candidates(list, { version: "1.2.0", platform: "mac-x64", sign: "developer-id" }).map((c) => c.version),
    ["1.10.0", "1.3.0", "1.2.5"]);
  // files still going up: no .sha256 yet, or an asset not finished — not there yet
  const partial = release("desktop-v1.3.0", { files: ["Hub-1.3.0-mac-arm64.dmg", "Hub-1.3.0-mac-arm64.zip", "Hub-1.3.0-mac-arm64.feed.json"] });
  assert.deepEqual(update.candidates([partial], { version: "1.2.0", platform: "mac-arm64", sign: "developer-id" }), []);
  const starter = release("desktop-v1.3.0");
  starter.assets[0].state = "starter";
  assert.deepEqual(update.candidates([starter], { version: "1.2.0", platform: "mac-arm64", sign: "developer-id" }), []);
  // no feed: enough for an app that downloads its .dmg, not for one Squirrel replaces
  const nofeed = [release("desktop-v1.3.0", { feed: false })];
  assert.deepEqual(update.candidates(nofeed, { version: "1.2.0", platform: "mac-arm64", sign: "developer-id" }), []);
  assert.equal(update.candidates(nofeed, { version: "1.2.0", platform: "mac-arm64", sign: "adhoc" })[0].feed, null);
  assert.deepEqual(update.candidates(null, { version: "1.2.0", platform: "mac-arm64", sign: "adhoc" }), []);
});

test("a feed is the release's own: its version and its zip", () => {
  const [c] = update.candidates([release("desktop-v1.3.0")], { version: "1.2.0", platform: "mac-arm64", sign: "developer-id" });
  assert.equal(update.feedOk(feedOf("1.3.0"), c), true);
  assert.equal(update.feedOk(feedOf("1.2.9"), c), false);
  assert.equal(update.feedOk(feedOf("1.3.0", "mac-x64"), c), false);
  assert.equal(update.feedOk({ ...feedOf("1.3.0"), currentRelease: "1.4.0" }, c), false);
  assert.equal(update.feedOk(null, c), false);
});

test("waiting after a refusal: Retry-After as GitHub says it, else the spent limit's reset, else a minute doubling up to six hours", () => {
  const now = 1_000_000_000_000;
  assert.equal(update.waitAfter({ "retry-after": "120" }, now, 1), 120_000);
  assert.equal(update.waitAfter(new Headers({ "x-ratelimit-remaining": "0", "x-ratelimit-reset": String(now / 1000 + 900) }), now, 1), 900_000);
  assert.equal(update.waitAfter({ "x-ratelimit-remaining": "5", "x-ratelimit-reset": String(now / 1000 + 900) }, now, 1), 60_000);
  assert.equal(update.waitAfter({}, now, 3), 240_000);
  assert.equal(update.waitAfter({}, now, 30), update.EVERY_MS);
  assert.equal(update.waitAfter({ "retry-after": "28800" }, now, 1), 28_800_000);      // eight hours: kept, not cut to six
  assert.equal(update.waitAfter({ "retry-after": "999999" }, now, 1), 86_400_000);    // a day at most
});

test("what to offer: Squirrel for a Developer ID app that can replace itself, else the release's .dmg", () => {
  const [c] = update.candidates([release("desktop-v1.3.0")], { version: "1.2.0", platform: "mac-arm64", sign: "developer-id" });
  const base = { cand: c, version: "1.2.0", src: SIGNED, writable: true };
  assert.deepEqual(update.offer(base), { latest: "1.3.0", notes: "New things", min: null, below: false, how: "squirrel", why: null,
    dmg: c.dmg, zip: c.zip, feed: c.feed, page: c.page });
  assert.deepEqual([update.offer({ ...base, writable: false }).how, update.offer({ ...base, writable: false }).why], ["dmg", "rights"]);
  assert.deepEqual([update.offer({ ...base, src: ADHOC }).how, update.offer({ ...base, src: ADHOC }).why], ["dmg", "adhoc"]);
  assert.equal(update.offer({ ...base, cand: null }), null);   // nothing newer
});

test("below a hub's floor (hello's desktop_min): the higher of them; nothing newer — the releases page", () => {
  const got = update.offer({ cand: null, version: "1.3.0", src: SIGNED, writable: true, hubMins: ["1.4.0", null, "x", "1.2.0"] });
  assert.deepEqual([got.below, got.min, got.latest, got.page], [true, "1.4.0", null, "https://github.com/example/hub/releases"]);
  assert.equal(update.offer({ cand: null, version: "1.4.0", src: SIGNED, writable: true, hubMins: ["1.4.0"] }), null);
});

class FakeUpdater extends EventEmitter {
  constructor() { super(); this.calls = []; }
  setFeedURL(o) { this.calls.push(["feed", o]); }
  checkForUpdates() { this.calls.push(["check"]); }
  quitAndInstall() { this.calls.push(["install"]); }
}

const answer = (body, status = 200, headers = {}) => ({ ok: status >= 200 && status < 300, status, headers: new Headers(headers),
  json: async () => body });

// pages: the list GitHub gives, page by page; feeds: url -> its body
function make(over = {}, { pages = [[release("desktop-v1.3.0"), ...core(3)]], feeds } = {}) {
  const seen = { opened: [], notified: [], fetched: [] };
  const up = new FakeUpdater();
  const feedMap = feeds || { [`${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.feed.json`]: feedOf("1.3.0") };
  const u = new update.Updater({
    src: SIGNED, version: "1.2.0", platform: "mac-arm64", appPath: "/Applications/Hub.app", writable: () => true,
    fetch: async (url, opts) => {
      seen.fetched.push([url, opts]);
      const m = /[?&]page=(\d+)/.exec(url);
      if (url.startsWith(update.API)) return answer(pages[Number(m[1]) - 1] || []);
      return url in feedMap ? answer(feedMap[url]) : answer(null, 404);
    },
    autoUpdater: up, openExternal: (u2) => seen.opened.push(u2), notify: (o) => seen.notified.push(o.latest), ...over });
  return { u, up, seen };
}

test("a check reads GitHub's list without a key and the release's feed, and tells a new version once", async () => {
  const { u, seen } = make();
  assert.equal((await u.check()).version, "1.3.0");
  const [url, opts] = seen.fetched[0];
  assert.equal(url, "https://api.github.com/repos/example/hub/releases?per_page=100&page=1");
  assert.deepEqual(opts.headers, { Accept: "application/vnd.github+json" });   // no key: the list is public
  assert.ok(opts.signal instanceof AbortSignal);   // a check never waits forever
  assert.equal(seen.fetched[1][0], `${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.feed.json`);
  await u.check();
  assert.deepEqual(seen.notified, ["1.3.0"]);
  assert.equal(u.view().state, "available");
});

test("the app's release behind a full page of the core's: the next page is read; a page with one ends the reading", async () => {
  const { u, seen } = make({}, { pages: [core(100), [release("desktop-v1.3.0"), ...core(99)], [release("desktop-v1.4.0")]] });
  assert.equal((await u.check()).version, "1.3.0");
  assert.deepEqual(seen.fetched.filter(([x]) => x.startsWith(update.API)).length, 2);
  const none = make({}, { pages: Array.from({ length: 9 }, () => core(100)) });
  assert.equal((await none.u.check()).state, "idle");
  assert.equal(none.seen.fetched.length, update.PAGES);   // at most five pages
});

test("a release still going up on a full first page does not hide the one behind it; an older one of the app ends the reading", async () => {
  const going = release("desktop-v1.4.0", { files: ["Hub-1.4.0-mac-arm64.dmg"] });
  const { u, seen } = make({}, { pages: [[going, ...core(99)], [release("desktop-v1.3.0"), ...core(99)]] });
  assert.equal((await u.check()).version, "1.3.0");
  assert.equal(seen.fetched.filter(([x]) => x.startsWith(update.API)).length, 2);
  const older = make({}, { pages: [[release("desktop-v1.1.0"), ...core(99)], [release("desktop-v1.3.0")]] });
  assert.equal((await older.u.check()).state, "idle");                     // 1.1.0 is below 1.2.0: the rest is older
  assert.equal(older.seen.fetched.length, 1);
});

test("a feed that cannot be read is a failed check, not 'up to date'", async () => {
  const { u } = make({}, { feeds: {} });
  u.d.fetch = async (url) => (url.startsWith(update.API) ? answer([release("desktop-v1.3.0")]) : answer(null, 503));
  const answers = [];
  u.d.answered = (v) => answers.push(v.error);
  await u.check({ quiet: false });
  assert.match(answers[0], /the feed of 1\.3\.0: HTTP 503/);
});

test("Update Hub reads the feed once more: one that no longer names the offered release is not handed to Squirrel", async () => {
  const feeds = { [`${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.feed.json`]: feedOf("1.3.0") };
  const { u, up } = make({}, { feeds });
  await u.check();
  feeds[`${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.feed.json`] = feedOf("1.4.0");   // changed between the check and the press
  await u.install();
  assert.deepEqual(up.calls, []);
  assert.equal(u.view().state, "error");                                    // the menu offers the .dmg
  assert.match(u.error, /no longer names it/);
});

test("a release whose feed is not its own is skipped for the next one that is", async () => {
  const pages = [[release("desktop-v1.4.0"), release("desktop-v1.3.0")]];
  const feeds = { [`${DL}/desktop-v1.4.0/Hub-1.4.0-mac-arm64.feed.json`]: feedOf("1.3.0"),
    [`${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.feed.json`]: feedOf("1.3.0") };
  assert.equal((await make({}, { pages, feeds }).u.check()).version, "1.3.0");
  assert.equal((await make({}, { pages, feeds: {} }).u.check()).state, "idle");
  const adhoc = make({ src: ADHOC }, { pages, feeds: {} });   // an app that downloads its .dmg reads no feed
  assert.equal((await adhoc.u.check()).version, "1.4.0");
  assert.equal(adhoc.seen.fetched.length, 1);
});

test("Update Hub: Squirrel with the release's feed, then the restart; an error leaves the .dmg", async () => {
  const { u, up, seen } = make();
  await u.check();
  await u.install();
  assert.deepEqual(up.calls[0], ["feed", { url: `${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.feed.json`, serverType: "json" }]);
  assert.equal(u.view().state, "downloading");
  await u.install();                                         // a second press while it downloads: nothing more
  assert.equal(up.calls.filter((c) => c[0] === "check").length, 1);
  up.emit("update-downloaded");
  assert.deepEqual(up.calls.at(-1), ["install"]);
  assert.equal(u.view().state, "ready");
  const other = make();
  await other.u.check();
  await other.u.install();
  other.up.emit("error", new Error("Code signature did not match"));
  assert.equal(other.u.view().state, "error");
  other.u.download();
  assert.deepEqual(other.seen.opened, [`${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.dmg`]);
  assert.deepEqual(seen.opened, []);
});

test("the download done: the app is told it quits for real before Squirrel restarts it", async () => {
  const order = [];
  const { u, up } = make({ beforeInstall: () => order.push("quitting") });
  up.quitAndInstall = () => order.push("quitAndInstall");
  await u.check();
  await u.install();
  up.emit("update-downloaded");
  assert.deepEqual(order, ["quitting", "quitAndInstall"]);
});

test("below the minimum with nothing newer published: the press says so — no Squirrel, no .dmg of the same app", async () => {
  const told = [];
  const { u, up, seen } = make({ version: "1.3.0", hubMins: () => ["1.4.0"], noRelease: (v) => told.push(v.min) });
  const v = await u.check();
  assert.deepEqual([v.state, v.below, v.version], ["available", true, null]);
  await u.install();
  assert.deepEqual(up.calls, []);
  assert.deepEqual(seen.opened, []);
  assert.deepEqual(told, ["1.4.0"]);
});

test("a failed install gives the app back its windows; a failed check keeps what was offered", async () => {
  const order = [];
  const { u, up } = make({ beforeInstall: () => order.push("quitting"), installFailed: () => order.push("staying") });
  up.quitAndInstall = () => up.emit("error", new Error("could not move the new app into place"));
  await u.check();
  await u.install();
  up.emit("update-downloaded");
  assert.deepEqual(order, ["quitting", "staying"]);
  assert.equal(u.view().state, "error");
  const later = make();
  await later.u.check();
  later.u.d.fetch = async () => answer(null, 502);
  assert.equal((await later.u.check()).state, "available");   // the menu goes on offering 1.3.0
  assert.equal(later.u.view().version, "1.3.0");
});

test("GitHub's refusal: no request until the wait is over, a check from the menu says until when", async () => {
  let now = 1_000_000_000_000;
  const answers = [];
  const { u, seen } = make({ now: () => now, answered: (v) => answers.push(v.error) });
  u.d.fetch = async (url, opts) => { seen.fetched.push([url, opts]); return answer({ message: "rate limit" }, 403, { "retry-after": "600" }); };
  assert.equal((await u.check()).state, "idle");
  assert.match(u.error, /wait until/);
  now += 5 * 60 * 1000;
  await u.check({ quiet: false });                      // from the menu, during the wait: nothing sent
  assert.equal(seen.fetched.length, 1);
  assert.match(answers[0], /GitHub asks to wait until \d\d:\d\d UTC/);
  now += 6 * 60 * 1000;
  u.d.fetch = async (url, opts) => { seen.fetched.push([url, opts]); return answer({}, 429); };
  await u.check();                                       // over: asked again; no word of how long — a minute
  assert.equal(seen.fetched.length, 2);
  assert.equal(u.blockedUntil, now + 60_000);
  now += 61_000;
  await u.check();
  assert.equal(u.blockedUntil, now + 120_000);           // twice as long the next time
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

test("where Squirrel cannot replace the app the press opens the release's .dmg; a failed check is quiet", async () => {
  const { u, up, seen } = make({ writable: () => false });
  await u.check();
  await u.install();
  assert.deepEqual(up.calls, []);
  assert.deepEqual(seen.opened, [`${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.dmg`]);
  const adhoc = make({ src: ADHOC });
  await adhoc.u.check();
  await adhoc.u.install();
  assert.deepEqual([adhoc.up.calls, adhoc.seen.opened], [[], [`${DL}/desktop-v1.3.0/Hub-1.3.0-mac-arm64.dmg`]]);
  const down = make({ fetch: async () => answer(null, 503) });
  assert.equal((await down.u.check()).state, "idle");
  assert.match(down.u.error, /503/);   // kept, said only when the check was asked from the menu
  assert.equal((await make({ src: null }).u.check()).state, "idle");   // no source: no request at all
});

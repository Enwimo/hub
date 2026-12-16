import assert from "node:assert/strict";
import { test } from "node:test";

import * as share from "../src/screenshare.mjs";
import * as ui from "../src/ui.mjs";

const HUB = { web: "http://127.0.0.1:8787", files: "http://127.0.0.1:8788" };
const ask = (over = {}) => ({
  frame: { parent: null, url: "http://127.0.0.1:8787/" }, securityOrigin: "http://127.0.0.1:8787", videoRequested: true, audioRequested: false, ...over,
});

test("who may ask for the screen: the hub's main frame, on its own origin, for video", () => {
  assert.equal(share.askOk(ask(), HUB), true);
  assert.equal(share.askOk(ask({ audioRequested: true }), HUB), true);                               // sound asked too: the picker still gives video only
  assert.equal(share.askOk(ask({ frame: { parent: {}, url: "http://127.0.0.1:8787/" } }), HUB), false);   // a nested frame
  assert.equal(share.askOk(ask({ frame: null }), HUB), false);                                       // the frame is gone
  assert.equal(share.askOk(ask({ frame: { parent: undefined, url: "http://127.0.0.1:8787/" } }), HUB), false);
  assert.equal(share.askOk(ask({ frame: { parent: null, url: "http://127.0.0.1:8788/" } }), HUB), false);   // "Files", not the page
  assert.equal(share.askOk(ask({ frame: { parent: null, url: "https://example.test/" }, securityOrigin: "https://example.test" }), HUB), false);
  assert.equal(share.askOk(ask({ securityOrigin: "https://example.test" }), HUB), false);            // the frame and the origin disagree
  assert.equal(share.askOk(ask({ frame: { parent: null, url: "hubapp://settings/" } }), HUB), false);
  assert.equal(share.askOk(ask({ videoRequested: false }), HUB), false);
  assert.equal(share.askOk(ask({ frame: { parent: null } }), HUB), false);
  assert.equal(share.askOk(null, HUB), false);
  assert.equal(share.askOk(ask(), null), false);
  assert.equal(share.askOk(ask(), {}), false);
});

test("what the system says about the right: granted, denied (also a profile's restriction), unknown", () => {
  assert.equal(share.accessOf("granted"), "granted");
  assert.equal(share.accessOf("denied"), "denied");
  assert.equal(share.accessOf("restricted"), "denied");
  for (const v of ["not-determined", "unknown", "", undefined, null, 3]) assert.equal(share.accessOf(v), "unknown", String(v));
});

const img = (data) => ({ isEmpty: () => !data, toDataURL: () => data });
test("the sources as the picker shows them: screens and windows, no own window, clean names, pictures only as png data", () => {
  const png = "data:image/png;base64,iVBORw0KGgo=";
  const out = share.describe([
    { id: "screen:0:0", name: "Entire screen", thumbnail: img(png) },
    { id: "window:42:0", name: "Notes\n\u0007 draft", thumbnail: img(png) },
    { id: "window:99:0", name: "the picker itself", thumbnail: img(png) },
    { id: "tab:1", name: "not a screen", thumbnail: img(png) },
    { id: "window:7:0", name: "x".repeat(500), thumbnail: img("javascript:alert(1)") },
    { id: "screen:1:0", name: "Second", thumbnail: img("") },
    { id: 5, name: "bad" }, null,
  ], ["window:99:0"]);
  assert.deepEqual(out.map((s) => [s.id, s.kind, s.thumb ? "png" : ""]),
    [["screen:0:0", "screen", "png"], ["window:42:0", "window", "png"], ["window:7:0", "window", ""], ["screen:1:0", "screen", ""]]);
  assert.equal(out[1].name, "Notes   draft");
  assert.equal(out[2].name.length, 200);
  assert.deepEqual(share.describe(null), []);
});

function make({ status = "granted", sources = [{ id: "screen:0:0", name: "Screen", kind: "screen", thumb: "" }, { id: "window:1:0", name: "Win", kind: "window", thumb: "" }], listed = () => {} } = {}) {
  const calls = { settings: 0, list: 0 };
  const state = { status, sources };
  const s = new share.Share({
    who: "Maps",
    access: () => state.status,
    list: async () => { calls.list++; listed(state); return state.sources; },
    settings: () => { calls.settings++; },
  });
  return { s, calls, state };
}

test("a share: the picker shows the sources, one chosen id answers, once", async () => {
  const { s } = make();
  const v = await s.view();
  assert.equal(v.state, "ready");
  assert.equal(v.who, "Maps");
  assert.equal(v.sources.length, 2);
  assert.equal(s.choose("screen:0:0"), true);
  assert.deepEqual(await s.done, { id: "screen:0:0", name: "Screen" });
  assert.equal(s.choose("window:1:0"), false);   // answered already
  assert.equal(s.finished, true);
  assert.equal((await s.view()).state, "gone");
});

test("an id the picker did not offer is refused and the ask stays open", async () => {
  const { s } = make();
  await s.view();
  for (const id of ["screen:9:9", "", undefined, null, 5, {}, "window:1:0 "]) assert.equal(s.choose(id), false, String(id));
  assert.equal(s.finished, false);
  assert.equal(s.choose("window:1:0"), true);
  assert.equal((await s.done).id, "window:1:0");
});

test("nothing is chosen before the picker has looked: the list is what was offered", () => {
  const { s } = make();
  assert.equal(s.choose("screen:0:0"), false);   // view() has not run
});

test("cancel answers no, and a no stays no", async () => {
  const { s } = make();
  await s.view();
  s.cancel();
  assert.equal(await s.done, null);
  assert.equal(s.choose("screen:0:0"), false);
});

test("the right is denied: the sources are asked for once (the system's question may never have come), then not again; Settings open once pressed", async () => {
  const { s, calls } = make({ status: "denied" });
  const v = await s.view();
  assert.deepEqual([v.state, v.sources.length, calls.list], ["denied", 0, 1]);
  assert.equal((await s.view()).state, "denied");
  assert.equal(calls.list, 1);
  assert.equal(s.choose("screen:0:0"), false);
  s.openSettings();
  assert.equal(calls.settings, 1);
});

test("the right asked for the first time: the system's question comes with the list; a no there shows the denied words", async () => {
  const no = make({ status: "not-determined", listed: (st) => { st.status = "denied"; } });
  const v = await no.s.view();
  assert.deepEqual([v.state, v.sources.length, no.calls.list], ["denied", 0, 1]);
  const yes = make({ status: "not-determined", listed: (st) => { st.status = "granted"; } });
  assert.equal((await yes.s.view()).state, "ready");
});

test("a right given while the picker is open: asked again, the screens come", async () => {
  const { s, state } = make({ status: "denied" });
  assert.equal((await s.view()).state, "denied");
  state.status = "granted";
  assert.equal((await s.view()).state, "ready");
  assert.equal(s.choose("screen:0:0"), true);
});

test("no screen and no window: 'none'; a list that fails is the same, not a crash", async () => {
  assert.equal((await make({ sources: [] }).s.view()).state, "none");
  const bad = new share.Share({ access: () => "granted", list: async () => { throw new Error("x"); } });
  assert.equal((await bad.view()).state, "none");
});

test("the picker closed (cancel) while the list was loading: nothing is offered afterwards", async () => {
  const { s } = make({ listed: () => s.cancel() });
  const v = await s.view();
  assert.equal(v.state, "gone");
  assert.equal(s.choose("screen:0:0"), false);
});

test("the picker's page: its controls, texts through tr, the data: pictures only on its own policy", () => {
  const tr = (k) => `[${k}]`;
  const html = ui.screenPickPage(tr, "en");
  for (const id of ['id="grid"', 'id="tabs"', 'id="share"', 'id="cancel"', 'id="denied"', 'id="settings"', 'id="none"', 'id="sub"']) assert.ok(html.includes(id), id);
  for (const key of ["title", "tab_screens", "tab_windows", "share", "cancel", "denied_title", "denied", "open_settings", "none", "loading", "grid", "kinds", "sub"]) {
    assert.ok(html.includes(`[app.screen.${key}]`), key);
  }
  assert.ok(!/<script(?![^>]*\bsrc=)/i.test(html) && !/\son[a-z]+\s*=/i.test(html) && !/style\s*=/i.test(html) && !/https?:\/\//.test(html));
  assert.match(ui.cspOf("screenpick"), /img-src 'self' data:/);
  assert.doesNotMatch(ui.cspOf("settings"), /data:/);
  assert.doesNotMatch(ui.cspOf("screenpick"), /unsafe|script-src[^;]*data:/);
  assert.equal(ui.route("hubapp://screenpick/screenpick.js", {}).file, "screenpick.js");
  assert.equal(ui.route("hubapp://screenpick/", { screenpick: () => "<x>" }).kind, "html");
});

test("two looks at once (the window came back to the front while the system's question is open) are one look", async () => {
  const { s, calls } = make({ status: "not-determined" });
  const [a, b] = await Promise.all([s.view(), s.view()]);
  assert.equal(calls.list, 1);
  assert.equal(a, b);
  assert.equal(s.choose("screen:0:0"), true);   // what both showed can be chosen
});

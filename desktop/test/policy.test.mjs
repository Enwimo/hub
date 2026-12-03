import assert from "node:assert/strict";
import { test } from "node:test";

import * as policy from "../src/policy.mjs";

const HUB = { name: "main", web: "http://127.0.0.1:8787", files: "http://127.0.0.1:8788" };

test("the browser gets only http, https and mailto, short, without a user in the address", () => {
  const ok = ["https://example.test/a?b=c", "http://example.test", "mailto:x@example.test", "https://xn--e1afmkfd.example/"];
  const bad = [
    "file:///etc/passwd", "javascript:alert(1)", "data:text/html,x", "hubapp://status", "icons8-hub://open",
    "https://user:pw@example.test/", "https://bank.example@evil.example/", "smb://host/share", "ftp://example.test",
    // this machine: the browser would give the program on that port the hub's cookie
    "http://127.0.0.1:9000/", "http://localhost:8787/", "http://[::1]:1/", "http://x.localhost/",
    "https://" + "a".repeat(policy.EXTERNAL_MAX), "not a url", "", null,
  ];
  for (const u of ok) assert.equal(policy.externalOk(u), true, u);
  for (const u of bad) assert.equal(policy.externalOk(u), false, String(u));
});

test("the top frame stays on the hub's two origins, the rest goes to the browser or nowhere", () => {
  assert.equal(policy.navigation("http://127.0.0.1:8787/#/s/maps", HUB), "allow");
  assert.equal(policy.navigation("http://127.0.0.1:8788/home/x", HUB), "allow");
  assert.equal(policy.navigation("hubapp://status/?state=down", HUB), "allow");
  assert.equal(policy.navigation("https://example.test/", HUB), "external");
  // the same host on another port, the same port by another name — not the hub
  assert.equal(policy.navigation("http://127.0.0.1:9999/", HUB), "deny");
  assert.equal(policy.navigation("http://localhost:8787/", HUB), "deny");
  assert.equal(policy.navigation("http://127.0.0.1:8787.evil.example/", HUB), "deny");
  assert.equal(policy.navigation("file:///etc/passwd", HUB), "deny");
  assert.equal(policy.navigation("javascript:alert(1)", HUB), "deny");
  // a subframe: the hub, https, about:blank; never the app's own screens, never http elsewhere
  assert.equal(policy.navigation("https://example.test/embed", HUB, { mainFrame: false }), "allow");
  assert.equal(policy.navigation("about:blank", HUB, { mainFrame: false }), "allow");
  assert.equal(policy.navigation("hubapp://status/", HUB, { mainFrame: false }), "deny");
  assert.equal(policy.navigation("http://example.test/", HUB, { mainFrame: false }), "deny");
});

test("window.open: the hub — its own child window, empty — the trampoline, the rest — the browser or nothing", () => {
  assert.equal(policy.windowOpen("http://127.0.0.1:8788/x", HUB), "child");
  assert.equal(policy.windowOpen("", HUB), "trampoline");
  assert.equal(policy.windowOpen("about:blank", HUB), "trampoline");
  assert.equal(policy.windowOpen("https://claude.example/oauth", HUB), "external");
  assert.equal(policy.windowOpen("javascript:alert(1)", HUB), "deny");
  assert.equal(policy.windowOpen("file:///tmp/x", HUB), "deny");
});

test("a loopback request is the hub's or nothing: the cookies are bound to the host, not the port", () => {
  assert.equal(policy.request("http://127.0.0.1:8787/api/stream", HUB), "hub");
  assert.equal(policy.request("http://127.0.0.1:8788/home/x/a.png", HUB), "hub");
  for (const u of ["http://127.0.0.1:9000/", "http://localhost:8787/", "http://[::1]:8787/", "http://127.0.0.2:8787/",
    "http://0.0.0.0:8787/", "ws://127.0.0.1:9229/", "http://LOCALHOST:1/", "http://localhost.:8787/",
    "http://x.localhost:5432/", "http://[::ffff:127.0.0.1]:9222/json", "http://2130706433:9000/", "http://0x7f.1:9000/",
    "http://[0:0:0:0:0:0:0:1]:8787/", "http://[::ffff:0.0.0.0]:9222/json", "http://[::7f00:1]:9222/"]) {
    assert.equal(policy.request(u, HUB), "cancel", u);
  }
  assert.equal(policy.request("https://example.test/a.png", HUB), "pass");
  assert.equal(policy.request("hubapp://status/", HUB), "pass");
  assert.equal(policy.request("devtools://devtools/x", HUB), "pass");
});

test("permissions: three kinds, only the hub's page, only its main frame, the microphone only for sound", () => {
  const page = { requestingUrl: "http://127.0.0.1:8787/", isMainFrame: true };
  assert.equal(policy.permission("notifications", page, HUB), true);
  assert.equal(policy.permission("clipboard-sanitized-write", page, HUB), true);
  assert.equal(policy.permission("media", { ...page, mediaTypes: ["audio"] }, HUB), true);
  assert.equal(policy.permission("media", { ...page, mediaTypes: ["video"] }, HUB), false);
  assert.equal(policy.permission("media", { ...page, mediaTypes: ["audio", "video"] }, HUB), false);
  assert.equal(policy.permission("media", { ...page, mediaTypes: [] }, HUB), false);
  for (const name of ["geolocation", "openExternal", "midi", "midiSysex", "hid", "serial", "usb",
    "pointerLock", "fullscreen", "clipboard-read", "idle-detection", "window-management"]) {
    assert.equal(policy.permission(name, page, HUB), false, name);
  }
  // the screen's ask is let to the app's own picker (screenshare.askOk, the picker): the main frame of the hub's page only
  assert.equal(policy.permission("display-capture", page, HUB), true);
  assert.equal(policy.permission("display-capture", { ...page, isMainFrame: false }, HUB), false);
  assert.equal(policy.permission("display-capture", { requestingUrl: "http://127.0.0.1:8788/", isMainFrame: true }, HUB), false);
  assert.equal(policy.permissionCheck("display-capture", "https://example.test", HUB), false);
  assert.equal(policy.permissionCheck("display-capture", "http://127.0.0.1:8787", HUB), false);   // asked, never "granted" to a check
  assert.equal(policy.permission("notifications", { ...page, isMainFrame: false }, HUB), false);
  assert.equal(policy.permission("notifications", { requestingUrl: "http://127.0.0.1:8788/", isMainFrame: true }, HUB), false);
  assert.equal(policy.permission("notifications", { requestingUrl: "https://example.test/", isMainFrame: true }, HUB), false);
  assert.equal(policy.permissionCheck("notifications", "http://127.0.0.1:8787", HUB), true);
  assert.equal(policy.permissionCheck("notifications", "https://example.test", HUB), false);
  assert.equal(policy.permissionCheck("geolocation", "http://127.0.0.1:8787", HUB), false);
});

test("downloads only from the hub", () => {
  assert.equal(policy.downloadOk("http://127.0.0.1:8788/home/x/report.pdf", HUB), true);
  assert.equal(policy.downloadOk("https://example.test/x.dmg", HUB), false);
});

test("a link of the app only navigates; anything odd in it is refused whole", () => {
  assert.deepEqual(policy.deepLink("icons8-hub://open"), { hub: "main", hash: "#/" });
  assert.deepEqual(policy.deepLink("icons8-hub://open?hub=maps&to=s/maps/q42"), { hub: "maps", hash: "#/s/maps/q42" });
  assert.deepEqual(policy.deepLink("icons8-hub://open?to=settings"), { hub: "main", hash: "#/settings" });
  assert.deepEqual(policy.deepLink("icons8-hub://open?to=files"), { hub: "main", hash: "#/", files: true });
  assert.deepEqual(policy.deepLink("icons8-hub://open?to=s/%CE%B1%CE%B2"), { hub: "main", hash: "#/s/%CE%B1%CE%B2" });
  const ack = "0123456789abcdef0123456789abcdef";
  assert.equal(policy.deepLink(`icons8-hub://open?ack=${ack}`).ack, ack);
  for (const u of ["icons8-hub://run?cmd=x", "icons8-hub://open?hub=Main", "icons8-hub://open?hub=../x",
    "icons8-hub://open?to=s/../../etc", "icons8-hub://open?to=s/a/b", "icons8-hub://open?to=javascript:x",
    "icons8-hub://open?ack=xyz", "https://open", "icons8-hub:open?to=s/%2F", "x"]) {
    assert.equal(policy.deepLink(u), null, u);
  }
});

test("the status screen's presses: one verb, nothing else", () => {
  assert.equal(policy.action("hubapp://action/retry"), "retry");
  // "open in the browser" of an unproven port would hand its program the hub's cookie
  assert.equal(policy.action("hubapp://action/browser"), null);
  assert.equal(policy.action("hubapp://action/quit"), null);
  assert.equal(policy.action("hubapp://status/?state=down"), null);
  assert.equal(policy.action("https://action/retry"), null);
});

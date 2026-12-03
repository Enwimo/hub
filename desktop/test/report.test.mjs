import assert from "node:assert/strict";
import { test } from "node:test";

import * as report from "../src/report.mjs";

const DSN = "https://0123456789abcdef0123456789abcdef@o1.ingest.example.test/42";

test("the DSN: Sentry's form only, its two endpoints", () => {
  const p = report.dsnParts(DSN);
  assert.deepEqual(p, { key: "0123456789abcdef0123456789abcdef", host: "o1.ingest.example.test", project: "42" });
  assert.equal(report.minidumpUrl(p), "https://o1.ingest.example.test/api/42/minidump/?sentry_key=0123456789abcdef0123456789abcdef");
  assert.match(report.envelopeUrl(p), /\/api\/42\/envelope\/\?sentry_key=0123456789abcdef0123456789abcdef&sentry_version=7$/);
  for (const bad of ["http://0123456789abcdef@h/1", "https://h/1", "https://key@h/x", "", null]) assert.equal(report.dsnParts(bad), null, String(bad));
  assert.deepEqual(report.settings("/x", () => JSON.stringify({ dsn: DSN })), { dsn: DSN, environment: "team" });
  assert.equal(report.settings("/x", () => JSON.stringify({ dsn: "x" })), null);
  assert.equal(report.settings("/x", () => { throw new Error("none"); }), null);   // the open build, a checkout
});

test("nothing of a key or of the person leaves: links, queries, bearer tokens, the home folder", () => {
  const s = report.scrub("GET https://d.example.test/i/a-build-key-0123/Hub-mac-arm64.dmg?key=k1&x=1 Bearer abc.def /home/x/maps/a.js", "/home/x");
  assert.equal(s, "GET https://d.example.test/i/-/Hub-mac-arm64.dmg?key=-&x=1 Bearer - ~/maps/a.js");
});

test("an error of the main process: one Sentry event, scrubbed, in an envelope", () => {
  const err = new Error("fetch https://d.example.test/i/secret-key/x failed");
  err.stack = `Error: x\n    at check (/home/x/app/src/update.mjs:10:5)\n    at node:internal/process:1:1`;
  const ev = report.event(err, { release: "1.2.0", environment: "team", now: 1000, id: "a".repeat(32) });
  assert.equal(ev.release, "hub-desktop@1.2.0");
  assert.equal(ev.exception.values[0].value, "fetch https://d.example.test/i/-/x failed");
  assert.deepEqual(ev.exception.values[0].stacktrace.frames.map((f) => [f.function, f.lineno, f.in_app]),
    [["?", 1, false], ["check", 10, true]]);
  const lines = report.envelope(ev, DSN).split("\n");
  assert.equal(JSON.parse(lines[0]).event_id, "a".repeat(32));
  assert.equal(JSON.parse(lines[1]).type, "event");
  assert.equal(JSON.parse(lines[1]).length, Buffer.byteLength(lines[2]));
});

test("started with a DSN: Crashpad to the minidump endpoint, errors as events, at most ten a run; without one nothing", async () => {
  const started = [], posted = [], handlers = {};
  const r = report.start({ dsn: DSN, environment: "team" }, {
    release: "1.2.0", crashReporter: { start: (o) => started.push(o) },
    fetch: async (url, o) => { posted.push([url, o.body]); return { ok: true }; }, on: (n, f) => { handlers[n] = f; } });
  assert.equal(started[0].submitURL, report.minidumpUrl(report.dsnParts(DSN)));
  assert.equal(started[0].uploadToServer, true);
  assert.deepEqual(Object.keys(handlers).sort(), ["uncaughtExceptionMonitor", "unhandledRejection"]);   // Electron's own handling stays
  for (let i = 0; i < 15; i++) handlers.uncaughtExceptionMonitor(new Error(`e${i}`));
  await new Promise((res) => setImmediate(res));
  assert.equal(posted.length, report.MAX_EVENTS);
  assert.equal(r.count(), report.MAX_EVENTS);
  assert.equal(report.start(null, { release: "1", crashReporter: { start: () => assert.fail("started") }, fetch: () => assert.fail() }), null);
  // Sentry reads a minidump's release only under its own keys
  assert.deepEqual(started[0].globalExtra, { "sentry[release]": "hub-desktop@1.2.0", "sentry[environment]": "team" });
});

test("before the app is ready nothing is sent and nothing throws; switched off, nothing leaves", async () => {
  let open;
  const ready = new Promise((res) => { open = res; });
  const posted = [], handlers = {}, uploads = [], logs = [];
  const r = report.start({ dsn: DSN, environment: "team" }, {
    release: "1.2.0", ready, enabled: true, log: (l) => logs.push(l),
    crashReporter: { start: (o) => uploads.push(o.uploadToServer), setUploadToServer: (v) => uploads.push(v) },
    fetch: (url) => { posted.push(url); throw new Error("net module can only be used after app is ready"); },
    on: (n, f) => { handlers[n] = f; } });
  handlers.unhandledRejection(new Error("early"));          // during the start: waits, no second error
  await new Promise((res) => setImmediate(res));
  assert.deepEqual(posted, []);
  open();
  await new Promise((res) => setImmediate(res));
  assert.equal(posted.length, 1);                            // then tried; its failure only logged
  assert.ok(logs.some((l) => l.includes("after app is ready")));
  r.enable(false);
  handlers.uncaughtExceptionMonitor(new Error("off"));
  await new Promise((res) => setImmediate(res));
  assert.equal(posted.length, 1);
  assert.deepEqual(uploads, [true, false]);                  // Crashpad keeps watching, its minidumps stay home
  const off = report.start({ dsn: DSN, environment: "team" }, { release: "1", enabled: false,
    crashReporter: { start: (o) => uploads.push(o.uploadToServer) }, fetch: () => assert.fail("sent"), on: () => {} });
  assert.equal(uploads.at(-1), false);
  off.send(new Error("x"));
});

import assert from "node:assert/strict";
import { test } from "node:test";

import * as csp from "../src/csp.mjs";

const HUB = { web: "http://127.0.0.1:8787", files: "http://127.0.0.1:8788" };

function directives(p) {
  return Object.fromEntries(p.split(";").map((d) => d.trim().split(/\s+/)).map(([k, ...v]) => [k, v]));
}

test("scripts only from the page itself, no inline, no eval; Files is the only other origin it reads", () => {
  const d = directives(csp.policy(HUB));
  assert.deepEqual(d["script-src"], ["'self'"]);
  assert.deepEqual(d["default-src"], ["'self'"]);
  assert.deepEqual(d["object-src"], ["'none'"]);
  assert.deepEqual(d["connect-src"], ["'self'", "http://127.0.0.1:8788"]);
  assert.deepEqual(d["frame-src"], ["'self'", "http://127.0.0.1:8788"]);
  assert.deepEqual(d["worker-src"], ["'self'"]);
  assert.deepEqual(d["report-uri"], [csp.REPORT]);
  for (const [k, v] of Object.entries(d)) {
    assert.ok(!v.includes("'unsafe-eval'"), k);
    if (k !== "style-src") assert.ok(!v.includes("'unsafe-inline'"), k);
    assert.ok(!v.includes("*"), k);
  }
  assert.deepEqual(directives(csp.policy({ web: HUB.web, files: null }))["connect-src"], ["'self'"]);
});

test("the page's inline scripts by the hashes it names, and nothing else from that header", () => {
  const h1 = "'sha256-" + "A".repeat(43) + "='";
  const h2 = "'sha256-" + "b+/9".repeat(10) + "abc='";
  assert.deepEqual(csp.hashes(`${h1} ${h2} ${h1}`), [h1, h2]);
  assert.deepEqual(csp.hashes(["'unsafe-inline' 'unsafe-eval' * https:", "'sha256-short='", "'nonce-x'"]), []);
  assert.deepEqual(csp.hashes(undefined), []);
  const got = csp.withPolicy({ "content-type": ["text/html"], "X-Hub-Script-Hashes": [`${h1} 'unsafe-inline'`],
    "content-security-policy": ["frame-ancestors 'self'"] }, HUB);
  assert.equal(got["content-security-policy"].length, 2);   // the hub's own and the app's: both hold
  assert.equal(got["content-security-policy"][0], "frame-ancestors 'self'");
  assert.deepEqual(directives(got["content-security-policy"][1])["script-src"], ["'self'", h1]);
  // a hub whose page server names no hashes (older than this): the policy only reports, the page still runs
  const old = csp.withPolicy({ "content-type": ["text/html"] }, HUB);
  assert.equal(old["Content-Security-Policy"], undefined);
  assert.deepEqual(directives(old["Content-Security-Policy-Report-Only"][0])["script-src"], ["'self'"]);
  // an empty header is a hub that names none: enforced, and its inline scripts stop
  const none = csp.withPolicy({ "X-Hub-Script-Hashes": [""] }, HUB);
  assert.deepEqual(directives(none["Content-Security-Policy"][0])["script-src"], ["'self'"]);
});

test("a report cannot forge log lines or carry a key into the log", () => {
  const v = csp.violation(JSON.stringify({ "csp-report": { "effective-directive": "script-src\nFAKE LINE",
    "blocked-uri": "inline", "source-file": "http://127.0.0.1:8787/ext/p/main.js?token=abc#x" } }));
  assert.doesNotMatch(v.directive, /\n/);
  assert.equal(v.source, "http://127.0.0.1:8787/ext/p/main.js");
  assert.equal(csp.violation("x".repeat(70000)), null);
});

test("a report names what was blocked by its origin, never a whole address with its query", () => {
  const body = JSON.stringify({ "csp-report": { "effective-directive": "script-src-elem",
    "blocked-uri": "https://cdn.example.test/x.js?token=1", "source-file": "http://127.0.0.1:8787/ext/p/main.js", "line-number": 3 } });
  const v = csp.violation(body);
  assert.deepEqual(v, { directive: "script-src-elem", blocked: "https://cdn.example.test/x.js?token=1",
    source: "http://127.0.0.1:8787/ext/p/main.js", line: 3 });
  assert.equal(csp.blockedSource(v), "https://cdn.example.test");
  assert.equal(csp.blockedSource({ directive: "script-src", blocked: "eval" }), "eval");
  assert.equal(csp.violation("not json"), null);
  assert.equal(csp.violation(JSON.stringify({ other: 1 })), null);
});

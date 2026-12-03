import assert from "node:assert/strict";
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";

import * as proof from "../src/proof.mjs";

const TOKEN = "a".repeat(64);

function state(token = TOKEN) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "hub-desktop-"));
  if (token !== null) fs.writeFileSync(path.join(dir, proof.LOCAL), JSON.stringify({ token }));
  return dir;
}

test("the proof is HMAC-SHA256 of \"<nonce>:<port>\" with the page's token, as the core computes it", () => {
  const n = "0123456789abcdef0123456789abcdef";
  const msg = proof.message(n, "http://127.0.0.1:8788/home/x");
  assert.equal(msg, `${n}:8788`);
  const want = crypto.createHmac("sha256", TOKEN).update(`${n}:8788`).digest("hex");
  assert.equal(proof.sign(TOKEN, msg), want);
  assert.equal(proof.matches(TOKEN, msg, want), true);
  // the proof "Files" gave cannot pass for the page's: a program on 8787 cannot relay the nonce to the real 8788
  assert.equal(proof.matches(TOKEN, proof.message(n, "http://127.0.0.1:8787/"), want), false);
  assert.equal(proof.matches(TOKEN, msg, want.toUpperCase()), false);
  assert.equal(proof.matches(TOKEN, msg, want.slice(1)), false);
  assert.equal(proof.matches("", msg, want), false);
  assert.equal(proof.matches(TOKEN, msg, undefined), false);
  assert.equal(proof.nonce(32).length, 32);
  assert.match(proof.nonce(64), /^[0-9a-f]{64}$/);
});

test("the token is read only from a well-formed page-local and follows the file", () => {
  assert.equal(proof.readToken(state()), TOKEN);
  assert.equal(proof.readToken(state(null)), "");
  assert.equal(proof.readToken(state("short")), "");
  const dir = state();
  const t = new proof.Token(dir);
  assert.equal(t.get(), TOKEN);
  const next = "b".repeat(64);
  fs.writeFileSync(path.join(dir, proof.LOCAL), JSON.stringify({ token: next, pad: "x" }));
  assert.equal(t.get(), next);
  fs.rmSync(path.join(dir, proof.LOCAL));
  assert.equal(t.get(), "");
});

function hub(dir) {
  return { entry: { web: "http://127.0.0.1:8787" }, token: new proof.Token(dir) };
}

const page = (n) => `${n}:8787`;

test("hello: our hub, nobody, a hub starting, busy, older, another program", async () => {
  const dir = state();
  const honest = async (url) => {
    const n = new URL(url).searchParams.get("nonce");
    assert.match(n, /^[0-9a-f]{64}$/);
    return { status: 200, body: JSON.stringify({ v: 1, hub: "main", proof: proof.sign(TOKEN, page(n)) }) };
  };
  const h = hub(dir);
  assert.equal((await proof.hello(h.entry, h.token, { fetch: honest })).state, "ok");
  // the right token over the bare nonce (no port): not ours
  const portless = async (url) => {
    const n = new URL(url).searchParams.get("nonce");
    return { status: 200, body: JSON.stringify({ v: 1, proof: proof.sign(TOKEN, n) }) };
  };
  assert.equal((await proof.hello(h.entry, h.token, { fetch: portless })).state, "foreign");
  assert.equal((await proof.hello(h.entry, h.token, { fetch: async () => ({ error: "refused" }) })).state, "down");
  assert.equal((await proof.hello(h.entry, h.token, { fetch: async () => ({ error: "timeout" }) })).state, "busy");
  assert.equal((await proof.hello(h.entry, h.token, { fetch: async () => ({ status: 503, body: "busy" }) })).state, "busy");
  assert.equal((await proof.hello(h.entry, h.token, { fetch: async () => ({ status: 404, body: "" }) })).state, "old");
  // an older hub with the page's password refuses a path it does not know before it reads it: 401 {"code": "signin"}
  // No hello, nothing proven — "update the hub", never "another program"
  assert.equal((await proof.hello(h.entry, h.token, { fetch: async () => ({ status: 401, body: '{"error":"sign in","code":"signin"}' }) })).state, "old");
  // any other refusal is no hub's answer to the app (a dev server with basic auth that took the port)
  assert.equal((await proof.hello(h.entry, h.token, { fetch: async () => ({ status: 401, body: "Unauthorized" }) })).state, "foreign");
  assert.equal((await proof.hello(h.entry, h.token, { fetch: async () => ({ status: 403, body: '{"error":"x"}' }) })).state, "foreign");
  // the hub's own 503 says it is starting (modules/web/server.py app_hello), the token read or not
  assert.equal((await proof.hello(h.entry, h.token, { fetch: async () => ({ status: 503, body: '{"error":"x","code":"starting"}' }) })).state, "starting");
  const liar = async () => ({ status: 200, body: JSON.stringify({ v: 1, proof: "0".repeat(64) }) });
  assert.equal((await proof.hello(h.entry, h.token, { fetch: liar })).state, "foreign");
  assert.equal((await proof.hello(h.entry, h.token, { fetch: async () => ({ status: 200, body: "<html>" }) })).state, "foreign");
  const empty = hub(state(null));
  assert.equal((await proof.hello(empty.entry, empty.token, { fetch: async () => ({ status: 503, body: "" }) })).state, "starting");
  assert.equal((await proof.hello(empty.entry, empty.token, { fetch: honest })).state, "starting");
});

test("hello right after the hub restarted: the new token is read once more, not taken for another program", async () => {
  const dir = state();
  const h = hub(dir);
  h.token.get();   // the old token is cached
  const next = "c".repeat(64);
  const fetch = async (url) => {
    fs.writeFileSync(path.join(dir, proof.LOCAL), JSON.stringify({ token: next }));
    // the same size and, on a coarse clock, the same mtime: the cache does not see the change by itself
    const n = new URL(url).searchParams.get("nonce");
    return { status: 200, body: JSON.stringify({ v: 1, proof: proof.sign(next, page(n)) }) };
  };
  const st = fs.statSync(path.join(dir, proof.LOCAL));
  const got = await proof.hello(h.entry, h.token, { fetch });
  fs.utimesSync(path.join(dir, proof.LOCAL), st.atime, st.mtime);
  assert.equal(got.state, "ok");
});

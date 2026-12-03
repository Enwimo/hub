// "Is it our hub on this port?" (desktop/README.md; the hub's side: GET /api/app/hello and X-Hub-Proof).
// The key is the token of <state>/page-local (0600, new at every start of the hub's page): only this OS account reads
// it. The hub answers a nonce with HMAC-SHA256(token, nonce); a process of another account that took the port cannot.
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";

export const LOCAL = "page-local";
export const HELLO_NONCE_HEX = 64;   // GET /api/app/hello?nonce=
export const REQUEST_NONCE_HEX = 32; // X-Hub-Nonce of every request

export function nonce(hexLength) {
  return crypto.randomBytes(hexLength / 2).toString("hex");
}

// what is signed: the nonce and the port the request went to. The page and "Files" sign with one token, so without
// the port a program on one of the two ports could hand the nonce on to the other, real one and return its proof
export function message(n, url) {
  const u = new URL(url);
  const port = u.port || (u.protocol === "https:" ? "443" : "80");
  return `${n}:${port}`;
}

export function sign(token, msg) {
  return crypto.createHmac("sha256", Buffer.from(token, "ascii")).update(Buffer.from(msg, "ascii")).digest("hex");
}

export function matches(token, msg, proof) {
  if (!token || typeof proof !== "string" || !/^[0-9a-f]{64}$/.test(proof)) return false;
  const want = Buffer.from(sign(token, msg), "ascii");
  return crypto.timingSafeEqual(want, Buffer.from(proof, "ascii"));
}

// the token of the hub's page, "" when there is none yet (the page has not started) or the file is not one
export function readToken(state) {
  try {
    const raw = fs.readFileSync(path.join(state, LOCAL), "utf8").slice(0, 400);
    const token = JSON.parse(raw)?.token;
    return typeof token === "string" && /^[0-9a-f]{64}$/.test(token) ? token : "";
  } catch {
    return "";
  }
}

// a token that follows the file: read again when the file changed (the hub restarted)
export class Token {
  constructor(state) {
    this.state = state;
    this.stamp = null;
    this.value = "";
  }

  get() {
    let st = null;
    try {
      const s = fs.statSync(path.join(this.state, LOCAL));
      st = `${s.ino}:${s.mtimeMs}:${s.size}`;
    } catch {
      st = "none";
    }
    if (st !== this.stamp) {
      this.stamp = st;
      this.value = st === "none" ? "" : readToken(this.state);
    }
    return this.value;
  }
}

function get(url, { timeout = 3000 } = {}) {
  return new Promise((resolve) => {
    const req = http.get(url, { timeout, headers: { Accept: "application/json" } }, (res) => {
      const chunks = [];
      let size = 0;
      res.on("data", (c) => {
        size += c.length;
        if (size > 64 * 1024) req.destroy();
        else chunks.push(c);
      });
      res.on("end", () => resolve({ status: res.statusCode, body: Buffer.concat(chunks).toString("utf8") }));
      res.on("error", () => resolve({ error: "reset" }));
    });
    req.on("timeout", () => req.destroy(new Error("timeout")));
    req.on("error", (e) => resolve({ error: e.code === "ECONNREFUSED" ? "refused" : e.message === "timeout" ? "timeout" : "reset" }));
  });
}

function signinRefusal(body) {
  try {
    return JSON.parse(body)?.code === "signin";
  } catch {
    return false;
  }
}

// who answers on the hub's page port:
//   {state: "ok", info}    our hub, info is its hello (v, hub, name, version, lang, files, desktop_min, desktop_ok)
//   {state: "down"}        nobody listens
//   {state: "starting"}    our hub without its token yet (503 of hello, or no page-local)
//   {state: "busy"}        the hub's server is out of threads (503 without a body we know)
//   {state: "old"}         something answers without hello: a hub older than the app (or not a hub at all)
//   {state: "foreign"}     an answer with a wrong proof: another program on the hub's port
export async function hello(entry, token, { fetch = get } = {}) {
  const n = nonce(HELLO_NONCE_HEX);
  const got = await fetch(`${entry.web}/api/app/hello?nonce=${n}`);
  if (got.error) return { state: got.error === "refused" ? "down" : "busy" };
  if (got.status === 503) {
    let starting = false;
    try {
      starting = JSON.parse(got.body)?.code === "starting";
    } catch { /* the busy page of the server is not JSON */ }
    return { state: starting || !token.get() ? "starting" : "busy" };
  }
  // a hub older than hello: 404 — or, with its page's password on, the refusal that comes before it reads the path:
  // 401 {"code": "signin"} (modules/web/server.py refuse_signin). Nothing is proven by either, so nothing loads: the
  // window says "update the hub". Any other refusal is not a hub's answer to the app
  if (got.status === 404 || (got.status === 401 && signinRefusal(got.body))) return { state: "old" };
  if (got.status !== 200) return { state: "foreign" };
  let info;
  try {
    info = JSON.parse(got.body);
  } catch {
    return { state: "foreign" };
  }
  if (!info || typeof info !== "object" || typeof info.v !== "number") return { state: "foreign" };
  let key = token.get();
  if (!key) return { state: "starting" };
  const msg = message(n, entry.web);
  if (!matches(key, msg, info.proof)) {
    token.stamp = null;   // the hub may have restarted a moment ago: read the file once more
    key = token.get();
    if (!matches(key, msg, info.proof)) return { state: "foreign" };
  }
  return { state: "ok", info };
}

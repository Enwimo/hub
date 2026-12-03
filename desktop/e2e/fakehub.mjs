// A stand-in hub for the app's e2e: its page and "Files" on two ports of 127.0.0.1, hello and the proof of every
// answer as the hub gives them (desktop/README.md), and switches that make it lie.
import crypto from "node:crypto";
import fs from "node:fs";
import http from "node:http";
import os from "node:os";
import path from "node:path";

function sign(token, n) {
  return crypto.createHmac("sha256", Buffer.from(token, "ascii")).update(Buffer.from(n, "ascii")).digest("hex");
}

const PAGE = `<!doctype html><html><head><meta charset="utf-8"><title>Test hub</title></head>
<body><h1 id="h">hub page</h1><a id="dl" href="/file.txt" download>file</a></body></html>`;

const CAPTURE_JS = `
window.__capture = null;
async function run(audio) {
  window.__capture = "asked";
  try {
    const stream = await navigator.mediaDevices.getDisplayMedia({ video: true, audio });
    const v = document.createElement("video");
    v.muted = true;
    v.srcObject = stream;
    await v.play();
    let frames = 0;
    await new Promise((done) => {
      const tick = () => { frames++; if (frames >= 3) done(); else v.requestVideoFrameCallback(tick); };
      v.requestVideoFrameCallback(tick);
      setTimeout(done, 5000);
    });
    window.__capture = { ok: true, frames, width: v.videoWidth, height: v.videoHeight,
      kinds: stream.getTracks().map((t) => t.kind), label: stream.getVideoTracks()[0]?.label || "" };
    stream.getTracks().forEach((t) => t.stop());
  } catch (e) {
    window.__capture = { ok: false, error: e.name };
  }
}
document.getElementById("go").addEventListener("click", () => run(false));
document.getElementById("go-audio").addEventListener("click", () => run(true));
`;

export async function listen(handler, port = 0) {
  const server = http.createServer(handler);
  await new Promise((r) => server.listen(port, "127.0.0.1", r));
  return server;
}

// a port nobody listens on now
export async function freePort() {
  const s = await listen(() => {});
  const port = s.address().port;
  await new Promise((r) => s.close(r));
  return port;
}

export class FakeHub {
  // mode: "honest" (hello and proof right), "foreign" (wrong proof everywhere), "old" (no hello), "noproof" (hello
  // right, the rest without the proof — the port was taken after hello)
  // main: the machine's main hub (~/.hub-core, no registry entry, ports from HUB_DESKTOP_WEB_PORT/HUB_DESKTOP_FILES_PORT); else the
  // instance "maps" of the registry
  constructor({ main = false, home = null } = {}) {
    this.mode = "honest";
    this.main = main;
    this.token = crypto.randomBytes(32).toString("hex");
    this.requests = [];
    this.home = home || fs.mkdtempSync(path.join(os.tmpdir(), "hub-desktop-e2e-"));
    this.state = path.join(this.home, main ? ".hub-core" : ".hub-maps");
  }

  // ports: {web, files} to listen on (a hub that comes up where the app already looks), else any free ones. bare: the
  // ports only — no state folder, no token, no registry entry (the install of the app's e2e writes the token)
  async start(ports = {}, { bare = false } = {}) {
    if (!bare) {
      fs.mkdirSync(this.state, { recursive: true });
      fs.writeFileSync(path.join(this.state, "page-local"), JSON.stringify({ token: this.token }), { mode: 0o600 });
      fs.writeFileSync(path.join(this.state, "journal.jsonl"), "");   // a hub lives here (hubs.mjs hubIn)
    }
    this.web = await listen((req, res) => this.serve("web", req, res), ports.web);
    this.files = await listen((req, res) => this.serve("files", req, res), ports.files);
    this.webUrl = `http://127.0.0.1:${this.web.address().port}`;
    this.filesUrl = `http://127.0.0.1:${this.files.address().port}`;
    if (this.main || bare) return this;
    const reg = path.join(this.home, ".config", "agents-hub", "hubs");
    fs.mkdirSync(reg, { recursive: true });
    fs.writeFileSync(path.join(reg, "maps.json"), JSON.stringify({
      name: "maps", title: "Maps", state: this.state,
      ports: { web: this.web.address().port, files: this.files.address().port },
    }));
    return this;
  }

  // the proof of a nonce on one of the hub's ports: the message is "<nonce>:<the port it listens on>". "relay" — a
  // program on the page's port that hands the nonce on to the real "Files" and returns its proof
  proof(n, part) {
    if (this.mode === "foreign") return "0".repeat(64);
    const other = part === "web" ? this.files : this.web;
    const own = part === "web" ? this.web : this.files;
    const port = this.mode === "relay" ? other.address().port : own.address().port;
    return sign(this.token, `${n}:${port}`);
  }

  serve(part, req, res) {
    const url = new URL(req.url, "http://x");
    this.requests.push({ part, path: url.pathname, nonce: req.headers["x-hub-nonce"] || null });
    const n = req.headers["x-hub-nonce"];
    if (typeof n === "string" && /^[0-9a-f]{32}$/.test(n) && this.mode !== "noproof") res.setHeader("X-Hub-Proof", this.proof(n, part));
    if (part === "web" && url.pathname === "/api/app/hello") {
      if (this.mode === "old") return this.end(res, 404, "text/plain", "no such page");
      const hn = url.searchParams.get("nonce") || "";
      if (!/^[0-9a-f]{64}$/.test(hn)) return this.end(res, 400, "application/json", "{}");
      return this.end(res, 200, "application/json", JSON.stringify({
        v: 1, hub: "maps", name: "Maps", version: "1.12.0", lang: "en", files: this.filesUrl,
        desktop_min: null, desktop_ok: null, proof: this.proof(hn, "web"),
      }));
    }
    if (url.pathname === "/file.txt") {
      res.setHeader("Content-Disposition", 'attachment; filename="report.txt"');
      return this.end(res, 200, "text/plain", "hello");
    }
    // a plugin that records the screen, as video-feedback does: a click calls plain getDisplayMedia from the page; its answer
    // (what the stream has, or the error's name) is read back from window.__capture. /capture-frame.html does the same from a
    // nested frame that was allowed to (allow="display-capture"), the way a careless plugin's view would
    if (url.pathname === "/capture.js") {
      return this.end(res, 200, "text/javascript", CAPTURE_JS);
    }
    if (url.pathname === "/capture.html" || url.pathname === "/capture-frame.html") {
      res.setHeader("X-Hub-Script-Hashes", "");
      const inner = url.pathname === "/capture-frame.html" ? `<iframe id="f" src="/capture.html" allow="display-capture" width="400" height="200"></iframe>` : "";
      return this.end(res, 200, "text/html; charset=utf-8", `<!doctype html><title>capture</title><h1 id="h">capture</h1>
<button id="go">record</button> <button id="go-audio" data-audio="1">record with sound</button>${inner}<script src="/capture.js"></script>`);
    }
    if (url.pathname === "/api/x") return this.end(res, 200, "application/json", '{"ok":true}');
    // a versioned file the way the hub serves its static/v/<hash>/ ones: kept a year by a browser's cache
    if (url.pathname === "/static/v/1/cached.js") {
      res.writeHead(200, { "Content-Type": "text/javascript", "Cache-Control": "public, max-age=31536000, immutable" });
      return res.end('document.title = "cached ran";');
    }
    if (url.pathname === "/cached.html") {
      res.setHeader("X-Hub-Script-Hashes", "");
      return this.end(res, 200, "text/html; charset=utf-8",
        `<!doctype html><title>cached</title><h1 id="h">cached</h1><script src="/static/v/1/cached.js"></script>`);
    }
    if (url.pathname === "/csp-probe.html") {   // what a careless plugin might do: an inline script, a foreign one
      // a hub of this version names its own inline scripts (none here); ?old — a page server older than that
      if (!url.searchParams.has("old")) res.setHeader("X-Hub-Script-Hashes", "");
      return this.end(res, 200, "text/html; charset=utf-8", `<!doctype html><title>probe</title><h1 id="h">probe</h1>
<script>document.title = "inline ran";</script><script src="https://cdn.example.test/x.js"></script>
<img id="ok" src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">`);
    }
    return this.end(res, 200, "text/html; charset=utf-8", part === "web" ? PAGE : "<!doctype html><title>Files</title><p id=f>files</p>");
  }

  end(res, code, type, body) {
    res.writeHead(code, { "Content-Type": type, "Cache-Control": "no-store" });
    res.end(body);
  }

  close() {
    this.web?.close();
    this.files?.close();
    this.web?.closeAllConnections?.();
    this.files?.closeAllConnections?.();
  }
}

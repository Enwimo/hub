// A hub's window and its session: one window per hub, its own session partition (its cookies,
// its request guard), the hub's page with no Node, no preload and no IPC — it can do no more than in a browser tab.
import { BrowserWindow, nativeTheme, screen, session, shell } from "electron";
import fs from "node:fs";
import path from "node:path";

import * as csp from "./csp.mjs";
import * as policy from "./policy.mjs";
import { REQUEST_NONCE_HEX, matches, message, nonce } from "./proof.mjs";
import * as screens from "./screens.mjs";
import * as screenshare from "./screenshare.mjs";
import * as winstate from "./winstate.mjs";

export const UA_WORD = "HubDesktop";

// the settings every window of a hub's page gets — children too (policy.windowOpen "child")
export function webPreferences(ses) {
  return {
    session: ses,
    contextIsolation: true,
    sandbox: true,
    nodeIntegration: false,
    nodeIntegrationInSubFrames: false,
    nodeIntegrationInWorker: false,
    webviewTag: false,
    webSecurity: true,
    allowRunningInsecureContent: false,
    experimentalFeatures: false,
    navigateOnDragDrop: false,
    spellcheck: true,
    safeDialogs: true,
  };
}

// the guard of a hub's session: permissions, the loopback ports, the nonce and the proof of every answer of the hub,
// downloads, the screen. log(line) — the app's own log; onForeign() — an answer of the hub's port failed the proof;
// share(request) — the picker of a screen to record: a promise of {id, name} the person chose, or null
export function harden(ses, hub, { log = () => {}, onForeign = () => {}, share = async () => null, version = "0" } = {}) {
  ses.setUserAgent(`${ses.getUserAgent()} ${UA_WORD}/${version}`);
  ses.setPermissionRequestHandler((wc, name, callback, details) => {
    const ok = policy.permission(name, details, hub.entry);
    if (!ok) log(`permission refused: ${name} ${details?.requestingUrl || ""}`);
    callback(ok);
  });
  ses.setPermissionCheckHandler((wc, name, origin) => policy.permissionCheck(name, origin, hub.entry));
  ses.setDevicePermissionHandler(() => false);

  // the screen (spec §3.1): getDisplayMedia comes here, past the permission handlers, and the system's own picker could not
  // tell which frame asks. So the app asks: only the hub's main frame, the person picks in the app's own window, the page
  // gets that one source — video, never the sound of the computer. Any other ask, and a no, is a refusal
  ses.setDisplayMediaRequestHandler((request, callback) => {
    if (!screenshare.askOk(request, hub.entry)) {
      log(`screen refused: ${request?.securityOrigin || ""}`);
      return callback({});
    }
    Promise.resolve().then(() => share(request)).then(   // (a throw in share is a no, not a page left waiting)
      (source) => callback(source ? { video: { id: source.id, name: source.name } } : {}),
      (e) => {
        log(`screen: ${e?.message}`);
        callback({});
      },
    );
  }, { useSystemPicker: false });

  const nonces = new Map();   // request id -> the nonce its headers carried
  ses.webRequest.onBeforeRequest((details, callback) => {
    if (cspReport(details, hub)) return callback({ cancel: true });   // the app's own: never reaches the hub
    const verdict = policy.request(details.url, hub.entry);
    if (verdict === "cancel") log(`request refused: ${details.url}`);
    callback({ cancel: verdict === "cancel" });
  });
  ses.webRequest.onBeforeSendHeaders((details, callback) => {
    const headers = { ...details.requestHeaders };
    if (policy.request(details.url, hub.entry) === "hub") {
      const n = nonce(REQUEST_NONCE_HEX);
      nonces.set(details.id, n);
      headers["X-Hub-Nonce"] = n;
    }
    callback({ requestHeaders: headers });
  });
  ses.webRequest.onHeadersReceived((details, callback) => {
    const n = nonces.get(details.id);
    if (n === undefined) return callback({});
    nonces.delete(details.id);
    const got = Object.entries(details.responseHeaders || {}).find(([k]) => k.toLowerCase() === "x-hub-proof")?.[1];
    const proof = Array.isArray(got) ? got[0] : got;
    const msg = message(n, details.url);   // the port this answer came from is in what the hub signed
    let ok = matches(hub.token.get(), msg, proof);
    if (!ok) {
      hub.token.stamp = null;   // the hub restarted: its new token
      ok = matches(hub.token.get(), msg, proof);
    }
    if (ok) return callback(withPolicy(details, hub));
    // no proof: nothing of this answer reaches the page. A 503 is the hub out of threads (its busy page is written
    // before the request is read, with no proof) — a wait, not another program
    log(`answer without proof (${details.statusCode}): ${details.url}`);
    if (details.statusCode !== 503) onForeign(details);
    callback({ cancel: true });
  });
  const forget = (details) => nonces.delete(details.id);
  ses.webRequest.onCompleted(forget);
  ses.webRequest.onErrorOccurred(forget);

  ses.on("will-download", (event, item) => {
    if (!policy.downloadOk(item.getURL(), hub.entry)) {
      log(`download refused: ${item.getURL()}`);
      event.preventDefault();
      return;
    }
    item.setSavePath(uniquePath(hub.downloads(), item.getFilename()));
  });
}

// the hub's page itself (its top document) gets the app's content policy, next to any the hub sends (both hold). Its
// frames keep their own: a module's view and a file come sandboxed by the hub's policy (modproxy VIEW_CSP)
function pageDocument(details, hub) {
  return details.resourceType === "mainFrame" && policy.parse(details.url)?.origin === policy.parse(hub.entry.web)?.origin;
}

function withPolicy(details, hub) {
  return pageDocument(details, hub) ? { responseHeaders: csp.withPolicy(details.responseHeaders, hub.entry) } : {};
}

// a violation report of the page's document (POST <page>/api/app/csp): recorded, never sent on
function cspReport(details, hub) {
  const u = policy.parse(details.url);
  if (!u || details.method !== "POST" || u.origin !== policy.parse(hub.entry.web)?.origin || u.pathname !== csp.REPORT) return false;
  const body = (details.uploadData || []).map((d) => (d.bytes ? Buffer.from(d.bytes).toString("utf8") : "")).join("");
  hub.blocked(csp.violation(body));
  return true;
}

// "name.ext", "name (2).ext", … in the folder: the download never replaces a file
export function uniquePath(folder, filename) {
  const safe = path.basename(String(filename || "download")).replace(/[\u0000-\u001f/\\:]/g, "_") || "download";
  const ext = path.extname(safe);
  const stem = safe.slice(0, safe.length - ext.length);
  let candidate = path.join(folder, safe);
  for (let i = 2; fs.existsSync(candidate) && i < 10000; i++) candidate = path.join(folder, `${stem} (${i})${ext}`);
  return candidate;
}

export function partition(name) {
  return `persist:hub-${name}`;
}

// no HTTP cache: every answer of the hub carries the proof of the nonce its request was sent with (harden), and a cached
// one carries an earlier nonce's — the hub's versioned files (static/v/<hash>/, kept a year) would make the app's second
// start take its own hub for another program. The hub is on this machine: nothing is lost by asking it again
export function sessionOf(name) {
  return session.fromPartition(partition(name), { cache: false });
}

// the window of a hub: hidden until its first paint, on the bounds it had, the system look before the page's own.
// ses — the hub's session, already guarded (harden): a window made before would keep the plain user agent
export function create(hub, ses, saved) {
  const bounds = winstate.fit(saved?.bounds, screen.getAllDisplays().map((d) => ({ workArea: d.workArea, primary: d.id === screen.getPrimaryDisplay().id })));
  const win = new BrowserWindow({
    ...bounds,
    minWidth: winstate.MIN.width,
    minHeight: winstate.MIN.height,
    show: false,
    title: hub.title(),
    backgroundColor: nativeTheme.shouldUseDarkColors ? "#1c1c1e" : "#f5f5f7",
    webPreferences: webPreferences(ses),
  });
  // maximized and full screen wait for the first reveal (Hub.reveal): on a Mac they would make a hidden window visible,
  // and a window the login started is to stay hidden
  hub.saved = saved;
  win.once("ready-to-show", () => {
    if (!hub.quiet) hub.reveal();   // a window the login started stays hidden: its page works, the menu bar icon is the door
  });
  return win;
}

// the guards of every web contents the app makes (app "web-contents-created"): navigation, new windows, <webview>.
// hubOf(contents) — the hub a contents belongs to, or null (the app's own screens); actions(verb, contents) — a press
// on the app's own screen
export function guard(contents, { hubOf, onAction, log = () => {}, open = (url) => shell.openExternal(url) }) {
  contents.on("will-attach-webview", (event) => {
    log("webview refused");
    event.preventDefault();
  });
  // a window any window of the hub opens (its main one or a child): an empty one is a trampoline
  contents.on("did-create-window", (child, details) => adopt(child, details.url));
  const onNavigate = (event, url, mainFrame) => {
    if (TRAMPOLINES.has(contents)) {   // its first address goes to the browser, the window closes
      event.preventDefault();
      if (!mainFrame) return;
      if (policy.externalOk(url)) open(url);
      else log(`trampoline refused: ${url}`);
      TRAMPOLINES.delete(contents);
      setImmediate(() => { if (!contents.isDestroyed()) contents.close(); });
      return;
    }
    const verb = policy.action(url);
    if (verb) {
      event.preventDefault();
      if (mainFrame && contents.getURL().startsWith("hubapp://status")) onAction(verb, contents);
      return;
    }
    const hub = hubOf(contents);
    if (!hub) {
      if (!url.startsWith("hubapp://")) {
        log(`navigation refused: ${url}`);
        event.preventDefault();
      }
      return;
    }
    const verdict = policy.navigation(url, hub.entry, { mainFrame });
    if (verdict === "allow") return;
    event.preventDefault();
    if (verdict === "external" && mainFrame) open(url);
    else log(`navigation refused: ${url}`);
  };
  contents.on("will-frame-navigate", (details) => onNavigate(details, details.url, details.isMainFrame));
  contents.on("will-redirect", (details) => onNavigate(details, details.url, details.isMainFrame));

  contents.setWindowOpenHandler(({ url }) => {
    const hub = hubOf(contents);
    if (!hub) {
      log(`window refused: ${url}`);
      return { action: "deny" };
    }
    const verdict = policy.windowOpen(url, hub.entry);
    if (verdict === "child") {
      return { action: "allow", overrideBrowserWindowOptions: { webPreferences: webPreferences(contents.session), backgroundColor: nativeTheme.shouldUseDarkColors ? "#1c1c1e" : "#f5f5f7" } };
    }
    if (verdict === "trampoline") {
      // the page sets the address later; the window is never shown, its first address goes to the browser
      return {
        action: "allow",
        overrideBrowserWindowOptions: { show: false, width: 1, height: 1, webPreferences: { ...webPreferences(contents.session) } },
        outlivesOpener: false,
      };
    }
    if (verdict === "external") open(url);
    else log(`window refused: ${url}`);
    return { action: "deny" };
  });
}

// the trampoline windows (policy.windowOpen "trampoline"): the guard sends their first address to the browser
const TRAMPOLINES = new WeakSet();

// called on "did-create-window" of a hub's contents with the child and the url it was opened with
export function adopt(child, url) {
  if (!policy.isTrampoline(url)) return;
  TRAMPOLINES.add(child.webContents);
  // a page that never gives it an address: gone after a minute, as the page's own wait
  setTimeout(() => { if (!child.isDestroyed()) child.close(); }, 65000).unref?.();
}

export function statusUrl(state) {
  return `hubapp://status/?state=${encodeURIComponent(screens.known(state) ? state : "down")}`;
}

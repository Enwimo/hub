// What the app's windows may load, open and be granted (desktop/README.md). Pure functions over URLs and a hub
// entry: no Electron here, so node --test checks every decision without a window.
//
// A hub entry: {name, web: "http://127.0.0.1:<port>", files: "http://127.0.0.1:<port>" | null}.

export const EXTERNAL_MAX = 2048;
const EXTERNAL_SCHEMES = new Set(["http:", "https:", "mailto:"]);
const LOOPBACK_NAMES = new Set(["localhost", "127.0.0.1", "[::1]", "0.0.0.0", "[::]"]);
// the permissions a hub's page may have, and only in its own main frame: the voice (sound only), the "waiting for
// you" notifications, writing to the clipboard, and the screen's ask (display-capture). The last one is only the door to the
// app's own picker (screenshare.mjs; hubwindow.harden): the page gets a source only from what the person chooses there
const GRANTED = new Set(["media", "notifications", "clipboard-sanitized-write", "display-capture"]);

export function parse(url) {
  try {
    return new URL(url);
  } catch {
    return null;
  }
}

// a loopback host by any of its spellings — localhost (with a trailing dot, or any *.localhost: Chromium sends those
// to this machine), any 127.x.x.x (the parser has already turned 2130706433 or 0x7f.1 into it), ::1, an IPv4-mapped
// 127.x — every one of them is "this machine", where another process may listen. A public name whose DNS answers
// 127.0.0.1 is not seen here; the page's own policy keeps its requests to 'self'
export function isLoopback(u) {
  if (!u) return false;
  const host = u.hostname.toLowerCase().replace(/\.$/, "");
  return LOOPBACK_NAMES.has(host) || host.endsWith(".localhost") || /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(host)
    // any IPv4 inside IPv6 (mapped ::ffff:a.b.c.d, compatible ::a.b.c.d): the hub's page never needs one, and
    // ::ffff:0.0.0.0 or ::7f00:1 reach this machine
    || /^\[::(ffff:)?[0-9a-f]{1,4}:[0-9a-f]{1,4}\]$/.test(host) || /^\[::(ffff:)?\d+\.\d+\.\d+\.\d+\]$/.test(host);
}

// the hub's own origins: its page and its "Files"
export function hubOrigins(entry) {
  return [entry.web, entry.files].filter(Boolean).map((o) => parse(o)?.origin).filter(Boolean);
}

export function isHub(url, entry) {
  const u = typeof url === "string" ? parse(url) : url;
  return !!u && hubOrigins(entry).includes(u.origin);
}

// a loopback port of this hub (its page or "Files")
function hubPort(u, entry) {
  return hubOrigins(entry).some((o) => parse(o).port === u.port);
}

// may the OS open this address in the default browser? Only http, https and mailto, parsed by the WHATWG parser, no
// longer than EXTERNAL_MAX, without a user or a password in it (a phishing form: https://bank.example@evil.example/),
// and never this machine: the browser would hand whatever listens on that port the hub's cookie (bound to the host)
export function externalOk(url) {
  if (typeof url !== "string" || url.length > EXTERNAL_MAX) return false;
  const u = parse(url);
  if (!u || !EXTERNAL_SCHEMES.has(u.protocol)) return false;
  if (u.username || u.password) return false;
  if (u.protocol !== "mailto:" && (!u.hostname || isLoopback(u))) return false;
  return true;
}

// a navigation of a window of the hub: "allow" (stays in the window), "external" (to the browser), "deny".
// The top frame stays on the hub's two origins (and the app's own screens); a subframe may also show https
export function navigation(url, entry, { mainFrame = true } = {}) {
  const u = parse(url);
  if (!u) return "deny";
  if (isHub(u, entry)) return "allow";
  if (u.protocol === "hubapp:") return mainFrame ? "allow" : "deny";
  if (!mainFrame) return u.protocol === "https:" || u.href === "about:blank" || u.href === "about:srcdoc" ? "allow" : "deny";
  return externalOk(url) ? "external" : "deny";
}

// window.open from a hub's page: "child" (another window of this hub, same settings), "trampoline" (an empty window
// the page fills in later: "Sign in to Claude" opens it on the press and sets its address once the sign-in has one —
// the first address it gets goes to the browser), "external", "deny"
export function isTrampoline(url) {
  return url === "" || url === "about:blank";
}

export function windowOpen(url, entry) {
  if (isTrampoline(url)) return "trampoline";
  const u = parse(url);
  if (!u) return "deny";
  if (isHub(u, entry)) return "child";
  return externalOk(url) ? "external" : "deny";
}

// a request of a hub's session (webRequest): "pass", "cancel", or "hub" (a request to the hub itself: it carries a
// nonce and its answer must carry the proof). Every loopback request is the hub's or nothing: the hub's cookies are
// bound to the host, not the port, so a request to another port of 127.0.0.1 would hand them to whatever listens there
export function request(url, entry) {
  const u = parse(url);
  if (!u) return "cancel";
  if (u.protocol !== "http:" && u.protocol !== "https:" && u.protocol !== "ws:" && u.protocol !== "wss:") return "pass";
  if (!isLoopback(u)) return "pass";
  if (u.hostname !== "127.0.0.1" || !hubPort(u, entry)) return "cancel";
  return "hub";
}

// a permission request (session.setPermissionRequestHandler): only the hub's page, only its main frame, and only
// GRANTED; the microphone only for sound
export function permission(name, { requestingUrl, isMainFrame = true, mediaTypes } = {}, entry) {
  if (!GRANTED.has(name)) return false;
  if (!isMainFrame) return false;
  const u = parse(requestingUrl || "");
  if (!u || u.origin !== parse(entry.web)?.origin) return false;
  if (name === "media") {
    const types = Array.isArray(mediaTypes) ? mediaTypes : [];
    return types.length > 0 && types.every((t) => t === "audio");
  }
  return true;
}

// the permission check (session.setPermissionCheckHandler): the same rule, by origin
export function permissionCheck(name, origin, entry) {
  if (!GRANTED.has(name) || name === "display-capture") return false;   // (the screen is asked, never checked: a frame is not told "granted")
  return parse(origin || "")?.origin === parse(entry.web)?.origin;
}

// the hub's own page in the browser ("Server → Open in the browser", the one address externalOk never lets out): its web
// origin over http, no user or password in it. The caller opens it only for a hub that has just proved itself — a
// program on the port would be handed the hub's cookie otherwise
export function ownPageOk(url, entry) {
  const u = typeof url === "string" ? parse(url) : null;
  return !!u && u.protocol === "http:" && !u.username && !u.password && u.origin === parse(entry.web)?.origin;
}

// a download: only from the hub's own origins
export function downloadOk(url, entry) {
  return isHub(url, entry);
}

// the hub's route a link of the app leads to: icons8-hub://open[?hub=<name>][&to=s/<session>[/qN]|settings|files]
// [&ack=<32 hex>]. Navigation only, never an action: any site can open such a link. Anything else in it is dropped.
const SESSION = /^[\p{L}\p{N}][\p{L}\p{N}._-]{0,63}$/u;
const HUB_NAME = /^(main|[a-z][a-z0-9-]{1,15})$/;
export function deepLink(url) {
  const u = parse(url);
  if (!u || u.protocol !== "icons8-hub:") return null;
  // icons8-hub://open?… — the host is the verb; a WHATWG parser keeps it as the host of a non-special scheme
  const verb = (u.host || u.pathname.replace(/^\/+/, "")).toLowerCase();
  if (verb !== "open") return null;
  const out = { hub: "main", hash: "#/" };
  const hub = u.searchParams.get("hub");
  if (hub !== null) {
    if (!HUB_NAME.test(hub)) return null;
    out.hub = hub;
  }
  const to = u.searchParams.get("to");
  if (to === "settings") out.hash = "#/settings";
  else if (to === "files") out.files = true;
  else if (to) {
    const m = /^s\/([^/]+)(?:\/(q\d{1,12}))?$/.exec(to);
    if (!m || !SESSION.test(m[1])) return null;
    out.hash = "#/s/" + encodeURIComponent(m[1]) + (m[2] ? "/" + m[2] : "");
  }
  const ack = u.searchParams.get("ack");
  if (ack !== null) {
    if (!/^[0-9a-f]{32}$/.test(ack)) return null;
    out.ack = ack;
  }
  return out;
}

// the app's own screens: hubapp://status?… is shown in a hub's window when the hub cannot show its page; a press on it
// is a navigation to hubapp://action/<verb>, carried out by the main process (no preload, no IPC in a hub's window)
const ACTIONS = new Set(["retry", "repair", "start", "log"]);
export function action(url) {
  const u = parse(url);
  if (!u || u.protocol !== "hubapp:" || u.host !== "action") return null;
  const verb = u.pathname.replace(/^\/+/, "");
  return ACTIONS.has(verb) ? verb : null;
}

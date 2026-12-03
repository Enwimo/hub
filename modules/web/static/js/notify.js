// "Waiting for you" as system notifications from the page itself (Web Notifications): in the desktop app's window — on by
// default (the app signs the User-Agent with HubDesktop/<version>), in a browser — a tick in Settings → Look, off by
// default (a person has several tabs, and Telegram already tells). One notification per new open question: its tag is
// the question, so a repeat does not double it and an answered question takes its notification away; while the page is
// in front it sends none. The list of open questions is the one the tab title counts (sidebar.js): one source.
import { S, sessionName } from "./state.js";
import { t } from "./i18n.js";
import { go, goCard } from "./dialogs.js";

const KEY = "hub.notify";   // this browser's choice: "1" on, "0" off; none — the default (on in the app only)
const BODY = 140;

export const inApp = () => /\bHubDesktop\/\d/.test(navigator.userAgent || "");
// a phone's browser shows notifications only from a service worker (new Notification throws there): no tick to offer
export const canNotify = () => typeof Notification === "function" && !/Android|iPhone|iPad|iPod/.test(navigator.userAgent || "");

export function notifyOn() {
  let v = null;
  try { v = localStorage.getItem(KEY); } catch { /* no storage: the default */ }
  return canNotify() && (v === null ? inApp() : v === "1");
}

// the tick: a browser asks for the permission on the click itself (browsers ask only on a person's action)
export async function setNotify(on) {
  try { localStorage.setItem(KEY, on ? "1" : "0"); } catch { /* no storage — until reload */ }
  if (on && canNotify() && Notification.permission === "default") {
    try { await Notification.requestPermission(); } catch { /* an old browser: the permission stays as it was */ }
  }
}

export const notifyDenied = () => canNotify() && Notification.permission === "denied";

const clip = (text) => {
  const x = String(text || "").replace(/\s+/g, " ").trim();
  return x.length > BODY ? x.slice(0, BODY - 1) + "…" : x;
};
const argOf = (input) => {
  if (!input || typeof input !== "object") return String(input ?? "");
  return String(input.command ?? input.file_path ?? input.url ?? input.pattern
    ?? Object.values(input).find((v) => typeof v === "string") ?? JSON.stringify(input));
};
// the questions of a form: whatever shape a session sent, never a throw (the tab title counts from the same list)
const questionsOf = (input) => {
  const qs = input && typeof input === "object" ? input.questions : null;
  return Array.isArray(qs) ? qs.map((x) => (x && typeof x.question === "string" ? x.question : "")).filter(Boolean) : [];
};

// what waits for the owner's answer now, across the sessions that wait: forms and permission requests (pending) and tool
// requests that need the owner — [{tag, name, card?, text}]
export function waitingItems() {
  const out = [];
  for (const s of S.snap?.sessions || []) {
    if (s.status !== "waiting") continue;
    for (const q of s.pending || []) {
      const text = q.tool === "AskUserQuestion" ? questionsOf(q.input).join(" / ") || t("web.notify.question")
        : t("web.strip.asks_permission", { tool: q.tool, arg: argOf(q.input) });
      out.push({ tag: q.id || `${s.name}:${q.request_id}`, name: s.name, card: q.id || null, text });
    }
    for (const r of s.requests || []) {
      if (r.state === "needs-owner") out.push({ tag: `${s.name}:tool:${r.tool}`, name: s.name, card: null,
        text: t("web.strip.asks_connect", { tool: r.tool }) });
    }
  }
  return out;
}

const shown = new Map();   // tag -> this page's Notification
let seen = null;           // the tags that were open at the last snapshot; null — before the first one
let latest = new Map();    // tag -> item of the last snapshot
let asking = null;         // the app's one pending permission request (macOS asks once, not per snapshot)
const owed = new Set();    // the tags that came while it was pending

function send(x) {
  if (shown.has(x.tag)) return;
  let n;
  try {
    n = new Notification(sessionName(x.name), { body: clip(x.text), tag: x.tag });
  } catch { return; }   // a browser that shows them only from a service worker (Android): the tab title stays
  n.onclick = () => {
    window.focus();
    if (x.card) goCard(x.name, x.card); else go(x.name);
    n.close();
  };
  n.onclose = () => { if (shown.get(x.tag) === n) shown.delete(x.tag); };
  shown.set(x.tag, n);
}

// every snapshot: what was answered loses its notification; what is new gets one, unless the page is in front. The first
// snapshot of the page only takes note: a reload does not repeat what was already open
export function notifyWaiting(items = waitingItems()) {
  const open = new Map(items.map((x) => [x.tag, x]));
  for (const [tag, n] of shown) {
    if (!open.has(tag)) { shown.delete(tag); try { n.close(); } catch { /* gone already */ } }
  }
  const was = seen;
  seen = new Set(open.keys());
  latest = open;
  if (!was || !notifyOn() || document.hasFocus()) return;
  const fresh = [...open.values()].filter((x) => !was.has(x.tag));
  if (!fresh.length) return;
  if (Notification.permission === "granted") { fresh.forEach(send); return; }
  if (Notification.permission !== "default" || !inApp()) return;
  // the app: macOS asks at the first question, once; what comes meanwhile waits for its answer
  fresh.forEach((x) => owed.add(x.tag));
  if (asking) return;
  asking = Promise.resolve(Notification.requestPermission()).then((p) => {
    if (p === "granted") [...owed].map((tag) => latest.get(tag)).filter(Boolean).forEach(send);   // still open ones
  }).catch(() => {}).finally(() => { asking = null; owed.clear(); });
}

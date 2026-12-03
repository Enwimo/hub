// Recording the screen from a hub's window (spec §3.1): what decides, as data. No Electron here (appui.mjs puts the
// picker on the screen, screencap.mjs asks the system). getDisplayMedia goes past the permission handlers of the session
// and the system's own picker cannot tell which frame asks, so the app asks itself: the request is taken only from the
// hub's main frame, the person picks a screen or a window in the app's own window, and the page gets that one source —
// video only, never the sound of the computer.
import * as policy from "./policy.mjs";

// the pane of System Settings where the Screen Recording right of the app is switched
export const SETTINGS_URL = "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture";
export const THUMB = Object.freeze({ width: 320, height: 200 });
const NAME_MAX = 200;

// a display-media request (session.setDisplayMediaRequestHandler) of a hub's page: its main frame, on the hub's own
// origin (the page is there only through the proof of every answer), asking for video. A nested frame — a plugin's
// view, a file — a window the page opened that is not the hub's, any other origin: refused
export function askOk(request, entry) {
  const frame = request?.frame;
  if (!frame || frame.parent !== null) return false;   // gone (navigated), or a nested frame (the top one has no parent)
  const own = policy.parse(entry?.web || "")?.origin;
  if (!own) return false;
  if (policy.parse(frame.url || "")?.origin !== own) return false;
  if (policy.parse(request.securityOrigin || "")?.origin !== own) return false;
  return request.videoRequested === true;
}

// what the system says about the right to record the screen (systemPreferences.getMediaAccessStatus("screen")):
// "granted", "denied" (denied, restricted by a profile) or "unknown" (not asked yet)
export function accessOf(status) {
  if (status === "granted") return "granted";
  if (status === "denied" || status === "restricted") return "denied";
  return "unknown";
}

// the sources desktopCapturer.getSources gave, as the picker shows them: {id, name, kind, thumb}. `own` — ids the person
// should not be offered (the picker's own window)
export function describe(sources, own = []) {
  const skip = new Set(own);
  const out = [];
  for (const s of Array.isArray(sources) ? sources : []) {
    if (!s || typeof s.id !== "string" || skip.has(s.id)) continue;
    const kind = s.id.startsWith("screen:") ? "screen" : s.id.startsWith("window:") ? "window" : null;
    if (!kind) continue;
    let thumb = "";
    try {
      const img = s.thumbnail;
      if (img && !(img.isEmpty?.() ?? false)) thumb = String(img.toDataURL());
    } catch { /* no picture: the name only */ }
    if (!/^data:image\/png;base64,[A-Za-z0-9+/=]*$/.test(thumb)) thumb = "";
    out.push({ id: s.id, name: String(s.name || "").replace(/[\u0000-\u001f\u007f]/g, " ").trim().slice(0, NAME_MAX), kind, thumb });
  }
  return out;
}

// One request for the screen, from the page's ask to the person's answer. access() → the system's word on the right;
// list() → the sources (describe); settings() opens System Settings. `done` resolves with {id, name} of the one source
// the person chose, or null (cancel, refusal, the page went away) — once
export class Share {
  constructor({ access, list, settings = () => {}, who = "" }) {
    this.access = access;
    this.list = list;
    this.settings = settings;
    this.who = who;
    this.offered = new Map();   // id -> the source the picker showed: only these can be chosen
    this.listed = false;        // the sources were asked for once: the system has put its question to the person
    this.finished = false;
    this.done = new Promise((resolve) => { this.resolve = resolve; });
  }

  // what the picker shows now: "denied" with no sources (the right is not given — the system's question has been
  // answered no), "none" (nothing to share), "ready" with the sources
  view() {
    // one look at a time: a second ask while the system's question is open (the window came back to the front) shares it
    this.looking ??= this.look().finally(() => { this.looking = null; });
    return this.looking;
  }

  async look() {
    if (this.finished) return { state: "gone", who: this.who, sources: [] };
    this.offered.clear();
    // "denied" before the first list may only be a right never asked for (the system's question and the app's entry in
    // System Settings come with the first capture): ask once, then believe it
    if (this.listed && accessOf(await this.access()) === "denied") return { state: "denied", who: this.who, sources: [] };
    let sources = [];
    try {
      this.listed = true;
      sources = await this.list();   // the first call is the system's own question to the person
    } catch {
      sources = [];
    }
    if (this.finished) return { state: "gone", who: this.who, sources: [] };
    if (accessOf(await this.access()) === "denied") return { state: "denied", who: this.who, sources: [] };
    for (const s of sources) this.offered.set(s.id, s);
    return { state: sources.length ? "ready" : "none", who: this.who, sources };
  }

  // the chosen id must be one the picker showed
  choose(id) {
    const s = typeof id === "string" ? this.offered.get(id) : null;
    if (this.finished || !s) return false;
    this.finish({ id: s.id, name: s.name });
    return true;
  }

  cancel() {
    this.finish(null);
  }

  openSettings() {
    if (!this.finished) this.settings();
  }

  finish(value) {
    if (this.finished) return;
    this.finished = true;
    this.offered.clear();
    this.resolve(value);
  }
}

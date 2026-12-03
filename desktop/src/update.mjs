// The app's own update (spec of the Mac app §7.1, §7.2): the app asks its delivery server's releases.json (the team's
// build: the server and the build key the build wrote into deliver.json beside the code) every six hours and from the
// menu; a newer release is offered in the menus and once as a notification; nothing downloads until "Update Hub" is
// pressed. Then Squirrel.Mac (Electron's autoUpdater, the server's feed.json) downloads, checks the signature (the same
// Team ID and id) and replaces the app; where it cannot — an ad hoc build, no right to replace the app, the open build —
// the press opens the .dmg (or the release's page) in the browser instead, and the menu says why. The hub is not
// touched: the app is its client.
//
// What decides is pure (newer, platformOf, offer, feed, dmg) and tested without Electron; Updater takes its Electron
// parts as arguments.
import fs from "node:fs";
import path from "node:path";

export const EVERY_MS = 6 * 60 * 60 * 1000;
const CHECK_MS = 30 * 1000;   // a check that gets no answer gives up
const VERSION = /^(\d+)\.(\d+)\.(\d+)$/;

// is a newer than b (X.Y.Z, numbers only — what the build takes)
export function newer(a, b) {
  const x = VERSION.exec(String(a || "")), y = VERSION.exec(String(b || ""));
  if (!x || !y) return false;
  for (let i = 1; i <= 3; i++) if (Number(x[i]) !== Number(y[i])) return Number(x[i]) > Number(y[i]);
  return false;
}

export function platformOf(arch = process.arch) {
  return arch === "arm64" ? "mac-arm64" : "mac-x64";
}

// what the build wrote beside the code (tools/package/desktop.py): {url, key, sign} of the team's delivery server, or
// {pages} of the open build; null — a checkout or a build without one (no update check)
export function source(root, read = (f) => fs.readFileSync(f, "utf8")) {
  let got;
  try {
    got = JSON.parse(read(path.join(root, "deliver.json")));
  } catch {
    return null;
  }
  if (!got || typeof got !== "object") return null;
  const http = (u) => typeof u === "string" && /^(https:\/\/[A-Za-z0-9.:-]+|http:\/\/(127\.0\.0\.1|localhost)(:\d+)?)\/?$/.test(u);
  if (http(got.url) && typeof got.key === "string" && /^[A-Za-z0-9_-]{16,200}$/.test(got.key)) {
    return { url: got.url.replace(/\/$/, ""), key: got.key, sign: got.sign === "developer-id" ? "developer-id" : "adhoc" };
  }
  if (typeof got.pages === "string" && /^https:\/\/[A-Za-z0-9.:/_-]+$/.test(got.pages)) return { pages: got.pages.replace(/\/$/, "") };
  return null;
}

export function releasesUrl(src) {
  return `${src.url || src.pages}/v1/releases.json`;
}

export function feed(src, platform) {
  return `${src.url}/v1/desktop/${platform}/feed.json`;
}

// the link people get for the current .dmg (deliver/server.py), or the open build's pages
export function dmg(src, platform) {
  return src.key ? `${src.url}/i/${src.key}/Hub-${platform}.dmg` : `${src.pages}/`;
}

// what to offer, from releases.json "desktop" and this app: {latest, notes, min, below, how} — how: "squirrel" (it
// replaces itself), "dmg" (the browser downloads it: an ad hoc build, or no right to replace the app), "page" (the open
// build); null when there is nothing newer and nothing below the minimum
export function offer({ doc, version, platform, src, writable, lang = "en", hubMins = [] }) {
  const desk = doc && typeof doc === "object" ? doc.desktop : null;
  const latest = desk && VERSION.test(desk.version || "") && desk.builds && desk.builds[platform] ? desk.version : null;
  const mins = [desk?.desktop_min, ...hubMins].filter((v) => VERSION.test(v || ""));
  const min = mins.reduce((a, b) => (newer(b, a) ? b : a), mins[0] || null);
  const below = !!min && newer(min, version);
  if (!(latest && newer(latest, version)) && !below) return null;
  const notes = desk?.notes && typeof desk.notes === "object" ? String(desk.notes[lang] || desk.notes.en || "") : "";
  const how = !src.key ? "page" : src.sign === "developer-id" && writable ? "squirrel" : "dmg";
  return { latest: latest && newer(latest, version) ? latest : null, notes: notes.slice(0, 2000), min, below, how,
    why: !src.key ? "open" : src.sign !== "developer-id" ? "adhoc" : writable ? null : "rights" };
}

// can this account replace the app (Squirrel moves a new bundle into its place): the bundle's folder and the bundle
export function writable(appPath, access = (p) => fs.accessSync(p, fs.constants.W_OK)) {
  if (!appPath) return false;
  try {
    access(path.dirname(appPath));
    access(appPath);
    return true;
  } catch {
    return false;
  }
}

// The checker: deps = {fetch, autoUpdater, openExternal, notify(version), version, platform, src, appPath, log, changed,
// hubMins(), lang(), now, writable}. state: "idle" | "checking" | "available" | "downloading" | "ready" | "error".
export class Updater {
  constructor(deps) {
    this.d = deps;
    this.state = "idle";
    this.offer = null;
    this.error = null;
    this.told = new Set();
    this.wired = false;
  }

  view() {
    return { state: this.state, version: this.offer?.latest || null, how: this.offer?.how || null,
      why: this.offer?.why || null, below: !!this.offer?.below, min: this.offer?.min || null };
  }

  set(state, extra = {}) {
    Object.assign(this, { state }, extra);
    this.d.changed?.();
  }

  async check({ quiet = true } = {}) {
    const { src } = this.d;
    if (!src || this.state === "checking" || this.state === "downloading" || this.state === "ready") return this.view();
    this.set("checking");
    // a server that takes the connection and never answers (a half-open one after sleep) must not hold the menu
    const ms = this.d.timeoutMs || CHECK_MS;
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(new Error(`releases.json: no answer in ${Math.round(ms / 1000)} s`)), ms);
    try {
      const r = await this.d.fetch(releasesUrl(src), { headers: src.key ? { Authorization: `Bearer ${src.key}` } : {},
        signal: stop.signal });
      if (!r.ok) throw new Error(`releases.json: HTTP ${r.status}`);
      const doc = await r.json();
      const got = offer({ doc, version: this.d.version, platform: this.d.platform, src, lang: this.d.lang?.() || "en",
        writable: (this.d.writable || writable)(this.d.appPath), hubMins: this.d.hubMins?.() || [] });
      this.set(got ? "available" : "idle", { offer: got, error: null });
      if (got?.latest && !this.told.has(got.latest)) {   // one notification per version
        this.told.add(got.latest);
        this.d.notify?.(got);
      }
    } catch (e) {
      this.d.log?.(`update check: ${e.message}`);
      // a failed check keeps what an earlier one offered: the menu goes on offering it
      this.set(this.offer ? "available" : "idle", { error: String(e.message || e) });
    } finally {
      clearTimeout(timer);
    }
    if (!quiet) this.d.answered?.({ ...this.view(), error: this.error });   // asked from the menu: an answer either way
    return this.view();
  }

  // "Update Hub": Squirrel where it can replace the app, else the browser downloads the .dmg (or opens the page)
  install() {
    const o = this.offer;
    if (!o || this.state === "downloading" || this.state === "ready") return;
    const { src, platform } = this.d;
    // Squirrel takes only a newer release from the feed: below the minimum with nothing newer, the .dmg (or the page)
    // below the minimum with nothing newer published: the current .dmg is no newer than this app — say so instead
    if (!o.latest) {
      this.d.noRelease?.(this.view());
      return;
    }
    if (o.how !== "squirrel") {
      this.d.openExternal(dmg(src, platform));
      return;
    }
    const up = this.d.autoUpdater;
    if (!this.wired) {
      this.wired = true;
      up.on("update-downloaded", () => {
        this.set("ready");
        this.d.log?.(`update: ${this.offer?.latest} downloaded, restarting`);
        this.d.beforeInstall?.();   // a real quit: no window kept hidden, no "the hub keeps running" sheet
        up.quitAndInstall();
      });
      up.on("update-not-available", () => this.set("idle", { offer: null }));   // the feed went back meanwhile
      up.on("error", (e) => {   // the signature, the network, the rights: the .dmg is the way that always works
        this.d.log?.(`update: ${e?.message || e}`);
        this.d.installFailed?.();   // the app stays: back to keeping its windows (main's quitting)
        this.set("error", { error: String(e?.message || e) });
      });
    }
    up.setFeedURL({ url: feed(src, platform), headers: { Authorization: `Bearer ${src.key}` }, serverType: "json" });
    this.set("downloading");
    up.checkForUpdates();
  }

  // after an error: the .dmg in the browser
  download() {
    this.d.openExternal(dmg(this.d.src, this.d.platform));
  }
}

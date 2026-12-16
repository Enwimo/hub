// The app's own update (spec of the Mac app §7.1): the app's releases are pre-releases `desktop-vX.Y.Z` on the
// project's GitHub releases page — never a delivery server, which serves the one-line install alone. Every six hours
// (and from the menu) the app reads GitHub's list of releases, takes the newest complete one above its own version and
// offers it in the menus and once as a notification; nothing downloads until "Update Hub" is pressed. Then Squirrel.Mac
// (Electron's autoUpdater, the release's own feed file) downloads it, checks the signature (the same Team ID and id)
// and replaces the app; where it cannot — a build signed ad hoc (a stand's), no right to replace the app — the press
// opens the release's .dmg in the browser instead. The hub is not touched: the app is its client.
//
// What decides is pure (newer, platformOf, source, candidates, feedOk, waitAfter, offer) and tested without Electron;
// Updater takes its Electron parts as arguments.
import fs from "node:fs";
import path from "node:path";

export const EVERY_MS = 6 * 60 * 60 * 1000;
export const JITTER_MS = 30 * 60 * 1000;   // not every app of one office at the same minute
const CHECK_MS = 30 * 1000;                 // a check that gets no answer gives up
export const API = "https://api.github.com";
export const PER_PAGE = 100;
export const PAGES = 5;                     // the core's releases share the list: at most 500 looked through
const VERSION = /^(\d+)\.(\d+)\.(\d+)$/;
const TAG = /^desktop-v(\d+\.\d+\.\d+)$/;
const REPO = /^[A-Za-z0-9_.-]{1,100}\/[A-Za-z0-9_.-]{1,100}$/;
const LOCAL = /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/;
const WAIT_FIRST_MS = 60 * 1000;            // GitHub: no word of how long — at least a minute, then twice as long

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

// what the build wrote beside the code (tools/package/desktop.py): {repo, sign} — the GitHub repository of the app's
// releases and how this app is signed (Squirrel.Mac replaces only a Developer ID app); a check build (`check: true`,
// a stand's) may name another address of the list (`api`, this machine only). null — a checkout or a build without one:
// no update check
export function source(root, read = (f) => fs.readFileSync(f, "utf8")) {
  let got;
  try {
    got = JSON.parse(read(path.join(root, "update.json")));
  } catch {
    return null;
  }
  if (!got || typeof got !== "object" || !REPO.test(String(got.repo || ""))) return null;
  const src = { repo: got.repo, sign: got.sign === "developer-id" ? "developer-id" : "adhoc" };
  if (got.check === true && typeof got.api === "string" && LOCAL.test(got.api.replace(/\/$/, ""))) src.api = got.api.replace(/\/$/, "");
  return src;
}

export function listUrl(src, page) {
  return `${src.api || API}/repos/${src.repo}/releases?per_page=${PER_PAGE}&page=${page}`;
}

// the page people download from: the releases of the repository
export function releasesPage(src) {
  return `https://github.com/${src.repo}/releases`;
}

// the files of one release for one platform, as tools/package/desktop.py names them
export function names(version, platform) {
  const stem = `Hub-${version}-${platform}`;
  return { dmg: `${stem}.dmg`, zip: `${stem}.zip`, feed: `${stem}.feed.json` };
}

// the app's releases of the list that this app could take, the newest first: a `desktop-vX.Y.Z` above `version`, not
// a draft, complete for this platform — its .dmg and zip with their .sha256, and for a Developer ID app its feed too.
// One whose files are still going up is not there yet. [{version, notes, page, dmg, zip, feed}]
export function candidates(releases, { version, platform, sign }) {
  const out = [];
  for (const r of Array.isArray(releases) ? releases : []) {
    const m = TAG.exec(String(r?.tag_name || ""));
    if (!m || r.draft || !newer(m[1], version)) continue;
    const assets = new Map((Array.isArray(r.assets) ? r.assets : [])
      .filter((a) => a && typeof a.name === "string" && /^https:\/\//.test(String(a.browser_download_url || "")) && a.state !== "starter")
      .map((a) => [a.name, a.browser_download_url]));
    const n = names(m[1], platform);
    const need = [n.dmg, n.zip, `${n.dmg}.sha256`, `${n.zip}.sha256`, ...(sign === "developer-id" ? [n.feed] : [])];
    if (!need.every((x) => assets.has(x))) continue;
    out.push({ version: m[1], notes: String(r.body || "").slice(0, 2000), page: String(r.html_url || ""),
      dmg: assets.get(n.dmg), zip: assets.get(n.zip), feed: assets.get(n.feed) || null });
  }
  return out.sort((a, b) => (newer(a.version, b.version) ? -1 : newer(b.version, a.version) ? 1 : 0));
}

// the release's feed is its own: Squirrel.Mac's static JSON naming this version and this release's zip
export function feedOk(doc, cand) {
  if (!doc || typeof doc !== "object" || doc.currentRelease !== cand.version || !Array.isArray(doc.releases)) return false;
  const r = doc.releases.find((x) => x?.version === cand.version);
  return !!r && r.updateTo?.version === cand.version && r.updateTo?.url === cand.zip;
}

// how long to wait after a refusal of GitHub's list (403/429): its Retry-After, else the reset of a spent limit, else a
// minute and twice as long each time after, at most six hours (docs.github.com, rate limits for the REST API)
export function waitAfter(headers, now, fails) {
  const said = hinted(headers, now);
  // GitHub's own word is kept as it is (a day at most: a clock gone wrong must not silence the app for good)
  return said !== null ? Math.min(said, 24 * 60 * 60 * 1000) : Math.min(WAIT_FIRST_MS * 2 ** Math.max(0, fails - 1), EVERY_MS);
}

// the wait GitHub named (ms), or null when it named none
export function hinted(headers, now) {
  const get = (k) => (typeof headers?.get === "function" ? headers.get(k) : headers?.[k]);
  const retry = Number(get("retry-after"));
  if (get("retry-after") != null && Number.isFinite(retry) && retry > 0) return retry * 1000;
  const reset = Number(get("x-ratelimit-reset"));
  if (String(get("x-ratelimit-remaining")) === "0" && Number.isFinite(reset) && reset * 1000 > now) return reset * 1000 - now;
  return null;
}

// what to offer, from the newest release this app could take (or none) and the hubs' floors (hello's desktop_min):
// {latest, notes, min, below, how, why, dmg, feed, page} — how: "squirrel" (it replaces itself) or "dmg" (the browser
// downloads the release's .dmg: a build signed ad hoc, or no right to replace the app); null when there is nothing
// newer and nothing below a floor
export function offer({ cand, version, src, writable, hubMins = [] }) {
  const mins = hubMins.filter((v) => VERSION.test(v || ""));
  const min = mins.reduce((a, b) => (newer(b, a) ? b : a), mins[0] || null);
  const below = !!min && newer(min, version);
  if (!cand && !below) return null;
  const squirrel = src.sign === "developer-id" && writable && !!cand?.feed;
  return { latest: cand ? cand.version : null, notes: cand ? cand.notes : "", min, below,
    how: squirrel ? "squirrel" : "dmg", why: src.sign !== "developer-id" ? "adhoc" : writable ? null : "rights",
    dmg: cand?.dmg || null, zip: cand?.zip || null, feed: cand?.feed || null, page: cand?.page || releasesPage(src) };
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

// The checker: deps = {fetch, autoUpdater, openExternal, notify(offer), version, platform, src, appPath, log, changed,
// answered, noRelease, hubMins(), now(), writable, timeoutMs}. state: "idle" | "checking" | "available" |
// "downloading" | "ready" | "error".
export class Updater {
  constructor(deps) {
    this.d = deps;
    this.state = "idle";
    this.offer = null;
    this.error = null;
    this.told = new Set();
    this.wired = false;
    this.blockedUntil = 0;   // GitHub asked to wait: no request before this (ms)
    this.fails = 0;          // refusals in a row without a word of how long
  }

  now() {
    return this.d.now ? this.d.now() : Date.now();
  }

  view() {
    return { state: this.state, version: this.offer?.latest || null, how: this.offer?.how || null,
      why: this.offer?.why || null, below: !!this.offer?.below, min: this.offer?.min || null };
  }

  set(state, extra = {}) {
    Object.assign(this, { state }, extra);
    this.d.changed?.();
  }

  // GitHub's list (newest first), page after page until a page holds a release this app could take or one of the app's
  // releases not above it (all after it are older), or the list ends; at most PAGES. Error on a refusal
  async list(signal) {
    const { src } = this.d;
    const all = [];
    const enough = (page) => candidates(page, { version: this.d.version, platform: this.d.platform, sign: src.sign }).length > 0 ||
      page.some((x) => { const m = TAG.exec(String(x?.tag_name || "")); return m && !x.draft && !newer(m[1], this.d.version); });
    for (let page = 1; page <= PAGES; page++) {
      const r = await this.d.fetch(listUrl(src, page), { headers: { Accept: "application/vnd.github+json" }, signal });
      if (r.status === 403 || r.status === 429) {
        // only a refusal with no word of how long counts towards doubling the next wait
        if (!hinted(r.headers, this.now())) this.fails += 1;
        this.blockedUntil = this.now() + waitAfter(r.headers, this.now(), Math.max(1, this.fails));
        throw new Error(`GitHub asks to wait until ${new Date(this.blockedUntil).toISOString().slice(11, 16)} UTC`);
      }
      if (!r.ok) throw new Error(`GitHub releases: HTTP ${r.status}`);
      const got = await r.json();
      if (!Array.isArray(got)) throw new Error("GitHub releases: not a list");
      all.push(...got);
      if (got.length < PER_PAGE || enough(got)) break;
    }
    this.fails = 0;
    return all;
  }

  // the newest candidate whose feed is its own (a Developer ID app); the others need none. A feed that could not be read
  // at all is not "nothing newer": with no candidate left, the check fails and says why
  async pick(cands, signal) {
    if (this.d.src.sign !== "developer-id") return cands[0] || null;
    let failed = null;
    for (const c of cands) {
      try {
        if (await this.feedOf(c, signal)) return c;
        this.d.log?.(`update: the feed of ${c.version} is not its own: skipped`);
      } catch (e) {
        if (signal.aborted) throw e;
        failed = failed || `the feed of ${c.version}: ${e.message}`;
        this.d.log?.(`update: ${failed}`);
      }
    }
    if (failed) throw new Error(failed);
    return null;
  }

  // is the release's feed its own now: Squirrel reads it again by its address, so it is read right before too
  async feedOf(c, signal) {
    const r = await this.d.fetch(c.feed, { signal });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return feedOk(await r.json(), c);
  }

  async check({ quiet = true } = {}) {
    const { src } = this.d;
    if (!src || this.state === "checking" || this.state === "downloading" || this.state === "ready") return this.view();
    if (this.now() < this.blockedUntil) {   // GitHub asked to wait: the menu's check sends nothing either
      const error = `GitHub asks to wait until ${new Date(this.blockedUntil).toISOString().slice(11, 16)} UTC`;
      this.set(this.offer ? "available" : "idle", { error });
      if (!quiet) this.d.answered?.({ ...this.view(), error });
      return this.view();
    }
    this.set("checking");
    // a server that takes the connection and never answers (a half-open one after sleep) must not hold the menu
    const ms = this.d.timeoutMs || CHECK_MS;
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(new Error(`GitHub releases: no answer in ${Math.round(ms / 1000)} s`)), ms);
    try {
      const all = await this.list(stop.signal);
      const cand = await this.pick(candidates(all, { version: this.d.version, platform: this.d.platform, sign: src.sign }),
        stop.signal);
      const got = offer({ cand, version: this.d.version, src, hubMins: this.d.hubMins?.() || [],
        writable: (this.d.writable || writable)(this.d.appPath) });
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

  // "Update Hub": Squirrel where it can replace the app, else the browser downloads the release's .dmg. The feed is
  // read once more first: one that no longer names the offered release and its zip is not handed to Squirrel (it
  // checks the signature of what it gets — our Team ID and id — not which release it is)
  async install() {
    const o = this.offer;
    if (!o || this.state === "downloading" || this.state === "ready" || this.state === "checking") return;
    // below the minimum with nothing newer published: the same app again would help nobody — say so instead
    if (!o.latest) {
      this.d.noRelease?.(this.view());
      return;
    }
    if (o.how !== "squirrel") {
      this.d.openExternal(o.dmg || o.page);
      return;
    }
    this.set("downloading");   // no second press meanwhile
    const stop = new AbortController();
    const timer = setTimeout(() => stop.abort(new Error("the feed: no answer")), this.d.timeoutMs || CHECK_MS);
    try {
      if (!(await this.feedOf({ version: o.latest, zip: o.zip, feed: o.feed }, stop.signal))) {
        throw new Error(`the feed of ${o.latest} no longer names it`);
      }
    } catch (e) {
      this.d.log?.(`update: ${e.message}`);
      this.set("error", { error: String(e.message || e) });   // the menu offers the .dmg
      return;
    } finally {
      clearTimeout(timer);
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
    up.setFeedURL({ url: o.feed, serverType: "json" });
    this.set("downloading");
    up.checkForUpdates();
  }

  // after an error: the release's .dmg in the browser (or the releases page)
  download() {
    this.d.openExternal(this.offer?.dmg || this.offer?.page || releasesPage(this.d.src));
  }
}

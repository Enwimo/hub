// Crash reports of the team's build (spec of the Mac app §10): what goes to Sentry and nothing else — the native crashes
// of any of the app's processes (Electron's own crashReporter: Crashpad's minidumps, sent to Sentry's minidump endpoint)
// and the errors of the main process (uncaught, unhandled) as Sentry events. Not the hub page's errors (the core's,
// with a person's data in them), not the start, not the time of anything: a run that works sends nothing. Every text is
// scrubbed of keys (/i/<key>/, ?key=, Bearer) and of this account's home folder before it leaves.
//
// The DSN comes only with the team's build (report.json beside the code, tools/package/desktop.py --report-dsn); the
// open build and a checkout have none and report nothing. No SDK: the two forms are small and Sentry's own, and the
// app's dependencies stay few (spec §5.4).
import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const MAX_EVENTS = 10;   // a run that loops on an error does not flood the project

// {key, host, project} of https://<key>@<host>/<project>, or null
export function dsnParts(dsn) {
  const m = /^https:\/\/([0-9a-f]{16,64})@([A-Za-z0-9.-]+(?::\d+)?)\/(\d{1,20})$/.exec(String(dsn || ""));
  return m ? { key: m[1], host: m[2], project: m[3] } : null;
}

export function minidumpUrl(p) {
  return `https://${p.host}/api/${p.project}/minidump/?sentry_key=${p.key}`;
}

export function envelopeUrl(p) {
  return `https://${p.host}/api/${p.project}/envelope/?sentry_key=${p.key}&sentry_version=7`;
}

// the report.json the build wrote: {dsn, environment}, or null
export function settings(root, read = (f) => fs.readFileSync(f, "utf8")) {
  try {
    const got = JSON.parse(read(path.join(root, "report.json")));
    return dsnParts(got?.dsn) ? { dsn: got.dsn, environment: typeof got.environment === "string" ? got.environment : "team" } : null;
  } catch {
    return null;
  }
}

// a text as it may leave the machine: no key of a link, no build key, no bearer token, no home folder (a person's name)
export function scrub(text, home = os.homedir()) {
  let s = String(text ?? "");
  s = s.replace(/\/i\/[^/\s"'?#]+/g, "/i/-").replace(/([?&](?:key|sentry_key)=)[^&\s"'#]+/gi, "$1-")
    .replace(/Bearer\s+[A-Za-z0-9._~+/=-]+/g, "Bearer -");
  if (home && home.length > 1) s = s.split(home).join("~");
  return s;
}

function frames(stack) {
  const out = [];
  for (const line of String(stack || "").split("\n").slice(1, 50)) {
    const m = /^\s*at (?:(.*?) \()?(.*?):(\d+):(\d+)\)?$/.exec(line);
    if (m) out.push({ function: scrub(m[1] || "?"), filename: scrub(m[2]), lineno: Number(m[3]), colno: Number(m[4]), in_app: !/node:|node_modules/.test(m[2]) });
  }
  return out.reverse();   // Sentry's order: the oldest call first
}

// the Sentry event of an error of the main process
export function event(err, { release, environment, now = Date.now(), id = crypto.randomUUID().replace(/-/g, "") }) {
  const e = err instanceof Error ? err : new Error(String(err));
  return {
    event_id: id, timestamp: now / 1000, platform: "node", level: "error", release: `hub-desktop@${release}`, environment,
    tags: { process: "main" }, contexts: { os: { name: process.platform, version: os.release() } },
    exception: { values: [{ type: scrub(e.name || "Error"), value: scrub(e.message).slice(0, 2000), stacktrace: { frames: frames(e.stack) } }] },
  };
}

export function envelope(ev, dsn) {
  const body = JSON.stringify(ev);
  return [JSON.stringify({ event_id: ev.event_id, dsn, sent_at: new Date(ev.timestamp * 1000).toISOString() }),
    JSON.stringify({ type: "event", length: Buffer.byteLength(body) }), body].join("\n");
}

// Start reporting: deps = {crashReporter, fetch, ready (a promise: the app can use its network), enabled (the
// person's setting), on(event, fn), log}. Returns the reporter ({send, enable(on), count}), or null (no DSN).
export function start(conf, { release, crashReporter, fetch, ready = Promise.resolve(), enabled = true,
  on = (n, f) => process.on(n, f), log = () => {} }) {
  const p = conf ? dsnParts(conf.dsn) : null;
  if (!p) return null;
  let upload = !!enabled;
  // Crashpad runs either way (it is what notices a crash); whether a minidump leaves is the setting. Sentry reads the
  // release and the environment of a minidump only under its own keys
  crashReporter.start({ submitURL: minidumpUrl(p), uploadToServer: upload, compress: true, rateLimit: true,
    globalExtra: { "sentry[release]": `hub-desktop@${release}`, "sentry[environment]": conf.environment } });
  let sent = 0;
  const send = (err) => {
    if (!upload || sent >= MAX_EVENTS) return;
    sent += 1;
    const ev = event(err, { release, environment: conf.environment });
    // the network of the app works once it is ready: an error before that waits, and a failure is only logged —
    // reporting never throws a second error of its own
    ready.then(() => fetch(envelopeUrl(p), { method: "POST", headers: { "Content-Type": "application/x-sentry-envelope" },
      body: envelope(ev, conf.dsn) })).catch((e) => log(`report: ${e?.message || e}`));
  };
  const enable = (onOff) => {
    upload = !!onOff;
    try {
      crashReporter.setUploadToServer(upload);
    } catch (e) {
      log(`report: ${e.message}`);
    }
  };
  // the monitor sees an uncaught error without changing what Electron does with it
  on("uncaughtExceptionMonitor", (err) => send(err));
  on("unhandledRejection", (reason) => {
    log(`unhandled rejection: ${scrub(reason?.stack || reason)}`);
    send(reason);
  });
  return { send, enable, count: () => sent };
}

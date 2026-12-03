// The content policy of the hub's page in the app's window (Electron's security checklist, item 7). The app sets it on
// the page's top document (the hub's server sends none): the page in a browser is not changed by the app.
//
// The page's scripts, styles and plugins (/ext/<name>/…, /mod/<name>/…) come from its own origin; its only inline
// scripts — the import map and the entry the server writes in (modules/web/pagecache.page) — run by the hashes the hub
// names for them. No eval. Images may come from anywhere over https (a plugin's pictures, an avatar); "Files" is the
// hub's own second origin (previews, file views). What a page or a plugin tries beyond that is reported to REPORT,
// which the app takes for itself (the request never reaches the hub) and names in its log.

export const REPORT = "/api/app/csp";

// the hashes of the page's own inline scripts, as the hub names them in the header X-Hub-Script-Hashes of the page's
// document (modules/web/pagecache.inline_hashes): anything but well-formed sha256 sources is dropped
export const HASHES_HEADER = "x-hub-script-hashes";
const HASH = /^'sha256-[A-Za-z0-9+/]{43}='$/;
const MAX_HASHES = 64;

export function hashes(value) {
  const text = Array.isArray(value) ? value.join(" ") : String(value || "");
  return [...new Set(text.split(/\s+/).filter((t) => HASH.test(t)))].slice(0, MAX_HASHES);
}

// entry: {web, files}; inline — hashes() of the document
export function policy(entry, inline = []) {
  const files = entry.files ? ` ${new URL(entry.files).origin}` : "";
  return [
    "default-src 'self'",
    ["script-src 'self'", ...inline].join(" "),
    "style-src 'self' 'unsafe-inline'",
    `img-src 'self' data: blob: https:${files}`,
    `media-src 'self' blob: data:${files}`,
    `connect-src 'self'${files}`,
    "font-src 'self' data:",
    `frame-src 'self'${files}`,
    "worker-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'self'",
    `report-uri ${REPORT}`,
  ].join("; ");
}

// the response headers of the page's top document with the app's policy added next to any it has (both hold). A hub
// that names no hashes (its page server is older than this) gets the policy as a report only: enforced, it would block
// the page's own import map and entry and leave the window blank. A revalidated document (304) keeps the headers of
// its stored answer — the same body, the same hashes
export function withPolicy(responseHeaders, entry) {
  const headers = { ...responseHeaders };
  const find = (name) => Object.keys(headers).find((k) => k.toLowerCase() === name);
  const named = find(HASHES_HEADER);
  const key = named ? find("content-security-policy") || "Content-Security-Policy"
    : find("content-security-policy-report-only") || "Content-Security-Policy-Report-Only";
  headers[key] = [...(headers[key] ? [].concat(headers[key]) : []), policy(entry, hashes(named ? headers[named] : ""))];
  return headers;
}

// the text of a report as it may go to a log line: no control characters, at most 300 characters
function clean(v) {
  return typeof v === "string" ? v.replace(/[\u0000-\u001f\u007f]/g, " ").slice(0, 300) : "";
}

// an address without its query and fragment (they may carry a key)
export function bare(url) {
  try {
    const u = new URL(url);
    return u.origin === "null" ? `${u.protocol}` : `${u.origin}${u.pathname}`;
  } catch {
    return url;
  }
}

// a violation report the page's document sent (application/csp-report): what was blocked, by which rule, from where
export function violation(body) {
  if (typeof body !== "string" || body.length > 64 * 1024) return null;
  let r;
  try {
    r = JSON.parse(body)?.["csp-report"];
  } catch {
    return null;
  }
  if (!r || typeof r !== "object") return null;
  return {
    directive: clean(r["effective-directive"] || r["violated-directive"]),
    blocked: clean(r["blocked-uri"]),
    source: clean(bare(clean(r["source-file"]))),
    line: Number.isInteger(r["line-number"]) ? r["line-number"] : null,
  };
}

// what the log names: the blocked origin (or "inline", "eval") — not the whole address, it may carry a query
export function blockedSource(v) {
  if (!v) return "";
  const b = v.blocked;
  try {
    return new URL(b).origin;
  } catch {
    return b || v.directive;
  }
}

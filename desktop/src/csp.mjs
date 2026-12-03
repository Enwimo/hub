// The content policy of the hub's page in the app's window (Electron's security checklist, item 7). The app sets it on
// the page's own documents (the hub's server sends none): the page in a browser is not changed by the app.
//
// The page has no inline script and no eval; its scripts, styles and plugins (/ext/<name>/…, /mod/<name>/…) come from
// its own origin. Images may come from anywhere over https (a plugin's pictures, an avatar); "Files" is the hub's own
// second origin (previews, file views). What a page or a plugin tries beyond that is reported to REPORT, which the app
// takes for itself (the request never reaches the hub) and names in its log and menu.

export const REPORT = "/api/app/csp";

// the hashes of the page's own inline scripts (its import map and entry), as the hub names them in the header
// X-Hub-Script-Hashes of the page's document (modules/web/pagecache.inline_hashes): anything but well-formed sha256
// sources is dropped
export const HASHES_HEADER = "x-hub-script-hashes";
const HASH = /^'sha256-[A-Za-z0-9+/]{43}='$/;

export function hashes(value) {
  const text = Array.isArray(value) ? value.join(" ") : String(value || "");
  return [...new Set(text.split(/\s+/).filter((t) => HASH.test(t)))].slice(0, 16);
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

// the response headers of the page's top document with the app's policy added next to any it has (both hold), made
// from the inline hashes the document names
export function withPolicy(responseHeaders, entry) {
  const headers = { ...responseHeaders };
  const find = (name) => Object.keys(headers).find((k) => k.toLowerCase() === name);
  const inline = hashes(headers[find(HASHES_HEADER)]);
  const key = find("content-security-policy") || "Content-Security-Policy";
  headers[key] = [...(headers[key] ? [].concat(headers[key]) : []), policy(entry, inline)];
  return headers;
}

// the request headers of the page's top document without revalidation: it always comes whole (no 304), so its
// inline hashes come with it
export function whole(requestHeaders) {
  return Object.fromEntries(Object.entries(requestHeaders).filter(([k]) => !/^if-(none-match|modified-since)$/i.test(k)));
}

// a violation report the page's document sent (application/csp-report): what was blocked, by which rule, from where
export function violation(body) {
  let r;
  try {
    r = JSON.parse(body)?.["csp-report"];
  } catch {
    return null;
  }
  if (!r || typeof r !== "object") return null;
  const str = (v) => (typeof v === "string" ? v.slice(0, 300) : "");
  return {
    directive: str(r["effective-directive"] || r["violated-directive"]),
    blocked: str(r["blocked-uri"]),
    source: str(r["source-file"]),
    line: Number.isInteger(r["line-number"]) ? r["line-number"] : null,
  };
}

// what the menu names: the blocked origin (or "inline", "eval") — not the whole address, it may carry a query
export function blockedSource(v) {
  if (!v) return "";
  const b = v.blocked;
  try {
    return new URL(b).origin;
  } catch {
    return b || v.directive;
  }
}
